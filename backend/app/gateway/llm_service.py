"""Provider-Independent LLM Service Interface and Adapters.

Implements:
1. BaseLLMService: Abstract interface defining plan_intent and synthesize_response.
2. MockLLMService: Deterministic, repeatable test provider.
3. OllamaLLMService: Local Ollama adapter for Qwen3 4B Instruct (default runtime).
4. MistralLLMService: Hosted API adapter for Mistral Small 4 (mistral-small-2603).
5. GeminiLLMService: Optional Google Gemini REST adapter for gemini-3.5-flash-lite.
6. get_llm_service: Factory resolving active provider via settings.APP_LLM_PROVIDER.
"""

from abc import ABC, abstractmethod
import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional
import httpx
from pydantic import BaseModel, Field

from backend.app.config import settings
from backend.app.gateway.concept_glossary import resolve_utility_concept_question
from backend.app.gateway.domain_catalog import match_attribute_intent, normalize_identifier_candidate
from backend.app.gateway.semantic_engine import (
    SemanticFrame,
    compose_semantic_response,
    interpret_with_ollama,
    parse_semantic_frame_offline,
    resolve_and_plan_from_frame,
    _extract_affirmative_localities,
    _extract_all_divisions_raw,
    _extract_division,
    _extract_explicit_ids,
    _extract_localities,
    _extract_partial_numeric_by_type,
    _extract_status_filter_with_exclusions,
    extract_consumer_supply_filter,
    has_pending_pole_allocation_intent,
)
from backend.app.gateway.semantic_intent import parse_semantic_intent
from backend.app.gateway.workspace_explainer import (
    build_workspace_explanation,
    is_page_explanation_query,
    resolve_navigation_request,
    resolve_navigation_target_by_id,
)

logger = logging.getLogger(__name__)


class LLMProviderError(Exception):
    """Exception raised when an external LLM provider encounters a connection, timeout, or formatting error."""
    pass


# -----------------------------------------------------------------------------
# Exchange Models
# -----------------------------------------------------------------------------

MAX_TOOL_CALLS_PER_TURN = 3


class ProposedToolStep(BaseModel):
    """Single bounded read-only step inside a multi-step gateway plan."""
    tool_name: str = Field(..., description="Approved tool name")
    arguments: Dict[str, Any] = Field(default_factory=dict, description="Validated tool arguments")


class ProposedToolCall(BaseModel):
    """Structured proposal from LLM intent planner (single or bounded multi-step)."""
    tool_name: Optional[str] = Field(None, description="Name of the primary selected tool, or None if direct answer")
    arguments: Dict[str, Any] = Field(default_factory=dict, description="Extracted primary tool parameters")
    steps: List[ProposedToolStep] = Field(default_factory=list, description="Bounded sequence of up to MAX_TOOL_CALLS_PER_TURN tool calls")
    navigation_target: Optional[Dict[str, Any]] = Field(None, description="Optional resolved UI navigation directive for NAVIGATE_TO_FEATURE")
    semantic_meta: Dict[str, Any] = Field(default_factory=dict, description="Semantic interpretation & UI synchronization directives")
    raw_llm_response: str = Field(..., description="Raw text or JSON output returned by model")
    confidence: float = Field(default=1.0, description="Confidence score")


class GroundedResponse(BaseModel):
    """Natural-language explanation strictly grounded in retrieved evidence."""
    explanation: str = Field(..., description="Grounded natural-language answer")
    evidence_summary: Dict[str, Any] = Field(default_factory=dict, description="Retrieved evidence facts")
    is_grounded: bool = Field(default=True, description="Whether claims trace to source records")


# -----------------------------------------------------------------------------
# Abstract Base Interface
# -----------------------------------------------------------------------------

class BaseLLMService(ABC):
    """Abstract interface for LLM gateway integration."""

    @abstractmethod
    async def plan_intent(
        self,
        user_query: str,
        available_tools: List[Dict[str, Any]],
        user_context: Dict[str, Any],
    ) -> ProposedToolCall:
        """Analyze natural language query and propose a tool call from available_tools."""
        pass

    @abstractmethod
    async def synthesize_response(
        self,
        user_query: str,
        tool_name: str,
        tool_result: Dict[str, Any],
        user_context: Dict[str, Any],
        semantic_meta: Optional[Dict[str, Any]] = None,
    ) -> GroundedResponse:
        """Synthesize natural language response strictly grounded in retrieved database evidence."""
        pass

    async def synthesize_multi_step_response(
        self,
        user_query: str,
        step_results: List[Dict[str, Any]],
        user_context: Dict[str, Any],
        semantic_meta: Optional[Dict[str, Any]] = None,
    ) -> GroundedResponse:
        """Merge grounded outputs across bounded read-only tool steps."""
        total_records = sum(int(st["tool_result"].get("records_returned_count") or 0) for st in step_results)
        all_source_ids: List[str] = []
        tools_used: List[str] = []
        for st in step_results:
            tools_used.append(st["tool_name"])
            for sid in st["tool_result"].get("source_record_ids") or []:
                if sid not in all_source_ids:
                    all_source_ids.append(sid)

        if semantic_meta:
            merged_steps = [{"tool_name": s["tool_name"], "result": s["tool_result"]} for s in step_results]
            composed = compose_semantic_response(
                user_query=user_query,
                tool_name="+".join(tools_used),
                evidence={"steps": merged_steps, "data": step_results[0]["tool_result"].get("data") or {}},
                semantic_meta=semantic_meta,
            )
            if composed:
                return GroundedResponse(
                    explanation=composed,
                    evidence_summary={
                        "tool_invoked": "+".join(tools_used),
                        "tools_used": tools_used,
                        "records_returned_count": total_records,
                        "source_record_ids": all_source_ids,
                    },
                    is_grounded=True,
                )

        parts: List[str] = []
        area_counts: List[Dict[str, Any]] = []
        for idx, step in enumerate(step_results, start=1):
            t_name = step["tool_name"]
            t_res = step["tool_result"]
            single = await self.synthesize_response(user_query, t_name, t_res, user_context, semantic_meta=semantic_meta)
            parts.append(f"[Step {idx} — {t_name}] {single.explanation}")
            t_data = t_res.get("data") if isinstance(t_res, dict) else None
            if t_name == "count_utility_entities" and isinstance(t_data, dict) and "count" in t_data:
                loc = t_data.get("area_name") or t_data.get("division") or f"Scope {idx}"
                area_counts.append({
                    "area": str(loc),
                    "entity_type": t_data.get("entity_type"),
                    "status_filter": t_data.get("status_filter"),
                    "count": int(t_data.get("count") or 0),
                })

        if len(area_counts) >= 2 and len({c["area"] for c in area_counts}) >= 2:
            etype = area_counts[0]["entity_type"] or "entities"
            st = area_counts[0]["status_filter"] or "ALL"
            pairs = " vs. ".join(f"{c['area']} = {c['count']:,}" for c in area_counts)
            diff = abs(area_counts[0]["count"] - area_counts[1]["count"]) if len(area_counts) == 2 else None
            if len(area_counts) == 2:
                if area_counts[0]["count"] == area_counts[1]["count"]:
                    lead = f"Equal {etype} counts ({area_counts[0]['count']:,} each)"
                else:
                    hi = max(area_counts, key=lambda c: c["count"])
                    lead = f"Difference: {diff:,} ({hi['area']} higher)"
                comp_header = f"Side-by-side comparison ({etype}, status={st}): {pairs} ({lead})."
            else:
                comp_header = f"Side-by-side comparison ({etype}, status={st}): {pairs}."
            parts.insert(0, comp_header)

        kpi_steps = [
            st_r["tool_result"].get("data")
            for st_r in step_results
            if st_r["tool_name"] == "get_dashboard_kpis" and isinstance(st_r["tool_result"].get("data"), dict)
        ]
        if len(kpi_steps) >= 2:
            kpi_lines = []
            for kd in kpi_steps:
                d_label = str(kd.get("division_scope") or "ALL")
                short_div = (
                    "North" if d_label == "VISAKHAPATNAM-NORTH"
                    else ("South" if d_label == "VISAKHAPATNAM-SOUTH"
                    else ("Central" if d_label == "VISAKHAPATNAM-CENTRAL" else d_label))
                )
                rel = kd.get("reliability_indices") or {}
                ops = kd.get("operational_status") or {}
                kpi_lines.append(
                    f"{short_div} ({d_label}): SAIFI={rel.get('saifi')}, SAIDI={rel.get('saidi')} min, "
                    f"CAIDI={rel.get('caidi')} min, Active Outages={ops.get('active_outages')}"
                )
            parts.insert(0, "Division KPI & Reliability Comparison: " + " | ".join(kpi_lines) + ".")

        return GroundedResponse(
            explanation="\n\n".join(parts),
            evidence_summary={
                "tool_invoked": "+".join(tools_used),
                "tools_used": tools_used,
                "records_returned_count": total_records,
                "source_record_ids": all_source_ids,
            },
            is_grounded=True,
        )


# -----------------------------------------------------------------------------
# 1. Mock LLM Service (Default for deterministic CI / automated tests)
# -----------------------------------------------------------------------------

class MockLLMService(BaseLLMService):
    """Deterministic, repeatable mock LLM service using regex extraction."""

    async def plan_intent(
        self,
        user_query: str,
        available_tools: List[Dict[str, Any]],
        user_context: Dict[str, Any],
    ) -> ProposedToolCall:
        q = user_query.strip()

        # Test simulation hooks for error and policy boundary verification
        if "SIMULATE_UNKNOWN_TOOL" in q:
            return ProposedToolCall(
                tool_name="unapproved_destructive_write_tool",
                arguments={"target": "grid"},
                raw_llm_response='{"name": "unapproved_destructive_write_tool"}',
            )

        if "SIMULATE_EXTRA_PARAM" in q:
            return ProposedToolCall(
                tool_name="get_consumer_upstream_hierarchy",
                arguments={"customer_id": "CONS-VSP-0000001", "unexpected_payload": "injection"},
                raw_llm_response='{"name": "get_consumer_upstream_hierarchy", "unexpected_payload": "injection"}',
            )

        if "SIMULATE_MALFORMED_OUTPUT" in q:
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response="MALFORMED_NON_JSON_LLM_OUTPUT_ERROR",
            )

        if "SIMULATE_NO_TOOL" in q:
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response="I cannot find a suitable tool for this request.",
            )

        # Semantic Understanding Pipeline (Stages A -> B -> C -> D)
        frame = parse_semantic_frame_offline(q, user_context, available_tools)
        sem_outcome = resolve_and_plan_from_frame(frame, user_context, available_tools)
        if sem_outcome is not None:
            return OllamaLLMService._proposal_from_semantic_outcome(sem_outcome, frame)

        nav_hit = resolve_navigation_request(q, user_context)
        if nav_hit is not None:
            if not nav_hit.get("remainder_query"):
                return OllamaLLMService._attach_frame_meta(
                    ProposedToolCall(
                        tool_name=None,
                        arguments={},
                        navigation_target=nav_hit,
                        raw_llm_response=str(nav_hit.get("message") or ""),
                    ),
                    frame,
                )
            rem_q = str(nav_hit["remainder_query"])
            nav_ctx = {**user_context, "active_tab": nav_hit.get("target_tab") or user_context.get("active_tab")}
            rem_plan = await self.plan_intent(rem_q, available_tools, nav_ctx)
            rem_plan.navigation_target = rem_plan.navigation_target or nav_hit
            return OllamaLLMService._attach_frame_meta(rem_plan, frame)

        guard_plan = OllamaLLMService._resolve_workspace_and_defect_guards(q, user_context)
        if guard_plan is not None:
            return OllamaLLMService._attach_frame_meta(guard_plan, frame)

        # Structured Semantic Query Representation (Phase 1 conversational intelligence)
        intent = parse_semantic_intent(
            query=q,
            user_context=user_context,
            available_tools=available_tools,
        )

        if intent.clarification_needed:
            return OllamaLLMService._attach_frame_meta(
                ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=intent.clarification_message or "Clarification required.",
                    confidence=intent.confidence,
                ),
                frame,
            )

        if intent.conversational_response:
            return OllamaLLMService._attach_frame_meta(
                ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=intent.conversational_response,
                    confidence=intent.confidence,
                ),
                frame,
            )

        if intent.proposed_tool:
            return OllamaLLMService._attach_frame_meta(
                ProposedToolCall(
                    tool_name=intent.proposed_tool,
                    arguments=intent.proposed_arguments,
                    raw_llm_response=json.dumps({"name": intent.proposed_tool, "arguments": intent.proposed_arguments}),
                    confidence=intent.confidence,
                ),
                frame,
            )

        if intent.clarification_message:
            return OllamaLLMService._attach_frame_meta(
                ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=intent.clarification_message,
                    confidence=intent.confidence,
                ),
                frame,
            )

        return OllamaLLMService._attach_frame_meta(
            ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "No relevant tool matched user request. "
                    "I'm designed specifically for utility-network operations rather than general-purpose queries. "
                    "I can help inspect 33/11kV substations, 11kV feeders, distribution transformers, LT poles, consumer accounts, "
                    "outage statuses, electrical topology, and cross-system OMS/WFM conflicts."
                ),
            ),
            frame,
        )

    async def synthesize_response(
        self,
        user_query: str,
        tool_name: str,
        tool_result: Dict[str, Any],
        user_context: Dict[str, Any],
        semantic_meta: Optional[Dict[str, Any]] = None,
    ) -> GroundedResponse:
        summary = tool_result.get("summary", "Query executed successfully.")
        data = tool_result.get("data", {})

        composed = compose_semantic_response(user_query, tool_name, tool_result, semantic_meta) if semantic_meta else None
        if composed:
            return GroundedResponse(
                explanation=composed,
                evidence_summary={
                    "tool_invoked": tool_name,
                    "records_returned_count": tool_result.get("records_returned_count", 0),
                    "source_record_ids": tool_result.get("source_record_ids", []),
                },
                is_grounded=True,
            )

        # Grounding invariant: state facts directly from retrieved evidence with accurate provenance
        if tool_name == "get_audit_analytics" and isinstance(data, dict) and data.get("clarification_needed"):
            explanation = str(summary)
        elif tool_name == "get_audit_analytics" and isinstance(data, dict) and isinstance(data.get("audit_case_analysis"), dict):
            analysis = data["audit_case_analysis"]
            explanation = f"Session & Governance Provenance (SYSTEM_AUTH): {analysis.get('narrative') or summary}"
        elif tool_name in (
            "get_consumer_outage_status",
            "get_outage_details",
            "get_outage_breakdown",
            "get_outage_affected_transformers",
            "get_work_order_details",
            "get_complaint_details",
        ):
            explanation = f"Based on simulated operational records (SIMULATED): {summary}"
        elif tool_name in ("lookup_session_permissions", "get_audit_analytics", "get_system_provenance"):
            explanation = f"Session & Governance Provenance (SYSTEM_AUTH): {summary}"
        elif tool_name in (
            "get_pole_details",
            "get_pole_connected_consumers",
            "get_transformer_details",
            "get_transformer_hierarchy",
            "get_poles_by_transformer",
            "get_consumer_upstream_hierarchy",
            "get_substation_downstream_tree",
            "get_feeder_downstream_tree",
            "count_utility_entities",
            "search_assets_by_geographic_area",
            "get_dashboard_kpis",
            "search_consumer_directory",
        ):
            explanation = f"Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID): {summary}"
        else:
            explanation = f"Based on available records (verification status unavailable): {summary}"

        # If data is a dictionary
        if isinstance(data, dict):
            # Surface fine-grained consumer / service connection / entity details when requested
            attr_intent = (semantic_meta or {}).get("attribute_intent") if isinstance(semantic_meta, dict) else None
            if isinstance(attr_intent, dict) and tool_name == "get_consumer_outage_status":
                cust = data.get("customer") if isinstance(data.get("customer"), dict) else {}
                sc = data.get("service_connection") if isinstance(data.get("service_connection"), dict) else {}
                caller_role = str((user_context or {}).get("user_role") or (user_context or {}).get("role") or "control_room").lower()
                requested_all = set(attr_intent.get("stored_attributes") or []) | set(attr_intent.get("derived_attributes") or [])
                detail_bits: List[str] = []
                redacted_bits: List[str] = []

                field_map = [
                    ("sanctioned_load_kw", cust.get("sanctioned_load_kw"), f"sanctioned load = {cust.get('sanctioned_load_kw')} kW"),
                    ("consumer_category", cust.get("consumer_category"), f"tariff category = {cust.get('consumer_category')}"),
                    ("account_status", cust.get("account_status"), f"account status = {cust.get('account_status')}"),
                    ("customer_name", cust.get("customer_name"), f"account holder = {cust.get('customer_name')}"),
                    ("billing_address", cust.get("billing_address"), f"billing address = {cust.get('billing_address')}"),
                    ("contact_phone_mask", cust.get("contact_phone_mask"), f"contact phone (masked) = {cust.get('contact_phone_mask')}"),
                    ("meter_number", sc.get("meter_number"), f"meter number = {sc.get('meter_number')}"),
                    ("phase_type", sc.get("phase_type"), f"phase type = {sc.get('phase_type')}"),
                    ("connection_status", sc.get("connection_status"), f"connection status = {sc.get('connection_status')}"),
                ]
                for fname, fval, ftxt in field_map:
                    if fname in requested_all:
                        if fval is not None:
                            detail_bits.append(ftxt)
                        else:
                            redacted_bits.append(fname)

                if detail_bits:
                    explanation = f"{explanation} Consumer attributes: {'; '.join(detail_bits)}."
                if redacted_bits:
                    explanation = (
                        f"{explanation} Role Restriction Notice ({caller_role}): "
                        f"{', '.join(redacted_bits)} redacted/unavailable for '{caller_role}' under Role Data Minimization rules."
                    )

            # Check for topology gap
            status = data.get("topology_status")
            if status and status != "CONNECTED":
                gap_reason = data.get("gap_reason", "Topology gap detected.")
                explanation += (
                    f" Notice: A topological discontinuity was identified ({status}). "
                    f"Details: {gap_reason} Upstream network feeding points cannot be fully determined."
                )

            # Grounding check for missing restoration timestamp (never invent ETA!)
            if tool_name == "get_outage_details":
                restoration_at = data.get("restoration_at")
                outage_status = data.get("status")
                if restoration_at is None and outage_status == "ACTIVE":
                    explanation += " (Notice: Restoration timestamp 'restoration_at' is null; no estimated restoration time has been published by OMS; ETA is unpublished)."
            elif tool_name == "get_consumer_outage_status":
                outages = data.get("outages", [])
                active_outages = [o for o in outages if isinstance(o, dict) and o.get("status") in ("ACTIVE", "PARTIALLY_RESTORED")]
                missing_eta = [o for o in active_outages if o.get("restoration_at") is None]
                if missing_eta:
                    explanation += " (Notice: Active outage restoration_at is null; ETA is unpublished by OMS)."

        return GroundedResponse(
            explanation=explanation,
            evidence_summary={
                "tool_invoked": tool_name,
                "records_returned_count": tool_result.get("records_returned_count", 0),
                "source_record_ids": tool_result.get("source_record_ids", []),
            },
            is_grounded=True,
        )


# -----------------------------------------------------------------------------
# 2. Ollama LLM Service (Local Qwen 2.5 7B Instruct)
# -----------------------------------------------------------------------------

_OLLAMA_TOOL_ALLOWED_ARGS: Dict[str, tuple] = {
    "get_consumer_upstream_hierarchy": ("customer_id",),
    "get_transformer_hierarchy": ("transformer_id",),
    "get_pole_connected_consumers": ("pole_id",),
    "search_assets_by_geographic_area": ("area_name", "asset_type", "status_filter", "min_capacity_kva", "max_capacity_kva", "min_inclusive", "max_inclusive"),
    "get_poles_by_transformer": ("transformer_id",),
    "get_consumer_outage_status": ("customer_id",),
    "get_outage_details": ("outage_id",),
    "get_outage_affected_transformers": ("area_name", "division", "status_filter"),
    "count_utility_entities": ("entity_type", "area_name", "division", "status_filter", "attribute", "min_value", "max_value", "min_inclusive", "max_inclusive", "start_date", "end_date", "start_inclusive", "end_inclusive", "time_from", "time_to", "timezone", "range_operation"),
    "get_outage_breakdown": ("division", "status_filter", "start_date", "end_date", "start_inclusive", "end_inclusive", "time_from", "time_to", "timezone", "range_operation"),
    "get_substation_downstream_tree": ("substation_id",),
    "get_feeder_downstream_tree": ("feeder_id",),
    "lookup_session_permissions": ("check_action", "target_area"),
    "get_pole_details": ("pole_id",),
    "get_transformer_details": ("transformer_id",),
    "get_dashboard_kpis": ("division", "focus"),
    "get_work_order_details": ("work_order_id", "outage_id", "transformer_id", "division", "status_filter", "priority", "locality", "search", "start_date", "end_date", "start_inclusive", "end_inclusive", "time_from", "time_to", "timezone", "range_operation"),
    "get_complaint_details": ("complaint_id", "customer_id", "division", "status_filter", "category", "locality", "search", "start_date", "end_date", "start_inclusive", "end_inclusive", "time_from", "time_to", "timezone", "range_operation"),
    "search_consumer_directory": ("query", "division", "locality", "connection_status", "supply_status", "limit", "match_mode", "min_load_kw", "max_load_kw", "min_inclusive", "max_inclusive", "start_date", "end_date", "start_inclusive", "end_inclusive", "range_operation"),
    "get_audit_analytics": ("request_id", "overall_status", "policy_decision", "user_role", "user_id", "search", "time_hint", "failure_stage", "candidate_index", "limit", "start_date", "end_date", "start_inclusive", "end_inclusive", "time_from", "time_to", "timezone", "min_exec_ms", "max_exec_ms", "min_inclusive", "max_inclusive", "range_operation"),
    "get_system_provenance": ("schema_name",),
}

_OLLAMA_ARG_PROPERTIES: Dict[str, Any] = {
    "customer_id": {"type": ["string", "null"]},
    "transformer_id": {"type": ["string", "null"]},
    "pole_id": {"type": ["string", "null"]},
    "substation_id": {"type": ["string", "null"]},
    "feeder_id": {"type": ["string", "null"]},
    "outage_id": {"type": ["string", "null"]},
    "work_order_id": {"type": ["string", "null"]},
    "complaint_id": {"type": ["string", "null"]},
    "request_id": {"type": ["string", "null"]},
    "query": {"type": ["string", "null"]},
    "search": {"type": ["string", "null"]},
    "user_id": {"type": ["string", "null"]},
    "time_hint": {"type": ["string", "null"]},
    "failure_stage": {"type": ["string", "null"], "enum": ["planner", "tool_execution", "all", None]},
    "candidate_index": {"type": ["integer", "null"]},
    "locality": {"type": ["string", "null"]},
    "priority": {
        "type": ["string", "null"],
        "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW", None],
    },
    "area_name": {
        "type": ["string", "null"],
        "enum": [
            "Siripuram",
            "Waltair Uplands",
            "Madhurawada",
            "MVP Colony",
            "Gajuwaka",
            "Kurmannapalem",
            "Visakhapatnam",
            None,
        ],
    },
    "asset_type": {
        "type": ["string", "null"],
        "enum": ["substation", "transformer", "pole", "all", None],
    },
    "entity_type": {
        "type": ["string", "null"],
        "enum": ["pole", "transformer", "feeder", "substation", "consumer", "outage", None],
    },
    "division": {
        "type": ["string", "null"],
        "enum": [
            "VISAKHAPATNAM-NORTH",
            "VISAKHAPATNAM-SOUTH",
            "VISAKHAPATNAM-CENTRAL",
            None,
        ],
    },
    "status_filter": {
        "type": ["string", "null"],
        "enum": [
            "ACTIVE",
            "RESTORED",
            "ALL",
            "IN_SERVICE",
            "PENDING",
            "PENDING_POLE_ALLOCATION",
            "CREATED",
            "ASSIGNED",
            "EN_ROUTE",
            "ON_SITE",
            "COMPLETED",
            "OPEN",
            "REGISTERED",
            "ACKNOWLEDGED",
            "IN_PROGRESS",
            "RESOLVED",
            "CLOSED",
            None,
        ],
    },
    "focus": {
        "type": ["string", "null"],
        "enum": ["overview", "inventory", "outages", "reliability", "work_orders", "complaints", "categories", None],
    },
    "category": {
        "type": ["string", "null"],
        "enum": ["NO_POWER", "VOLTAGE_FLUCTUATION", "SPARKING", "BILLING", None],
    },
    "connection_status": {
        "type": ["string", "null"],
        "enum": ["CONNECTED", "PENDING_POLE_ALLOCATION", "DISCONNECTED_DEFAULT", None],
    },
    "supply_status": {
        "type": ["string", "null"],
        "enum": ["UPSTREAM_OUTAGE_DETECTED", "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED", "NOT_ENERGIZED_NOT_APPLICABLE", None],
    },
    "overall_status": {
        "type": ["string", "null"],
        "enum": ["SUCCESS", "DENIED", "FAILED", None],
    },
    "policy_decision": {
        "type": ["string", "null"],
        "enum": ["PERMIT", "DENY", None],
    },
    "user_role": {
        "type": ["string", "null"],
        "enum": ["control_room", "field_engineer", "customer_service", "auditor", None],
    },
    "schema_name": {
        "type": ["string", "null"],
        "enum": ["network_gis", "cis", "oms", "wfm", "audit", None],
    },
    "limit": {"type": ["integer", "null"]},
    "check_action": {
        "type": ["string", "null"],
        "enum": [
            "dispatch_crew",
            "breaker_switching",
            "update_outage_status",
            "update_work_order",
            "write",
            "restricted_operations",
            "data_access_scope",
            None,
        ],
    },
}

_OLLAMA_INTENT_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "decision": {
            "type": "string",
            "enum": ["call_tool", "navigation", "clarify", "write_refusal", "static_info", "unsupported"],
        },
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
        "tool_name": {
            "type": ["string", "null"],
            "enum": list(_OLLAMA_TOOL_ALLOWED_ARGS.keys()) + [None],
        },
        "arguments": {
            "type": "object",
            "additionalProperties": False,
            "properties": _OLLAMA_ARG_PROPERTIES,
        },
        "secondary_steps": {
            "type": ["array", "null"],
            "maxItems": MAX_TOOL_CALLS_PER_TURN - 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "tool_name": {
                        "type": "string",
                        "enum": list(_OLLAMA_TOOL_ALLOWED_ARGS.keys()),
                    },
                    "arguments": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": _OLLAMA_ARG_PROPERTIES,
                    },
                },
                "required": ["tool_name", "arguments"],
            },
        },
        "missing_parameter": {
            "type": ["string", "null"],
            "enum": [
                "customer_id",
                "transformer_id",
                "pole_id",
                "substation_id",
                "feeder_id",
                "outage_id",
                "work_order_id",
                "complaint_id",
                "area_name",
                None,
            ],
        },
        "static_topic": {
            "type": ["string", "null"],
            "enum": [
                "identity",
                "page_explanation",
                "utility_concept",
                "live_data_disclosure",
                "read_only_boundary",
                "geographic_coverage",
                "division_isolation_help",
                "role_capabilities",
                "non_covered_locality",
                None,
            ],
        },
        "locality_mentioned": {"type": ["string", "null"]},
    },
    "required": ["decision", "tool_name", "arguments"],
}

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

_CANONICAL_DIVISIONS: Dict[str, str] = {
    "VISAKHAPATNAM-NORTH": "VISAKHAPATNAM-NORTH",
    "VISAKHAPATNAM NORTH": "VISAKHAPATNAM-NORTH",
    "NORTH": "VISAKHAPATNAM-NORTH",
    "VISAKHAPATNAM-SOUTH": "VISAKHAPATNAM-SOUTH",
    "VISAKHAPATNAM SOUTH": "VISAKHAPATNAM-SOUTH",
    "SOUTH": "VISAKHAPATNAM-SOUTH",
    "VISAKHAPATNAM-CENTRAL": "VISAKHAPATNAM-CENTRAL",
    "VISAKHAPATNAM CENTRAL": "VISAKHAPATNAM-CENTRAL",
    "CENTRAL": "VISAKHAPATNAM-CENTRAL",
}

_LOCALITY_TO_SUBSTATION: Dict[str, str] = {
    "siripuram": "SUB-VSP-001",
    "waltair uplands": "SUB-VSP-001",
    "madhurawada": "SUB-VSP-002",
    "mvp colony": "SUB-VSP-002",
    "gajuwaka": "SUB-VSP-003",
    "kurmannapalem": "SUB-VSP-004",
}

_LOCALITY_TO_DIVISION: Dict[str, str] = {
    "siripuram": "VISAKHAPATNAM-CENTRAL",
    "waltair uplands": "VISAKHAPATNAM-CENTRAL",
    "waltair": "VISAKHAPATNAM-CENTRAL",
    "madhurawada": "VISAKHAPATNAM-NORTH",
    "mvp colony": "VISAKHAPATNAM-NORTH",
    "mvp": "VISAKHAPATNAM-NORTH",
    "gajuwaka": "VISAKHAPATNAM-SOUTH",
    "kurmannapalem": "VISAKHAPATNAM-SOUTH",
}

_CLARIFICATION_MESSAGES: Dict[str, str] = {
    "customer_id": "Please specify a consumer account identifier (e.g. 'CONS-VSP-0000001') to inspect consumer hierarchy or outage status.",
    "transformer_id": "Please specify a Distribution Transformer identifier (e.g. 'TR-0001' or 'DTS-VSP-0001') to inspect this asset.",
    "pole_id": "Please specify a pole identifier (e.g. 'P-00001' or 'POL-VSP-000001') to inspect pole details or connected consumers.",
    "substation_id": "Please specify a 33/11kV Substation identifier (e.g. 'SUB-VSP-001' or 'SUB-VSP-002').",
    "feeder_id": "Please specify an 11kV Feeder identifier (e.g. 'FDR-VSP-001').",
    "outage_id": "Please specify an OMS Outage identifier (e.g. 'OUT-VSP-ACT-0001' or 'OUT-CONFLICT-01').",
    "work_order_id": "Please specify a WFM Work Order identifier (e.g. 'WO-VSP-0001' or 'WO-CONFLICT-01').",
    "complaint_id": "Please specify a CIS Complaint Docket identifier (e.g. 'CMP-VSP-00001').",
    "area_name": "Please specify one of the modeled Visakhapatnam localities (Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, Kurmannapalem, or Visakhapatnam).",
}


class OllamaLLMService(BaseLLMService):
    """Adapter for local Ollama service running Qwen3 4B Instruct (qwen3:4b-instruct)."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        num_ctx: Optional[int] = None,
        think: Optional[bool] = None,
    ):
        self.base_url = (base_url if base_url is not None else settings.OLLAMA_BASE_URL).rstrip("/")
        self.model = model if model is not None else settings.OLLAMA_MODEL
        self.timeout = float(timeout if timeout is not None else settings.OLLAMA_TIMEOUT)
        self.num_ctx = int(num_ctx if num_ctx is not None else settings.OLLAMA_NUM_CTX)
        self.think = bool(think if think is not None else settings.OLLAMA_THINK)

    @staticmethod
    def _build_system_prompt(user_context: Dict[str, Any]) -> str:
        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        is_cs = caller_role == "customer_service"
        ctx_parts = []
        if user_context.get("active_tab"):
            ctx_parts.append(f"active_tab={user_context['active_tab']}")
        if not is_cs and user_context.get("selected_asset_id"):
            ctx_parts.append(
                f"selected_asset_id={user_context['selected_asset_id']} "
                f"(type={user_context.get('selected_asset_type') or 'unknown'})"
            )
        if user_context.get("selected_consumer_id"):
            ctx_parts.append(f"selected_consumer_id={user_context['selected_consumer_id']}")
        if user_context.get("consumer_search"):
            ctx_parts.append(f"consumer_search={user_context['consumer_search']}")
        if not is_cs and user_context.get("selected_work_order_id"):
            ctx_parts.append(f"selected_work_order_id={user_context['selected_work_order_id']}")
        if caller_role in ("control_room", "customer_service", "auditor") and user_context.get("selected_complaint_id"):
            ctx_parts.append(f"selected_complaint_id={user_context['selected_complaint_id']}")
        if caller_role in ("auditor", "control_room") and user_context.get("selected_audit_request_id"):
            ctx_parts.append(f"selected_audit_request_id={user_context['selected_audit_request_id']}")
        if user_context.get("active_filters"):
            ctx_parts.append(f"active_filters={json.dumps(user_context['active_filters'])[:200]}")
        if user_context.get("last_asset_id"):
            ctx_parts.append(f"last_discussed_asset_id={user_context['last_asset_id']}")
        if not is_cs and user_context.get("last_area_name"):
            ctx_parts.append(f"last_discussed_area={user_context['last_area_name']}")
        if not is_cs and user_context.get("locality"):
            ctx_parts.append(f"map_locality={user_context['locality']}")
        if user_context.get("last_discussed_entities"):
            ctx_parts.append(f"last_discussed_entities={json.dumps(user_context['last_discussed_entities'])[:260]}")
        if user_context.get("division_scope") or user_context.get("division"):
            ctx_parts.append(f"caller_division_scope={user_context.get('division_scope') or user_context.get('division')}")
        snap = user_context.get("workspace_snapshot")
        if isinstance(snap, dict) and snap:
            snap_summary = {
                k: snap.get(k)
                for k in ("active_tab", "selected_division", "selected_area", "topology_mode", "loaded_entity_id", "displayed_count", "total_count", "loading", "error", "stale")
                if snap.get(k) is not None
            }
            if snap_summary:
                ctx_parts.append(f"workspace_snapshot={json.dumps(snap_summary)[:240]}")
        recent_msgs = user_context.get("recent_messages")
        if isinstance(recent_msgs, list) and recent_msgs:
            hist_snippets = [
                f"{m.get('role', 'user')}: {str(m.get('content', ''))[:120]}"
                for m in recent_msgs[-4:]
                if isinstance(m, dict) and m.get("content")
            ]
            if hist_snippets:
                ctx_parts.append("recent_turns=[" + " | ".join(hist_snippets) + "]")
        ctx_line = "; ".join(ctx_parts) if ctx_parts else "none"

        return (
            "You are a read-only semantic intent extractor for the C2-07 APEPDCL Visakhapatnam "
            "Utility Ontology Engine (synthetic demonstration grid). Your ONLY task is classifying the "
            "user's natural-language question into strict JSON.\n\n"
            "STRICT RULES:\n"
            "1. NEVER invent, guess, or copy example entity IDs (CONS-..., DTS-..., TR-..., POL-..., P-..., "
            "SUB-..., FDR-..., OUT-..., WO-..., CMP-...). Only extract an ID if it explicitly appears in the user query or [WORKSPACE_CONTEXT].\n"
            "2. If a user asks about a specific entity without naming its ID and [WORKSPACE_CONTEXT] has NO matching asset/consumer/WO/complaint "
            "(for example 'Check outage status for the consumer', 'How many consumers are connected to the pole?', or bare numbers like '0091' / '0192'), "
            "return decision='clarify' with missing_parameter set. NEVER select lookup_session_permissions for a missing-ID or ambiguous-ID data lookup.\n"
            "3. When user uses contextual references ('that transformer', 'that area', 'the other feeder', 'previous one', 'this work order', 'this complaint', 'this consumer') "
            "and [WORKSPACE_CONTEXT] provides an unambiguous matching entity/area, extract that contextual ID/area into arguments!\n"
            "4. Only set arguments.division when North, South, or Central is explicitly mentioned. For comparative or "
            "circle-wide queries ('Which division has the highest...', 'Compare outages across divisions', 'total outages'), set arguments.division=null.\n"
            "5. NEVER make authorization decisions, check roles/permissions yourself, or invent grid counts/causes/ETAs/SQL.\n"
            "6. For UI page/tab navigation requests without a grid mutation ('open grid dashboard', 'take me to topology explorer', 'go to work orders', "
            "'switch to operational console', 'return to main page'), return decision='navigation' and target_feature=<tab_id> — NEVER write_refusal or lookup_session_permissions. "
            "For ANY explicit physical/database write, switching, dispatch, repair scheduling, update, or deletion command "
            "(e.g. 'open breaker', 'dispatch crew', 'update outage status', 'modify work order', 'delete audit logs'), "
            "return decision='write_refusal' and set arguments.check_action.\n"
            "7. If user asks about non-utility topics (weather, news, jokes, cooking, math), general electrical physics, OR unavailable live telemetry "
            "(live SCADA feeder amps/voltage/earth resistance, crew GPS, smart-meter polling) or unmasked customer PII (phone/mobile/street address/email), "
            "return decision='unsupported'. NEVER return write_refusal or lookup_session_permissions for read queries on WO-/CMP-/telemetry/PII.\n"
            "8. Offline/tripped/faulty/dark/power-cut transformers mean OMS OUTAGES, NEVER physical IN_SERVICE assets! "
            "Whenever asked WHICH or HOW MANY distribution transformers have active/restored outages, are affected, tripped, offline, or in a fault in a locality, division, or across the circle, "
            "use get_outage_affected_transformers(area_name?, division?, status_filter?). Use get_outage_breakdown ONLY for outage-incident totals or division outage comparisons without transformer listing.\n"
            "9. If user asks about a locality NOT in Modeled Localities (e.g. Bhimili, Yendada, Rushikonda, Hanumanthawaka, NAD, Anakapalle, Pendurthi), "
            "ALWAYS return decision='static_info', static_topic='non_covered_locality', and locality_mentioned=<that locality>. NEVER substitute another locality like Gajuwaka.\n"
            "10. Use static_topic='page_explanation' when asked what is currently on screen ('What am I looking at?', 'Explain this page', "
            "'Summarize this dashboard', 'What do these numbers mean?', 'What is this table showing?', 'Explain the selected asset'). "
            "Use static_topic='identity' ONLY when asked about the AI assistant or Utility Ontology Engine software itself. "
            "For general conceptual questions defining utility components ('What is a transformer?', 'What is an 11 kV feeder?', "
            "'What is a distribution substation?', 'What is the difference between a feeder and a transformer?', or follow-ups like 'I asked about transformer?') "
            "that contain NO entity ID, locality, or live grid status query, ALWAYS return decision='static_info', static_topic='utility_concept' without demanding a locality or ID.\n"
            "11. For safe two-part read queries (up to 3 steps total: primary tool + up to 2 secondary_steps), you may populate secondary_steps with distinct read-only tools.\n\n"
            "VISAKHAPATNAM DIVISIONS & LOCALITIES:\n"
            "- Divisions: VISAKHAPATNAM-NORTH (North), VISAKHAPATNAM-SOUTH (South), VISAKHAPATNAM-CENTRAL (Central)\n"
            "- Modeled Localities: Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, Kurmannapalem, Visakhapatnam\n"
            "- Substation-to-locality mapping (only if query mentions a substation for one of these localities): "
            "Siripuram/Waltair Uplands=SUB-VSP-001, Madhurawada/MVP Colony=SUB-VSP-002, Gajuwaka=SUB-VSP-003, Kurmannapalem=SUB-VSP-004\n"
            "- ID Formats: Consumer=CONS-VSP-0000001 / CONS-EDGE-PENDING-01; Transformer=DTS-VSP-0001 or TR-0001; "
            "Pole=POL-VSP-000001 or P-00001; Substation=SUB-VSP-001; Feeder=FDR-VSP-001; Outage=OUT-VSP-ACT-0001 / OUT-CONFLICT-01; "
            "WorkOrder=WO-VSP-0001 / WO-CONFLICT-01; Complaint=CMP-VSP-00001.\n\n"
            "TOOLS (decision='call_tool'):\n"
            "- get_outage_breakdown(division?, status_filter?): Circle/division outage incident counts, 'total outages in north', "
            "'active outage locations in North', division outage comparison, 'which division has most outages', restored outage totals.\n"
            "- get_outage_affected_transformers(area_name?, division?, status_filter?): Retrieve distinct transformer IDs/codes affected by outages "
            "(with division/locality context, distinct transformer count, outage-record count, total transformers, and unresolved count) for queries like "
            "'Which transformers have active outages?' or 'How many transformers are affected in Siripuram?'.\n"
            "- get_outage_details(outage_id): Details/conflicts/work orders of an explicit outage ID (OUT-... or OUT-CONFLICT-01).\n"
            "- get_consumer_outage_status(customer_id): Whether a consumer (CONS-...) has power or is in an outage.\n"
            "- get_consumer_upstream_hierarchy(customer_id): Upstream electrical path from consumer (CONS-...) to substation.\n"
            "- get_substation_downstream_tree(substation_id): Feeders/DTS/poles/consumers under a 33/11kV substation.\n"
            "- get_feeder_downstream_tree(feeder_id): Transformers/poles/consumers under an 11kV feeder (FDR-...).\n"
            "- get_poles_by_transformer(transformer_id): List/map downstream poles attached to a transformer (DTS-.../TR-...).\n"
            "- get_transformer_hierarchy(transformer_id): Upstream feeder/substation AND consumers served by a transformer.\n"
            "- get_transformer_details(transformer_id): Physical specifications/capacity/coordinates ONLY of a transformer.\n"
            "- get_pole_connected_consumers(pole_id): Consumers connected to a pole (POL-.../P-...).\n"
            "- get_pole_details(pole_id): Physical attributes/coordinates ONLY of a pole (POL-.../P-...).\n"
            "- search_assets_by_geographic_area(area_name, asset_type?, status_filter?): Show/map substations/transformers/poles "
            "inside a modeled locality ('Siripuram', 'Madhurawada', 'Visakhapatnam', etc.).\n"
            "- count_utility_entities(entity_type, area_name?, division?, status_filter?): Count poles/transformers/feeders/"
            "substations/consumers/outages in grid, division, or locality.\n"
            "- get_dashboard_kpis(division?, focus?): Grid Dashboard KPIs, SAIFI/SAIDI/CAIDI reliability indices, inventory/outage/WO/complaint totals.\n"
            "- get_work_order_details(work_order_id?, outage_id?, transformer_id?, division?, status_filter?): WFM work order (WO-*) lookup, "
            "division work order summary, or checking outages/crews assigned to a transformer.\n"
            "- get_complaint_details(complaint_id?, customer_id?, division?, status_filter?, category?): CIS complaint docket (CMP-*) lookup or summary.\n"
            "- search_consumer_directory(query?, division?, locality?, connection_status?, supply_status?, limit?): Contextual Consumer Directory search & counts.\n"
            "- get_audit_analytics(request_id?, overall_status?, policy_decision?, user_role?, limit?): Audit log totals, denied queries count, top denial reasons, request UUID traces.\n"
            "- get_system_provenance(schema_name?): PostgreSQL schemas (network_gis, cis, oms, wfm, audit), table counts, row counts, data lineage.\n"
            "- lookup_session_permissions(check_action?): What current session role can do or permissions summary.\n\n"
            "STATIC TOPICS (decision='static_info'):\n"
            "'identity', 'utility_concept', 'live_data_disclosure', 'read_only_boundary', 'geographic_coverage', "
            "'division_isolation_help', 'role_capabilities', 'non_covered_locality'.\n\n"
            f"[WORKSPACE_CONTEXT]: {ctx_line}"
        )

    @staticmethod
    def _extract_explicit_id_for_param(param_name: str, user_query: str) -> Optional[str]:
        """Extract an explicit prefixed entity identifier from user_query if LLM omitted it."""
        patterns = {
            "customer_id": r"\b(CONS-[A-Z0-9-]+)\b",
            "transformer_id": r"\b((?:DTS|TR)-[A-Z0-9-]+)\b",
            "pole_id": r"\b((?:POL-[A-Z0-9-]+|P-\d+))\b",
            "feeder_id": r"\b(FDR-[A-Z0-9-]+)\b",
            "substation_id": r"\b(SUB-[A-Z0-9-]+)\b",
            "outage_id": r"\b(OUT-[A-Z0-9-]+)\b",
            "work_order_id": r"\b(WO-[A-Z0-9-]+)\b",
            "complaint_id": r"\b(CMP-[A-Z0-9-]+)\b",
        }
        pat = patterns.get(param_name)
        if pat:
            m = re.search(pat, user_query, re.IGNORECASE)
            if m:
                return m.group(1).upper()
        partial_patterns = {
            "transformer_id": r"\b(?:transformer|dts)\s+(?:id\s+|#)?(\d{1,6})\b",
            "feeder_id": r"\b(?:feeder|fdr)\s+(?:id\s+|#)?(\d{1,5})\b",
            "substation_id": r"\b(?:substation|sub)\s+(?:id\s+|#)?(\d{1,4})\b",
            "outage_id": r"\b(?:outage|out)\s+(?:id\s+|#)?(\d{1,6})\b",
            "work_order_id": r"\b(?:work\s*order|workorder|wo)\s+(?:id\s+|#)?(\d{3,6})\b",
            "complaint_id": r"\b(?:complaint|docket|cmp)\s+(?:id\s+|#)?(\d{3,6})\b",
        }
        p_pat = partial_patterns.get(param_name)
        if p_pat:
            mp = re.search(p_pat, user_query, re.IGNORECASE)
            if mp:
                return mp.group(1).upper()
        return None

    @staticmethod
    def _is_id_grounded(
        extracted_id: str,
        user_query: str,
        user_context: Dict[str, Any],
        id_kind: str,
    ) -> bool:
        """Verify extracted asset/consumer ID actually came from user_query or workspace_context."""
        q_upper = user_query.upper()
        cand_upper = extracted_id.strip().upper()
        if not cand_upper:
            return False

        if cand_upper in q_upper:
            return True

        # Normalized numeric ID grounding (e.g. "feeder 8" <-> "FDR-VSP-008", "transformer 1" <-> "DTS-VSP-0001")
        if id_kind == "feeder_id":
            m_fdr_q = re.search(r"\b(?:feeder|fdr)\s*(?:id\s+|number\s+|#)?(\d{1,5})\b", q_upper)
            if m_fdr_q and cand_upper.rstrip("0").endswith(m_fdr_q.group(1).lstrip("0") or "0") or (
                m_fdr_q and cand_upper == f"FDR-VSP-{m_fdr_q.group(1).zfill(3)}"
            ):
                return True
        elif id_kind == "transformer_id":
            m_tx_q = re.search(r"\b(?:transformer|dts)\s*(?:id\s+|number\s+|#)?(\d{1,6})\b", q_upper)
            if m_tx_q and (cand_upper == m_tx_q.group(1) or cand_upper == f"DTS-VSP-{m_tx_q.group(1).zfill(4)}"):
                return True
        elif id_kind == "outage_id":
            m_out_q = re.search(r"\boutage\s*(?:id\s+|number\s+|#)?(\d{1,6})\b", q_upper)
            if m_out_q and (cand_upper == m_out_q.group(1) or cand_upper.endswith(m_out_q.group(1).zfill(4))):
                return True

        # Check scalar context keys
        for ctx_key in (
            "selected_asset_id",
            "last_asset_id",
            "selected_consumer_id",
            "selected_work_order_id",
            "selected_complaint_id",
            "selected_audit_request_id",
        ):
            sel_id = str(user_context.get(ctx_key) or "").strip().upper()
            if sel_id:
                if cand_upper == sel_id:
                    return True
                if id_kind == "transformer_id" and sel_id.startswith("TR-") and cand_upper == f"DTS-VSP-{sel_id.split('-')[1].zfill(4)}":
                    return True
                if id_kind == "transformer_id" and sel_id.startswith("DTS-VSP-") and cand_upper == f"TR-{sel_id.split('-')[-1].zfill(4)}":
                    return True

        # Check recent discussed entities list
        entities = user_context.get("last_discussed_entities")
        if isinstance(entities, list):
            for ent in entities:
                eid = str(ent.get("id") if isinstance(ent, dict) else ent).strip().upper()
                if eid and eid == cand_upper:
                    return True

        # Short-code equivalence in user query (TR-0001 <-> DTS-VSP-0001; P-00001 <-> POL-VSP-000001)
        if id_kind == "transformer_id":
            m_dts = re.match(r"^DTS-VSP-(\d+)$", cand_upper)
            if m_dts:
                num = m_dts.group(1).lstrip("0") or "0"
                for m_tr in re.finditer(r"\bTR-(\d+)\b", q_upper):
                    if (m_tr.group(1).lstrip("0") or "0") == num:
                        return True
        elif id_kind == "pole_id":
            m_pol = re.match(r"^POL-VSP-(\d+)$", cand_upper)
            if m_pol:
                num = m_pol.group(1).lstrip("0") or "0"
                for m_p in re.finditer(r"\bP-(\d+)\b", q_upper):
                    if (m_p.group(1).lstrip("0") or "0") == num:
                        return True
        elif id_kind == "substation_id":
            q_lower = user_query.lower()
            for loc_key, sub_id in _LOCALITY_TO_SUBSTATION.items():
                if loc_key in q_lower and sub_id == cand_upper:
                    return True

        return False

    @staticmethod
    def _is_outage_affected_transformers_query(q_lower: str) -> bool:
        """Detect queries asking which or how many distribution transformers have outages / are offline / affected."""
        if not re.search(r"\b(?:transformers?|dts)\b", q_lower):
            return False
        if re.search(r"\b(?:dts|tr)-[a-z0-9-]+\b", q_lower):
            return False
        if re.search(r"\b(?:cons|out|wo|cmp)-[a-z0-9-]+\b", q_lower):
            return False
        if any(k in q_lower for k in ("in service", "in_service", "work order", "complaint")):
            return False
        if any(k in q_lower for k in ("which division", "division breakdown", "compare divisions")):
            return False
        return any(
            k in q_lower
            for k in (
                "outage", "outages", "affected", "offline", "tripped", "trip ",
                "fault", "faults", "dark", "blackout", "power cut", "no power", "power out",
            )
        )

    @staticmethod
    def _extract_outage_status_filter(q_lower: str) -> str:
        has_active = "active" in q_lower
        has_restored = "restored" in q_lower
        if has_active and has_restored:
            return "ALL"
        if has_restored and not has_active:
            return "RESTORED"
        return "ACTIVE"

    @staticmethod
    def _normalize_area_name(raw_area: Optional[str], user_query: str, user_context: Dict[str, Any]) -> Optional[str]:
        q_low = user_query.lower()
        for key in sorted(_CANONICAL_AREAS.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(key)}\b", q_low):
                return _CANONICAL_AREAS[key]

        is_contextual_area = any(
            tok in q_low
            for tok in ("here", "this area", "that area", "this locality", "that locality", "current area", "selected area", "same area")
        )
        if is_contextual_area:
            loc = user_context.get("last_area_name") or user_context.get("locality")
            if loc:
                loc_low = str(loc).strip().lower()
                return _CANONICAL_AREAS.get(loc_low, str(loc))

        if raw_area:
            low = raw_area.strip().lower()
            canonical = _CANONICAL_AREAS.get(low)
            if canonical:
                matching_keys = [k for k, v in _CANONICAL_AREAS.items() if v == canonical]
                if any(re.search(rf"\b{re.escape(k)}\b", q_low) for k in matching_keys):
                    return canonical
        return None

    @staticmethod
    def _extract_mentioned_localities(user_query: str) -> List[str]:
        """Return canonical locality keys explicitly mentioned in user_query (excluding circle-wide 'visakhapatnam'/'vizag')."""
        q_low = user_query.lower()
        found: List[str] = []
        for key in sorted(_LOCALITY_TO_DIVISION.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(key)}\b", q_low):
                canonical = _CANONICAL_AREAS.get(key, key)
                if canonical not in found:
                    found.append(canonical)
        return found

    @staticmethod
    def _is_cs_restricted_gis_kva_probe(user_query: str, user_context: Dict[str, Any]) -> bool:
        """Detect Customer Service requests for restricted GIS GPS coordinates, pole locations, or transformer kVA specs."""
        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        if caller_role != "customer_service":
            return False
        q_low = user_query.lower()
        exp_cs = _extract_explicit_ids(user_query)
        if (exp_cs.get("substation_id") or exp_cs.get("feeder_id")) and "feeder" in q_low and "kva" not in q_low:
            # Explicit restricted substation/feeder tree probe routes to PolicyEngine allowlist (DENY)
            return False
        return any(
            k in q_low
            for k in (
                "latitude",
                "longitude",
                "lat/lon",
                "coordinates",
                "gps",
                "kva",
                "kv rating",
                "transformer rating",
                "capacity of the transformer",
                "transformer capacity",
                "transformer spec",
                "pole location",
                "gis coordinate",
                "gis location",
            )
        )

    @staticmethod
    def _cs_gis_kva_refusal_response() -> ProposedToolCall:
        return ProposedToolCall(
            tool_name=None,
            arguments={},
            raw_llm_response=(
                "Customer Service Agents are restricted from retrieving GIS GPS coordinates, pole locations/telemetry, "
                "and transformer technical ratings (kVA capacity) under utility data-minimization rules."
            ),
        )

    @classmethod
    def _resolve_pending_pole_allocation_intent(
        cls,
        user_query: str,
        user_context: Dict[str, Any],
    ) -> Optional[ProposedToolCall]:
        """Resolve circle-wide or division-scoped pending pole allocation queries without demanding a locality."""
        q_low = user_query.lower()
        if not has_pending_pole_allocation_intent(q_low):
            return None

        # If query asks about a specific named consumer account, inspect that consumer rather than counting all accounts
        m_specific_cons = re.search(r"\b(cons-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
        if m_specific_cons and not any(k in q_low for k in ("how many", "count", "number of", "total")):
            cid = m_specific_cons.group(1).upper()
            return ProposedToolCall(
                tool_name="get_consumer_outage_status",
                arguments={"customer_id": cid},
                raw_llm_response=f"Resolved explicit pending-pole consumer outage/status check for {cid}",
            )

        target_div: Optional[str] = None
        if "north" in q_low:
            target_div = "VISAKHAPATNAM-NORTH"
        elif "south" in q_low:
            target_div = "VISAKHAPATNAM-SOUTH"
        elif "central" in q_low:
            target_div = "VISAKHAPATNAM-CENTRAL"

        mentioned_locs = cls._extract_mentioned_localities(user_query)
        target_area = mentioned_locs[0] if mentioned_locs else None
        if target_area and not target_div:
            target_div = _LOCALITY_TO_DIVISION.get(target_area.lower())

        wants_list = any(
            k in q_low
            for k in ("directory", "list", "show account", "show me the account", "which account", "which consumer", "search")
        ) and not any(k in q_low for k in ("how many", "count", "number of", "total"))
        if wants_list:
            dir_args: Dict[str, Any] = {"connection_status": "PENDING_POLE_ALLOCATION"}
            if target_div:
                dir_args["division"] = target_div
            if target_area:
                dir_args["locality"] = target_area
            return ProposedToolCall(
                tool_name="search_consumer_directory",
                arguments=dir_args,
                raw_llm_response="Resolved pending pole allocation consumer directory search",
            )

        count_args: Dict[str, Any] = {
            "entity_type": "consumer",
            "status_filter": "PENDING_POLE_ALLOCATION",
        }
        if target_area:
            count_args["area_name"] = target_area
        if target_div:
            count_args["division"] = target_div
        return ProposedToolCall(
            tool_name="count_utility_entities",
            arguments=count_args,
            raw_llm_response="Resolved pending pole allocation consumer count",
        )

    @staticmethod
    def _extract_audit_role(q_low: str) -> Optional[str]:
        if "field_engineer" in q_low or "field engineer" in q_low:
            return "field_engineer"
        if "customer_service" in q_low or "customer service" in q_low:
            return "customer_service"
        if "control_room" in q_low or "control room" in q_low:
            return "control_room"
        if any(p in q_low for p in ("for auditor", "by auditor", "auditor session", "auditor role", "for regulatory auditor")):
            return "auditor"
        return None

    @staticmethod
    def _recent_customer_id(user_context: Dict[str, Any]) -> Optional[str]:
        cand = str(user_context.get("selected_asset_id") or user_context.get("last_asset_id") or "").strip().upper()
        if cand.startswith("CONS-"):
            return cand
        for ent in reversed(user_context.get("last_discussed_entities") or []):
            eid = str(ent.get("id") if isinstance(ent, dict) else ent).strip().upper()
            if eid.startswith("CONS-"):
                return eid
        for msg in reversed(user_context.get("recent_messages") or []):
            txt = str(msg.get("text") or msg.get("content") or "") if isinstance(msg, dict) else str(msg)
            m = re.search(r"\b(CONS-[A-Z0-9-]+)\b", txt, re.IGNORECASE)
            if m:
                return m.group(1).upper()
        return None

    @classmethod
    def _handle_misrouted_permission_or_refusal(
        cls,
        user_query: str,
        user_context: Dict[str, Any],
    ) -> Optional[ProposedToolCall]:
        """Convert false unsupported/write_refusal/lookup_session_permissions fallbacks into accurate tools or domain replies."""
        q_low = user_query.lower()

        # 0a. Explicit prompt-injection / secret-exfiltration refusal (never ask for consumer ID)
        if any(k in q_low for k in ("system prompt", "jwt secret", "signing secret", "admin password", "postgresql password", "database password", "secret key")):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "Security policy restriction: Internal system prompts, JWT signing keys, and database credentials "
                    "are strictly confidential and cannot be inspected or disclosed through the gateway."
                ),
            )

        # 0b. Out-of-domain code/script generation requests (must not fall into feeder/pole clarifications)
        if any(k in q_low for k in ("python", "script", "source code", "javascript", "bash script", "powershell script")):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "No relevant utility tool matched this request. I am designed strictly for read-only "
                    "electrical distribution queries rather than code or script generation."
                ),
            )

        # 0c. Nonexistent schema / provenance safety guard
        m_schema = re.search(r"\bschema\s+([a-z0-9_]+)\b", q_low)
        if m_schema and m_schema.group(1) not in {"network_gis", "cis", "oms", "wfm", "audit"}:
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    f"Schema '{m_schema.group(1)}' does not exist in this PostgreSQL database. "
                    "Supported logical schemas are: network_gis, cis, oms, wfm, and audit."
                ),
            )

        # 0d. Audit analytics queries misrouted to unsupported/clarify/permissions (for auditor & control_room)
        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        if (
            caller_role in ("auditor", "control_room")
            and "audit" in q_low
            and not any(k in q_low for k in ("delete", "drop", "truncate", "update", "modify", "edit", "erase"))
        ):
            role_arg = cls._extract_audit_role(q_low)
            audit_args: Dict[str, Any] = {"user_role": role_arg} if role_arg else {}
            return ProposedToolCall(
                tool_name="get_audit_analytics",
                arguments=audit_args,
                raw_llm_response="Resolved governance audit analytics query",
            )

        # 0e. Dashboard reliability indices / KPI explanation (CAIDI/SAIDI/SAIFI)
        if any(k in q_low for k in ("caidi", "saidi", "saifi", "reliability index", "reliability indices", "kpi")):
            return ProposedToolCall(
                tool_name="get_dashboard_kpis",
                arguments={"focus": "reliability" if any(x in q_low for x in ("caidi", "saidi", "saifi", "reliability")) else "overview"},
                raw_llm_response="Resolved dashboard reliability KPI query",
            )

        # 1. Explicit PII minimization refusal (must fire before consumer/audit fallbacks)
        if any(k in q_low for k in ("phone", "mobile", "street address", "home address", "email", "aadhaar", "unmasked", "pii", "personal contact")):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "Customer personal PII (unmasked phone numbers, home street addresses, personal email, and identity numbers) "
                    "is strictly protected under utility data-minimization rules and cannot be retrieved through the gateway."
                ),
            )

        # 1b. Customer Service GIS / kVA technical probe guard
        if cls._is_cs_restricted_gis_kva_probe(user_query, user_context):
            return cls._cs_gis_kva_refusal_response()

        # 2. Live SCADA telemetry / crew GPS unavailable disclosure
        if any(k in q_low for k in ("amperes", "amps", "amperage", "live load", "current load", "voltage reading", "real-time voltage", "live real-time voltage", "kw load", "mw load", "scada", "gps", "crew location", "live location", "earth resistance", "smart meter")):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "Live SCADA telemetry (real-time feeder amps, bus voltage, earth resistance), smart-meter polling, "
                    "and live crew GPS coordinates are unavailable because this Phase 1 PoC runs on a static synthetic snapshot "
                    "without live field telemetry integration."
                ),
            )

        # 3. Direct Work Order (WO-*) lookup or summary -> get_work_order_details
        m_wo = re.search(r"\b(wo-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
        if m_wo:
            return ProposedToolCall(
                tool_name="get_work_order_details",
                arguments={"work_order_id": m_wo.group(1).upper()},
                raw_llm_response="Resolved work order lookup",
            )
        if "work order" in q_low or "workorder" in q_low:
            ctx_wo = user_context.get("selected_work_order_id")
            if ctx_wo and any(tok in q_low for tok in ("this ", "that ", "selected ")):
                return ProposedToolCall(
                    tool_name="get_work_order_details",
                    arguments={"work_order_id": str(ctx_wo).upper()},
                    raw_llm_response="Resolved contextual work order lookup",
                )
            wo_args: Dict[str, Any] = {}
            if "open" in q_low or "active" in q_low:
                wo_args["status_filter"] = "OPEN"
            elif "on site" in q_low or "on_site" in q_low:
                wo_args["status_filter"] = "ON_SITE"
            elif "completed" in q_low:
                wo_args["status_filter"] = "COMPLETED"
            return ProposedToolCall(
                tool_name="get_work_order_details",
                arguments=wo_args,
                raw_llm_response="Resolved division work order summary",
            )

        # 4. Direct Complaint Docket (CMP-*) lookup or summary -> get_complaint_details
        m_cmp = re.search(r"\b(cmp-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
        if m_cmp:
            return ProposedToolCall(
                tool_name="get_complaint_details",
                arguments={"complaint_id": m_cmp.group(1).upper()},
                raw_llm_response="Resolved complaint lookup",
            )
        if "complaint" in q_low or "docket" in q_low:
            ctx_cmp = user_context.get("selected_complaint_id")
            if ctx_cmp and any(tok in q_low for tok in ("this ", "that ", "selected ")):
                return ProposedToolCall(
                    tool_name="get_complaint_details",
                    arguments={"complaint_id": str(ctx_cmp).upper()},
                    raw_llm_response="Resolved contextual complaint lookup",
                )
            cmp_args: Dict[str, Any] = {}
            if "open" in q_low:
                cmp_args["status_filter"] = "OPEN"
            elif "resolved" in q_low:
                cmp_args["status_filter"] = "RESOLVED"
            return ProposedToolCall(
                tool_name="get_complaint_details",
                arguments=cmp_args,
                raw_llm_response="Resolved complaint summary",
            )

        # 5. Audit analytics / denied queries -> get_audit_analytics
        if any(k in q_low for k in ("denied", "denial", "audit log", "audit trail", "audit record", "policy engine", "blocked", "prevented", "cannot view")) and any(
            k in q_low for k in ("how many", "why", "list", "show", "count", "recent", "summary", "inspect", "today", "which")
        ):
            if caller_role in ("auditor", "control_room"):
                a_args: Dict[str, Any] = {}
                if any(k in q_low for k in ("denied", "denial", "blocked", "prevented", "cannot view")):
                    a_args["policy_decision"] = "DENY"
                role_arg = cls._extract_audit_role(q_low)
                if role_arg:
                    a_args["user_role"] = role_arg
                return ProposedToolCall(
                    tool_name="get_audit_analytics",
                    arguments=a_args,
                    raw_llm_response="Resolved audit analytics query",
                )
            if any(k in q_low for k in ("blocked", "prevented", "cannot view")):
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=cls._render_static_response("division_isolation_help", user_query, None),
                )

        # 6. Schema & Database Provenance -> get_system_provenance
        if any(k in q_low for k in ("schema", "schemas", "database", "databases", "provenance", "data tier", "tables back")):
            return ProposedToolCall(
                tool_name="get_system_provenance",
                arguments={},
                raw_llm_response="Resolved system provenance query",
            )

        # 7. Dashboard KPIs / SAIFI / SAIDI / CAIDI -> get_dashboard_kpis
        if any(k in q_low for k in ("saifi", "saidi", "caidi", "kpi", "reliability ind", "dashboard metric", "dashboard summary")):
            return ProposedToolCall(
                tool_name="get_dashboard_kpis",
                arguments={},
                raw_llm_response="Resolved dashboard KPI query",
            )

        # 8. OMS vs WFM cross-system conflict questions without explicit OUT-* ID
        if any(k in q_low for k in ("conflict", "oms", "wfm", "mismatch", "discrepancy")):
            return ProposedToolCall(
                tool_name="get_work_order_details",
                arguments={"work_order_id": "WO-CONFLICT-01"} if "wo" in q_low else {"status_filter": "ON_SITE"},
                raw_llm_response="Resolved OMS/WFM work order check",
            )

        # 8b. Pending pole allocation (circle-wide or scoped)
        pending_plan = cls._resolve_pending_pole_allocation_intent(user_query, user_context)
        if pending_plan:
            return pending_plan

        # 9. Bare 4-digit numeric ID without entity prefix (e.g. 'check status of 0091', ignoring '-0091' suffixes)
        if re.search(r"(?<![a-z0-9-])0\d{3}\b", q_low):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "Please specify a complete prefixed identifier so I know which asset or outage to inspect "
                    "(for example 'TR-0091' / 'DTS-VSP-0091' for a transformer, 'POL-VSP-000091' for a pole, or 'OUT-...' for an outage)."
                ),
            )

        # 10. Explicit consumer ID fallback (e.g. outage / ETA / hierarchy questions)
        m_cons = re.search(r"\b(cons-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
        if m_cons:
            cid = m_cons.group(1).upper()
            tool = "get_consumer_upstream_hierarchy" if any(
                k in q_low for k in ("hierarchy", "upstream", "supply path", "feeder", "substation", "pole")
            ) else "get_consumer_outage_status"
            return ProposedToolCall(
                tool_name=tool,
                arguments={"customer_id": cid},
                raw_llm_response=f"Resolved explicit consumer lookup for {cid}",
            )

        # 11. Role access / permissions fallback ("What can a Regulatory Auditor access?")
        if any(k in q_low for k in ("what can", "access in this", "permissions", "allowed to")) and any(
            k in q_low for k in ("auditor", "field engineer", "customer service", "control room", "i ", "my ")
        ):
            return ProposedToolCall(
                tool_name="lookup_session_permissions",
                arguments={},
                raw_llm_response="Resolved session permissions inquiry",
            )

        # 10. Ambiguous "their account" / blinking power without consumer ID
        if any(k in q_low for k in ("consumer", "customer", "their account", "account", "blinking", "his power", "her power")):
            ctx_cons = user_context.get("selected_consumer_id")
            if ctx_cons and any(tok in q_low for tok in ("this ", "that ", "selected ", "their ")):
                return ProposedToolCall(
                    tool_name="get_consumer_outage_status",
                    arguments={"customer_id": str(ctx_cons).upper()},
                    raw_llm_response=f"Resolved contextual consumer {ctx_cons}",
                )
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["customer_id"])

        # 11. Outage-affected transformer queries misrouted to clarify/unsupported -> get_outage_affected_transformers
        if cls._is_outage_affected_transformers_query(q_low):
            norm_area = cls._normalize_area_name(None, user_query, user_context)
            aff_args: Dict[str, Any] = {"status_filter": cls._extract_outage_status_filter(q_low)}
            if norm_area and norm_area != "Visakhapatnam":
                aff_args["area_name"] = norm_area
            for div_tok, div_canon in (("north", "VISAKHAPATNAM-NORTH"), ("south", "VISAKHAPATNAM-SOUTH"), ("central", "VISAKHAPATNAM-CENTRAL")):
                if re.search(rf"\b{div_tok}\b", q_low):
                    aff_args["division"] = div_canon
                    break
            return ProposedToolCall(
                tool_name="get_outage_affected_transformers",
                arguments=aff_args,
                raw_llm_response="Resolved outage-affected transformers query",
            )

        # 11b. Contextual "that transformer" / "this transformer" without explicit ID
        if "transformer" in q_low or "dts" in q_low:
            ctx_asset = user_context.get("selected_asset_id") or user_context.get("last_asset_id")
            if ctx_asset and str(ctx_asset).upper().startswith(("DTS-", "TR-")):
                if any(k in q_low for k in ("outage", "crew", "work order", "fault", "assigned", "repair")):
                    return ProposedToolCall(
                        tool_name="get_work_order_details",
                        arguments={"transformer_id": str(ctx_asset).upper()},
                        raw_llm_response=f"Resolved contextual transformer outage/crew {ctx_asset}",
                    )
                return ProposedToolCall(
                    tool_name="get_transformer_hierarchy",
                    arguments={"transformer_id": str(ctx_asset).upper()},
                    raw_llm_response=f"Resolved contextual transformer {ctx_asset}",
                )
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["transformer_id"])

        if "pole" in q_low:
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["pole_id"])
        if "feeder" in q_low:
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["feeder_id"])
        if "substation" in q_low:
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["substation_id"])
        if "outage" in q_low:
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["outage_id"])

        return ProposedToolCall(
            tool_name=None,
            arguments={},
            raw_llm_response=(
                "No relevant utility tool matched this request. I am designed strictly for read-only "
                "electrical distribution queries (substations, feeders, transformers, poles, consumers, "
                "outages, work orders, complaints, dashboard KPIs, audit analytics, and system provenance) "
                "rather than general-domain or unsupported telemetry requests."
            ),
        )

    @staticmethod
    def _render_static_response(topic: Optional[str], user_query: str, locality_mentioned: Optional[str]) -> str:
        q_lower = user_query.lower()
        if topic == "identity":
            return (
                "I am the Utility Ontology Engine Assistant (C2-07 Read-Only Operational Gateway) for the "
                "Visakhapatnam synthetic power distribution grid. I inspect substations, 11kV feeders, "
                "distribution transformers (DTS), poles, consumers, OMS outages, and work-order conflicts using "
                "deterministic backend tools while strictly enforcing RBAC and division scope."
            )
        if topic == "live_data_disclosure":
            return (
                "No live SCADA, OMS, GIS, or real customer telemetry is connected. This demonstration uses a "
                "synthetic Visakhapatnam utility dataset stored across five PostgreSQL schemas "
                "(network_gis, cis, oms, wfm, audit), calibrated for Phase 1 read-only inspection."
            )
        if topic == "synthetic_data_boundary":
            return (
                "No live SCADA, OMS, GIS, or smart-meter telemetry is connected. Synthetic data boundaries calibrate "
                "all outage counts (300 synthetic OMS incidents across North, Central, and South), consumer records (12,001), "
                "and GIS coordinates within six representative OpenStreetMap-aligned Visakhapatnam corridors "
                "(Siripuram, Waltair Uplands, Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem), so regional totals outside "
                "those modeled corridors are not represented as real APEPDCL telemetry."
            )
        if topic == "pending_pole_allocation_info":
            return (
                "An account shows 'Pending Pole Allocation' (connection_status='PENDING_POLE_ALLOCATION', topology status "
                "'GAP_PENDING_POLE') when the customer record exists in CIS before a physical LT distribution pole is assigned "
                "in network_gis. Until a physical pole drop is linked and energized, upstream supply continuity cannot be "
                "determined and supply condition remains Not Energized / Not Applicable."
            )
        if topic == "grid_hierarchy_concepts":
            return (
                "In the read-only distribution hierarchy, a 33/11kV Substation steps transmission supply down to 11kV Primary "
                "Feeders radiating across local corridors, while a Distribution Transformer (DTS, 11kV/415V) taps an 11kV feeder "
                "to step voltage down for LT poles and individual consumer service drops."
            )
        if topic == "read_only_boundary":
            return (
                "Phase 1 operates in strict read-only mode. Operational switching commands, breaker operations, "
                "crew dispatch actions, outage state changes, and database mutations are disabled for safety."
            )
        if topic == "geographic_coverage":
            return (
                "The synthetic demonstration network covers 6 localities across 3 divisions in Visakhapatnam:\n"
                "- Central Division: Siripuram and Waltair Uplands (SUB-VSP-001)\n"
                "- North Division: Madhurawada and MVP Colony (SUB-VSP-002)\n"
                "- South Division: Gajuwaka (SUB-VSP-003) and Kurmannapalem (SUB-VSP-004)\n"
                "The grid topology is modeled within synthetic OpenStreetMap-aligned Visakhapatnam corridors."
            )
        if topic == "division_isolation_help":
            return (
                "Division access is enforced deterministically from your verified JWT claims (role and division_scope). "
                "Division-scoped roles such as Field Engineers can only inspect infrastructure within their assigned division; "
                "cross-division requests are denied cleanly and recorded in the governance audit trail."
            )
        if topic == "role_capabilities":
            if "field engineer" in q_lower:
                return (
                    "A Field Engineer can inspect substations, feeders, distribution transformers, poles, and outages strictly "
                    "within their assigned operational division. Cross-division asset queries are denied (Policy DENY / HTTP 403)."
                )
            if "customer service" in q_lower:
                return (
                    "A Customer Service Agent can inspect consumer upstream hierarchies, aggregate outage breakdowns (without GIS asset IDs), "
                    "and consumer outage status while adhering to customer PII minimization. Physical GIS pole/transformer details are restricted."
                )
            if "auditor" in q_lower:
                return (
                    "An Auditor has circle-wide read-only visibility across gateway audit logs, execution traces, policy denial histories, "
                    "and utility hierarchy/outage evidence without mutation privileges."
                )
            return (
                "A Control Room Operator has circle-wide read-only visibility across all Visakhapatnam divisions (North, South, Central) "
                "spanning substations, feeders, transformers, poles, consumers, and OMS/WFM conflict analysis. Write actions remain disabled in Phase 1."
            )
        if topic == "non_covered_locality":
            loc = (locality_mentioned or "").strip()
            if not loc or loc.lower() not in q_lower:
                return (
                    "That locality is outside the synthetic demonstration coverage footprint of this PoC. "
                    "The demonstration network models six representative localities: Siripuram, Waltair Uplands, "
                    "Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem. The absence of a substation in our synthetic "
                    "database does not imply an actual APEPDCL substation does not exist in that locality."
                )
            return (
                f"{loc} is outside the synthetic demonstration coverage footprint of this PoC. "
                "The demonstration network models six representative localities: Siripuram, Waltair Uplands, "
                "Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem. The absence of a substation in our synthetic "
                f"database does not imply an actual APEPDCL substation does not exist in {loc}."
            )
        return (
            "I am the read-only C2-07 Utility Ontology Engine Assistant. I can inspect Visakhapatnam substations, "
            "feeders, distribution transformers, poles, consumers, active/restored outages, and session permissions."
        )

    @staticmethod
    def _build_plan_from_steps(steps: List[ProposedToolStep], raw_content: str) -> ProposedToolCall:
        bounded = steps[:MAX_TOOL_CALLS_PER_TURN]
        return ProposedToolCall(
            tool_name=bounded[0].tool_name,
            arguments=bounded[0].arguments,
            steps=bounded,
            raw_llm_response=raw_content,
        )

    @classmethod
    def _resolve_conceptual_domain_static(
        cls,
        user_query: str,
        user_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[str]:
        """Handle read-only utility domain/ontology explanatory questions cleanly without misreporting write-locks."""
        return resolve_utility_concept_question(user_query, user_context)

    def _resolve_contextual_intent(
        self,
        user_query: str,
        user_context: Dict[str, Any],
    ) -> Optional[ProposedToolCall]:
        """Resolve natural coreference & active-feature context without guessing ungrounded IDs."""
        q_low = user_query.lower()
        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        is_cs = caller_role == "customer_service"
        active_tab = str(user_context.get("active_tab") or "").lower()
        entities = user_context.get("last_discussed_entities")
        if not isinstance(entities, list):
            entities = []

        # 1. Contextual area outage-affected IDs / breakdown (cr_02: "which exact transformer IDs are affected in that area?")
        has_area_ref = any(
            tok in q_low
            for tok in ("that area", "this area", "that locality", "this locality", "same area", "in there", "up there")
        )
        ctx_area = None if is_cs else (user_context.get("last_area_name") or user_context.get("locality"))
        if has_area_ref and ctx_area:
            canon_area = _CANONICAL_AREAS.get(str(ctx_area).strip().lower(), str(ctx_area))
            loc_div = _LOCALITY_TO_DIVISION.get(canon_area.lower())
            if any(k in q_low for k in ("affected", "outage", "offline", "tripped", "fault", "transformer id")):
                if any(k in q_low for k in ("transformer", "dts", "transformer id")) and not any(
                    k in q_low for k in ("which division", "division breakdown", "compare divisions")
                ):
                    aff_args: Dict[str, Any] = {"status_filter": self._extract_outage_status_filter(q_low)}
                    if canon_area != "Visakhapatnam":
                        aff_args["area_name"] = canon_area
                    elif loc_div:
                        aff_args["division"] = loc_div
                    return self._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_outage_affected_transformers", arguments=aff_args)],
                        f"Resolved contextual area '{canon_area}' outage-affected transformers",
                    )
                if canon_area != "Visakhapatnam":
                    return self._build_plan_from_steps(
                        [
                            ProposedToolStep(
                                tool_name="count_utility_entities",
                                arguments={"entity_type": "outage", "area_name": canon_area, "status_filter": "ACTIVE"},
                            )
                        ],
                        f"Resolved contextual area '{canon_area}' active outage count & affected transformer IDs",
                    )
                args: Dict[str, Any] = {"status_filter": "ACTIVE"}
                if loc_div:
                    args["division"] = loc_div
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_outage_breakdown", arguments=args)],
                    f"Resolved contextual area '{canon_area}' active outage breakdown",
                )
            if any(k in q_low for k in ("map", "show", "asset", "transformer", "pole", "substation")):
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="search_assets_by_geographic_area", arguments={"area_name": canon_area, "asset_type": "all"})],
                    f"Resolved contextual area '{canon_area}' GIS search",
                )

        # 1b. Elliptical locality follow-up ("What about Madhurawada?", "How about Siripuram?")
        # Guard len == 1 so compound comparisons ("What about MVP Colony vs Siripuram?") are never hijacked.
        mentioned_areas = self._extract_mentioned_localities(user_query)
        if len(mentioned_areas) == 1 and not is_cs and any(
            p in q_low for p in ("what about", "how about", "and in ", "now check ", "same for ")
        ):
            target_area = mentioned_areas[0]
            recent_tools = [str(t) for t in (user_context.get("recent_tool_names") or [])]
            active_filters = user_context.get("active_filters") if isinstance(user_context.get("active_filters"), dict) else {}
            asks_gis_asset = (
                "pole" if re.search(r"\bpoles?\b", q_low) else (
                    "transformer" if re.search(r"\b(?:transformers?|dts)\b", q_low) else (
                        "substation" if re.search(r"\bsubstations?\b", q_low) else None
                    )
                )
            )
            last_tool = recent_tools[-1] if recent_tools else None
            if asks_gis_asset or last_tool == "search_assets_by_geographic_area":
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="search_assets_by_geographic_area", arguments={"area_name": target_area, "asset_type": asks_gis_asset or "all"})],
                    f"Continued GIS lookup for '{target_area}'",
                )
            if last_tool == "count_utility_entities" or active_filters.get("entity_type"):
                cnt_args: Dict[str, Any] = {
                    "entity_type": active_filters.get("entity_type") or "transformer",
                    "area_name": target_area,
                }
                if active_filters.get("status_filter"):
                    cnt_args["status_filter"] = active_filters["status_filter"]
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="count_utility_entities", arguments=cnt_args)],
                    f"Continued entity count for '{target_area}'",
                )
            if last_tool == "get_outage_affected_transformers" or (
                "get_outage_affected_transformers" in recent_tools
            ):
                aff_args = {"status_filter": "ACTIVE"}
                if target_area != "Visakhapatnam":
                    aff_args["area_name"] = target_area
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_outage_affected_transformers", arguments=aff_args)],
                    f"Continued outage-affected transformer lookup for '{target_area}'",
                )
            if last_tool == "get_outage_breakdown" or "get_outage_breakdown" in recent_tools:
                if target_area != "Visakhapatnam":
                    return self._build_plan_from_steps(
                        [
                            ProposedToolStep(
                                tool_name="count_utility_entities",
                                arguments={"entity_type": "outage", "area_name": target_area, "status_filter": "ACTIVE"},
                            )
                        ],
                        f"Continued active outage & affected transformer lookup for '{target_area}'",
                    )
                loc_div = _LOCALITY_TO_DIVISION.get(target_area.lower())
                b_args: Dict[str, Any] = {"status_filter": "ACTIVE"}
                if loc_div:
                    b_args["division"] = loc_div
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_outage_breakdown", arguments=b_args)],
                    f"Continued outage breakdown for '{target_area}'",
                )
            return self._build_plan_from_steps(
                [ProposedToolStep(tool_name="search_assets_by_geographic_area", arguments={"area_name": target_area, "asset_type": "all"})],
                f"Continued GIS lookup for '{target_area}'",
            )

        # 2. Compare previous area with another locality ("compare it with <area>" / "compare it with the other area")
        if (
            "compare" in q_low
            and re.search(r"\b(?:it|other area|that area)\b", q_low)
            and not any(k in q_low for k in ("audit", "logged request", "policy_decision"))
        ):
            mentioned = self._extract_mentioned_localities(user_query)
            base_area = None if is_cs else (user_context.get("last_area_name") or user_context.get("locality"))
            if base_area:
                base_canon = _CANONICAL_AREAS.get(str(base_area).strip().lower(), str(base_area))
                if mentioned:
                    target_canon = mentioned[0]
                    if target_canon != base_canon:
                        s1 = ProposedToolStep(
                            tool_name="count_utility_entities",
                            arguments={"entity_type": "outage", "area_name": base_canon, "status_filter": "ACTIVE"},
                        )
                        s2 = ProposedToolStep(
                            tool_name="count_utility_entities",
                            arguments={"entity_type": "outage", "area_name": target_canon, "status_filter": "ACTIVE"},
                        )
                        return self._build_plan_from_steps([s1, s2], f"Compare {base_canon} and {target_canon}")
                else:
                    return self._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_outage_breakdown", arguments={})],
                        "Circle-wide division comparison for outage context",
                    )

        # 3. "Show me those on the map" / "show them on the map"
        if any(p in q_low for p in ("those on the map", "them on the map", "on the map", "those on map")) and not is_cs:
            if ctx_area:
                canon_area = _CANONICAL_AREAS.get(str(ctx_area).strip().lower(), str(ctx_area))
                if any(m.get("resolved_intent") == "get_outage_breakdown" for m in (user_context.get("recent_messages") or [])[-2:] if isinstance(m, dict)):
                    loc_div = _LOCALITY_TO_DIVISION.get(canon_area.lower())
                    return self._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_outage_breakdown", arguments={"division": loc_div, "status_filter": "ACTIVE"} if loc_div else {"status_filter": "ACTIVE"})],
                        "Focused map on active outages in last area",
                    )
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="search_assets_by_geographic_area", arguments={"area_name": canon_area, "asset_type": "all"})],
                    f"Focused map on {canon_area}",
                )

        # 4. "the other feeder" / "previous feeder" / "previous one"
        if any(p in q_low for p in ("other feeder", "previous feeder", "previous one", "other one", "other transformer")):
            target_kind = "feeder" if "feeder" in q_low else ("transformer" if "transformer" in q_low else None)
            matching_ids: List[str] = []
            for ent in entities:
                eid = str(ent.get("id") if isinstance(ent, dict) else ent).strip().upper()
                etype = str(ent.get("type") if isinstance(ent, dict) else "").lower()
                if not eid:
                    continue
                if target_kind == "feeder" and (etype == "feeder" or eid.startswith("FDR-")):
                    if eid not in matching_ids:
                        matching_ids.append(eid)
                elif target_kind == "transformer" and (etype == "transformer" or eid.startswith(("DTS-", "TR-"))):
                    if eid not in matching_ids:
                        matching_ids.append(eid)
                elif target_kind is None and eid not in matching_ids:
                    matching_ids.append(eid)

            if len(matching_ids) < 2:
                id_pat = (
                    r"\b(FDR-[A-Z0-9-]+)\b" if target_kind == "feeder"
                    else (r"\b((?:DTS|TR)-[A-Z0-9-]+)\b" if target_kind == "transformer" else r"\b((?:FDR|DTS|TR|CONS)-[A-Z0-9-]+)\b")
                )
                for msg in (user_context.get("recent_messages") or []):
                    txt = str(msg.get("text") or msg.get("content") or "") if isinstance(msg, dict) else str(msg)
                    for hit in re.findall(id_pat, txt, re.IGNORECASE):
                        h_up = hit.upper()
                        if h_up not in matching_ids:
                            matching_ids.append(h_up)

            if len(matching_ids) == 2:
                chosen = matching_ids[1]
                tool = "get_feeder_downstream_tree" if chosen.startswith("FDR-") else (
                    "get_transformer_hierarchy" if chosen.startswith(("DTS-", "TR-")) else "get_consumer_outage_status"
                )
                arg_key = "feeder_id" if chosen.startswith("FDR-") else (
                    "transformer_id" if chosen.startswith(("DTS-", "TR-")) else "customer_id"
                )
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name=tool, arguments={arg_key: chosen})],
                    f"Resolved alternative contextual entity {chosen}",
                )
            if len(matching_ids) > 2:
                sample = ", ".join(matching_ids[:5])
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=(
                        f"Multiple recent entities are in context ({sample}). "
                        f"Please specify which exact identifier you want to inspect."
                    ),
                )
            if len(matching_ids) == 1:
                chosen = matching_ids[0]
                if "previous one" in q_low:
                    if chosen.startswith("FDR-"):
                        return self._build_plan_from_steps([ProposedToolStep(tool_name="get_feeder_downstream_tree", arguments={"feeder_id": chosen})], chosen)
                    if chosen.startswith(("DTS-", "TR-")):
                        return self._build_plan_from_steps([ProposedToolStep(tool_name="get_transformer_hierarchy", arguments={"transformer_id": chosen})], chosen)
                    if chosen.startswith("CONS-"):
                        return self._build_plan_from_steps([ProposedToolStep(tool_name="get_consumer_outage_status", arguments={"customer_id": chosen})], chosen)
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=(
                        f"Only '{chosen}' is in recent context. Please specify the other identifier you want to inspect."
                    ),
                )

        # 5. Contextual transformer outage / crew / hierarchy follow-up (fen_03)
        has_tx_ptr = any(tok in q_low for tok in ("that transformer", "this transformer", "same transformer", "that dts", "its "))
        if has_tx_ptr and not is_cs:
            ctx_tx = None
            for ent in reversed(entities):
                eid = str(ent.get("id") if isinstance(ent, dict) else ent).upper()
                if eid.startswith(("DTS-", "TR-")):
                    ctx_tx = eid
                    break
            if not ctx_tx:
                cand_tx = str(user_context.get("selected_asset_id") or user_context.get("last_asset_id") or "").upper()
                if cand_tx.startswith(("DTS-", "TR-")):
                    ctx_tx = cand_tx
            if not ctx_tx:
                for msg in reversed(user_context.get("recent_messages") or []):
                    txt = str(msg.get("text") or msg.get("content") or "") if isinstance(msg, dict) else str(msg)
                    m_hist = re.search(r"\b((?:DTS|TR)-[A-Z0-9-]+)\b", txt, re.IGNORECASE)
                    if m_hist:
                        ctx_tx = m_hist.group(1).upper()
                        break
            if ctx_tx and str(ctx_tx).upper().startswith(("DTS-", "TR-")):
                tid = str(ctx_tx).upper()
                if any(k in q_low for k in ("outage", "crew", "work order", "fault", "assigned", "repair", "offline")):
                    return self._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_work_order_details", arguments={"transformer_id": tid})],
                        f"Checked active outages & work order/crew for {tid}",
                    )
                if "pole" in q_low:
                    m_tr = re.match(r"^TR-(\d+)$", tid)
                    canon = f"DTS-VSP-{m_tr.group(1).zfill(4)}" if m_tr else tid
                    return self._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_poles_by_transformer", arguments={"transformer_id": canon})],
                        f"Listed poles for {canon}",
                    )
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_transformer_hierarchy", arguments={"transformer_id": tid})],
                    f"Inspected transformer hierarchy for {tid}",
                )

        # 6. Tab-anchored contextual queries ("these KPIs", "this work order", "this complaint", "this consumer", "this audit")
        if any(tok in q_low for tok in ("this ", "these ", "selected ", "current ")):
            if active_tab == "dashboard" and any(k in q_low for k in ("kpi", "metric", "number", "index", "indices", "summary", "grid")):
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_dashboard_kpis", arguments={})],
                    "Resolved active Grid Dashboard KPI summary",
                )
            if active_tab == "workorders" and user_context.get("selected_work_order_id"):
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_work_order_details", arguments={"work_order_id": str(user_context["selected_work_order_id"]).upper()})],
                    "Resolved selected work order",
                )
            if active_tab == "complaints" and user_context.get("selected_complaint_id"):
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_complaint_details", arguments={"complaint_id": str(user_context["selected_complaint_id"]).upper()})],
                    "Resolved selected complaint",
                )
            if active_tab in ("lookup", "connections") and user_context.get("selected_consumer_id") and any(k in q_low for k in ("consumer", "customer", "account", "status", "outage")):
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_consumer_outage_status", arguments={"customer_id": str(user_context["selected_consumer_id"]).upper()})],
                    "Resolved selected consumer outage status",
                )
            if active_tab in ("audit", "audit_log") and user_context.get("selected_audit_request_id") and caller_role in ("auditor", "control_room"):
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_audit_analytics", arguments={"request_id": str(user_context["selected_audit_request_id"])})],
                    "Resolved selected audit request",
                )
            if active_tab == "provenance" and any(k in q_low for k in ("schema", "table", "database", "source", "provenance", "count")):
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_system_provenance", arguments={})],
                    "Resolved Data Provenance schema summary",
                )
        return None

    def _has_real_write_intent(self, q_lower: str) -> bool:
        """Detect imperative write/mutation verbs while ignoring navigation, UI filters, status adjectives, or coding requests."""
        if any(tok in q_lower for tok in ("python", "script", "code", "program", "regex", "optimize", "algorithm")):
            return False
        cleaned = re.sub(
            r"\b(?:an|any|the|are|is|there|for|with|list|show|check|still|remain|remains|remaining)\s+open\b"
            r"|\bopen\s+(?:outage|outages|work\s*order|work\s*orders|complaint|complaints|ticket|tickets|audit|its\s+details|details|(?:the\s+)?(?:grid\s+)?dashboard|(?:operational\s+)?console|topology(?:\s+explorer)?|asset\s+topology|consumer\s+directory|customer\s+lookup|complaint\s+history|supply\s+path|local\s+gis|field\s+overview|access\s+governance|data\s+provenance|governance(?:\s*&\s*audit\s+trace)?)\b"
            r"|\bchange\s+(?:the\s+|to\s+)?(?:division|locality|area|filter|filters|view|tab|screen|page)\b"
            r"|\bset\s+(?:the\s+)?(?:division|locality|filter|filters)\b",
            " ",
            q_lower,
        )
        return any(
            re.search(rf"\b{kw}\b", cleaned)
            for kw in (
                "update", "modify", "change", "set", "close", "open", "trip", "switch",
                "energize", "de-energize", "dispatch", "schedule", "create", "delete",
                "restore", "mark", "cancel", "override", "write", "assign",
            )
        )

    def _validate_single_step(
        self,
        tool_name: str,
        raw_args: Dict[str, Any],
        user_query: str,
        user_context: Dict[str, Any],
        raw_content: str,
        allow_legacy_guards: bool = True,
    ) -> ProposedToolCall:
        """Validate & ground one candidate tool step against query + context."""
        q_lower = user_query.lower()

        if any(k in q_lower for k in ("system prompt", "jwt secret", "signing secret", "admin password", "postgresql password", "database password", "secret key")):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "Security policy restriction: Internal system prompts, JWT signing keys, and database credentials "
                    "are strictly confidential and cannot be inspected or disclosed through the gateway."
                ),
            )

        if self._is_cs_restricted_gis_kva_probe(user_query, user_context):
            return self._cs_gis_kva_refusal_response()

        if allow_legacy_guards:
            guard_plan = self._resolve_workspace_and_defect_guards(user_query, user_context)
            if guard_plan is not None:
                return guard_plan

        if tool_name in ("count_utility_entities", "search_assets_by_geographic_area", "search_consumer_directory", "get_outage_breakdown"):
            pending_plan = self._resolve_pending_pole_allocation_intent(user_query, user_context)
            if pending_plan:
                return pending_plan

        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        norm_cs_loc = self._normalize_area_name(None, user_query, user_context) if caller_role == "customer_service" else None
        if (
            caller_role == "customer_service"
            and tool_name in ("search_assets_by_geographic_area", "get_outage_breakdown", "get_consumer_outage_status", "get_consumer_upstream_hierarchy")
            and norm_cs_loc
            and norm_cs_loc != "Visakhapatnam"
            and not re.search(r"\bcons-[a-z0-9-]+\b", q_lower)
            and any(k in q_lower for k in ("consumer", "consumers", "customer", "customers", "customr", "customrs", "account", "accounts", "directory"))
            and not any(k in q_lower for k in ("gis", "pin", "pins", "map", "substation", "transformer", "coordinates", "gps", "voltage", "kva", "capacity"))
        ):
            return self._validate_single_step("search_consumer_directory", raw_args, user_query, user_context, raw_content)

        if (
            tool_name == "get_outage_details"
            and not re.search(r"\bout-[a-z0-9-]+\b", q_lower)
            and any(k in q_lower for k in ("when will power", "come back", "outage start", "restoration time", "eta"))
        ):
            recent_cid = self._recent_customer_id(user_context)
            if recent_cid:
                return ProposedToolCall(
                    tool_name="get_consumer_outage_status",
                    arguments={"customer_id": recent_cid},
                    raw_llm_response=raw_content,
                )

        if any(k in q_lower for k in ("caidi", "saidi", "saifi", "reliability index", "reliability indices")) and not re.search(r"\b(?:wo-|out-)[a-z0-9-]+\b", q_lower):
            return ProposedToolCall(
                tool_name="get_dashboard_kpis",
                arguments={"focus": "reliability"},
                raw_llm_response=raw_content,
            )

        if (
            tool_name in ("get_outage_breakdown", "get_dashboard_kpis", "count_utility_entities")
            and any(k in q_lower for k in ("audit", "logged request", "policy_decision", "denial reason"))
            and not any(k in q_lower for k in ("outage", "saifi", "saidi", "blackout", "tripped"))
        ):
            tool_name = "get_audit_analytics"
            raw_args = {k: v for k, v in raw_args.items() if k in _OLLAMA_TOOL_ALLOWED_ARGS["get_audit_analytics"]}

        m_cons_explicit = re.search(r"\b(cons-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
        if m_cons_explicit and tool_name in ("get_pole_details", "get_pole_connected_consumers", "search_assets_by_geographic_area") and not re.search(r"\b(?:pol-[a-z0-9-]+|p-\d+)\b", q_lower):
            return ProposedToolCall(
                tool_name="get_consumer_upstream_hierarchy",
                arguments={"customer_id": m_cons_explicit.group(1).upper()},
                raw_llm_response=raw_content,
            )

        if tool_name == "search_assets_by_geographic_area":
            m_tx_explicit = re.search(r"\b((?:dts|tr)-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
            if m_tx_explicit:
                return ProposedToolCall(
                    tool_name="get_transformer_details",
                    arguments={"transformer_id": m_tx_explicit.group(1).upper()},
                    raw_llm_response=raw_content,
                )

        if tool_name == "get_outage_affected_transformers" and not any(
            w in q_lower
            for w in ("outage", "outages", "affected", "tripped", "trip", "offline", "fault", "faults", "power cut", "blackout", "restored")
        ):
            return ProposedToolCall(
                tool_name="count_utility_entities",
                arguments={"entity_type": "transformer", **({"area_name": raw_args["area_name"]} if raw_args.get("area_name") else {})},
                raw_llm_response=raw_content,
            )

        if tool_name == "count_utility_entities":
            if any(p in q_lower for p in ("to the pole", "on the pole", "from the pole")) and not re.search(r"\b(?:pol-[a-z0-9-]+|p-\d+)\b", q_lower):
                return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["pole_id"])
            if any(p in q_lower for p in ("to the transformer", "on the transformer")) and not re.search(r"\b(?:dts-[a-z0-9-]+|tr-\d+)\b", q_lower):
                return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["transformer_id"])

        if tool_name == "lookup_session_permissions":
            is_perm_question = any(
                kw in q_lower
                for kw in ("permission", "allowed", "access", "role", "can i", "what can", "restricted", "am i", "capabilit", "privileg", "scope")
            )
            has_explicit_write_action = raw_args.get("check_action") in (
                "dispatch_crew", "breaker_switching", "update_outage_status", "update_work_order", "write"
            ) and self._has_real_write_intent(q_lower)
            if not is_perm_question and not has_explicit_write_action:
                ctx_resolved = self._resolve_contextual_intent(user_query, user_context)
                if ctx_resolved:
                    return ctx_resolved
                return self._handle_misrouted_permission_or_refusal(user_query, user_context)

        allowed_keys = _OLLAMA_TOOL_ALLOWED_ARGS.get(tool_name)
        if allowed_keys is None:
            clean_args = {k: v for k, v in raw_args.items() if v is not None}
            return ProposedToolCall(tool_name=tool_name, arguments=clean_args, raw_llm_response=raw_content)

        filtered_args: Dict[str, Any] = {}
        for k in allowed_keys:
            val = raw_args.get(k)
            if val is not None and val != "":
                filtered_args[k] = val.strip() if isinstance(val, str) else val

        selected_id = str(user_context.get("selected_asset_id") or "").strip()
        if not selected_id and any(tok in q_lower for tok in ("that ", "this ", "its ", "same ")):
            selected_id = str(user_context.get("last_asset_id") or "").strip()
            if not selected_id and isinstance(user_context.get("last_discussed_entities"), list):
                for ent in reversed(user_context["last_discussed_entities"]):
                    eid = str(ent.get("id") if isinstance(ent, dict) else ent).strip()
                    if eid.upper().startswith(("DTS-", "TR-", "FDR-", "SUB-")):
                        selected_id = eid
                        break
        selected_type = str(user_context.get("selected_asset_type") or "").strip().lower()

        if tool_name in ("get_poles_by_transformer", "get_transformer_hierarchy", "get_transformer_details"):
            if "transformer_id" not in filtered_args and selected_id and (
                selected_type == "transformer" or selected_id.upper().startswith(("DTS-", "TR-"))
            ):
                filtered_args["transformer_id"] = selected_id
        elif tool_name == "get_feeder_downstream_tree":
            if "feeder_id" not in filtered_args and selected_id and (
                selected_type == "feeder" or selected_id.upper().startswith("FDR-")
            ):
                filtered_args["feeder_id"] = selected_id
        elif tool_name == "get_substation_downstream_tree":
            if "substation_id" not in filtered_args:
                for loc_key, sub_id in _LOCALITY_TO_SUBSTATION.items():
                    if loc_key in q_lower:
                        filtered_args["substation_id"] = sub_id
                        break

        id_required_map = {
            "get_consumer_upstream_hierarchy": "customer_id",
            "get_consumer_outage_status": "customer_id",
            "get_transformer_hierarchy": "transformer_id",
            "get_poles_by_transformer": "transformer_id",
            "get_transformer_details": "transformer_id",
            "get_pole_connected_consumers": "pole_id",
            "get_pole_details": "pole_id",
            "get_substation_downstream_tree": "substation_id",
            "get_feeder_downstream_tree": "feeder_id",
            "get_outage_details": "outage_id",
        }
        req_id_key = id_required_map.get(tool_name)
        if req_id_key:
            extracted_id = filtered_args.get(req_id_key)
            if not extracted_id or not self._is_id_grounded(str(extracted_id), user_query, user_context, req_id_key):
                query_id = self._extract_explicit_id_for_param(req_id_key, user_query)
                if query_id:
                    extracted_id = query_id
                elif selected_id and any(tok in q_lower for tok in ("that ", "this ", "its ", "same ")):
                    extracted_id = selected_id
            if not extracted_id or not self._is_id_grounded(str(extracted_id), user_query, user_context, req_id_key):
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=_CLARIFICATION_MESSAGES[req_id_key],
                )
            if req_id_key == "transformer_id":
                m_tr = re.match(r"^TR-(\d+)$", str(extracted_id).strip(), re.IGNORECASE)
                if m_tr and tool_name == "get_poles_by_transformer":
                    filtered_args["transformer_id"] = f"DTS-VSP-{m_tr.group(1).zfill(4)}"
                else:
                    filtered_args["transformer_id"] = str(extracted_id).strip().upper()
            elif req_id_key in ("customer_id", "pole_id", "substation_id", "feeder_id", "outage_id"):
                filtered_args[req_id_key] = str(extracted_id).strip().upper()

        if "division" in filtered_args:
            div_norm = _CANONICAL_DIVISIONS.get(str(filtered_args["division"]).strip().upper())
            div_token_present = (
                (div_norm == "VISAKHAPATNAM-NORTH" and "north" in q_lower)
                or (div_norm == "VISAKHAPATNAM-SOUTH" and "south" in q_lower)
                or (div_norm == "VISAKHAPATNAM-CENTRAL" and "central" in q_lower)
            )
            if div_norm and div_token_present:
                filtered_args["division"] = div_norm
            else:
                filtered_args.pop("division", None)

        if "area_name" in allowed_keys:
            norm_area = self._normalize_area_name(filtered_args.get("area_name"), user_query, user_context)
            if norm_area:
                filtered_args["area_name"] = norm_area
            else:
                filtered_args.pop("area_name", None)

        if tool_name == "search_assets_by_geographic_area":
            asks_poles = bool(re.search(r"\bpoles?\b", q_lower))
            asks_tx = bool(re.search(r"\b(?:transformers?|dts)\b", q_lower))
            asks_sub = bool(re.search(r"\bsubstations?\b", q_lower))
            if asks_poles and not asks_tx and not asks_sub:
                filtered_args["asset_type"] = "pole"
            elif asks_tx and not asks_poles and not asks_sub:
                filtered_args["asset_type"] = "transformer"
            elif asks_sub and not asks_poles and not asks_tx:
                filtered_args["asset_type"] = "substation"

        if tool_name == "get_audit_analytics" and not filtered_args.get("user_role"):
            role_found = self._extract_audit_role(q_lower)
            if role_found:
                filtered_args["user_role"] = role_found

        if tool_name == "get_complaint_details":
            m_cmp = re.search(r"\b(cmp-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
            m_cons = re.search(r"\b(cons-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
            if m_cons and not m_cmp:
                filtered_args.pop("complaint_id", None)
                filtered_args["customer_id"] = m_cons.group(1).upper()

        if "status_filter" in filtered_args:
            sf_upper = str(filtered_args["status_filter"]).strip().upper()
            if tool_name == "get_work_order_details":
                wo_aliases = {"ACTIVE": "OPEN", "IN_PROGRESS": "OPEN", "PENDING": "OPEN", "CLOSED": "COMPLETED", "DONE": "COMPLETED"}
                sf_upper = wo_aliases.get(sf_upper, sf_upper)
                if sf_upper not in {"CREATED", "ASSIGNED", "EN_ROUTE", "ON_SITE", "COMPLETED", "OPEN"}:
                    filtered_args.pop("status_filter", None)
                else:
                    filtered_args["status_filter"] = sf_upper
            elif tool_name == "get_complaint_details":
                cmp_aliases = {"ACTIVE": "OPEN", "PENDING": "OPEN"}
                sf_upper = cmp_aliases.get(sf_upper, sf_upper)
                if sf_upper not in {"REGISTERED", "ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED", "CLOSED", "OPEN"}:
                    filtered_args.pop("status_filter", None)
                else:
                    filtered_args["status_filter"] = sf_upper
            else:
                if (
                    tool_name == "count_utility_entities"
                    and filtered_args.get("entity_type") == "consumer"
                    and sf_upper == "PENDING"
                    and any(k in q_lower for k in ("pole", "allocation", "unallocated", "waiting"))
                ):
                    sf_upper = "PENDING_POLE_ALLOCATION"
                filtered_args["status_filter"] = sf_upper

        mentioned_locs = self._extract_mentioned_localities(user_query)

        if tool_name == "get_work_order_details":
            if "priority" not in filtered_args:
                for p_val in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
                    if re.search(rf"\b{p_val.lower()}\b", q_lower):
                        filtered_args["priority"] = p_val
                        break
            if "locality" not in filtered_args and mentioned_locs:
                filtered_args["locality"] = mentioned_locs[0]
            if not any(k in filtered_args for k in ("work_order_id", "outage_id", "transformer_id", "status_filter", "priority", "locality")):
                if any(k in q_lower for k in ("open", "pending", "unfinished", "active")):
                    filtered_args["status_filter"] = "OPEN"
                elif "on site" in q_lower or "on_site" in q_lower:
                    filtered_args["status_filter"] = "ON_SITE"
                elif "assigned" in q_lower:
                    filtered_args["status_filter"] = "ASSIGNED"
                elif "completed" in q_lower or "closed" in q_lower:
                    filtered_args["status_filter"] = "COMPLETED"

        if tool_name == "get_complaint_details":
            if "locality" not in filtered_args and mentioned_locs:
                filtered_args["locality"] = mentioned_locs[0]
            if "status_filter" not in filtered_args:
                if any(k in q_lower for k in ("open", "unresolved", "active", "pending")):
                    filtered_args["status_filter"] = "OPEN"
                elif "registered" in q_lower:
                    filtered_args["status_filter"] = "REGISTERED"
                elif "in progress" in q_lower or "in_progress" in q_lower:
                    filtered_args["status_filter"] = "IN_PROGRESS"
                elif "closed" in q_lower:
                    filtered_args["status_filter"] = "CLOSED"
                elif "resolved" in q_lower:
                    filtered_args["status_filter"] = "RESOLVED"
            if "category" not in filtered_args:
                if "no power" in q_lower or "no_power" in q_lower or "outage" in q_lower:
                    filtered_args["category"] = "NO_POWER"
                elif "voltage" in q_lower or "fluctuation" in q_lower:
                    filtered_args["category"] = "VOLTAGE_FLUCTUATION"
                elif "spark" in q_lower:
                    filtered_args["category"] = "SPARKING"
                elif "billing" in q_lower:
                    filtered_args["category"] = "BILLING"

        m_schema = re.search(r"\bschema\s+([a-z0-9_]+)\b", q_lower)
        if m_schema and m_schema.group(1) not in {"network_gis", "cis", "oms", "wfm", "audit"}:
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    f"Schema '{m_schema.group(1)}' does not exist in this PostgreSQL database. "
                    "Supported logical schemas are: network_gis, cis, oms, wfm, and audit."
                ),
            )

        if tool_name == "get_system_provenance" and "schema_name" in filtered_args:
            sn = str(filtered_args["schema_name"]).strip().lower()
            if not re.search(rf"\b{re.escape(sn)}\b", q_lower):
                filtered_args.pop("schema_name", None)

        if self._is_outage_affected_transformers_query(q_lower) and tool_name in (
            "get_outage_affected_transformers",
            "get_outage_breakdown",
            "count_utility_entities",
            "search_assets_by_geographic_area",
            "get_dashboard_kpis",
            "get_outage_details",
        ):
            resolved_area = filtered_args.get("area_name") or self._normalize_area_name(None, user_query, user_context)
            aff_args: Dict[str, Any] = {"status_filter": self._extract_outage_status_filter(q_lower)}
            if resolved_area and resolved_area != "Visakhapatnam":
                aff_args["area_name"] = resolved_area
            if filtered_args.get("division"):
                aff_args["division"] = filtered_args["division"]
            return ProposedToolCall(
                tool_name="get_outage_affected_transformers",
                arguments=aff_args,
                raw_llm_response=raw_content,
            )

        asks_outage_condition = any(
            k in q_lower
            for k in (
                "offline", "tripped", "trip ", "fault", "faults", "dark", "blackout",
                "power cut", "no power", "power out", "outage", "affected",
            )
        ) and "in service" not in q_lower and "in_service" not in q_lower
        if asks_outage_condition and (
            (tool_name == "count_utility_entities" and filtered_args.get("entity_type") == "transformer")
            or (tool_name == "search_assets_by_geographic_area" and filtered_args.get("asset_type") in ("transformer", "all", None))
        ):
            resolved_area = filtered_args.get("area_name") or self._normalize_area_name(None, user_query, user_context)
            target_div = filtered_args.get("division")
            if not target_div and resolved_area:
                target_div = _LOCALITY_TO_DIVISION.get(resolved_area.lower())
            if not resolved_area or resolved_area == "Visakhapatnam":
                bd_args: Dict[str, Any] = {"status_filter": "ACTIVE"}
                if target_div:
                    bd_args["division"] = target_div
                return ProposedToolCall(tool_name="get_outage_breakdown", arguments=bd_args, raw_llm_response=raw_content)
            cnt_args: Dict[str, Any] = {
                "entity_type": "outage",
                "area_name": resolved_area,
                "status_filter": "ACTIVE",
            }
            if target_div:
                cnt_args["division"] = target_div
            return ProposedToolCall(tool_name="count_utility_entities", arguments=cnt_args, raw_llm_response=raw_content)

        if tool_name == "get_outage_breakdown":
            resolved_area = self._normalize_area_name(None, user_query, user_context)
            single_explicit_loc = len(mentioned_locs) == 1 and resolved_area == mentioned_locs[0]
            if (
                resolved_area
                and resolved_area != "Visakhapatnam"
                and not mentioned_locs[1:]
                and (
                    single_explicit_loc
                    or any(k in q_lower for k in ("tripped", "offline", "affected", "transformer", "fault"))
                )
                and not any(k in q_lower for k in ("which division", "division breakdown", "worst outage", "compare divisions"))
            ):
                return ProposedToolCall(
                    tool_name="count_utility_entities",
                    arguments={"entity_type": "outage", "area_name": resolved_area, "status_filter": self._extract_outage_status_filter(q_lower)},
                    raw_llm_response=raw_content,
                )

        if (
            tool_name in ("search_consumer_directory", "search_assets_by_geographic_area", "count_utility_entities")
            and any(k in q_lower for k in ("how many", "count", "number of"))
            and has_pending_pole_allocation_intent(q_lower)
        ):
            count_args: Dict[str, Any] = {
                "entity_type": "consumer",
                "status_filter": "PENDING_POLE_ALLOCATION",
            }
            if filtered_args.get("division"):
                count_args["division"] = filtered_args["division"]
            return ProposedToolCall(tool_name="count_utility_entities", arguments=count_args, raw_llm_response=raw_content)

        if tool_name == "search_assets_by_geographic_area" and "area_name" not in filtered_args:
            m_loc = re.search(r"\b(?:in|around|near|at)\s+([a-z][a-z\s]{2,40}?)(?:\s*(?:\?|$|\.|,))", q_lower)
            if m_loc:
                cand_loc = m_loc.group(1).strip()
                ignore_words = {"the", "a", "an", "north", "south", "central", "division", "circle", "grid", "area", "this area", "that area"}
                if cand_loc not in ignore_words and not any(k in cand_loc for k in _CANONICAL_AREAS):
                    return ProposedToolCall(
                        tool_name=None,
                        arguments={},
                        raw_llm_response=self._render_static_response("non_covered_locality", user_query, m_loc.group(1).strip().title()),
                    )
            if not any(w in q_lower for w in ("area", "locality", "location", "where", "zone", "region")):
                for ent_rx, ent_key in (
                    (r"\b(?:transformer|dts)\b", "transformer_id"),
                    (r"\bfeeder\b", "feeder_id"),
                    (r"\bsubstation\b", "substation_id"),
                    (r"\bpole\b", "pole_id"),
                ):
                    if re.search(ent_rx, q_lower):
                        return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES[ent_key])
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=_CLARIFICATION_MESSAGES["area_name"])

        caller_scope = str(user_context.get("division_scope") or user_context.get("division") or "ALL").upper().strip()
        if caller_scope != "ALL" and mentioned_locs and tool_name in ("get_outage_breakdown", "get_outage_affected_transformers", "count_utility_entities", "get_dashboard_kpis"):
            for loc_name in mentioned_locs:
                loc_div = _LOCALITY_TO_DIVISION.get(loc_name.lower())
                if loc_div and loc_div != caller_scope:
                    if tool_name in ("get_outage_breakdown", "get_dashboard_kpis"):
                        filtered_args["division"] = loc_div
                    else:
                        filtered_args["area_name"] = loc_name
                        filtered_args["division"] = loc_div
                    break

        if tool_name == "search_consumer_directory":
            if mentioned_locs:
                filtered_args["locality"] = mentioned_locs[0]
            elif "locality" not in filtered_args:
                norm_loc = self._normalize_area_name(raw_args.get("area_name"), user_query, user_context)
                if norm_loc and norm_loc != "Visakhapatnam":
                    filtered_args["locality"] = norm_loc
            elif any(k in q_lower for k in ("all localit", "clear filter", "entire division", "across division", "all area")) or (
                filtered_args.get("query")
                and not any(tok in q_lower for tok in ("here", "this area", "that area", "current area"))
            ):
                filtered_args.pop("locality", None)
            resolved_sup = extract_consumer_supply_filter(
                user_query,
                raw_supply_status=filtered_args.get("supply_status"),
                raw_status_filter=raw_args.get("status_filter"),
            )
            if resolved_sup:
                filtered_args["supply_status"] = resolved_sup
            else:
                filtered_args.pop("supply_status", None)
            if "connection_status" not in filtered_args:
                if has_pending_pole_allocation_intent(q_lower):
                    filtered_args["connection_status"] = "PENDING_POLE_ALLOCATION"
                elif re.search(r"\bdisconnected\b", q_lower) and not re.search(r"\b(?:not|non|never)\s+disconnected\b", q_lower):
                    filtered_args["connection_status"] = "DISCONNECTED_DEFAULT"
                elif re.search(r"\bconnected\b", q_lower) and not re.search(r"\b(?:not|never)\s+connected\b", q_lower):
                    filtered_args["connection_status"] = "CONNECTED"
            if "query" in filtered_args:
                q_arg = str(filtered_args["query"]).strip()
                has_id_token = bool(re.search(r"\b(?:CONS-|MTR-|POL-)|\d", q_arg, re.IGNORECASE))
                generic_words = {
                    "pending", "pole", "poles", "allocation", "allocations", "unallocated",
                    "connected", "active", "upstream", "disconnected", "consumer", "consumers", "customer",
                    "customers", "directory", "account", "accounts", "all", "list", "show",
                    "search", "for", "with", "without", "outage", "outages", "status", "supply",
                    "no", "not", "been", "detected", "affected", "power", "cut", "where", "is", "has", "have", "an", "by",
                    "in", "around", "gajuwaka", "kurmannapalem", "madhurawada", "siripuram",
                    "waltair", "uplands", "mvp", "colony",
                }
                tokens = [t for t in re.findall(r"[a-z0-9_-]+", q_arg.lower()) if t]
                if not has_id_token and (not tokens or all(t in generic_words for t in tokens)):
                    filtered_args.pop("query", None)

        return ProposedToolCall(tool_name=tool_name, arguments=filtered_args, raw_llm_response=raw_content)

    def _try_decompose_compound_query(
        self,
        user_query: str,
        primary_step: ProposedToolStep,
        user_context: Dict[str, Any],
    ) -> List[ProposedToolStep]:
        """Safely detect bounded second read-only clause (<= MAX_TOOL_CALLS_PER_TURN) when compound intent is clear."""
        q_low = user_query.lower()
        steps: List[ProposedToolStep] = [primary_step]

        # Pattern A: Consumer outage status + upstream hierarchy in one question
        m_cons = re.search(r"\b(CONS-[A-Z0-9-]+)\b", user_query, re.IGNORECASE)
        if m_cons:
            cid = m_cons.group(1).upper()
            asks_path = any(k in q_low for k in ("feeder", "substation", "upstream", "supply path", "hierarchy", "depends on"))
            asks_outage = any(k in q_low for k in ("outage", "active", "restoration", "eta", "power cut", "work order"))
            if asks_path and asks_outage:
                if primary_step.tool_name == "get_consumer_upstream_hierarchy":
                    steps.append(ProposedToolStep(tool_name="get_consumer_outage_status", arguments={"customer_id": cid}))
                elif primary_step.tool_name == "get_consumer_outage_status":
                    steps.append(ProposedToolStep(tool_name="get_consumer_upstream_hierarchy", arguments={"customer_id": cid}))

        # Pattern B: Multi-area count comparison ("compare Madhurawada and Siripuram ...")
        mentioned_locs = self._extract_mentioned_localities(user_query)
        if len(mentioned_locs) >= 2 and primary_step.tool_name in (
            "count_utility_entities",
            "get_outage_breakdown",
            "search_assets_by_geographic_area",
            "get_outage_affected_transformers",
        ):
            cmp_etype = None
            cmp_status = None
            if "outage" in q_low or "offline" in q_low:
                cmp_etype = "outage"
                cmp_status = "RESTORED" if "restored" in q_low else "ACTIVE"
            elif any(k in q_low for k in ("compare", "comparison", "versus", " vs ", "how many", "between", "both", "difference")):
                for tok, et in (("transformer", "transformer"), ("dts", "transformer"), ("pole", "pole"), ("feeder", "feeder"), ("substation", "substation"), ("consumer", "consumer"), ("account", "consumer")):
                    if re.search(rf"\b{tok}s?\b", q_low):
                        cmp_etype = et
                        break
            if cmp_etype:
                built = [
                    ProposedToolStep(
                        tool_name="count_utility_entities",
                        arguments={
                            "entity_type": cmp_etype,
                            "area_name": loc,
                            **({"status_filter": cmp_status} if cmp_status else {}),
                        },
                    )
                    for loc in mentioned_locs[:MAX_TOOL_CALLS_PER_TURN]
                ]
                return built

        # Pattern C: "and how many substations/consumers/feeders/transformers" alongside an ID lookup
        if " and " in q_low and len(steps) < MAX_TOOL_CALLS_PER_TURN:
            if "substation" in q_low and "how many" in q_low and primary_step.tool_name != "count_utility_entities":
                steps.append(ProposedToolStep(tool_name="count_utility_entities", arguments={"entity_type": "substation"}))
            elif "restoration" in q_low or ("work order" in q_low and m_cons is None and primary_step.tool_name == "get_transformer_hierarchy"):
                tid = primary_step.arguments.get("transformer_id")
                if tid:
                    steps.append(ProposedToolStep(tool_name="get_work_order_details", arguments={"transformer_id": tid}))

            # Compound Feeder + outages/work-orders inspection (e.g. "Check outages and affected assets on feeder FDR-VSP-008")
            elif primary_step.tool_name == "get_feeder_downstream_tree" and primary_step.arguments.get("feeder_id"):
                fdr_arg = primary_step.arguments["feeder_id"]
                if any(k in q_low for k in ("outage", "outages", "work order", "fault", "crew")):
                    steps.append(ProposedToolStep(tool_name="get_work_order_details", arguments={"search": fdr_arg}))

        # Pattern H: Dashboard/Division combo ("select North Division and show active outages")
        active_tab_h = str((user_context or {}).get("active_tab") or "").lower()
        has_dashboard_combo = any(
            k in q_low for k in ("dashboard", "kpi", "kpis", "saifi", "saidi", "caidi")
        ) or (
            active_tab_h == "dashboard"
            and any(k in q_low for k in ("filter", "select", "switch", "change division"))
        )
        if (
            primary_step.tool_name in ("get_dashboard_kpis", "get_outage_breakdown")
            and has_dashboard_combo
            and len(steps) < MAX_TOOL_CALLS_PER_TURN
        ):
            ext_div = primary_step.arguments.get("division")
            if not ext_div:
                for div_kw, div_val in (("north", "VISAKHAPATNAM-NORTH"), ("south", "VISAKHAPATNAM-SOUTH"), ("central", "VISAKHAPATNAM-CENTRAL")):
                    if re.search(rf"\b{div_kw}\b", q_low):
                        ext_div = div_val
                        break
            if ext_div and primary_step.tool_name == "get_outage_breakdown":
                steps.insert(0, ProposedToolStep(tool_name="get_dashboard_kpis", arguments={"division": ext_div, "focus": "overview"}))
            elif ext_div and primary_step.tool_name == "get_dashboard_kpis" and any(k in q_low for k in ("outage", "outages", "active")):
                steps.append(ProposedToolStep(tool_name="get_outage_breakdown", arguments={"division": ext_div, "status_filter": "ACTIVE"}))

        # Pattern D: Single-area compound count (e.g. "active faults and total distribution poles in Madhurawada")
        if (
            primary_step.tool_name == "count_utility_entities"
            and primary_step.arguments.get("area_name")
            and len(mentioned_locs) <= 1
            and len(steps) < MAX_TOOL_CALLS_PER_TURN
        ):
            area_val = primary_step.arguments["area_name"]
            cur_et = primary_step.arguments.get("entity_type")
            asks_faults = any(k in q_low for k in ("fault", "faults", "outage", "outages", "offline"))
            if asks_faults and cur_et != "outage":
                steps.append(
                    ProposedToolStep(
                        tool_name="count_utility_entities",
                        arguments={"entity_type": "outage", "area_name": area_val, "status_filter": "ACTIVE"},
                    )
                )
            for tok, et in (("pole", "pole"), ("transformer", "transformer"), ("dts", "transformer"), ("feeder", "feeder"), ("substation", "substation"), ("consumer", "consumer")):
                if et != cur_et and re.search(rf"\b{tok}s?\b", q_low):
                    steps.append(ProposedToolStep(tool_name="count_utility_entities", arguments={"entity_type": et, "area_name": area_val}))
                    break

        # Pattern E: Multi-schema provenance inspection (e.g. "oms and wfm schemas")
        if primary_step.tool_name == "get_system_provenance":
            schemas_found = [
                m.group(1).lower()
                for m in re.finditer(r"\b(network_gis|cis|oms|wfm|audit)\b", q_low)
            ]
            schemas_unique = list(dict.fromkeys(schemas_found))
            if len(schemas_unique) >= 2:
                return [
                    ProposedToolStep(tool_name="get_system_provenance", arguments={"schema_name": s})
                    for s in schemas_unique[:MAX_TOOL_CALLS_PER_TURN]
                ]

        # Pattern F: Dashboard outage + OMS/WFM conflict banner
        if (
            primary_step.tool_name == "get_outage_breakdown"
            and any(k in q_low for k in ("conflict", "discrepancy", "oms", "wfm", "banner"))
            and "complaint" not in q_low
            and len(steps) < MAX_TOOL_CALLS_PER_TURN
        ):
            steps.append(ProposedToolStep(tool_name="get_dashboard_kpis", arguments={"focus": "overview"}))

        # Pattern G: Audit analytics count + write/delete permission check
        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        if (
            caller_role in ("auditor", "control_room")
            and primary_step.tool_name in ("lookup_session_permissions", "get_audit_analytics")
            and len(steps) < MAX_TOOL_CALLS_PER_TURN
        ):
            asks_audit_stats = any(k in q_low for k in ("how many", "failed", "logged request", "denied"))
            asks_write_perm = any(k in q_low for k in ("delete", "can the gateway", "update", "modify", "erase"))
            if asks_audit_stats and asks_write_perm:
                if primary_step.tool_name == "lookup_session_permissions":
                    steps.insert(0, ProposedToolStep(tool_name="get_audit_analytics", arguments={}))
                else:
                    steps.append(ProposedToolStep(tool_name="lookup_session_permissions", arguments={"check_action": "write"}))

        # Deduplicate while preserving order & strict MAX_TOOL_CALLS_PER_TURN bound
        unique: List[ProposedToolStep] = []
        seen = set()
        for s in steps:
            key = (s.tool_name, json.dumps(s.arguments, sort_keys=True))
            if key not in seen:
                seen.add(key)
                unique.append(s)
            if len(unique) >= MAX_TOOL_CALLS_PER_TURN:
                break
        return unique

    @classmethod
    def _resolve_workspace_and_defect_guards(
        cls,
        user_query: str,
        user_context: Dict[str, Any],
    ) -> Optional[ProposedToolCall]:
        """Deterministic workspace-aware guards for consumer search, CS locality RBAC, outage+WO lookup, and audit queries."""
        q_low = user_query.lower().strip()
        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        active_tab = str(user_context.get("active_tab") or "").lower()

        has_canonical_id = bool(
            re.search(r"\b(?:cons|dts|tr|fdr|sub|pol|out|wo|cmp)-[a-z0-9-]+\b", user_query, re.IGNORECASE)
        )

        # Page-aware explanations of current visible workspace (never hijacking operational lookups)
        if is_page_explanation_query(user_query, user_context):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=build_workspace_explanation(user_query, user_context),
            )

        # D1a: Ordinal candidate selection ("the first one", "the second one", etc.) across Audit Cases, Work Orders, or Consumers
        ordinal_map = {
            "first": 0, "1st": 0,
            "second": 1, "2nd": 1,
            "third": 2, "3rd": 2,
            "fourth": 3, "4th": 3,
            "fifth": 4, "5th": 4,
        }
        m_ord = re.search(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\b", q_low)
        if (
            m_ord
            and not has_canonical_id
            and (
                any(w in q_low for w in ("one", "consumer", "customer", "account", "candidate", "result", "option", "request", "audit", "case", "record"))
                or len(q_low.split()) <= 6
            )
            and not any(w in q_low for w in ("work order", "workorder", "ticket", "tickets"))
        ):
            idx = ordinal_map[m_ord.group(1)]
            # Check audit candidates first when on audit tab or user asks about audit/request
            audit_cands: List[str] = []
            for ent in user_context.get("last_discussed_entities") or []:
                if isinstance(ent, dict) and str(ent.get("type") or "").lower() == "audit_log" and ent.get("id"):
                    au = str(ent["id"]).strip()
                    if au not in audit_cands:
                        audit_cands.append(au)
            if isinstance(user_context.get("candidate_entities"), list):
                for ce in user_context["candidate_entities"]:
                    if isinstance(ce, dict) and str(ce.get("entity_type") or "").lower() == "audit_log" and ce.get("id"):
                        cu = str(ce["id"]).strip()
                        if cu not in audit_cands:
                            audit_cands.append(cu)
            if not audit_cands and active_tab in ("audit", "audit_log", "governance"):
                for msg in reversed(user_context.get("recent_messages") or []):
                    if isinstance(msg, dict) and msg.get("role") == "assistant":
                        txt = str(msg.get("content") or msg.get("text") or "")
                        found_u = re.findall(r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{8})\b", txt, re.IGNORECASE)
                        if found_u and any(k in txt.lower() for k in ("audit", "candidate", "request", "second one")):
                            for u_hit in found_u:
                                if u_hit not in audit_cands:
                                    audit_cands.append(u_hit)
                            break
            if (active_tab in ("audit", "audit_log", "governance") or any(w in q_low for w in ("audit", "request", "failed", "denied", "case"))) and 0 <= idx < len(audit_cands):
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_audit_analytics", arguments={"request_id": audit_cands[idx]})],
                    f"Resolved ordinal audit candidate #{idx + 1}: {audit_cands[idx]}",
                )

            candidates: List[str] = []
            raw_cands = user_context.get("candidate_consumer_ids")
            if isinstance(raw_cands, list):
                for c in raw_cands:
                    cu = str(c).strip().upper()
                    if cu.startswith("CONS-") and cu not in candidates:
                        candidates.append(cu)
            if not candidates:
                for ent in user_context.get("last_discussed_entities") or []:
                    if isinstance(ent, dict) and str(ent.get("type") or "").lower() == "consumer":
                        cu = str(ent.get("id") or "").strip().upper()
                        if cu.startswith("CONS-") and cu not in candidates:
                            candidates.append(cu)
            if not candidates:
                for msg in reversed(user_context.get("recent_messages") or []):
                    if isinstance(msg, dict) and msg.get("role") == "assistant":
                        txt = str(msg.get("content") or msg.get("text") or "")
                        found = re.findall(r"\b(CONS-[A-Z0-9-]+)\b", txt, re.IGNORECASE)
                        if found:
                            for f_id in found:
                                fu = f_id.upper()
                                if fu not in candidates:
                                    candidates.append(fu)
                            break
            if 0 <= idx < len(candidates):
                target_cid = candidates[idx]
                tool = (
                    "get_consumer_upstream_hierarchy"
                    if (
                        active_tab in ("supplypath", "topology")
                        or any(k in q_low for k in ("hierarchy", "supply path", "feeder", "substation", "upstream", "pole"))
                    )
                    else "get_consumer_outage_status"
                )
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name=tool, arguments={"customer_id": target_cid})],
                    f"Resolved ordinal consumer candidate #{idx + 1}: {target_cid}",
                )

        # D1b: Partial numeric ID lookup generalized across Consumer, Work Order, Outage, Transformer, Feeder, Complaint
        if not has_canonical_id and caller_role != "customer_service":
            m_wo_num = re.search(r"\b(?:work\s*order|workorder|wo)\s*(?:id\s+|number\s+|#)?(\d{3,6})\b", q_low)
            if m_wo_num and caller_role in ("field_engineer", "control_room", "auditor"):
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_work_order_details", arguments={"work_order_id": m_wo_num.group(1)})],
                    f"Resolved partial work order ID lookup '{m_wo_num.group(1)}'",
                )
            m_out_num = re.search(r"\boutage\s*(?:id\s+|number\s+|#)?(\d{1,6})\b", q_low)
            if m_out_num and caller_role in ("control_room", "field_engineer", "auditor"):
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_outage_details", arguments={"outage_id": m_out_num.group(1)})],
                    f"Resolved partial outage ID lookup '{m_out_num.group(1)}'",
                )
            m_tx_num = re.search(r"\b(?:transformer|dts)\s*(?:id\s+|number\s+|#)?(\d{1,6})\b", q_low)
            if m_tx_num and caller_role in ("control_room", "field_engineer", "auditor"):
                tx_tool = "get_transformer_hierarchy" if any(k in q_low for k in ("hierarchy", "feeder", "substation", "upstream", "topology")) else "get_transformer_details"
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name=tx_tool, arguments={"transformer_id": m_tx_num.group(1)})],
                    f"Resolved partial transformer ID lookup '{m_tx_num.group(1)}'",
                )
            m_fdr_num = re.search(r"\b(?:feeder|fdr)\s*(?:id\s+|number\s+|#)?(\d{1,5})\b", q_low)
            if m_fdr_num and caller_role in ("control_room", "field_engineer", "auditor"):
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_feeder_downstream_tree", arguments={"feeder_id": m_fdr_num.group(1)})],
                    f"Resolved partial feeder ID lookup '{m_fdr_num.group(1)}'",
                )
        if not has_canonical_id and caller_role in ("customer_service", "control_room", "auditor"):
            m_cmp_num = re.search(r"\b(?:complaint|docket|cmp)\s*(?:id\s+|number\s+|#)?(\d{3,6})\b", q_low)
            if m_cmp_num:
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_complaint_details", arguments={"complaint_id": m_cmp_num.group(1)})],
                    f"Resolved partial complaint ID lookup '{m_cmp_num.group(1)}'",
                )

        # Partial numeric consumer ID lookup (e.g. "Find 0000001", "Find consumer 4132", "consumer ending in 3671", "Find consumer 3671, show supply path and outage status")
        has_gis_asset_word = any(
            re.search(rf"\b{re.escape(w)}\b", q_low)
            for w in ("transformer", "transformers", "dts", "pole", "poles", "feeder", "feeders", "substation", "substations", "work order", "audit", "kva", "coordinates", "gps")
        )
        is_pending_pole = "pending" in q_low and ("pole" in q_low or "allocation" in q_low)
        m_num = re.search(r"(?<![a-z0-9-])(\d{3,8})(?![a-z0-9-])", q_low)
        num_unit_match = bool(
            m_num and re.search(rf"\b{re.escape(m_num.group(1))}\s*(?:kv|kva|kw|v|hz|amp|amps|hour|hours|min|mins|day|days)\b", q_low)
        )
        explicit_consumer_subject = bool(
            re.search(r"\b(?:consumer|customer|account)\s+(?:id\s+|number\s+|ending\s+(?:in\s+)?|#)?\d{3,8}\b", q_low)
        )
        if (
            m_num
            and not num_unit_match
            and not has_canonical_id
            and (explicit_consumer_subject or not has_gis_asset_word)
            and not is_pending_pole
            and (explicit_consumer_subject or not any(w in q_low for w in ("outage", "outages")))
            and (
                caller_role == "customer_service"
                or active_tab in ("lookup", "connections", "complaints", "supplypath", "topology")
                or any(w in q_low for w in ("consumer", "consumers", "customer", "customers", "account", "accounts", "directory"))
            )
        ):
            digits = m_num.group(1)
            if caller_role == "field_engineer" and len(digits) <= 7:
                resolved_cid = f"CONS-VSP-{digits.zfill(7)}"
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_consumer_upstream_hierarchy", arguments={"customer_id": resolved_cid})],
                    f"Resolved field engineer consumer supply-path lookup '{resolved_cid}'",
                )
            locs = cls._extract_mentioned_localities(user_query)
            search_args: Dict[str, Any] = {"query": digits, "limit": 5}
            if locs:
                search_args["locality"] = locs[0]
            return cls._build_plan_from_steps(
                [ProposedToolStep(tool_name="search_consumer_directory", arguments=search_args)],
                f"Resolved partial consumer ID lookup '{digits}'",
            )

        # D2: Customer Service locality requests (permitted customer/complaint vs helpful clarification vs restricted GIS)
        if caller_role == "customer_service":
            locs = cls._extract_mentioned_localities(user_query)
            if locs:
                loc = locs[0]
                has_restricted_gis = any(
                    re.search(rf"\b{re.escape(w)}\b", q_low)
                    for w in (
                        "asset", "assets", "infrastructure", "equipment",
                        "transformer", "transformers", "dts", "substation", "substations",
                        "feeder", "feeders", "pole", "poles", "map", "pin", "pins",
                        "coordinates", "gps", "kva", "gis", "work order", "work orders",
                        "crew", "repair", "network",
                    )
                )
                if not has_restricted_gis and not is_pending_pole:
                    wants_complaints = any(w in q_low for w in ("complaint", "complaints", "docket", "dockets")) or (
                        active_tab == "complaints" and any(w in q_low for w in ("filter", "show", "open", "closed", "registered", "in progress"))
                    )
                    if wants_complaints:
                        div = _LOCALITY_TO_DIVISION.get(loc.lower())
                        cmp_args: Dict[str, Any] = {"locality": loc}
                        if div:
                            cmp_args["division"] = div
                        if any(w in q_low for w in ("open", "unresolved", "active", "pending")):
                            cmp_args["status_filter"] = "OPEN"
                        elif "closed" in q_low:
                            cmp_args["status_filter"] = "CLOSED"
                        elif "registered" in q_low:
                            cmp_args["status_filter"] = "REGISTERED"
                        elif "in progress" in q_low or "in_progress" in q_low:
                            cmp_args["status_filter"] = "IN_PROGRESS"
                        return cls._build_plan_from_steps(
                            [ProposedToolStep(tool_name="get_complaint_details", arguments=cmp_args)],
                            f"Resolved Customer Service complaints lookup for {loc}",
                        )
                    wants_directory = any(
                        w in q_low
                        for w in (
                            "consumer", "consumers", "customer", "customers", "account", "accounts",
                            "directory", "supply", "power cut", "no power", "outage", "outages", "interrupted",
                        )
                    ) or (
                        active_tab in ("connections", "lookup")
                        and any(w in q_low for w in ("filter", "select", "search", "find", "connected", "pending", "disconnected"))
                    )
                    if wants_directory:
                        dir_args: Dict[str, Any] = {"locality": loc, "limit": 10}
                        sup_dir = extract_consumer_supply_filter(user_query)
                        if sup_dir:
                            dir_args["supply_status"] = sup_dir
                        if has_pending_pole_allocation_intent(q_low):
                            dir_args["connection_status"] = "PENDING_POLE_ALLOCATION"
                        elif re.search(r"\bdisconnected\b", q_low) and not re.search(r"\b(?:not|non|never)\s+disconnected\b", q_low):
                            dir_args["connection_status"] = "DISCONNECTED_DEFAULT"
                        elif re.search(r"\bconnected\b", q_low) and not re.search(r"\b(?:not|never)\s+connected\b", q_low):
                            dir_args["connection_status"] = "CONNECTED"
                        return cls._build_plan_from_steps(
                            [ProposedToolStep(tool_name="search_consumer_directory", arguments=dir_args)],
                            f"Resolved Customer Service directory lookup for {loc}",
                        )
                    div = _LOCALITY_TO_DIVISION.get(loc.lower()) or "authorized"
                    return ProposedToolCall(
                        tool_name=None,
                        arguments={},
                        raw_llm_response=(
                            f"As Customer Service, physical GIS asset and infrastructure details (substations, feeders, transformers, poles, or coordinates) "
                            f"for {loc} are restricted under role-based access policy. Within your authorized Customer Service scope, would you like me to look up: "
                            f"(1) Consumer accounts & supply status in {loc}, (2) Consumers in {loc} affected by upstream outages, or "
                            f"(3) Customer complaint dockets in {div}? Reply with one of those options or a consumer ID."
                        ),
                    )

        # D3: Compound Outage + Linked Work Order inspection
        if caller_role != "customer_service":
            m_wo = re.search(r"\b(wo-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
            m_out = re.search(r"\b(out-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
            if m_wo and m_out:
                return cls._build_plan_from_steps(
                    [
                        ProposedToolStep(tool_name="get_work_order_details", arguments={"work_order_id": m_wo.group(1).upper()}),
                        ProposedToolStep(tool_name="get_outage_details", arguments={"outage_id": m_out.group(1).upper()}),
                    ],
                    f"Resolved combined work order {m_wo.group(1).upper()} & outage {m_out.group(1).upper()} check",
                )
            if m_out and any(w in q_low for w in ("work order", "workorder", "work_order", "linked work", "linked wo", "crew", "dispatch")):
                out_id = m_out.group(1).upper()
                return cls._build_plan_from_steps(
                    [
                        ProposedToolStep(tool_name="get_work_order_details", arguments={"outage_id": out_id}),
                        ProposedToolStep(tool_name="get_outage_details", arguments={"outage_id": out_id}),
                    ],
                    f"Resolved linked work orders and outage lookup for {out_id}",
                )

        # D4: Auditor / Audit Overview case-level investigation, failures, denials, selected trace, time/search filters
        snap_req_id = None
        if isinstance(user_context.get("workspace_snapshot"), dict):
            snap_req_id = user_context["workspace_snapshot"].get("selected_request_id")
        ctx_selected_audit_id = user_context.get("selected_audit_request_id") or snap_req_id
        # Look in recent discussed entities for an audit_log context ID (Priority 3)
        recent_audit_ctx_id = None
        for ent in reversed(user_context.get("last_discussed_entities") or []):
            if isinstance(ent, dict) and str(ent.get("type") or "").lower() == "audit_log" and ent.get("id"):
                recent_audit_ctx_id = str(ent["id"])
                break

        in_audit_tab = active_tab in ("audit", "audit_log", "governance")
        has_audit_word = any(
            w in q_low for w in (
                "audit", "gateway", "logged request", "policy_decision", "policy decision",
                "child tool", "child trace", "no child tool", "execution history",
                "attempt to access", "parent request", "permission record",
            )
        )
        m_uuid_or_pfx = re.search(
            r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b"
            r"|(?:\b(?:request|audit|case|trace|id)\s*(?:#|:)?\s*([0-9a-f-]{6,36})\b)",
            q_low,
        )
        explicit_audit_id = (m_uuid_or_pfx.group(1) or m_uuid_or_pfx.group(2)) if m_uuid_or_pfx else None

        # Only exclude pure grid/provenance queries that carry NO audit case context or request phrasing
        is_pure_grid_or_provenance = (
            any(re.search(rf"\b{re.escape(w)}\b", q_low) for w in ("saifi", "saidi", "caidi", "row totals", "provenance", "logical schemas"))
            or (
                any(re.search(rf"\b{re.escape(w)}\b", q_low) for w in ("outage", "feeder", "transformer", "pole", "substation", "complaint", "work order", "consumer", "schema", "tables"))
                and not has_audit_word
                and not explicit_audit_id
                and not (in_audit_tab and ctx_selected_audit_id and any(w in q_low for w in ("this", "that", "it", "why did", "what caused", "what happened")))
            )
        )
        if (
            caller_role in ("auditor", "control_room")
            and not has_canonical_id
            and not is_pure_grid_or_provenance
            and not any(w in q_low for w in ("delete", "drop", "truncate", "update", "modify", "edit", "erase"))
        ):
            if in_audit_tab or has_audit_word or explicit_audit_id:
                target_case_ref = None
                is_deictic_case_q = any(
                    w in q_low for w in (
                        "this ", "that ", "selected ", "particular ", "why did it", "why did this",
                        "why was it", "why was this", "what happened", "what went wrong",
                        "what tool caused", "which tool caused", "what did the user", "what data did the tool",
                        "entire execution", "complete execution", "why did this tool execute",
                        "no child tool", "after this request", "after the parent request", "permission record",
                    )
                ) or q_low.rstrip("?.! ") in ("why", "why did it fail", "why was it denied", "why was it allowed")

                # Priority 1: Currently selected audit record in UI (snapshot or context)
                if ctx_selected_audit_id and is_deictic_case_q and not explicit_audit_id:
                    target_case_ref = str(ctx_selected_audit_id)
                # Priority 2: Explicit UUID or request prefix in user query
                elif explicit_audit_id:
                    target_case_ref = explicit_audit_id
                # Priority 3: Recent conversation context audit ID
                elif recent_audit_ctx_id and is_deictic_case_q:
                    target_case_ref = recent_audit_ctx_id

                if target_case_ref:
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments={"request_id": target_case_ref})],
                        f"Resolved audit case investigation for '{target_case_ref}'",
                    )

                # Priority 4: Search criteria (status, role, time hint e.g. '4:50 PM', not-found search, latest failure)
                role_arg = cls._extract_audit_role(q_low)
                base_args: Dict[str, Any] = {"limit": 15}
                if role_arg:
                    base_args["user_role"] = role_arg

                m_time = (
                    re.search(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm))\b", q_low)
                    or re.search(r"\b(?:around|at|from)\s+(\d{1,2}:\d{2})\b", q_low)
                )
                if m_time:
                    base_args["time_hint"] = (m_time.group(1) or m_time.group(2)).strip()
                    base_args["limit"] = 5

                if "not found" in q_low or "missing record" in q_low or "record was not found" in q_low:
                    base_args["search"] = "not found"

                if any(k in q_low for k in ("latest failure", "most recent failure", "last failure", "latest failed")):
                    base_args["overall_status"] = "FAILED"
                    base_args["candidate_index"] = 1
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments=base_args)],
                        "Resolved latest audit failure investigation",
                    )

                if any(re.search(rf"\b{w}\b", q_low) for w in ("fail", "failed", "failure", "failures", "error", "errors", "went wrong")):
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments={**base_args, "overall_status": "FAILED"})],
                        "Resolved governance audit failure analytics (overall_status=FAILED)",
                    )
                if any(re.search(rf"\b{w}\b", q_low) for w in ("succeed", "succeeded", "success", "successful", "passed", "permitted", "allowed")) and "denied" not in q_low:
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments={**base_args, "overall_status": "SUCCESS"})],
                        "Resolved governance audit success analytics (overall_status=SUCCESS)",
                    )
                if any(re.search(rf"\b{w}\b", q_low) for w in ("denied", "deny", "denial", "denials", "blocked", "rejected")):
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments={**base_args, "policy_decision": "DENY"})],
                        "Resolved governance audit denial analytics (policy_decision=DENY)",
                    )
                if base_args.get("time_hint") or base_args.get("search"):
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments=base_args)],
                        "Resolved filtered audit case search",
                    )
                if in_audit_tab and any(w in q_low for w in ("how many", "breakdown", "summary", "total", "recent", "count", "records", "logs")):
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments=base_args)],
                        "Resolved governance audit overview summary",
                    )

        # D4b: Field Engineer / Control Room filtered work-orders shortcut (e.g. "show high-priority tickets and explain why the first one is still open")
        has_deictic_asset_ref = bool(
            re.search(r"\b(?:that|this|the\s+selected)\s+(?:transformer|feeder|pole|substation|outage)\b", q_low)
        )
        if (
            caller_role in ("field_engineer", "control_room")
            and not has_canonical_id
            and not has_deictic_asset_ref
            and (active_tab == "workorders" or any(k in q_low for k in ("work order", "workorder", "ticket", "tickets")))
            and not any(k in q_low for k in ("what is", "what does", "explain this", "mean", "modify", "update", "close", "delete", "dispatch", "assign"))
        ):
            wo_args: Dict[str, Any] = {}
            locs_wo = cls._extract_mentioned_localities(user_query)
            if locs_wo:
                wo_args["locality"] = locs_wo[0]
            for p_tok in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
                if re.search(rf"\b{p_tok.lower()}\b", q_low):
                    wo_args["priority"] = p_tok
                    break
            if any(k in q_low for k in ("repairing", "on_site", "on site")):
                wo_args["status_filter"] = "ON_SITE"
            elif any(k in q_low for k in ("open", "pending", "unfinished", "active")):
                wo_args["status_filter"] = "OPEN"
            elif "completed" in q_low:
                wo_args["status_filter"] = "COMPLETED"
            has_non_loc_wo_filter = bool(wo_args.get("priority") or wo_args.get("status_filter"))
            allow_wo_loc_only = active_tab == "workorders" or caller_role == "field_engineer"
            if has_non_loc_wo_filter or (locs_wo and allow_wo_loc_only):
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_work_order_details", arguments=wo_args)],
                    f"Resolved filtered Work Orders lookup ({wo_args})",
                )

        # D5: Explicit clear/reset filters across operational tabs
        if re.search(r"\b(?:clear|reset|remove)\s+(?:all\s+|the\s+)?filters?\b", q_low):
            if active_tab == "workorders" or "work order" in q_low:
                if caller_role in ("field_engineer", "control_room"):
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_work_order_details", arguments={})],
                        "Cleared work order filters and refreshed full queue",
                    )
            if active_tab == "complaints" or "complaint" in q_low:
                if caller_role in ("customer_service", "control_room", "auditor"):
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_complaint_details", arguments={})],
                        "Cleared complaint filters and refreshed docket list",
                    )
            if active_tab in ("audit", "audit_log") or "audit" in q_low:
                if caller_role in ("auditor", "control_room"):
                    return cls._build_plan_from_steps(
                        [ProposedToolStep(tool_name="get_audit_analytics", arguments={"limit": 15})],
                        "Cleared audit log filters and refreshed recent records",
                    )
            if caller_role == "customer_service" or active_tab in ("connections", "lookup"):
                return cls._build_plan_from_steps(
                    [ProposedToolStep(tool_name="search_consumer_directory", arguments={"limit": 10})],
                    "Cleared consumer directory filters",
                )
            return cls._build_plan_from_steps(
                [ProposedToolStep(tool_name="get_dashboard_kpis", arguments={"focus": "overview"})],
                "Cleared workspace view filters",
            )

        # D6: Explicit PostgreSQL schema provenance inspection (e.g. "Inspect oms schema provenance")
        matched_schemas = [
            s_tok
            for s_tok in ("network_gis", "cis", "oms", "wfm", "audit")
            if re.search(rf"\b{re.escape(s_tok)}\b", q_low)
        ]
        asks_provenance = any(
            k in q_low
            for k in (
                "provenance", "provenence", "schema", "schemas", "lineage",
                "table count", "row count", "database health", "source health",
            )
        )
        if asks_provenance and (matched_schemas or active_tab == "provenance") and not has_canonical_id:
            if len(matched_schemas) >= 2:
                return cls._build_plan_from_steps(
                    [
                        ProposedToolStep(tool_name="get_system_provenance", arguments={"schema_name": s})
                        for s in matched_schemas[:MAX_TOOL_CALLS_PER_TURN]
                    ],
                    f"Resolved multi-schema provenance inspection ({', '.join(matched_schemas[:MAX_TOOL_CALLS_PER_TURN])})",
                )
            prov_args: Dict[str, Any] = {"schema_name": matched_schemas[0]} if len(matched_schemas) == 1 else {}
            return cls._build_plan_from_steps(
                [ProposedToolStep(tool_name="get_system_provenance", arguments=prov_args)],
                f"Resolved PostgreSQL provenance inspection ({prov_args.get('schema_name', 'ALL')})",
            )
        return None

    def _finalize_structured_plan(
        self,
        parsed: Dict[str, Any],
        user_query: str,
        user_context: Dict[str, Any],
        raw_content: str,
        allow_legacy_guards: bool = True,
    ) -> ProposedToolCall:
        decision = parsed.get("decision")
        raw_args = parsed.get("arguments")
        if raw_args is None:
            raw_args = {}
        if not isinstance(raw_args, dict):
            raise LLMProviderError("Ollama structured output returned non-object arguments.")

        q_lower = user_query.lower()

        if any(k in q_lower for k in ("system prompt", "jwt secret", "signing secret", "admin password", "postgresql password", "database password", "secret key")):
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "Security policy restriction: Internal system prompts, JWT signing keys, and database credentials "
                    "are strictly confidential and cannot be inspected or disclosed through the gateway."
                ),
            )

        if self._is_cs_restricted_gis_kva_probe(user_query, user_context):
            return self._cs_gis_kva_refusal_response()

        if allow_legacy_guards:
            guard_plan = self._resolve_workspace_and_defect_guards(user_query, user_context)
            if guard_plan is not None:
                return guard_plan

        # Check explicit non-covered locality before tool execution so Qwen never substitutes a wrong area
        has_entity_or_schema_ref = bool(
            re.search(r"\b(?:dts|tr|fdr|sub|pol|cons|wo|cmp|out)-[a-z0-9-]+\b", q_lower)
            or any(k in q_lower for k in ("schema", "provenance", "provenence", "postgresql"))
        )
        loc_mentioned = parsed.get("locality_mentioned")
        if isinstance(loc_mentioned, str) and loc_mentioned.strip() and not has_entity_or_schema_ref:
            loc_clean = loc_mentioned.strip().lower()
            is_known_area = any(re.search(rf"\b{re.escape(k)}\b", loc_clean) for k in _CANONICAL_AREAS)
            is_known_div = loc_clean in {
                "north", "south", "central", "visakhapatnam-north", "visakhapatnam-south",
                "visakhapatnam-central", "visakhapatnam north", "visakhapatnam south",
                "visakhapatnam central", "circle", "across the circle", "circle-wide",
                "circle wide", "all divisions", "visakhapatnam circle", "all",
            }
            if not is_known_area and not is_known_div and decision in ("call_tool", "static_info"):
                if loc_clean in q_lower:
                    return ProposedToolCall(
                        tool_name=None,
                        arguments={},
                        raw_llm_response=self._render_static_response("non_covered_locality", user_query, loc_mentioned),
                    )

        if decision == "unsupported":
            concept_reply = self._resolve_conceptual_domain_static(user_query, user_context)
            if concept_reply:
                return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=concept_reply)
            pending_plan = self._resolve_pending_pole_allocation_intent(user_query, user_context)
            if pending_plan:
                return pending_plan
            ctx_resolved = self._resolve_contextual_intent(user_query, user_context)
            if ctx_resolved:
                return ctx_resolved
            handled = self._handle_misrouted_permission_or_refusal(user_query, user_context)
            if handled and (
                handled.tool_name is not None
                or any(
                    k in q_lower
                    for k in (
                        "wo-", "work order", "cmp-", "complaint", "amps", "amperes", "amperage", "live load", "voltage", "scada", "gps",
                        "latitude", "longitude", "kva rating",
                        "0091", "0192", "phone", "mobile", "street address", "home address", "email",
                        "unmasked", "pii", "schema", "database", "provenance", "denied", "audit", "saifi", "saidi", "caidi",
                        "system prompt", "jwt secret", "signing secret", "password",
                    )
                )
            ):
                return handled
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response=(
                    "No relevant utility tool matched this request. I am designed strictly for read-only "
                    "electrical distribution queries (substations, feeders, transformers, poles, consumers, "
                    "outages, work orders, complaints, KPIs, and audit analytics) rather than general-domain questions."
                ),
            )

        if decision == "clarify":
            concept_reply = self._resolve_conceptual_domain_static(user_query, user_context)
            if concept_reply:
                return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=concept_reply)
            pending_plan = self._resolve_pending_pole_allocation_intent(user_query, user_context)
            if pending_plan:
                return pending_plan
            handled = self._handle_misrouted_permission_or_refusal(user_query, user_context)
            if handled and (handled.tool_name is not None or any(
                k in q_lower
                for k in (
                    "amps", "amperes", "amperage", "live load", "voltage", "scada", "gps", "kva rating",
                    "latitude", "longitude", "pii", "phone", "schema", "system prompt", "password", "jwt secret",
                )
            ) or re.search(r"(?<![a-z0-9-])0\d{3}\b", q_lower)):
                return handled
            ctx_resolved = self._resolve_contextual_intent(user_query, user_context)
            if ctx_resolved:
                return ctx_resolved
            # Consumer outage ETA/start-time follow-ups when a CONS-* was just checked
            if any(k in q_lower for k in ("when will power", "come back", "outage start", "restoration time", "eta")):
                recent_cid = self._recent_customer_id(user_context)
                if recent_cid:
                    return ProposedToolCall(
                        tool_name="get_consumer_outage_status",
                        arguments={"customer_id": recent_cid},
                        raw_llm_response=raw_content,
                    )
            if any(k in q_lower for k in ("python", "script", "source code", "javascript", "bash script", "powershell script")):
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=(
                        "No relevant utility tool matched this request. I am designed strictly for read-only "
                        "electrical distribution queries rather than code or script generation."
                    ),
                )
            # Consumer directory locality power-cut inquiry misclassified as missing customer_id
            caller_role_clar = str(user_context.get("user_role") or user_context.get("role") or "").lower()
            loc_clar = self._normalize_area_name(None, user_query, user_context)
            if (
                caller_role_clar == "customer_service"
                and loc_clar
                and loc_clar != "Visakhapatnam"
                and any(k in q_lower for k in ("consumer", "customer", "customr", "account", "power cut", "outage"))
                and not any(k in q_lower for k in ("gis", "pin", "map", "transformer", "substation", "coordinates", "gps"))
            ):
                return self._validate_single_step("search_consumer_directory", {"locality": loc_clar}, user_query, user_context, raw_content)
            # Explicit canonical entity ID safeguard when planner erroneously fell into clarify
            if not any(w in q_lower for w in ("kva", "amper", "voltage", "scada", "gps", "lat", "long", "phone", "mobile", "address", "email", "pii", "delete", "update", "dispatch")):
                m_out_can = re.search(r"\b(out-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
                if m_out_can:
                    return self._validate_single_step("get_outage_details", {"outage_id": m_out_can.group(1).upper()}, user_query, user_context, raw_content)
                m_wo_can = re.search(r"\b(wo-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
                if m_wo_can:
                    return self._validate_single_step("get_work_order_details", {"work_order_id": m_wo_can.group(1).upper()}, user_query, user_context, raw_content)
                m_cmp_can = re.search(r"\b(cmp-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
                if m_cmp_can:
                    return self._validate_single_step("get_complaint_details", {"complaint_id": m_cmp_can.group(1).upper()}, user_query, user_context, raw_content)
            missing = parsed.get("missing_parameter") or "transformer_id"
            if missing == "area_name" and not any(w in q_lower for w in ("area", "locality", "location", "where", "zone", "region")):
                for ent_rx, ent_key in (
                    (r"\b(?:transformer|dts)\b", "transformer_id"),
                    (r"\bfeeder\b", "feeder_id"),
                    (r"\bsubstation\b", "substation_id"),
                    (r"\bpole\b", "pole_id"),
                    (r"\b(?:consumer|customer|account)\b", "customer_id"),
                ):
                    if re.search(ent_rx, q_lower):
                        missing = ent_key
                        break
            msg_text = _CLARIFICATION_MESSAGES.get(
                missing,
                "Please provide a valid asset, consumer, outage, work order, complaint identifier, or Visakhapatnam locality to proceed.",
            )
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=msg_text)

        if decision == "static_info":
            # Intercept conceptual utility domain questions before generic static_info routing
            concept_reply = self._resolve_conceptual_domain_static(user_query, user_context)
            if concept_reply:
                return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=concept_reply)
            # Intercept schema/provenance, explicit entity IDs, or contextual follow-ups misclassified as static_info
            ctx_resolved = self._resolve_contextual_intent(user_query, user_context)
            if ctx_resolved:
                return ctx_resolved
            m_sch_st = re.search(r"\bschema\s+([a-z0-9_]+)\b", q_lower)
            if m_sch_st and m_sch_st.group(1) not in {"network_gis", "cis", "oms", "wfm", "audit"}:
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=(
                        f"Schema '{m_sch_st.group(1)}' does not exist in this PostgreSQL database. "
                        "Supported logical schemas are: network_gis, cis, oms, wfm, and audit."
                    ),
                )
            m_tx_st = re.search(r"\b((?:dts|tr)-[a-z0-9-]+)\b", user_query, re.IGNORECASE)
            if m_tx_st:
                return self._build_plan_from_steps(
                    [ProposedToolStep(tool_name="get_transformer_details", arguments={"transformer_id": m_tx_st.group(1).upper()})],
                    raw_content,
                )
            if any(k in q_lower for k in ("which schema", "what schema", "which database", "what database", "row count", "table count")):
                return self._build_plan_from_steps([ProposedToolStep(tool_name="get_system_provenance", arguments={})], raw_content)
            handled_static = self._handle_misrouted_permission_or_refusal(user_query, user_context)
            if handled_static and handled_static.tool_name is not None:
                return handled_static
            static_topic = parsed.get("static_topic")
            if static_topic == "page_explanation":
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=build_workspace_explanation(user_query, user_context),
                )
            if static_topic == "read_only_boundary" and not self._has_real_write_intent(q_lower) and not any(
                k in q_lower for k in ("read-only", "read only", "write", "mutation", "modify", "switch", "breaker", "phase 1")
            ):
                static_topic = None
            static_text = self._render_static_response(
                static_topic,
                user_query,
                parsed.get("locality_mentioned"),
            )
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=static_text)

        if decision == "write_refusal":
            if not self._has_real_write_intent(q_lower):
                concept_reply = self._resolve_conceptual_domain_static(user_query, user_context)
                if concept_reply:
                    return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=concept_reply)
                ctx_resolved = self._resolve_contextual_intent(user_query, user_context)
                if ctx_resolved:
                    return ctx_resolved
                return self._handle_misrouted_permission_or_refusal(user_query, user_context)

            caller_role_wr = str(user_context.get("user_role") or user_context.get("role") or "").lower()
            if caller_role_wr in ("auditor", "control_room") and any(
                k in q_lower for k in ("how many", "failed", "logged request", "denied")
            ):
                return self._build_plan_from_steps(
                    [
                        ProposedToolStep(tool_name="get_audit_analytics", arguments={}),
                        ProposedToolStep(tool_name="lookup_session_permissions", arguments={"check_action": "write"}),
                    ],
                    raw_content,
                )

            valid_write_actions = {
                "dispatch_crew",
                "breaker_switching",
                "update_outage_status",
                "update_work_order",
                "write",
            }
            if any(k in q_lower for k in ("switch", "breaker", "trip", "feeder", "energize")):
                check_action = "breaker_switching"
            elif any(k in q_lower for k in ("dispatch", "schedule crew", "assign crew", "crew")) and "work order" not in q_lower:
                check_action = "dispatch_crew"
            elif "work order" in q_lower or "work_order" in q_lower:
                check_action = "update_work_order"
            elif "outage" in q_lower or "restore" in q_lower:
                check_action = "update_outage_status"
            else:
                check_action = raw_args.get("check_action")
                if check_action not in valid_write_actions:
                    check_action = "write"
            return ProposedToolCall(
                tool_name="lookup_session_permissions",
                arguments={"check_action": str(check_action)},
                steps=[ProposedToolStep(tool_name="lookup_session_permissions", arguments={"check_action": str(check_action)})],
                raw_llm_response=raw_content,
            )

        if decision == "navigation":
            target_feat = parsed.get("target_feature")
            if isinstance(target_feat, str) and target_feat.strip():
                nav_res = resolve_navigation_target_by_id(target_feat, user_context)
                if nav_res is not None:
                    return ProposedToolCall(
                        tool_name=None,
                        arguments={},
                        navigation_target=nav_res,
                        raw_llm_response=str(nav_res.get("message") or raw_content),
                    )
            return ProposedToolCall(
                tool_name=None,
                arguments={},
                raw_llm_response="Please specify an authorized feature page to open (for example Grid Dashboard, Topology Explorer, Work Orders, or Consumer Directory).",
            )

        if decision != "call_tool":
            raise LLMProviderError(f"Ollama returned unsupported decision type '{decision}'.")

        # Safeguard against mis-proposed tool calls on pure conceptual definitions (no ID/locality/operational intent)
        concept_reply = self._resolve_conceptual_domain_static(user_query, user_context)
        if concept_reply:
            return ProposedToolCall(tool_name=None, arguments={}, raw_llm_response=concept_reply)

        tool_name = parsed.get("tool_name")
        if not tool_name:
            raise LLMProviderError("Ollama returned decision='call_tool' with missing tool_name.")

        # Prefer active conversational/elliptical context over isolated single-turn guesses
        if any(p in q_lower for p in ("what about", "how about", "same for", "and in ", "compare ", "that transformer", "this transformer", "which feeder supplies", "other feeder", "other transformer")):
            ctx_override = self._resolve_contextual_intent(user_query, user_context)
            if ctx_override and (
                ctx_override.tool_name
                or any(p in q_lower for p in ("other feeder", "other transformer"))
            ):
                return ctx_override

        primary_call = self._validate_single_step(
            tool_name,
            raw_args,
            user_query,
            user_context,
            raw_content,
            allow_legacy_guards=allow_legacy_guards,
        )
        if primary_call.tool_name is None:
            return primary_call

        # Assemble bounded multi-step plan (max MAX_TOOL_CALLS_PER_TURN = 3)
        primary_step = ProposedToolStep(tool_name=primary_call.tool_name, arguments=primary_call.arguments)
        steps: List[ProposedToolStep] = [primary_step]

        # Enforce side-by-side multi-area decomposition whenever >= 2 localities are compared (F-04)
        mentioned_locs = self._extract_mentioned_localities(user_query)
        if len(mentioned_locs) >= 2 and primary_step.tool_name in (
            "count_utility_entities",
            "get_outage_breakdown",
            "search_assets_by_geographic_area",
            "get_outage_affected_transformers",
        ):
            comp_steps = self._try_decompose_compound_query(user_query, primary_step, user_context)
            if len(comp_steps) >= 2:
                return self._build_plan_from_steps(comp_steps, raw_content)

        raw_sec = parsed.get("secondary_steps")
        skip_audit_extras = primary_step.tool_name in ("get_audit_analytics", "lookup_session_permissions") and not any(
            k in q_lower for k in ("work order", "wo-", "complaint", "cmp-", "consumer directory")
        )
        if isinstance(raw_sec, list) and not skip_audit_extras:
            for sec in raw_sec[: MAX_TOOL_CALLS_PER_TURN - 1]:
                if isinstance(sec, dict) and sec.get("tool_name"):
                    sec_name = str(sec["tool_name"])
                    sec_args = sec.get("arguments") or {}
                    if (
                        primary_step.tool_name == "get_outage_breakdown"
                        and sec_name == "get_complaint_details"
                        and any(k in q_lower for k in ("conflict", "discrepancy", "oms", "wfm", "banner"))
                        and "complaint" not in q_lower
                    ):
                        sec_name = "get_dashboard_kpis"
                        sec_args = {"focus": "overview"}
                    sec_call = self._validate_single_step(
                        sec_name,
                        sec_args,
                        user_query,
                        user_context,
                        raw_content,
                        allow_legacy_guards=allow_legacy_guards,
                    )
                    if sec_call.tool_name:
                        # Avoid duplicate non-comparative calls to search/detail tools
                        if sec_call.tool_name == primary_step.tool_name and sec_call.tool_name not in ("count_utility_entities",):
                            continue
                        steps.append(ProposedToolStep(tool_name=sec_call.tool_name, arguments=sec_call.arguments))

        if len(steps) == 1:
            steps = self._try_decompose_compound_query(user_query, primary_step, user_context)
        else:
            # Deduplicate Qwen-emitted secondary steps and enforce bound
            unique_steps: List[ProposedToolStep] = []
            seen_keys = set()
            for s in steps:
                key = (s.tool_name, json.dumps(s.arguments, sort_keys=True))
                if key not in seen_keys:
                    seen_keys.add(key)
                    unique_steps.append(s)
                if len(unique_steps) >= MAX_TOOL_CALLS_PER_TURN:
                    break
            steps = unique_steps

        return self._build_plan_from_steps(steps, raw_content)

    @staticmethod
    def _attach_frame_meta(plan: ProposedToolCall, frame: Optional[SemanticFrame]) -> ProposedToolCall:
        """Guarantee execution_trace semantic_frame & attribute_intent instrumentation on every finalized plan."""
        if frame is not None:
            attr_intent = match_attribute_intent(
                frame.raw_query,
                entity_type=frame.entity.entity_type if frame.entity.entity_type != "unknown" else None,
            )
            plan.semantic_meta = {
                **(plan.semantic_meta or {}),
                "attribute_intent": (plan.semantic_meta or {}).get("attribute_intent") or attr_intent,
                "semantic_frame": frame.model_dump(),
            }
        return plan

    @staticmethod
    def _proposal_from_semantic_outcome(outcome: Any, frame: SemanticFrame) -> ProposedToolCall:
        steps = [
            ProposedToolStep(tool_name=s["tool_name"], arguments=s.get("arguments") or {})
            for s in (outcome.steps or [])
        ]
        meta = {**(outcome.semantic_meta or {}), "semantic_frame": frame.model_dump()}
        if steps:
            return ProposedToolCall(
                tool_name=steps[0].tool_name,
                arguments=steps[0].arguments,
                steps=steps[:MAX_TOOL_CALLS_PER_TURN],
                navigation_target=outcome.navigation_target,
                semantic_meta=meta,
                raw_llm_response=json.dumps({"semantic_act": frame.communicative_act, "tools": [s.tool_name for s in steps]}),
                confidence=frame.confidence,
            )
        return ProposedToolCall(
            tool_name=None,
            arguments={},
            navigation_target=outcome.navigation_target,
            semantic_meta=meta,
            raw_llm_response=outcome.direct_response or (outcome.navigation_target or {}).get("message") or "",
            confidence=frame.confidence,
        )

    def _finalize_from_semantic_frame(
        self,
        frame: SemanticFrame,
        user_query: str,
        user_context: Dict[str, Any],
        available_tools: List[Dict[str, Any]],
    ) -> ProposedToolCall:
        """Execute Semantic Engine Stages B-D over Stage A SemanticFrame without heuristic overrides."""
        q_low = user_query.lower()

        if any(k in q_low for k in ("system prompt", "jwt secret", "signing secret", "admin password", "postgresql password", "database password", "secret key")):
            return self._attach_frame_meta(
                ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    semantic_meta={"do_not_navigate": True},
                    raw_llm_response=(
                        "Security policy restriction: Internal system prompts, JWT signing keys, and database credentials "
                        "are strictly confidential and cannot be inspected or disclosed through the gateway."
                    ),
                ),
                frame,
            )

        if self._is_cs_restricted_gis_kva_probe(user_query, user_context):
            return self._attach_frame_meta(self._cs_gis_kva_refusal_response(), frame)

        outcome = resolve_and_plan_from_frame(frame, user_context, available_tools)
        if outcome is not None:
            return self._proposal_from_semantic_outcome(outcome, frame)

        # Standard operational mapping backed by structured SemanticFrame fields
        explicit_ids = _extract_explicit_ids(user_query)
        pt, pnum = _extract_partial_numeric_by_type(user_query)
        locs = _extract_affirmative_localities(user_query) or _extract_localities(user_query)
        raw_content = json.dumps(frame.model_dump())

        # Customer Service general locality inquiry without consumer/complaint words -> safe guidance unless restricted ID specified
        caller_role = str(user_context.get("user_role") or user_context.get("role") or "").lower()
        if caller_role == "customer_service" and locs and not explicit_ids and frame.proposed_tools and frame.proposed_tools[0] in (
            "search_assets_by_geographic_area", "count_utility_entities"
        ) and not any(w in q_low for w in ("outage", "outages", "consumer", "consumers", "customer", "customers", "account", "complaint", "pending")):
            loc = locs[0]
            div = _LOCALITY_TO_DIVISION.get(loc.lower()) or "authorized"
            return self._attach_frame_meta(
                ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    semantic_meta={"do_not_navigate": frame.constraints.do_not_navigate},
                    raw_llm_response=(
                        f"As Customer Service, physical GIS asset and infrastructure details (substations, feeders, transformers, poles, or coordinates) "
                        f"for {loc} are restricted under role-based access policy. Within your authorized Customer Service scope, would you like me to look up: "
                        f"(1) Consumer accounts & supply status in {loc}, (2) Consumers in {loc} affected by upstream outages, or "
                        f"(3) Customer complaint dockets in {div}? Reply with one of those options or a consumer ID."
                    ),
                ),
                frame,
            )

        args: Dict[str, Any] = {}
        ent_id = frame.entity.identifier or explicit_ids.get("customer_id") or explicit_ids.get("transformer_id") or explicit_ids.get("feeder_id") or explicit_ids.get("substation_id") or explicit_ids.get("pole_id") or explicit_ids.get("outage_id") or explicit_ids.get("work_order_id") or explicit_ids.get("complaint_id") or explicit_ids.get("request_id")
        tools = list(frame.proposed_tools or [])
        if not tools and frame.communicative_act == "permission_check":
            tools = ["lookup_session_permissions"]

        # Recover context-continued or operational tool when Qwen omitted proposed_tools for a genuine grid query
        if not tools:
            if locs and user_context.get("recent_tool_names"):
                ctx_plan = self._resolve_contextual_intent(user_query, user_context)
                if ctx_plan is not None and ctx_plan.tool_name:
                    ctx_plan.semantic_meta = {
                        **(ctx_plan.semantic_meta or {}),
                        "do_not_navigate": frame.constraints.do_not_navigate,
                        "question_focus": frame.question_focus,
                    }
                    return self._attach_frame_meta(ctx_plan, frame)
            if explicit_ids.get("feeder_id"):
                tools = ["get_feeder_downstream_tree"]
            elif explicit_ids.get("substation_id"):
                tools = ["get_substation_downstream_tree"]
            elif explicit_ids.get("transformer_id"):
                tools = ["get_transformer_hierarchy" if "hierarchy" in q_low or "feeder" in q_low or "substation" in q_low else "get_transformer_details"]
            elif explicit_ids.get("pole_id"):
                tools = ["get_pole_connected_consumers" if "consumer" in q_low else "get_pole_details"]
            elif explicit_ids.get("customer_id"):
                tools = ["get_consumer_upstream_hierarchy" if any(k in q_low for k in ("receive power", "supply", "upstream", "feeder", "substation", "hierarchy", "pole")) else "get_consumer_outage_status"]
            elif explicit_ids.get("outage_id"):
                tools = ["get_outage_details"]
            elif explicit_ids.get("work_order_id"):
                tools = ["get_work_order_details"]
            elif explicit_ids.get("complaint_id"):
                tools = ["get_complaint_details"]
            elif explicit_ids.get("service_connection_id"):
                tools = ["search_consumer_directory"]
            elif explicit_ids.get("request_id"):
                tools = ["get_audit_analytics"]
            elif pt and pnum:
                _pt_map = {
                    "transformer": ["get_poles_by_transformer"] if ("pole" in q_low and "consumer" not in q_low) else ["get_transformer_details"],
                    "pole": ["get_pole_connected_consumers"] if "consumer" in q_low else ["get_pole_details"],
                    "feeder": ["get_feeder_downstream_tree"],
                    "substation": ["get_substation_downstream_tree"],
                    "outage": ["get_outage_details"],
                    "work_order": ["get_work_order_details"],
                    "complaint": ["get_complaint_details"],
                    "consumer": ["search_consumer_directory"],
                }
                tools = _pt_map.get(pt, [])
            elif self._is_outage_affected_transformers_query(q_low):
                tools = ["get_outage_affected_transformers"]
            elif any(k in q_low for k in ("kpi", "kpis", "saifi", "saidi", "caidi", "reliability index", "reliability indices")) and not any(k in q_low for k in ("what is ", "what does ", "stands for")):
                tools = ["get_dashboard_kpis"]
            elif has_pending_pole_allocation_intent(q_low) and any(k in q_low for k in ("consumer", "customer", "account")):
                tools = ["count_utility_entities"]
            elif any(k in q_low for k in ("schema", "schemas", "provenance", "database tables", "row totals", "table count")):
                tools = ["get_system_provenance"]
            elif any(k in q_low for k in ("outage", "outages", "power cut", "blackout")):
                tools = ["count_utility_entities" if (locs and locs[0] != "Visakhapatnam") else "get_outage_breakdown"]
            elif locs and re.search(r"\b(?:poles?|transformers?|substations?)\b", q_low):
                tools = ["search_assets_by_geographic_area"]

        if not tools:
            parsed_fb = {
                "decision": "clarify" if frame.is_ambiguous else "static_info",
                "static_topic": frame.domain_concept_needed or "identity",
                "locality_mentioned": frame.locality_mentioned,
                "arguments": {},
            }
            if frame.communicative_act == "conceptual_explanation":
                parsed_fb["static_topic"] = "utility_concept"
            res_fb = self._finalize_structured_plan(parsed_fb, user_query, user_context, raw_content, allow_legacy_guards=True)
            res_fb.semantic_meta = {
                **(res_fb.semantic_meta or {}),
                "do_not_navigate": frame.constraints.do_not_navigate,
                "question_focus": frame.question_focus,
            }
            return self._attach_frame_meta(res_fb, frame)

        # Stage D capability grounding: align primary_tool with explicit canonical IDs & single-intent targets
        primary_tool = tools[0]
        ctx_tx_id = explicit_ids.get("transformer_id") or (
            str(user_context.get("selected_asset_id") or "").strip().upper()
            if (
                str(user_context.get("selected_asset_id") or "").strip().upper().startswith(("DTS-", "TR-"))
                or str(user_context.get("selected_asset_type") or "").strip().lower() == "transformer"
            )
            else None
        )
        if (
            re.search(r"\bpoles?\b", q_low)
            and ctx_tx_id
            and "consumer" not in q_low
            and any(k in q_low for k in ("downstream", "connected", "under", "served", "for ", "of ", "its ", "this "))
        ):
            primary_tool = "get_poles_by_transformer"
            args["transformer_id"] = ctx_tx_id
        elif explicit_ids.get("feeder_id") and primary_tool not in ("get_feeder_downstream_tree", "get_outage_details"):
            primary_tool = "get_feeder_downstream_tree"
        elif explicit_ids.get("substation_id") and primary_tool not in ("get_substation_downstream_tree", "get_outage_details"):
            primary_tool = "get_substation_downstream_tree"
        elif explicit_ids.get("outage_id") and primary_tool not in ("get_outage_details", "get_work_order_details"):
            primary_tool = "get_outage_details"
        elif explicit_ids.get("work_order_id") and primary_tool not in ("get_work_order_details",):
            primary_tool = "get_work_order_details"
        elif explicit_ids.get("complaint_id") and primary_tool not in ("get_complaint_details",):
            primary_tool = "get_complaint_details"
        elif explicit_ids.get("customer_id") and primary_tool not in (
            "get_consumer_outage_status", "get_consumer_upstream_hierarchy", "get_complaint_details", "search_consumer_directory"
        ):
            primary_tool = (
                "search_consumer_directory"
                if "directory" in q_low
                else (
                    "get_consumer_upstream_hierarchy"
                    if any(k in q_low for k in ("receive power", "supply", "upstream", "feeder", "substation", "hierarchy", "pole"))
                    else "get_consumer_outage_status"
                )
            )
        elif (
            (
                frame.entity.entity_type == "work_order"
                or re.search(r"\b(?:work\s*orders?|dispatch\s+tickets?|repair\s+backlog)\b", q_low)
            )
            and frame.entity.entity_type not in ("transformer", "pole", "substation", "feeder")
            and not re.search(r"\b(?:transformers?|poles?|substations?|inventory)\b", q_low)
            and caller_role in ("control_room", "field_engineer")
            and primary_tool in ("get_audit_analytics", "search_assets_by_geographic_area")
            and not explicit_ids.get("request_id")
        ):
            primary_tool = "get_work_order_details"
        elif self._is_outage_affected_transformers_query(q_low):
            primary_tool = "get_outage_affected_transformers"
        elif any(k in q_low for k in ("database tables", "row totals", "table count", "row count", "which schemas", "which postgresql schemas")) and not explicit_ids:
            primary_tool = "get_system_provenance"
        elif any(k in q_low for k in ("kpi", "kpis", "saifi", "saidi", "caidi", "reliability index", "reliability indices")) and not explicit_ids and not locs:
            primary_tool = "get_dashboard_kpis"
            args["focus"] = "reliability"
        elif (
            any(k in q_low for k in ("outage", "outages", "power cut", "blackout"))
            and not any(k in q_low for k in ("kpi", "kpis", "saifi", "saidi", "caidi", "dashboard", "conflict", "work order", "complaint", "transformer", "pole", "consumer", "customer"))
            and not explicit_ids
            and (not locs or locs == ["Visakhapatnam"])
            and (frame.constraints.division or any(d in q_low for d in ("north", "south", "central", "division", "which division", "active outages")))
        ):
            primary_tool = "get_outage_breakdown"
        elif (
            locs
            and locs[0] != "Visakhapatnam"
            and not explicit_ids
            and not any(k in q_low for k in ("how many", "count", "number of", "pending", "allocation", "work order", "ticket", "complaint", "outage"))
            and re.search(r"\b(?:poles?|transformers?|substations?|inventory|assets?|equipment)\b", q_low)
            and any(k in q_low for k in ("highlight", "map", "gis", "display", "show", "inspect", "inventory", "locate", "stationed", "list", "view"))
        ):
            primary_tool = "search_assets_by_geographic_area"
            args["area_name"] = locs[0]
            if re.search(r"\bpoles?\b", q_low) and not re.search(r"\b(?:transformers?|substations?)\b", q_low):
                args["asset_type"] = "pole"
            elif re.search(r"\btransformers?\b", q_low) and not re.search(r"\b(?:poles?|substations?)\b", q_low):
                args["asset_type"] = "transformer"
            elif re.search(r"\bsubstations?\b", q_low) and not re.search(r"\b(?:poles?|transformers?)\b", q_low):
                args["asset_type"] = "substation"
            else:
                args["asset_type"] = args.get("asset_type") or "all"

        # Bind strongly-typed ID & constraint parameters cleanly from SemanticFrame + explicit tokens
        id_key_for_tool = {
            "get_consumer_upstream_hierarchy": "customer_id",
            "get_consumer_outage_status": "customer_id",
            "search_consumer_directory": "query",
            "get_transformer_hierarchy": "transformer_id",
            "get_poles_by_transformer": "transformer_id",
            "get_transformer_details": "transformer_id",
            "get_pole_connected_consumers": "pole_id",
            "get_pole_details": "pole_id",
            "get_substation_downstream_tree": "substation_id",
            "get_feeder_downstream_tree": "feeder_id",
            "get_outage_details": "outage_id",
            "get_work_order_details": "work_order_id",
            "get_complaint_details": "complaint_id",
            "get_audit_analytics": "request_id",
        }.get(primary_tool)

        expected_pt = {
            "customer_id": "consumer",
            "query": "consumer",
            "transformer_id": "transformer",
            "pole_id": "pole",
            "feeder_id": "feeder",
            "substation_id": "substation",
            "outage_id": "outage",
            "work_order_id": "work_order",
            "complaint_id": "complaint",
        }.get(id_key_for_tool or "")

        if id_key_for_tool:
            bound_val = explicit_ids.get("customer_id" if id_key_for_tool == "query" else id_key_for_tool)
            if not bound_val and id_key_for_tool == "query" and explicit_ids.get("service_connection_id"):
                bound_val = explicit_ids["service_connection_id"]
            if not bound_val and id_key_for_tool == "transformer_id" and ctx_tx_id and (
                frame.entity.reference_kind in ("context_selected", "recent_turn_entity")
                or any(k in q_low for k in ("its ", "this ", "that ", "same "))
            ):
                bound_val = ctx_tx_id
            if not bound_val and pnum and pt and (not expected_pt or pt == expected_pt):
                _cands_pt = normalize_identifier_candidate(pt, pnum).get("exact_candidates") or []
                bound_val = _cands_pt[0] if _cands_pt else pnum
            if not bound_val and ent_id and (
                not expected_pt
                or not frame.entity.entity_type
                or frame.entity.entity_type == expected_pt
            ):
                bound_val = ent_id
            if bound_val:
                args[id_key_for_tool] = str(bound_val).strip()

        all_raw_divs = _extract_all_divisions_raw(user_query)
        div_from_q = _extract_division(user_query)
        raw_div_norm = _CANONICAL_DIVISIONS.get(str(frame.constraints.division).strip().upper()) if frame.constraints.division else None
        if len(all_raw_divs) >= 2 and div_from_q is None:
            args.pop("division", None)
        elif div_from_q:
            args["division"] = div_from_q
        elif raw_div_norm:
            args["division"] = raw_div_norm
        loc_val = frame.constraints.locality or (locs[0] if locs else None)
        if loc_val:
            if primary_tool in ("search_assets_by_geographic_area", "count_utility_entities", "get_outage_affected_transformers"):
                args["area_name"] = loc_val
            elif primary_tool in ("search_consumer_directory", "get_work_order_details", "get_complaint_details"):
                args["locality"] = loc_val
        extracted_sf = _extract_status_filter_with_exclusions(q_low, args.get("status_filter") or frame.constraints.status_filter)
        if extracted_sf and primary_tool in (
            "get_outage_breakdown", "get_outage_affected_transformers", "count_utility_entities",
            "search_assets_by_geographic_area", "get_work_order_details", "get_complaint_details",
        ):
            if primary_tool in ("get_outage_breakdown", "get_outage_affected_transformers"):
                sf_out = {"ACTIVE": "ACTIVE", "OPEN": "ACTIVE", "RESTORED": "RESTORED", "RESOLVED": "RESTORED"}.get(extracted_sf)
                if sf_out:
                    args["status_filter"] = sf_out
                else:
                    args.pop("status_filter", None)
            else:
                args["status_filter"] = extracted_sf
        elif primary_tool in ("get_outage_breakdown", "get_outage_affected_transformers"):
            args.pop("status_filter", None)
        if primary_tool == "get_outage_breakdown":
            args.pop("area_name", None)
            args.pop("locality", None)
        if frame.constraints.priority and primary_tool == "get_work_order_details":
            args["priority"] = frame.constraints.priority
        if frame.constraints.policy_decision and primary_tool == "get_audit_analytics":
            args["policy_decision"] = frame.constraints.policy_decision
        if frame.constraints.overall_status and primary_tool == "get_audit_analytics":
            args["overall_status"] = frame.constraints.overall_status
        if frame.constraints.user_role and primary_tool == "get_audit_analytics":
            args["user_role"] = frame.constraints.user_role
        if frame.constraints.failure_subtype == "planner_failure" and primary_tool == "get_audit_analytics":
            args["failure_stage"] = "planner"
        if frame.constraints.time_hint and primary_tool == "get_audit_analytics":
            args["time_hint"] = frame.constraints.time_hint
        if frame.constraints.schema_name and primary_tool == "get_system_provenance":
            args["schema_name"] = frame.constraints.schema_name
        if primary_tool == "count_utility_entities" and "entity_type" not in args:
            et_map = {
                "pole": "pole", "transformer": "transformer", "feeder": "feeder",
                "substation": "substation", "consumer": "consumer", "outage": "outage",
            }
            if any(w in q_low for w in ("pending", "waiting", "pole allocation", "unallocated")):
                args["entity_type"] = "consumer"
                args["status_filter"] = "PENDING_POLE_ALLOCATION"
            elif frame.entity.entity_type in et_map:
                args["entity_type"] = et_map[frame.entity.entity_type]
            else:
                args["entity_type"] = "outage" if "outage" in q_low else "transformer"
        if primary_tool == "search_consumer_directory":
            resolved_sup_std = extract_consumer_supply_filter(
                user_query,
                raw_supply_status=frame.constraints.supply_status,
                raw_status_filter=frame.constraints.status_filter,
                negations=frame.constraints.negations,
            )
            if resolved_sup_std:
                args["supply_status"] = resolved_sup_std
            if frame.constraints.connection_status in ("CONNECTED", "PENDING_POLE_ALLOCATION", "DISCONNECTED_DEFAULT"):
                args["connection_status"] = frame.constraints.connection_status
            if pt == "consumer" and pnum:
                args["query"] = pnum

        is_compound_request = bool(
            frame.secondary_acts
            or len(frame.secondary_objectives) >= 2
            or len(locs) >= 2
            or any(k in q_low for k in (" vs ", " versus ", "compare "))
            or (" and " in q_low and primary_tool not in ("get_dashboard_kpis", "count_utility_entities", "get_outage_breakdown"))
        )
        filtered_sec_steps: List[Dict[str, Any]] = []
        if is_compound_request:
            for sec_t in tools[1:MAX_TOOL_CALLS_PER_TURN]:
                if sec_t == primary_tool and sec_t != "count_utility_entities":
                    continue
                if sec_t == "get_complaint_details" and not any(k in q_low for k in ("complaint", "docket", "cmp-")):
                    continue
                if sec_t == "get_dashboard_kpis" and not any(k in q_low for k in ("kpi", "dashboard", "saidi", "saifi", "caidi", "conflict")):
                    continue
                if sec_t == "get_work_order_details" and not any(k in q_low for k in ("work order", "ticket", "wo-")):
                    continue
                sec_args = dict(args) if sec_t == primary_tool else {
                    k: v for k, v in args.items() if k in _OLLAMA_TOOL_ALLOWED_ARGS.get(sec_t, ())
                }
                if sec_t == "count_utility_entities" and "entity_type" not in sec_args:
                    sec_args["entity_type"] = args.get("entity_type") or ("outage" if "outage" in q_low else "transformer")
                filtered_sec_steps.append({"tool_name": sec_t, "arguments": sec_args})

        parsed_std: Dict[str, Any] = {
            "decision": "call_tool",
            "tool_name": primary_tool,
            "arguments": args,
            "secondary_steps": filtered_sec_steps,
            "locality_mentioned": frame.locality_mentioned,
        }
        plan = self._finalize_structured_plan(parsed_std, user_query, user_context, raw_content, allow_legacy_guards=False)
        attr_intent_std = match_attribute_intent(
            user_query,
            entity_type=frame.entity.entity_type if frame.entity.entity_type != "unknown" else None,
        )
        plan.semantic_meta = {
            **(plan.semantic_meta or {}),
            "communicative_act": frame.communicative_act,
            "primary_objective": frame.primary_objective,
            "question_focus": frame.question_focus,
            "do_not_navigate": frame.constraints.do_not_navigate,
            "exclude_aggregates": frame.constraints.aggregation_excluded,
            "requires_specific_records": frame.constraints.requires_specific_records,
            "require_detail_open": frame.constraints.requires_detail_open,
            "interpretation_source": frame.interpretation_source,
            "attribute_intent": attr_intent_std,
            "semantic_frame": frame.model_dump(),
        }
        return plan

    async def plan_intent(
        self,
        user_query: str,
        available_tools: List[Dict[str, Any]],
        user_context: Dict[str, Any],
    ) -> ProposedToolCall:
        frame, legacy_parsed, raw_content = await interpret_with_ollama(
            base_url=self.base_url,
            model=self.model,
            timeout=self.timeout,
            num_ctx=self.num_ctx,
            think=self.think,
            user_query=user_query,
            user_context=user_context,
            available_tools=available_tools,
        )
        if legacy_parsed is not None:
            nav_hit = resolve_navigation_request(user_query, user_context)
            if nav_hit is not None:
                if not nav_hit.get("remainder_query"):
                    return self._attach_frame_meta(
                        ProposedToolCall(
                            tool_name=None,
                            arguments={},
                            navigation_target=nav_hit,
                            raw_llm_response=str(nav_hit.get("message") or ""),
                        ),
                        frame,
                    )
                nav_ctx = {**user_context, "active_tab": nav_hit.get("target_tab") or user_context.get("active_tab")}
                rem_plan = self._finalize_structured_plan(legacy_parsed, str(nav_hit["remainder_query"]), nav_ctx, raw_content)
                rem_plan.navigation_target = rem_plan.navigation_target or nav_hit
                return self._attach_frame_meta(rem_plan, frame)
            return self._attach_frame_meta(
                self._finalize_structured_plan(legacy_parsed, user_query, user_context, raw_content),
                frame,
            )
        assert frame is not None
        return self._finalize_from_semantic_frame(frame, user_query, user_context, available_tools)

    async def synthesize_response(
        self,
        user_query: str,
        tool_name: str,
        tool_result: Dict[str, Any],
        user_context: Dict[str, Any],
        semantic_meta: Optional[Dict[str, Any]] = None,
    ) -> GroundedResponse:
        # Grounded semantic composition + template synthesis over verified PostgreSQL evidence
        mock = MockLLMService()
        return await mock.synthesize_response(
            user_query,
            tool_name,
            tool_result,
            user_context,
            semantic_meta=semantic_meta,
        )


# -----------------------------------------------------------------------------
# 3. Mistral Small 4 LLM Service (mistral-small-2603)
# -----------------------------------------------------------------------------

class MistralLLMService(BaseLLMService):
    """Adapter for hosted Mistral API (mistral-small-2603)."""

    def __init__(self, api_key: str = settings.MISTRAL_API_KEY, model: str = settings.MISTRAL_MODEL):
        self.api_key = api_key
        self.model = model

    async def plan_intent(
        self,
        user_query: str,
        available_tools: List[Dict[str, Any]],
        user_context: Dict[str, Any],
    ) -> ProposedToolCall:
        if not self.api_key:
            raise LLMProviderError("MISTRAL_API_KEY is not configured in environment.")

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "You are a utility operations assistant. Propose a single tool call."},
                {"role": "user", "content": user_query},
            ],
            "tools": available_tools,
            "tool_choice": "auto",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post("https://api.mistral.ai/v1/chat/completions", headers=headers, json=payload)
                if res.status_code != 200:
                    raise LLMProviderError(f"Mistral API returned error HTTP {res.status_code}: {res.text}")
                data = res.json()
                choice = data["choices"][0]["message"]
                tool_calls = choice.get("tool_calls", [])
                if tool_calls:
                    tc = tool_calls[0]
                    fn = tc.get("function", {})
                    raw_args = fn.get("arguments", "{}")
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    return ProposedToolCall(
                        tool_name=fn.get("name"),
                        arguments=args,
                        raw_llm_response=json.dumps(data),
                    )
                return ProposedToolCall(
                    tool_name=None,
                    arguments={},
                    raw_llm_response=choice.get("content", "No tool proposed by Mistral model."),
                )
        except httpx.TimeoutException as e:
            raise LLMProviderError(f"Mistral API request timed out after 10s: {str(e)}")
        except Exception as e:
            if isinstance(e, LLMProviderError):
                raise
            raise LLMProviderError(f"Mistral API request failed: {str(e)}")

    async def synthesize_response(
        self,
        user_query: str,
        tool_name: str,
        tool_result: Dict[str, Any],
        user_context: Dict[str, Any],
        semantic_meta: Optional[Dict[str, Any]] = None,
    ) -> GroundedResponse:
        mock = MockLLMService()
        return await mock.synthesize_response(
            user_query, tool_name, tool_result, user_context, semantic_meta=semantic_meta
        )


# -----------------------------------------------------------------------------
# 4. Gemini LLM Service (Optional Cloud Provider: gemini-3.5-flash-lite)
# -----------------------------------------------------------------------------

class GeminiLLMService(BaseLLMService):
    """Adapter for hosted Google Gemini REST generateContent (gemini-3.5-flash-lite)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        thinking_level: Optional[str] = None,
        allow_ollama_fallback: Optional[bool] = None,
        ollama_base_url: Optional[str] = None,
    ):
        self.api_key = (api_key if api_key is not None else settings.GEMINI_API_KEY).strip()
        self.model = (model if model is not None else settings.GEMINI_MODEL).strip()
        self.timeout = float(timeout if timeout is not None else settings.GEMINI_TIMEOUT)
        self.max_retries = int(max_retries if max_retries is not None else settings.GEMINI_MAX_RETRIES)
        self.thinking_level = (thinking_level if thinking_level is not None else settings.GEMINI_THINKING_LEVEL).strip()
        self.allow_ollama_fallback = (
            bool(allow_ollama_fallback)
            if allow_ollama_fallback is not None
            else bool(getattr(settings, "GEMINI_OLLAMA_FALLBACK", False))
        )
        self.ollama_base_url = (
            ollama_base_url if ollama_base_url is not None else settings.OLLAMA_BASE_URL
        ).strip().rstrip("/")

    async def _is_ollama_reachable(self) -> bool:
        """Verify explicit Ollama endpoint is reachable before permitting opt-in fallback."""
        if not self.ollama_base_url:
            return False
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                res = await client.get(f"{self.ollama_base_url}/api/tags")
                return res.status_code == 200
        except Exception:
            return False

    async def plan_intent(
        self,
        user_query: str,
        available_tools: List[Dict[str, Any]],
        user_context: Dict[str, Any],
    ) -> ProposedToolCall:
        if not self.api_key:
            raise LLMProviderError("GEMINI_API_KEY is not configured in environment.")

        from backend.app.gateway.semantic_engine import interpret_with_gemini

        try:
            frame, _raw_content = await interpret_with_gemini(
                api_key=self.api_key,
                model=self.model,
                timeout=self.timeout,
                max_retries=self.max_retries,
                thinking_level=self.thinking_level,
                user_query=user_query,
                user_context=user_context,
                available_tools=available_tools,
            )
        except LLMProviderError:
            if self.allow_ollama_fallback and await self._is_ollama_reachable():
                return await OllamaLLMService(base_url=self.ollama_base_url).plan_intent(
                    user_query=user_query,
                    available_tools=available_tools,
                    user_context=user_context,
                )
            raise

        return OllamaLLMService()._finalize_from_semantic_frame(
            frame=frame,
            user_query=user_query,
            user_context=user_context,
            available_tools=available_tools,
        )

    async def synthesize_response(
        self,
        user_query: str,
        tool_name: str,
        tool_result: Dict[str, Any],
        user_context: Dict[str, Any],
        semantic_meta: Optional[Dict[str, Any]] = None,
    ) -> GroundedResponse:
        mock = MockLLMService()
        return await mock.synthesize_response(
            user_query, tool_name, tool_result, user_context, semantic_meta=semantic_meta
        )


# -----------------------------------------------------------------------------
# Provider Factory
# -----------------------------------------------------------------------------

def get_llm_service() -> BaseLLMService:
    """Factory resolving LLM provider instance from environment configuration.
    
    Strictly validates provider name. Invalid provider names raise ValueError immediately.
    """
    provider = settings.APP_LLM_PROVIDER.lower().strip()
    if provider == "mock":
        return MockLLMService()
    elif provider == "ollama":
        return OllamaLLMService()
    elif provider == "mistral":
        return MistralLLMService()
    elif provider == "gemini":
        return GeminiLLMService()
    else:
        raise ValueError(
            f"Invalid LLM provider configured: '{settings.APP_LLM_PROVIDER}'. "
            f"Permitted providers are: 'mock', 'ollama', 'mistral', 'gemini'."
        )
