"""LLM Gateway Control Plane Router.

Enforces:
1. Token Verification & User Context extraction via shared core auth dependency.
2. Tool intent resolution via pluggable LLM service with explicit provider verification.
3. Deterministic Policy Engine evaluation (tool allowlist, schema extra="forbid", RBAC, division scope).
4. Approved tool dispatch via parameterized repositories under gateway_app_role.
5. Evidence assembly & grounded response synthesis.
6. Append-only parent & child audit logging to audit schema with failure-path durability.
"""

from datetime import datetime, timezone
import inspect
import logging
import re
import time
from typing import Any, Dict, List, Literal, Optional
import uuid
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

logger = logging.getLogger(__name__)


def _sanitize_client_error(exc: Exception, fallback: str) -> str:
    """Ensure SQL statements, parameters, stack traces, and credentials never reach API clients."""
    msg = str(exc or "").strip()
    if not msg:
        return fallback
    unsafe_pattern = re.compile(
        r"\[SQL:|\[parameters:|SELECT\s+|INSERT\s+INTO|UPDATE\s+|DELETE\s+FROM|postgresql|psycopg|asyncpg|sqlalchemy|traceback|file\s+\"|password|secret",
        re.IGNORECASE,
    )
    if unsafe_pattern.search(msg):
        return fallback
    return msg[:220]


async def _invoke_llm_synthesis(fn: Any, **kwargs: Any) -> Any:
    """Call an LLM synthesis method while remaining compatible with legacy test doubles."""
    sig = inspect.signature(fn)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        return await fn(**kwargs)
    filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}
    return await fn(**filtered)
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.core.auth import AuthenticatedUser, get_current_user, sanitize_audit_query
from backend.app.database import get_async_session
from backend.app.gateway.llm_service import (
    get_llm_service,
    ProposedToolCall,
    ProposedToolStep,
    GroundedResponse,
    LLMProviderError,
    MAX_TOOL_CALLS_PER_TURN,
)
from backend.app.gateway.concept_glossary import resolve_utility_concept_question
from backend.app.gateway.domain_catalog import normalize_identifier_candidate
from backend.app.gateway.entity_resolver import AmbiguousEntityError
from backend.app.gateway.policy_engine import policy_engine
from backend.app.gateway.tool_registry import tool_registry
from backend.app.gateway.workspace_explainer import (
    build_workspace_explanation,
    is_page_explanation_query,
    resolve_navigation_request,
    sanitize_workspace_snapshot,
)
from backend.app.repositories.audit_repository import AuditRepository
from backend.app.repositories.network_repository import DivisionAccessDeniedError, EntityNotFoundError

router = APIRouter(prefix="/api/v1/gateway", tags=["LLM Gateway"])

# Backwards compatibility alias
get_current_gateway_user = get_current_user


# -----------------------------------------------------------------------------
# Exchange Models
# -----------------------------------------------------------------------------

class GatewayQueryRequest(BaseModel):
    query: str = Field(..., description="Natural language query from user")
    session_id: Optional[str] = Field(None, description="Optional client session identifier")
    workspace_context: Optional[Dict[str, Any]] = Field(None, description="Optional client workspace context (selected_asset_id, locality, etc.)")


class WorkspaceAction(BaseModel):
    """Typed UI synchronization directive validated by backend gateway and executed via authorized frontend services."""
    profile: Optional[str] = None
    action_type: Literal[
        "APPLY_FILTERS",
        "SEARCH_ENTITY",
        "SELECT_ENTITY",
        "OPEN_DETAILS",
        "SELECT_TABLE_ROW",
        "SYNC_TABLE_RESULTS",
        "SYNC_DASHBOARD_METRICS",
        "SYNC_CHART_DATA",
        "SYNC_GIS_VIEW",
        "HIGHLIGHT_ASSETS",
        "SYNC_TOPOLOGY_VIEW",
        "SYNC_AUDIT_FILTERS",
        "SYNC_PERMISSION_VIEW",
        "SYNC_PROVENANCE_VIEW",
        "REFRESH_WORKSPACE",
        "CLEAR_RELEVANT_FILTERS",
        "NAVIGATE_TO_FEATURE",
        "NONE",
    ] = "NONE"
    target_tab: Optional[str] = None
    feature_id: Optional[str] = None
    destination_label: Optional[str] = None
    entity_type: Optional[str] = None
    entity_ids: List[str] = Field(default_factory=list)
    selected_id: Optional[str] = None
    filters: Dict[str, Any] = Field(default_factory=dict)
    division_scope: Optional[str] = None
    locality_scope: Optional[str] = None
    result_payload: Optional[Dict[str, Any]] = None
    follow_up_actions: List[Dict[str, Any]] = Field(default_factory=list)
    outcome_expectation: Literal[
        "APPLY",
        "NOT_REQUIRED",
        "CLARIFICATION_REQUIRED",
        "DENIED",
        "FAILED",
    ] = "NOT_REQUIRED"
    authorization_decision: Optional[Literal["PERMIT", "DENY"]] = None
    execution_status: Optional[str] = None
    reason: Optional[str] = None


class GatewayQueryResponse(BaseModel):
    request_id: str
    user_query: str
    resolved_intent: Optional[str]
    policy_decision: str  # "PERMIT" or "DENY"
    explanation: str
    evidence: Optional[Dict[str, Any]] = None
    execution_time_ms: int
    trace_id: Optional[str] = None

    # Enhanced structured response contract (Priority 1)
    summary: Optional[str] = None
    operational_status: Optional[str] = None
    indicators: Optional[Dict[str, Any]] = None
    alerts: Optional[List[Dict[str, Any]]] = None
    network_context: Optional[Dict[str, Any]] = None
    provenance: Optional[Dict[str, Any]] = None
    execution_trace: Optional[Dict[str, Any]] = None
    visualization: Optional[Dict[str, Any]] = None
    workspace_action: Optional[WorkspaceAction] = None
    tools_used: Optional[List[str]] = None
    tool_traces: Optional[List[Dict[str, Any]]] = None


def _build_multi_step_visualization(
    evidence_dict: Dict[str, Any],
    user: AuthenticatedUser,
) -> Optional[Dict[str, Any]]:
    """Build combined visualization (e.g. comparison chart or asset highlights) for multi-step plans."""
    steps = evidence_dict.get("steps") or []
    if not isinstance(steps, list) or not steps:
        return None

    # 1. Multi-area / multi-step count comparison chart
    count_labels: List[str] = []
    count_values: List[int] = []
    for st in steps:
        if not isinstance(st, dict) or st.get("tool_name") != "count_utility_entities":
            continue
        st_data = (st.get("result") or {}).get("data") or {}
        if isinstance(st_data, dict) and "count" in st_data:
            label = (
                st_data.get("area_name")
                or st_data.get("division")
                or st_data.get("entity_type")
                or f"Step {st.get('step_index', '')}"
            )
            count_labels.append(str(label))
            count_values.append(int(st_data.get("count") or 0))
    if len(count_labels) >= 2:
        return {
            "action": "SHOW_COMPARISON_CHART",
            "chart_data": {
                "type": "bar",
                "title": "Utility Asset Count Comparison",
                "labels": count_labels,
                "series": count_values,
            },
        }

    if user.user_role == "customer_service":
        return None

    # 2. Aggregate map highlights from GIS/outage/WO steps
    # Prioritize outage/affected-asset highlight steps over generic area inventory scans
    sub_entries: List[tuple] = []
    agg_status_filter: Optional[str] = None
    for st in steps:
        if not isinstance(st, dict):
            continue
        t_name = st.get("tool_name")
        res = st.get("result") or {}
        st_data = res.get("data") if isinstance(res, dict) else {}
        if isinstance(st_data, dict) and st_data.get("status_filter") and not agg_status_filter:
            agg_status_filter = str(st_data["status_filter"]).strip().upper()
        sub_viz = _build_single_tool_visualization(t_name, res, user)
        if not sub_viz:
            continue
        if sub_viz.get("status_filter") and not agg_status_filter:
            agg_status_filter = str(sub_viz["status_filter"]).strip().upper()
        sub_entries.append((t_name, sub_viz))

    has_affected_hl = any(sv.get("action") == "HIGHLIGHT_AFFECTED_ASSETS" for _, sv in sub_entries)
    combined_asset_ids: List[str] = []
    combined_styling: Dict[str, str] = {}
    area_name: Optional[str] = None
    action: Optional[str] = "HIGHLIGHT_AFFECTED_ASSETS" if has_affected_hl else None
    for _, sub_viz in sub_entries:
        if not area_name and sub_viz.get("area_name"):
            area_name = sub_viz["area_name"]
        if has_affected_hl and sub_viz.get("action") != "HIGHLIGHT_AFFECTED_ASSETS":
            # Never pollute outage-filtered highlights with healthy area inventory assets
            continue
        if not action:
            action = sub_viz.get("action")
        for aid in sub_viz.get("asset_ids") or []:
            if aid not in combined_asset_ids:
                combined_asset_ids.append(aid)
        for k, v in (sub_viz.get("status_styling") or {}).items():
            combined_styling[k] = v

    if combined_asset_ids or area_name:
        viz: Dict[str, Any] = {
            "action": action or "HIGHLIGHT_ASSETS",
            "asset_ids": combined_asset_ids,
            "status_styling": combined_styling,
            "status_map": combined_styling,
        }
        if area_name:
            viz["area_name"] = area_name
        if agg_status_filter:
            viz["status_filter"] = agg_status_filter
        return viz
    return None


def _build_single_tool_visualization(
    tool_name: Optional[str],
    evidence_dict: Optional[Dict[str, Any]],
    user: AuthenticatedUser,
) -> Optional[Dict[str, Any]]:
    """Compute visualization action contract for a single tool execution."""
    if not evidence_dict or not isinstance(evidence_dict, dict):
        return None
    d = evidence_dict.get("data", {})
    if tool_name == "get_outage_breakdown":
        chart = d.get("chart_data") if isinstance(d, dict) else None
        highlight_status = d.get("highlight_status") if isinstance(d, dict) else None
        if highlight_status == "RESTORED":
            target_tids = d.get("restored_transformer_ids", []) if isinstance(d, dict) else []
            marker_style = "RESTORED"
        else:
            target_tids = d.get("active_transformer_ids", []) if isinstance(d, dict) else []
            marker_style = "OUTAGE_ACTIVE"
        if user.user_role == "customer_service" or not target_tids:
            return {
                "action": "SHOW_COMPARISON_CHART",
                "chart_data": chart,
                "breakdown": d.get("breakdown") if isinstance(d, dict) else None,
                **({"status_filter": d["status_filter"]} if isinstance(d, dict) and d.get("status_filter") else {}),
            }
        styling = {tid: marker_style for tid in target_tids}
        visualization: Dict[str, Any] = {
            "action": "HIGHLIGHT_AFFECTED_ASSETS",
            "chart_data": chart,
            "breakdown": d.get("breakdown") if isinstance(d, dict) else None,
            "asset_ids": target_tids,
            "status_styling": styling,
            "status_map": styling,
            **({"status_filter": d["status_filter"]} if isinstance(d, dict) and d.get("status_filter") else {}),
        }
        if isinstance(d, dict):
            if d.get("affected_area_name"):
                visualization["area_name"] = d["affected_area_name"]
            if d.get("affected_area_names"):
                visualization["affected_area_names"] = d["affected_area_names"]
        return visualization
    if tool_name == "get_outage_affected_transformers":
        if user.user_role == "customer_service":
            return None
        target_tids = d.get("affected_transformer_ids", []) if isinstance(d, dict) else []
        st_filter = str(d.get("status_filter") or "ACTIVE").upper() if isinstance(d, dict) else "ACTIVE"
        marker_style = "RESTORED" if st_filter == "RESTORED" else "OUTAGE_ACTIVE"
        req_area = (d.get("affected_area_name") or d.get("area_name")) if isinstance(d, dict) else None
        if target_tids:
            styling = {tid: marker_style for tid in target_tids}
            visualization: Dict[str, Any] = {
                "action": "HIGHLIGHT_AFFECTED_ASSETS",
                "asset_ids": target_tids,
                "status_styling": styling,
                "status_map": styling,
                "status_filter": st_filter,
            }
            if req_area:
                visualization["area_name"] = req_area
            if isinstance(d, dict) and d.get("affected_area_names"):
                visualization["affected_area_names"] = d["affected_area_names"]
            return visualization
        if req_area:
            return {
                "action": "FOCUS_LOCALITY",
                "area_name": req_area,
                "status_filter": st_filter,
            }
        return None
    if tool_name == "get_poles_by_transformer":
        feat_list = (d.get("features") if isinstance(d, dict) else None) or evidence_dict.get("features", [])
        pole_ids = [f.get("id") for f in feat_list if isinstance(f, dict) and f.get("id")]
        status_styling = {pid: "HIGHLIGHT_CYAN" for pid in pole_ids}
        return {
            "action": "HIGHLIGHT_ASSETS",
            "asset_type": "pole",
            "asset_ids": pole_ids,
            "status_styling": status_styling,
            "status_map": status_styling,
        }
    if tool_name == "search_assets_by_geographic_area":
        meta = d.get("metadata") if isinstance(d, dict) else {}
        feat_list = (d.get("features") if isinstance(d, dict) else None) or evidence_dict.get("features", [])
        req_area = (
            (meta.get("area_name") if isinstance(meta, dict) else None)
            or (d.get("area_name") if isinstance(d, dict) else None)
            or evidence_dict.get("area_name")
        )
        if not req_area:
            for f in feat_list:
                if isinstance(f, dict) and f.get("properties", {}).get("asset_type") == "area_boundary":
                    req_area = f.get("properties", {}).get("area_name")
                    if req_area:
                        break
        asset_feats = [
            f for f in feat_list
            if isinstance(f, dict) and f.get("properties", {}).get("asset_type") != "area_boundary"
        ]
        asset_ids = [f.get("id") for f in asset_feats if f.get("id")]
        req_atype = meta.get("asset_type_requested") if isinstance(meta, dict) else None
        feat_types = {str(f.get("properties", {}).get("asset_type") or "") for f in asset_feats}
        feat_types.discard("")
        if req_atype in ("pole", "transformer", "substation"):
            viz_asset_type = req_atype
        elif len(feat_types) == 1:
            viz_asset_type = next(iter(feat_types))
        else:
            viz_asset_type = "all"
        viz_payload: Dict[str, Any] = {
            "action": "FOCUS_LOCALITY",
            "area_name": req_area,
            "asset_type": viz_asset_type,
            "asset_ids": asset_ids,
        }
        if viz_asset_type == "pole" and asset_ids:
            pole_style = {pid: "HIGHLIGHT_CYAN" for pid in asset_ids}
            viz_payload["status_styling"] = pole_style
            viz_payload["status_map"] = pole_style
        return viz_payload
    if tool_name in ("get_consumer_outage_status", "get_outage_details"):
        if isinstance(d, dict):
            outage_obj = d.get("outage") if isinstance(d.get("outage"), dict) else {}
            raw_status = d.get("status") or outage_obj.get("status")
            has_active = d.get("has_active_outage") or (raw_status in ("ACTIVE", "PARTIALLY_RESTORED"))
            is_restored = raw_status in ("RESTORED", "RESOLVED")
            conflicts = d.get("detected_conflicts") or []
            affected_ids = []
            styling = {}
            default_style = "CONFLICT_AMBER" if conflicts else ("RESTORED" if is_restored else ("OUTAGE_ACTIVE" if has_active else "IN_SERVICE"))
            for key in ("affected_transformer_id", "affected_transformer_code", "affected_feeder_id"):
                if d.get(key):
                    val = d[key]
                    affected_ids.append(val)
                    styling[val] = default_style
            net_path = d.get("network_path")
            if isinstance(net_path, dict) and net_path.get("transformer_id"):
                tid = net_path["transformer_id"]
                affected_ids.append(tid)
                styling[tid] = default_style
            if affected_ids:
                return {
                    "action": "HIGHLIGHT_AFFECTED_ASSETS" if (has_active or conflicts or is_restored) else "HIGHLIGHT_ASSETS",
                    "asset_ids": list(set(affected_ids)),
                    "status_styling": styling,
                    "status_map": styling,
                }
    if tool_name == "get_work_order_details" and user.user_role != "customer_service":
        if isinstance(d, dict):
            wos = d.get("work_orders") if isinstance(d.get("work_orders"), list) else ([d] if d.get("work_order_id") else [])
            affected_ids: List[str] = []
            styling: Dict[str, str] = {}
            for wo in wos:
                if not isinstance(wo, dict):
                    continue
                tid = wo.get("affected_transformer_id") or d.get("transformer_id")
                if tid:
                    status_val = str(wo.get("status") or "").upper()
                    style = "OUTAGE_ACTIVE" if status_val in ("ASSIGNED", "ON_SITE", "EN_ROUTE", "CREATED") else "IN_SERVICE"
                    if tid not in affected_ids:
                        affected_ids.append(tid)
                    styling[tid] = style
            if d.get("transformer_id") and d["transformer_id"] not in affected_ids:
                tid = d["transformer_id"]
                affected_ids.append(tid)
                styling[tid] = "IN_SERVICE"
            if affected_ids:
                return {
                    "action": "HIGHLIGHT_AFFECTED_ASSETS",
                    "asset_ids": affected_ids,
                    "status_styling": styling,
                    "status_map": styling,
                }
    if tool_name in ("get_consumer_upstream_hierarchy", "get_transformer_hierarchy"):
        if isinstance(d, dict):
            net_path = d.get("network_path") or d
            path_ids = []
            styling = {}
            if isinstance(net_path, dict):
                for k in ("substation_id", "feeder_id", "transformer_id", "pole_id"):
                    if net_path.get(k):
                        path_ids.append(net_path[k])
                        styling[net_path[k]] = "IN_SERVICE"
            if path_ids:
                return {
                    "action": "SHOW_TOPOLOGY_PATH",
                    "asset_ids": path_ids,
                    "status_styling": styling,
                }
    if tool_name == "count_utility_entities":
        req_area = (d.get("area_name") if isinstance(d, dict) else None) or evidence_dict.get("area_name")
        st_flt = str(d.get("status_filter")).strip().upper() if isinstance(d, dict) and d.get("status_filter") else None
        aff_tids = (d.get("affected_transformer_ids") if isinstance(d, dict) else None) or []
        if user.user_role != "customer_service":
            if aff_tids:
                marker_style = "RESTORED" if st_flt == "RESTORED" else "OUTAGE_ACTIVE"
                styling = {tid: marker_style for tid in aff_tids}
                return {
                    "action": "HIGHLIGHT_AFFECTED_ASSETS",
                    "area_name": req_area,
                    "asset_ids": list(aff_tids),
                    "status_styling": styling,
                    "status_map": styling,
                    **({"status_filter": st_flt} if st_flt else {}),
                }
            if req_area:
                return {
                    "action": "FOCUS_LOCALITY",
                    "area_name": req_area,
                    **({"status_filter": st_flt} if st_flt else {}),
                }
    if tool_name in ("get_substation_downstream_tree", "get_feeder_downstream_tree"):
        if isinstance(d, dict):
            sub = d.get("substation") or {}
            fdr = d.get("feeder") or {}
            primary_id = sub.get("substation_id") or fdr.get("feeder_id")
            if primary_id:
                return {
                    "action": "SHOW_TOPOLOGY_PATH",
                    "asset_ids": [primary_id],
                    "status_styling": {primary_id: "IN_SERVICE"},
                }
    return None


def _build_workspace_action(
    tool_name: Optional[str],
    evidence_dict: Optional[Dict[str, Any]],
    policy_decision: str,
    explanation: str,
    user: AuthenticatedUser,
    visualization: Optional[Dict[str, Any]],
    user_context: Optional[Dict[str, Any]] = None,
    user_query: str = "",
    navigation_target: Optional[Dict[str, Any]] = None,
    semantic_meta: Optional[Dict[str, Any]] = None,
) -> WorkspaceAction:
    """Derive a validated, typed WorkspaceAction directive aligned with caller RBAC and active view."""
    q_low = (user_query or "").lower()
    sem = semantic_meta or {}
    do_not_navigate = bool(sem.get("do_not_navigate"))
    require_detail_open = bool(sem.get("require_detail_open"))
    if policy_decision == "DENY":
        return WorkspaceAction(
            profile=user.user_role,
            action_type="NONE",
            feature_id=(navigation_target or {}).get("feature_id"),
            destination_label=(navigation_target or {}).get("destination_label"),
            outcome_expectation="DENIED",
            authorization_decision="DENY",
            execution_status="DENIED",
            division_scope=user.division_scope,
            reason=explanation,
        )

    if sem.get("is_ambiguous_entity"):
        cand_ids = [
            str(c.get("canonical_id") or c.get("id") or "")
            for c in (sem.get("ambiguous_candidates") or [])
            if isinstance(c, dict) and (c.get("canonical_id") or c.get("id"))
        ]
        return WorkspaceAction(
            profile=user.user_role,
            action_type="NONE",
            entity_type=sem.get("ambiguous_entity_type"),
            entity_ids=cand_ids,
            outcome_expectation="CLARIFICATION_REQUIRED",
            authorization_decision="PERMIT",
            execution_status="CLARIFICATION_REQUIRED",
            division_scope=user.division_scope,
            reason=explanation,
        )

    if (explanation or "").lower().startswith("entity lookup failure:"):
        return WorkspaceAction(
            profile=user.user_role,
            action_type="NONE",
            outcome_expectation="FAILED",
            authorization_decision="PERMIT",
            execution_status="NOT_FOUND",
            division_scope=user.division_scope,
            reason=explanation,
        )

    if (explanation or "").lower().startswith("invalid query parameter:"):
        return WorkspaceAction(
            profile=user.user_role,
            action_type="NONE",
            outcome_expectation="FAILED",
            authorization_decision="PERMIT",
            execution_status="FAILED",
            division_scope=user.division_scope,
            reason=explanation,
        )

    def _wrap_navigation(base_action: WorkspaceAction) -> WorkspaceAction:
        if do_not_navigate:
            base_action = base_action.model_copy(update={"target_tab": None})
            return base_action
        if not navigation_target or navigation_target.get("status") not in ("MATCH", "ALREADY_ACTIVE"):
            return base_action
        dest_tab = navigation_target.get("target_tab")
        if not dest_tab:
            return base_action
        if base_action.action_type == "NAVIGATE_TO_FEATURE":
            return base_action
        follow_ups: List[Dict[str, Any]] = []
        if base_action.action_type != "NONE":
            sub_extras = list(base_action.follow_up_actions or [])
            sub_primary = base_action.model_copy(update={"follow_up_actions": [], "target_tab": dest_tab})
            follow_ups.append(sub_primary.model_dump())
            for extra in sub_extras:
                if isinstance(extra, dict) and not extra.get("target_tab"):
                    follow_ups.append({**extra, "target_tab": dest_tab})
                else:
                    follow_ups.append(extra)
        return WorkspaceAction(
            profile=user.user_role,
            action_type="NAVIGATE_TO_FEATURE",
            target_tab=dest_tab,
            feature_id=navigation_target.get("feature_id") or f"{user.user_role}.{dest_tab}",
            destination_label=navigation_target.get("destination_label"),
            division_scope=base_action.division_scope or user.division_scope,
            locality_scope=base_action.locality_scope,
            follow_up_actions=follow_ups,
            outcome_expectation="APPLY",
            authorization_decision="PERMIT",
            execution_status="PENDING_UI",
            reason=f"Navigate to {navigation_target.get('destination_label') or dest_tab} and execute synchronized operation.",
        )

    if not tool_name:
        if navigation_target:
            nav_status = navigation_target.get("status")
            dest_tab = navigation_target.get("target_tab")
            if nav_status == "ALREADY_ACTIVE":
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="NAVIGATE_TO_FEATURE",
                    target_tab=dest_tab,
                    feature_id=navigation_target.get("feature_id"),
                    destination_label=navigation_target.get("destination_label"),
                    outcome_expectation="NOT_REQUIRED",
                    authorization_decision="PERMIT",
                    execution_status="NOT_REQUIRED",
                    division_scope=user.division_scope,
                    reason=f"{navigation_target.get('destination_label') or dest_tab} is already open.",
                )
            if nav_status == "MATCH" and dest_tab:
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="NAVIGATE_TO_FEATURE",
                    target_tab=dest_tab,
                    feature_id=navigation_target.get("feature_id"),
                    destination_label=navigation_target.get("destination_label"),
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    division_scope=user.division_scope,
                    reason=f"Navigate to {navigation_target.get('destination_label') or dest_tab}.",
                )
            if nav_status == "CROSS_PROFILE":
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="NONE",
                    feature_id=navigation_target.get("feature_id"),
                    destination_label=navigation_target.get("destination_label"),
                    outcome_expectation="DENIED",
                    authorization_decision="DENY",
                    execution_status="DENIED",
                    division_scope=user.division_scope,
                    reason=explanation,
                )
            if nav_status == "AMBIGUOUS":
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="NONE",
                    outcome_expectation="CLARIFICATION_REQUIRED",
                    authorization_decision="PERMIT",
                    execution_status="CLARIFICATION_REQUIRED",
                    division_scope=user.division_scope,
                    reason=explanation,
                )
        if is_page_explanation_query(user_query, user_context):
            return WorkspaceAction(
                profile=user.user_role,
                action_type="NONE",
                outcome_expectation="NOT_REQUIRED",
                authorization_decision="PERMIT",
                execution_status="NOT_REQUIRED",
                division_scope=user.division_scope,
                reason="Explained active visible workspace without mutating state.",
            )
        ex_low = (explanation or "").lower()
        is_clarification = (
            bool(sem.get("needs_clarification"))
            or "?" in explanation
            or any(
                k in ex_low
                for k in (
                    "would you like",
                    "please specify",
                    "please provide",
                    "reply with",
                    "clarif",
                )
            )
        )
        return WorkspaceAction(
            profile=user.user_role,
            action_type="NONE",
            outcome_expectation="CLARIFICATION_REQUIRED" if is_clarification else "NOT_REQUIRED",
            authorization_decision="PERMIT",
            execution_status="CLARIFICATION_REQUIRED" if is_clarification else "NOT_REQUIRED",
            division_scope=user.division_scope,
            reason=(
                "Clarification requested before updating workspace state."
                if is_clarification
                else "Informational/policy response requires no workspace mutation."
            ),
        )

    ctx = user_context or {}
    active_tab = str(ctx.get("active_tab") or "").lower()
    d = (evidence_dict.get("data", {}) if isinstance(evidence_dict, dict) else {}) or {}
    if not isinstance(d, dict):
        d = {}

    is_clear_cmd = bool(re.search(r"\b(?:clear|reset|remove)\s+(?:all\s+|the\s+)?filters?\b", q_low))

    # Inspect steps when compound multi-step responses are present
    step_list = evidence_dict.get("steps") if isinstance(evidence_dict, dict) else None
    step_tools: List[tuple[str, Dict[str, Any]]] = []
    if isinstance(step_list, list):
        for st in step_list:
            if isinstance(st, dict) and st.get("tool_name"):
                res_d = (st.get("result") or {}).get("data") or {}
                if isinstance(res_d, dict):
                    step_tools.append((str(st["tool_name"]), res_d))
    if not step_tools:
        step_tools = [(tool_name, d)]

    has_dashboard_kpis = any(name == "get_dashboard_kpis" for name, _ in step_tools)
    chart_div_scope = (
        (d.get("division_scope") if isinstance(d, dict) else None)
        or user.division_scope
    )
    chart_status_flt = (
        (d.get("status_filter") if isinstance(d, dict) else None)
        or (visualization.get("status_filter") if isinstance(visualization, dict) else None)
        or sem.get("status_filter")
    )
    nav_dest_tab = (navigation_target or {}).get("target_tab")
    if (
        visualization
        and (
            visualization.get("action") in ("SHOW_COMPARISON_CHART", "SHOW_ASSET_DISTRIBUTION")
            or (nav_dest_tab == "dashboard" and visualization.get("chart_data"))
        )
        and user.user_role != "customer_service"
        and not has_dashboard_kpis
    ):
        chart_tab = "dashboard" if user.user_role in ("control_room", "auditor") else ("overview" if user.user_role in ("field_engineer", "executive") else None)
        chart_action = WorkspaceAction(
            profile=user.user_role,
            action_type="SYNC_DASHBOARD_METRICS" if nav_dest_tab == "dashboard" else "SYNC_CHART_DATA",
            target_tab=chart_tab,
            entity_type=visualization.get("asset_type") or "all",
            division_scope=chart_div_scope,
            locality_scope=visualization.get("area_name"),
            filters={
                "division": chart_div_scope or "ALL",
                "area_name": visualization.get("area_name"),
                "asset_type": visualization.get("asset_type"),
                "viz_action": visualization.get("action"),
                **({"status_filter": chart_status_flt} if chart_status_flt else {}),
            },
            result_payload={"visualization": visualization},
            outcome_expectation="APPLY",
            authorization_decision="PERMIT",
            execution_status="PENDING_UI",
            reason="Synchronize workspace comparison/distribution chart and status filter with query response.",
        )
        return _wrap_navigation(chart_action)

    has_upstream_hierarchy = any(name == "get_consumer_upstream_hierarchy" for name, _ in step_tools)
    asks_topo_or_supply = active_tab in ("topology", "supplypath") or any(
        w in q_low for w in ("supply path", "topology", "upstream", "hierarchy", "trace", "feeder", "substation")
    )

    for t_name, td in step_tools:
        if t_name == "search_consumer_directory":
            if is_clear_cmd:
                clear_tab = "lookup" if active_tab == "lookup" else ("connections" if user.user_role == "customer_service" else None)
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="CLEAR_RELEVANT_FILTERS",
                    target_tab=clear_tab,
                    entity_type="consumer",
                    division_scope=td.get("division_scope") or user.division_scope,
                    filters={"query": "", "locality": "ALL", "connection_status": "ALL", "supply_status": "ALL"},
                    selected_id=None,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason="Clear Consumer Directory / Lookup filters.",
                )
            item_ids = [
                str(c.get("customer_id"))
                for c in (td.get("items") or [])
                if isinstance(c, dict) and c.get("customer_id")
            ]
            selected_cid = td.get("selected_consumer_id")
            total_matching = int(td.get("total_matching") or 0)
            q_str = str(td.get("query") or "")
            if active_tab in ("topology", "supplypath") or (has_upstream_hierarchy and asks_topo_or_supply):
                if has_upstream_hierarchy:
                    continue
                topo_tab = "supplypath" if user.user_role == "customer_service" else "topology"
                if selected_cid:
                    return _wrap_navigation(WorkspaceAction(
                        profile=user.user_role,
                        action_type="SYNC_TOPOLOGY_VIEW",
                        target_tab=topo_tab,
                        entity_type="consumer",
                        entity_ids=[selected_cid],
                        selected_id=selected_cid,
                        division_scope=td.get("division_scope") or user.division_scope,
                        locality_scope=td.get("locality_filter"),
                        filters={"mode": "consumer", "query": selected_cid},
                        result_payload=td,
                        outcome_expectation="APPLY",
                        authorization_decision="PERMIT",
                        execution_status="PENDING_UI",
                        reason=f"Synchronize consumer topology explorer for {selected_cid}.",
                    ))
                if total_matching == 0:
                    return WorkspaceAction(
                        profile=user.user_role,
                        action_type="NONE",
                        target_tab=topo_tab,
                        entity_type="consumer",
                        entity_ids=[],
                        selected_id=None,
                        division_scope=td.get("division_scope") or user.division_scope,
                        filters={"mode": "consumer", "query": q_str, "total_matching": 0},
                        result_payload=td,
                        outcome_expectation="FAILED",
                        authorization_decision="PERMIT",
                        execution_status="FAILED",
                        reason=f"No matching consumer found for '{q_str or user_query}' within authorized scope.",
                    )
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="NONE",
                    target_tab=topo_tab,
                    entity_type="consumer",
                    entity_ids=item_ids,
                    selected_id=None,
                    division_scope=td.get("division_scope") or user.division_scope,
                    filters={"mode": "consumer", "query": q_str, "total_matching": total_matching},
                    result_payload=td,
                    outcome_expectation="CLARIFICATION_REQUIRED",
                    authorization_decision="PERMIT",
                    execution_status="CLARIFICATION_REQUIRED",
                    reason=f"Multiple matching consumers ({total_matching}) found for '{q_str}'; clarify before changing topology selection.",
                )
            has_filters = bool(td.get("locality_filter") or td.get("connection_status_filter") or td.get("supply_status_filter"))
            is_id_search = bool(q_str) and not has_filters
            target_tab = (
                "connections"
                if user.user_role == "customer_service" and (td.get("connection_status_filter") == "PENDING_POLE_ALLOCATION" or not selected_cid)
                else "lookup"
            )
            action_kind = "SEARCH_ENTITY" if is_id_search or selected_cid else "APPLY_FILTERS"
            return _wrap_navigation(WorkspaceAction(
                profile=user.user_role,
                action_type=action_kind,
                target_tab=target_tab if user.user_role == "customer_service" else None,
                entity_type="consumer",
                entity_ids=item_ids,
                selected_id=selected_cid,
                division_scope=td.get("division_scope") or user.division_scope,
                locality_scope=td.get("locality_filter"),
                filters={
                    "query": q_str,
                    "locality": td.get("locality_filter") or "ALL",
                    "connection_status": td.get("connection_status_filter") or "ALL",
                    "supply_status": td.get("supply_status_filter") or "ALL",
                    "total_matching": td.get("total_matching"),
                },
                result_payload={
                    "total_matching": td.get("total_matching"),
                    "candidates": td.get("candidates") or [],
                    "items": td.get("items") or [],
                },
                outcome_expectation="APPLY",
                authorization_decision="PERMIT",
                execution_status="PENDING_UI",
                reason="Synchronize Consumer Directory / Lookup filters and matching consumer selection.",
            ))

        if t_name == "get_consumer_outage_status":
            cust = td.get("customer") if isinstance(td.get("customer"), dict) else {}
            cid = cust.get("customer_id") or td.get("customer_id")
            if cid:
                is_cs_or_lookup = (user.user_role == "customer_service" or active_tab in ("lookup", "connections"))
                is_topo_or_cand = (
                    active_tab == "topology"
                    or bool(sem.get("chosen_alternative_id"))
                    or not (visualization and visualization.get("asset_ids"))
                )
                if is_cs_or_lookup or is_topo_or_cand:
                    return _wrap_navigation(WorkspaceAction(
                        profile=user.user_role,
                        action_type="OPEN_DETAILS" if active_tab != "connections" else "SELECT_ENTITY",
                        target_tab="lookup" if (user.user_role == "customer_service" and active_tab != "connections") else None,
                        entity_type="consumer",
                        entity_ids=[cid],
                        selected_id=cid,
                        division_scope=cust.get("division_id") or user.division_scope,
                        filters={"query": cid},
                        result_payload=td,
                        outcome_expectation="APPLY",
                        authorization_decision="PERMIT",
                        execution_status="PENDING_UI",
                        reason=f"Synchronize Consumer Lookup details for {cid}.",
                    ))

        if t_name == "get_consumer_upstream_hierarchy":
            cons = td.get("consumer") if isinstance(td.get("consumer"), dict) else {}
            cid = cons.get("customer_id") or td.get("customer_id")
            if cid and user.user_role == "customer_service":
                asks_topo = active_tab == "supplypath" or any(w in q_low for w in ("supply path", "topology", "feeder", "substation", "upstream", "trace"))
                if asks_topo:
                    return _wrap_navigation(WorkspaceAction(
                        profile=user.user_role,
                        action_type="SYNC_TOPOLOGY_VIEW",
                        target_tab="supplypath",
                        entity_type="consumer",
                        entity_ids=[cid],
                        selected_id=cid,
                        division_scope=cons.get("division_id") or user.division_scope,
                        filters={"mode": "consumer"},
                        result_payload=td,
                        outcome_expectation="APPLY",
                        authorization_decision="PERMIT",
                        execution_status="PENDING_UI",
                        reason=f"Synchronize Supply Path view for {cid}.",
                    ))
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="SELECT_ENTITY",
                    target_tab="lookup",
                    entity_type="consumer",
                    entity_ids=[cid],
                    selected_id=cid,
                    division_scope=cons.get("division_id") or user.division_scope,
                    filters={"query": cid},
                    result_payload=td,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason=f"Synchronize Consumer Lookup view for {cid}.",
                ))
            if cid and (active_tab == "topology" or any(w in q_low for w in ("topology", "supply path", "upstream tree", "upstream", "hierarchy", "trace", "details"))):
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="SYNC_TOPOLOGY_VIEW",
                    target_tab="topology",
                    entity_type="consumer",
                    entity_ids=[cid],
                    selected_id=cid,
                    division_scope=cons.get("division_id") or user.division_scope,
                    filters={"mode": "consumer", "query": cid},
                    result_payload=td,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason=f"Synchronize Network Topology Explorer for {cid}.",
                ))

        if t_name == "get_complaint_details" and user.user_role in ("customer_service", "control_room", "auditor"):
            if is_clear_cmd:
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="CLEAR_RELEVANT_FILTERS",
                    target_tab="complaints" if user.user_role == "customer_service" else None,
                    entity_type="complaint",
                    division_scope=user.division_scope,
                    filters={"status": "ALL", "locality": "ALL", "category": "ALL", "search": ""},
                    selected_id=None,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason="Clear Complaint History filters.",
                )
            cmp_obj = td.get("complaint") if isinstance(td.get("complaint"), dict) else {}
            cmp_id = cmp_obj.get("complaint_id")
            cmp_ids = [
                str(c.get("complaint_id"))
                for c in (td.get("complaints") or [])
                if isinstance(c, dict) and c.get("complaint_id")
            ]
            if cmp_id and not cmp_ids:
                cmp_ids = [cmp_id]
            return _wrap_navigation(WorkspaceAction(
                profile=user.user_role,
                action_type="SELECT_TABLE_ROW" if cmp_id else "SYNC_TABLE_RESULTS",
                target_tab="complaints" if user.user_role == "customer_service" else (active_tab if active_tab == "complaints" else None),
                entity_type="complaint",
                entity_ids=cmp_ids,
                selected_id=cmp_id,
                division_scope=td.get("division_scope") or user.division_scope,
                locality_scope=td.get("locality_filter"),
                filters={
                    "status": td.get("status_filter") or "ALL",
                    "locality": td.get("locality_filter") or "ALL",
                    "category": td.get("category_filter") or "ALL",
                    "search": td.get("search") or cmp_id or "",
                    "division": td.get("division_scope") or "ALL",
                },
                result_payload={
                    "total_count": td.get("total_count"),
                    "status_counts": td.get("status_counts"),
                    "category_counts": td.get("category_counts"),
                },
                outcome_expectation="APPLY",
                authorization_decision="PERMIT",
                execution_status="PENDING_UI",
                reason="Synchronize Complaint Dockets list, filters, and selected row.",
            ))

        if t_name == "lookup_session_permissions" and user.user_role in ("auditor", "control_room", "executive", "customer_service", "field_engineer"):
            if user.user_role == "auditor" or active_tab == "governance":
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="SYNC_PERMISSION_VIEW",
                    target_tab="governance" if user.user_role == "auditor" else (active_tab or None),
                    entity_type="permission",
                    division_scope=user.division_scope,
                    filters={"check_action": td.get("check_action") or "read"},
                    result_payload=td,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason="Synchronize Access Governance permission check panel.",
                ))

        if t_name == "get_audit_analytics" and user.user_role in ("auditor", "control_room"):
            if is_clear_cmd:
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="CLEAR_RELEVANT_FILTERS",
                    target_tab="audit_log" if user.user_role == "auditor" else "audit",
                    entity_type="audit_log",
                    division_scope=user.division_scope,
                    filters={"overall_status": "ALL", "policy_decision": "ALL", "user_role": "ALL", "search": ""},
                    selected_id=None,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason="Clear Audit Log filters.",
                ))
            audit_ovr = sem.get("audit_filter_override") if isinstance(sem.get("audit_filter_override"), dict) else {}
            req_rec = td.get("audit_record") if isinstance(td.get("audit_record"), dict) else {}
            fa = td.get("filters_applied") if isinstance(td.get("filters_applied"), dict) else {}
            status_flt = audit_ovr.get("overall_status") or fa.get("overall_status") or ("DENIED" if fa.get("policy_decision") == "DENY" else "ALL")
            pol_flt = audit_ovr.get("policy_decision") or fa.get("policy_decision") or "ALL"
            recent_ids = [
                str(r.get("request_id"))
                for r in (td.get("recent_entries") or td.get("logs") or [])
                if isinstance(r, dict) and r.get("request_id")
            ]
            if require_detail_open and not req_rec.get("request_id"):
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="SYNC_AUDIT_FILTERS",
                    target_tab="audit_log" if user.user_role == "auditor" else "audit",
                    entity_type="audit_log",
                    entity_ids=recent_ids,
                    selected_id=None,
                    division_scope=user.division_scope,
                    filters={
                        "overall_status": status_flt,
                        "policy_decision": pol_flt,
                        "user_role": fa.get("user_role") or "ALL",
                        "search": fa.get("search") or "",
                        "time_hint": fa.get("time_hint") or "",
                    },
                    result_payload={**td, "require_detail_open": True},
                    outcome_expectation="FAILED",
                    authorization_decision="PERMIT",
                    execution_status="FAILED",
                    reason="No matching audit record ID was resolved to open in the detail view.",
                )
            if td.get("clarification_needed") and td.get("candidates"):
                cand_ids = [str(c.get("request_id")) for c in (td.get("candidates") or []) if isinstance(c, dict) and c.get("request_id")]
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="SYNC_AUDIT_FILTERS",
                    target_tab="audit_log" if user.user_role == "auditor" else "audit",
                    entity_type="audit_log",
                    entity_ids=cand_ids,
                    selected_id=None,
                    division_scope=user.division_scope,
                    filters={
                        "overall_status": status_flt,
                        "policy_decision": fa.get("policy_decision") or "ALL",
                        "user_role": fa.get("user_role") or "ALL",
                        "search": fa.get("search") or "",
                        "time_hint": fa.get("time_hint") or "",
                    },
                    result_payload=td,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason="Synchronize Audit Log view with candidate matches; clarify which candidate request to inspect.",
                ))
            if active_tab == "governance" and not req_rec.get("request_id") and any(w in q_low for w in ("permission", "access", "role", "denied", "denial", "governance", "rbac")):
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="SYNC_PERMISSION_VIEW",
                    target_tab="governance",
                    entity_type="permission",
                    entity_ids=recent_ids,
                    division_scope=user.division_scope,
                    filters={
                        "overall_status": status_flt,
                        "policy_decision": fa.get("policy_decision") or "ALL",
                        "user_role": fa.get("user_role") or "ALL",
                    },
                    result_payload=td,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason="Synchronize Access Governance denial/role analytics view.",
                ))
            target_tab = "audit_log" if user.user_role == "auditor" else "audit"
            payload_out = dict(td) if isinstance(td, dict) else {}
            if require_detail_open:
                payload_out["require_detail_open"] = True
            return _wrap_navigation(WorkspaceAction(
                profile=user.user_role,
                action_type="SYNC_AUDIT_FILTERS",
                target_tab=target_tab,
                entity_type="audit_log",
                entity_ids=[req_rec["request_id"]] if req_rec.get("request_id") else recent_ids,
                selected_id=req_rec.get("request_id"),
                division_scope=user.division_scope,
                filters={
                    "overall_status": status_flt,
                    "policy_decision": pol_flt,
                    "user_role": fa.get("user_role") or "ALL",
                    "search": fa.get("search") or "",
                    "time_hint": fa.get("time_hint") or "",
                },
                result_payload=payload_out,
                outcome_expectation="APPLY",
                authorization_decision="PERMIT",
                execution_status="PENDING_UI",
                reason="Synchronize Audit Log filters and inspected request trace.",
            ))

        if t_name == "get_work_order_details" and user.user_role in ("field_engineer", "control_room"):
            if is_clear_cmd:
                return WorkspaceAction(
                    profile=user.user_role,
                    action_type="CLEAR_RELEVANT_FILTERS",
                    target_tab="workorders" if user.user_role == "field_engineer" else (active_tab if active_tab == "workorders" else None),
                    entity_type="work_order",
                    division_scope=user.division_scope,
                    filters={"status": "ALL", "priority": "ALL", "locality": "ALL", "search": ""},
                    selected_id=None,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason="Clear Work Orders queue filters.",
                )
            wo_obj = td.get("work_order") if isinstance(td.get("work_order"), dict) else None
            wo_ids = [
                str(w.get("work_order_id"))
                for w in (td.get("work_orders") or [])
                if isinstance(w, dict) and w.get("work_order_id")
            ]
            wo_id = wo_obj.get("work_order_id") if isinstance(wo_obj, dict) else td.get("selected_work_order_id")
            target_wo_tab = "workorders" if (user.user_role == "field_engineer" or active_tab == "workorders") else None
            return _wrap_navigation(WorkspaceAction(
                profile=user.user_role,
                action_type="SELECT_TABLE_ROW" if wo_obj else ("SYNC_TABLE_RESULTS" if not wo_id else "SELECT_TABLE_ROW"),
                target_tab=target_wo_tab,
                entity_type="work_order",
                entity_ids=[wo_id] if (wo_obj and wo_id) else wo_ids,
                selected_id=wo_id,
                division_scope=td.get("division_scope") or user.division_scope,
                locality_scope=td.get("locality_filter"),
                filters={
                    "status": td.get("status_filter") or "ALL",
                    "priority": td.get("priority_filter") or "ALL",
                    "locality": td.get("locality_filter") or "ALL",
                    "search": td.get("outage_id") or (wo_obj.get("work_order_id") if wo_obj else "") or "",
                },
                result_payload={
                    "total_count": td.get("total_count"),
                    "status_counts": td.get("status_counts"),
                },
                outcome_expectation="APPLY",
                authorization_decision="PERMIT",
                execution_status="PENDING_UI",
                reason="Synchronize Work Orders queue filter and inspected work order.",
            ))

        if t_name in ("get_substation_downstream_tree", "get_transformer_hierarchy", "get_feeder_downstream_tree") and user.user_role != "customer_service":
            sub = td.get("substation") if isinstance(td.get("substation"), dict) else {}
            tx = td.get("transformer") if isinstance(td.get("transformer"), dict) else {}
            fdr = td.get("feeder") if isinstance(td.get("feeder"), dict) else {}
            net_p = td.get("network_path") if isinstance(td.get("network_path"), dict) else {}
            mode = (
                "substation"
                if t_name == "get_substation_downstream_tree"
                else ("feeder" if t_name == "get_feeder_downstream_tree" else "transformer")
            )
            primary_id = (
                sub.get("substation_id")
                or fdr.get("feeder_id")
                or tx.get("transformer_id")
                or net_p.get("transformer_id")
                or net_p.get("feeder_id")
                or net_p.get("substation_id")
            )
            asks_topology = active_tab == "topology" or any(
                w in q_low for w in ("topology", "downstream", "upstream", "tree", "hierarchy", "path", "feeds", "supplied by", "connects to")
            )
            if asks_topology and primary_id:
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="SYNC_TOPOLOGY_VIEW",
                    target_tab="topology",
                    entity_type=mode,
                    entity_ids=[primary_id],
                    selected_id=primary_id,
                    division_scope=td.get("division_scope") or user.division_scope,
                    filters={"mode": mode},
                    result_payload=td,
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason=f"Synchronize Topology Explorer with {mode} '{primary_id}'.",
                ))

        if t_name == "get_system_provenance":
            schemas_list = td.get("schemas") if isinstance(td.get("schemas"), list) else []
            schema_names = [s.get("schema_name") for s in schemas_list if isinstance(s, dict) and s.get("schema_name")]
            selected_schema = schema_names[0] if len(schema_names) == 1 else None
            return _wrap_navigation(WorkspaceAction(
                profile=user.user_role,
                action_type="SYNC_PROVENANCE_VIEW",
                target_tab="provenance" if user.user_role == "auditor" else ("dashboard" if user.user_role in ("control_room", "executive") else (active_tab or None)),
                entity_type="schema",
                entity_ids=schema_names,
                selected_id=selected_schema,
                division_scope=user.division_scope,
                filters={"schema_name": selected_schema or "ALL"},
                result_payload=td,
                outcome_expectation="APPLY",
                authorization_decision="PERMIT",
                execution_status="PENDING_UI",
                reason="Synchronize Data Provenance & Schema Health panel.",
            ))

        if t_name == "get_dashboard_kpis":
            dash_tab = "dashboard" if user.user_role in ("control_room", "auditor") else ("overview" if user.user_role in ("field_engineer", "executive") else None)
            div_scope = td.get("division_scope") or user.division_scope
            dash_status_filter = td.get("status_filter") or sem.get("status_filter") or (visualization.get("status_filter") if isinstance(visualization, dict) else None)
            if not dash_status_filter and isinstance(evidence_dict, dict):
                for st_rec in (evidence_dict.get("steps") or []):
                    st_d = ((st_rec.get("result") or {}).get("data") or {}) if isinstance(st_rec, dict) else {}
                    if isinstance(st_d, dict) and st_d.get("status_filter"):
                        dash_status_filter = st_d["status_filter"]
                        break
            dash_follow: List[Dict[str, Any]] = []
            if visualization and visualization.get("action") in ("SHOW_COMPARISON_CHART", "SHOW_ASSET_DISTRIBUTION", "HIGHLIGHT_AFFECTED_ASSETS") and user.user_role != "customer_service" and visualization.get("chart_data"):
                dash_follow.append(
                    WorkspaceAction(
                        profile=user.user_role,
                        action_type="SYNC_CHART_DATA",
                        target_tab=dash_tab,
                        entity_type=visualization.get("asset_type") or "all",
                        division_scope=div_scope,
                        locality_scope=visualization.get("area_name"),
                        filters={
                            "area_name": visualization.get("area_name"),
                            "asset_type": visualization.get("asset_type"),
                            "viz_action": visualization.get("action"),
                            **({"status_filter": dash_status_filter} if dash_status_filter else {}),
                        },
                        result_payload={"visualization": visualization},
                        outcome_expectation="APPLY",
                        authorization_decision="PERMIT",
                        execution_status="PENDING_UI",
                        reason="Synchronize workspace comparison/distribution chart.",
                    ).model_dump()
                )
            return _wrap_navigation(WorkspaceAction(
                profile=user.user_role,
                action_type="SYNC_DASHBOARD_METRICS",
                target_tab=dash_tab,
                entity_type="kpi",
                division_scope=div_scope,
                filters={
                    "division": div_scope or "ALL",
                    "focus": td.get("focus") or "overview",
                    **({"status_filter": dash_status_filter} if dash_status_filter else {}),
                },
                result_payload=td,
                follow_up_actions=dash_follow,
                outcome_expectation="APPLY",
                authorization_decision="PERMIT",
                execution_status="PENDING_UI",
                reason=f"Synchronize dashboard KPI snapshot ({div_scope or 'ALL'}{', filter=' + str(dash_status_filter) if dash_status_filter else ''}).",
            ))

        if t_name == "get_outage_breakdown" and user.user_role != "customer_service":
            bd_map = td.get("breakdown") if isinstance(td.get("breakdown"), dict) else {}
            is_multi_div = len(bd_map) > 1
            is_dash_context = active_tab in ("", "dashboard", "overview", "analytics") or is_multi_div
            if is_dash_context or not visualization or not (visualization.get("asset_ids") or []):
                dash_tab = "dashboard" if user.user_role in ("control_room", "auditor") else ("overview" if user.user_role in ("field_engineer", "executive") else None)
                div_scope = "ALL" if is_multi_div else (td.get("division_scope") or user.division_scope)
                bd_sf = td.get("status_filter") or sem.get("status_filter")
                bd_sf_clean = str(bd_sf).strip().upper() if bd_sf else None
                if bd_sf_clean not in ("ACTIVE", "RESTORED"):
                    bd_sf_clean = None
                chart_viz = {
                    "action": "SHOW_COMPARISON_CHART",
                    "chart_data": td.get("chart_data"),
                    "breakdown": bd_map or None,
                    **({"status_filter": bd_sf_clean} if bd_sf_clean else {}),
                }
                return _wrap_navigation(WorkspaceAction(
                    profile=user.user_role,
                    action_type="SYNC_CHART_DATA",
                    target_tab=dash_tab,
                    entity_type="outage",
                    division_scope=div_scope,
                    filters={
                        "division": div_scope or "ALL",
                        "viz_action": "SHOW_COMPARISON_CHART",
                        **({"status_filter": bd_sf_clean} if bd_sf_clean else {}),
                    },
                    result_payload={"visualization": chart_viz, "breakdown": bd_map},
                    outcome_expectation="APPLY",
                    authorization_decision="PERMIT",
                    execution_status="PENDING_UI",
                    reason=f"Synchronize division outage comparison chart ({div_scope or 'ALL'}).",
                ))

    if visualization and user.user_role != "customer_service":
        asset_ids = [str(a) for a in (visualization.get("asset_ids") or []) if a]
        map_tab = (
            "console"
            if user.user_role == "control_room"
            else ("overview" if user.user_role == "field_engineer" else (active_tab or None))
        )
        gis_status_filter = visualization.get("status_filter") or sem.get("status_filter")
        if not gis_status_filter and isinstance(evidence_dict, dict):
            ev_d = evidence_dict.get("data") if isinstance(evidence_dict.get("data"), dict) else {}
            gis_status_filter = ev_d.get("status_filter")
            if not gis_status_filter:
                for st_rec in (evidence_dict.get("steps") or []):
                    st_d = ((st_rec.get("result") or {}).get("data") or {}) if isinstance(st_rec, dict) else {}
                    if isinstance(st_d, dict) and st_d.get("status_filter"):
                        gis_status_filter = st_d["status_filter"]
                        break
        return _wrap_navigation(WorkspaceAction(
            profile=user.user_role,
            action_type="HIGHLIGHT_ASSETS" if asset_ids else "SYNC_GIS_VIEW",
            target_tab=map_tab if active_tab in ("", "console", "overview", "gis") else None,
            entity_type=visualization.get("asset_type"),
            entity_ids=asset_ids,
            selected_id=asset_ids[0] if len(asset_ids) == 1 else None,
            division_scope=user.division_scope,
            locality_scope=visualization.get("area_name"),
            filters={
                "area_name": visualization.get("area_name"),
                "asset_type": visualization.get("asset_type"),
                "viz_action": visualization.get("action"),
                **({"status_filter": gis_status_filter} if gis_status_filter else {}),
            },
            result_payload={"visualization": visualization},
            outcome_expectation="APPLY",
            authorization_decision="PERMIT",
            execution_status="PENDING_UI",
            reason="Synchronize GIS map highlight/focus with query response.",
        ))

    return _wrap_navigation(WorkspaceAction(
        profile=user.user_role,
        action_type="NONE",
        division_scope=user.division_scope,
        outcome_expectation="NOT_REQUIRED",
        authorization_decision="PERMIT",
        execution_status="NOT_REQUIRED",
        reason="Read-only response displayed in assistant; no workspace view change required.",
    ))


def build_structured_enrichments(
    tool_name: Optional[str],
    evidence_dict: Optional[Dict[str, Any]],
    policy_decision: str,
    explanation: str,
    user: AuthenticatedUser,
    request_id: uuid.UUID,
    trace_id: Optional[uuid.UUID],
    execution_time_ms: int,
    tools_used: Optional[List[str]] = None,
    tool_traces: Optional[List[Dict[str, Any]]] = None,
    user_context: Optional[Dict[str, Any]] = None,
    user_query: str = "",
    navigation_target: Optional[Dict[str, Any]] = None,
    semantic_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble structured, answer-first contract fields from evidence and policy context."""
    # 1. Summary: Clean, human-readable operational answer
    summary = (
        explanation.split(" Notice:")[0]
        .split(" Attention:")[0]
        .split(" [CONFLICTS DETECTED:")[0]
        .strip()
    )

    # 2. Operational Status
    sem_d = semantic_meta or {}
    attr_int_d = sem_d.get("attribute_intent") if isinstance(sem_d.get("attribute_intent"), dict) else {}
    has_unavail_attr = bool(attr_int_d.get("unavailable_attributes"))
    if policy_decision == "DENY":
        op_status = "ACCESS_RESTRICTED"
    elif sem_d.get("is_ambiguous_entity") or sem_d.get("needs_clarification"):
        op_status = "CLARIFICATION_REQUIRED"
    elif (explanation or "").lower().startswith("entity lookup failure:"):
        op_status = "NOT_FOUND"
    elif (explanation or "").lower().startswith("invalid query parameter:"):
        op_status = "FAILED"
    elif not tool_name:
        op_status = "DATA_UNAVAILABLE" if sem_d.get("communicative_act") == "unsupported_request" else "SYSTEM_INFO"
    else:
        op_status = "DATA_UNAVAILABLE" if has_unavail_attr else "POWER_NORMAL"
        if evidence_dict and isinstance(evidence_dict, dict):
            d = evidence_dict.get("data", {})
            if isinstance(d, dict):
                conflicts = d.get("detected_conflicts") or []
                if conflicts:
                    op_status = "CONFLICTS_DETECTED"
                elif (
                    d.get("has_active_outage")
                    or (isinstance(d.get("outage"), dict) and d["outage"].get("status") in ("ACTIVE", "PARTIALLY_RESTORED"))
                    or (isinstance(d.get("total_active"), int) and d["total_active"] > 0)
                    or (isinstance(d.get("active_count"), int) and d["active_count"] > 0)
                    or (d.get("status_filter") == "ACTIVE" and isinstance(d.get("distinct_affected_transformers_count"), int) and d["distinct_affected_transformers_count"] > 0)
                ):
                    op_status = "OUTAGE_ACTIVE"
                elif d.get("topology_status") and d.get("topology_status") != "CONNECTED":
                    op_status = "TOPOLOGY_GAP"

    # 3. Key Indicators
    indicators: Dict[str, Any] = {}
    if evidence_dict and isinstance(evidence_dict, dict):
        d = evidence_dict.get("data", {})
        if isinstance(d, dict):
            if "active_outages_count" in d:
                indicators["active_outages"] = d["active_outages_count"]
            if "restored_outages_count" in d:
                indicators["restored_outages"] = d["restored_outages_count"]
            outages = d.get("outages", [])
            if isinstance(outages, list):
                has_eta = any(
                    o.get("restoration_at") is not None
                    for o in outages
                    if isinstance(o, dict) and o.get("status") in ("ACTIVE", "PARTIALLY_RESTORED")
                )
                indicators["has_restoration_eta"] = has_eta
                wos_count = sum(len(o.get("work_orders", [])) for o in outages if isinstance(o, dict))
                if wos_count > 0:
                    indicators["work_orders_count"] = wos_count
            if "complaints" in d and isinstance(d["complaints"], list):
                indicators["complaints_count"] = len(d["complaints"])
            if "work_orders" in d and isinstance(d["work_orders"], list):
                indicators["work_orders_count"] = len(d["work_orders"])
            if "open_work_orders" in d:
                indicators["open_work_orders"] = d["open_work_orders"]
            if "open_complaints" in d:
                indicators["open_complaints"] = d["open_complaints"]
            if "distinct_affected_transformers_count" in d:
                indicators["distinct_affected_transformers"] = d["distinct_affected_transformers_count"]
            if "matching_outage_records_count" in d:
                indicators["matching_outage_records"] = d["matching_outage_records_count"]
            if "total_transformers_in_scope" in d:
                indicators["total_transformers_in_scope"] = d["total_transformers_in_scope"]
            if "unresolved_outage_count" in d:
                indicators["unresolved_outage_count"] = d["unresolved_outage_count"]
            if "saifi_proxy" in d:
                indicators["saifi_proxy"] = d["saifi_proxy"]
            if "saidi_proxy_mins" in d:
                indicators["saidi_proxy_mins"] = d["saidi_proxy_mins"]
            if "total_queries" in d:
                indicators["total_queries"] = d["total_queries"]
            if "denied_queries" in d:
                indicators["denied_queries"] = d["denied_queries"]
            for num_k in ("capacity_kva", "rated_apparent_power_mva", "total_poles", "total_feeders", "total_transformers", "total_consumers"):
                if num_k in d and d[num_k] is not None:
                    indicators[num_k] = d[num_k]
        if "records_returned_count" in evidence_dict:
            indicators["records_returned"] = evidence_dict["records_returned_count"]

    # 4. Deduplicated Operational Warnings / Alerts
    alerts: List[Dict[str, Any]] = []
    if evidence_dict and isinstance(evidence_dict, dict):
        d = evidence_dict.get("data", {})
        if isinstance(d, dict):
            conflicts = d.get("detected_conflicts") or []
            grouped: Dict[str, Dict[str, Any]] = {}
            for c in conflicts:
                code = c.get("conflict_code") if isinstance(c, dict) else getattr(c, "conflict_code", str(c))
                desc = c.get("description") if isinstance(c, dict) else getattr(c, "description", "")
                if code not in grouped:
                    grouped[code] = {
                        "code": code,
                        "description": desc,
                        "affected_count": 0,
                        "severity": "CRITICAL" if any(k in code for k in ("CONFLICT", "OUTAGE")) else "WARNING",
                    }
                grouped[code]["affected_count"] += 1
            alerts = list(grouped.values())

    # 5. Network Context
    network_context: Dict[str, Any] = {}
    if evidence_dict and isinstance(evidence_dict, dict):
        d = evidence_dict.get("data", {})
        if isinstance(d, dict):
            net_path = d.get("network_path")
            if isinstance(net_path, dict):
                for k in (
                    "substation_id", "substation_name", "feeder_id", "feeder_name",
                    "transformer_id", "transformer_code", "pole_id", "pole_code",
                    "is_complete", "gap_reason"
                ):
                    if k in net_path and net_path[k]:
                        network_context[k] = net_path[k]
            cust = d.get("customer")
            if isinstance(cust, dict):
                network_context["customer_id"] = cust.get("customer_id")
                network_context["customer_name"] = cust.get("customer_name")
                network_context["division_id"] = cust.get("division_id")
            sc = d.get("service_connection")
            if isinstance(sc, dict):
                network_context["meter_number"] = sc.get("meter_number")
                network_context["connection_id"] = sc.get("connection_id")
            for ctx_k in ("transformer_id", "transformer_code", "feeder_id", "feeder_name", "substation_id", "substation_name", "pole_id", "pole_code", "area_name"):
                if ctx_k in d and d[ctx_k] and ctx_k not in network_context:
                    network_context[ctx_k] = d[ctx_k]
            cand_entities: List[Dict[str, str]] = []
            for cid in (d.get("candidate_consumer_ids") or [])[:5]:
                if cid:
                    cand_entities.append({"entity_type": "consumer", "id": str(cid)})
            for aid in (d.get("candidate_audit_ids") or [])[:5]:
                if aid:
                    cand_entities.append({"entity_type": "audit_log", "id": str(aid)})
            if cand_entities:
                network_context["candidate_entities"] = cand_entities
    if isinstance(sem_d.get("ambiguous_candidates"), list) and sem_d["ambiguous_candidates"]:
        network_context["candidate_entities"] = [
            {
                "entity_type": str(c.get("entity_type") or "unknown"),
                "id": str(c.get("canonical_id") or c.get("id") or ""),
                **({k: v for k, v in c.items() if k in ("display_code", "division_id", "locality", "status", "parent_id") and v is not None}),
            }
            for c in sem_d["ambiguous_candidates"][:5]
            if isinstance(c, dict) and (c.get("canonical_id") or c.get("id"))
        ]

    # 6. Provenance
    provenance = {
        "data_tier": "PostgreSQL 16 (Logical Schemas)",
        "schemas_queried": ["network_gis", "cis", "oms", "wfm", "audit"],
        "data_classification": "SYNTHETIC_CALIBRATED_DEMO",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "records_returned_count": evidence_dict.get("records_returned_count", 0) if evidence_dict else 0,
    }

    # 7. Execution Trace (with PII-minimized SemanticFrame & diagnostics for audit/QA observability)
    sanitized_sem_frame: Optional[Dict[str, Any]] = None
    if isinstance(semantic_meta, dict) and isinstance(semantic_meta.get("semantic_frame"), dict):
        sf_raw = semantic_meta["semantic_frame"]
        sanitized_sem_frame = {
            k: v
            for k, v in sf_raw.items()
            if k != "raw_query"
        }
    execution_trace = {
        "request_id": str(request_id),
        "trace_id": str(trace_id) if trace_id else None,
        "tool_name": tool_name,
        "tools_used": tools_used or ([tool_name] if tool_name else []),
        "policy_decision": policy_decision,
        "execution_time_ms": execution_time_ms,
        "caller_role": user.user_role,
        "division_scope": user.division_scope,
        **({"semantic_frame": sanitized_sem_frame} if sanitized_sem_frame is not None else {}),
        **(
            {
                "semantic_meta": {
                    k: v
                    for k, v in semantic_meta.items()
                    if k != "semantic_frame" and k in (
                        "communicative_act",
                        "interpretation_source",
                        "question_focus",
                        "status_filter",
                        "do_not_navigate",
                        "needs_clarification",
                        "subject_denial_conflict",
                        "referenced_subject",
                        "referenced_policy_decision",
                        "unrelated_denied_query",
                        "rejected_entity_ids",
                        "chosen_alternative_id",
                        "original_input_id",
                        "normalized_consumer_id",
                        "match_mode",
                    )
                }
            }
            if isinstance(semantic_meta, dict)
            else {}
        ),
    }

    # 8. Visualization Action Contract (Priority 3, 4, 5)
    visualization: Optional[Dict[str, Any]] = None
    if evidence_dict and isinstance(evidence_dict, dict):
        if evidence_dict.get("steps"):
            visualization = _build_multi_step_visualization(evidence_dict, user)
        if not visualization:
            visualization = _build_single_tool_visualization(tool_name, evidence_dict, user)

    workspace_action = _build_workspace_action(
        tool_name=tool_name,
        evidence_dict=evidence_dict,
        policy_decision=policy_decision,
        explanation=explanation,
        user=user,
        visualization=visualization,
        user_context=user_context,
        user_query=user_query,
        navigation_target=navigation_target,
        semantic_meta=semantic_meta,
    )

    return {
        "summary": summary,
        "operational_status": op_status,
        "indicators": indicators,
        "alerts": alerts,
        "network_context": network_context,
        "provenance": provenance,
        "execution_trace": execution_trace,
        "visualization": visualization,
        "workspace_action": workspace_action,
        "tools_used": tools_used or ([tool_name] if tool_name else []),
        "tool_traces": tool_traces,
    }


async def _resolve_visualization_area_name(
    session: AsyncSession,
    visualization: Optional[Dict[str, Any]],
    user: AuthenticatedUser,
) -> None:
    """Populate authoritative GIS area_name on visualization payloads from DB asset extents."""
    if (
        user.user_role == "customer_service"
        or not isinstance(visualization, dict)
        or visualization.get("area_name")
        or visualization.get("action")
        not in ("HIGHLIGHT_AFFECTED_ASSETS", "HIGHLIGHT_ASSETS", "SHOW_TOPOLOGY_PATH")
    ):
        return
    asset_ids = [aid for aid in (visualization.get("asset_ids") or []) if isinstance(aid, str) and aid]
    if not asset_ids:
        return

    sql = text(
        """
        SELECT DISTINCT ab.area_name
        FROM network_gis.area_boundary ab
        WHERE ab.area_id IN (
            SELECT t.area_id FROM network_gis.transformer t
            WHERE t.transformer_id = ANY(:ids)
              AND (:scope = 'ALL' OR t.division_id = :scope)
            UNION
            SELECT s.area_id FROM network_gis.substation s
            WHERE s.substation_id = ANY(:ids)
              AND (:scope = 'ALL' OR s.division_id = :scope)
            UNION
            SELECT DISTINCT t2.area_id FROM network_gis.transformer t2
            WHERE t2.feeder_id = ANY(:ids)
              AND (:scope = 'ALL' OR t2.division_id = :scope)
            UNION
            SELECT DISTINCT t3.area_id
            FROM network_gis.pole p
            JOIN network_gis.transformer t3 ON t3.transformer_id = p.transformer_id
            WHERE p.pole_id = ANY(:ids)
              AND (:scope = 'ALL' OR p.division_id = :scope)
        );
        """
    )
    try:
        res = await session.execute(sql, {"ids": asset_ids, "scope": user.division_scope})
        areas = sorted({r[0] for r in res.fetchall() if r[0]})
        if len(areas) == 1:
            visualization["area_name"] = areas[0]
        elif len(areas) > 1:
            visualization["area_name"] = "Visakhapatnam" if user.division_scope == "ALL" else areas[0]
    except Exception:
        pass


# -----------------------------------------------------------------------------
# Gateway Query Endpoint
# -----------------------------------------------------------------------------

def _sanitize_user_context(
    user: AuthenticatedUser,
    session_id: Optional[str],
    workspace_context: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Assemble role-safe workspace context; strip GIS state for Customer Service."""
    ctx: Dict[str, Any] = {
        "user_id": user.user_id,
        "user_role": user.user_role,
        "division_scope": user.division_scope,
        "session_id": session_id,
    }
    if not isinstance(workspace_context, dict):
        return ctx

    safe_non_gis_keys = {
        "active_tab",
        "last_discussed_entities",
        "candidate_consumer_ids",
        "candidate_entities",
        "rejected_entity_ids",
        "active_filters",
        "selected_consumer_id",
        "consumer_search",
        "selected_work_order_id",
        "selected_complaint_id",
        "selected_audit_request_id",
        "last_denied_context",
        "recent_tool_names",
    }
    gis_keys = {
        "locality",
        "last_area_name",
        "last_asset_id",
        "selected_asset_id",
        "selected_asset_type",
        "map_viewport_area",
        "map_area",
    }
    for k, v in workspace_context.items():
        if k in safe_non_gis_keys:
            ctx[k] = v
        elif k in gis_keys and user.user_role != "customer_service":
            ctx[k] = v

    if isinstance(ctx.get("rejected_entity_ids"), list):
        san_rej: List[str] = []
        for rid in ctx["rejected_entity_ids"][:20]:
            s_rid = str(rid).strip().upper()
            if re.match(r"^[A-Z0-9_-]{3,64}$", s_rid) and not re.search(r"SELECT|PASSWORD|SECRET", s_rid):
                san_rej.append(s_rid)
        ctx["rejected_entity_ids"] = san_rej

    if isinstance(ctx.get("last_denied_context"), dict):
        san_ldc: Dict[str, Any] = {}
        for lk in ("request_id", "query", "policy_decision", "denial_reason", "resolved_intent"):
            lv = ctx["last_denied_context"].get(lk)
            if lv is not None:
                lv_s = str(lv)[:220]
                if not re.search(r"\[SQL:|SELECT\s+|password|secret|traceback", lv_s, re.IGNORECASE):
                    san_ldc[lk] = lv_s
        ctx["last_denied_context"] = san_ldc

    raw_recent = workspace_context.get("recent_messages")
    if isinstance(raw_recent, list):
        clean_recent: List[Dict[str, Any]] = []
        for item in raw_recent[-6:]:
            if isinstance(item, dict) and (item.get("content") or item.get("text")):
                content_s = str(item.get("content") or item.get("text") or "")[:360]
                if not re.search(r"\[SQL:|SELECT\s+|password|secret|traceback", content_s, re.IGNORECASE):
                    entry: Dict[str, Any] = {
                        "role": str(item.get("role") or "user")[:16],
                        "content": content_s,
                    }
                    if item.get("resolved_intent"):
                        entry["resolved_intent"] = str(item["resolved_intent"])[:80]
                    if item.get("policy_decision"):
                        entry["policy_decision"] = str(item["policy_decision"])[:16]
                    if item.get("denial_reason") and not re.search(r"\[SQL:|password|secret", str(item["denial_reason"]), re.IGNORECASE):
                        entry["denial_reason"] = str(item["denial_reason"])[:220]
                    if item.get("workspace_action_status"):
                        entry["workspace_action_status"] = str(item["workspace_action_status"])[:40]
                    if item.get("selected_id"):
                        entry["selected_id"] = str(item["selected_id"])[:80]
                    if isinstance(item.get("entity_ids"), list) and item["entity_ids"]:
                        entry["entity_ids"] = [str(eid)[:80] for eid in item["entity_ids"][:6] if eid]
                    clean_recent.append(entry)
        if clean_recent:
            ctx["recent_messages"] = clean_recent

    sanitized_snap = sanitize_workspace_snapshot(
        workspace_context.get("workspace_snapshot"),
        user_role=user.user_role,
        division_scope=user.division_scope,
        active_tab=str(workspace_context.get("active_tab") or ""),
    )
    if sanitized_snap is not None:
        ctx["workspace_snapshot"] = sanitized_snap
    return ctx


async def _persist_denial_audit(
    audit_repo: AuditRepository,
    request_id: uuid.UUID,
    req: GatewayQueryRequest,
    user: AuthenticatedUser,
    sanitized_query: str,
    resolved_intent: str,
    denial_reason: str,
    prior_steps: List[Dict[str, Any]],
    denied_step_index: int,
    denied_tool_name: str,
    denied_tool_params: Dict[str, Any],
    total_ms: int,
) -> uuid.UUID:
    """Persist fail-closed parent DENY audit record and prior/denied step traces."""
    try:
        await audit_repo.log_gateway_query(
            request_id=request_id,
            session_id=req.session_id,
            user_id=user.user_id,
            user_role=user.user_role,
            division_scope=user.division_scope,
            raw_user_query=sanitized_query,
            resolved_intent=resolved_intent,
            overall_policy_decision="DENY",
            denial_reason=denial_reason,
            overall_status="DENIED",
            total_execution_time_ms=total_ms,
        )
        for prior in prior_steps:
            await audit_repo.log_tool_trace(
                request_id=request_id,
                step_index=prior["step_index"],
                tool_name=prior["tool_name"],
                tool_parameters=prior["tool_parameters"],
                tool_policy_decision="PERMIT",
                execution_status="SUCCESS",
                records_returned_count=prior["records_returned_count"],
                source_record_ids=prior["source_record_ids"],
                execution_time_ms=prior["execution_time_ms"],
            )
        return await audit_repo.log_tool_trace(
            request_id=request_id,
            step_index=denied_step_index,
            tool_name=denied_tool_name,
            tool_parameters=denied_tool_params,
            tool_policy_decision="DENY",
            execution_status="DENIED",
            execution_time_ms=total_ms,
            denial_reason=denial_reason,
        )
    except Exception as audit_err:
        logger.exception("Audit durability failure while logging denial for request_id=%s", request_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Audit durability failure: Unable to persist denial audit record.",
        )


@router.post(
    "/query",
    response_model=GatewayQueryResponse,
    summary="Submit query to LLM Gateway",
    description="Processes natural language query through intent resolution, deterministic policy validation, tool execution, and evidence-grounded synthesis.",
)
async def process_gateway_query(
    req: GatewayQueryRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    start_time = time.perf_counter()
    request_id = uuid.uuid4()
    audit_repo = AuditRepository(session)
    sanitized_query = sanitize_audit_query(req.query)
    user_context = _sanitize_user_context(user, req.session_id, req.workspace_context)

    # Step 1: Available tools for this role
    available_tools = tool_registry.list_tools_for_role(user.user_role)

    # Step 2: Intent Resolution via LLM Planner (Guarded for audit durability)
    try:
        llm_service = get_llm_service()
        proposed: ProposedToolCall = await llm_service.plan_intent(
            user_query=req.query,
            available_tools=available_tools,
            user_context=user_context,
        )
    except Exception as e:
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        safe_err_audit = _sanitize_client_error(e, type(e).__name__)

        fallback_explanation: Optional[str] = None
        fallback_nav: Optional[Dict[str, Any]] = None
        nav_fallback = resolve_navigation_request(req.query, user_context)
        if nav_fallback is not None and not nav_fallback.get("remainder_query"):
            fallback_nav = nav_fallback
            fallback_explanation = str(nav_fallback.get("message") or "")
        elif is_page_explanation_query(req.query, user_context):
            fallback_explanation = build_workspace_explanation(req.query, user_context)
        else:
            fallback_explanation = resolve_utility_concept_question(req.query, user_context)

        if fallback_explanation is not None:
            fb_policy = "DENY" if (fallback_nav and fallback_nav.get("status") == "CROSS_PROFILE") else "PERMIT"
            fb_status = "DENIED" if fb_policy == "DENY" else "SUCCESS"
            logger.warning(
                "LLM planner unavailable (%s); serving context-aware fallback for request_id=%s",
                safe_err_audit,
                request_id,
            )
            try:
                await audit_repo.log_gateway_query(
                    request_id=request_id,
                    session_id=req.session_id,
                    user_id=user.user_id,
                    user_role=user.user_role,
                    division_scope=user.division_scope,
                    raw_user_query=sanitized_query,
                    resolved_intent=None,
                    overall_policy_decision=fb_policy,
                    overall_status=fb_status,
                    denial_reason=fallback_explanation if fb_policy == "DENY" else None,
                    total_execution_time_ms=elapsed_ms,
                    error_summary=f"Controlled fallback after planner failure: {safe_err_audit}" if fb_policy == "PERMIT" else None,
                )
            except Exception:
                logger.exception("Audit durability failure while logging planner fallback for request_id=%s", request_id)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Audit durability failure: Unable to log gateway query.",
                )
            enrichments = build_structured_enrichments(
                tool_name=None,
                evidence_dict=None,
                policy_decision=fb_policy,
                explanation=fallback_explanation,
                user=user,
                request_id=request_id,
                trace_id=None,
                execution_time_ms=elapsed_ms,
                user_context=user_context,
                user_query=req.query,
                navigation_target=fallback_nav,
            )
            return GatewayQueryResponse(
                request_id=str(request_id),
                user_query=req.query,
                resolved_intent=None,
                policy_decision=fb_policy,
                explanation=fallback_explanation,
                evidence=None,
                execution_time_ms=elapsed_ms,
                **enrichments,
            )

        logger.exception("LLM intent planning failure for request_id=%s", request_id)
        try:
            await audit_repo.log_gateway_query(
                request_id=request_id,
                session_id=req.session_id,
                user_id=user.user_id,
                user_role=user.user_role,
                division_scope=user.division_scope,
                raw_user_query=sanitized_query,
                resolved_intent=None,
                overall_policy_decision="DENY",
                denial_reason=f"LLM intent planning failure: {safe_err_audit}",
                overall_status="FAILED",
                total_execution_time_ms=elapsed_ms,
                error_summary=safe_err_audit,
            )
        except Exception:
            logger.exception("Audit durability failure while logging intent planning error for request_id=%s", request_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit durability failure: Unable to persist failure audit record.",
            )
        query_preview = sanitized_query.replace("\n", " ").strip()[:80]
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                f"LLM intent resolution error: Conversational planner is temporarily unavailable "
                f"for \"{query_preview}\". No operational tools ran and no records were modified; "
                "verify Ollama/model availability or retry."
            ),
        )

    steps: List[ProposedToolStep] = list(proposed.steps or [])[:MAX_TOOL_CALLS_PER_TURN]
    if not steps and proposed.tool_name:
        steps = [ProposedToolStep(tool_name=proposed.tool_name, arguments=proposed.arguments)]

    # Case A: Model proposed no tool or direct conversational / navigation response
    if not steps:
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        nav_target = proposed.navigation_target
        case_a_policy = "DENY" if (nav_target and nav_target.get("status") == "CROSS_PROFILE") else "PERMIT"
        case_a_status = "DENIED" if case_a_policy == "DENY" else "SUCCESS"
        try:
            await audit_repo.log_gateway_query(
                request_id=request_id,
                session_id=req.session_id,
                user_id=user.user_id,
                user_role=user.user_role,
                division_scope=user.division_scope,
                raw_user_query=sanitized_query,
                resolved_intent=None,
                overall_policy_decision=case_a_policy,
                overall_status=case_a_status,
                denial_reason=proposed.raw_llm_response if case_a_policy == "DENY" else None,
                total_execution_time_ms=elapsed_ms,
            )
        except Exception:
            logger.exception("Audit durability failure while logging direct gateway response for request_id=%s", request_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit durability failure: Unable to log gateway query.",
            )
        enrichments = build_structured_enrichments(
            tool_name=None,
            evidence_dict=None,
            policy_decision=case_a_policy,
            explanation=proposed.raw_llm_response,
            user=user,
            request_id=request_id,
            trace_id=None,
            execution_time_ms=elapsed_ms,
            user_context=user_context,
            user_query=req.query,
            navigation_target=nav_target,
            semantic_meta=getattr(proposed, "semantic_meta", None),
        )
        return GatewayQueryResponse(
            request_id=str(request_id),
            user_query=req.query,
            resolved_intent=None,
            policy_decision=case_a_policy,
            explanation=proposed.raw_llm_response,
            evidence=None,
            execution_time_ms=elapsed_ms,
            **enrichments,
        )

    # Step 3 & Step 4: Bounded per-step Policy Evaluation & Tool Execution (fail closed on DENY)
    executed_steps: List[Dict[str, Any]] = []
    entity_not_found_errors: List[Dict[str, Any]] = []
    last_tool_name = steps[0].tool_name
    last_validated_args: Dict[str, Any] = {}
    last_step_index = 1

    try:
        for idx, step in enumerate(steps, start=1):
            last_tool_name = step.tool_name
            last_step_index = idx
            step_args = dict(step.arguments or {})
            if (
                step.tool_name in ("get_poles_by_transformer", "get_transformer_details", "get_transformer_hierarchy")
                and isinstance(step_args.get("transformer_id"), str)
                and re.fullmatch(r"(?:TR-\d{1,6}|DTS-\d{1,6}|\d{1,6})", step_args["transformer_id"].strip(), re.IGNORECASE)
            ):
                _cands_t = normalize_identifier_candidate("transformer", step_args["transformer_id"]).get("exact_candidates") or []
                if _cands_t:
                    step_args["transformer_id"] = _cands_t[0]
            policy_dec = policy_engine.evaluate_tool_call(
                tool_name=step.tool_name,
                tool_arguments=step_args,
                user_role=user.user_role,
                user_division_scope=user.division_scope,
            )
            if not policy_dec.allowed:
                elapsed_ms = int((time.perf_counter() - start_time) * 1000)
                if policy_dec.failure_kind == "VALIDATION_ERROR":
                    err_msg = f"Invalid query parameter: {policy_dec.denial_reason}"
                    await audit_repo.log_gateway_query(
                        request_id=request_id,
                        session_id=req.session_id,
                        user_id=user.user_id,
                        user_role=user.user_role,
                        division_scope=user.division_scope,
                        raw_user_query=sanitized_query,
                        resolved_intent=step.tool_name,
                        overall_policy_decision="PERMIT",
                        overall_status="FAILED",
                        error_summary=err_msg,
                        total_execution_time_ms=elapsed_ms,
                    )
                    trace_id = await audit_repo.log_tool_trace(
                        request_id=request_id,
                        step_index=idx,
                        tool_name=step.tool_name,
                        tool_parameters=step.arguments,
                        tool_policy_decision="PERMIT",
                        execution_status="ERROR",
                        execution_time_ms=elapsed_ms,
                        error_details=err_msg,
                    )
                    enrichments = build_structured_enrichments(
                        tool_name=step.tool_name,
                        evidence_dict=None,
                        policy_decision="PERMIT",
                        explanation=err_msg,
                        user=user,
                        request_id=request_id,
                        trace_id=trace_id,
                        execution_time_ms=elapsed_ms,
                        user_context=user_context,
                        user_query=req.query,
                        semantic_meta=getattr(proposed, "semantic_meta", None),
                    )
                    return GatewayQueryResponse(
                        request_id=str(request_id),
                        user_query=req.query,
                        resolved_intent=step.tool_name,
                        policy_decision="PERMIT",
                        explanation=err_msg,
                        evidence=None,
                        execution_time_ms=elapsed_ms,
                        trace_id=str(trace_id),
                        **enrichments,
                    )
                trace_id = await _persist_denial_audit(
                    audit_repo=audit_repo,
                    request_id=request_id,
                    req=req,
                    user=user,
                    sanitized_query=sanitized_query,
                    resolved_intent=step.tool_name,
                    denial_reason=policy_dec.denial_reason or "Policy denial",
                    prior_steps=executed_steps,
                    denied_step_index=idx,
                    denied_tool_name=step.tool_name,
                    denied_tool_params=step.arguments,
                    total_ms=elapsed_ms,
                )
                deny_msg = f"Query blocked by Gateway Policy: {policy_dec.denial_reason}"
                enrichments = build_structured_enrichments(
                    tool_name=step.tool_name,
                    evidence_dict=None,
                    policy_decision="DENY",
                    explanation=deny_msg,
                    user=user,
                    request_id=request_id,
                    trace_id=trace_id,
                    execution_time_ms=elapsed_ms,
                    user_context=user_context,
                    user_query=req.query,
                    semantic_meta=getattr(proposed, "semantic_meta", None),
                )
                return GatewayQueryResponse(
                    request_id=str(request_id),
                    user_query=req.query,
                    resolved_intent=step.tool_name,
                    policy_decision="DENY",
                    explanation=deny_msg,
                    evidence=None,
                    execution_time_ms=elapsed_ms,
                    trace_id=str(trace_id),
                    **enrichments,
                )

            last_validated_args = policy_dec.validated_arguments
            tool_def = tool_registry.get_tool(step.tool_name)
            step_start = time.perf_counter()
            try:
                tool_res = await tool_def.handler(
                    session=session,
                    arguments=policy_dec.validated_arguments,
                    division_scope=user.division_scope,
                    caller_role=user.user_role,
                )
                tool_ms = int((time.perf_counter() - step_start) * 1000)
                executed_steps.append({
                    "step_index": idx,
                    "tool_name": step.tool_name,
                    "tool_parameters": policy_dec.validated_arguments,
                    "records_returned_count": tool_res.records_returned_count,
                    "source_record_ids": tool_res.source_record_ids,
                    "execution_time_ms": tool_ms,
                    "tool_result": tool_res,
                    "tool_result_dict": tool_res.to_dict(),
                })
            except EntityNotFoundError as enf:
                if len(steps) == 1:
                    raise
                tool_ms = int((time.perf_counter() - step_start) * 1000)
                entity_not_found_errors.append({
                    "step_index": idx,
                    "tool_name": step.tool_name,
                    "tool_parameters": policy_dec.validated_arguments,
                    "execution_time_ms": tool_ms,
                    "error": str(enf),
                })

        if not executed_steps and entity_not_found_errors:
            raise EntityNotFoundError(entity_not_found_errors[0]["error"])

        # Step 4b: Dynamic inter-step parameter chaining (<= MAX_TOOL_CALLS_PER_TURN)
        async def _execute_chained_step(chain_tool: str, chain_args: Dict[str, Any]) -> Optional[GatewayQueryResponse]:
            nonlocal last_step_index, last_tool_name, last_validated_args
            next_idx = len(executed_steps) + 1
            last_step_index = next_idx
            last_tool_name = chain_tool
            chain_policy = policy_engine.evaluate_tool_call(
                tool_name=chain_tool,
                tool_arguments=chain_args,
                user_role=user.user_role,
                user_division_scope=user.division_scope,
            )
            if not chain_policy.allowed:
                elapsed_ms = int((time.perf_counter() - start_time) * 1000)
                trace_id = await _persist_denial_audit(
                    audit_repo=audit_repo,
                    request_id=request_id,
                    req=req,
                    user=user,
                    sanitized_query=sanitized_query,
                    resolved_intent=chain_tool,
                    denial_reason=chain_policy.denial_reason or "Policy denial",
                    prior_steps=executed_steps,
                    denied_step_index=next_idx,
                    denied_tool_name=chain_tool,
                    denied_tool_params=chain_args,
                    total_ms=elapsed_ms,
                )
                deny_msg = f"Query blocked by Gateway Policy: {chain_policy.denial_reason}"
                enrichments = build_structured_enrichments(
                    tool_name=chain_tool,
                    evidence_dict=None,
                    policy_decision="DENY",
                    explanation=deny_msg,
                    user=user,
                    request_id=request_id,
                    trace_id=trace_id,
                    execution_time_ms=elapsed_ms,
                    user_context=user_context,
                    user_query=req.query,
                    navigation_target=proposed.navigation_target,
                    semantic_meta=getattr(proposed, "semantic_meta", None),
                )
                return GatewayQueryResponse(
                    request_id=str(request_id),
                    user_query=req.query,
                    resolved_intent=chain_tool,
                    policy_decision="DENY",
                    explanation=deny_msg,
                    evidence=None,
                    execution_time_ms=elapsed_ms,
                    trace_id=str(trace_id),
                    **enrichments,
                )
            last_validated_args = chain_policy.validated_arguments
            chain_def = tool_registry.get_tool(chain_tool)
            chain_start = time.perf_counter()
            try:
                chain_res = await chain_def.handler(
                    session=session,
                    arguments=chain_policy.validated_arguments,
                    division_scope=user.division_scope,
                    caller_role=user.user_role,
                )
                chain_ms = int((time.perf_counter() - chain_start) * 1000)
                executed_steps.append({
                    "step_index": next_idx,
                    "tool_name": chain_tool,
                    "tool_parameters": chain_policy.validated_arguments,
                    "records_returned_count": chain_res.records_returned_count,
                    "source_record_ids": chain_res.source_record_ids,
                    "execution_time_ms": chain_ms,
                    "tool_result": chain_res,
                    "tool_result_dict": chain_res.to_dict(),
                })
            except EntityNotFoundError as enf:
                chain_ms = int((time.perf_counter() - chain_start) * 1000)
                entity_not_found_errors.append({
                    "step_index": next_idx,
                    "tool_name": chain_tool,
                    "tool_parameters": chain_policy.validated_arguments,
                    "execution_time_ms": chain_ms,
                    "error": str(enf),
                })
            return None

        ctx_active_tab = str((user_context or {}).get("active_tab") or "").lower()
        q_lower_gw = req.query.lower()
        is_clear_filter_query = bool(re.search(r"\b(?:clear|reset|remove)\s+(?:all\s+|the\s+)?filters?\b", q_lower_gw))
        if (
            len(executed_steps) == 1
            and not entity_not_found_errors
            and not is_clear_filter_query
            and executed_steps[0]["tool_name"] == "search_consumer_directory"
        ):
            search_data = executed_steps[0]["tool_result_dict"].get("data") or {}
            unique_cid = search_data.get("selected_consumer_id") if isinstance(search_data, dict) else None
            if unique_cid:
                wants_path = ctx_active_tab in ("topology", "supplypath") or any(
                    k in q_lower_gw for k in ("supply path", "hierarchy", "upstream", "feeder", "substation", "topology", "trace")
                )
                wants_outage = any(
                    k in q_lower_gw for k in (
                        "outage", "power cut", "no power", "upstream outage", "interrupted",
                        "power is off", "power off", "lights out", "blackout",
                        "has electricity", "have electricity", "have power", "has power",
                        "supply disruption", "verify supply", "power supply", "electricity",
                    )
                )
                if wants_path:
                    deny_resp = await _execute_chained_step("get_consumer_upstream_hierarchy", {"customer_id": unique_cid})
                    if deny_resp is not None:
                        return deny_resp
                if wants_outage and len(executed_steps) < MAX_TOOL_CALLS_PER_TURN and not any(
                    st["tool_name"] == "get_consumer_outage_status" for st in executed_steps
                ):
                    deny_resp = await _execute_chained_step("get_consumer_outage_status", {"customer_id": unique_cid})
                    if deny_resp is not None:
                        return deny_resp

        if (
            len(executed_steps) == 1
            and not entity_not_found_errors
            and not is_clear_filter_query
            and executed_steps[0]["tool_name"] == "get_work_order_details"
        ):
            wo_data = executed_steps[0]["tool_result_dict"].get("data") or {}
            wos_list = wo_data.get("work_orders") if isinstance(wo_data, dict) else None
            if isinstance(wos_list, list) and wos_list and not wo_data.get("work_order"):
                asks_first_explain = bool(
                    re.search(r"\b(?:first|top|1st|latest|oldest|urgent)\b", q_lower_gw)
                    and any(k in q_lower_gw for k in ("why", "still open", "open", "explain", "inspect", "outage", "detail"))
                )
                if asks_first_explain:
                    wo0 = next((w for w in wos_list if str(w.get("status") or "").upper() not in ("COMPLETED", "CLOSED")), wos_list[0])
                    if isinstance(wo0, dict) and wo0.get("work_order_id"):
                        wo_data["selected_work_order_id"] = wo0["work_order_id"]
                        out0 = wo0.get("outage_id")
                        if out0 and str(out0).upper() != "UNLINKED":
                            deny_resp = await _execute_chained_step("get_outage_details", {"outage_id": str(out0)})
                            if deny_resp is not None:
                                return deny_resp

        # Step 5: Evidence Synthesis (Single-Step vs Bounded Multi-Step)
        sem_meta = getattr(proposed, "semantic_meta", None)
        if len(executed_steps) == 1 and not entity_not_found_errors:
            only = executed_steps[0]
            resolved_intent = only["tool_name"]
            combined_evidence = only["tool_result_dict"]
            grounded: GroundedResponse = await _invoke_llm_synthesis(
                llm_service.synthesize_response,
                user_query=req.query,
                tool_name=only["tool_name"],
                tool_result=only["tool_result_dict"],
                user_context=user_context,
                semantic_meta=sem_meta,
            )
            explanation_text = grounded.explanation
        else:
            step_payloads = [
                {"tool_name": st["tool_name"], "tool_result": st["tool_result_dict"]}
                for st in executed_steps
            ]
            grounded = await _invoke_llm_synthesis(
                llm_service.synthesize_multi_step_response,
                user_query=req.query,
                step_results=step_payloads,
                user_context=user_context,
                semantic_meta=sem_meta,
            )
            explanation_text = grounded.explanation
            if entity_not_found_errors:
                err_notes = "; ".join(
                    f"{e['tool_name']}: {_sanitize_client_error(Exception(e['error']), 'Requested entity was not found in authorized records.')}"
                    for e in entity_not_found_errors
                )
                explanation_text += f"\n\n[Partial lookup note: {err_notes}]"
            primary_dict = dict(executed_steps[0]["tool_result_dict"])
            all_ids: List[str] = []
            for st in executed_steps:
                for sid in st["source_record_ids"]:
                    if sid not in all_ids:
                        all_ids.append(sid)
            total_records = sum(st["records_returned_count"] for st in executed_steps)
            combined_evidence = {
                **primary_dict,
                "records_returned_count": total_records,
                "source_record_ids": all_ids,
                "tools_used": [st["tool_name"] for st in executed_steps],
                "steps": [
                    {
                        "step_index": st["step_index"],
                        "tool_name": st["tool_name"],
                        "arguments": st["tool_parameters"],
                        "result": st["tool_result_dict"],
                    }
                    for st in executed_steps
                ],
                "summary": " | ".join(
                    str(st["tool_result_dict"].get("summary") or st["tool_name"])
                    for st in executed_steps
                ),
            }
            resolved_intent = "+".join(st["tool_name"] for st in executed_steps)

        total_ms = int((time.perf_counter() - start_time) * 1000)

        # Step 6: Persist parent audit and child traces with failure durability
        tool_traces_payload: List[Dict[str, Any]] = []
        primary_trace_id: Optional[uuid.UUID] = None
        try:
            await audit_repo.log_gateway_query(
                request_id=request_id,
                session_id=req.session_id,
                user_id=user.user_id,
                user_role=user.user_role,
                division_scope=user.division_scope,
                raw_user_query=sanitized_query,
                resolved_intent=resolved_intent,
                overall_policy_decision="PERMIT",
                overall_status="SUCCESS",
                total_execution_time_ms=total_ms,
            )
            for st in executed_steps:
                tid = await audit_repo.log_tool_trace(
                    request_id=request_id,
                    step_index=st["step_index"],
                    tool_name=st["tool_name"],
                    tool_parameters=st["tool_parameters"],
                    tool_policy_decision="PERMIT",
                    execution_status="SUCCESS",
                    records_returned_count=st["records_returned_count"],
                    source_record_ids=st["source_record_ids"],
                    execution_time_ms=st["execution_time_ms"],
                )
                if primary_trace_id is None:
                    primary_trace_id = tid
                tool_traces_payload.append({
                    "trace_id": str(tid),
                    "step_index": st["step_index"],
                    "tool_name": st["tool_name"],
                    "tool_parameters": st["tool_parameters"],
                    "policy_decision": "PERMIT",
                    "execution_status": "SUCCESS",
                    "records_returned_count": st["records_returned_count"],
                    "execution_time_ms": st["execution_time_ms"],
                })
            for err_st in entity_not_found_errors:
                tid = await audit_repo.log_tool_trace(
                    request_id=request_id,
                    step_index=err_st["step_index"],
                    tool_name=err_st["tool_name"],
                    tool_parameters=err_st["tool_parameters"],
                    tool_policy_decision="PERMIT",
                    execution_status="ERROR",
                    execution_time_ms=err_st["execution_time_ms"],
                    error_details=err_st["error"],
                )
                tool_traces_payload.append({
                    "trace_id": str(tid),
                    "step_index": err_st["step_index"],
                    "tool_name": err_st["tool_name"],
                    "tool_parameters": err_st["tool_parameters"],
                    "policy_decision": "PERMIT",
                    "execution_status": "ERROR",
                    "execution_time_ms": err_st["execution_time_ms"],
                    "error_details": err_st["error"],
                })
        except Exception:
            logger.exception("Audit durability failure while logging tool execution for request_id=%s", request_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit durability failure: Unable to persist governance audit log.",
            )

        tools_used = [st["tool_name"] for st in executed_steps]
        enrichments = build_structured_enrichments(
            tool_name=executed_steps[0]["tool_name"],
            evidence_dict=combined_evidence,
            policy_decision="PERMIT",
            explanation=explanation_text,
            user=user,
            request_id=request_id,
            trace_id=primary_trace_id,
            execution_time_ms=total_ms,
            tools_used=tools_used,
            tool_traces=tool_traces_payload,
            user_context=user_context,
            user_query=req.query,
            navigation_target=proposed.navigation_target,
            semantic_meta=sem_meta,
        )
        await _resolve_visualization_area_name(session, enrichments.get("visualization"), user)
        return GatewayQueryResponse(
            request_id=str(request_id),
            user_query=req.query,
            resolved_intent=resolved_intent,
            policy_decision="PERMIT",
            explanation=explanation_text,
            evidence=combined_evidence,
            execution_time_ms=total_ms,
            trace_id=str(primary_trace_id) if primary_trace_id else None,
            **enrichments,
        )

    except AmbiguousEntityError as amb:
        total_ms = int((time.perf_counter() - start_time) * 1000)
        try:
            await audit_repo.log_gateway_query(
                request_id=request_id,
                session_id=req.session_id,
                user_id=user.user_id,
                user_role=user.user_role,
                division_scope=user.division_scope,
                raw_user_query=sanitized_query,
                resolved_intent=last_tool_name,
                overall_policy_decision="PERMIT",
                overall_status="SUCCESS",
                total_execution_time_ms=total_ms,
            )
            trace_id = await audit_repo.log_tool_trace(
                request_id=request_id,
                step_index=last_step_index,
                tool_name=last_tool_name,
                tool_parameters=last_validated_args,
                tool_policy_decision="PERMIT",
                execution_status="SUCCESS",
                records_returned_count=len(amb.candidates),
                source_record_ids=[str(c.get("canonical_id")) for c in amb.candidates if c.get("canonical_id")],
                execution_time_ms=total_ms,
            )
        except Exception:
            logger.exception("Audit durability failure while logging ambiguous entity clarification for request_id=%s", request_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit durability failure: Unable to log entity clarification.",
            )
        amb_meta = {
            **(getattr(proposed, "semantic_meta", None) or {}),
            "is_ambiguous_entity": True,
            "needs_clarification": True,
            "ambiguous_entity_type": amb.entity_type,
            "ambiguous_candidates": amb.candidates,
        }
        enrichments = build_structured_enrichments(
            tool_name=last_tool_name,
            evidence_dict=None,
            policy_decision="PERMIT",
            explanation=str(amb),
            user=user,
            request_id=request_id,
            trace_id=trace_id,
            execution_time_ms=total_ms,
            user_context=user_context,
            user_query=req.query,
            semantic_meta=amb_meta,
        )
        return GatewayQueryResponse(
            request_id=str(request_id),
            user_query=req.query,
            resolved_intent=last_tool_name,
            policy_decision="PERMIT",
            explanation=str(amb),
            evidence={"candidates": amb.candidates, "entity_type": amb.entity_type},
            execution_time_ms=total_ms,
            trace_id=str(trace_id),
            **enrichments,
        )

    except (DivisionAccessDeniedError, PermissionError) as e:
        total_ms = int((time.perf_counter() - start_time) * 1000)
        trace_id = await _persist_denial_audit(
            audit_repo=audit_repo,
            request_id=request_id,
            req=req,
            user=user,
            sanitized_query=sanitized_query,
            resolved_intent=last_tool_name,
            denial_reason=str(e),
            prior_steps=executed_steps,
            denied_step_index=last_step_index,
            denied_tool_name=last_tool_name,
            denied_tool_params=last_validated_args,
            total_ms=total_ms,
        )
        deny_prefix = (
            "Query blocked by Gateway Policy"
            if isinstance(e, PermissionError)
            else "Cross-division access violation"
        )
        deny_expl = f"{deny_prefix}: {str(e)}"
        enrichments = build_structured_enrichments(
            tool_name=last_tool_name,
            evidence_dict=None,
            policy_decision="DENY",
            explanation=deny_expl,
            user=user,
            request_id=request_id,
            trace_id=trace_id,
            execution_time_ms=total_ms,
            user_context=user_context,
            user_query=req.query,
            semantic_meta=getattr(proposed, "semantic_meta", None),
        )
        return GatewayQueryResponse(
            request_id=str(request_id),
            user_query=req.query,
            resolved_intent=last_tool_name,
            policy_decision="DENY",
            explanation=deny_expl,
            evidence=None,
            execution_time_ms=total_ms,
            trace_id=str(trace_id),
            **enrichments,
        )

    except EntityNotFoundError as e:
        total_ms = int((time.perf_counter() - start_time) * 1000)
        try:
            await audit_repo.log_gateway_query(
                request_id=request_id,
                session_id=req.session_id,
                user_id=user.user_id,
                user_role=user.user_role,
                division_scope=user.division_scope,
                raw_user_query=sanitized_query,
                resolved_intent=last_tool_name,
                overall_policy_decision="PERMIT",
                overall_status="FAILED",
                error_summary=str(e),
                total_execution_time_ms=total_ms,
            )
            trace_id = await audit_repo.log_tool_trace(
                request_id=request_id,
                step_index=last_step_index,
                tool_name=last_tool_name,
                tool_parameters=last_validated_args,
                tool_policy_decision="PERMIT",
                execution_status="ERROR",
                execution_time_ms=total_ms,
                error_details=str(e),
            )
        except Exception:
            logger.exception("Audit durability failure while logging entity lookup failure for request_id=%s", request_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit durability failure: Unable to log entity lookup failure.",
            )
        safe_enf = _sanitize_client_error(e, "Requested entity was not found in authorized records.")
        enrichments = build_structured_enrichments(
            tool_name=last_tool_name,
            evidence_dict=None,
            policy_decision="PERMIT",
            explanation=f"Entity lookup failure: {safe_enf}",
            user=user,
            request_id=request_id,
            trace_id=trace_id,
            execution_time_ms=total_ms,
            user_context=user_context,
            user_query=req.query,
            semantic_meta=getattr(proposed, "semantic_meta", None),
        )
        return GatewayQueryResponse(
            request_id=str(request_id),
            user_query=req.query,
            resolved_intent=last_tool_name,
            policy_decision="PERMIT",
            explanation=f"Entity lookup failure: {safe_enf}",
            evidence=None,
            execution_time_ms=total_ms,
            trace_id=str(trace_id),
            **enrichments,
        )

    except Exception as e:
        total_ms = int((time.perf_counter() - start_time) * 1000)
        logger.exception("Internal gateway execution error for request_id=%s tool=%s", request_id, last_tool_name)
        safe_err_name = type(e).__name__
        try:
            await session.rollback()
            await audit_repo.log_gateway_query(
                request_id=request_id,
                session_id=req.session_id,
                user_id=user.user_id,
                user_role=user.user_role,
                division_scope=user.division_scope,
                raw_user_query=sanitized_query,
                resolved_intent=last_tool_name,
                overall_policy_decision="PERMIT",
                overall_status="FAILED",
                error_summary=safe_err_name,
                total_execution_time_ms=total_ms,
            )
            trace_id = await audit_repo.log_tool_trace(
                request_id=request_id,
                step_index=last_step_index,
                tool_name=last_tool_name,
                tool_parameters=last_validated_args,
                tool_policy_decision="PERMIT",
                execution_status="ERROR",
                execution_time_ms=total_ms,
                error_details=safe_err_name,
            )
        except Exception:
            logger.exception("Audit durability failure while logging internal error for request_id=%s", request_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit durability failure: Unable to persist internal error audit record.",
            )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal gateway error: Unable to complete the request safely.",
        )
