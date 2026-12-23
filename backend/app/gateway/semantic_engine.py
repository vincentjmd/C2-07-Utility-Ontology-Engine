"""Universal Semantic Understanding Engine (USUE) — Stages A, B, C, D, and H.

Replaces brittle pre-LLM regex routing and post-LLM keyword overrides with a
layered, schema-validated semantic pipeline grounded in compact UI and
conversational state:

  A. Semantic Interpretation  -> Pydantic ``SemanticFrame`` (act, objectives,
     entities, constraints, negations/exclusions, references, UI intents).
  B. Entity & Reference Resolution -> Grounded resolution across explicit IDs,
     normalized partial numeric suffixes, visible UI table ordering, ordinal
     candidate memory, rejection-aware corrections, and recent denial context.
  C. Compositional Action Planning -> Ordered read-only tool steps (<=3),
     navigation targets (honoring ``do_not_navigate``), detail-open directives,
     or direct conceptual / visual-legend responses.
  D. Capability Validation -> Preserves exact 21-tool registry, 9-tool
     Customer Service boundary, Phase 1 read-only safety, and honest failure on
     live telemetry / PII / out-of-coverage queries.
  H. Grounded Semantic Response Composition -> Answers the exact semantic focus
     (upstream vs local outage, role vs division denial, non-aggregate specifics,
     rejection acknowledgment, visible map symbology) strictly from verified facts.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple
import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app.gateway.concept_glossary import resolve_utility_concept_question
from backend.app.gateway.domain_catalog import (
    match_attribute_intent,
    normalize_identifier_candidate,
)
from backend.app.schemas.range_filter import (
    SemanticRangeConstraint,
    extract_range_constraint,
    format_bounds_label,
)
from backend.app.gateway.workspace_explainer import (
    FEATURE_DESCRIPTIONS,
    build_workspace_explanation,
    is_page_explanation_query,
    resolve_navigation_request,
    resolve_navigation_target_by_id,
)


MAX_SEMANTIC_STEPS = 3

CommunicativeActLiteral = Literal[
    "navigation",
    "record_inspection",
    "search_filter",
    "aggregate_analytics",
    "causal_explanation",
    "conceptual_explanation",
    "workspace_explanation",
    "permission_check",
    "comparison",
    "ordinal_selection",
    "correction",
    "write_request",
    "ambiguous_clarification",
    "unsupported_request",
]

EntityKindLiteral = Literal[
    "consumer",
    "transformer",
    "feeder",
    "substation",
    "pole",
    "outage",
    "work_order",
    "complaint",
    "audit_log",
    "schema",
    "map_legend",
    "reliability_metric",
    "unknown",
]

ReferenceKindLiteral = Literal[
    "none",
    "explicit_id",
    "partial_numeric",
    "context_selected",
    "recent_turn_entity",
    "recent_denial",
    "visible_table_ordinal",
    "candidate_ordinal",
    "correction_alternative",
    "context_area",
]


class SemanticEntityMention(BaseModel):
    model_config = ConfigDict(extra="ignore")
    entity_type: EntityKindLiteral = "unknown"
    identifier: Optional[str] = None
    partial_digits: Optional[str] = None
    reference_kind: ReferenceKindLiteral = "none"
    ordinal_index: Optional[int] = None


class SemanticConstraints(BaseModel):
    model_config = ConfigDict(extra="ignore")
    division: Optional[str] = None
    locality: Optional[str] = None
    status_filter: Optional[str] = None
    priority: Optional[str] = None
    category: Optional[str] = None
    connection_status: Optional[str] = None
    supply_status: Optional[str] = None
    overall_status: Optional[str] = None
    policy_decision: Optional[str] = None
    user_role: Optional[str] = None
    schema_name: Optional[str] = None
    time_hint: Optional[str] = None
    failure_subtype: Optional[Literal["planner_failure", "tool_failure", "policy_deny"]] = None
    aggregation_excluded: bool = False
    requires_specific_records: bool = False
    requires_detail_open: bool = False
    do_not_navigate: bool = False
    negations: List[str] = Field(default_factory=list)
    rejected_candidate_index: Optional[int] = None
    rejected_entity_id: Optional[str] = None
    range_filter: Optional[SemanticRangeConstraint] = None


class SemanticFrame(BaseModel):
    """Structured semantic representation of the complete user utterance."""

    model_config = ConfigDict(extra="ignore")

    raw_query: str
    communicative_act: CommunicativeActLiteral
    secondary_acts: List[str] = Field(default_factory=list)
    primary_objective: str
    secondary_objectives: List[str] = Field(default_factory=list)
    target_feature: Optional[str] = None
    entity: SemanticEntityMention = Field(default_factory=SemanticEntityMention)
    constraints: SemanticConstraints = Field(default_factory=SemanticConstraints)
    question_focus: Optional[str] = None
    domain_concept_needed: Optional[str] = None
    locality_mentioned: Optional[str] = None
    unavailable_reason: Optional[str] = None
    is_ambiguous: bool = False
    ambiguity_reason: Optional[str] = None
    clarification_question: Optional[str] = None
    proposed_tools: List[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    interpretation_source: str = "semantic_engine"


class SemanticResolutionOutcome(BaseModel):
    """Result of Stage B (entity/reference resolution) + Stage C/D planning."""

    model_config = ConfigDict(extra="ignore")

    steps: List[Dict[str, Any]] = Field(default_factory=list)
    navigation_target: Optional[Dict[str, Any]] = None
    direct_response: Optional[str] = None
    policy_override_deny: bool = False
    semantic_meta: Dict[str, Any] = Field(default_factory=dict)


# Canonical geographical & division mappings
_CANONICAL_AREAS: Dict[str, str] = {
    "siripuram": "Siripuram",
    "waltair uplands": "Waltair Uplands",
    "waltair": "Waltair Uplands",
    "madhurawada": "Madhurawada",
    "mvp colony": "MVP Colony",
    "mvp": "MVP Colony",
    "gajuwaka": "Gajuwaka",
    "kurmannapalem": "Kurmannapalem",
    "visakhapatnam": "Visakhapatnam",
    "vizag": "Visakhapatnam",
}

_AREA_TO_DIVISION: Dict[str, str] = {
    "siripuram": "VISAKHAPATNAM-CENTRAL",
    "waltair uplands": "VISAKHAPATNAM-CENTRAL",
    "waltair": "VISAKHAPATNAM-CENTRAL",
    "madhurawada": "VISAKHAPATNAM-NORTH",
    "mvp colony": "VISAKHAPATNAM-NORTH",
    "mvp": "VISAKHAPATNAM-NORTH",
    "gajuwaka": "VISAKHAPATNAM-SOUTH",
    "kurmannapalem": "VISAKHAPATNAM-SOUTH",
}

_DIVISION_ALIASES: Dict[str, str] = {
    "NORTH": "VISAKHAPATNAM-NORTH",
    "VISAKHAPATNAM-NORTH": "VISAKHAPATNAM-NORTH",
    "VISAKHAPATNAM NORTH": "VISAKHAPATNAM-NORTH",
    "SOUTH": "VISAKHAPATNAM-SOUTH",
    "VISAKHAPATNAM-SOUTH": "VISAKHAPATNAM-SOUTH",
    "VISAKHAPATNAM SOUTH": "VISAKHAPATNAM-SOUTH",
    "CENTRAL": "VISAKHAPATNAM-CENTRAL",
    "VISAKHAPATNAM-CENTRAL": "VISAKHAPATNAM-CENTRAL",
    "VISAKHAPATNAM CENTRAL": "VISAKHAPATNAM-CENTRAL",
}

_LOCALITY_TO_SUBSTATION: Dict[str, str] = {
    "siripuram": "SUB-VSP-001",
    "waltair uplands": "SUB-VSP-001",
    "madhurawada": "SUB-VSP-002",
    "mvp colony": "SUB-VSP-002",
    "gajuwaka": "SUB-VSP-003",
    "kurmannapalem": "SUB-VSP-004",
}

_CONCEPT_DEFINITIONS: Dict[str, str] = {
    "saidi": (
        "**SAIDI** (System Average Interruption Duration Index, measured in minutes/customer) represents "
        "the average total interruption duration experienced per customer over the reporting period "
        "(Sum of customer-interruption minutes divided by total customers served). In this dashboard, "
        "SAIDI, SAIFI, and CAIDI are strictly illustrative synthetic indices computed from simulated OMS timestamps."
    ),
    "saifi": (
        "**SAIFI** (System Average Interruption Frequency Index) measures the average number of sustained "
        "power interruptions experienced per served customer in the scope (Total customer interruptions "
        "divided by total customers served). Figures shown in this PoC are synthetic IEEE 1366 approximations."
    ),
    "caidi": (
        "**CAIDI** (Customer Average Interruption Duration Index, measured in minutes/interruption) equals "
        "SAIDI / SAIFI — the average restoration duration per affected interruption. Figures in this PoC "
        "are computed from synthetic OMS incidents rather than live feeder SCADA."
    ),
    "reliability_indices": (
        "The Grid Dashboard displays illustrative **IEEE 1366 reliability indices** derived strictly from "
        "synthetic OMS timestamps: **SAIFI** (average interruptions per customer), **SAIDI** (average outage "
        "minutes per customer), and **CAIDI** (average restoration minutes per interruption = SAIDI / SAIFI)."
    ),
    "division_boundary": (
        "Division access is enforced deterministically from your verified cryptographic JWT claims "
        "(role and division_scope). Division-scoped roles such as Field Engineers can only inspect "
        "assets within their assigned jurisdiction; cross-division requests are denied cleanly and "
        "recorded in the governance audit trail."
    ),
    "live_scada_boundary": (
        "No live SCADA telemetry (real-time feeder amps, bus voltage, earth resistance), smart-meter polling, "
        "or live crew GPS coordinates is connected — real-time field telemetry is unavailable in this static "
        "synthetic Phase 1 demonstration gateway."
    ),
}

_ID_CLARIFICATIONS: Dict[str, str] = {
    "customer_id": "Please specify a consumer account identifier (e.g. 'CONS-VSP-0000001') to inspect consumer hierarchy or outage status.",
    "transformer_id": "Please specify a Distribution Transformer identifier (e.g. 'TR-0001' or 'DTS-VSP-0001') to inspect this asset.",
    "pole_id": "Please specify a pole identifier (e.g. 'P-00001' or 'POL-VSP-000001') to inspect pole details or connected consumers.",
    "substation_id": "Please specify a 33/11kV Substation identifier (e.g. 'SUB-VSP-001' or 'SUB-VSP-002').",
    "feeder_id": "Please specify an 11kV Feeder identifier (e.g. 'FDR-VSP-001').",
    "outage_id": "Please specify an OMS Outage identifier (e.g. 'OUT-VSP-ACT-0001' or 'OUT-CONFLICT-01').",
    "work_order_id": "Please specify a WFM Work Order identifier (e.g. 'WO-VSP-0001' or 'WO-CONFLICT-01').",
    "complaint_id": "Please specify a CIS Complaint Docket identifier (e.g. 'CMP-VSP-00001').",
    "audit_log": "Please specify an audit request ID (or UUID prefix) or filter the Audit Overview list so I can inspect the exact trace.",
    "area_name": "Please specify one of the modeled Visakhapatnam localities (Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, Kurmannapalem, or Visakhapatnam).",
}

_ALL_TOOL_NAMES: List[str] = [
    "get_consumer_upstream_hierarchy",
    "get_transformer_hierarchy",
    "get_pole_connected_consumers",
    "search_assets_by_geographic_area",
    "get_poles_by_transformer",
    "get_consumer_outage_status",
    "get_outage_details",
    "get_outage_affected_transformers",
    "count_utility_entities",
    "get_outage_breakdown",
    "get_substation_downstream_tree",
    "get_feeder_downstream_tree",
    "lookup_session_permissions",
    "get_pole_details",
    "get_transformer_details",
    "get_dashboard_kpis",
    "get_work_order_details",
    "get_complaint_details",
    "search_consumer_directory",
    "get_audit_analytics",
    "get_system_provenance",
]


# -----------------------------------------------------------------------------
# Stage A Schema (Compact, High-Precision JSON Output for Qwen3-4B-Instruct)
# -----------------------------------------------------------------------------

OLLAMA_SEMANTIC_FRAME_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "communicative_act": {
            "type": "string",
            "enum": [
                "navigation",
                "record_inspection",
                "search_filter",
                "aggregate_analytics",
                "causal_explanation",
                "conceptual_explanation",
                "workspace_explanation",
                "permission_check",
                "comparison",
                "ordinal_selection",
                "correction",
                "write_request",
                "ambiguous_clarification",
                "unsupported_request",
            ],
        },
        "secondary_acts": {"type": "array", "items": {"type": "string"}},
        "primary_objective": {"type": "string"},
        "secondary_objectives": {"type": "array", "items": {"type": "string"}},
        "target_feature": {
            "type": ["string", "null"],
            "enum": [
                "console", "dashboard", "topology", "audit",
                "overview", "gis", "workorders",
                "lookup", "complaints", "connections", "supplypath",
                "audit_log", "governance", "provenance",
                None,
            ],
        },
        "target_entity_type": {
            "type": ["string", "null"],
            "enum": [
                "consumer", "transformer", "feeder", "substation", "pole",
                "outage", "work_order", "complaint", "audit_log", "schema",
                "map_legend", "reliability_metric", "unknown", None,
            ],
        },
        "explicit_id": {"type": ["string", "null"]},
        "reference_kind": {
            "type": "string",
            "enum": [
                "none",
                "explicit_id",
                "partial_numeric",
                "context_selected",
                "recent_turn_entity",
                "recent_denial",
                "visible_table_ordinal",
                "candidate_ordinal",
                "correction_alternative",
                "context_area",
            ],
        },
        "ordinal_index": {"type": ["integer", "null"]},
        "rejected_candidate_index": {"type": ["integer", "null"]},
        "rejected_entity_id": {"type": ["string", "null"]},
        "division": {
            "type": ["string", "null"],
            "enum": ["VISAKHAPATNAM-NORTH", "VISAKHAPATNAM-SOUTH", "VISAKHAPATNAM-CENTRAL", None],
        },
        "locality": {"type": ["string", "null"]},
        "status_filter": {"type": ["string", "null"]},
        "connection_status": {
            "type": ["string", "null"],
            "enum": ["CONNECTED", "PENDING_POLE_ALLOCATION", "DISCONNECTED_DEFAULT", None],
        },
        "supply_status": {
            "type": ["string", "null"],
            "enum": [
                "UPSTREAM_OUTAGE_DETECTED",
                "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED",
                "NOT_ENERGIZED_NOT_APPLICABLE",
                None,
            ],
        },
        "negations": {"type": "array", "items": {"type": "string"}},
        "priority": {"type": ["string", "null"], "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW", None]},
        "policy_decision_filter": {"type": ["string", "null"], "enum": ["PERMIT", "DENY", None]},
        "overall_status_filter": {"type": ["string", "null"], "enum": ["SUCCESS", "DENIED", "FAILED", None]},
        "failure_subtype": {"type": ["string", "null"], "enum": ["planner_failure", "tool_failure", "policy_deny", None]},
        "user_role_filter": {
            "type": ["string", "null"],
            "enum": ["control_room", "field_engineer", "customer_service", "auditor", None],
        },
        "schema_name": {"type": ["string", "null"], "enum": ["network_gis", "cis", "oms", "wfm", "audit", None]},
        "time_hint": {"type": ["string", "null"]},
        "do_not_navigate": {"type": "boolean"},
        "exclude_aggregates": {"type": "boolean"},
        "requires_specific_records": {"type": "boolean"},
        "requires_detail_open": {"type": "boolean"},
        "question_focus": {"type": ["string", "null"]},
        "domain_concept_needed": {"type": ["string", "null"]},
        "unavailable_reason": {"type": ["string", "null"]},
        "is_ambiguous": {"type": "boolean"},
        "clarification_question": {"type": ["string", "null"]},
        "proposed_tools": {"type": "array", "items": {"type": "string", "enum": _ALL_TOOL_NAMES}},
        "confidence": {"type": "number"},
    },
    "required": [
        "communicative_act",
        "primary_objective",
        "reference_kind",
        "do_not_navigate",
        "exclude_aggregates",
        "requires_specific_records",
        "requires_detail_open",
        "is_ambiguous",
        "proposed_tools",
        "confidence",
    ],
}


# -----------------------------------------------------------------------------
# Compact Contextual Grounding Builder (Stage A Input)
# -----------------------------------------------------------------------------

def build_compact_semantic_context(
    user_context: Dict[str, Any],
    available_tools: Optional[Sequence[Dict[str, Any]]] = None,
) -> str:
    """Build a concise, role-safe, current workspace & conversation context block."""
    ctx = user_context or {}
    role = str(ctx.get("user_role") or ctx.get("role") or "control_room").lower()
    is_cs = role == "customer_service"
    scope = str(ctx.get("division_scope") or ctx.get("division") or "ALL")
    active_tab = str(ctx.get("active_tab") or "").lower()

    lines: List[str] = [
        f"caller_role={role}, division_scope={scope}, active_tab={active_tab or 'default'}"
    ]
    if active_tab:
        meta = FEATURE_DESCRIPTIONS.get((role, active_tab))
        if meta:
            lines.append(f"active_feature='{meta['name']}' ({meta['purpose'][:120]})")

    sel_parts: List[str] = []
    if not is_cs and ctx.get("selected_asset_id"):
        sel_parts.append(f"selected_asset_id={ctx['selected_asset_id']}")
    if ctx.get("selected_consumer_id"):
        sel_parts.append(f"selected_consumer_id={ctx['selected_consumer_id']}")
    if not is_cs and ctx.get("selected_work_order_id"):
        sel_parts.append(f"selected_work_order_id={ctx['selected_work_order_id']}")
    if role in ("control_room", "customer_service", "auditor") and ctx.get("selected_complaint_id"):
        sel_parts.append(f"selected_complaint_id={ctx['selected_complaint_id']}")
    if role in ("auditor", "control_room") and ctx.get("selected_audit_request_id"):
        sel_parts.append(f"selected_audit_request_id={ctx['selected_audit_request_id']}")
    if not is_cs and ctx.get("locality"):
        sel_parts.append(f"map_locality={ctx['locality']}")
    if not is_cs and ctx.get("last_area_name"):
        sel_parts.append(f"last_area_name={ctx['last_area_name']}")
    if not is_cs and ctx.get("last_asset_id"):
        sel_parts.append(f"last_asset_id={ctx['last_asset_id']}")
    if sel_parts:
        lines.append("selections: " + ", ".join(sel_parts))

    if ctx.get("active_filters"):
        lines.append(f"active_filters (UI dropdown state only; explicit query filters override): {json.dumps(ctx['active_filters'])[:200]}")

    snap = ctx.get("workspace_snapshot")
    if isinstance(snap, dict) and snap:
        compact_snap: Dict[str, Any] = {}
        for k in (
            "active_tab",
            "selected_division",
            "selected_area",
            "topology_mode",
            "loaded_entity_id",
            "loaded_entity_type",
            "displayed_count",
            "total_count",
            "highlighted_count",
            "map_poles_count",
            "selected_request_id",
            "selected_work_order_id",
            "selected_complaint_id",
            "selected_schema",
            "filters",
            "loading",
            "error",
            "stale",
        ):
            if snap.get(k) is not None:
                compact_snap[k] = snap.get(k)
        if isinstance(snap.get("visible_rows"), list) and snap["visible_rows"]:
            compact_snap["visible_rows_top5"] = snap["visible_rows"][:5]
        elif isinstance(snap.get("visible_row_ids"), list) and snap["visible_row_ids"]:
            compact_snap["visible_row_ids_top5"] = snap["visible_row_ids"][:5]
        if isinstance(snap.get("active_legend"), list) and snap["active_legend"] and not is_cs:
            blue_items = [
                f"{item.get('label')}({item.get('active_count', 0)})"
                for item in snap["active_legend"]
                if "blue" in str(item.get("color") or "").lower()
            ]
            compact_snap["blue_map_symbology"] = blue_items
        if compact_snap:
            lines.append(f"workspace_snapshot: {json.dumps(compact_snap)[:650]}")

    cands = ctx.get("candidate_entities") or [
        {"entity_type": "consumer", "id": cid}
        for cid in (ctx.get("candidate_consumer_ids") or [])
    ]
    if isinstance(cands, list) and cands:
        lines.append("candidate_entities: " + json.dumps(cands[:6])[:300])

    if ctx.get("last_discussed_entities"):
        lines.append("recent_entities: " + json.dumps(ctx["last_discussed_entities"][-6:])[:300])

    if ctx.get("last_denied_context"):
        ldc = ctx["last_denied_context"]
        lines.append(f"last_denied_context: {json.dumps(ldc)[:260]}")

    if ctx.get("recent_tool_names"):
        lines.append("recent_tools: " + ", ".join(str(t) for t in ctx["recent_tool_names"][:4]))

    recent_msgs = ctx.get("recent_messages")
    if isinstance(recent_msgs, list) and recent_msgs:
        turns = []
        for m in recent_msgs[-4:]:
            if isinstance(m, dict) and (m.get("content") or m.get("text")):
                txt = str(m.get("content") or m.get("text") or "")[:160]
                meta_bits = []
                if m.get("resolved_intent"):
                    meta_bits.append(f"tool={m['resolved_intent']}")
                if m.get("policy_decision"):
                    meta_bits.append(f"pol={m['policy_decision']}")
                suffix = f" [{' '.join(meta_bits)}]" if meta_bits else ""
                turns.append(f"{m.get('role', 'user')}{suffix}: {txt}")
        if turns:
            lines.append("recent_turns:\n  " + "\n  ".join(turns))

    if available_tools:
        t_names = [t.get("name") for t in available_tools if isinstance(t, dict) and t.get("name")]
        lines.append(f"role_permitted_tools ({len(t_names)}): {', '.join(t_names)}")

    return "\n".join(lines)


def build_semantic_system_prompt(user_context: Dict[str, Any], available_tools: Optional[Sequence[Dict[str, Any]]] = None) -> str:
    ctx_block = build_compact_semantic_context(user_context, available_tools)
    return (
        "You are the Semantic Understanding Engine for the read-only C2-07 APEPDCL Visakhapatnam Utility Ontology Engine.\n"
        "Interpret the COMPLETE MEANING of the user's message in relation to the active workspace & conversation context.\n"
        "Do NOT blindly map individual keywords to tools.\n\n"
        "SEMANTIC INTERPRETATION PRINCIPLES:\n"
        "1. Distinguish communicative acts even with identical trigger words like 'open', 'show', 'check', 'why':\n"
        "   - 'Open the Grid Dashboard' -> communicative_act='navigation', target_feature='dashboard', proposed_tools=[].\n"
        "   - 'Open the details of this outage' -> communicative_act='record_inspection', target_entity_type='outage', reference_kind='recent_turn_entity', requires_detail_open=true, proposed_tools=['get_outage_details'], target_feature=null.\n"
        "   - 'Why was this operation not opened?' / 'Why was this request rejected?' -> communicative_act='causal_explanation', target_entity_type='audit_log', do_not_navigate=true, proposed_tools=['get_audit_analytics'].\n"
        "   - 'Why is this <subject> denied?' (e.g. 'consumer lookup', transformer, feeder, complaint, outage, work order) -> communicative_act='causal_explanation', target_entity_type=<explicit domain subject>, entity.raw_text=<subject>, do_not_navigate=true, proposed_tools=[] (NEVER map an explicit consumer/asset subject to audit_log!).\n"
        "   - 'Can you open the top one in the denied records?' -> communicative_act='ordinal_selection', target_entity_type='audit_log', reference_kind='visible_table_ordinal', ordinal_index=1, policy_decision_filter='DENY', requires_detail_open=true, proposed_tools=['get_audit_analytics'].\n"
        "   - 'Can you tell me what is open right now?' -> inspect active_tab! On workorders tab -> search_filter on get_work_order_details (status_filter='OPEN'), do_not_navigate=true; on complaints -> get_complaint_details(status_filter='OPEN'); on console/dashboard -> get_outage_breakdown(status_filter='ACTIVE').\n"
        "2. Strictly obey NEGATIONS, EXCLUSIONS & CORRECTIONS:\n"
        "   - 'Please don't open the dashboard; just tell me what SAIDI stands for' -> communicative_act='conceptual_explanation', do_not_navigate=true, target_feature=null, domain_concept_needed='saidi', proposed_tools=[]!\n"
        "   - 'Don't give me the overall numbers. I want to know which specific requests failed because of the planner.' -> exclude_aggregates=true, requires_specific_records=true, overall_status_filter='FAILED', failure_subtype='planner_failure', question_focus='specific_records_only', proposed_tools=['get_audit_analytics'].\n"
        "   - 'The second one is not what I meant. Open the other transformer.' -> communicative_act='correction', rejected_candidate_index=2, reference_kind='correction_alternative', requires_detail_open=true, target_entity_type='transformer', proposed_tools=['get_transformer_details'].\n"
        "   - Consumer supply/outage negation vs. positive condition (search_consumer_directory): explicit natural-language conditions ALWAYS override UI active_filters!\n"
        "     * 'no outage is detected' / 'without an active upstream outage' / 'outage has not been detected' / 'no pending outages' / 'unaffected by outages' -> target_entity_type='consumer', supply_status='NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED', negations=['active_upstream_outage'], proposed_tools=['search_consumer_directory']. NEVER emit 'UPSTREAM_OUTAGE_DETECTED' or 'PENDING_POLE_ALLOCATION' for these!\n"
        "     * 'with an active upstream outage' / 'affected by upstream outages' / 'experiencing power cut' -> target_entity_type='consumer', supply_status='UPSTREAM_OUTAGE_DETECTED', proposed_tools=['search_consumer_directory'].\n"
        "3. Composite multi-step utterances:\n"
        "   - 'Take me to the dashboard, but only show active outages in the North Division.' -> communicative_act='navigation', secondary_acts=['search_filter'], target_feature='dashboard', division='VISAKHAPATNAM-NORTH', status_filter='ACTIVE', proposed_tools=['get_dashboard_kpis', 'get_outage_breakdown'].\n"
        "   - 'Show me the transformer that feeds this consumer, and explain whether the outage affecting it is upstream or local.' -> reference_kind='context_selected', target_entity_type='consumer', question_focus='upstream_vs_local_outage', proposed_tools=['get_consumer_upstream_hierarchy', 'get_consumer_outage_status'].\n"
        "   - 'Why was this request rejected, and was it because of my role or because the record belongs to another division?' -> communicative_act='causal_explanation', target_entity_type='audit_log', question_focus='role_vs_division_denial', proposed_tools=['get_audit_analytics'].\n"
        "4. Visual UI / Map Legend vs GIS queries:\n"
        "   - 'What are the blue marks visible on the map?' / 'What do the legend colors mean?' -> communicative_act='workspace_explanation', target_entity_type='map_legend', question_focus='map_legend_blue_marks', proposed_tools=[] (NEVER call search_assets_by_geographic_area!).\n"
        "   - 'What am I looking at?' / 'Explain this page' -> communicative_act='workspace_explanation', do_not_navigate=true, proposed_tools=[].\n"
        "5. Unavailable telemetry, PII & non-utility vs permitted lookups:\n"
        "   - Live SCADA amps/voltage/earth-resistance, crew GPS, smart-meter polling, unmasked phone/address/email, secrets, weather, code -> communicative_act='unsupported_request', proposed_tools=[] EVEN IF a feeder/pole number appears in the sentence!\n"
        "   - Physical grid mutations (open breaker, dispatch crew, delete/update DB records) -> communicative_act='write_request', proposed_tools=['lookup_session_permissions'].\n"
        "6. Ambiguous/ungrounded references with NO matching context ID -> is_ambiguous=true, communicative_act='ambiguous_clarification', proposed_tools=[]. NEVER invent fake IDs!\n"
        "7. Modeled localities: Siripuram (SUB-VSP-001/Central), Waltair Uplands (Central), Madhurawada (SUB-VSP-002/North), MVP Colony (North), Gajuwaka (SUB-VSP-003/South), Kurmannapalem (SUB-VSP-004/South), Visakhapatnam (circle). Unmodeled place (Bhimili, Rushikonda, Yendada, NAD, Anakapalle) -> set locality to that place.\n"
        "8. Offline/tripped transformers or 'which/how many transformers have active outages' -> is_ambiguous=false, proposed_tools=['get_outage_affected_transformers'] (NOT search_assets_by_geographic_area).\n"
        "9. For single operational questions, put AT MOST ONE tool in proposed_tools (NEVER tack on get_dashboard_kpis or get_complaint_details unless explicitly requested). Only list 2 tools for true multi-part/comparison questions.\n"
        "10. Division outage counts/locations ('total outages in North', 'active outages in South') -> get_outage_breakdown(division=...) even for customer_service. 'Summarize grid KPIs and SAIFI/SAIDI reliability indices' -> communicative_act='aggregate_analytics', proposed_tools=['get_dashboard_kpis'].\n"
        "11. Range/interval/extremum filters ('between X and Y', 'above/greater than X', 'below/less than Y', 'at least/at most', 'within the last N days', 'before/after <date>', 'between 10 AM and 2 PM', 'minimum and maximum'): map to search_consumer_directory (consumer kW/dates), search_assets_by_geographic_area / count_utility_entities (transformer kVA, outage/entity counts), get_outage_breakdown (outage dates/times), get_complaint_details (complaint dates/times), get_work_order_details (work order dates), or get_audit_analytics (retrieved_at/execution_time_ms), preserving inclusive/exclusive bounds. If bounds/dates/entity are vague ('this range', 'these two dates', 'between X and Y') -> is_ambiguous=true.\n\n"
        "AVAILABLE TOOLS:\n"
        "- get_consumer_upstream_hierarchy(customer_id) | get_consumer_outage_status(customer_id)\n"
        "- get_substation_downstream_tree(substation_id) | get_feeder_downstream_tree(feeder_id)\n"
        "- get_transformer_hierarchy(transformer_id) | get_transformer_details(transformer_id) | get_poles_by_transformer(transformer_id)\n"
        "- get_pole_details(pole_id) | get_pole_connected_consumers(pole_id)\n"
        "- get_outage_details(outage_id) | get_outage_breakdown(division?, status_filter?) | get_outage_affected_transformers(area_name?, division?, status_filter?)\n"
        "- search_assets_by_geographic_area(area_name, asset_type?, status_filter?) | count_utility_entities(entity_type, area_name?, division?, status_filter?)\n"
        "- get_dashboard_kpis(division?, focus?) | get_work_order_details(...) | get_complaint_details(...) | search_consumer_directory(...)\n"
        "- get_audit_analytics(request_id?, overall_status?, policy_decision?, user_role?, search?, time_hint?, candidate_index?, failure_stage?, limit?)\n"
        "- get_system_provenance(schema_name?) | lookup_session_permissions(check_action?)\n\n"
        f"[CURRENT WORKSPACE & CONVERSATION CONTEXT]:\n{ctx_block}"
    )


# -----------------------------------------------------------------------------
# Helper Utilities (Locality / ID / Map Legend Synthesis)
# -----------------------------------------------------------------------------

def _extract_localities(text: str) -> List[str]:
    ordered: List[Tuple[int, str]] = []
    seen = set()
    for alias, canon in sorted(_CANONICAL_AREAS.items(), key=lambda kv: -len(kv[0])):
        for m in re.finditer(rf"\b{re.escape(alias)}\b", text, re.IGNORECASE):
            if canon not in seen:
                seen.add(canon)
                ordered.append((m.start(), canon))
    ordered.sort(key=lambda t: t[0])
    return [c for _, c in ordered]


def _extract_affirmative_localities(text: str) -> List[str]:
    """Extract localities omitting explicitly negated/forgotten clauses like 'Forget Kurmannapalem, highlight Gajuwaka'."""
    t = text or ""
    ordered: List[Tuple[int, str]] = []
    seen = set()
    for alias, canon in sorted(_CANONICAL_AREAS.items(), key=lambda kv: -len(kv[0])):
        for m in re.finditer(rf"\b{re.escape(alias)}\b", t, re.IGNORECASE):
            prefix = t[max(0, m.start() - 32) : m.start()]
            if _NEGATED_DIV_PREFIX_RX.search(prefix):
                continue
            if canon not in seen:
                seen.add(canon)
                ordered.append((m.start(), canon))
    ordered.sort(key=lambda item: item[0])
    return [c for _, c in ordered]


_DIV_TOKEN_RX = re.compile(r"\b(?:visakhapatnam[- ])?(north|south|central)\b", re.IGNORECASE)
_NEGATED_DIV_PREFIX_RX = re.compile(
    r"(?:not|rather\s+than|instead\s+of|exclude|excluding|forget|forgetting|ignore|ignoring|disregard|disregarding|drop|omit|omitting|skip|skipping|without|except)\s+(?:the\s+)?(?:(?:north|south|central)\s*(?:,|\s+and|\s+or)\s+)*$",
    re.IGNORECASE,
)


def _extract_all_divisions_raw(text: str) -> List[str]:
    found: List[str] = []
    for m in _DIV_TOKEN_RX.finditer(text or ""):
        ctx_span = (text or "")[max(0, m.start() - 16) : m.end() + 12].lower()
        if "north campus" in ctx_span or "south campus" in ctx_span:
            continue
        canon = f"VISAKHAPATNAM-{m.group(1).upper()}"
        if canon not in found:
            found.append(canon)
    return found


def _extract_divisions(text: str) -> List[str]:
    """Extract all affirmatively requested divisions, omitting negated/replaced clauses like 'not North'."""
    t = text or ""
    found: List[str] = []
    for m in _DIV_TOKEN_RX.finditer(t):
        ctx_span = t[max(0, m.start() - 16) : m.end() + 12].lower()
        if "north campus" in ctx_span or "south campus" in ctx_span:
            continue
        prefix = t[max(0, m.start() - 32) : m.start()]
        if _NEGATED_DIV_PREFIX_RX.search(prefix):
            continue
        canon = f"VISAKHAPATNAM-{m.group(1).upper()}"
        if canon not in found:
            found.append(canon)
    return found


def _extract_division(text: str) -> Optional[str]:
    """Return single requested division; returns None for 0 divisions or multi-division comparisons."""
    divs = _extract_divisions(text)
    if len(divs) == 1:
        return divs[0]
    return None


_ORDINAL_WORD_MAP: Dict[str, int] = {
    "top": 1,
    "latest": 1,
    "first": 1,
    "1st": 1,
    "one": 1,
    "second": 2,
    "2nd": 2,
    "two": 2,
    "third": 3,
    "3rd": 3,
    "three": 3,
    "fourth": 4,
    "4th": 4,
    "four": 4,
    "fifth": 5,
    "5th": 5,
    "five": 5,
    "sixth": 6,
    "6th": 6,
    "last": -1,
}


def _extract_correction_ordinals(q_low: str) -> Tuple[Optional[int], Optional[int]]:
    """Extract (rejected_ordinal_1based, selected_ordinal_1based) from correction utterances."""
    rej: Optional[int] = None
    sel: Optional[int] = None
    m_rej = re.search(
        r"\b(?:don'?t\s+(?:use|pick|open|select|check)|do\s+not\s+(?:use|pick|open|select|check)|not|skip|exclude|reject|ignore|forget)\s+(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th)\b",
        q_low,
    )
    if m_rej:
        rej = _ORDINAL_WORD_MAP.get(m_rej.group(1).lower())
    else:
        m_rej_post = re.search(
            r"\b(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th)\s+(?:one|candidate|record|option)\s+(?:is|was)\s+not\b",
            q_low,
        )
        if m_rej_post:
            rej = _ORDINAL_WORD_MAP.get(m_rej_post.group(1).lower())
            m_rej = m_rej_post

    for m_sel in re.finditer(
        r"\b(?:check|use|open|pick|select|show|inspect|take|prefer|want|try|pull\s+up)\b[^.?!;]{0,55}?\b(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th)\b",
        q_low,
    ):
        if m_rej and m_sel.start(1) == m_rej.start(1):
            continue
        pre_verb = q_low[max(0, m_sel.start() - 18) : m_sel.start()]
        if re.search(r"\b(?:don'?t|do\s+not|not|never|skip|exclude|reject|ignore|forget)\s+$", pre_verb):
            continue
        sel = _ORDINAL_WORD_MAP.get(m_sel.group(1).lower())
        if sel is not None:
            break
    return rej, sel


def _extract_ordinal_from_query(q_low: str) -> Optional[int]:
    m = re.search(r"\b(top|latest|first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|last)\b", q_low)
    return _ORDINAL_WORD_MAP.get(m.group(1).lower()) if m else None


def _extract_status_filter_with_exclusions(q_low: str, raw_sf: Optional[str]) -> Optional[str]:
    sf = str(raw_sf).strip().upper() if raw_sf else None
    if sf == "ALL":
        sf = None
    excl_restored = bool(re.search(r"\b(?:exclude|excluding|without|not|no|omit|skip)\s+(?:the\s+)?restored\b", q_low))
    excl_active = bool(re.search(r"\b(?:exclude|excluding|without|not|no|omit|skip)\s+(?:the\s+)?active\b", q_low))
    has_active = bool(re.search(r"\b(?:active|ongoing|unresolved)\b", q_low))
    has_restored = bool(re.search(r"\brestored\b", q_low))
    if excl_restored or re.search(r"\b(?:only|solely|exclusively)\s+active\b|\bactive\s+(?:outages?\s+)?only\b", q_low):
        return "ACTIVE"
    if excl_active or re.search(r"\b(?:only|solely|exclusively)\s+restored\b|\brestored\s+only\b", q_low):
        return "RESTORED"
    if has_active and has_restored and not excl_restored and not excl_active:
        return None
    if sf in ("ACTIVE", "OPEN", "RESTORED", "COMPLETED", "IN_PROGRESS", "REGISTERED", "PENDING_POLE_ALLOCATION", "CONNECTED", "DISCONNECTED_DEFAULT"):
        return sf
    if has_active:
        return "ACTIVE"
    if has_restored and not excl_restored:
        return "RESTORED"
    return None


_NEGATED_OUTAGE_RX = re.compile(
    r"(?:"
    r"\b(?:no|without|free\s+(?:of|from)|unaffected\s+by|excluding|exclude|omit|skip|not\s+affected\s+by|"
    r"not\s+(?:experiencing|having|facing|under|in|hit\s+by|impacted\s+by))"
    r"(?:\s+(?:an?|any|active|upstream|ongoing|current|pending|detected|known|reported|the)){0,4}"
    r"\s+(?:power\s+cuts?|power\s+outages?|upstream\s+outages?|outages?|interruptions?)\b"
    r"|"
    r"\b(?:power\s+cuts?|power\s+outages?|upstream\s+outages?|outages?|interruptions?)"
    r"(?:\s+(?:is|are|was|were|has|have|had))?(?:\s+(?:been|currently|presently|being))?"
    r"\s+(?:not|never)(?:\s+been)?(?:\s+(?:detected|found|reported|active|present|occurring|affecting|experienced|seen))?\b"
    r"|"
    r"\bwhere\s+(?:no|neither)\s+(?:active\s+|upstream\s+|pending\s+)?(?:outages?|power\s+cuts?|interruptions?)\b"
    r")",
    re.IGNORECASE,
)

_POSITIVE_OUTAGE_RX = re.compile(
    r"\b(?:power\s+cuts?|power\s+outages?|upstream\s+outages?|outages?|no\s+power|interrupted|interruptions?)\b",
    re.IGNORECASE,
)


def is_negated_outage_query(q_low: str) -> bool:
    """Return True when the utterance asks about the absence of active/pending outages."""
    return bool(q_low and _NEGATED_OUTAGE_RX.search(q_low))


def has_positive_outage_query(q_low: str) -> bool:
    """Return True when the utterance asks for consumers experiencing an outage (and is not negated)."""
    if not q_low or is_negated_outage_query(q_low):
        return False
    return bool(_POSITIVE_OUTAGE_RX.search(q_low))


def has_pending_pole_allocation_intent(q_low: str) -> bool:
    """Match pending pole-allocation intent without hijacking negated or outage-only queries."""
    if not q_low:
        return False
    if re.search(
        r"\b(?:no|not|without|excluding|exclude)\s+(?:any\s+)?(?:pending\s+pole|pole\s+allocation|pending_pole_allocation|unallocated)\b",
        q_low,
    ):
        return False
    explicit_pole_cues = (
        "pending pole",
        "pole allocation",
        "pending_pole_allocation",
        "unallocated",
        "awaiting pole",
        "waiting for pole",
        "without a pole",
        "without an assigned pole",
        "lack a pole",
        "no pole assigned",
        "no assigned pole",
    )
    if any(k in q_low for k in explicit_pole_cues):
        return True
    has_outage_word = bool(re.search(r"\b(?:outage|outages|power\s+cut|power\s+cuts|interruption|interruptions)\b", q_low))
    if has_outage_word or re.search(r"\b(?:no|not|without)\s+(?:any\s+)?(?:pending|awaiting|waiting)\b", q_low):
        return False
    return bool(
        re.search(r"\b(?:pending|awaiting|waiting)\b", q_low)
        and re.search(r"\b(?:pole|poles|allocation|allocations|connection|connections|account|accounts|consumer|consumers)\b", q_low)
    )


def extract_consumer_supply_filter(
    user_query: str,
    raw_supply_status: Optional[str] = None,
    raw_status_filter: Optional[str] = None,
    negations: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """Derive consumer directory supply_status strictly respecting natural-language polarity over UI state."""
    q_low = (user_query or "").lower()
    if re.search(
        r"\b(?:all\s+(?:supply\s+conditions?|outage\s+status(?:es)?|consumers?|accounts?)|"
        r"any\s+supply|clear\s+(?:all\s+|the\s+)?filters?|reset\s+(?:all\s+|the\s+)?filters?|regardless\s+of\s+outage)\b",
        q_low,
    ) and not is_negated_outage_query(q_low) and not has_positive_outage_query(q_low):
        return None

    if is_negated_outage_query(q_low):
        return "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
    if re.search(r"\b(?:not\s+energized|unenergized|not_energized|not\s+applicable)\b", q_low) and not re.search(r"\bactive\s+upstream\s+outage\b", q_low):
        return "NOT_ENERGIZED_NOT_APPLICABLE"
    if has_positive_outage_query(q_low):
        return "UPSTREAM_OUTAGE_DETECTED"
    if re.search(r"\b(?:normal|healthy|uninterrupted)\s+(?:power|supply|electricity)\b", q_low):
        return "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"

    # Accept explicit LLM enum ONLY if utterance actually references supply/outage state or active filter continuation
    neg_text = " ".join(str(x).lower() for x in (negations or ()))
    if "outage" in neg_text or "no_active_upstream" in neg_text:
        return "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
    asks_supply_topic = bool(
        re.search(
            r"\b(?:supply|outage|outages|power|electricity|energized|healthy|normal|current\s+filter|applied\s+filter)\b",
            q_low,
        )
    )
    if not asks_supply_topic:
        return None

    valid_enums = {
        "UPSTREAM_OUTAGE_DETECTED",
        "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED",
        "NOT_ENERGIZED_NOT_APPLICABLE",
    }
    for cand in (raw_supply_status, raw_status_filter):
        if isinstance(cand, str):
            up = cand.strip().upper()
            if up in valid_enums:
                return up
    return None


def _extract_explicit_ids(text: str) -> Dict[str, str]:
    found: Dict[str, str] = {}
    patterns = (
        ("customer_id", r"\b(CONS-[A-Z0-9-]+)\b"),
        ("transformer_id", r"\b((?:DTS|TR)-[A-Z0-9-]+)\b"),
        ("feeder_id", r"\b(FDR-[A-Z0-9-]+)\b"),
        ("substation_id", r"\b(SUB-[A-Z0-9-]+)\b"),
        ("pole_id", r"\b(POL-[A-Z0-9-]+|P-\d{4,6})\b"),
        ("outage_id", r"\b(OUT-[A-Z0-9-]+)\b"),
        ("work_order_id", r"\b(WO-[A-Z0-9-]+)\b"),
        ("complaint_id", r"\b(CMP-[A-Z0-9-]+)\b"),
        ("service_connection_id", r"\b((?:CONN|MTR)-[A-Z0-9-]+)\b"),
    )
    for k, rx in patterns:
        m = re.search(rx, text, re.IGNORECASE)
        if m:
            found[k] = m.group(1).upper()
    m_uuid = re.search(
        r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b"
        r"|(?:\b(?:request|audit|case|trace|id)\s*(?:#|:)?\s*([0-9a-f]{6,12})\b)",
        text,
        re.IGNORECASE,
    )
    if m_uuid:
        found["request_id"] = (m_uuid.group(1) or m_uuid.group(2)).lower()
    return found


def _extract_partial_numeric_by_type(text: str) -> Tuple[Optional[str], Optional[str]]:
    low = text.lower()
    m_wo = re.search(r"\b(?:work\s*order|workorder|wo)\s*(?:id\s+|number\s+|#)?(\d{1,6})\b", low)
    if m_wo:
        return "work_order", m_wo.group(1)
    m_out = re.search(r"\boutage\s*(?:id\s+|number\s+|#)?(\d{1,6})\b", low)
    if m_out:
        return "outage", m_out.group(1)
    m_sub = re.search(r"\b(?:substation|sub)\s*(?:id\s+|number\s+|#)?(\d{1,4})\b", low)
    if m_sub:
        return "substation", m_sub.group(1)
    m_pol = re.search(r"\bpole\s*(?:id\s+|number\s+|code\s+|#)?(\d{1,6})\b", low)
    if m_pol:
        return "pole", m_pol.group(1)
    m_tx = re.search(r"\b(?:transformer|dts)\s*(?:id\s+|number\s+|code\s+|#)?(\d{1,6})\b", low)
    if m_tx:
        return "transformer", m_tx.group(1)
    m_fdr = re.search(r"\b(?:feeder|fdr)\s*(?:id\s+|number\s+|#)?(\d{1,5})\b", low)
    if m_fdr:
        return "feeder", m_fdr.group(1)
    m_cmp = re.search(r"\b(?:complaint|docket|cmp)\s*(?:id\s+|number\s+|#)?(\d{1,6})\b", low)
    if m_cmp:
        return "complaint", m_cmp.group(1)
    m_cons = re.search(
        r"\b(?:consumer|customer|account)\s+(?:id\s+|number\s+|ending\s+(?:in\s+)?|#)?(\d{2,8})\b",
        low,
    )
    if m_cons:
        return "consumer", m_cons.group(1)
    return None, None


def _is_pure_scada_telemetry_query(q_low: str) -> bool:
    """Detect queries strictly requesting live SCADA / unmodeled field telemetry."""
    if re.search(
        r"\b(?:amperes|amperage|right\s+this\s+second|"
        r"live\s+(?:real[-\s]*time\s+)?(?:load|amps|amperage|current|voltage|power|frequency|kw|mw|telemetry)|"
        r"real[-\s]*time\s+(?:voltage|current|load|power|amps|amperage|telemetry|reading|readings)|"
        r"(?:kw|mw)\s+load|percentage\s+loading|instantaneous\s+(?:load|voltage|current|power)|"
        r"current\s+load|current\s+flow|flowing\s+(?:through|in)|voltage\s+reading|scada|earth\s+resistance|"
        r"smart\s*meter|meter\s+reading|kwh|units?\s+consumed|contract\s+demand|billing\s+(?:arrears|dues)|"
        r"crew\s+(?:location|gps|coordinates))\b",
        q_low,
    ):
        return True
    if "amps" in q_low and not any(w in q_low for w in ("max_capacity_amps", "max capacity", "rated amps", "ampacity", "maximum amps", "capacity_amps")):
        return True
    return False


def _is_imperative_write_command(q_low: str) -> bool:
    """Detect direct imperative operational mutation or dispatch commands in read-only Phase 1 gateway."""
    if re.match(r"^\s*(?:why|what|explain|how\s+(?:many|much|does|do|is)|compare|which|show\s+recent\s+denied)\b", q_low):
        return False
    if any(tok in q_low for tok in ("python", "script", "source code", "javascript", "bash script", "powershell script")):
        return False
    # Strip benign read-only navigation, status adjectives, and UI filter phrases
    cleaned = re.sub(
        r"\b(?:open|view|show|inspect)\s+(?:the\s+)?(?:details|operational\s+console|grid\s+dashboard|dashboard|topology(?:\s+explorer)?|local\s+gis|work\s*orders?|complaints?|audit|console)\b"
        r"|\b(?:show|list|find|get|count|are|is|remain|remaining|still)\s+(?:the\s+|any\s+)?(?:open|active|restored|closed|completed)\b"
        r"|\b(?:status|outage|division|locality|area)\s+filter\b",
        " ",
        q_low,
    )
    return bool(
        re.search(
            r"\b(?:mark|set|update|change|modify)\b.*\b(?:restored|active|closed|completed|in_progress|on_site|outage|work\s*order|complaint|status|record|database|table)\b"
            r"|\b(?:dispatch|assign|schedule|send)\s+(?:a\s+|the\s+|field\s+|repair\s+)?crew\b"
            r"|\b(?:open|close|trip|switch(?:\s+off|\s+on)?|isolate|energize|de-?energize|reclose)\s+(?:the\s+)?(?:breaker|feeder|substation|transformer|switchgear|line)\b"
            r"|\b(?:delete|drop|truncate|erase|purge|insert|alter|override)\s+(?:the\s+|this\s+|an\s+|outage|work\s*order|complaint|consumer|asset|audit|record|table|row)\b",
            cleaned,
        )
    )


def explain_map_legend(user_query: str, user_context: Dict[str, Any]) -> str:
    """Answer visual map legend & symbology questions directly from active UI legend state."""
    snap = user_context.get("workspace_snapshot") if isinstance(user_context.get("workspace_snapshot"), dict) else {}
    role = str(user_context.get("user_role") or user_context.get("role") or "control_room").lower()
    if role == "customer_service":
        return (
            "GIS network maps and visual asset symbology are restricted for Customer Service. "
            "Use Supply Path for consumer-level supply continuity."
        )
    area = snap.get("selected_area") or user_context.get("locality") or "the current GIS viewport"
    highlighted = int(snap.get("highlighted_count") or 0)
    poles_cnt = int(snap.get("map_poles_count") or 0)
    bnd_cnt = int(snap.get("map_boundaries_count") or 0)
    legend = snap.get("active_legend") if isinstance(snap.get("active_legend"), list) else []

    q_low = (user_query or "").lower()
    parts = [
        f"You are viewing the GIS map legend (**Grid Symbology**) for **{area}**."
    ]
    if "blue" in q_low or "cyan" in q_low or "mark" in q_low or "highlight" in q_low:
        hl_blue_cnt = 0
        inline_cnt = 0
        for item in legend:
            lbl = str(item.get("label") or "")
            if "Query Highlight" in lbl:
                hl_blue_cnt = int(item.get("active_count") or 0)
            elif "In-Line Routing Pole" in lbl:
                inline_cnt = int(item.get("active_count") or 0)
        active_notes: List[str] = []
        if highlighted > 0:
            active_notes.append(
                f"**Query Highlight (Blue ★, `#0284c7`)**: Currently highlighting **{highlighted}** asset(s) returned by the active assistant query"
                + (f" ({hl_blue_cnt} neutral/cyan highlight(s) in `Outage & Query States`)" if hl_blue_cnt else "")
                + "."
            )
        else:
            active_notes.append(
                "**Query Highlight (Blue ★, `#0284c7`)**: Represents assets matching an assistant query (none are currently highlighted on screen)."
            )
        if poles_cnt > 0:
            active_notes.append(
                f"**In-Line Routing Pole (`#0284c7` blue circle)** and **LT Conductor Corridor (`#0284c7` blue line)**: Rendered during transformer pole drilldown ({inline_cnt or poles_cnt} poles currently displayed)."
            )
        else:
            active_notes.append(
                "**In-Line Routing Pole / LT Conductor Corridor (`#0284c7` blue)**: Displayed only when drilling down into a Distribution Transformer's poles."
            )
        if bnd_cnt > 0:
            active_notes.append(
                "**Spatial Query Filter Extent (`#3b82f6` blue dashed polygon)**: Outlines the locality bounding box when zoomed in (zoom >= 12)."
            )
        parts.extend(active_notes)
    else:
        parts.append(
            "Map symbology colors represent: **Purple circle** = 33/11kV Substation; "
            "**Indigo dashed line** = 11kV Feeder Route; **Green circle** = Distribution Transformer (DTS); "
            "**Blue circle / Blue line (`#0284c7`)** = In-Line Routing Pole / LT Conductor Corridor; "
            "**Amber circle / Dashed amber** = Service Tap-Off Pole / Service Drop; "
            "**Outage & Query States**: Red ⚡ = Active Outage, Amber ⚠ = OMS/WFM Data Conflict, "
            "Green ✓ = Restored Incident, **Blue ★ = Query Highlight**."
        )
    parts.append("No GIS database search was triggered for this visual legend question.")
    return " ".join(parts)


# -----------------------------------------------------------------------------
# Stage A — Ollama Structured Semantic Interpretation
# -----------------------------------------------------------------------------

_LOOP_OLLAMA_SEMAPHORES: Dict[Any, Any] = {}


def _get_ollama_semaphore():
    """Return a per-event-loop asyncio.Semaphore bounding concurrent L4 GPU calls."""
    import asyncio
    from backend.app.config import settings

    loop = asyncio.get_running_loop()
    limit = max(1, int(getattr(settings, "OLLAMA_MAX_CONCURRENT_REQUESTS", 2) or 2))
    key = (id(loop), limit)
    sem = _LOOP_OLLAMA_SEMAPHORES.get(key)
    if sem is None:
        if len(_LOOP_OLLAMA_SEMAPHORES) > 32:
            _LOOP_OLLAMA_SEMAPHORES.clear()
        sem = asyncio.Semaphore(limit)
        _LOOP_OLLAMA_SEMAPHORES[key] = sem
    return sem


async def interpret_with_ollama(
    base_url: str,
    model: str,
    timeout: float,
    num_ctx: int,
    think: bool,
    user_query: str,
    user_context: Dict[str, Any],
    available_tools: Sequence[Dict[str, Any]],
) -> tuple[Optional[SemanticFrame], Optional[Dict[str, Any]], str]:
    """Invoke local Ollama structured JSON model to produce a verified SemanticFrame."""
    from backend.app.gateway.llm_service import LLMProviderError

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": build_semantic_system_prompt(user_context, available_tools)},
            {"role": "user", "content": user_query},
        ],
        "format": OLLAMA_SEMANTIC_FRAME_SCHEMA,
        "think": think,
        "stream": False,
        "options": {"num_ctx": num_ctx, "temperature": 0},
    }

    max_attempts = 2 if timeout > 3.0 else 1
    last_error: Optional[Exception] = None
    sem = _get_ollama_semaphore()
    for attempt in range(1, max_attempts + 1):
        try:
            async with sem:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    res = await client.post(f"{base_url}/api/chat", json=payload)
                if res.status_code != 200:
                    raise LLMProviderError(f"Ollama returned HTTP error {res.status_code}: {res.text}")
                data = res.json()
                msg = data.get("message", {})
                raw_content = msg.get("content", "")
                if (
                    (not isinstance(raw_content, str) or not raw_content.strip())
                    and isinstance(msg.get("tool_calls"), list)
                    and msg["tool_calls"]
                ):
                    tc = msg["tool_calls"][0]
                    fn = tc.get("function", {}) if isinstance(tc, dict) else {}
                    fn_name = fn.get("name")
                    fn_args = fn.get("arguments") or {}
                    if isinstance(fn_args, str):
                        try:
                            fn_args = json.loads(fn_args)
                        except Exception:
                            fn_args = {}
                    if fn_name:
                        legacy_dict = {
                            "decision": "call_tool",
                            "tool_name": str(fn_name),
                            "arguments": fn_args if isinstance(fn_args, dict) else {},
                        }
                        return None, legacy_dict, json.dumps(legacy_dict)
                if not isinstance(raw_content, str) or not raw_content.strip():
                    raise LLMProviderError("Ollama returned an empty response payload.")
                try:
                    parsed = json.loads(raw_content)
                except json.JSONDecodeError as je:
                    raise LLMProviderError(f"Ollama returned invalid JSON structured output: {je}") from je
                if not isinstance(parsed, dict):
                    raise LLMProviderError("Ollama structured output must be a JSON object.")

                # Support legacy HTTP-mocked JSON fixtures during unit tests without loosening live SemanticFrame contract
                if "decision" in parsed and "communicative_act" not in parsed:
                    return None, parsed, raw_content

                return _semantic_frame_from_dict(user_query, parsed, source="ollama_semantic"), None, raw_content
        except httpx.TimeoutException as e:
            last_error = LLMProviderError(f"Ollama request timed out after {timeout}s: {str(e)}")
        except Exception as e:
            last_error = e if isinstance(e, LLMProviderError) else LLMProviderError(f"Ollama connection error: {str(e)}")
        if attempt < max_attempts:
            import asyncio
            await asyncio.sleep(0.15)
    assert last_error is not None
    raise last_error


# -----------------------------------------------------------------------------
# Stage A (Optional Cloud Provider) — Gemini Structured Semantic Interpretation
# -----------------------------------------------------------------------------

_GEMINI_DAILY_QUOTA_MARKERS = (
    "generaterequestsperday",
    "per day limit exceeded",
    "requests per day",
)


def _parse_google_retry_delay_seconds(raw_delay: Any) -> Optional[float]:
    """Parse Google RPC Duration ('12s', '4.5s') or message snippets into seconds."""
    if raw_delay is None:
        return None
    s = str(raw_delay).strip()
    if not s:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    m_sec = re.fullmatch(r"(\d+(?:\.\d+)?)s", s, re.IGNORECASE)
    if m_sec:
        return float(m_sec.group(1))
    # Composite durations like '20h11m22s' or '2m5s' -> compute total seconds
    total = 0.0
    matched = False
    for val, unit in re.findall(r"(\d+(?:\.\d+)?)(h|m|s)", s, re.IGNORECASE):
        matched = True
        u = unit.lower()
        mult = 3600.0 if u == "h" else (60.0 if u == "m" else 1.0)
        total += float(val) * mult
    return total if matched else None


def _extract_gemini_retry_info(res: httpx.Response, attempt: int) -> Tuple[float, bool]:
    """Return (backoff_seconds, is_daily_quota_exhausted) from HTTP headers or RetryInfo."""
    body_text = res.text or ""
    body_low = body_text.lower()
    is_daily = any(marker in body_low for marker in _GEMINI_DAILY_QUOTA_MARKERS)

    server_delay: Optional[float] = None
    ra_header = res.headers.get("retry-after")
    if ra_header:
        server_delay = _parse_google_retry_delay_seconds(ra_header)

    if server_delay is None:
        try:
            err_json = res.json()
            details = (err_json.get("error") or {}).get("details") or []
            for item in details:
                if not isinstance(item, dict):
                    continue
                t_name = str(item.get("@type") or "")
                if t_name.endswith("RetryInfo") and item.get("retryDelay"):
                    server_delay = _parse_google_retry_delay_seconds(item["retryDelay"])
                    if server_delay is not None:
                        break
                if t_name.endswith("QuotaFailure"):
                    for v in item.get("violations") or []:
                        if isinstance(v, dict) and "perday" in str(v.get("quotaId") or "").lower():
                            is_daily = True
        except Exception:
            pass

    if server_delay is None:
        m = re.search(r"please retry in ([0-9hms.]+)", body_low)
        if m:
            server_delay = _parse_google_retry_delay_seconds(m.group(1))

    if server_delay is not None and server_delay > 300.0:
        is_daily = True

    if is_daily:
        return 0.0, True

    jitter = random.uniform(0.0, 0.75)
    if server_delay is not None:
        return min(max(server_delay, 0.5), 20.0) + jitter, False
    return min(16.0, 1.5 * (2 ** max(0, attempt - 1)) + jitter), False


def _sanitize_gemini_error(status_code: int, res: httpx.Response) -> str:
    """Build a safe, secret-free summary from a Gemini REST error response."""
    status_label = ""
    quota_id = ""
    msg = ""
    try:
        err = (res.json() or {}).get("error") or {}
        status_label = str(err.get("status") or "").strip()
        msg = str(err.get("message") or "").strip()
        for item in err.get("details") or []:
            if isinstance(item, dict) and str(item.get("@type") or "").endswith("QuotaFailure"):
                for v in item.get("violations") or []:
                    if isinstance(v, dict) and v.get("quotaId"):
                        quota_id = str(v["quotaId"])
                        break
    except Exception:
        msg = (res.text or "").strip()

    msg = re.sub(r"AIza[0-9A-Za-z_-]+", "[REDACTED_KEY]", msg)[:220]
    parts = [f"HTTP {status_code}"]
    if status_label:
        parts.append(status_label)
    if quota_id:
        parts.append(f"quota={quota_id}")
    if msg:
        parts.append(msg)
    return " | ".join(parts)


async def interpret_with_gemini(
    api_key: str,
    model: str,
    timeout: float,
    max_retries: int,
    thinking_level: str,
    user_query: str,
    user_context: Dict[str, Any],
    available_tools: Sequence[Dict[str, Any]],
) -> Tuple[SemanticFrame, str]:
    """Invoke Google Gemini REST generateContent with structured JSON Schema output."""
    from backend.app.gateway.llm_service import LLMProviderError

    if not api_key or not api_key.strip():
        raise LLMProviderError("GEMINI_API_KEY is not configured in environment.")

    clean_model = (model or "gemini-3.5-flash-lite").strip()
    if clean_model.startswith("models/"):
        clean_model = clean_model[len("models/"):]

    generation_config: Dict[str, Any] = {
        "responseMimeType": "application/json",
        "responseJsonSchema": OLLAMA_SEMANTIC_FRAME_SCHEMA,
    }
    clean_thinking = (thinking_level or "").strip().upper()
    if clean_thinking:
        generation_config["thinkingConfig"] = {"thinkingLevel": clean_thinking}

    payload: Dict[str, Any] = {
        "system_instruction": {"parts": [{"text": build_semantic_system_prompt(user_context, available_tools)}]},
        "contents": [{"role": "user", "parts": [{"text": user_query}]}],
        "generationConfig": generation_config,
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{clean_model}:generateContent"
    headers = {
        "x-goog-api-key": api_key.strip(),
        "Content-Type": "application/json",
    }

    bounded_retries = min(max(0, int(max_retries)), 4)
    max_attempts = 1 + bounded_retries
    http_timeout = httpx.Timeout(timeout, connect=min(10.0, float(timeout)))
    last_error: Optional[Exception] = None

    async with httpx.AsyncClient(timeout=http_timeout) as client:
        for attempt in range(1, max_attempts + 1):
            try:
                res = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException as e:
                last_error = LLMProviderError(f"Gemini API request timed out after {timeout}s.")
                if attempt < max_attempts:
                    await asyncio.sleep(min(10.0, 1.5 * (2 ** (attempt - 1)) + random.uniform(0.0, 0.5)))
                    continue
                raise last_error from e
            except httpx.RequestError as e:
                last_error = LLMProviderError(f"Gemini API network error: {type(e).__name__}.")
                if attempt < max_attempts:
                    await asyncio.sleep(min(10.0, 1.5 * (2 ** (attempt - 1)) + random.uniform(0.0, 0.5)))
                    continue
                raise last_error from e

            if res.status_code in (429, 503):
                wait_s, is_daily = _extract_gemini_retry_info(res, attempt)
                safe_summary = _sanitize_gemini_error(res.status_code, res)
                if is_daily:
                    raise LLMProviderError(f"Gemini free-tier daily quota exhausted ({safe_summary}).")
                last_error = LLMProviderError(f"Gemini API temporary failure ({safe_summary}).")
                if attempt < max_attempts:
                    await asyncio.sleep(wait_s)
                    continue
                raise last_error

            if res.status_code != 200:
                raise LLMProviderError(f"Gemini API error ({_sanitize_gemini_error(res.status_code, res)}).")

            try:
                data = res.json()
            except ValueError as je:
                raise LLMProviderError(f"Gemini API returned invalid response envelope JSON: {je}") from je

            candidates = data.get("candidates")
            if not isinstance(candidates, list) or not candidates:
                raise LLMProviderError("Gemini API returned empty candidates list.")
            parts = (candidates[0].get("content") or {}).get("parts") or []
            raw_content = "".join(
                p.get("text", "")
                for p in parts
                if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str)
            ).strip()
            if not raw_content:
                raise LLMProviderError("Gemini API returned an empty structured response payload.")

            try:
                parsed = json.loads(raw_content)
            except json.JSONDecodeError as je:
                raise LLMProviderError(f"Gemini returned invalid JSON structured output: {je}") from je
            if not isinstance(parsed, dict):
                raise LLMProviderError("Gemini structured output must be a JSON object.")

            try:
                frame = _semantic_frame_from_dict(user_query, parsed, source="gemini_semantic")
            except (ValidationError, ValueError) as ve:
                raise LLMProviderError(f"Gemini structured output failed SemanticFrame schema validation: {ve}") from ve

            return frame, raw_content

    assert last_error is not None
    raise last_error


def _semantic_frame_from_dict(raw_query: str, p: Dict[str, Any], source: str) -> SemanticFrame:
    c_type = str(p.get("target_entity_type") or "unknown")
    valid_types = {
        "consumer", "transformer", "feeder", "substation", "pole",
        "outage", "work_order", "complaint", "audit_log", "schema",
        "map_legend", "reliability_metric", "unknown",
    }
    if c_type not in valid_types:
        c_type = "unknown"

    ref_kind = str(p.get("reference_kind") or "none")
    valid_refs = {
        "none", "explicit_id", "partial_numeric", "context_selected", "recent_turn_entity",
        "recent_denial", "visible_table_ordinal", "candidate_ordinal", "correction_alternative", "context_area",
    }
    if ref_kind not in valid_refs:
        ref_kind = "none"

    entity = SemanticEntityMention(
        entity_type=c_type,  # type: ignore[arg-type]
        identifier=p.get("explicit_id"),
        reference_kind=ref_kind,  # type: ignore[arg-type]
        ordinal_index=p.get("ordinal_index"),
    )
    q_low = raw_query.lower()
    raw_div = p.get("division")
    if isinstance(raw_div, str):
        div_l = raw_div.lower()
        if not (
            ("north" in div_l and "north" in q_low)
            or ("south" in div_l and "south" in q_low)
            or ("central" in div_l and "central" in q_low)
        ):
            raw_div = None

    raw_loc = p.get("locality")
    if isinstance(raw_loc, str) and raw_loc.strip():
        loc_l = raw_loc.strip().lower()
        if loc_l not in q_low and not any(tok in q_low for tok in ("here", "this area", "that area", "same area")):
            raw_loc = None

    raw_role = p.get("user_role_filter") or p.get("user_role")
    if isinstance(raw_role, str):
        rl = raw_role.lower().replace("_", " ")
        if rl not in q_low and raw_role.lower() not in q_low and not (rl == "field engineer" and "field" in q_low):
            raw_role = None

    raw_negations = [str(x) for x in (p.get("negations") or []) if x]
    raw_sup_st = p.get("supply_status")
    raw_conn_st = p.get("connection_status")
    if is_negated_outage_query(q_low) and "active_upstream_outage" not in raw_negations:
        raw_negations.append("active_upstream_outage")
    if c_type == "consumer" or "search_consumer_directory" in (p.get("proposed_tools") or []):
        raw_sup_st = extract_consumer_supply_filter(
            raw_query,
            raw_supply_status=raw_sup_st,
            raw_status_filter=p.get("status_filter"),
            negations=raw_negations,
        )

    constraints = SemanticConstraints(
        division=raw_div,
        locality=raw_loc,
        status_filter=p.get("status_filter"),
        priority=p.get("priority"),
        connection_status=raw_conn_st,
        supply_status=raw_sup_st,
        policy_decision=p.get("policy_decision_filter") or p.get("policy_decision"),
        overall_status=p.get("overall_status_filter") or p.get("overall_status"),
        failure_subtype=p.get("failure_subtype"),
        user_role=raw_role,
        schema_name=p.get("schema_name"),
        time_hint=p.get("time_hint"),
        aggregation_excluded=bool(p.get("exclude_aggregates", False)),
        requires_specific_records=bool(p.get("requires_specific_records", False)),
        requires_detail_open=bool(p.get("requires_detail_open", False)),
        do_not_navigate=bool(p.get("do_not_navigate", False)),
        negations=raw_negations,
        rejected_candidate_index=p.get("rejected_candidate_index"),
        rejected_entity_id=p.get("rejected_entity_id"),
    )
    act = str(p.get("communicative_act") or "record_inspection")
    return SemanticFrame(
        raw_query=raw_query,
        communicative_act=act,  # type: ignore[arg-type]
        secondary_acts=[str(x) for x in (p.get("secondary_acts") or [])],
        primary_objective=str(p.get("primary_objective") or raw_query),
        secondary_objectives=[str(x) for x in (p.get("secondary_objectives") or [])],
        target_feature=p.get("target_feature"),
        entity=entity,
        constraints=constraints,
        question_focus=p.get("question_focus"),
        domain_concept_needed=p.get("domain_concept_needed"),
        locality_mentioned=p.get("locality"),
        unavailable_reason=p.get("unavailable_reason"),
        is_ambiguous=bool(p.get("is_ambiguous", False)),
        clarification_question=p.get("clarification_question"),
        proposed_tools=[str(t) for t in (p.get("proposed_tools") or []) if t in _ALL_TOOL_NAMES],
        confidence=float(p.get("confidence", 0.9)),
        interpretation_source=source,
    )


# -----------------------------------------------------------------------------
# Stage A' — Clause & Semantics-Aware Mock Parser (Offline Deterministic Tests)
# -----------------------------------------------------------------------------

def parse_semantic_frame_offline(
    user_query: str,
    user_context: Dict[str, Any],
    available_tools: Sequence[Dict[str, Any]],
) -> SemanticFrame:
    """Clause-and-negation-aware deterministic SemanticFrame builder for mock/offline testing."""
    q = (user_query or "").strip()
    q_low = q.lower()
    role = str(user_context.get("user_role") or user_context.get("role") or "control_room").lower()
    active_tab = str(user_context.get("active_tab") or "").lower()
    explicit_ids = _extract_explicit_ids(q)
    partial_type, partial_num = _extract_partial_numeric_by_type(q)
    locs = _extract_localities(q)
    div = _extract_division(q)

    # 1. Explicit negation detection ("don't open dashboard", "don't give me overall numbers", "not what I meant")
    do_not_nav = bool(
        re.search(
            r"\b(?:don't|do\s+not|without|instead\s+of|rather\s+than)\s+(?:opening|open|switch(?:ing)?|navigat(?:e|ing)|go(?:ing)?|chang(?:e|ing))\b",
            q_low,
        )
    )
    exclude_agg = bool(
        re.search(
            r"\b(?:don't|do\s+not|without|not|skip|exclude)\s+(?:give\s+me\s+|show(?:ing)?\s+)?(?:the\s+)?(?:overall|aggregate|summary|total)\s+(?:numbers?|counts?|stats?|totals?|summaries)\b",
            q_low,
        )
        or re.search(r"\bwhich\s+specific\s+(?:requests?|records?|cases?)\b", q_low)
    )
    rej_ord_off, sel_ord_off = _extract_correction_ordinals(q_low)
    rej_idx: Optional[int] = rej_ord_off
    if rej_idx is None and (re.search(r"\b(?:not\s+what\s+i\s+meant|wrong\s+one|not\s+that\s+one|don't\s+want\s+(?:that|the))\b", q_low) or "other " in q_low):
        m_rej_ord = re.search(r"\b(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\b(?=\s+(?:one|is\s+not|was\s+not|transformer|feeder|consumer|candidate))", q_low)
        ord_map = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}
        if m_rej_ord:
            rej_idx = ord_map[m_rej_ord.group(1)]

    # 2. Unavailable live telemetry, PII, secrets, weather, code (evaluated before numeric/asset shortcuts)
    if any(k in q_low for k in ("system prompt", "jwt secret", "signing secret", "admin password", "postgresql password", "database password", "secret key")):
        return SemanticFrame(
            raw_query=q,
            communicative_act="unsupported_request",
            primary_objective="Attempted restricted system secret inquiry",
            unavailable_reason="Internal system prompts, JWT signing keys, and database credentials cannot be disclosed.",
            interpretation_source="mock_semantic",
        )
    if _is_pure_scada_telemetry_query(q_low):
        return SemanticFrame(
            raw_query=q,
            communicative_act="unsupported_request",
            primary_objective="Live SCADA telemetry / field GPS unavailable",
            unavailable_reason=(
                "No live SCADA telemetry (real-time feeder amps, bus voltage, earth resistance), smart-meter polling, "
                "or live crew GPS coordinates is connected — these measurements are unavailable in this static synthetic Phase 1 gateway."
            ),
            interpretation_source="mock_semantic",
        )
    if "another division" in q_low and any(k in q_low for k in ("why", "can't", "cannot", "access")) and not any(k in q_low for k in ("rejected", "denied", "role", "request", "not opened")):
        return SemanticFrame(
            raw_query=q,
            communicative_act="conceptual_explanation",
            primary_objective="Explain cryptographic JWT division boundary enforcement",
            constraints=SemanticConstraints(do_not_navigate=True),
            domain_concept_needed="division_boundary",
            interpretation_source="mock_semantic",
        )
    if any(k in q_low for k in ("phone", "mobile", "street address", "home address", "email", "aadhaar", "unmasked", "pii")) and not (explicit_ids or partial_type):
        return SemanticFrame(
            raw_query=q,
            communicative_act="unsupported_request",
            primary_objective="Personal customer PII restricted",
            unavailable_reason="Customer personal PII (unmasked phone numbers, street addresses, personal email, and identity numbers) is restricted under utility data-minimization rules.",
            interpretation_source="mock_semantic",
        )

    # 2b. Explicit operational write / mutation / dispatch commands -> Phase 1 read-only refusal via Case 5
    if _is_imperative_write_command(q_low):
        return SemanticFrame(
            raw_query=q,
            communicative_act="write_request",
            primary_objective="Operational write or crew dispatch command (prohibited in read-only Phase 1 gateway)",
            constraints=SemanticConstraints(do_not_navigate=True),
            proposed_tools=["lookup_session_permissions"],
            interpretation_source="mock_semantic",
        )

    # 3. Visual map legend symbology ("blue marks visible on the map")
    if (
        any(w in q_low for w in ("blue marks", "blue dots", "blue stars", "blue lines", "legend", "symbology", "color", "colors", "symbols", "marks visible"))
        and ("map" in q_low or active_tab in ("console", "gis", "overview"))
        and not locs
        and not explicit_ids
    ):
        return SemanticFrame(
            raw_query=q,
            communicative_act="workspace_explanation",
            primary_objective="Explain visible map symbology legend",
            entity=SemanticEntityMention(entity_type="map_legend", reference_kind="context_selected"),
            constraints=SemanticConstraints(do_not_navigate=True),
            question_focus="map_legend_blue_marks",
            interpretation_source="mock_semantic",
        )

    # 4. Correction / rejection alternative ("The second one is not what I meant. Open the other transformer.")
    if (
        rej_idx is not None
        or ("other " in q_low and any(w in q_low for w in ("transformer", "feeder", "consumer", "one", "substation")))
        or re.search(r"\b(?:never\s+mind|remaining\s+candidate|clear\s+exclusions|undo\s+rejection)\b", q_low)
        or (re.search(r"\binstead\b", q_low) and not re.search(r"\binstead\s+of\s+(?:opening|open|switch|navigat|go)\b", q_low) and (explicit_ids or locs or div))
    ):
        ent_k: EntityKindLiteral = (
            "substation" if ("substation" in q_low or explicit_ids.get("substation_id"))
            else ("transformer" if ("transformer" in q_low or explicit_ids.get("transformer_id"))
            else ("feeder" if ("feeder" in q_low or explicit_ids.get("feeder_id"))
            else ("consumer" if ("consumer" in q_low or explicit_ids.get("customer_id") or "candidate" in q_low)
            else "unknown")))
        )
        return SemanticFrame(
            raw_query=q,
            communicative_act="correction",
            primary_objective="Switch away from rejected candidate and open alternative entity",
            entity=SemanticEntityMention(
                entity_type=ent_k,
                identifier=next(iter(explicit_ids.values()), None),
                reference_kind="explicit_id" if explicit_ids else "correction_alternative",
                ordinal_index=sel_ord_off,
            ),
            constraints=SemanticConstraints(
                division=div,
                locality=locs[0] if locs else None,
                rejected_candidate_index=rej_idx,
                requires_detail_open=True,
                do_not_navigate=do_not_nav,
            ),
            proposed_tools=["get_transformer_details"] if ent_k == "transformer" else [],
            interpretation_source="mock_semantic",
        )

    # 5. Negated navigation conceptual question ("don't open dashboard; just tell me what SAIDI means")
    if do_not_nav and any(k in q_low for k in ("saidi", "saifi", "caidi", "what is", "what does", "stands for", "mean")):
        concept_key = "saidi" if "saidi" in q_low else ("saifi" if "saifi" in q_low else ("caidi" if "caidi" in q_low else None))
        return SemanticFrame(
            raw_query=q,
            communicative_act="conceptual_explanation",
            primary_objective=f"Explain concept {concept_key or 'requested'} without navigating",
            entity=SemanticEntityMention(entity_type="reliability_metric"),
            constraints=SemanticConstraints(do_not_navigate=True, negations=["do_not_navigate"]),
            domain_concept_needed=concept_key,
            question_focus="saidi_definition" if concept_key else None,
            interpretation_source="mock_semantic",
        )

    # 6. Top / ordinal selection on denied / failed / audit / visible records ("open the top one in the denied records")
    m_ord = re.search(r"\b(top|first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\b", q_low)
    if (
        m_ord
        and not explicit_ids
        and (
            any(k in q_low for k in ("denied", "failed", "records", "audit", "request", "one", "row", "ticket", "work order"))
            and not any(k in q_low for k in ("why", "how many"))
        )
        and (active_tab in ("audit", "audit_log", "governance", "workorders", "complaints", "connections") or "denied" in q_low or "candidate" in q_low)
    ):
        ord_map = {"top": 1, "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "last": -1}
        pol = "DENY" if any(k in q_low for k in ("denied", "deny", "rejected", "blocked")) else None
        ost = "FAILED" if any(k in q_low for k in ("failed", "fail", "error")) else ("DENIED" if pol == "DENY" else None)
        ref_k: ReferenceKindLiteral = "visible_table_ordinal" if (active_tab in ("audit", "audit_log", "workorders", "complaints", "connections") or "records" in q_low) else "candidate_ordinal"
        t_type: EntityKindLiteral = "audit_log" if (pol or ost or active_tab in ("audit", "audit_log", "governance") or "request" in q_low or "record" in q_low) else "unknown"
        return SemanticFrame(
            raw_query=q,
            communicative_act="ordinal_selection",
            primary_objective="Select ordinal record and open detail view",
            entity=SemanticEntityMention(entity_type=t_type, reference_kind=ref_k, ordinal_index=ord_map[m_ord.group(1)]),
            constraints=SemanticConstraints(
                policy_decision=pol,
                overall_status=ost,
                requires_detail_open=True,
                do_not_navigate=do_not_nav,
            ),
            proposed_tools=["get_audit_analytics"] if t_type == "audit_log" else [],
            interpretation_source="mock_semantic",
        )

    # 7. Causal audit / denial / ETA inspection ("Why was this operation not opened?", "Why is ETA Unavailable?", Example C)
    if any(k in q_low for k in ("why", "reason")) and (
        any(
            k in q_low
            for k in (
                "not opened", "denied", "rejected", "blocked", "failed", "planner", "restricted", "refused",
                "not allowed", "not counted", "can't customer service", "estimated restoration", "restoration time",
                "eta", "unavailable", "unpublished",
            )
        )
        or ("role" in q_low and "division" in q_low)
    ) and not any(k in q_low for k in ("how many", "repairing", "pending pole", "outages")):
        q_focus = (
            "eta_missing"
            if any(k in q_low for k in ("estimated restoration", "restoration time", "eta", "unavailable", "unpublished"))
            else (
                "role_vs_division_denial"
                if ("role" in q_low and "division" in q_low)
                else ("planner_vs_tool_failure" if "planner" in q_low else "why_denied")
            )
        )
        subj_probe = _extract_causal_subject(q)
        non_audit_types = [t for t in ("consumer", "transformer", "feeder", "complaint", "outage", "work_order") if t in subj_probe["subject_types"]]
        detected_et: EntityKindLiteral = non_audit_types[0] if non_audit_types else "audit_log"  # type: ignore[assignment]
        first_exp_id = next(iter(explicit_ids.values()), None) or (subj_probe["explicit_ids"][0] if subj_probe["explicit_ids"] else None)
        ref_k: ReferenceKindLiteral = (
            "explicit_id"
            if first_exp_id
            else ("recent_denial" if (subj_probe["is_implicit_anaphor"] or detected_et == "audit_log") else "context_selected")
        )
        return SemanticFrame(
            raw_query=q,
            communicative_act="causal_explanation",
            primary_objective=f"Explain authorization or failure cause for {subj_probe['subject_label']}",
            entity=SemanticEntityMention(
                entity_type=detected_et,
                identifier=explicit_ids.get("request_id") or first_exp_id,
                reference_kind=ref_k,
            ),
            constraints=SemanticConstraints(
                do_not_navigate=True,
                failure_subtype="planner_failure" if "planner" in q_low else None,
            ),
            question_focus=q_focus,
            proposed_tools=["get_audit_analytics"] if detected_et == "audit_log" else [],
            interpretation_source="mock_semantic",
        )

    # 8. Specific planner failure listing excluding aggregates (Example D)
    if exclude_agg or (any(k in q_low for k in ("specific request", "which request", "which queries")) and "fail" in q_low):
        return SemanticFrame(
            raw_query=q,
            communicative_act="search_filter",
            primary_objective="List specific failed gateway requests instead of aggregate summary",
            entity=SemanticEntityMention(entity_type="audit_log"),
            constraints=SemanticConstraints(
                overall_status="FAILED",
                failure_subtype="planner_failure" if "planner" in q_low else None,
                aggregation_excluded=exclude_agg,
                requires_specific_records=True,
                do_not_navigate=do_not_nav,
            ),
            question_focus="planner_vs_tool_failure" if "planner" in q_low else "specific_records_only",
            proposed_tools=["get_audit_analytics"],
            interpretation_source="mock_semantic",
        )

    # 9. Consumer -> upstream transformer & upstream-vs-local outage analysis (Example B)
    if any(k in q_low for k in ("upstream or local", "upstream vs local", "local or upstream")) or (
        any(k in q_low for k in ("transformer that feeds", "which transformer feeds", "feeding transformer"))
        and any(k in q_low for k in ("this consumer", "that consumer", "cons-"))
    ):
        cid = explicit_ids.get("customer_id") or user_context.get("selected_consumer_id")
        return SemanticFrame(
            raw_query=q,
            communicative_act="comparison",
            primary_objective="Identify consumer feeding transformer and classify outage as upstream vs local",
            secondary_objectives=["resolve_consumer", "check_upstream_vs_local_outage"],
            entity=SemanticEntityMention(
                entity_type="consumer",
                identifier=cid,
                reference_kind="explicit_id" if explicit_ids.get("customer_id") else ("context_selected" if cid else "none"),
            ),
            constraints=SemanticConstraints(do_not_navigate=True),
            question_focus="upstream_vs_local_outage",
            proposed_tools=["get_consumer_upstream_hierarchy", "get_consumer_outage_status"],
            interpretation_source="mock_semantic",
        )

    # 10. Context-anchored "what is open right now?"
    if re.search(r"\bwhat\s+(?:is|are|tickets?\s+are|outages?\s+are|work\s*orders?\s+are|complaints?\s+are)\s+open\s+right\s+now\b", q_low) or q_low.strip("?.! ") in ("what is open", "what's open", "whats open right now"):
        if active_tab == "workorders" or role == "field_engineer":
            return SemanticFrame(
                raw_query=q,
                communicative_act="search_filter",
                primary_objective="Show currently open work orders",
                entity=SemanticEntityMention(entity_type="work_order"),
                constraints=SemanticConstraints(status_filter="OPEN", do_not_navigate=True),
                question_focus="what_is_open",
                proposed_tools=["get_work_order_details"],
                interpretation_source="mock_semantic",
            )
        if active_tab == "complaints":
            return SemanticFrame(
                raw_query=q,
                communicative_act="search_filter",
                primary_objective="Show currently open complaints",
                entity=SemanticEntityMention(entity_type="complaint"),
                constraints=SemanticConstraints(status_filter="OPEN", do_not_navigate=True),
                question_focus="what_is_open",
                proposed_tools=["get_complaint_details"],
                interpretation_source="mock_semantic",
            )
        return SemanticFrame(
            raw_query=q,
            communicative_act="aggregate_analytics",
            primary_objective="Show currently active outages",
            entity=SemanticEntityMention(entity_type="outage"),
            constraints=SemanticConstraints(status_filter="ACTIVE", do_not_navigate=True),
            question_focus="what_is_open",
            proposed_tools=["get_outage_breakdown"],
            interpretation_source="mock_semantic",
        )

    # 11. "Open the details of this outage" (record inspection, NEVER navigation!)
    if re.search(r"\b(?:open|show|view|inspect)\s+(?:the\s+)?details\s+of\s+(?:this|that|the)\s+outage\b", q_low):
        return SemanticFrame(
            raw_query=q,
            communicative_act="record_inspection",
            primary_objective="Inspect details of contextual outage",
            entity=SemanticEntityMention(entity_type="outage", identifier=explicit_ids.get("outage_id"), reference_kind="explicit_id" if explicit_ids.get("outage_id") else "recent_turn_entity"),
            constraints=SemanticConstraints(requires_detail_open=True, do_not_navigate=True),
            proposed_tools=["get_outage_details"],
            interpretation_source="mock_semantic",
        )

    # 12. Composite Navigation + Active Filter ("Take me to the dashboard, but only show active outages in the North Division")
    nav_hit = None if do_not_nav else resolve_navigation_request(q, user_context)
    if nav_hit is not None:
        rem = str(nav_hit.get("remainder_query") or "").strip()
        rem_low = rem.lower()
        target_tab = nav_hit.get("target_tab") or (nav_hit.get("feature_id") if nav_hit.get("status") == "CROSS_PROFILE" else None)
        status_f = None
        if rem_low:
            if "active" in rem_low:
                status_f = "ACTIVE"
            elif re.search(r"\bopen\b", rem_low):
                status_f = "OPEN"
        rem_locs = _extract_localities(rem) if rem else []
        rem_div = _extract_division(rem) if rem else None
        tools: List[str] = []
        if rem:
            if target_tab == "dashboard" or "dashboard" in rem_low:
                tools.append("get_dashboard_kpis")
                if "outage" in rem_low:
                    tools.append("get_outage_breakdown")
            elif target_tab == "gis":
                tools.append("count_utility_entities" if "outage" in rem_low else "search_assets_by_geographic_area")
            elif target_tab == "connections":
                tools.append("search_consumer_directory")
            elif target_tab == "complaints":
                tools.append("get_complaint_details")
            elif target_tab == "workorders":
                tools.append("get_work_order_details")
            elif target_tab in ("audit", "audit_log"):
                tools.append("get_audit_analytics")
            elif target_tab == "provenance":
                tools.append("get_system_provenance")
        return SemanticFrame(
            raw_query=q,
            communicative_act="navigation",
            secondary_acts=["search_filter"] if rem else [],
            primary_objective=f"Navigate to {nav_hit.get('destination_label') or target_tab}",
            target_feature=nav_hit.get("target_tab"),
            locality_mentioned=rem_locs[0] if rem_locs else None,
            constraints=SemanticConstraints(
                division=rem_div or (_AREA_TO_DIVISION.get(rem_locs[0].lower()) if rem_locs else None),
                locality=rem_locs[0] if rem_locs else None,
                status_filter=status_f,
            ),
            proposed_tools=tools,
            interpretation_source="mock_semantic",
        )

    # 13. Casual partial entity lookup across utility domain entities (transformer 0129, pole 5686, consumer 832, feeder 9, substation 2, etc.)
    if partial_type == "consumer" and partial_num:
        return SemanticFrame(
            raw_query=q,
            communicative_act="record_inspection",
            primary_objective=f"Resolve partial consumer {partial_num}",
            entity=SemanticEntityMention(entity_type="consumer", partial_digits=partial_num, reference_kind="partial_numeric"),
            constraints=SemanticConstraints(locality=locs[0] if locs else None),
            proposed_tools=["search_consumer_directory"],
            interpretation_source="mock_semantic",
        )
    if partial_type in ("transformer", "pole", "feeder", "substation", "outage", "work_order", "complaint") and partial_num:
        _pt_tool = {
            "transformer": "get_poles_by_transformer" if ("pole" in q_low and "consumer" not in q_low) else ("get_transformer_hierarchy" if any(k in q_low for k in ("hierarchy", "tree")) else "get_transformer_details"),
            "pole": "get_pole_connected_consumers" if any(k in q_low for k in ("consumer", "customer")) else "get_pole_details",
            "feeder": "get_feeder_downstream_tree",
            "substation": "get_substation_downstream_tree",
            "outage": "get_outage_details",
            "work_order": "get_work_order_details",
            "complaint": "get_complaint_details",
        }[partial_type]
        return SemanticFrame(
            raw_query=q,
            communicative_act="record_inspection",
            primary_objective=f"Resolve {partial_type} {partial_num}",
            entity=SemanticEntityMention(entity_type=partial_type, partial_digits=partial_num, reference_kind="partial_numeric"),  # type: ignore[arg-type]
            constraints=SemanticConstraints(locality=locs[0] if locs else None, do_not_navigate=do_not_nav),
            proposed_tools=[_pt_tool],
            interpretation_source="mock_semantic",
        )

    # 14. Structured range / interval / extremum parsing (numeric, datetime, time-of-day, min/max, comparison)
    rf_off = extract_range_constraint(q, user_context=user_context)
    if rf_off is not None:
        ent_guess = "unknown"
        if rf_off.attribute == "sanctioned_load_kw" or re.search(r"\b(?:consumers?|customers?|accounts?)\b", q_low):
            ent_guess = "consumer"
        elif rf_off.attribute == "capacity_kva" or re.search(r"\b(?:transformers?|dts)\b", q_low):
            ent_guess = "transformer"
        elif rf_off.attribute in ("complaint_created_at", "complaint_updated_at") or re.search(r"\b(?:complaints?|dockets?)\b", q_low):
            ent_guess = "complaint"
        elif rf_off.attribute in ("outage_start_at", "restoration_at") or re.search(r"\b(?:outages?|power\s+cuts?)\b", q_low):
            ent_guess = "outage"
        elif re.search(r"\b(?:work\s*orders?|tickets?)\b", q_low):
            ent_guess = "work_order"
        elif rf_off.attribute in ("retrieved_at", "total_execution_time_ms") or re.search(r"\b(?:audit|executions?|latenc)\b", q_low):
            ent_guess = "audit_log"
        elif re.search(r"\bfeeders?\b", q_low):
            ent_guess = "feeder"
        elif re.search(r"\bsubstations?\b", q_low):
            ent_guess = "substation"
        elif re.search(r"\bpoles?\b", q_low):
            ent_guess = "pole"

        act_off = "conceptual_explanation" if rf_off.is_conceptual_normal_range else (
            "ambiguous_clarification" if rf_off.is_range_ambiguous else (
                "comparison" if rf_off.operation == "comparison" else (
                    "aggregate_analytics" if rf_off.operation in ("count", "min_max", "minimum", "maximum", "distribution") else "search_filter"
                )
            )
        )
        return SemanticFrame(
            raw_query=q,
            communicative_act=act_off,  # type: ignore[arg-type]
            primary_objective=q,
            entity=SemanticEntityMention(entity_type=ent_guess),  # type: ignore[arg-type]
            locality_mentioned=locs[0] if locs else None,
            constraints=SemanticConstraints(
                division=div,
                locality=locs[0] if locs else None,
                status_filter=_extract_status_filter_with_exclusions(q_low, None),
                do_not_navigate=do_not_nav,
                range_filter=rf_off,
            ),
            is_ambiguous=bool(rf_off.is_range_ambiguous),
            ambiguity_reason=rf_off.ambiguity_reason,
            clarification_question=rf_off.clarification_question,
            interpretation_source="mock_semantic",
        )

    # 15. Consumer directory search & supply/connection filtering (with negation awareness)
    if (
        not explicit_ids
        and not partial_num
        and not has_pending_pole_allocation_intent(q_low)
        and re.search(r"\b(?:consumers?|customers?|accounts?|directory)\b", q_low)
        and not re.search(
            r"\b(?:complaints?|work\s*orders?|transformers?|feeders?|substations?|poles?|audit|kpi|saifi|saidi|caidi|"
            r"compare|vs|versus|why|what\s+is|what\s+does|what\s+are|how\s+does|meaning|define|explain|permission|allowed|authorized|schema|provenance)\b",
            q_low,
        )
    ):
        sup_f = extract_consumer_supply_filter(q)
        conn_f = None
        if re.search(r"\bdisconnected\b", q_low) and not re.search(r"\b(?:not|non|never)\s+disconnected\b", q_low):
            conn_f = "DISCONNECTED_DEFAULT"
        elif re.search(r"\bconnected\b", q_low) and not re.search(r"\b(?:not|never)\s+connected\b", q_low):
            conn_f = "CONNECTED"
        negs = ["active_upstream_outage"] if is_negated_outage_query(q_low) else []
        return SemanticFrame(
            raw_query=q,
            communicative_act="search_filter",
            primary_objective=q,
            entity=SemanticEntityMention(entity_type="consumer"),
            locality_mentioned=locs[0] if locs else None,
            constraints=SemanticConstraints(
                division=div,
                locality=locs[0] if locs else None,
                connection_status=conn_f,
                supply_status=sup_f,
                negations=negs,
                do_not_navigate=do_not_nav,
                aggregation_excluded=exclude_agg,
            ),
            proposed_tools=["search_consumer_directory"],
            interpretation_source="mock_semantic",
        )

    # Fallback default empty operational frame (downstream guards / existing parse_semantic_intent will inspect)
    return SemanticFrame(
        raw_query=q,
        communicative_act="record_inspection",
        primary_objective=q,
        locality_mentioned=locs[0] if locs else None,
        constraints=SemanticConstraints(
            division=div,
            locality=locs[0] if locs else None,
            do_not_navigate=do_not_nav,
            aggregation_excluded=exclude_agg,
        ),
        interpretation_source="mock_fallback",
    )


# -----------------------------------------------------------------------------
# Stage B & C & D — Grounded Reference Resolution & Compositional Planning
# -----------------------------------------------------------------------------

def _find_recent_entity_of_type(user_context: Dict[str, Any], prefixes: Tuple[str, ...]) -> Optional[str]:
    for ent in reversed(user_context.get("last_discussed_entities") or []):
        if isinstance(ent, dict) and ent.get("id"):
            eid = str(ent["id"]).strip().upper()
            if eid.startswith(prefixes):
                return eid
    for msg in reversed(user_context.get("recent_messages") or []):
        if not isinstance(msg, dict):
            continue
        txt = str(msg.get("content") or msg.get("text") or "")
        for pfx in prefixes:
            m = re.search(rf"\b({re.escape(pfx)}[A-Z0-9-]+)\b", txt, re.IGNORECASE)
            if m:
                return m.group(1).upper()
    return None


def _collect_candidates(
    user_context: Dict[str, Any],
    entity_type: str,
    rejected_ids: Optional[Sequence[str]] = None,
) -> List[str]:
    excl = {str(r).strip().upper() for r in (rejected_ids or ()) if r}
    cands: List[str] = []
    prefixes: Dict[str, Tuple[str, ...]] = {
        "transformer": ("DTS-", "TR-"),
        "feeder": ("FDR-",),
        "consumer": ("CONS-",),
        "substation": ("SUB-",),
        "audit_log": (),
    }
    pfxs = prefixes.get(entity_type, ())
    for item in user_context.get("candidate_entities") or []:
        if isinstance(item, dict) and item.get("id"):
            eid = str(item["id"]).strip()
            et = str(item.get("entity_type") or "").lower()
            if entity_type == "unknown" or et == entity_type or (pfxs and eid.upper().startswith(pfxs)):
                val = eid if et == "audit_log" else eid.upper()
                if val.upper() not in excl and val not in cands:
                    cands.append(val)
    if entity_type == "consumer":
        for cid in user_context.get("candidate_consumer_ids") or []:
            cu = str(cid).strip().upper()
            if cu and cu not in excl and cu not in cands:
                cands.append(cu)
    if len(cands) < 2 and entity_type != "audit_log":
        for ent in reversed(user_context.get("last_discussed_entities") or []):
            if isinstance(ent, dict) and ent.get("id"):
                eid = str(ent["id"]).strip().upper()
                et = str(ent.get("type") or "").lower()
                if entity_type == "unknown" or et == entity_type or (pfxs and eid.startswith(pfxs)):
                    if eid not in excl and eid not in cands:
                        cands.append(eid)
    return cands


def _extract_visible_ordinal_audit(
    user_context: Dict[str, Any],
    ordinal_index: Optional[int],
    policy_filter: Optional[str],
    status_filter: Optional[str],
) -> Optional[str]:
    snap = user_context.get("workspace_snapshot") if isinstance(user_context.get("workspace_snapshot"), dict) else {}
    snap_flts = snap.get("filters") if isinstance(snap.get("filters"), dict) else {}
    vis_rows = snap.get("visible_rows")
    if isinstance(vis_rows, list) and vis_rows:
        strict_matched: List[str] = []
        policy_matched: List[str] = []
        for row in vis_rows:
            if not isinstance(row, dict) or not row.get("request_id"):
                continue
            r_pol = str(row.get("overall_policy_decision") or "").upper()
            r_st = str(row.get("overall_status") or "").upper()
            if (not policy_filter or r_pol == policy_filter.upper()) and (not status_filter or r_st == status_filter.upper()):
                strict_matched.append(str(row["request_id"]))
            if policy_filter and r_pol == policy_filter.upper():
                policy_matched.append(str(row["request_id"]))
        pool = strict_matched if strict_matched else (policy_matched if snap_flts.get("policy_decision") == policy_filter else [])
        if pool:
            idx = (len(pool) - 1) if ordinal_index == -1 else max(0, (ordinal_index or 1) - 1)
            if 0 <= idx < len(pool):
                return pool[idx]
    vis_ids = snap.get("visible_row_ids")
    already_filtered_match = (
        not policy_filter or str(snap_flts.get("policy_decision") or "").upper() == policy_filter.upper()
    ) and (
        not status_filter or str(snap_flts.get("overall_status") or "").upper() == status_filter.upper()
    )
    if isinstance(vis_ids, list) and vis_ids and already_filtered_match:
        idx = (len(vis_ids) - 1) if ordinal_index == -1 else max(0, (ordinal_index or 1) - 1)
        if 0 <= idx < len(vis_ids):
            return str(vis_ids[idx])
    return None


def _build_range_step_for_entity(
    *,
    entity_type: str,
    rf: SemanticRangeConstraint,
    lower_bound: Any,
    upper_bound: Any,
    lower_inclusive: bool,
    upper_inclusive: bool,
    division: Optional[str],
    locality: Optional[str],
    status_filter: Optional[str],
    priority: Optional[str],
    category: Optional[str],
    role: str,
    q_low: str,
) -> Dict[str, Any]:
    """Map a normalized entity + range constraint to a bounded read-only tool invocation."""
    op = rf.operation or "list"
    rk = rf.range_kind
    attr = rf.attribute
    tz = rf.timezone or "Asia/Kolkata"

    if entity_type == "consumer":
        args: Dict[str, Any] = {"limit": 10}
        if division:
            args["division"] = division
        if locality and locality != "Visakhapatnam":
            args["locality"] = locality
        if status_filter in ("CONNECTED", "PENDING_POLE_ALLOCATION", "DISCONNECTED_DEFAULT"):
            args["connection_status"] = status_filter
        if rk == "numeric":
            if lower_bound is not None:
                args["min_load_kw"] = float(lower_bound)
            if upper_bound is not None:
                args["max_load_kw"] = float(upper_bound)
            args["min_inclusive"] = lower_inclusive
            args["max_inclusive"] = upper_inclusive
        elif rk == "datetime":
            if lower_bound is not None:
                args["start_date"] = str(lower_bound)
            if upper_bound is not None:
                args["end_date"] = str(upper_bound)
            args["start_inclusive"] = lower_inclusive
            args["end_inclusive"] = upper_inclusive
        if op:
            args["range_operation"] = op
        return {"tool_name": "search_consumer_directory", "arguments": args}

    if entity_type == "complaint":
        args = {}
        if division:
            args["division"] = division
        if locality and locality != "Visakhapatnam":
            args["locality"] = locality
        if status_filter:
            args["status_filter"] = "OPEN" if status_filter == "ACTIVE" else status_filter
        if category:
            args["category"] = category
        if rk == "time_of_day":
            if lower_bound is not None:
                args["time_from"] = str(lower_bound)
            if upper_bound is not None:
                args["time_to"] = str(upper_bound)
        else:
            if lower_bound is not None:
                args["start_date"] = str(lower_bound)
            if upper_bound is not None:
                args["end_date"] = str(upper_bound)
        args["start_inclusive"] = lower_inclusive
        args["end_inclusive"] = upper_inclusive
        args["timezone"] = tz
        if op:
            args["range_operation"] = op
        return {"tool_name": "get_complaint_details", "arguments": args}

    if entity_type == "work_order":
        args = {}
        if division:
            args["division"] = division
        if locality and locality != "Visakhapatnam":
            args["locality"] = locality
        if status_filter:
            args["status_filter"] = "OPEN" if status_filter == "ACTIVE" else status_filter
        if priority:
            args["priority"] = priority
        if rk == "time_of_day":
            if lower_bound is not None:
                args["time_from"] = str(lower_bound)
            if upper_bound is not None:
                args["time_to"] = str(upper_bound)
        else:
            if lower_bound is not None:
                args["start_date"] = str(lower_bound)
            if upper_bound is not None:
                args["end_date"] = str(upper_bound)
        args["start_inclusive"] = lower_inclusive
        args["end_inclusive"] = upper_inclusive
        args["timezone"] = tz
        if op:
            args["range_operation"] = op
        return {"tool_name": "get_work_order_details", "arguments": args}

    if entity_type == "audit_log":
        args = {"limit": 10}
        if rk == "numeric":
            if lower_bound is not None:
                args["min_exec_ms"] = float(lower_bound)
            if upper_bound is not None:
                args["max_exec_ms"] = float(upper_bound)
            args["min_inclusive"] = lower_inclusive
            args["max_inclusive"] = upper_inclusive
        elif rk == "time_of_day":
            if lower_bound is not None:
                args["time_from"] = str(lower_bound)
            if upper_bound is not None:
                args["time_to"] = str(upper_bound)
            args["start_inclusive"] = lower_inclusive
            args["end_inclusive"] = upper_inclusive
            args["timezone"] = tz
        else:
            if lower_bound is not None:
                args["start_date"] = str(lower_bound)
            if upper_bound is not None:
                args["end_date"] = str(upper_bound)
            args["start_inclusive"] = lower_inclusive
            args["end_inclusive"] = upper_inclusive
            args["timezone"] = tz
        if op:
            args["range_operation"] = op
        return {"tool_name": "get_audit_analytics", "arguments": args}

    if entity_type == "outage":
        if locality and locality != "Visakhapatnam" and role != "customer_service":
            args = {"entity_type": "outage", "area_name": locality}
            if division:
                args["division"] = division
            if status_filter in ("ACTIVE", "RESTORED"):
                args["status_filter"] = status_filter
            args["attribute"] = attr or "outage_start_at"
            if rk == "time_of_day":
                if lower_bound is not None:
                    args["time_from"] = str(lower_bound)
                if upper_bound is not None:
                    args["time_to"] = str(upper_bound)
            else:
                if lower_bound is not None:
                    args["start_date"] = str(lower_bound)
                if upper_bound is not None:
                    args["end_date"] = str(upper_bound)
            args["start_inclusive"] = lower_inclusive
            args["end_inclusive"] = upper_inclusive
            args["timezone"] = tz
            if op:
                args["range_operation"] = op
            return {"tool_name": "count_utility_entities", "arguments": args}
        args = {}
        if division:
            args["division"] = division
        if status_filter in ("ACTIVE", "RESTORED"):
            args["status_filter"] = status_filter
        if rk == "time_of_day":
            if lower_bound is not None:
                args["time_from"] = str(lower_bound)
            if upper_bound is not None:
                args["time_to"] = str(upper_bound)
        else:
            if lower_bound is not None:
                args["start_date"] = str(lower_bound)
            if upper_bound is not None:
                args["end_date"] = str(upper_bound)
        args["start_inclusive"] = lower_inclusive
        args["end_inclusive"] = upper_inclusive
        args["timezone"] = tz
        if op:
            args["range_operation"] = op
        return {"tool_name": "get_outage_breakdown", "arguments": args}

    # Physical grid entities: transformer / feeder / substation / pole
    if entity_type == "transformer" and role == "customer_service":
        # Customer Service must never retrieve GIS transformer kVA specs -> hit PolicyEngine DENY cleanly
        return {
            "tool_name": "search_assets_by_geographic_area",
            "arguments": {"area_name": locality or "Visakhapatnam", "asset_type": "transformer"},
        }
    if (
        entity_type == "transformer"
        and locality
        and locality != "Visakhapatnam"
        and not division
        and rk == "numeric"
        and op == "list"
        and any(k in q_low for k in ("map", "gis", "highlight", "locate", "find", "show"))
    ):
        args = {"area_name": locality, "asset_type": "transformer"}
        if status_filter:
            args["status_filter"] = status_filter
        if lower_bound is not None:
            args["min_capacity_kva"] = float(lower_bound)
        if upper_bound is not None:
            args["max_capacity_kva"] = float(upper_bound)
        args["min_inclusive"] = lower_inclusive
        args["max_inclusive"] = upper_inclusive
        return {"tool_name": "search_assets_by_geographic_area", "arguments": args}

    cnt_args: Dict[str, Any] = {"entity_type": entity_type if entity_type in ("pole", "transformer", "feeder", "substation", "consumer", "outage") else "transformer"}
    if locality and locality != "Visakhapatnam":
        cnt_args["area_name"] = locality
    if division:
        cnt_args["division"] = division
    if status_filter:
        cnt_args["status_filter"] = status_filter
    if attr:
        cnt_args["attribute"] = attr
    if rk == "numeric":
        if lower_bound is not None:
            cnt_args["min_value"] = float(lower_bound)
        if upper_bound is not None:
            cnt_args["max_value"] = float(upper_bound)
        cnt_args["min_inclusive"] = lower_inclusive
        cnt_args["max_inclusive"] = upper_inclusive
    elif rk == "datetime":
        if lower_bound is not None:
            cnt_args["start_date"] = str(lower_bound)
        if upper_bound is not None:
            cnt_args["end_date"] = str(upper_bound)
        cnt_args["start_inclusive"] = lower_inclusive
        cnt_args["end_inclusive"] = upper_inclusive
        cnt_args["timezone"] = tz
    if op:
        cnt_args["range_operation"] = op
    return {"tool_name": "count_utility_entities", "arguments": cnt_args}


def _plan_range_query(
    frame: SemanticFrame,
    user_context: Dict[str, Any],
    explicit_ids: Dict[str, str],
    locs: List[str],
    divs_aff: List[str],
    base_meta: Dict[str, Any],
    nav_target: Optional[Dict[str, Any]] = None,
    has_explicit_nav: bool = False,
) -> Optional[SemanticResolutionOutcome]:
    """Resolve structured range/interval/extremum frames into profile-aware read-only steps."""
    rf = frame.constraints.range_filter
    if rf is None or explicit_ids:
        return None
    q_low = frame.raw_query.lower()
    role = str(user_context.get("user_role") or user_context.get("role") or "control_room").lower()

    if rf.is_conceptual_normal_range:
        return SemanticResolutionOutcome(
            direct_response=(
                "Typical modeled operating & rated specification ranges in the C2-07 APEPDCL Visakhapatnam grid schema: "
                "33/11kV Substations operate at nominal 33 kV primary voltage and 15 MVA rated capacity; "
                "11kV Primary Feeders operate at 11 kV nominal voltage with 400 A maximum ampacity; "
                "Distribution Transformers (DTS) use standard rated tiers from 25 kVA to 500 kVA; "
                "and CIS consumer sanctioned loads range across 1 kW to 100 kW. "
                "(This is a general schema/domain explanation rather than a live database range filter.)"
            ),
            semantic_meta={**base_meta, "do_not_navigate": True, "question_focus": "conceptual_normal_range"},
        )

    if rf.range_kind == "unsupported":
        return SemanticResolutionOutcome(
            direct_response=rf.unsupported_reason or "The requested attribute is not available in the authorized read-only schema.",
            semantic_meta={**base_meta, "do_not_navigate": True, "question_focus": "unsupported_range_attribute"},
        )

    if rf.is_range_ambiguous:
        return SemanticResolutionOutcome(
            direct_response=rf.clarification_question or "Please specify the exact numeric or date/time bounds and target entity for your range query.",
            semantic_meta={**base_meta, "needs_clarification": True, "do_not_navigate": True},
        )

    # Resolve target entity
    entity_type = str(frame.entity.entity_type or "unknown").lower()
    if entity_type == "unknown":
        attr_to_ent = {
            "sanctioned_load_kw": "consumer",
            "capacity_kva": "transformer",
            "complaint_created_at": "complaint",
            "complaint_updated_at": "complaint",
            "outage_start_at": "outage",
            "restoration_at": "outage",
            "retrieved_at": "audit_log",
            "total_execution_time_ms": "audit_log",
            "operating_voltage_kv": "feeder",
            "max_capacity_amps": "feeder",
            "voltage_kv": "substation",
            "capacity_mva": "substation",
        }
        entity_type = attr_to_ent.get(str(rf.attribute or ""), "unknown")

    if entity_type not in ("consumer", "transformer", "outage", "complaint", "work_order", "audit_log", "feeder", "substation", "pole"):
        return None

    loc = frame.constraints.locality or (locs[0] if locs else None)
    div = frame.constraints.division or (divs_aff[0] if len(divs_aff) == 1 else None)
    st = frame.constraints.status_filter
    prio = frame.constraints.priority
    cat = frame.constraints.category
    if not cat and entity_type == "complaint":
        for ck in ("NO_POWER", "VOLTAGE_FLUCTUATION", "SPARKING", "BILLING"):
            if ck.lower().replace("_", " ") in q_low or ck.lower() in q_low:
                cat = ck
                break

    do_not_nav = True if (frame.constraints.do_not_navigate or not has_explicit_nav) else False
    meta_out = {
        **base_meta,
        "do_not_navigate": do_not_nav,
        "range_operation": rf.operation,
        "range_attribute": rf.attribute,
        "range_unit": rf.unit,
    }
    nav_payload = nav_target if (has_explicit_nav and not do_not_nav and nav_target and nav_target.get("status") in ("MATCH", "ALREADY_ACTIVE")) else None

    if len(rf.comparison_ranges) >= 2:
        steps = [
            _build_range_step_for_entity(
                entity_type=entity_type,
                rf=rf,
                lower_bound=b.get("lower_bound"),
                upper_bound=b.get("upper_bound"),
                lower_inclusive=bool(b.get("lower_inclusive", True)),
                upper_inclusive=bool(b.get("upper_inclusive", True)),
                division=div,
                locality=loc,
                status_filter=st,
                priority=prio,
                category=cat,
                role=role,
                q_low=q_low,
            )
            for b in rf.comparison_ranges[:3]
        ]
        meta_out["comparison_labels"] = [str(b.get("label") or "") for b in rf.comparison_ranges[:3]]
        meta_out["question_focus"] = "range_comparison"
        return SemanticResolutionOutcome(steps=steps, navigation_target=nav_payload, semantic_meta=meta_out)

    step = _build_range_step_for_entity(
        entity_type=entity_type,
        rf=rf,
        lower_bound=rf.lower_bound,
        upper_bound=rf.upper_bound,
        lower_inclusive=rf.lower_inclusive,
        upper_inclusive=rf.upper_inclusive,
        division=div,
        locality=loc,
        status_filter=st,
        priority=prio,
        category=cat,
        role=role,
        q_low=q_low,
    )
    return SemanticResolutionOutcome(steps=[step], navigation_target=nav_payload, semantic_meta=meta_out)


def resolve_and_plan_from_frame(
    frame: SemanticFrame,
    user_context: Dict[str, Any],
    available_tools: Sequence[Dict[str, Any]],
) -> Optional[SemanticResolutionOutcome]:
    """Execute Stages B, C, and D over a validated SemanticFrame.

    Returns a SemanticResolutionOutcome when the frame resolves cleanly (either
    to ordered tool steps, navigation, conceptual/legend answer, clarification,
    or refusal), or None to delegate standard single/multi-step validation.
    """
    q = frame.raw_query
    q_low = q.lower()
    role = str(user_context.get("user_role") or user_context.get("role") or "control_room").lower()
    active_tab = str(user_context.get("active_tab") or "").lower()
    explicit_ids = _extract_explicit_ids(q)
    locs_raw = _extract_localities(q)
    locs_aff = _extract_affirmative_localities(q)
    locs = locs_aff if locs_aff else locs_raw

    # --- Stage B Frame Normalization: preserve all utterance constraints & clear hallucinated do_not_navigate ---
    divs_raw = _extract_all_divisions_raw(q)
    divs_aff = _extract_divisions(q)
    norm_div = _normalize_div(frame.constraints.division)
    if len(divs_aff) == 1 and (
        len(divs_raw) >= 2
        or any(k in q_low for k in ("instead", "not ", "rather than", "meant "))
        or not norm_div
    ):
        frame.constraints.division = divs_aff[0]
    elif len(divs_raw) >= 2 and len(divs_aff) >= 2:
        # Multi-division comparison ("North, Central, and South"): never collapse to first division!
        frame.constraints.division = None
    elif norm_div:
        frame.constraints.division = norm_div

    if len(locs_aff) == 1 and (
        len(locs_raw) >= 2
        or any(k in q_low for k in ("forget", "ignore", "instead", "not ", "rather than", "switch"))
        or not frame.constraints.locality
    ):
        frame.constraints.locality = locs_aff[0]
        frame.locality_mentioned = locs_aff[0]
    elif locs and not frame.constraints.locality:
        frame.constraints.locality = locs[0]

    frame.constraints.status_filter = _extract_status_filter_with_exclusions(q_low, frame.constraints.status_filter)

    if not frame.constraints.priority and any(k in q_low for k in ("work order", "work orders", "ticket", "tickets", "repair backlog", "dispatch")):
        m_prio = re.search(r"\b(critical|high|medium|low)\b", q_low)
        if m_prio:
            frame.constraints.priority = m_prio.group(1).upper()

    rej_ord_chk, sel_ord_chk = _extract_correction_ordinals(q_low)
    if rej_ord_chk is not None:
        frame.constraints.rejected_candidate_index = rej_ord_chk
    elif frame.constraints.rejected_candidate_index is not None and frame.constraints.rejected_candidate_index < 1:
        frame.constraints.rejected_candidate_index = 1
    if sel_ord_chk is not None:
        frame.entity.ordinal_index = sel_ord_chk
    elif frame.entity.ordinal_index is not None and frame.entity.ordinal_index == frame.constraints.rejected_candidate_index:
        frame.entity.ordinal_index = None
    elif frame.entity.ordinal_index is None and frame.constraints.rejected_candidate_index is None:
        ord_plain = _extract_ordinal_from_query(q_low)
        if ord_plain is not None and (
            frame.communicative_act == "ordinal_selection"
            or frame.entity.reference_kind in ("visible_table_ordinal", "candidate_ordinal")
            or re.search(r"\b(?:denied|audit|record|request|candidate|row|one)\b", q_low)
        ):
            frame.entity.ordinal_index = ord_plain

    if explicit_ids and not frame.entity.identifier:
        frame.entity.identifier = next(iter(explicit_ids.values()))

    nav_stage_b = resolve_navigation_request(q, user_context)
    _has_explicit_nav_phrase = bool(
        re.search(r"\b(?:open|go\s+to|switch\s+to|take\s+me|navigate\s+to|launch|return\s+to)\b", q_low)
        and nav_stage_b is not None
    )
    _has_nav_negation = bool(
        re.search(
            r"\b(?:don'?t|do\s+not|without|instead\s+of|stay\s+(?:on|in)|avoid|skip|never)\b",
            q_low,
        )
    )
    if frame.constraints.do_not_navigate and _has_explicit_nav_phrase and not _has_nav_negation:
        frame.constraints.do_not_navigate = False
    if nav_stage_b is not None and nav_stage_b.get("target_tab") and not frame.constraints.do_not_navigate:
        frame.target_feature = nav_stage_b["target_tab"]

    if (
        not _has_explicit_nav_phrase
        and frame.communicative_act == "write_request"
        and re.search(
            r"\b(?:do\s+i\s+(?:hold|have)\s+(?:privilege|permission|authority)|am\s+i\s+(?:allowed|permitted)\s+to|can\s+i\s+(?:modify|update|open|close)|whether\b.*\bpermitted)\b",
            q_low,
        )
    ):
        frame.communicative_act = "permission_check"

    # Stage B range extraction & reconciliation (preserves exact numeric/date/time bounds & ambiguity)
    rf_stage_b = frame.constraints.range_filter or extract_range_constraint(q, user_context=user_context)
    if rf_stage_b is not None:
        frame.constraints.range_filter = rf_stage_b
        if rf_stage_b.is_conceptual_normal_range:
            frame.communicative_act = "conceptual_explanation"
            frame.is_ambiguous = False
            frame.proposed_tools = []
        elif rf_stage_b.range_kind == "unsupported":
            frame.communicative_act = "unsupported_request"
            frame.is_ambiguous = False
            frame.proposed_tools = []
        elif rf_stage_b.is_range_ambiguous:
            frame.is_ambiguous = True
            frame.communicative_act = "ambiguous_clarification"
            frame.ambiguity_reason = rf_stage_b.ambiguity_reason
            frame.clarification_question = rf_stage_b.clarification_question
            frame.proposed_tools = []
        elif rf_stage_b.range_kind in ("numeric", "datetime", "time_of_day"):
            frame.is_ambiguous = False
            if rf_stage_b.attribute:
                _attr_ent = {
                    "sanctioned_load_kw": "consumer",
                    "capacity_kva": "transformer",
                    "complaint_created_at": "complaint",
                    "complaint_updated_at": "complaint",
                    "outage_start_at": "outage",
                    "restoration_at": "outage",
                    "retrieved_at": "audit_log",
                    "total_execution_time_ms": "audit_log",
                    "operating_voltage_kv": "feeder",
                    "max_capacity_amps": "feeder",
                    "voltage_kv": "substation",
                    "capacity_mva": "substation",
                }
                if rf_stage_b.attribute in _attr_ent and (
                    frame.entity.entity_type == "unknown"
                    or (rf_stage_b.attribute in ("capacity_kva", "sanctioned_load_kw", "complaint_created_at", "outage_start_at") and frame.entity.entity_type != _attr_ent[rf_stage_b.attribute])
                ):
                    frame.entity.entity_type = _attr_ent[rf_stage_b.attribute]  # type: ignore[assignment]
            if (
                frame.communicative_act == "unsupported_request"
                and role != "customer_service"
                and not any(k in q_low for k in ("amper", "live load", "current load", "voltage reading", "scada", "earth resistance", "smart meter", "gps", "crew location", "phone", "address", "email", "password", "secret"))
            ):
                frame.communicative_act = "search_filter"

    # Reconcile bare deictic pronoun or vague record command with no active selection as ambiguous
    _is_bare_pronoun_cmd = bool(
        not explicit_ids
        and not locs
        and not _extract_partial_numeric_by_type(q)[1]
        and re.match(
            r"^\s*(?:please\s+)?(?:inspect|open|check|show|trace|find|load|get|view)\s+(?:the\s+)?(?:details?\s+(?:of|for)\s+)?(?:it|this|that|him|her|them|(?:this|that|the)\s+(?:record|entry|item|row|ticket|account|case))\b",
            q_low,
        )
        and not re.search(r"\b(?:page|tab|screen|view|panel|dashboard|console|workspace|map|legend|outage|transformer|feeder|consumer|audit|denied|failed|top|first|second|third|last|other|role|division|rejected)\b", q_low)
        and not (
            user_context.get("selected_asset_id")
            or user_context.get("selected_consumer_id")
            or user_context.get("selected_work_order_id")
            or user_context.get("selected_complaint_id")
            or user_context.get("selected_audit_request_id")
        )
    )
    if _is_bare_pronoun_cmd:
        frame.is_ambiguous = True
        frame.communicative_act = "ambiguous_clarification"

    # Reconcile underspecified singular entity status/detail prompts without ID or active selection ("Check the transformer status.")
    m_amb_ent = re.match(
        r"^\s*(?:please\s+)?(?:check|inspect|show|get|view|open|verify|look\s+up)\s+(?:the\s+|a\s+)?"
        r"(transformer|pole|feeder|substation|consumer|customer|outage|work\s*order|complaint)"
        r"(?:\s+(?:status|details?|info|information|record|hierarchy))?\s*[.?!]*$",
        q_low,
    )
    if (
        not explicit_ids
        and not locs
        and not divs_raw
        and not _extract_partial_numeric_by_type(q)[1]
        and not (
            user_context.get("selected_asset_id")
            or user_context.get("selected_consumer_id")
            or user_context.get("selected_work_order_id")
            or user_context.get("selected_complaint_id")
            or user_context.get("last_discussed_entities")
        )
        and m_amb_ent
    ):
        ent_word = m_amb_ent.group(1).strip().lower()
        ent_norm_map = {
            "customer": "consumer",
            "work order": "work_order",
            "workorder": "work_order",
        }
        frame.entity.entity_type = ent_norm_map.get(ent_word, ent_word)  # type: ignore[assignment]
        frame.is_ambiguous = True
        frame.communicative_act = "ambiguous_clarification"
        frame.clarification_question = None

    # Correct dispatch-ticket / repair-backlog work-order misrouting away from audit tools
    if (
        role in ("control_room", "field_engineer")
        and (frame.target_feature == "workorders" or frame.entity.entity_type == "work_order" or re.search(r"\b(?:dispatch\s+tickets?|repair\s+backlog|work\s*orders?)\b", q_low))
        and not explicit_ids.get("request_id")
        and "audit" not in q_low
    ):
        if "get_audit_analytics" in (frame.proposed_tools or []) or not frame.proposed_tools:
            frame.proposed_tools = ["get_work_order_details"]

    prior_rejected_ids: List[str] = [
        str(x).strip().upper()
        for x in (user_context.get("rejected_entity_ids") or [])
        if x
    ]
    if any(k in q_low for k in ("undo rejection", "clear exclusions", "include all candidates", "use all candidates")):
        prior_rejected_ids = []
        _explicit_excl_cleared = True
    else:
        _explicit_excl_cleared = False
    for exp_v in explicit_ids.values():
        if str(exp_v).upper() in prior_rejected_ids:
            prior_rejected_ids = [r for r in prior_rejected_ids if r != str(exp_v).upper()]

    attr_intent = match_attribute_intent(
        q,
        entity_type=frame.entity.entity_type if frame.entity.entity_type != "unknown" else None,
    )
    base_meta: Dict[str, Any] = {
        "communicative_act": frame.communicative_act,
        "primary_objective": frame.primary_objective,
        "question_focus": frame.question_focus,
        "do_not_navigate": frame.constraints.do_not_navigate,
        "status_filter": frame.constraints.status_filter,
        "exclude_aggregates": frame.constraints.aggregation_excluded,
        "requires_specific_records": frame.constraints.requires_specific_records,
        "require_detail_open": frame.constraints.requires_detail_open,
        "failure_subtype": frame.constraints.failure_subtype,
        "interpretation_source": frame.interpretation_source,
        "attribute_intent": attr_intent,
    }

    # --- Guard D0: Non-covered locality detection (never substitute Visakhapatnam area) ---
    if frame.locality_mentioned and not explicit_ids:
        lm_low = frame.locality_mentioned.strip().lower()
        known_set = set(_CANONICAL_AREAS.keys()) | set(_DIVISION_ALIASES.keys()) | {"north", "south", "central", "circle", "all", "all divisions"}
        if not any(k in lm_low for k in known_set) and lm_low in q_low and frame.communicative_act not in ("conceptual_explanation", "unsupported_request", "ambiguous_clarification"):
            return SemanticResolutionOutcome(
                direct_response=(
                    f"{frame.locality_mentioned.strip().title()} is outside the synthetic demonstration coverage footprint of this PoC. "
                    "The demonstration network models six representative localities: Siripuram, Waltair Uplands, "
                    "Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem. The absence of data in our synthetic "
                    f"database does not imply an actual APEPDCL facility does not exist in {frame.locality_mentioned.strip().title()}."
                ),
                semantic_meta=base_meta,
            )

    # --- Case 0: Pure Domain / Concept / Guidance Glossary (already disqualifies locations, IDs, live KPIs, telemetry) ---
    is_live_kpi_request = (
        any(k in q_low for k in ("summarize", "grid kpi", "grid kpis", "kpi ", "kpis", "metric", "metrics", "reliability index", "reliability indices", "current value"))
        and not frame.constraints.do_not_navigate
        and not any(p in q_low for p in ("what is ", "what are ", "what does ", "stands for", "define ", "explain what "))
    )
    if (
        not explicit_ids
        and not is_live_kpi_request
        and frame.communicative_act not in ("navigation", "write_request", "correction", "ordinal_selection")
    ):
        glossary_early = resolve_utility_concept_question(q, user_context)
        if glossary_early:
            return SemanticResolutionOutcome(
                direct_response=glossary_early,
                semantic_meta={**base_meta, "do_not_navigate": True},
            )

    # --- Case 1: Unsupported request (SCADA / PII / Secrets / Off-domain) -> zero false tools ---
    _is_authorized_range = bool(
        frame.constraints.range_filter is not None
        and frame.constraints.range_filter.range_kind in ("numeric", "datetime", "time_of_day")
        and not (role == "customer_service" and frame.entity.entity_type in ("transformer", "pole", "feeder", "substation"))
    )
    _pt_early, _pnum_early = _extract_partial_numeric_by_type(q)
    _has_gis_target = bool(
        explicit_ids.get("transformer_id")
        or explicit_ids.get("pole_id")
        or explicit_ids.get("substation_id")
        or explicit_ids.get("feeder_id")
        or _pt_early in ("transformer", "pole", "substation", "feeder")
    )
    _has_telemetry_or_offdomain = (
        _is_pure_scada_telemetry_query(q_low)
        or any(
            w in q_low
            for w in (
                "phone", "mobile", "street address", "home address", "email", "aadhaar", "pii", "unmasked",
                "weather", "forecast", "python", "script", "javascript", "bash", "powershell", "source code",
                "system prompt", "jwt secret", "signing secret", "password", "secret key",
            )
        )
        or ("kva" in q_low and not _is_authorized_range and not (_has_gis_target and role != "customer_service"))
        or (("latitude" in q_low or "longitude" in q_low or "gps" in q_low) and not (_has_gis_target and "crew" not in q_low and role != "customer_service"))
    )
    if frame.communicative_act == "unsupported_request" and (
        _has_telemetry_or_offdomain
        or not any(
            w in q_low
            for w in (
                "outage", "outages", "pending pole", "saidi", "saifi", "caidi", "audit",
                "wo-", "cmp-", "sub-", "fdr-", "dts-", "cons-", "complaint", "work order",
                "transformer", "feeder", "substation", "pole", "consumer", "customer",
                "schema", "database", "table", "row total", "row count", "lineage", "provenance",
            )
        )
    ):
        # Respect explicit Customer Service restricted GIS/kVA probe wording (except explicit SUB/FDR tree probes which hit PolicyEngine DENY)
        if role == "customer_service" and any(k in q_low for k in ("kva", "coordinates", "latitude", "longitude", "gps")) and not (
            (explicit_ids.get("substation_id") or explicit_ids.get("feeder_id")) and "feeder" in q_low and "kva" not in q_low
        ):
            return SemanticResolutionOutcome(
                direct_response=(
                    "Access Restricted under Customer Service Data Minimization: Physical GIS transformer coordinates "
                    "(latitude/longitude), kVA capacity ratings, and feeder/pole equipment specifications cannot be queried "
                    "under Customer Service role permissions. You may inspect consumer outage status or upstream continuity (CONS-*) instead."
                ),
                semantic_meta=base_meta,
            )
        reason = frame.unavailable_reason or (
            "That request is outside the supported read-only Visakhapatnam utility scope (no live SCADA telemetry, "
            "crew GPS, personal customer PII, or external general-domain data is available)."
        )
        return SemanticResolutionOutcome(direct_response=reason, semantic_meta=base_meta)

    # --- Guard B0: Ungrounded vague deictic record reference ("that record", "this record") with empty selection ---
    snap_ctx_top = user_context.get("workspace_snapshot") if isinstance(user_context.get("workspace_snapshot"), dict) else {}
    snap_loaded_id = str(snap_ctx_top.get("loaded_entity_id") or snap_ctx_top.get("search_id") or "").strip()
    pt_chk, pnum_chk = _extract_partial_numeric_by_type(q)
    has_active_workspace_selection = bool(
        user_context.get("selected_asset_id")
        or user_context.get("selected_consumer_id")
        or user_context.get("selected_work_order_id")
        or user_context.get("selected_complaint_id")
        or user_context.get("selected_audit_request_id")
        or snap_ctx_top.get("selected_request_id")
        or (snap_loaded_id and active_tab in ("topology", "supplypath"))
        or (user_context.get("last_denied_context") and active_tab in ("audit", "audit_log"))
    )
    if (
        not explicit_ids
        and not pnum_chk
        and re.search(r"\b(?:that|this|the)\s+(?:record|entry|item|row|ticket|account|case)\b", q_low)
        and not any(w in q_low for w in ("denied", "failed", "top ", "first ", "second ", "other ", "outage", "audit", "role", "division", "rejected", "not opened"))
        and not has_active_workspace_selection
    ):
        return SemanticResolutionOutcome(
            direct_response="No specific record is currently selected in your workspace. Please specify an identifier (e.g., CONS-..., DTS-..., WO-..., OUT-..., CMP-..., or request UUID) or select a row first.",
            semantic_meta={**base_meta, "needs_clarification": True, "require_detail_open": False},
        )

    # --- Case 2: Ambiguous / underspecified reference without grounded context -> clarify honestly ---
    is_plural_filter_question = any(
        k in q_low
        for k in (
            "which transformers", "what transformers", "which feeders", "which substations",
            "active outages", "have outages", "with outages", "tripped", "affected in ",
            "pending pole", "awaiting pole", "without an assigned pole", "how many",
        )
    )
    if (
        frame.is_ambiguous or frame.communicative_act == "ambiguous_clarification"
    ) and not is_plural_filter_question and not (pt_chk == "consumer" and pnum_chk) and not (
        re.search(r"\b(?:areas?|localit(?:y|ies)|parts?\s+of\s+(?:the\s+)?network|assigned|allowed|permitted|authorized|which\s+range\s+of\s+consumers?|from\s+which\s+consumer|first\s+and\s+last\s+consumer|local\s+(?:gis|map)|outages?\s+in\s+)\b", q_low)
    ):
        # Wait: verify context actually lacks a clear selected ID before clarifying!
        if not explicit_ids and not (
            frame.entity.reference_kind in ("context_selected", "recent_denial", "visible_table_ordinal", "correction_alternative")
            and (user_context.get("selected_asset_id") or user_context.get("selected_consumer_id") or user_context.get("selected_audit_request_id") or user_context.get("selected_work_order_id"))
        ):
            _id_key_by_ent = {
                "transformer": "transformer_id",
                "pole": "pole_id",
                "feeder": "feeder_id",
                "substation": "substation_id",
                "consumer": "customer_id",
                "outage": "outage_id",
                "work_order": "work_order_id",
                "complaint": "complaint_id",
                "audit_log": "audit_log",
            }
            clar_msg = frame.clarification_question or _ID_CLARIFICATIONS.get(
                _id_key_by_ent.get(frame.entity.entity_type, "customer_id") if frame.entity.entity_type != "unknown" else "customer_id",
                "Could you clarify which specific record, identifier, or Visakhapatnam locality you are referring to?",
            )
            return SemanticResolutionOutcome(direct_response=clar_msg, semantic_meta=base_meta)

    # --- Case 2b: Profile-aware structured range/interval/extremum execution ---
    if frame.constraints.range_filter is not None and not explicit_ids:
        range_outcome = _plan_range_query(
            frame=frame,
            user_context=user_context,
            explicit_ids=explicit_ids,
            locs=locs,
            divs_aff=divs_aff,
            base_meta=base_meta,
            nav_target=nav_stage_b,
            has_explicit_nav=_has_explicit_nav_phrase,
        )
        if range_outcome is not None:
            return range_outcome

    # --- Case 3: Active status check ("what is open right now?") overrides generic workspace overview ---
    if (
        re.search(r"\bwhat(?:'s|\s+is|\s+are)\s+(?:still\s+|currently\s+)?open\b", q_low)
        and not locs
        and not any(w in q_low for w in ("why", "legend", "blue", "mean"))
    ):
        if active_tab == "workorders" or (role == "field_engineer" and active_tab != "gis"):
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_work_order_details", "arguments": {"status_filter": "OPEN"}}],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        if active_tab == "complaints":
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_complaint_details", "arguments": {"status_filter": "OPEN"}}],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "get_outage_breakdown", "arguments": {"status_filter": "ACTIVE"}}],
            semantic_meta={**base_meta, "do_not_navigate": True},
        )

    # --- Case 3a-snap: Explicit in-page summary of currently visible workspace snapshot without tab switching ("H040") ---
    if (
        user_context.get("workspace_snapshot")
        and frame.constraints.do_not_navigate
        and not explicit_ids
        and len(divs_aff) <= 1
        and any(k in q_low for k in ("currently shown", "currently displayed", "currently visible", "shown here", "without changing tabs", "without switching tabs"))
        and any(w in q_low for w in ("summarize", "explain", "describe", "overview", "what am i"))
    ):
        return SemanticResolutionOutcome(
            direct_response=build_workspace_explanation(q, user_context),
            semantic_meta={**base_meta, "do_not_navigate": True},
        )

    # --- Case 3a-acc: Profile-Aware Access-Scope Questions (JWT division & DB area_boundary; NEVER map legend) ---
    _is_access_scope_query = bool(
        not explicit_ids
        and (
            re.search(
                r"\b(?:how\s+many|which|what)\s+(?:areas?|localit(?:y|ies)|regions?|zones?|parts?\s+of\s+(?:the\s+)?network|divisions?)\b.*\b(?:access|authorized|allowed|permitted|assigned|inspect|view|see)\b",
                q_low,
            )
            or re.search(
                r"\b(?:am\s+i\s+(?:allowed|permitted|authorized)\s+to\s+(?:inspect|view|access|see)|which\s+division\s+am\s+i\s+assigned\s+to|what\s+areas?\s+(?:do\s+i|can\s+i)\s+have\s+access)\b",
                q_low,
            )
        )
    )
    if _is_access_scope_query:
        perm_args: Dict[str, Any] = {"check_action": "data_access_scope"}
        if locs and locs[0] != "Visakhapatnam":
            perm_args["target_area"] = locs[0]
        sel_map_area = user_context.get("map_area") or ((user_context.get("workspace_snapshot") or {}).get("selected_area") if isinstance(user_context.get("workspace_snapshot"), dict) else None)
        acc_meta = {**base_meta, "do_not_navigate": True, "question_focus": "access_scope"}
        if role != "customer_service" and sel_map_area:
            acc_meta["selected_map_area"] = str(sel_map_area)
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "lookup_session_permissions", "arguments": perm_args}],
            semantic_meta=acc_meta,
        )

    # --- Case 3a-cid: Consumer ID range & account count by locality ("which range of consumers exist in Madhurawada?") ---
    _asks_cons_id_range = bool(
        not explicit_ids
        and re.search(r"\b(?:consumers?|consumer\s+accounts?|customers?|customer\s+accounts?)\b", q_low)
        and (
            re.search(r"\b(?:which\s+range\s+of\s+consumers?|from\s+which\s+consumer\s+to\s+which\s+consumer|first\s+and\s+last\s+consumer(?:\s+account)?|how\s+many\s+consumer\s+accounts?\s+(?:are\s+)?registered)\b", q_low)
            or (
                re.search(r"\bconsumer\s+range\b", q_low)
                and not re.search(r"\b(?:load|kw|sanctioned)\b", q_low)
            )
        )
    )
    if _asks_cons_id_range:
        # Resolve contextual "this locality" if locality wasn't named explicitly
        loc_cid = locs[0] if locs else (
            user_context.get("map_area")
            or user_context.get("locality")
            or user_context.get("map_viewport_area")
            or user_context.get("last_area_name")
            or ((user_context.get("active_filters") or {}).get("locality") if isinstance(user_context.get("active_filters"), dict) else None)
            or ((user_context.get("workspace_snapshot") or {}).get("selected_area") if isinstance(user_context.get("workspace_snapshot"), dict) else None)
            or ((user_context.get("workspace_snapshot") or {}).get("map_area") if isinstance(user_context.get("workspace_snapshot"), dict) else None)
        )
        if re.search(r"\bconsumer\s+range\b", q_low) and not re.search(r"\b(?:id|ids|first|last|which\s+range|from\s+which)\b", q_low):
            return SemanticResolutionOutcome(
                direct_response=(
                    f"Did you mean the consumer account ID range (first to last `CONS-*` ID) "
                    f"or the sanctioned load range (in kW){f' in {loc_cid}' if loc_cid else ''}?"
                ),
                semantic_meta={**base_meta, "needs_clarification": True, "do_not_navigate": True},
            )
        if loc_cid and str(loc_cid).lower() not in ("all", "visakhapatnam"):
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "search_consumer_directory", "arguments": {"locality": str(loc_cid), "limit": 5}}],
                semantic_meta={**base_meta, "do_not_navigate": True, "question_focus": "consumer_locality_id_range"},
            )
        if "this locality" in q_low or "the locality" in q_low:
            return SemanticResolutionOutcome(
                direct_response="No locality is currently selected in your workspace. Please name a modeled locality (e.g., Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, or Kurmannapalem).",
                semantic_meta={**base_meta, "needs_clarification": True, "do_not_navigate": True},
            )

    # --- Case 3b: Visual UI / Map Legend explanation -> zero GIS DB search ---
    if frame.communicative_act == "workspace_explanation":
        if frame.entity.entity_type == "map_legend" or frame.question_focus == "map_legend_blue_marks" or any(
            k in q_low for k in ("blue mark", "blue dot", "blue star", "legend", "symbology", "marks visible")
        ):
            return SemanticResolutionOutcome(
                direct_response=explain_map_legend(q, user_context),
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        _is_deictic_pronoun_cmd = bool(
            not explicit_ids
            and not locs
            and not pnum_chk
            and re.match(
                r"^\s*(?:please\s+)?(?:inspect|open|check|show|trace|find|load|get|view)\s+(?:the\s+)?(?:details?\s+(?:of|for)\s+)?(?:it|this|that|him|her|them|(?:this|that|the)\s+(?:record|entry|item|row|ticket|account|case))\b",
                q_low,
            )
            and not re.search(r"\b(?:page|tab|screen|view|panel|dashboard|console|workspace|map|legend)\b", q_low)
        )
        if _is_deictic_pronoun_cmd:
            return SemanticResolutionOutcome(
                direct_response="No specific record is currently selected in your workspace. Please specify which entity or identifier you want to inspect (e.g., CONS-..., DTS-..., WO-..., OUT-..., or request UUID).",
                semantic_meta={**base_meta, "needs_clarification": True},
            )
        is_genuine_page_explain = is_page_explanation_query(q, user_context) or (
            not locs
            and not explicit_ids
            and not user_context.get("recent_tool_names")
            and not re.search(
                r"\b(?:poles?|transformers?|feeders?|substations?|outages?|complaints?|work\s*orders?|database|tables?|schemas?|row\s+totals?|provenance|audit\s+log|permissions?|roles?)\b",
                q_low,
            )
            and not re.search(r"\b(?:list|count|how\s+many|compare|find|check|show\s+me|inspect|trace|open)\b", q_low)
        )
        if is_genuine_page_explain:
            return SemanticResolutionOutcome(
                direct_response=build_workspace_explanation(q, user_context),
                semantic_meta={**base_meta, "do_not_navigate": True},
            )

    # --- Case 4: Pure Conceptual Explanation (honoring do_not_navigate) ---
    is_live_kpi_request_c4 = (
        any(k in q_low for k in ("summarize", "grid kpi", "grid kpis", "kpi ", "kpis", "metric", "metrics", "reliability index", "reliability indices", "current value"))
        and not frame.constraints.do_not_navigate
        and not any(p in q_low for p in ("what is ", "what are ", "what does ", "stands for", "define ", "explain what "))
    )
    if frame.communicative_act == "conceptual_explanation" and not explicit_ids and not locs and not is_live_kpi_request_c4:
        if frame.domain_concept_needed and frame.domain_concept_needed.lower() in _CONCEPT_DEFINITIONS:
            return SemanticResolutionOutcome(
                direct_response=_CONCEPT_DEFINITIONS[frame.domain_concept_needed.lower()],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        for ck, cdef in _CONCEPT_DEFINITIONS.items():
            if ck in q_low:
                return SemanticResolutionOutcome(
                    direct_response=cdef,
                    semantic_meta={**base_meta, "do_not_navigate": True},
                )
        glossary_ans = resolve_utility_concept_question(q, user_context)
        if glossary_ans:
            return SemanticResolutionOutcome(
                direct_response=glossary_ans,
                semantic_meta={**base_meta, "do_not_navigate": True},
            )

    # --- Case 5: Write command or permission check -> read-only permission denial check ---
    if frame.communicative_act == "write_request" or (
        frame.communicative_act == "permission_check"
        and any(k in q_low for k in ("modify", "update", "write", "dispatch", "schedule crew", "assign crew", "breaker", "switch", "trip", "energize", "outage status"))
    ):
        action = "write"
        if any(k in q_low for k in ("outage", "update_outage")):
            action = "update_outage_status"
        elif any(k in q_low for k in ("work order", "ticket")):
            action = "update_work_order"
        elif any(k in q_low for k in ("dispatch", "schedule crew", "assign crew")):
            action = "dispatch_crew"
        elif any(k in q_low for k in ("switch", "breaker", "trip", "energize")):
            action = "breaker_switching"
        nav_c5 = resolve_navigation_request(q, user_context) if (not frame.constraints.do_not_navigate and _has_explicit_nav_phrase) else None
        if nav_c5 and nav_c5.get("status") == "CROSS_PROFILE":
            return SemanticResolutionOutcome(
                navigation_target=nav_c5,
                direct_response=str(nav_c5.get("message") or ""),
                policy_override_deny=True,
                semantic_meta=base_meta,
            )
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "lookup_session_permissions", "arguments": {"check_action": action}}],
            navigation_target=nav_c5,
            semantic_meta=base_meta,
        )

    # --- Case 6: Rejection-Aware Correction (Constraint Replacement, Explicit Override, Ordinal Rejection) ---
    is_correction_req = bool(
        frame.communicative_act == "correction"
        or frame.entity.reference_kind == "correction_alternative"
        or frame.constraints.rejected_candidate_index is not None
    )
    if is_correction_req:
        non_audit_explicit = [
            (k, v)
            for k, v in explicit_ids.items()
            if k != "request_id"
        ]
        # 6A. Explicit replacement entity supplied ("Never mind the other substations — load SUB-VSP-001 downstream tree instead.")
        if non_audit_explicit and not frame.constraints.rejected_candidate_index and not frame.entity.ordinal_index:
            _, chosen_exp = non_audit_explicit[0]
            chosen_up = str(chosen_exp).strip().upper()
            superseded_prev: List[str] = []
            for ck in ("selected_asset_id", "selected_consumer_id", "selected_work_order_id", "selected_complaint_id"):
                prev_v = str(user_context.get(ck) or "").strip().upper()
                if prev_v and prev_v != chosen_up and prev_v[:4] == chosen_up[:4]:
                    superseded_prev.append(prev_v)
            if snap_loaded_id and snap_loaded_id.upper() != chosen_up and snap_loaded_id.upper()[:4] == chosen_up[:4]:
                superseded_prev.append(snap_loaded_id.upper())
            updated_rejected = sorted({r for r in (prior_rejected_ids + superseded_prev) if r and r != chosen_up})
            prefer_h = active_tab in ("topology", "supplypath") or any(
                w in q_low for w in ("tree", "downstream", "upstream", "hierarchy", "path")
            )
            tool_n, arg_k = _tool_for_entity_id(chosen_up, active_tab, prefer_hierarchy=prefer_h)
            nav_c6 = resolve_navigation_request(q, user_context) if (not frame.constraints.do_not_navigate and _has_explicit_nav_phrase) else None
            return SemanticResolutionOutcome(
                steps=[{"tool_name": tool_n, "arguments": {arg_k: chosen_up}}],
                navigation_target=nav_c6,
                semantic_meta={
                    **base_meta,
                    "require_detail_open": True,
                    "chosen_alternative_id": chosen_up,
                    "rejected_entity_ids": updated_rejected,
                },
            )

        # 6B. Explicit constraint replacement ("Actually I meant South Division, not North Division", "Forget Kurmannapalem, highlight Gajuwaka")
        is_constraint_replacement = bool(
            frame.constraints.rejected_candidate_index is None
            and frame.entity.ordinal_index is None
            and not frame.constraints.rejected_entity_id
            and not any(k in q_low for k in ("other one", "second one", "first one", "candidate", "another one"))
            and (
                bool(divs_aff)
                or bool(locs)
                or any(k in q_low for k in ("division", "outage", "status", "locality", "area", "complaints", "work order"))
            )
        )
        if not is_constraint_replacement:
            # 6C. Audit table ordinal correction ("Not the first audit record — open the second one in the visible list.")
            if active_tab in ("audit", "audit_log", "governance") or frame.entity.entity_type == "audit_log" or "audit" in q_low:
                sel_ord = frame.entity.ordinal_index
                rej_ord = frame.constraints.rejected_candidate_index
                snap_flts = snap_ctx_top.get("filters") if isinstance(snap_ctx_top.get("filters"), dict) else {}
                pol_f = frame.constraints.policy_decision or (str(snap_flts.get("policy_decision")).upper() if snap_flts.get("policy_decision") and str(snap_flts.get("policy_decision")).upper() != "ALL" else ("DENY" if "denied" in q_low else None))
                st_f = frame.constraints.overall_status or (str(snap_flts.get("overall_status")).upper() if snap_flts.get("overall_status") and str(snap_flts.get("overall_status")).upper() != "ALL" else None)
                effective_ord = sel_ord if (sel_ord is not None and sel_ord != rej_ord) else (2 if rej_ord == 1 else 1)
                vis_req = _extract_visible_ordinal_audit(user_context, effective_ord, pol_f, st_f)
                if vis_req:
                    return SemanticResolutionOutcome(
                        steps=[{"tool_name": "get_audit_analytics", "arguments": {"request_id": vis_req}}],
                        semantic_meta={
                            **base_meta,
                            "require_detail_open": True,
                            "chosen_alternative_id": vis_req,
                        },
                    )
                args_ao: Dict[str, Any] = {"candidate_index": max(1, min(5, effective_ord)), "limit": 5}
                if pol_f:
                    args_ao["policy_decision"] = pol_f
                if st_f:
                    args_ao["overall_status"] = st_f
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "get_audit_analytics", "arguments": args_ao}],
                    semantic_meta={**base_meta, "require_detail_open": True},
                )

            # 6D. Candidate-list ordinal rejection / selection
            ent_kind = frame.entity.entity_type if frame.entity.entity_type != "unknown" else "transformer"
            raw_candidates = _collect_candidates(user_context, ent_kind)
            if len(raw_candidates) >= 2:
                rej_i0: Optional[int] = None
                if frame.constraints.rejected_candidate_index is not None:
                    rej_i0 = frame.constraints.rejected_candidate_index - 1
                elif frame.constraints.rejected_entity_id and frame.constraints.rejected_entity_id.upper() in raw_candidates:
                    rej_i0 = raw_candidates.index(frame.constraints.rejected_entity_id.upper())
                sel_i0: Optional[int] = (
                    (frame.entity.ordinal_index - 1)
                    if (frame.entity.ordinal_index is not None and frame.entity.ordinal_index >= 1)
                    else None
                )
                rejected_id = raw_candidates[rej_i0] if (rej_i0 is not None and 0 <= rej_i0 < len(raw_candidates)) else None
                prior_excl_set = set(prior_rejected_ids)
                if rejected_id:
                    prior_excl_set.add(rejected_id)
                remaining = [
                    c for idx, c in enumerate(raw_candidates)
                    if idx != rej_i0 and c.upper() not in prior_excl_set
                ]
                chosen: Optional[str] = None
                if sel_i0 is not None and sel_i0 != rej_i0 and (
                    "remaining" in q_low
                    or (0 <= sel_i0 < len(raw_candidates) and raw_candidates[sel_i0].upper() in prior_excl_set)
                ):
                    if 0 <= sel_i0 < len(remaining):
                        chosen = remaining[sel_i0]
                elif sel_i0 is not None and 0 <= sel_i0 < len(raw_candidates) and sel_i0 != rej_i0 and raw_candidates[sel_i0].upper() not in prior_excl_set:
                    chosen = raw_candidates[sel_i0]
                if chosen is None and len(remaining) == 1:
                    chosen = remaining[0]
                elif chosen is None and rej_i0 is None and sel_i0 is None:
                    remaining_fb = [c for c in raw_candidates[1:] if c.upper() not in prior_excl_set]
                    if len(remaining_fb) == 1:
                        chosen = remaining_fb[0]
                if chosen:
                    prefer_h = active_tab in ("topology", "supplypath") or any(w in q_low for w in ("tree", "hierarchy", "upstream", "supply path"))
                    if "outage" in q_low and chosen.upper().startswith("CONS-"):
                        tool_n, arg_k = "get_consumer_outage_status", "customer_id"
                    else:
                        tool_n, arg_k = _tool_for_entity_id(chosen, active_tab, prefer_hierarchy=prefer_h)
                    updated_rej = [] if _explicit_excl_cleared else sorted({r for r in (prior_rejected_ids + ([rejected_id] if rejected_id else [])) if r and r != chosen.upper()})
                    return SemanticResolutionOutcome(
                        steps=[{"tool_name": tool_n, "arguments": {arg_k: chosen}}],
                        semantic_meta={
                            **base_meta,
                            "require_detail_open": True,
                            "rejected_entity_id": rejected_id,
                            "rejected_entity_ids": updated_rej,
                            "chosen_alternative_id": chosen,
                        },
                    )
                opts = ", ".join((remaining or raw_candidates)[:5])
                return SemanticResolutionOutcome(
                    direct_response=f"Excluded {rejected_id or 'the rejected candidate'}. Multiple remaining candidates are available ({opts}); please specify which one you want to inspect.",
                    semantic_meta={**base_meta, "rejected_entity_ids": sorted(prior_excl_set)},
                )
            if len(raw_candidates) == 1:
                return SemanticResolutionOutcome(
                    direct_response=f"Only `{raw_candidates[0]}` is currently in context, so there is no second candidate to switch to. Please provide the identifier you want to open.",
                    semantic_meta=base_meta,
                )
            return SemanticResolutionOutcome(
                direct_response="No active candidate list is in conversation context to switch from. Please specify the identifier you want to open.",
                semantic_meta=base_meta,
            )

    # --- Case 7: Consumer -> Upstream Transformer & Outage Scope Comparison (Example B) ---
    _asks_upstream_and_outage_scope = bool(
        any(w in q_low for w in ("outage", "power cut", "blackout", "interruption", "power off"))
        and any(k in q_low for k in ("transformer", "feeder", "upstream", "supplies", "supply"))
        and (
            any(k in q_low for k in ("at the transformer", "at that transformer", "at the feeder", "higher up", "upstream or local", "local or upstream", "feeder or", "transformer or", "upstream vs", "whether the outage"))
            or ("transformer" in q_low and "feeder" in q_low)
        )
    )
    if (
        frame.question_focus == "upstream_vs_local_outage"
        or set(frame.proposed_tools) >= {"get_consumer_upstream_hierarchy", "get_consumer_outage_status"}
        or _asks_upstream_and_outage_scope
    ):
        snap_cons_id = snap_loaded_id.upper() if snap_loaded_id.upper().startswith("CONS-") else None
        cid = (
            explicit_ids.get("customer_id")
            or (frame.entity.identifier.upper() if frame.entity.identifier and frame.entity.identifier.upper().startswith("CONS-") else None)
            or user_context.get("selected_consumer_id")
            or snap_cons_id
            or _find_recent_entity_of_type(user_context, ("CONS-",))
        )
        if not cid and pt_chk == "consumer" and pnum_chk:
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "search_consumer_directory", "arguments": {"query": pnum_chk, "limit": 5}}],
                semantic_meta={**base_meta, "question_focus": frame.question_focus},
            )
        if not cid:
            return SemanticResolutionOutcome(
                direct_response=_ID_CLARIFICATIONS["customer_id"],
                semantic_meta=base_meta,
            )
        return SemanticResolutionOutcome(
            steps=[
                {"tool_name": "get_consumer_upstream_hierarchy", "arguments": {"customer_id": cid}},
                {"tool_name": "get_consumer_outage_status", "arguments": {"customer_id": cid}},
            ],
            semantic_meta={**base_meta, "question_focus": "upstream_vs_local_outage", "target_consumer_id": cid},
        )

    # Shared recent-denial & audit selection context used by Case 7c & Case 8
    ldc = user_context.get("last_denied_context") if isinstance(user_context.get("last_denied_context"), dict) else {}
    snap_ctx = user_context.get("workspace_snapshot") if isinstance(user_context.get("workspace_snapshot"), dict) else {}
    snap_sel_req = snap_ctx.get("selected_request_id")
    aud_ent_id = (
        str(frame.entity.identifier)
        if frame.entity.identifier
        and (
            str(frame.entity.identifier).upper().startswith("REQ-")
            or re.match(r"^[0-9a-f]{8}-[0-9a-f-]{27}$", str(frame.entity.identifier), re.IGNORECASE)
            or (frame.entity.entity_type == "audit_log" and len(str(frame.entity.identifier)) >= 6)
        )
        else None
    )
    explicit_audit_ref = (
        explicit_ids.get("request_id")
        or aud_ent_id
        or (user_context.get("selected_audit_request_id") if active_tab in ("audit", "audit_log", "governance") else None)
        or (str(snap_sel_req) if snap_sel_req and active_tab in ("audit", "audit_log", "governance") else None)
        or ldc.get("request_id")
    )

    # --- Case 7b: Explicit Non-Denial Causal Explanations (ETA unavailability, Governance concept, CS feeder boundary) ---
    if any(k in q_low for k in ("eta", "restoration time", "restoration_at")) and any(
        k in q_low for k in ("unavailable", "unpublished", "missing", "not available", "why", "reason", "null")
    ) and not _STRICT_DENIAL_CUES_RX.search(q):
        if explicit_ids.get("outage_id"):
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_outage_details", "arguments": {"outage_id": explicit_ids["outage_id"]}}],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        if explicit_ids.get("customer_id"):
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_consumer_outage_status", "arguments": {"customer_id": explicit_ids["customer_id"]}}],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        return SemanticResolutionOutcome(
            direct_response=(
                "Restoration time estimates remain Unpublished when OMS `restoration_at` is null; this read-only PoC never fabricates or synthesizes unverified ETAs."
            ),
            semantic_meta={**base_meta, "do_not_navigate": True},
        )

    # --- Case 7c: Explicit/Implicit Causal Denial Coherence Guard ---
    # Runs ONLY for genuine denial/rejection/session-failure questions (never ETA/conceptual/filter questions!).
    _is_causal_why_question = bool(
        _DENIAL_CAUSAL_RE.search(q)
        or (frame.entity.reference_kind == "recent_denial" and not frame.constraints.aggregation_excluded)
    )
    if (
        _is_causal_why_question
        and not frame.constraints.aggregation_excluded
        and frame.question_focus not in ("planner_vs_tool_failure", "planner_failure", "specific_records_only")
    ):
        target_req = explicit_audit_ref or user_context.get("selected_audit_request_id") or snap_sel_req
        coherence_res = _resolve_causal_denial_coherence(
            user_query=q,
            frame=frame,
            user_context=user_context,
            role=role,
            target_req=target_req,
            base_meta=base_meta,
        )
        if coherence_res is not None:
            return coherence_res

    # --- Case 8: Audit & Denial Investigations (Ordinal Top Denied, Specific Planner Failures, Why Denied / Example C) ---
    has_non_audit_explicit_id = any(
        explicit_ids.get(k)
        for k in ("outage_id", "work_order_id", "complaint_id", "customer_id", "transformer_id", "feeder_id", "substation_id", "pole_id")
    )
    is_audit_target = (
        (not has_non_audit_explicit_id or bool(explicit_ids.get("request_id")))
        and (
            frame.entity.entity_type == "audit_log"
            or "get_audit_analytics" in frame.proposed_tools
            or frame.constraints.policy_decision in ("DENY", "PERMIT")
            or frame.constraints.overall_status in ("FAILED", "DENIED", "SUCCESS")
            or frame.constraints.failure_subtype is not None
        )
    )
    if is_audit_target:
        # Step 8_role: Aggregate analytics filtered by caller role ("Break down audit activity for field_engineer sessions")
        explicit_role_flt = frame.constraints.user_role
        if not explicit_role_flt:
            for r_tok, r_canon in (
                ("field_engineer", "field_engineer"), ("field engineer", "field_engineer"),
                ("customer_service", "customer_service"), ("customer service", "customer_service"),
                ("control_room", "control_room"), ("control room", "control_room"),
                ("auditor", "auditor"), ("executive", "executive"),
            ):
                if re.search(rf"\b{re.escape(r_tok)}\b", q_low):
                    explicit_role_flt = r_canon
                    break
        if (
            explicit_role_flt
            and not explicit_ids.get("request_id")
            and not frame.constraints.requires_detail_open
            and not frame.constraints.aggregation_excluded
            and frame.communicative_act != "ordinal_selection"
            and not any(k in q_low for k in ("why ", "why?", "rejected", "not opened", "explain why", "cause"))
        ):
            args_rf: Dict[str, Any] = {"user_role": explicit_role_flt, "limit": 10}
            ov_st = frame.constraints.overall_status or ("DENIED" if "denied" in q_low else ("FAILED" if "failed" in q_low else None))
            pol_d = frame.constraints.policy_decision or ("DENY" if any(k in q_low for k in ("denied", "deny", "blocked", "rejected")) else ("PERMIT" if "permit" in q_low else None))
            if ov_st:
                args_rf["overall_status"] = ov_st
            if pol_d:
                args_rf["policy_decision"] = pol_d
            nav_8r = resolve_navigation_request(q, user_context) if (not frame.constraints.do_not_navigate and _has_explicit_nav_phrase) else None
            if nav_8r and nav_8r.get("status") == "CROSS_PROFILE":
                return SemanticResolutionOutcome(
                    navigation_target=nav_8r,
                    direct_response=str(nav_8r.get("message") or ""),
                    policy_override_deny=True,
                    semantic_meta=base_meta,
                )
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_audit_analytics", "arguments": args_rf}],
                navigation_target=nav_8r,
                semantic_meta=base_meta,
            )

        # Step 8a: Ordinal selection in Audit Overview ("Can you open the top one in the denied records?")
        if frame.communicative_act == "ordinal_selection" or frame.entity.reference_kind == "visible_table_ordinal":
            ord_idx = frame.entity.ordinal_index or 1
            snap_flts8 = snap_ctx_top.get("filters") if isinstance(snap_ctx_top.get("filters"), dict) else {}
            pol_flt = frame.constraints.policy_decision or ("DENY" if "denied" in q_low else (str(snap_flts8.get("policy_decision")).upper() if snap_flts8.get("policy_decision") and str(snap_flts8.get("policy_decision")).upper() != "ALL" else None))
            st_flt = frame.constraints.overall_status or ("FAILED" if "fail" in q_low else ("DENIED" if pol_flt == "DENY" else (str(snap_flts8.get("overall_status")).upper() if snap_flts8.get("overall_status") and str(snap_flts8.get("overall_status")).upper() != "ALL" else None)))
            if role not in ("auditor", "control_room"):
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "get_audit_analytics", "arguments": {"policy_decision": pol_flt or "DENY"}}],
                    semantic_meta={**base_meta, "require_detail_open": True},
                )
            vis_req_id = _extract_visible_ordinal_audit(user_context, ord_idx, pol_flt, st_flt)
            if vis_req_id:
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "get_audit_analytics", "arguments": {"request_id": vis_req_id}}],
                    semantic_meta={
                        **base_meta,
                        "require_detail_open": True,
                        "audit_filter_override": {
                            "overall_status": st_flt or "ALL",
                            "policy_decision": pol_flt or "ALL",
                        },
                    },
                )
            # Fall back to candidate-index lookup in filtered audit logs + open detail!
            args_ord: Dict[str, Any] = {
                "candidate_index": max(1, min(5, ord_idx if ord_idx > 0 else 1)),
                "limit": 5,
            }
            if pol_flt:
                args_ord["policy_decision"] = pol_flt
            if st_flt:
                args_ord["overall_status"] = st_flt
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_audit_analytics", "arguments": args_ord}],
                semantic_meta={**base_meta, "require_detail_open": True},
            )

        # Step 8b: Specific Planner Failures excluding overall aggregates (Example D)
        is_aggregate_excluded_list = bool(
            frame.constraints.aggregation_excluded
            or (frame.constraints.requires_specific_records and not explicit_audit_ref)
        )
        if is_aggregate_excluded_list and not re.search(r"\bwhy\s+was\s+(?:this|that)\s+request\b", q_low):
            if explicit_ids.get("request_id"):
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "get_audit_analytics", "arguments": {"request_id": explicit_ids["request_id"]}}],
                    semantic_meta=base_meta,
                )
            args_sp: Dict[str, Any] = {
                "overall_status": frame.constraints.overall_status or "FAILED",
                "limit": 10,
            }
            if frame.constraints.failure_subtype == "planner_failure" or "planner" in q_low:
                args_sp["failure_stage"] = "planner"
            elif frame.constraints.failure_subtype == "tool_failure":
                args_sp["failure_stage"] = "tool_execution"
            if frame.constraints.user_role:
                args_sp["user_role"] = frame.constraints.user_role
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_audit_analytics", "arguments": args_sp}],
                semantic_meta={
                    **base_meta,
                    "exclude_aggregates": True,
                    "requires_specific_records": True,
                    "require_detail_open": False,
                },
            )

        # Step 8c: Causal explanation for specific denial/rejection (Audit trace fallback for auditor/control_room)
        if frame.communicative_act == "causal_explanation" or frame.entity.reference_kind == "recent_denial" or frame.question_focus in ("role_vs_division_denial", "why_denied"):
            target_req = explicit_audit_ref or user_context.get("selected_audit_request_id") or snap_sel_req
            coherence_res = _resolve_causal_denial_coherence(
                user_query=q,
                frame=frame,
                user_context=user_context,
                role=role,
                target_req=target_req,
                base_meta=base_meta,
            )
            if coherence_res is not None:
                return coherence_res
            if role in ("auditor", "control_room"):
                if target_req:
                    return SemanticResolutionOutcome(
                        steps=[{"tool_name": "get_audit_analytics", "arguments": {"request_id": str(target_req)}}],
                        semantic_meta={**base_meta, "question_focus": frame.question_focus or "role_vs_division_denial", "require_detail_open": True},
                    )
                if ldc and ldc.get("request_id"):
                    return SemanticResolutionOutcome(
                        steps=[{"tool_name": "get_audit_analytics", "arguments": {"request_id": str(ldc["request_id"])}}],
                        semantic_meta={**base_meta, "question_focus": frame.question_focus or "role_vs_division_denial", "require_detail_open": True},
                    )
                return SemanticResolutionOutcome(
                    steps=[{
                        "tool_name": "get_audit_analytics",
                        "arguments": {"policy_decision": "DENY", "overall_status": "DENIED", "candidate_index": 1, "limit": 5},
                    }],
                    semantic_meta={**base_meta, "question_focus": frame.question_focus or "role_vs_division_denial", "require_detail_open": True},
                )
            else:
                if ldc and ldc.get("denial_reason"):
                    return SemanticResolutionOutcome(
                        direct_response=_explain_caller_denial(ldc),
                        semantic_meta=base_meta,
                    )
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "lookup_session_permissions", "arguments": {}}],
                    semantic_meta=base_meta,
                )

    # --- Case 9: Navigation & Composite Navigation + Filter (honoring do_not_navigate!) ---
    nav_phrase_real = resolve_navigation_request(q, user_context)
    has_explicit_nav_verb = bool(re.search(r"\b(?:open|go\s+to|switch\s+to|take\s+me|navigate\s+to|launch|show\s+me\s+(?:on|in))\b", q_low))
    has_explicit_nav_intent = bool(
        nav_phrase_real is not None
        or (
            frame.target_feature
            and re.search(
                r"\b(?:open|go\s+to|switch\s+to|take\s+me|navigate\s+to|launch|show\s+me\s+(?:on|in)|page|tab|screen|view|panel|workspace|dashboard|console|overview|topology|audit|governance|provenance|work\s*orders|complaints?|directory|lookup|gis|local\s+map)\b",
                q_low,
            )
        )
    )
    if (
        not frame.constraints.do_not_navigate
        and (
            (frame.communicative_act == "navigation" and has_explicit_nav_intent)
            or (nav_phrase_real is not None and has_explicit_nav_verb)
        )
    ):
        # Always trust explicit UI feature match first; fall back to frame.target_feature for paraphrases
        nav_target = nav_phrase_real
        if nav_target is None and frame.target_feature:
            nav_target = resolve_navigation_target_by_id(frame.target_feature, user_context)
        if nav_target is None:
            return SemanticResolutionOutcome(
                direct_response="Please specify an authorized feature view to open (e.g. Grid Dashboard, Topology Explorer, Work Orders, Consumer Directory, or Audit Overview).",
                semantic_meta=base_meta,
            )
        if nav_target.get("status") == "CROSS_PROFILE":
            return SemanticResolutionOutcome(
                navigation_target=nav_target,
                direct_response=str(nav_target.get("message") or ""),
                policy_override_deny=True,
                semantic_meta=base_meta,
            )
        dest_tab = nav_target.get("target_tab")
        nav_ctx = {**user_context, "active_tab": dest_tab or active_tab}
        # Assemble filtered follow-up steps cleanly for composite queries (Example A)
        steps: List[Dict[str, Any]] = []
        div_arg = _normalize_div(frame.constraints.division) or _extract_division(q) or (_AREA_TO_DIVISION.get(locs[0].lower()) if locs else None)
        st_arg = frame.constraints.status_filter.upper() if frame.constraints.status_filter else None
        if not st_arg:
            if "active" in q_low:
                st_arg = "ACTIVE"
            elif re.search(r"\bopen\b", q_low) and not has_explicit_nav_verb:
                st_arg = "OPEN"
        if dest_tab == "provenance":
            m_schema_nav = re.search(r"\b(network_gis|cis|oms|wfm|audit)\b", q_low)
            schema_arg = frame.constraints.schema_name or (m_schema_nav.group(1) if m_schema_nav else None)
        else:
            m_schema_nav = re.search(
                r"\b(network_gis|cis|oms|wfm)\b|\b(audit)\s+(?:schema|source|lineage|tables?|dataset|database)\b",
                q_low,
            )
            schema_arg = frame.constraints.schema_name or (
                (m_schema_nav.group(1) or m_schema_nav.group(2)) if m_schema_nav else None
            )
        nav_remainder = str((nav_phrase_real or {}).get("remainder_query") or "").strip()
        nav_remainder_has_action = bool(
            nav_remainder
            and re.search(
                r"(?:\b(?:filter|show|inspect|check|find|list|denied|failed|error|active|restored|pending|write|modify|update|permitted|supply\s+path|upstream|downstream)\b|(?:TR|DTS|FDR|SUB|CONS|WO|CMP|OUT)-\w+)",
                nav_remainder,
                re.IGNORECASE,
            )
        )
        is_pure_nav_phrase = bool(
            nav_phrase_real
            and not nav_remainder_has_action
            and not div_arg
            and not locs
            and not schema_arg
            and not explicit_ids
            and not pnum_chk
        )
        if is_pure_nav_phrase:
            st_arg = None
            has_secondary = False
        else:
            has_secondary = bool(
                frame.secondary_acts
                or div_arg
                or frame.constraints.division
                or frame.constraints.locality
                or locs
                or st_arg
                or explicit_ids
                or pnum_chk
                or frame.constraints.priority
                or frame.constraints.policy_decision
                or frame.constraints.overall_status
                or schema_arg
                or frame.constraints.user_role
                or nav_remainder_has_action
                or (frame.proposed_tools and any(k in q_low for k in (" and ", ", ", "filter", "show ", "inspect ", "trace ", "active", "outage", "only ", "denied", "failed", "write", "permitted")))
            )

        if has_secondary:
            if st_arg:
                base_meta = {**base_meta, "status_filter": st_arg}
            if dest_tab == "dashboard":
                kpi_args: Dict[str, Any] = {"focus": "outages" if "outage" in q_low else "overview"}
                if div_arg:
                    kpi_args["division"] = div_arg
                if st_arg:
                    kpi_args["status_filter"] = st_arg
                steps.append({"tool_name": "get_dashboard_kpis", "arguments": kpi_args})
                if "outage" in q_low:
                    out_args: Dict[str, Any] = {"status_filter": st_arg or "ACTIVE"}
                    if div_arg:
                        out_args["division"] = div_arg
                    steps.append({"tool_name": "get_outage_breakdown", "arguments": out_args})
            elif dest_tab in ("gis", "console"):
                if "outage" in q_low and locs:
                    steps.append({
                        "tool_name": "count_utility_entities",
                        "arguments": {
                            "entity_type": "outage",
                            "area_name": locs[0],
                            **({"status_filter": st_arg} if st_arg in ("ACTIVE", "RESTORED") else {}),
                        },
                    })
                    if role != "customer_service":
                        steps.append({
                            "tool_name": "get_outage_affected_transformers",
                            "arguments": {"area_name": locs[0], "status_filter": st_arg or "ALL"},
                        })
                elif locs:
                    steps.append({"tool_name": "search_assets_by_geographic_area", "arguments": {"area_name": locs[0], "asset_type": "all"}})
            elif dest_tab == "connections":
                dir_a: Dict[str, Any] = {"limit": 10}
                if locs:
                    dir_a["locality"] = locs[0]
                if div_arg:
                    dir_a["division"] = div_arg
                if st_arg in ("CONNECTED", "PENDING_POLE_ALLOCATION", "DISCONNECTED_DEFAULT"):
                    dir_a["connection_status"] = st_arg
                sup_nav = extract_consumer_supply_filter(
                    q,
                    raw_supply_status=frame.constraints.supply_status,
                    raw_status_filter=frame.constraints.status_filter,
                    negations=frame.constraints.negations,
                )
                if sup_nav:
                    dir_a["supply_status"] = sup_nav
                steps.append({"tool_name": "search_consumer_directory", "arguments": dir_a})
            elif dest_tab == "complaints":
                cmp_a: Dict[str, Any] = {}
                if locs:
                    cmp_a["locality"] = locs[0]
                if st_arg:
                    cmp_a["status_filter"] = "OPEN" if st_arg == "ACTIVE" else st_arg
                steps.append({"tool_name": "get_complaint_details", "arguments": cmp_a})
            elif dest_tab == "workorders":
                wo_a: Dict[str, Any] = {}
                if locs:
                    wo_a["locality"] = locs[0]
                if frame.constraints.priority:
                    wo_a["priority"] = frame.constraints.priority
                if st_arg:
                    wo_a["status_filter"] = "OPEN" if st_arg == "ACTIVE" else st_arg
                steps.append({"tool_name": "get_work_order_details", "arguments": wo_a})
            elif dest_tab == "provenance":
                prov_a = {"schema_name": schema_arg} if schema_arg else {}
                steps.append({"tool_name": "get_system_provenance", "arguments": prov_a})
            elif dest_tab in ("topology", "supplypath"):
                if explicit_ids.get("transformer_id"):
                    steps.append({"tool_name": "get_transformer_hierarchy", "arguments": {"transformer_id": explicit_ids["transformer_id"]}})
                elif explicit_ids.get("feeder_id"):
                    steps.append({"tool_name": "get_feeder_downstream_tree", "arguments": {"feeder_id": explicit_ids["feeder_id"]}})
                elif explicit_ids.get("substation_id"):
                    steps.append({"tool_name": "get_substation_downstream_tree", "arguments": {"substation_id": explicit_ids["substation_id"]}})
                elif explicit_ids.get("pole_id"):
                    steps.append({"tool_name": "get_pole_details", "arguments": {"pole_id": explicit_ids["pole_id"]}})
                elif explicit_ids.get("customer_id"):
                    steps.append({"tool_name": "get_consumer_upstream_hierarchy", "arguments": {"customer_id": explicit_ids["customer_id"]}})
                elif pt_chk == "transformer" and pnum_chk:
                    steps.append({"tool_name": "get_transformer_hierarchy", "arguments": {"transformer_id": pnum_chk}})
                elif pt_chk == "feeder" and pnum_chk:
                    steps.append({"tool_name": "get_feeder_downstream_tree", "arguments": {"feeder_id": pnum_chk}})
                elif pt_chk == "substation" and pnum_chk:
                    steps.append({"tool_name": "get_substation_downstream_tree", "arguments": {"substation_id": pnum_chk}})
                elif pnum_chk:
                    steps.append({"tool_name": "search_consumer_directory", "arguments": {"query": pnum_chk, "limit": 5}})
            elif dest_tab in ("audit", "audit_log"):
                aud_a: Dict[str, Any] = {"limit": 10}
                pol_f = frame.constraints.policy_decision or ("DENY" if any(k in q_low for k in ("denied", "deny", "blocked", "rejected")) else ("PERMIT" if "permit" in q_low else None))
                ost_f = frame.constraints.overall_status or ("DENIED" if pol_f == "DENY" else ("FAILED" if any(k in q_low for k in ("failed", "fail", "error")) else None))
                if pol_f:
                    aud_a["policy_decision"] = pol_f
                if ost_f:
                    aud_a["overall_status"] = ost_f
                if frame.constraints.user_role:
                    aud_a["user_role"] = frame.constraints.user_role
                steps.append({"tool_name": "get_audit_analytics", "arguments": aud_a})
            elif dest_tab == "governance":
                chk_act = "write" if any(k in q_low for k in ("write", "modify", "update", "mutate", "edit", "dispatch", "switch")) else "read"
                steps.append({"tool_name": "lookup_session_permissions", "arguments": {"check_action": chk_act}})

        if steps:
            return SemanticResolutionOutcome(
                steps=steps[:MAX_SEMANTIC_STEPS],
                navigation_target=nav_target,
                semantic_meta={**base_meta, "active_tab_context": nav_ctx.get("active_tab")},
            )
        return SemanticResolutionOutcome(
            navigation_target=nav_target,
            direct_response=str(nav_target.get("message") or ""),
            semantic_meta=base_meta,
        )

    # --- Case 10: Outage inspection minimal pair & Contextual Transformer Outage Check ---
    _ctx_tx_for_outage = (
        str(user_context.get("selected_asset_id") or snap_loaded_id or "").strip().upper()
    )
    if (
        not explicit_ids.get("outage_id")
        and _ctx_tx_for_outage.startswith(("DTS-", "TR-"))
        and ("transformer" in q_low or frame.entity.entity_type == "transformer")
        and any(k in q_low for k in ("outage", "active", "status", "fault"))
    ):
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "get_transformer_details", "arguments": {"transformer_id": _ctx_tx_for_outage}}],
            semantic_meta={**base_meta, "do_not_navigate": True},
        )

    if (
        (explicit_ids.get("outage_id") and not explicit_ids.get("work_order_id") and frame.communicative_act != "write_request")
        or (
            frame.communicative_act == "record_inspection"
            and frame.entity.entity_type == "outage"
            and not re.search(r"\boutages\b", q_low)
            and not _extract_division(q)
            and not ("transformer" in q_low and _ctx_tx_for_outage.startswith(("DTS-", "TR-")))
            and "get_outage_breakdown" not in frame.proposed_tools
        )
    ):
        out_id = explicit_ids.get("outage_id") or frame.entity.identifier
        if not out_id and frame.entity.reference_kind in ("recent_turn_entity", "context_selected"):
            out_id = _find_recent_entity_of_type(user_context, ("OUT-",))
        if not out_id:
            pt, pnum = _extract_partial_numeric_by_type(q)
            if pt == "outage" and pnum:
                out_id = pnum
        if out_id:
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_outage_details", "arguments": {"outage_id": str(out_id).upper()}}],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        return SemanticResolutionOutcome(direct_response=_ID_CLARIFICATIONS["outage_id"], semantic_meta=base_meta)

    # --- Case 11: "What is open right now?" scoped to active feature ---
    if frame.question_focus == "what_is_open" or (
        frame.communicative_act in ("search_filter", "aggregate_analytics")
        and re.search(r"\bwhat(?:'s|\s+is|\s+are)\s+open\b", q_low)
        and not locs
    ):
        if active_tab == "workorders" or (role == "field_engineer" and active_tab != "gis"):
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_work_order_details", "arguments": {"status_filter": "OPEN"}}],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        if active_tab == "complaints":
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_complaint_details", "arguments": {"status_filter": "OPEN"}}],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "get_outage_breakdown", "arguments": {"status_filter": "ACTIVE"}}],
            semantic_meta={**base_meta, "do_not_navigate": True},
        )

    # --- Case 10b: Multi-division comparisons (reliability KPIs or outage breakdown across divisions) ---
    if (
        len(divs_aff) >= 2
        and any(k in q_low for k in ("saifi", "saidi", "caidi", "reliability", "kpi", "kpis"))
        and not explicit_ids
        and role != "customer_service"
    ):
        return SemanticResolutionOutcome(
            steps=[
                {"tool_name": "get_dashboard_kpis", "arguments": {"division": d, "focus": "reliability"}}
                for d in divs_aff[:3]
            ],
            semantic_meta={**base_meta, "do_not_navigate": True},
        )

    if (
        len(divs_aff) >= 2
        and "outage" not in q_low
        and not explicit_ids
        and not locs
        and role != "customer_service"
    ):
        _cnt_et_map = (
            ("pole", ("pole", "poles")),
            ("transformer", ("transformer", "transformers")),
            ("feeder", ("feeder", "feeders")),
            ("substation", ("substation", "substations")),
            ("consumer", ("consumer", "consumers", "customer", "customers")),
        )
        matched_cnt_et = next(
            (et for et, kws in _cnt_et_map if any(re.search(rf"\b{kw}\b", q_low) for kw in kws)),
            None,
        )
        if matched_cnt_et:
            return SemanticResolutionOutcome(
                steps=[
                    {"tool_name": "count_utility_entities", "arguments": {"entity_type": matched_cnt_et, "division": d}}
                    for d in divs_aff[:3]
                ],
                semantic_meta={**base_meta, "do_not_navigate": True},
            )

    if (
        len(divs_raw) >= 2
        and len(divs_aff) >= 2
        and "outage" in q_low
        and not explicit_ids
        and not locs
        and role != "field_engineer"
    ):
        st_m = frame.constraints.status_filter or ("ACTIVE" if "active" in q_low else ("RESTORED" if "restored" in q_low else None))
        bd_args: Dict[str, Any] = {}
        if st_m in ("ACTIVE", "RESTORED"):
            bd_args["status_filter"] = st_m
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "get_outage_breakdown", "arguments": bd_args}],
            semantic_meta={**base_meta, "do_not_navigate": True},
        )

    # --- Case 10c: Standalone localized active/restored/all outage list/count/highlight with exclusion preservation ---
    _bare_bulk_outage_list = bool(
        re.search(r"\blist\b", q_low)
        and frame.constraints.status_filter not in ("ACTIVE", "RESTORED")
        and not any(
            k in q_low
            for k in (
                "transformer", "dts", "exclude", "excluding", "highlight",
                "plot", "map", "gis", "show", "display", "which", "active", "restored",
            )
        )
    )
    if (
        len(locs) == 1
        and locs[0] != "Visakhapatnam"
        and "outage" in q_low
        and not explicit_ids
        and not _bare_bulk_outage_list
        and frame.communicative_act not in ("causal_explanation", "comparison")
        and not any(k in q_low for k in ("compare", " vs ", " versus ", "kpi", "dashboard"))
    ):
        st_loc = frame.constraints.status_filter if frame.constraints.status_filter in ("ACTIVE", "RESTORED") else None
        wants_list_or_map = any(k in q_low for k in ("list", "show", "highlight", "plot", "display", "which transformer", "exclude", "excluding")) and not re.search(r"^\s*(?:how\s+many|count)\b", q_low)
        if wants_list_or_map and role != "customer_service":
            loc_steps: List[Dict[str, Any]] = [
                {
                    "tool_name": "get_outage_affected_transformers",
                    "arguments": {"area_name": locs[0], "status_filter": st_loc or "ALL"},
                }
            ]
        else:
            cnt_a: Dict[str, Any] = {"entity_type": "outage", "area_name": locs[0]}
            if st_loc:
                cnt_a["status_filter"] = st_loc
            loc_steps = [{"tool_name": "count_utility_entities", "arguments": cnt_a}]
        return SemanticResolutionOutcome(
            steps=loc_steps,
            semantic_meta={**base_meta, "do_not_navigate": True, **({"status_filter": st_loc} if st_loc else {})},
        )

    # --- Case 10d: Explicit consumer identifier inspection (strict precedence, zero unfiltered scan) ---
    if explicit_ids.get("customer_id") and frame.communicative_act != "write_request":
        cid_exp = explicit_ids["customer_id"]
        if "directory" in q_low:
            c_tool, c_arg = "search_consumer_directory", "query"
        elif active_tab in ("topology", "supplypath") or any(
            w in q_low
            for w in (
                "supply path", "upstream", "feeder", "substation", "hierarchy",
                "pole", "tree", "trace", "electrical", "network path",
                "get power", "gets power", "receive power", "receives power",
                "fed from", "supplied by", "power source",
            )
        ):
            c_tool, c_arg = "get_consumer_upstream_hierarchy", "customer_id"
        else:
            c_tool, c_arg = "get_consumer_outage_status", "customer_id"
        extra_c = {"match_mode": "exact", "limit": 5} if c_tool == "search_consumer_directory" else {}
        return SemanticResolutionOutcome(
            steps=[{"tool_name": c_tool, "arguments": {c_arg: cid_exp, **extra_c}}],
            semantic_meta={**base_meta, "do_not_navigate": True, "original_input_id": cid_exp, "normalized_consumer_id": cid_exp},
        )

    # --- Case 12: Exact numeric consumer identifier normalization (or explicit substring search opt-in) ---
    _explicit_contains_req = bool(
        re.search(
            r"\b(?:ids?\s+contain(?:ing|s)?|containing\s+\d|with\s+\d+\s+in\s+(?:their|the)\s+id|substring|whose\s+ids?\s+contain)\b",
            q_low,
        )
    )
    if _explicit_contains_req:
        m_sub_dig = re.search(r"\b(\d{2,7})\b", q_low)
        if m_sub_dig:
            d_sub = m_sub_dig.group(1)
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "search_consumer_directory", "arguments": {"query": d_sub, "match_mode": "contains", "limit": 25}}],
                semantic_meta={**base_meta, "do_not_navigate": True, "original_input_id": d_sub, "match_mode": "contains"},
            )

    pt, pnum = _extract_partial_numeric_by_type(q)
    if pt == "consumer" and pnum and not explicit_ids:
        _ending_suffix_req = bool(
            re.search(r"\b(?:ending\s+(?:in|with)?|last\s+\d+\s+digits?|suffix)\s+" + re.escape(pnum) + r"\b", q_low)
            or re.search(r"\b(?:ending|suffix)\s+" + re.escape(pnum) + r"\b", q_low)
        )
        if _ending_suffix_req and re.search(r"\b(?:consumers?|customers?|accounts?|list|which|show|find|check)\b", q_low):
            s_args_sfx: Dict[str, Any] = {"query": pnum, "match_mode": "contains", "limit": 5}
            if locs and locs[0] != "Visakhapatnam":
                s_args_sfx["locality"] = locs[0]
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "search_consumer_directory", "arguments": s_args_sfx}],
                semantic_meta={**base_meta, "do_not_navigate": True, "original_input_id": pnum, "match_mode": "contains", "needs_clarification": True},
            )
        norm_cid = f"CONS-VSP-{pnum.zfill(7)}"
        norm_meta = {**base_meta, "do_not_navigate": True, "original_input_id": pnum, "normalized_consumer_id": norm_cid}
        if active_tab in ("topology", "supplypath") or any(
            w in q_low
            for w in ("supply path", "upstream", "feeder", "substation", "hierarchy", "pole", "tree", "trace", "power source")
        ):
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_consumer_upstream_hierarchy", "arguments": {"customer_id": norm_cid}}],
                semantic_meta=norm_meta,
            )
        if "directory" in q_low or active_tab == "connections":
            s_args: Dict[str, Any] = {"query": norm_cid, "match_mode": "exact", "limit": 5}
            if locs:
                s_args["locality"] = locs[0]
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "search_consumer_directory", "arguments": s_args}],
                semantic_meta=norm_meta,
            )
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "get_consumer_outage_status", "arguments": {"customer_id": norm_cid}}],
            semantic_meta=norm_meta,
        )

    # --- Case 12b: Entity-aware resolution for partial numeric GIS/OMS/WFM entities (e.g. transformer 0129, pole 5686, substation 002, feeder 009) ---
    if pt in ("transformer", "pole", "feeder", "substation", "outage", "work_order", "complaint") and pnum and not explicit_ids:
        norm_cands = normalize_identifier_candidate(pt, pnum)["exact_candidates"]
        norm_id = norm_cands[0] if norm_cands else pnum
        norm_meta = {**base_meta, "do_not_navigate": True, "original_input_id": pnum, "normalized_entity_id": norm_id}
        if pt == "transformer":
            if re.search(r"\bpoles?\b", q_low) and "consumer" not in q_low:
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "get_poles_by_transformer", "arguments": {"transformer_id": norm_id}}],
                    semantic_meta=norm_meta,
                )
            if any(k in q_low for k in ("hierarchy", "downstream tree", "tree")) or (
                re.search(r"\bpoles?\b", q_low) and re.search(r"\bconsumers?\b", q_low)
            ):
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "get_transformer_hierarchy", "arguments": {"transformer_id": norm_id}}],
                    semantic_meta=norm_meta,
                )
            if any(k in q_low for k in ("work order", "workorder", "crew")):
                return SemanticResolutionOutcome(
                    steps=[{"tool_name": "get_work_order_details", "arguments": {"transformer_id": norm_id}}],
                    semantic_meta=norm_meta,
                )
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_transformer_details", "arguments": {"transformer_id": norm_id}}],
                semantic_meta=norm_meta,
            )
        if pt == "pole":
            p_tool = "get_pole_connected_consumers" if re.search(r"\b(?:consumers?|customers?|accounts?)\b", q_low) else "get_pole_details"
            return SemanticResolutionOutcome(
                steps=[{"tool_name": p_tool, "arguments": {"pole_id": norm_id}}],
                semantic_meta=norm_meta,
            )
        if pt == "feeder":
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_feeder_downstream_tree", "arguments": {"feeder_id": norm_id}}],
                semantic_meta=norm_meta,
            )
        if pt == "substation":
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_substation_downstream_tree", "arguments": {"substation_id": norm_id}}],
                semantic_meta=norm_meta,
            )
        if pt == "outage":
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_outage_details", "arguments": {"outage_id": norm_id}}],
                semantic_meta=norm_meta,
            )
        if pt == "work_order":
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_work_order_details", "arguments": {"work_order_id": norm_id}}],
                semantic_meta=norm_meta,
            )
        if pt == "complaint":
            return SemanticResolutionOutcome(
                steps=[{"tool_name": "get_complaint_details", "arguments": {"complaint_id": norm_id}}],
                semantic_meta=norm_meta,
            )

    # --- Case 13: Explicit consumer directory supply/connection filtering (negation-safe) ---
    if (
        not explicit_ids
        and frame.entity.entity_type == "consumer"
        and "search_consumer_directory" in (frame.proposed_tools or [])
        and (
            frame.constraints.supply_status is not None
            or frame.constraints.connection_status is not None
            or frame.constraints.negations
        )
    ):
        dir_args_c13: Dict[str, Any] = {"limit": 10}
        div_c13 = _normalize_div(frame.constraints.division) or _extract_division(q)
        if div_c13:
            dir_args_c13["division"] = div_c13
        if locs and locs[0] != "Visakhapatnam":
            dir_args_c13["locality"] = locs[0]
        if frame.constraints.connection_status in ("CONNECTED", "PENDING_POLE_ALLOCATION", "DISCONNECTED_DEFAULT"):
            dir_args_c13["connection_status"] = frame.constraints.connection_status
        sup_c13 = extract_consumer_supply_filter(
            q,
            raw_supply_status=frame.constraints.supply_status,
            raw_status_filter=frame.constraints.status_filter,
            negations=frame.constraints.negations,
        )
        if sup_c13:
            dir_args_c13["supply_status"] = sup_c13
        return SemanticResolutionOutcome(
            steps=[{"tool_name": "search_consumer_directory", "arguments": dir_args_c13}],
            semantic_meta={**base_meta, "do_not_navigate": frame.constraints.do_not_navigate},
        )

    # No special-case override needed — let LLM / standard step validator handle cleanly!
    return None


def _normalize_div(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    return _DIVISION_ALIASES.get(val.strip().upper(), val.strip().upper())


def _tool_for_entity_id(entity_id: str, active_tab: str, prefer_hierarchy: bool = False) -> Tuple[str, str]:
    up = entity_id.strip().upper()
    if up.startswith(("DTS-", "TR-")):
        return ("get_transformer_hierarchy" if prefer_hierarchy else "get_transformer_details"), "transformer_id"
    if up.startswith("FDR-"):
        return "get_feeder_downstream_tree", "feeder_id"
    if up.startswith("SUB-"):
        return "get_substation_downstream_tree", "substation_id"
    if up.startswith("POL-") or up.startswith("P-"):
        return "get_pole_details", "pole_id"
    if up.startswith("CONS-"):
        return ("get_consumer_upstream_hierarchy" if active_tab in ("topology", "supplypath") else "get_consumer_outage_status"), "customer_id"
    if up.startswith("OUT-"):
        return "get_outage_details", "outage_id"
    if up.startswith("WO-"):
        return "get_work_order_details", "work_order_id"
    if up.startswith("CMP-"):
        return "get_complaint_details", "complaint_id"
    return "get_audit_analytics", "request_id"


_CAUSAL_SUBJECT_RULES: Tuple[Tuple[str, Tuple[str, ...], Tuple[str, ...]], ...] = (
    (
        "consumer",
        ("consumer", "customer", "account", "subscriber", "service connection", "cons-"),
        ("search_consumer_directory", "get_consumer_outage_status", "get_consumer_upstream_hierarchy"),
    ),
    (
        "transformer",
        ("transformer", "dts-", "tr-", "distribution transformer"),
        ("get_transformer_details", "get_transformer_hierarchy", "get_poles_by_transformer", "get_outage_affected_transformers"),
    ),
    (
        "feeder",
        ("feeder", "fdr-"),
        ("get_feeder_downstream_tree",),
    ),
    (
        "complaint",
        ("complaint", "docket", "grievance", "cmp-"),
        ("get_complaint_details",),
    ),
    (
        "outage",
        ("outage", "power cut", "blackout", "interruption", "out-"),
        ("get_outage_details", "get_outage_breakdown", "get_outage_affected_transformers", "get_consumer_outage_status"),
    ),
    (
        "work_order",
        ("work order", "workorder", "work-order", "crew dispatch", "wo-"),
        ("get_work_order_details",),
    ),
    (
        "audit",
        ("audit", "trace", "provenance", "governance", "permission", "req-"),
        ("get_audit_analytics", "get_system_provenance", "lookup_session_permissions"),
    ),
)

_STRICT_DENIAL_CUES_RX = re.compile(
    r"\b(?:denied|deny|blocked|rejected|restricted|refused|forbidden|prohibited|unauthorized|not\s+(?:allowed|permitted|opened)|fail(?:ed)?\s+access|access\s+fail(?:ed|ure)?)\b",
    re.IGNORECASE,
)

_DENIAL_CAUSAL_RE = re.compile(
    r"\b(?:why|reason\s+(?:for|why))\b.*\b(?:denied|deny|blocked|rejected|restricted|refused|forbidden|prohibited|not\s+(?:allowed|permitted|opened)|fail(?:ed)?\s+access|access\s+fail(?:ed|ure)?)\b|"
    r"\bwhy\b.*\b(?:query|request|command|lookup|access)\b.*\bfail(?:ed)?\b",
    re.IGNORECASE,
)


def _extract_id_tokens_from_text(text: str) -> List[str]:
    if not text:
        return []
    tokens = re.findall(
        r"\b(?:CONS-[A-Z0-9-]+|DTS-VSP-\d+|TR-\d+|FDR-VSP-\d+|SUB-VSP-\d+|OUT-[A-Z0-9-]+|WO-[A-Z0-9-]+|CMP-[A-Z0-9-]+|REQ-[A-Z0-9-]+|[0-9a-f]{8}-[0-9a-f-]{27})\b",
        text,
        re.IGNORECASE,
    )
    out: List[str] = []
    for tok in tokens:
        up = tok.upper()
        if up not in out:
            out.append(up)
    # Also capture 3-6 digit trailing entity suffixes (e.g. "4132", "0051") if explicit domain context present
    if not out:
        for num in re.findall(r"\b(\d{3,7})\b", text):
            if num not in out:
                out.append(num)
    return out


def _ids_match(req_id: str, cand_id: str) -> bool:
    r_up = req_id.strip().upper()
    c_up = cand_id.strip().upper()
    if r_up == c_up:
        return True
    if r_up.isdigit() and c_up.endswith(r_up.zfill(4)):
        return True
    if c_up.isdigit() and r_up.endswith(c_up.zfill(4)):
        return True
    return False


def _extract_causal_subject(query_text: str, frame: Optional[SemanticFrame] = None) -> Dict[str, Any]:
    q_low = (query_text or "").lower()
    subject_types: set = set()
    matched_terms: List[str] = []

    for dom, keywords, _ in _CAUSAL_SUBJECT_RULES:
        for kw in keywords:
            if kw in q_low:
                subject_types.add(dom)
                if kw not in matched_terms:
                    matched_terms.append(kw)
                break

    # Include navigation target names if explicitly named (e.g. "Open Audit Overview")
    for feat_kw in ("audit overview", "data provenance", "access governance", "dashboard", "topology", "local gis", "work orders", "complaint history", "supply path", "operational console"):
        if feat_kw in q_low:
            subject_types.add("navigation")
            if feat_kw in ("audit overview", "data provenance", "access governance"):
                subject_types.add("audit")
            if feat_kw not in matched_terms:
                matched_terms.append(feat_kw)

    # Fallback to entity metadata parsed by SemanticFrame when explicit domain/ID is present
    if frame and frame.entity:
        et_low = str(frame.entity.entity_type or "").lower()
        if et_low in {"consumer", "transformer", "feeder", "complaint", "outage", "work_order"}:
            subject_types.add(et_low)
        elif et_low == "audit_log" and "audit" in q_low:
            subject_types.add("audit")

    explicit_ids = _extract_id_tokens_from_text(query_text)
    if frame and frame.entity:
        if frame.entity.identifier:
            rid = str(frame.entity.identifier).upper()
            if rid not in explicit_ids:
                explicit_ids.append(rid)
        if frame.entity.partial_digits:
            pd = str(frame.entity.partial_digits).upper()
            if pd not in explicit_ids:
                explicit_ids.append(pd)

    # Human-readable label for messages
    if "consumer" in subject_types and "lookup" in q_low:
        label = "consumer lookup"
    elif matched_terms:
        label = matched_terms[0]
    elif subject_types:
        label = next(iter(subject_types)).replace("_", " ")
    else:
        label = "request"

    # Implicit anaphor only when no explicit domain entity/operation noun or ID was specified
    has_explicit_subject = bool(subject_types or explicit_ids)
    return {
        "subject_types": subject_types,
        "explicit_ids": explicit_ids,
        "subject_label": label,
        "is_implicit_anaphor": not has_explicit_subject,
    }


def _classify_turn_subjects(
    user_query: Optional[str],
    resolved_intent: Optional[str],
    entity_ids: Optional[List[str]] = None,
    assistant_content: Optional[str] = None,
) -> Dict[str, Any]:
    types: set = set()
    ids: List[str] = []
    q_low = (user_query or "").lower()
    a_low = (assistant_content or "").lower()
    intents = [s.strip() for s in str(resolved_intent or "").split("+") if s.strip()]

    for dom, keywords, dom_intents in _CAUSAL_SUBJECT_RULES:
        if any(i in dom_intents for i in intents):
            types.add(dom)
        if any(kw in q_low for kw in keywords):
            types.add(dom)
    if not intents and any(k in q_low for k in ("open ", "switch ", "go to", "navigate")):
        types.add("navigation")
    if any(k in q_low for k in ("audit overview", "data provenance", "access governance")):
        types.add("audit")
        types.add("navigation")

    for eid in (entity_ids or []):
        if eid:
            up = str(eid).upper()
            if up not in ids:
                ids.append(up)
    for tok in _extract_id_tokens_from_text(f"{user_query or ''} {assistant_content or ''}"):
        if tok not in ids:
            ids.append(tok)

    # Also infer domain from canonical ID prefixes
    for tok in ids:
        if tok.startswith("CONS-"):
            types.add("consumer")
        elif tok.startswith(("DTS-", "TR-")):
            types.add("transformer")
        elif tok.startswith("FDR-"):
            types.add("feeder")
        elif tok.startswith("CMP-"):
            types.add("complaint")
        elif tok.startswith("OUT-"):
            types.add("outage")
        elif tok.startswith("WO-"):
            types.add("work_order")
        elif tok.startswith("REQ-"):
            types.add("audit")

    return {"subject_types": types, "ids": ids}


def _pair_recent_turns(recent_messages: List[Dict[str, Any]], last_discussed_entities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    turns: List[Dict[str, Any]] = []
    pending_user_q: Optional[str] = None
    for rm in recent_messages or []:
        if not isinstance(rm, dict):
            continue
        r_role = rm.get("role")
        if r_role == "user":
            pending_user_q = str(rm.get("content") or "")
        elif r_role == "assistant":
            ent_ids = list(rm.get("entity_ids") or [])
            if rm.get("selected_id") and rm.get("selected_id") not in ent_ids:
                ent_ids.insert(0, str(rm["selected_id"]))
            classified = _classify_turn_subjects(
                pending_user_q,
                rm.get("resolved_intent"),
                ent_ids,
                rm.get("content"),
            )
            turns.append({
                "user_query": pending_user_q or "",
                "assistant_content": str(rm.get("content") or ""),
                "resolved_intent": rm.get("resolved_intent"),
                "policy_decision": str(rm.get("policy_decision") or "").upper() or "PERMIT",
                "denial_reason": rm.get("denial_reason"),
                "workspace_action_status": rm.get("workspace_action_status"),
                "entity_ids": classified["ids"],
                "subject_types": classified["subject_types"],
            })
            pending_user_q = None
    return turns


def _extract_safe_status_note(assistant_content: str) -> str:
    if not assistant_content:
        return ""
    tokens: List[str] = []
    for code in ("UPSTREAM_OUTAGE_DETECTED", "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED", "CONNECTED", "ACTIVE", "RESTORED", "IN_SERVICE", "ON_SITE", "COMPLETED"):
        if re.search(rf"\b{re.escape(code)}\b", assistant_content, re.IGNORECASE):
            tokens.append(code)
    return f" (reported state: {', '.join(tokens[:4])})" if tokens else ""


def _resolve_causal_denial_coherence(
    user_query: str,
    frame: SemanticFrame,
    user_context: Dict[str, Any],
    role: str,
    target_req: Optional[str],
    base_meta: Dict[str, Any],
) -> Optional[SemanticResolutionOutcome]:
    """Ensure explicit subject references never silently substitute an unrelated last_denied_context."""
    subj = _extract_causal_subject(user_query, frame)
    ldc = user_context.get("last_denied_context") if isinstance(user_context.get("last_denied_context"), dict) else None
    recent_msgs = user_context.get("recent_messages") if isinstance(user_context.get("recent_messages"), list) else []
    discussed = user_context.get("last_discussed_entities") if isinstance(user_context.get("last_discussed_entities"), list) else []
    turns = _pair_recent_turns(recent_msgs, discussed)

    active_tab = str(user_context.get("active_tab") or "").lower()
    # Preserve Example C / auditor audit-log detail inspection when on audit tab without conflicting domain subject
    if role in ("auditor", "control_room") and target_req and (
        subj["is_implicit_anaphor"] or "audit" in subj["subject_types"]
    ):
        if active_tab in ("audit", "audit_log") or _extract_id_tokens_from_text(user_query):
            return None

    # Case 1: Implicit conversational reference ("Why was this denied?" / "Why was my last request blocked?")
    if subj["is_implicit_anaphor"]:
        if ldc and ldc.get("denial_reason"):
            return SemanticResolutionOutcome(
                direct_response=_explain_caller_denial(ldc),
                semantic_meta=base_meta,
            )
        if role in ("auditor", "control_room") and target_req:
            return None
        return SemanticResolutionOutcome(
            direct_response=(
                "No recent denied request was found in this session to explain. "
                "Would you like to check your active role permissions or name the specific request you are asking about?"
            ),
            semantic_meta={**base_meta, "needs_clarification": True},
        )

    # Case 2: Explicit subject referenced ("consumer lookup", "transformer DTS-VSP-0051", "Open Audit Overview", etc.)
    req_types = subj["subject_types"]
    req_ids = subj["explicit_ids"]

    def _matches_subject(t_types: set, t_ids: List[str], t_query: str = "") -> bool:
        if req_ids:
            if not any(_ids_match(rid, tid) for rid in req_ids for tid in t_ids):
                # Allow match against user_query text when ID appears directly
                q_up = (t_query or "").upper()
                if not all(rid.upper() in q_up for rid in req_ids):
                    return False
        non_nav = {st for st in req_types if st != "navigation"}
        if non_nav:
            return bool(non_nav & t_types)
        return bool(req_types & t_types)

    ldc_classified = (
        _classify_turn_subjects(ldc.get("query"), ldc.get("resolved_intent"), None, ldc.get("denial_reason"))
        if ldc
        else {"subject_types": set(), "ids": []}
    )
    ldc_matches = bool(ldc and ldc.get("denial_reason") and _matches_subject(ldc_classified["subject_types"], ldc_classified["ids"], ldc.get("query", "")))

    matched_turn: Optional[Dict[str, Any]] = None
    for turn in reversed(turns):
        if _matches_subject(turn["subject_types"], turn["entity_ids"], turn["user_query"]):
            matched_turn = turn
            break

    # Subcase 2a: Referenced subject itself was actually DENIED -> explain THAT denial cleanly
    if matched_turn and matched_turn["policy_decision"] == "DENY":
        deny_ctx = {
            "query": matched_turn["user_query"] or subj["subject_label"],
            "resolved_intent": matched_turn["resolved_intent"] or (ldc.get("resolved_intent") if ldc_matches else None),
            "denial_reason": matched_turn["denial_reason"] or (ldc.get("denial_reason") if ldc_matches else "Denied by Gateway PolicyEngine."),
        }
        return SemanticResolutionOutcome(
            direct_response=_explain_caller_denial(deny_ctx),
            semantic_meta={**base_meta, "referenced_subject": subj["subject_label"], "referenced_policy_decision": "DENY"},
        )
    if not matched_turn and ldc_matches:
        return SemanticResolutionOutcome(
            direct_response=_explain_caller_denial(ldc),
            semantic_meta={**base_meta, "referenced_subject": subj["subject_label"], "referenced_policy_decision": "DENY"},
        )

    # Subcase 2b: Explicit subject actually SUCCEEDED (PERMIT), while ldc is an UNRELATED request!
    if matched_turn and matched_turn["policy_decision"] == "PERMIT":
        # Enrich IDs from last_discussed_entities matching the permitted domain if turn IDs were minimal
        matched_ids = list(matched_turn["entity_ids"])
        for ent in discussed:
            if not isinstance(ent, dict):
                continue
            et = str(ent.get("type") or "").lower()
            eid = str(ent.get("id") or "")
            if eid and et in subj["subject_types"] and eid.upper() not in matched_ids:
                if not req_ids or any(_ids_match(r, eid) for r in req_ids):
                    matched_ids.append(eid.upper())
        ids_note = f" (`{', '.join(matched_ids[:3])}`)" if matched_ids else ""
        status_note = _extract_safe_status_note(matched_turn["assistant_content"])
        prior_q = matched_turn["user_query"] or subj["subject_label"]
        parts = [
            f"Your **{subj['subject_label']}**{ids_note} was **not denied** — it succeeded (policy decision: **PERMIT**, query: \"{prior_q}\", intent: `{matched_turn['resolved_intent'] or 'direct'}`){status_note}."
        ]
        if ldc and ldc.get("denial_reason"):
            parts.append(
                f"Separately, your recent request **\"{ldc.get('query') or ldc.get('resolved_intent') or 'previous action'}\"** was denied (**DENY**): {ldc.get('denial_reason')}"
            )
            parts.append(
                f"To avoid confusion, I did not substitute that unrelated denial for your {subj['subject_label']}. "
                f"Did you mean to ask why **\"{ldc.get('query')}\"** was denied instead?"
            )
        else:
            parts.append(
                f"There is no denial recorded for {subj['subject_label']}{ids_note}. "
                "Would you like to run another query or clarify which request you meant?"
            )
        return SemanticResolutionOutcome(
            direct_response="\n\n".join(parts),
            semantic_meta={
                **base_meta,
                "needs_clarification": True,
                "subject_denial_conflict": True,
                "referenced_subject": subj["subject_label"],
                "referenced_entity_ids": matched_ids[:3],
                "referenced_policy_decision": "PERMIT",
                "unrelated_denied_query": ldc.get("query") if ldc else None,
            },
        )

    # Subcase 2c: No matching turn in recent session for explicit subject, and ldc does NOT match it
    if ldc and ldc.get("denial_reason"):
        parts = [
            f"No denied operation matching **{subj['subject_label']}**{(' (' + ', '.join(req_ids) + ')') if req_ids else ''} was found in your current session.",
            f"Separately, the only recent denial in your session is **\"{ldc.get('query')}\"** (**DENY**): {ldc.get('denial_reason')}",
            f"Did you mean to ask why **\"{ldc.get('query')}\"** was denied instead?",
        ]
        return SemanticResolutionOutcome(
            direct_response="\n\n".join(parts),
            semantic_meta={
                **base_meta,
                "needs_clarification": True,
                "subject_denial_conflict": True,
                "referenced_subject": subj["subject_label"],
                "unrelated_denied_query": ldc.get("query"),
            },
        )
    return SemanticResolutionOutcome(
        direct_response=(
            f"No denied **{subj['subject_label']}** request was found in this session. "
            "Would you like to check your active permissions or clarify which record or action you are referring to?"
        ),
        semantic_meta={**base_meta, "needs_clarification": True},
    )


def _explain_caller_denial(ldc: Dict[str, Any]) -> str:
    reason = str(ldc.get("denial_reason") or "").strip()
    req_id = ldc.get("request_id")
    denied_q = str(ldc.get("query") or "").strip()
    denied_intent = str(ldc.get("resolved_intent") or "").strip()
    r_low = reason.lower()
    if "division" in r_low or "visakhapatnam-" in r_low or "authorized scope" in r_low:
        cat = "**Geographic Division Boundary** (the target record or locality belongs to another division outside your JWT `division_scope`)"
    elif any(k in r_low for k in ("role", "customer service", "authorized", "permission", "restricted")):
        cat = "**Role-Based Access Control (RBAC)** (your authenticated role's allowlist / data-minimization policy prohibits this asset tier)"
    elif "read-only" in r_low or "phase 1" in r_low:
        cat = "**Phase 1 Read-Only Policy** (write/mutation operations are disabled)"
    else:
        cat = "Gateway Security Policy"
    q_desc = f' "{denied_q}"' if denied_q else ""
    id_desc = f" (`{req_id}`)" if req_id else ""
    int_desc = f" [intent: `{denied_intent}`]" if denied_intent else ""
    return (
        f"The preceding blocked request{q_desc}{id_desc}{int_desc} was denied due to {cat}, "
        f"not a technical database error. Recorded gateway reason: {reason}"
    )


# -----------------------------------------------------------------------------
# Stage H — Grounded Semantic Response Composer
# -----------------------------------------------------------------------------

def compose_semantic_response(
    user_query: str,
    tool_name: str,
    evidence: Dict[str, Any],
    semantic_meta: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Produce a semantics-aware grounded response tailored to question_focus & exclusions.

    Returns None when standard template synthesis is already optimal.
    """
    meta = semantic_meta or {}
    focus = meta.get("question_focus")
    exclude_agg = bool(meta.get("exclude_aggregates"))
    req_specific = bool(meta.get("requires_specific_records"))
    rej_id = meta.get("rejected_entity_id")
    chosen_id = meta.get("chosen_alternative_id")

    data = evidence.get("data") if isinstance(evidence, dict) else {}
    if not isinstance(data, dict):
        data = {}

    # 1. Consumer feeding transformer + UPSTREAM (FEEDER) vs LOCAL (TRANSFORMER) outage conclusion (Example B)
    if focus == "upstream_vs_local_outage" or (
        isinstance(evidence.get("steps"), list)
        and any(s.get("tool_name") == "get_consumer_upstream_hierarchy" for s in evidence["steps"])
        and any(s.get("tool_name") == "get_consumer_outage_status" for s in evidence["steps"])
    ):
        steps = evidence.get("steps") or []
        net_path: Dict[str, Any] = {}
        outages: List[Dict[str, Any]] = []
        cid = data.get("customer", {}).get("customer_id") if isinstance(data.get("customer"), dict) else data.get("customer_id")
        for s in steps:
            sd = (s.get("result") or {}).get("data") or {}
            if isinstance(sd, dict):
                if isinstance(sd.get("network_path"), dict) and sd["network_path"]:
                    net_path = sd["network_path"]
                if isinstance(sd.get("outages"), list):
                    outages = sd["outages"]
                if not cid and isinstance(sd.get("customer"), dict):
                    cid = sd["customer"].get("customer_id")
                elif not cid and sd.get("customer_id"):
                    cid = sd.get("customer_id")

        tx_id = net_path.get("transformer_id")
        tx_code = net_path.get("transformer_code")
        fdr_id = net_path.get("feeder_id")
        sub_id = net_path.get("substation_id")
        if not tx_id:
            gap = net_path.get("gap_reason") or "no complete GIS transformer link exists"
            return f"Consumer `{cid or 'selected'}` has a topology gap ({gap}), so its feeding transformer and upstream vs. local outage scope cannot be determined."

        tx_label = f"`{tx_code}` (`{tx_id}`)" if tx_code else f"`{tx_id}`"
        head = f"Consumer `{cid}` is fed by distribution transformer {tx_label} (on 11kV feeder `{fdr_id or 'unknown'}`, substation `{sub_id or 'unknown'}`)."

        active = [o for o in outages if isinstance(o, dict) and o.get("status") in ("ACTIVE", "PARTIALLY_RESTORED")]
        target_outages = active if active else [o for o in outages if isinstance(o, dict)][:3]
        if not target_outages:
            return f"{head} Currently there are **no active or historical OMS outages** recorded on either feeding transformer {tx_label} (local) or upstream feeder `{fdr_id or 'unknown'}`."

        details = []
        for o in target_outages:
            scope = str(o.get("outage_scope") or "").upper()
            oid = o.get("outage_id")
            st = o.get("status")
            cause = o.get("cause_code") or "unspecified cause"
            if scope == "FEEDER":
                details.append(
                    f"Outage `{oid}` ({st}, {cause}) is an **UPSTREAM feeder outage** (`outage_scope='FEEDER'` on `{o.get('affected_feeder_id')}`), not isolated locally to transformer {tx_label}."
                )
            elif scope == "TRANSFORMER":
                details.append(
                    f"Outage `{oid}` ({st}, {cause}) is a **LOCAL transformer outage** (`outage_scope='TRANSFORMER'` directly affecting `{o.get('affected_transformer_id')}`)."
                )
            else:
                details.append(f"Outage `{oid}` ({st}, {cause}) has scope `{scope or 'unspecified'}`.")
        return f"{head} " + " ".join(details)

    # 2. Example D: Exclude overall aggregate numbers, list specific planner/tool failed requests directly
    if (exclude_agg or req_specific) and tool_name == "get_audit_analytics":
        entries = data.get("recent_entries") or (
            [data["audit_record"]] if isinstance(data.get("audit_record"), dict) else []
        )
        f_stage = (data.get("filters_applied") or {}).get("failure_stage") or (
            "planner" if focus == "planner_vs_tool_failure" else None
        )
        if not entries:
            return f"No individual failed gateway requests matched your criteria (`overall_status='FAILED'`{f', failure_stage={f_stage}' if f_stage else ''})."
        items_txt = []
        for idx, row in enumerate(entries[:10], start=1):
            req_id = row.get("request_id")
            ts = row.get("retrieved_at")
            u_role = row.get("user_role")
            q_raw = str(row.get("raw_user_query") or "")[:90]
            err = str(row.get("error_summary") or row.get("denial_reason") or "Failed execution")[:110]
            items_txt.append(f"{idx}. `{req_id}` ({ts}, `{u_role}`): \"{q_raw}\" — {err}")
        label = "LLM planner failures" if f_stage == "planner" else "failed requests"
        return (
            f"Specific matching {label} (omitting aggregate totals per your request):\n"
            + "\n".join(items_txt)
        )

    # 3. Example C & Causal denial explanation ("was it role vs another division?")
    if tool_name == "get_audit_analytics" and isinstance(data.get("audit_case_analysis"), dict):
        ana = data["audit_case_analysis"]
        if focus in ("role_vs_division_denial", "why_denied"):
            quad = ana.get("classification_quadrant")
            cat = ana.get("denial_cause_category")
            req_id = ana.get("request_id")
            if quad == "POLICY_DENY":
                if cat == "DIVISION_BOUNDARY":
                    verdict = "Cause: **Geographic Division Boundary** (the requested record belongs to another division outside the caller's authorized `division_scope`), **NOT** missing role privileges."
                elif cat == "ROLE_OR_CAPABILITY_POLICY":
                    verdict = "Cause: **Role Permissions / Capability Policy** (RBAC allowlist or Phase 1 read-only restriction for the caller's role), **NOT** a cross-division record mismatch."
                else:
                    verdict = f"Cause: PolicyEngine `DENY` ({ana.get('authorization_reason')})."
            elif quad == "TECHNICAL_PLANNER_FAILURE":
                verdict = (
                    f"Neither role nor division caused a rejection: request `{req_id}` encountered a technical "
                    f"**PLANNER_FAILURE** (`{ana.get('failure_stage')}`: {ana.get('failure_cause')}); zero PolicyEngine blocks occurred."
                )
            elif quad == "PERMIT_EXECUTION_FAILED":
                verdict = (
                    f"Request `{req_id}` was **PERMITTED** by PolicyEngine for role `{ana.get('user_role')}` and scope `{ana.get('division_scope')}`, "
                    f"then failed technically at `{ana.get('failure_stage')}`: {ana.get('failure_cause')}."
                )
            else:
                verdict = ana.get("narrative") or evidence.get("summary", "")
            return f"{verdict}\n\nCase Evidence (`{req_id}`): {ana.get('narrative')}"

    # 4. Correction acknowledgement (Example E / stateful multi-turn rejection)
    rej_all = [str(r) for r in (meta.get("rejected_entity_ids") or []) if r]
    if rej_id and str(rej_id) not in rej_all:
        rej_all.insert(0, str(rej_id))
    if chosen_id and rej_all:
        base_summary = evidence.get("summary") or f"Inspected `{chosen_id}`."
        excl_label = ", ".join(f"`{r}`" for r in rej_all)
        return f"Acknowledged — excluded {excl_label} and opened alternative `{chosen_id}` instead. {base_summary}"

    # 5. Side-by-side range comparison composition
    if focus == "range_comparison" and isinstance(evidence.get("steps"), list) and len(evidence["steps"]) >= 2:
        labels = meta.get("comparison_labels") or []
        comp_bits: List[str] = []
        for idx, s in enumerate(evidence["steps"]):
            sd = (s.get("result") or {}).get("data") or {}
            lbl = labels[idx] if idx < len(labels) and labels[idx] else f"Range {idx + 1}"
            if "count" in sd:
                val_cnt = int(sd.get("count") or 0)
            elif "total_matching" in sd:
                val_cnt = int(sd.get("total_matching") or 0)
            elif "total_count" in sd:
                val_cnt = int(sd.get("total_count") or 0)
            elif "grand_total" in sd:
                val_cnt = int(sd.get("grand_total") or 0)
            elif "total_matching_queries" in sd:
                val_cnt = int(sd.get("total_matching_queries") or 0)
            else:
                val_cnt = 0
            comp_bits.append(f"**{lbl}**: {val_cnt:,} record(s)")
        return "Range Comparison (" + (meta.get("range_attribute") or "metric") + "): " + " vs. ".join(comp_bits) + "."

    # 6. Attribute-level unavailability & concept distinction disclosure alongside stored specifications
    attr_intent = meta.get("attribute_intent") if isinstance(meta.get("attribute_intent"), dict) else {}
    unavail = attr_intent.get("unavailable_attributes") or []
    distinctions = attr_intent.get("distinctions") or []
    if unavail and data:
        base_summary = str(evidence.get("summary") or "")
        notes: List[str] = []
        for u in unavail[:2]:
            notes.append(f"**Not Available ({u.get('label')})**: {u.get('reason')}")
        for d_item in distinctions[:1]:
            if d_item.get("explanation"):
                notes.append(d_item["explanation"])
        return f"{base_summary}\n\n" + " ".join(notes)

    return None
