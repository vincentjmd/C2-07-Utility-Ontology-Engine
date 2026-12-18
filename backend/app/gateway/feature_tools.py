"""Feature-Specific Read-Only Gateway Tools (Phase 2 Completion).

Implements bounded, parameterized, role-scoped read-only tools grounded in the
existing five logical PostgreSQL schemas (network_gis, cis, oms, wfm, audit):
1. get_dashboard_kpis     — Grid inventory, operational counts, IEEE 1366 indices
2. get_work_order_details — WFM work orders joined with OMS outages
3. get_complaint_details  — CIS complaint dockets (PII-minimized for CS)
4. search_consumer_directory — Contextual CIS directory search & supply summary
5. get_audit_analytics    — Audit log summary, denials, and trace inspection
6. get_system_provenance  — Logical PostgreSQL schema health & row counts
"""

from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, List, Literal, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.schemas.range_filter import (
    build_sql_range_clauses,
    format_bounds_label,
    normalize_consumer_identifier,
)
from backend.app.repositories.audit_repository import AuditRepository
from backend.app.repositories.network_repository import (
    DivisionAccessDeniedError,
    EntityNotFoundError,
)


DivisionLiteral = Literal[
    "ALL",
    "All Divisions",
    "North",
    "South",
    "Central",
    "VISAKHAPATNAM-NORTH",
    "VISAKHAPATNAM-SOUTH",
    "VISAKHAPATNAM-CENTRAL",
]

_DIV_ALIAS_MAP: Dict[str, str] = {
    "ALL": "ALL",
    "ALL DIVISIONS": "ALL",
    "NORTH": "VISAKHAPATNAM-NORTH",
    "SOUTH": "VISAKHAPATNAM-SOUTH",
    "CENTRAL": "VISAKHAPATNAM-CENTRAL",
    "VISAKHAPATNAM-NORTH": "VISAKHAPATNAM-NORTH",
    "VISAKHAPATNAM-SOUTH": "VISAKHAPATNAM-SOUTH",
    "VISAKHAPATNAM-CENTRAL": "VISAKHAPATNAM-CENTRAL",
}


def _normalize_division_token(val: Optional[str]) -> str:
    cleaned = (val or "ALL").strip().upper()
    return _DIV_ALIAS_MAP.get(cleaned, cleaned)


def _resolve_effective_division(
    requested_division: Optional[str],
    caller_division_scope: str,
) -> str:
    """Enforce division isolation: cross-division requests fail closed."""
    caller_norm = _normalize_division_token(caller_division_scope)
    if requested_division:
        target = _normalize_division_token(requested_division)
        if caller_norm != "ALL" and target != caller_norm:
            raise DivisionAccessDeniedError(
                f"Access denied: Requested division '{target}' is outside your authorized "
                f"division scope '{caller_norm}'."
            )
        return target
    return caller_norm


# -----------------------------------------------------------------------------
# Strict Pydantic Argument Models (extra="forbid")
# -----------------------------------------------------------------------------

def _apply_temporal_range_args(
    col_expr: str,
    arguments: Dict[str, Any],
    where_clauses: List[str],
    params: Dict[str, Any],
    prefix: str,
) -> Optional[str]:
    """Append parameterized datetime or time-of-day SQL predicates and return human label if active."""
    r_start = arguments.get("start_date")
    r_end = arguments.get("end_date")
    r_tfrom = arguments.get("time_from")
    r_tto = arguments.get("time_to")
    r_sincl = bool(arguments.get("start_inclusive", True))
    r_eincl = bool(arguments.get("end_inclusive", True))
    r_tz = str(arguments.get("timezone") or "Asia/Kolkata")
    if r_tfrom or r_tto:
        cl, rp = build_sql_range_clauses(
            col_expr, kind="time_of_day",
            lower_bound=r_tfrom, upper_bound=r_tto,
            lower_inclusive=r_sincl, upper_inclusive=r_eincl,
            tz_name=r_tz, prefix=prefix,
        )
        where_clauses.extend(cl)
        params.update(rp)
        return format_bounds_label(kind="time_of_day", lower_bound=r_tfrom, upper_bound=r_tto, lower_inclusive=r_sincl, upper_inclusive=r_eincl)
    if r_start or r_end:
        cl, rp = build_sql_range_clauses(
            col_expr, kind="datetime",
            lower_bound=r_start, upper_bound=r_end,
            lower_inclusive=r_sincl, upper_inclusive=r_eincl,
            tz_name=r_tz, prefix=prefix,
        )
        where_clauses.extend(cl)
        params.update(rp)
        return format_bounds_label(kind="datetime", lower_bound=r_start, upper_bound=r_end, lower_inclusive=r_sincl, upper_inclusive=r_eincl)
    return None


class GetDashboardKpisParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    division: Optional[DivisionLiteral] = Field(
        None,
        description="Optional target division; defaults to caller authorized scope.",
    )
    focus: Optional[
        Literal[
            "overview",
            "inventory",
            "outages",
            "reliability",
            "work_orders",
            "complaints",
            "categories",
        ]
    ] = Field(None, description="Optional KPI focus area.")
    status_filter: Optional[Literal["ACTIVE", "RESTORED", "ALL"]] = Field(
        None,
        description="Optional outage status filter ('ACTIVE', 'RESTORED', or 'ALL').",
    )


class GetWorkOrderDetailsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_order_id: Optional[str] = Field(
        None, description="Specific Work Order ID (e.g. 'WO-VSP-0001' or 'WO-CONFLICT-01')."
    )
    outage_id: Optional[str] = Field(
        None, description="Optional Outage ID to find linked work orders."
    )
    transformer_id: Optional[str] = Field(
        None, description="Optional Transformer ID (e.g. 'DTS-VSP-0092' or 'TR-0092') to check linked outages and crews."
    )
    division: Optional[DivisionLiteral] = Field(
        None, description="Optional target division filter."
    )
    status_filter: Optional[
        Literal["CREATED", "ASSIGNED", "EN_ROUTE", "ON_SITE", "COMPLETED", "OPEN"]
    ] = Field(None, description="Optional work order status filter.")
    priority: Optional[
        Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    ] = Field(None, description="Optional work order priority filter.")
    locality: Optional[str] = Field(
        None, description="Optional locality filter for work orders."
    )
    search: Optional[str] = Field(
        None, description="Optional partial work order, outage, feeder, or asset search text."
    )
    start_date: Optional[str] = Field(None, description="Optional ISO start date/datetime on source_updated_at.")
    end_date: Optional[str] = Field(None, description="Optional ISO end date/datetime on source_updated_at.")
    start_inclusive: bool = Field(True, description="True for >= start_date, False for exclusive >.")
    end_inclusive: bool = Field(True, description="True for <= end_date, False for exclusive <.")
    time_from: Optional[str] = Field(None, description="Optional local time-of-day lower bound ('HH:MM').")
    time_to: Optional[str] = Field(None, description="Optional local time-of-day upper bound ('HH:MM').")
    timezone: str = Field("Asia/Kolkata", description="Timezone for date/time range filtering.")
    range_operation: Optional[Literal["count", "list", "comparison", "minimum", "maximum", "min_max", "distribution"]] = Field(None, description="Optional range operation.")


class GetComplaintDetailsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    complaint_id: Optional[str] = Field(
        None, description="Specific Complaint ID (e.g. 'CMP-VSP-00001')."
    )
    customer_id: Optional[str] = Field(
        None, description="Optional Consumer ID to filter complaints."
    )
    division: Optional[DivisionLiteral] = Field(
        None, description="Optional target division filter."
    )
    status_filter: Optional[
        Literal["REGISTERED", "ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED", "CLOSED", "OPEN"]
    ] = Field(None, description="Optional complaint status filter.")
    category: Optional[
        Literal["NO_POWER", "VOLTAGE_FLUCTUATION", "SPARKING", "BILLING"]
    ] = Field(None, description="Optional complaint category filter.")
    locality: Optional[str] = Field(
        None, description="Optional locality filter for complaint dockets."
    )
    search: Optional[str] = Field(
        None, description="Optional search text for complaint ID, consumer ID, or complaint text."
    )
    start_date: Optional[str] = Field(None, description="Optional ISO start date/datetime on complaint_created_at.")
    end_date: Optional[str] = Field(None, description="Optional ISO end date/datetime on complaint_created_at.")
    start_inclusive: bool = Field(True, description="True for >= start_date, False for exclusive >.")
    end_inclusive: bool = Field(True, description="True for <= end_date, False for exclusive <.")
    time_from: Optional[str] = Field(None, description="Optional local time-of-day lower bound ('HH:MM').")
    time_to: Optional[str] = Field(None, description="Optional local time-of-day upper bound ('HH:MM').")
    timezone: str = Field("Asia/Kolkata", description="Timezone for date/time range filtering.")
    range_operation: Optional[Literal["count", "list", "comparison", "minimum", "maximum", "min_max", "distribution"]] = Field(None, description="Optional range operation.")


class SearchConsumerDirectoryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Optional[str] = Field(
        None, description="Optional ID, meter number, or partial search text."
    )
    division: Optional[DivisionLiteral] = Field(
        None, description="Optional division filter."
    )
    locality: Optional[str] = Field(
        None, description="Optional locality filter (e.g. 'Siripuram', 'Madhurawada')."
    )
    connection_status: Optional[
        Literal["CONNECTED", "PENDING_POLE_ALLOCATION", "DISCONNECTED_DEFAULT"]
    ] = Field(None, description="Optional physical service connection status filter.")
    supply_status: Optional[
        Literal[
            "UPSTREAM_OUTAGE_DETECTED",
            "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED",
            "NOT_ENERGIZED_NOT_APPLICABLE",
        ]
    ] = Field(None, description="Optional derived upstream supply condition filter.")
    limit: int = Field(10, ge=1, le=25, description="Maximum sample accounts to return.")
    match_mode: Optional[Literal["exact", "contains"]] = Field(
        None,
        description="Identifier matching mode: default exact equality on canonical/normalized consumer numbers; 'contains' ONLY when explicitly requesting substring matches across IDs.",
    )
    min_load_kw: Optional[float] = Field(None, description="Optional lower bound for sanctioned_load_kw.")
    max_load_kw: Optional[float] = Field(None, description="Optional upper bound for sanctioned_load_kw.")
    min_inclusive: bool = Field(True, description="True for >= min_load_kw, False for exclusive >.")
    max_inclusive: bool = Field(True, description="True for <= max_load_kw, False for exclusive <.")
    start_date: Optional[str] = Field(None, description="Optional ISO start date/datetime on source_updated_at.")
    end_date: Optional[str] = Field(None, description="Optional ISO end date/datetime on source_updated_at.")
    start_inclusive: bool = Field(True, description="True for >= start_date, False for exclusive >.")
    end_inclusive: bool = Field(True, description="True for <= end_date, False for exclusive <.")
    range_operation: Optional[Literal["count", "list", "comparison", "minimum", "maximum", "min_max", "distribution"]] = Field(None, description="Optional range operation.")


class GetAuditAnalyticsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: Optional[str] = Field(
        None, description="Optional gateway audit UUIDv4 or hex prefix (e.g. 'd4f19e8e') to inspect traces."
    )
    overall_status: Optional[Literal["SUCCESS", "DENIED", "FAILED"]] = Field(
        None, description="Filter by execution status."
    )
    policy_decision: Optional[Literal["PERMIT", "DENY"]] = Field(
        None, description="Filter by policy decision."
    )
    user_role: Optional[
        Literal["control_room", "field_engineer", "customer_service", "auditor"]
    ] = Field(None, description="Optional caller role filter.")
    user_id: Optional[str] = Field(
        None, description="Optional caller user_id filter."
    )
    search: Optional[str] = Field(
        None, description="Optional search text over request_id, raw query, resolved intent, or reason."
    )
    time_hint: Optional[str] = Field(
        None, description="Optional local time expression such as '4:50 PM' or '16:50'."
    )
    failure_stage: Optional[Literal["planner", "tool_execution", "all"]] = Field(
        None, description="Optional filter distinguishing LLM planner failures vs post-permit tool failures."
    )
    candidate_index: Optional[int] = Field(
        None, ge=1, le=5, description="Optional 1-based ordinal index among candidate audit records."
    )
    limit: int = Field(10, ge=1, le=25, description="Maximum recent entries to return.")
    start_date: Optional[str] = Field(None, description="Optional ISO start date/datetime on retrieved_at.")
    end_date: Optional[str] = Field(None, description="Optional ISO end date/datetime on retrieved_at.")
    start_inclusive: bool = Field(True, description="True for >= start_date, False for exclusive >.")
    end_inclusive: bool = Field(True, description="True for <= end_date, False for exclusive <.")
    time_from: Optional[str] = Field(None, description="Optional local time-of-day lower bound ('HH:MM').")
    time_to: Optional[str] = Field(None, description="Optional local time-of-day upper bound ('HH:MM').")
    timezone: str = Field("Asia/Kolkata", description="Timezone for date/time range filtering.")
    min_exec_ms: Optional[float] = Field(None, description="Optional lower bound on total_execution_time_ms.")
    max_exec_ms: Optional[float] = Field(None, description="Optional upper bound on total_execution_time_ms.")
    min_inclusive: bool = Field(True, description="True for >= min_exec_ms, False for exclusive >.")
    max_inclusive: bool = Field(True, description="True for <= max_exec_ms, False for exclusive <.")
    range_operation: Optional[Literal["count", "list", "comparison", "minimum", "maximum", "min_max", "distribution"]] = Field(None, description="Optional range operation.")


class GetSystemProvenanceParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_name: Optional[
        Literal["network_gis", "cis", "oms", "wfm", "audit"]
    ] = Field(None, description="Optional logical PostgreSQL schema filter.")


# -----------------------------------------------------------------------------
# Tool Handlers
# -----------------------------------------------------------------------------

async def handle_get_dashboard_kpis(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
):
    from backend.app.gateway.tool_registry import ToolExecutionResult

    scope = _resolve_effective_division(arguments.get("division"), division_scope)
    focus = arguments.get("focus") or "overview"
    raw_status_filter = arguments.get("status_filter")
    status_filter = str(raw_status_filter).strip().upper() if raw_status_filter else None
    params: Dict[str, Any] = {"scope": scope}
    div_where = "WHERE (:scope = 'ALL' OR division_id = :scope)"
    div_and = "AND (:scope = 'ALL' OR division_id = :scope)"

    act_out = (await session.execute(text(f"SELECT count(*) FROM oms.outage WHERE status = 'ACTIVE' {div_and};"), params)).scalar() or 0
    res_out = (await session.execute(text(f"SELECT count(*) FROM oms.outage WHERE status = 'RESTORED' {div_and};"), params)).scalar() or 0
    act_cmp = (await session.execute(text(f"SELECT count(*) FROM cis.complaint WHERE status IN ('REGISTERED', 'IN_PROGRESS') {div_and};"), params)).scalar() or 0
    tot_cmp = (await session.execute(text(f"SELECT count(*) FROM cis.complaint {div_where};"), params)).scalar() or 0
    consumers_cnt = (await session.execute(text(f"SELECT count(*) FROM cis.consumer {div_where};"), params)).scalar() or 0
    pending_cnt = (await session.execute(text(f"SELECT count(*) FROM cis.service_connection WHERE pole_id IS NULL {div_and};"), params)).scalar() or 0

    cat_rows = (await session.execute(text(f"SELECT consumer_category, count(*) FROM cis.consumer {div_where} GROUP BY consumer_category;"), params)).fetchall()
    categories = {r[0]: int(r[1]) for r in cat_rows}

    if caller_role == "customer_service":
        data = {
            "division_scope": scope,
            "focus": focus,
            "operational_status": {
                "active_outages": int(act_out),
                "restored_outages": int(res_out),
                "total_outages": int(act_out + res_out),
                "active_complaints": int(act_cmp),
                "total_complaints": int(tot_cmp),
            },
            "consumer_summary": {
                "total_consumers": int(consumers_cnt),
                "pending_pole_allocation": int(pending_cnt),
                "categories": categories,
            },
            "data_minimization_note": "GIS asset inventories and IEEE technical network metrics are withheld for customer_service role.",
        }
        summary = (
            f"Operational KPIs ({scope}): {act_out} active outages, {res_out} restored outages, "
            f"{act_cmp} open complaints out of {tot_cmp} total, {consumers_cnt:,} consumer accounts "
            f"({pending_cnt} pending pole allocation)."
        )
        return ToolExecutionResult(
            data=data,
            records_returned_count=int(act_out + res_out + tot_cmp),
            source_record_ids=[scope],
            summary=summary,
        )

    subs_cnt = (await session.execute(text(f"SELECT count(*) FROM network_gis.substation {div_where};"), params)).scalar() or 0
    fdr_cnt = (await session.execute(text(f"SELECT count(*) FROM network_gis.feeder {div_where};"), params)).scalar() or 0
    dts_cnt = (await session.execute(text(f"SELECT count(*) FROM network_gis.transformer {div_where};"), params)).scalar() or 0
    pole_cnt = (await session.execute(text(f"SELECT count(*) FROM network_gis.pole {div_where};"), params)).scalar() or 0
    open_wo = (await session.execute(text(f"SELECT count(*) FROM wfm.work_order WHERE status != 'COMPLETED' {div_and};"), params)).scalar() or 0
    comp_wo = (await session.execute(text(f"SELECT count(*) FROM wfm.work_order WHERE status = 'COMPLETED' {div_and};"), params)).scalar() or 0
    conflicts = (
        await session.execute(
            text(
                "SELECT count(*) FROM oms.outage o JOIN wfm.work_order w ON o.outage_id = w.outage_id "
                "WHERE o.status = 'RESTORED' AND w.status = 'ON_SITE' AND (:scope = 'ALL' OR o.division_id = :scope);"
            ),
            params,
        )
    ).scalar() or 0

    ieee_row = (
        await session.execute(
            text(
                """
                WITH outage_impact AS (
                    SELECT o.outage_id, o.status,
                           EXTRACT(EPOCH FROM (o.restoration_at - o.outage_start_at)) / 60.0 AS duration_min,
                           COUNT(DISTINCT sc.customer_id) AS impacted_customers
                    FROM oms.outage o
                    LEFT JOIN network_gis.pole p ON p.transformer_id = o.affected_transformer_id
                    LEFT JOIN cis.service_connection sc ON sc.pole_id = p.pole_id
                    WHERE (:scope = 'ALL' OR o.division_id = :scope)
                    GROUP BY o.outage_id, o.status, o.restoration_at, o.outage_start_at
                )
                SELECT COALESCE(SUM(CASE WHEN status = 'RESTORED' THEN impacted_customers ELSE 0 END), 0),
                       COALESCE(SUM(CASE WHEN status = 'RESTORED' AND duration_min IS NOT NULL THEN duration_min * impacted_customers ELSE 0 END), 0.0)
                FROM outage_impact;
                """
            ),
            params,
        )
    ).fetchone()
    res_cust_int = float(ieee_row[0] if ieee_row else 0.0)
    tot_cust_min = float(ieee_row[1] if ieee_row else 0.0)
    served = (
        await session.execute(
            text(
                "SELECT count(DISTINCT c.customer_id) FROM cis.consumer c "
                "JOIN cis.service_connection sc ON c.customer_id = sc.customer_id "
                "WHERE sc.pole_id IS NOT NULL AND (:scope = 'ALL' OR c.division_id = :scope);"
            ),
            params,
        )
    ).scalar() or 0
    denom = max(int(served), 1)
    saifi = round(res_cust_int / denom, 3)
    saidi = round(tot_cust_min / denom, 2)
    caidi = round(tot_cust_min / max(res_cust_int, 1.0), 2)

    data = {
        "division_scope": scope,
        "focus": focus,
        **({"status_filter": status_filter} if status_filter else {}),
        **(
            {
                "filtered_outages_only": True,
                "excluded_outage_statuses": ["RESTORED"] if status_filter == "ACTIVE" else (["ACTIVE"] if status_filter == "RESTORED" else []),
            }
            if status_filter in ("ACTIVE", "RESTORED")
            else {}
        ),
        "grid_inventory": {
            "substations_count": int(subs_cnt),
            "feeders_count": int(fdr_cnt),
            "transformers_count": int(dts_cnt),
            "poles_count": int(pole_cnt),
            "consumers_count": int(consumers_cnt),
            "pending_pole_allocation": int(pending_cnt),
        },
        "operational_status": {
            "active_outages": int(act_out),
            "restored_outages": int(res_out),
            "total_outages": int(act_out + res_out),
            "open_work_orders": int(open_wo),
            "completed_work_orders": int(comp_wo),
            "active_complaints": int(act_cmp),
            "total_complaints": int(tot_cmp),
            "conflicts_detected": int(conflicts),
        },
        "reliability_indices": {
            "saifi": saifi,
            "saidi": saidi,
            "caidi": caidi,
            "served_customers": denom,
            "restored_customer_interruptions": int(res_cust_int),
            "formula": "IEEE Std 1366 over completed sustained restored outages (CAIDI = SAIDI / SAIFI)",
        },
        "consumer_categories": categories,
    }
    conflict_reason = (
        " (OMS outage marked RESTORED while linked WFM work order remains ON_SITE)"
        if conflicts > 0
        else ""
    )
    if status_filter == "ACTIVE":
        summary = (
            f"Grid Dashboard Active Outages View ({scope}, status_filter=ACTIVE): {act_out} active outage(s) "
            f"({res_out} restored outage(s) excluded by ACTIVE filter)."
        )
    elif status_filter == "RESTORED":
        summary = (
            f"Grid Dashboard Restored Outages View ({scope}, status_filter=RESTORED): {res_out} restored outage(s) "
            f"({act_out} active outage(s) excluded by RESTORED filter)."
        )
    else:
        summary = (
            f"Grid Dashboard KPIs ({scope}): {subs_cnt} substations, {fdr_cnt} feeders, {dts_cnt} transformers, "
            f"{pole_cnt:,} poles, {consumers_cnt:,} consumers. Operational: {act_out} active / {res_out} restored outages, "
            f"{open_wo} open / {comp_wo} completed work orders, {act_cmp} active complaints, {conflicts} OMS/WFM conflict(s){conflict_reason}. "
            f"Reliability (IEEE 1366 synthetic): SAIFI={saifi}, SAIDI={saidi} min, CAIDI={caidi} min "
            f"(CAIDI = SAIDI / SAIFI: avg restoration time per interrupted customer; when SAIFI < 1.0, CAIDI exceeds circle-wide SAIDI)."
        )
    return ToolExecutionResult(
        data=data,
        records_returned_count=int(act_out) if status_filter == "ACTIVE" else (int(res_out) if status_filter == "RESTORED" else int(act_out + res_out + open_wo + comp_wo)),
        source_record_ids=[scope],
        summary=summary,
    )


async def handle_get_work_order_details(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    **kwargs,
):
    from backend.app.gateway.tool_registry import ToolExecutionResult

    wo_id = arguments.get("work_order_id")
    outage_id = arguments.get("outage_id")
    transformer_id = arguments.get("transformer_id")
    status_filter = arguments.get("status_filter")
    scope = _resolve_effective_division(arguments.get("division"), division_scope)

    if transformer_id:
        from backend.app.gateway.tool_registry import _resolve_canonical_entity

        canon_tid, _ = await _resolve_canonical_entity(
            session,
            entity_type="transformer",
            raw_identifier=transformer_id,
            division_scope=division_scope,
            caller_role=kwargs.get("caller_role", "control_room"),
        )
        t_row = (
            await session.execute(
                text(
                    "SELECT transformer_id, transformer_code, division_id, status "
                    "FROM network_gis.transformer "
                    "WHERE transformer_id = :tid;"
                ),
                {"tid": canon_tid},
            )
        ).mappings().first()
        if not t_row:
            raise EntityNotFoundError(f"Transformer '{transformer_id}' not found.")
        o_rows = (
            await session.execute(
                text(
                    """
                    SELECT o.outage_id, o.status AS outage_status, o.cause_code, o.outage_start_at, o.restoration_at,
                           w.work_order_id, w.status AS work_order_status, w.restoration_status, w.assigned_crew_id, w.priority
                    FROM oms.outage o
                    LEFT JOIN wfm.work_order w ON o.outage_id = w.outage_id
                    WHERE o.affected_transformer_id = :canon_tid
                    ORDER BY CASE WHEN o.status = 'ACTIVE' THEN 0 ELSE 1 END, o.outage_start_at DESC;
                    """
                ),
                {"canon_tid": canon_tid},
            )
        ).mappings().all()
        items = []
        active_outages = []
        for r in o_rows:
            item = {
                "outage_id": r["outage_id"],
                "outage_status": r["outage_status"],
                "cause_code": r["cause_code"],
                "work_order_id": r["work_order_id"],
                "status": r["work_order_status"],
                "restoration_status": r["restoration_status"],
                "assigned_crew_id": r["assigned_crew_id"],
                "priority": r["priority"],
                "affected_transformer_id": canon_tid,
                "division_id": t_row["division_id"],
            }
            items.append(item)
            if r["outage_status"] == "ACTIVE":
                active_outages.append(item)
        if not items:
            summary = (
                f"Transformer '{t_row['transformer_code']}' ({canon_tid}, {t_row['division_id']}) has no active or "
                f"historical OMS outage incidents and no assigned repair work order."
            )
        elif active_outages:
            a0 = active_outages[0]
            crew_part = (
                f"work order '{a0['work_order_id']}' (status: {a0['status']}, crew: {a0['assigned_crew_id']})"
                if a0["work_order_id"]
                else "no assigned crew work order"
            )
            summary = (
                f"Transformer '{t_row['transformer_code']}' ({canon_tid}) has {len(active_outages)} ACTIVE outage(s) "
                f"(e.g. '{a0['outage_id']}', cause '{a0['cause_code']}') with {crew_part}."
            )
        else:
            r0 = items[0]
            summary = (
                f"Transformer '{t_row['transformer_code']}' ({canon_tid}) has NO active outages "
                f"({len(items)} restored/historical outage record(s); latest '{r0['outage_id']}' is {r0['outage_status']}, "
                f"work order '{r0['work_order_id'] or 'N/A'}' status {r0['status'] or 'N/A'})."
            )
        return ToolExecutionResult(
            data={
                "transformer_id": canon_tid,
                "transformer_code": t_row["transformer_code"],
                "division_id": t_row["division_id"],
                "has_active_outage": len(active_outages) > 0,
                "active_outage_count": len(active_outages),
                "total_outage_records": len(items),
                "work_orders": items,
            },
            records_returned_count=len(items) if items else 1,
            source_record_ids=[canon_tid] + [i["work_order_id"] for i in items if i.get("work_order_id")],
            summary=summary,
        )

    if wo_id:
        wo_clean = wo_id.strip().upper()
        base_wo_sql = """
                SELECT w.work_order_id, w.outage_id, w.division_id, w.status, w.restoration_status,
                       w.assigned_crew_id, w.priority, w.source_updated_at,
                       o.status AS outage_status, o.cause_code, o.affected_transformer_id, o.affected_feeder_id,
                       t.transformer_code AS affected_transformer_code, ab.area_name
                FROM wfm.work_order w
                LEFT JOIN oms.outage o ON w.outage_id = o.outage_id
                LEFT JOIN network_gis.transformer t ON o.affected_transformer_id = t.transformer_id
                LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
        """
        # Precedence Tier 1: Exact ID match
        row = (
            await session.execute(
                text(base_wo_sql + " WHERE UPPER(w.work_order_id) = :wo_id;"),
                {"wo_id": wo_clean},
            )
        ).mappings().first()

        # Precedence Tier 2: Normalized numeric suffix when user supplied bare digits (e.g. '0103' or 'WO-0103')
        if not row:
            m_bare_digits = re.fullmatch(r"(?:WO-)?(\d{1,6})", wo_clean)
            if m_bare_digits:
                num_suffix = m_bare_digits.group(1).zfill(4)
                cand_rows = (
                    await session.execute(
                        text(
                            base_wo_sql
                            + " WHERE (:scope = 'ALL' OR w.division_id = :scope) "
                            + "   AND UPPER(w.work_order_id) LIKE :wo_suffix "
                            + " ORDER BY w.work_order_id ASC LIMIT 6;"
                        ),
                        {"scope": scope, "wo_suffix": f"%{num_suffix}"},
                    )
                ).mappings().all()
                if len(cand_rows) == 1:
                    row = cand_rows[0]
                elif len(cand_rows) > 1:
                    cand_dicts = [dict(c) for c in cand_rows[:5]]
                    numbered = "; ".join(f"{i+1}) {c['work_order_id']} ({c['status']}, {c['priority']})" for i, c in enumerate(cand_dicts))
                    return ToolExecutionResult(
                        data={"work_orders": cand_dicts, "candidates": cand_dicts, "total_count": len(cand_rows), "clarification_needed": True},
                        records_returned_count=len(cand_dicts),
                        source_record_ids=[c["work_order_id"] for c in cand_dicts],
                        summary=f"Multiple work orders matched '{wo_clean}': {numbered}. Specify an exact work order ID.",
                    )

        if not row:
            # Disclose closest authorized work order candidates by trailing numeric digits if caller supplied a legacy/mismatched prefix (e.g. WO-VSP-N-0103)
            hint = ""
            m_tail = re.search(r"(\d{3,6})$", wo_clean)
            if m_tail:
                tail_num = m_tail.group(1)
                alt_rows = (
                    await session.execute(
                        text(
                            "SELECT work_order_id, division_id, status FROM wfm.work_order "
                            "WHERE (:scope = 'ALL' OR division_id = :scope) AND UPPER(work_order_id) LIKE :wo_tail "
                            "ORDER BY work_order_id ASC LIMIT 3;"
                        ),
                        {"scope": scope, "wo_tail": f"%{tail_num}"},
                    )
                ).mappings().all()
                if alt_rows:
                    alts = ", ".join(f"{r['work_order_id']} ({r['division_id']}, {r['status']})" for r in alt_rows)
                    hint = f" Closest authorized match(es) by suffix '{tail_num}': {alts}."
            raise EntityNotFoundError(
                f"Work order '{wo_clean}' was not found in wfm.work_order "
                f"(database work order IDs use formats like 'WO-VSP-0100' or 'WO-CONFLICT-01').{hint}"
            )
        caller_norm = _normalize_division_token(division_scope)
        if caller_norm != "ALL" and row["division_id"] != caller_norm:
            raise DivisionAccessDeniedError(
                f"Access denied: Work order '{wo_clean}' belongs to division '{row['division_id']}', "
                f"which is outside your authorized scope '{caller_norm}'."
            )
        conflict_flag = row["outage_status"] == "RESTORED" and row["status"] == "ON_SITE"
        outage_link_status = (
            "RESOLVED_IN_OMS"
            if row["outage_status"]
            else ("UNLINKED" if not row["outage_id"] else "UNRESOLVED_IN_OMS")
        )
        wo_dict = {
            "work_order_id": row["work_order_id"],
            "outage_id": row["outage_id"],
            "outage_link_status": outage_link_status,
            "division_id": row["division_id"],
            "status": row["status"],
            "restoration_status": row["restoration_status"],
            "assigned_crew_id": row["assigned_crew_id"],
            "priority": row["priority"],
            "source_updated_at": row["source_updated_at"].isoformat() if row["source_updated_at"] else None,
            "outage_status": row["outage_status"],
            "cause_code": row["cause_code"],
            "affected_transformer_id": row["affected_transformer_id"],
            "affected_transformer_code": row["affected_transformer_code"],
            "affected_feeder_id": row["affected_feeder_id"],
            "area_name": row["area_name"],
            "has_oms_wfm_conflict": conflict_flag,
        }
        src_ids = [x for x in (row["work_order_id"], row["outage_id"], row["affected_transformer_id"]) if x]
        outage_note = (
            f"linked outage '{row['outage_id']}' ({row['outage_status']})"
            if row["outage_status"]
            else (
                f"referenced outage '{row['outage_id']}' was NOT FOUND in OMS records (work order retrieved independently)"
                if row["outage_id"]
                else "no OMS outage reference recorded on this work order"
            )
        )
        summary = (
            f"Work Order '{row['work_order_id']}' ({row['division_id']}"
            + (f", {row['area_name']}" if row["area_name"] else "")
            + f"): status '{row['status']}', "
            f"restoration stage '{row['restoration_status']}', crew '{row['assigned_crew_id']}', "
            f"priority '{row['priority']}', {outage_note}."
        )
        if conflict_flag:
            summary += " OMS_WFM_STATUS_CONFLICT detected (OMS is RESTORED while WFM crew remains ON_SITE)."
        return ToolExecutionResult(
            data={"work_order": wo_dict, "work_orders": [wo_dict]},
            records_returned_count=1,
            source_record_ids=src_ids,
            summary=summary,
        )

    priority_filter = arguments.get("priority")
    locality_filter = arguments.get("locality")
    search_wo = (arguments.get("search") or "").strip()

    where_clauses = ["(:scope = 'ALL' OR w.division_id = :scope)"]
    params: Dict[str, Any] = {"scope": scope}
    if outage_id:
        where_clauses.append("UPPER(w.outage_id) = :outage_id")
        params["outage_id"] = outage_id.strip().upper()
    if status_filter:
        sf = status_filter.strip().upper()
        if sf == "OPEN":
            where_clauses.append("w.status != 'COMPLETED'")
        else:
            where_clauses.append("w.status = :status_filter")
            params["status_filter"] = sf
    if priority_filter:
        where_clauses.append("UPPER(COALESCE(w.priority, '')) = :priority_filter")
        params["priority_filter"] = str(priority_filter).strip().upper()
    if locality_filter and str(locality_filter).strip().lower() not in ("all", "visakhapatnam"):
        where_clauses.append("LOWER(COALESCE(ab.area_name, '')) = LOWER(:locality_filter)")
        params["locality_filter"] = str(locality_filter).strip()
    if search_wo:
        where_clauses.append(
            "(w.work_order_id ILIKE :search_wo OR COALESCE(w.outage_id, '') ILIKE :search_wo OR COALESCE(o.affected_transformer_id, '') ILIKE :search_wo OR COALESCE(o.affected_feeder_id, '') ILIKE :search_wo OR COALESCE(ab.area_name, '') ILIKE :search_wo OR COALESCE(w.restoration_status, '') ILIKE :search_wo)"
        )
        params["search_wo"] = f"%{search_wo}%"
    wo_rng_label = _apply_temporal_range_args("w.source_updated_at", arguments, where_clauses, params, prefix="wo")
    wo_rng_op = arguments.get("range_operation")

    where_sql = " AND ".join(where_clauses)
    cnt_rows = (
        await session.execute(
            text(
                f"""
                SELECT w.status, count(*)
                FROM wfm.work_order w
                LEFT JOIN oms.outage o ON w.outage_id = o.outage_id
                LEFT JOIN network_gis.transformer t ON o.affected_transformer_id = t.transformer_id
                LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
                WHERE {where_sql}
                GROUP BY w.status
                ORDER BY w.status;
                """
            ),
            params,
        )
    ).fetchall()
    status_counts = {r[0]: int(r[1]) for r in cnt_rows}
    total = sum(status_counts.values())

    list_rows = (
        await session.execute(
            text(
                f"""
                SELECT w.work_order_id, w.outage_id, w.division_id, w.status, w.restoration_status,
                       w.assigned_crew_id, w.priority, o.status AS outage_status,
                       o.affected_transformer_id, o.affected_feeder_id, t.transformer_code AS affected_transformer_code,
                       ab.area_name
                FROM wfm.work_order w
                LEFT JOIN oms.outage o ON w.outage_id = o.outage_id
                LEFT JOIN network_gis.transformer t ON o.affected_transformer_id = t.transformer_id
                LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
                WHERE {where_sql}
                ORDER BY CASE WHEN w.status != 'COMPLETED' THEN 0 ELSE 1 END, w.work_order_id
                LIMIT 15;
                """
            ),
            params,
        )
    ).mappings().all()
    items = [dict(r) for r in list_rows]
    summary_parts = [f"{k}: {v}" for k, v in status_counts.items()]
    if outage_id and total == 0:
        out_u = outage_id.strip().upper()
        # Independently check OMS outage & numeric suffix candidates for transparent diagnosis
        oms_exact = (
            await session.execute(
                text("SELECT outage_id, division_id, status FROM oms.outage WHERE UPPER(outage_id) = :oid;"),
                {"oid": out_u},
            )
        ).mappings().first()
        oms_note = ""
        if oms_exact:
            oms_note = f" OMS outage '{oms_exact['outage_id']}' exists (status: {oms_exact['status']}, division: {oms_exact['division_id']}) without a linked WFM work order."
        else:
            m_ot = re.search(r"(\d{3,6})$", out_u)
            if m_ot:
                alt_o = (
                    await session.execute(
                        text(
                            "SELECT outage_id, status, division_id FROM oms.outage "
                            "WHERE (:scope = 'ALL' OR division_id = :scope) AND UPPER(outage_id) LIKE :ot ORDER BY outage_id LIMIT 2;"
                        ),
                        {"scope": scope, "ot": f"%{m_ot.group(1)}"},
                    )
                ).mappings().all()
                if alt_o:
                    oms_note = " Closest authorized OMS match(es): " + ", ".join(f"{r['outage_id']} ({r['status']})" for r in alt_o) + "."
        summary = f"Found 0 WFM work order(s) linked to outage '{out_u}' in scope '{scope}'.{oms_note}"
    else:
        wo_flts = []
        if status_filter:
            wo_flts.append(f"status={status_filter}")
        if priority_filter:
            wo_flts.append(f"priority={priority_filter}")
        if locality_filter:
            wo_flts.append(f"locality={locality_filter}")
        if wo_rng_label:
            wo_flts.append(f"updated={wo_rng_label}")
        flt_desc = f" [{', '.join(wo_flts)}]" if wo_flts else ""
        top_wo_ids = ", ".join(str(i["work_order_id"]) for i in items[:3] if i.get("work_order_id"))
        wo_mm = None
        if wo_rng_op in ("minimum", "maximum", "min_max") or wo_rng_label:
            wo_mm_row = (
                await session.execute(
                    text(
                        f"SELECT MIN(w.source_updated_at) AS min_ts, MAX(w.source_updated_at) AS max_ts "
                        f"FROM wfm.work_order w "
                        f"LEFT JOIN oms.outage o ON w.outage_id = o.outage_id "
                        f"LEFT JOIN network_gis.transformer t ON o.affected_transformer_id = t.transformer_id "
                        f"LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id "
                        f"WHERE {where_sql};"
                    ),
                    params,
                )
            ).mappings().first()
            if wo_mm_row:
                wo_mm = {
                    "min_value": wo_mm_row["min_ts"].isoformat() if hasattr(wo_mm_row["min_ts"], "isoformat") else wo_mm_row["min_ts"],
                    "max_value": wo_mm_row["max_ts"].isoformat() if hasattr(wo_mm_row["max_ts"], "isoformat") else wo_mm_row["max_ts"],
                }
        summary = (
            f"Found {total} work order(s) for scope '{scope}'{flt_desc}"
            + (f" ({', '.join(summary_parts)})" if summary_parts else "")
            + (f" [earliest={wo_mm['min_value']}, latest={wo_mm['max_value']}]" if wo_mm and wo_mm.get("min_value") else "")
            + f". Showing top {len(items)} record(s)"
            + (f" (e.g. {top_wo_ids})." if top_wo_ids else ".")
        )
    return ToolExecutionResult(
        data={
            "division_scope": scope,
            "outage_id": outage_id,
            "status_filter": status_filter,
            "priority_filter": priority_filter,
            "locality_filter": locality_filter,
            "search": search_wo or None,
            "total_count": total,
            "status_counts": status_counts,
            "work_orders": items,
            **({"range_stats": wo_mm} if not (outage_id and total == 0) and wo_mm else {}),
        },
        records_returned_count=len(items),
        source_record_ids=[i["work_order_id"] for i in items],
        summary=summary,
    )


async def handle_get_complaint_details(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
):
    from backend.app.gateway.tool_registry import ToolExecutionResult

    cmp_id = arguments.get("complaint_id")
    cust_id = arguments.get("customer_id")
    status_filter = arguments.get("status_filter")
    category = arguments.get("category")
    scope = _resolve_effective_division(arguments.get("division"), division_scope)

    if cust_id:
        from backend.app.gateway.tool_registry import _resolve_canonical_entity

        cust_id, _ = await _resolve_canonical_entity(
            session,
            entity_type="consumer",
            raw_identifier=cust_id,
            division_scope=division_scope,
            caller_role=caller_role,
        )

    if cmp_id:
        cmp_clean = cmp_id.strip().upper()
        base_cmp_sql = """
            SELECT c.complaint_id, c.customer_id, c.division_id, c.related_outage_id,
                   c.category, c.status, c.complaint_text, c.complaint_created_at, c.complaint_updated_at,
                   o.status AS outage_status
            FROM cis.complaint c
            LEFT JOIN oms.outage o ON c.related_outage_id = o.outage_id
        """
        row = (
            await session.execute(
                text(base_cmp_sql + " WHERE UPPER(c.complaint_id) = :cid;"),
                {"cid": cmp_clean},
            )
        ).mappings().first()
        if not row:
            m_cmp_digits = re.fullmatch(r"(?:CMP-)?(\d{1,6})", cmp_clean)
            if m_cmp_digits:
                cands = (
                    await session.execute(
                        text(
                            base_cmp_sql
                            + " WHERE (:scope = 'ALL' OR c.division_id = :scope) AND UPPER(c.complaint_id) LIKE :csuf "
                            + " ORDER BY c.complaint_id ASC LIMIT 6;"
                        ),
                        {"scope": scope, "csuf": f"%{m_cmp_digits.group(1)}"},
                    )
                ).mappings().all()
                if len(cands) == 1:
                    row = cands[0]
        if not row:
            raise EntityNotFoundError(
                f"Complaint docket '{cmp_clean}' was not found in cis.complaint "
                f"(database complaint IDs use formats like 'CMP-VSP-00001')."
            )
        caller_norm = _normalize_division_token(division_scope)
        if caller_norm != "ALL" and row["division_id"] != caller_norm:
            raise DivisionAccessDeniedError(
                f"Access denied: Complaint '{cmp_clean}' belongs to division '{row['division_id']}', "
                f"which is outside your authorized scope '{caller_norm}'."
            )
        item = {
            "complaint_id": row["complaint_id"],
            "customer_id": row["customer_id"],
            "division_id": row["division_id"],
            "related_outage_id": row["related_outage_id"],
            "outage_status": row["outage_status"],
            "category": row["category"],
            "status": row["status"],
            "complaint_text": row["complaint_text"],
            "complaint_created_at": row["complaint_created_at"].isoformat() if row["complaint_created_at"] else None,
        }
        summary = (
            f"Complaint '{row['complaint_id']}' ({row['division_id']}): status '{row['status']}', "
            f"category '{row['category']}', consumer '{row['customer_id']}', "
            + (f"linked outage '{row['related_outage_id']}' ({row['outage_status']}). " if row["related_outage_id"] else "no linked OMS outage. ")
            + f"Summary: {row['complaint_text']}"
        )
        return ToolExecutionResult(
            data={"complaint": item, "complaints": [item]},
            records_returned_count=1,
            source_record_ids=[x for x in (row["complaint_id"], row["customer_id"], row["related_outage_id"]) if x],
            summary=summary,
        )

    locality_filter = arguments.get("locality")
    search_filter = (arguments.get("search") or "").strip()

    where_clauses = ["(:scope = 'ALL' OR c.division_id = :scope)"]
    params: Dict[str, Any] = {"scope": scope}
    if cust_id:
        where_clauses.append("UPPER(c.customer_id) = :cust_id")
        params["cust_id"] = cust_id.strip().upper()
    if status_filter:
        sf = status_filter.strip().upper()
        if sf == "OPEN":
            where_clauses.append("c.status IN ('REGISTERED', 'ACKNOWLEDGED', 'IN_PROGRESS')")
        else:
            where_clauses.append("c.status = :sf")
            params["sf"] = sf
    if category:
        where_clauses.append("c.category = :cat")
        params["cat"] = category.strip().upper()
    if locality_filter and str(locality_filter).strip().lower() not in ("all", "visakhapatnam"):
        where_clauses.append("LOWER(COALESCE(ab.area_name, '')) = LOWER(:loc_filter)")
        params["loc_filter"] = str(locality_filter).strip()
    if search_filter:
        where_clauses.append(
            "(c.complaint_id ILIKE :search_q OR c.customer_id ILIKE :search_q OR COALESCE(c.category, '') ILIKE :search_q OR COALESCE(c.complaint_text, '') ILIKE :search_q)"
        )
        params["search_q"] = f"%{search_filter}%"
    cmp_rng_label = _apply_temporal_range_args("c.complaint_created_at", arguments, where_clauses, params, prefix="cmp")
    cmp_rng_op = arguments.get("range_operation")

    loc_join_sql = """
        LEFT JOIN LATERAL (
            SELECT sc_inner.pole_id
            FROM cis.service_connection sc_inner
            WHERE sc_inner.customer_id = c.customer_id
            ORDER BY sc_inner.connection_id ASC
            LIMIT 1
        ) sc ON TRUE
        LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id
        LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id
        LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
    """

    where_sql = " AND ".join(where_clauses)
    cnt_rows = (
        await session.execute(
            text(f"SELECT c.status, count(*) FROM cis.complaint c {loc_join_sql} WHERE {where_sql} GROUP BY c.status ORDER BY c.status;"),
            params,
        )
    ).fetchall()
    status_counts = {r[0]: int(r[1]) for r in cnt_rows}
    cat_cnt_rows = (
        await session.execute(
            text(f"SELECT c.category, count(*) FROM cis.complaint c {loc_join_sql} WHERE {where_sql} GROUP BY c.category ORDER BY c.category;"),
            params,
        )
    ).fetchall()
    category_counts = {r[0]: int(r[1]) for r in cat_cnt_rows}
    total = sum(status_counts.values())

    list_rows = (
        await session.execute(
            text(
                f"""
                SELECT c.complaint_id, c.customer_id, c.division_id, ab.area_name AS locality,
                       c.related_outage_id, c.category, c.status, c.complaint_text, c.complaint_created_at
                FROM cis.complaint c
                {loc_join_sql}
                WHERE {where_sql}
                ORDER BY c.complaint_created_at DESC, c.complaint_id
                LIMIT 15;
                """
            ),
            params,
        )
    ).mappings().all()
    items = []
    for r in list_rows:
        d = dict(r)
        if d.get("complaint_created_at"):
            d["complaint_created_at"] = d["complaint_created_at"].isoformat()
        items.append(d)

    summary_parts = [f"{k}: {v}" for k, v in status_counts.items()]
    cat_parts = [f"{k}: {v}" for k, v in category_counts.items()]
    cmp_flts = []
    if status_filter:
        cmp_flts.append(f"status={status_filter}")
    if category:
        cmp_flts.append(f"category={category}")
    if locality_filter:
        cmp_flts.append(f"locality={locality_filter}")
    if cmp_rng_label:
        cmp_flts.append(f"registered={cmp_rng_label}")
    cmp_flt_desc = f" [{', '.join(cmp_flts)}]" if cmp_flts else ""
    cmp_mm = None
    if cmp_rng_op in ("minimum", "maximum", "min_max") or cmp_rng_label:
        cmp_mm_row = (
            await session.execute(
                text(f"SELECT MIN(c.complaint_created_at) AS min_ts, MAX(c.complaint_created_at) AS max_ts FROM cis.complaint c {loc_join_sql} WHERE {where_sql};"),
                params,
            )
        ).mappings().first()
        if cmp_mm_row:
            cmp_mm = {
                "min_value": cmp_mm_row["min_ts"].isoformat() if hasattr(cmp_mm_row["min_ts"], "isoformat") else cmp_mm_row["min_ts"],
                "max_value": cmp_mm_row["max_ts"].isoformat() if hasattr(cmp_mm_row["max_ts"], "isoformat") else cmp_mm_row["max_ts"],
            }
    top_cmp_ids = ", ".join(str(i["complaint_id"]) for i in items[:3] if i.get("complaint_id"))
    summary = (
        f"Found {total} complaint docket(s) for scope '{scope}'{cmp_flt_desc}"
        + (f" ({', '.join(summary_parts)})" if summary_parts else "")
        + (f" [categories: {', '.join(cat_parts)}]" if cat_parts else "")
        + (f" [earliest={cmp_mm['min_value']}, latest={cmp_mm['max_value']}]" if cmp_mm and cmp_mm.get("min_value") else "")
        + f". Showing top {len(items)} record(s)"
        + (f" (e.g. {top_cmp_ids})." if top_cmp_ids else ".")
    )
    return ToolExecutionResult(
        data={
            "division_scope": scope,
            "status_filter": status_filter,
            "category_filter": category,
            "locality_filter": locality_filter,
            "search": search_filter or None,
            "total_count": total,
            "status_counts": status_counts,
            "category_counts": category_counts,
            "complaints": items,
            **({"range_stats": cmp_mm} if cmp_mm else {}),
        },
        records_returned_count=len(items),
        source_record_ids=[i["complaint_id"] for i in items],
        summary=summary,
    )


async def handle_search_consumer_directory(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
):
    from backend.app.gateway.tool_registry import ToolExecutionResult

    scope = _resolve_effective_division(arguments.get("division"), division_scope)
    query_str = (arguments.get("query") or "").strip()
    locality = (arguments.get("locality") or "").strip()
    conn_status = arguments.get("connection_status")
    supply_status = arguments.get("supply_status")
    match_mode = str(arguments.get("match_mode") or "").strip().lower() or None
    limit = int(arguments.get("limit") or 10)

    cte = """
        WITH consumer_base AS (
            SELECT
                c.customer_id,
                c.division_id,
                c.account_status,
                c.consumer_category,
                c.sanctioned_load_kw,
                c.source_updated_at,
                sc.connection_id,
                sc.pole_id,
                sc.meter_number,
                sc.phase_type,
                COALESCE(sc.connection_status, 'PENDING_POLE_ALLOCATION') AS connection_status,
                p.transformer_id,
                t.feeder_id,
                ab.area_name AS locality,
                (
                    SELECT o.outage_id
                    FROM oms.outage o
                    WHERE o.status = 'ACTIVE'
                      AND (
                        (o.affected_transformer_id IS NOT NULL AND o.affected_transformer_id = p.transformer_id)
                        OR (o.affected_feeder_id IS NOT NULL AND o.affected_feeder_id = t.feeder_id)
                      )
                    ORDER BY o.outage_start_at DESC
                    LIMIT 1
                ) AS active_outage_id
            FROM cis.consumer c
            LEFT JOIN cis.service_connection sc ON c.customer_id = sc.customer_id
            LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id
            LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id
            LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
        ),
        enriched AS (
            SELECT *,
                CASE
                    WHEN pole_id IS NULL OR connection_status = 'PENDING_POLE_ALLOCATION' THEN 'NOT_ENERGIZED_NOT_APPLICABLE'
                    WHEN active_outage_id IS NOT NULL THEN 'UPSTREAM_OUTAGE_DETECTED'
                    ELSE 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED'
                END AS supply_status
            FROM consumer_base
        )
    """
    where_clauses = ["(:scope = 'ALL' OR division_id = :scope)"]
    params: Dict[str, Any] = {"scope": scope, "limit": limit}
    explicit_id_not_found = False
    normalized_cid: Optional[str] = None
    if query_str:
        q_upper = query_str.upper()
        if match_mode == "contains":
            # Precedence 5: Explicit substring match requested across multiple consumers
            where_clauses.append("UPPER(customer_id) LIKE :contains_pat")
            params["contains_pat"] = f"%{q_upper}%"
            explicit_id_not_found = True
        else:
            tier, norm_val = normalize_consumer_identifier(query_str)
            if tier == "EXACT":
                # Precedence 1-3: Exact equality on canonical or normalized zero-padded consumer ID
                where_clauses.append("UPPER(customer_id) = :exact_id")
                params["exact_id"] = norm_val
                normalized_cid = norm_val
                explicit_id_not_found = True
            elif tier == "PREFIX":
                where_clauses.append("UPPER(customer_id) LIKE :prefix_pat")
                params["prefix_pat"] = f"{norm_val}%"
                explicit_id_not_found = True
            else:
                # Precedence 5: Broader text search only when non-identifier text
                if caller_role == "customer_service":
                    where_clauses.append("customer_id ILIKE :q")
                else:
                    where_clauses.append(
                        "(customer_id ILIKE :q OR meter_number ILIKE :q OR COALESCE(pole_id, '') ILIKE :q)"
                    )
                params["q"] = f"%{query_str}%"
    if locality and locality.lower() not in ("visakhapatnam", "all"):
        where_clauses.append("LOWER(COALESCE(locality, '')) = :loc")
        params["loc"] = locality.lower()
    if conn_status:
        where_clauses.append("connection_status = :conn_status")
        params["conn_status"] = conn_status
    if supply_status:
        where_clauses.append("supply_status = :supply_status")
        params["supply_status"] = supply_status

    min_load_kw = arguments.get("min_load_kw")
    max_load_kw = arguments.get("max_load_kw")
    min_load_incl = bool(arguments.get("min_inclusive", True))
    max_load_incl = bool(arguments.get("max_inclusive", True))
    cons_rng_op = arguments.get("range_operation")
    cons_rng_label = None
    if min_load_kw is not None or max_load_kw is not None:
        cl_n, rp_n = build_sql_range_clauses(
            "sanctioned_load_kw", kind="numeric",
            lower_bound=min_load_kw, upper_bound=max_load_kw,
            lower_inclusive=min_load_incl, upper_inclusive=max_load_incl,
            prefix="cons_kw",
        )
        where_clauses.extend(cl_n)
        params.update(rp_n)
        cons_rng_label = format_bounds_label(
            kind="numeric", attribute="sanctioned_load_kw",
            lower_bound=min_load_kw, upper_bound=max_load_kw,
            lower_inclusive=min_load_incl, upper_inclusive=max_load_incl,
            unit="kW",
        )
    cons_dt_label = _apply_temporal_range_args("source_updated_at", arguments, where_clauses, params, prefix="cons_dt")
    if cons_dt_label and not cons_rng_label:
        cons_rng_label = cons_dt_label

    where_sql = " AND ".join(where_clauses)
    stats_row = (
        await session.execute(
            text(
                f"{cte} SELECT COUNT(*) AS total, "
                f"SUM(CASE WHEN connection_status = 'CONNECTED' THEN 1 ELSE 0 END) AS connected_cnt, "
                f"SUM(CASE WHEN connection_status = 'PENDING_POLE_ALLOCATION' THEN 1 ELSE 0 END) AS pending_cnt, "
                f"SUM(CASE WHEN supply_status = 'UPSTREAM_OUTAGE_DETECTED' THEN 1 ELSE 0 END) AS outage_cnt, "
                f"SUM(CASE WHEN supply_status = 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED' THEN 1 ELSE 0 END) AS no_outage_cnt, "
                f"MIN(sanctioned_load_kw) AS min_load_kw, "
                f"MAX(sanctioned_load_kw) AS max_load_kw, "
                f"MIN(customer_id) AS min_customer_id, "
                f"MAX(customer_id) AS max_customer_id "
                f"FROM enriched WHERE {where_sql};"
            ),
            params,
        )
    ).mappings().first()

    order_clause = "ORDER BY customer_id ASC"
    if query_str:
        params["exact_q"] = query_str.upper()
        params["suffix_q"] = f"%{query_str.upper()}"
        params["prefix_q"] = f"{query_str.upper()}%"
        order_clause = (
            "ORDER BY CASE "
            "WHEN UPPER(customer_id) = :exact_q THEN 0 "
            "WHEN UPPER(customer_id) LIKE :suffix_q THEN 1 "
            "WHEN UPPER(customer_id) LIKE :prefix_q THEN 2 "
            "ELSE 3 END, customer_id ASC"
        )

    sample_rows = (
        await session.execute(
            text(f"{cte} SELECT * FROM enriched WHERE {where_sql} {order_clause} LIMIT :limit;"),
            params,
        )
    ).mappings().all()

    items: List[Dict[str, Any]] = []
    for r in sample_rows:
        load_val = float(r["sanctioned_load_kw"]) if r.get("sanctioned_load_kw") is not None else None
        if caller_role == "customer_service":
            items.append(
                {
                    "customer_id": r["customer_id"],
                    "division_id": r["division_id"],
                    "locality": r["locality"],
                    "account_status": r["account_status"],
                    "sanctioned_load_kw": load_val,
                    "connection_status": r["connection_status"],
                    "supply_status": r["supply_status"],
                    "active_outage_id": r["active_outage_id"],
                }
            )
        else:
            items.append(
                {
                    "customer_id": r["customer_id"],
                    "division_id": r["division_id"],
                    "locality": r["locality"],
                    "account_status": r["account_status"],
                    "consumer_category": r["consumer_category"],
                    "sanctioned_load_kw": load_val,
                    "connection_status": r["connection_status"],
                    "supply_status": r["supply_status"],
                    "pole_id": r["pole_id"],
                    "transformer_id": r["transformer_id"],
                    "active_outage_id": r["active_outage_id"],
                }
            )

    total = int((stats_row or {}).get("total") or 0)
    connected = int((stats_row or {}).get("connected_cnt") or 0)
    pending = int((stats_row or {}).get("pending_cnt") or 0)
    outage_cnt = int((stats_row or {}).get("outage_cnt") or 0)
    no_outage_cnt = int((stats_row or {}).get("no_outage_cnt") or 0)
    min_kw_val = float(stats_row["min_load_kw"]) if (stats_row and stats_row.get("min_load_kw") is not None) else None
    max_kw_val = float(stats_row["max_load_kw"]) if (stats_row and stats_row.get("max_load_kw") is not None) else None
    min_cust_id = stats_row.get("min_customer_id") if stats_row else None
    max_cust_id = stats_row.get("max_customer_id") if stats_row else None
    load_distribution: List[Dict[str, Any]] = []
    if cons_rng_op == "distribution":
        dist_rows = (
            await session.execute(
                text(
                    f"{cte} SELECT "
                    f"SUM(CASE WHEN sanctioned_load_kw < 10 THEN 1 ELSE 0 END) AS b_lt10, "
                    f"SUM(CASE WHEN sanctioned_load_kw >= 10 AND sanctioned_load_kw < 25 THEN 1 ELSE 0 END) AS b_10_25, "
                    f"SUM(CASE WHEN sanctioned_load_kw >= 25 AND sanctioned_load_kw < 50 THEN 1 ELSE 0 END) AS b_25_50, "
                    f"SUM(CASE WHEN sanctioned_load_kw >= 50 AND sanctioned_load_kw <= 100 THEN 1 ELSE 0 END) AS b_50_100, "
                    f"SUM(CASE WHEN sanctioned_load_kw > 100 THEN 1 ELSE 0 END) AS b_gt100 "
                    f"FROM enriched WHERE {where_sql};"
                ),
                params,
            )
        ).mappings().first()
        if dist_rows:
            load_distribution = [
                {"range": "< 10 kW", "count": int(dist_rows["b_lt10"] or 0)},
                {"range": "10–25 kW", "count": int(dist_rows["b_10_25"] or 0)},
                {"range": "25–50 kW", "count": int(dist_rows["b_25_50"] or 0)},
                {"range": "50–100 kW", "count": int(dist_rows["b_50_100"] or 0)},
                {"range": "> 100 kW", "count": int(dist_rows["b_gt100"] or 0)},
            ]

    loc_str = f" and locality '{locality}'" if locality and locality.lower() not in ("visakhapatnam", "all") else ""
    selected_consumer_id = items[0]["customer_id"] if total == 1 and len(items) == 1 else None
    candidates = items[:5] if (query_str and total > 1) else []
    candidate_consumer_ids = [c["customer_id"] for c in candidates]
    if query_str and total == 0:
        target_lbl = normalized_cid or query_str
        summary = (
            f"No consumer record found matching exact identifier '{target_lbl}' (input: '{query_str}') in scope '{scope}'{loc_str}. "
            f"Verify the consumer ID without falling back to an unfiltered listing."
            if explicit_id_not_found
            else f"No consumer accounts matched query '{query_str}' in scope '{scope}'{loc_str}. Verify the digits or clear locality/status filters."
        )
    elif query_str and total == 1 and selected_consumer_id:
        it0 = items[0]
        summary = (
            f"Matched unique consumer account '{selected_consumer_id}' in scope '{scope}'"
            + (f" (locality: {it0['locality']})" if it0.get("locality") else "")
            + f": account_status={it0['account_status']}, connection={it0['connection_status']}, supply={it0['supply_status']}."
        )
    elif query_str and total > 1:
        numbered = "; ".join(
            f"{idx + 1}) {c['customer_id']} ({c.get('locality') or c['division_id']}, {c['connection_status']}, {c['supply_status']})"
            for idx, c in enumerate(candidates)
        )
        summary = (
            f"Consumer Directory matched {total:,} account(s) for '{query_str}' in scope '{scope}'{loc_str}. "
            f"Top {len(candidates)} candidate(s): {numbered}. "
            f"Reply with 'the first one', 'the second one', or an exact consumer ID to inspect."
        )
    else:
        rng_desc = f" [{cons_rng_label}]" if cons_rng_label else ""
        mm_desc = f" (sanctioned_load_kw min={min_kw_val} kW, max={max_kw_val} kW)" if (cons_rng_op in ("minimum", "maximum", "min_max", "distribution") or cons_rng_label) and min_kw_val is not None else ""
        dist_desc = (
            " Distribution: " + ", ".join(f"{b['range']}={b['count']}" for b in load_distribution) + "."
            if load_distribution
            else ""
        )
        samp_ids = ", ".join(f"{i['customer_id']} ({i.get('sanctioned_load_kw')} kW)" for i in items[:4]) if (cons_rng_label and items) else ""
        samp_desc = f" Sample matches: {samp_ids}." if samp_ids else f" Returning {len(items)} redacted sample account(s)."
        id_range_note = (
            f" Consumer ID range: {min_cust_id} to {max_cust_id}."
            if (min_cust_id and max_cust_id and total > 0)
            else ""
        )
        sup_filter_note = f" [supply_status={supply_status}]" if supply_status else ""
        if supply_status == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED":
            breakdown_desc = f"({connected:,} connected, {pending} pending pole allocation, {no_outage_cnt:,} with no active upstream outage detected)"
        elif supply_status == "NOT_ENERGIZED_NOT_APPLICABLE":
            breakdown_desc = f"({connected:,} connected, {pending} pending pole allocation, 0 energized with outage)"
        else:
            breakdown_desc = f"({connected:,} connected, {pending} pending pole allocation, {outage_cnt:,} with active upstream outage)"
        summary = (
            f"Consumer Directory matched {total:,} account(s) in scope '{scope}'{loc_str}{sup_filter_note}{rng_desc}{mm_desc}"
            f"{id_range_note} "
            f"{breakdown_desc}.{dist_desc}{samp_desc}"
        )
    return ToolExecutionResult(
        data={
            "division_scope": scope,
            "query": query_str or None,
            "normalized_consumer_id": normalized_cid,
            "original_query_id": query_str or None,
            "match_mode": match_mode or ("exact" if normalized_cid else None),
            "locality_filter": locality if loc_str else None,
            "connection_status_filter": conn_status,
            "supply_status_filter": supply_status,
            "total_matching": total,
            "min_customer_id": min_cust_id,
            "max_customer_id": max_cust_id,
            "not_found": bool(query_str and total == 0 and explicit_id_not_found),
            "connected_count": connected,
            "pending_count": pending,
            "upstream_outage_count": outage_cnt,
            "no_active_outage_count": no_outage_cnt,
            "selected_consumer_id": selected_consumer_id,
            "candidate_consumer_ids": candidate_consumer_ids,
            "candidates": candidates,
            "items": items,
            **({"range_stats": {"attribute": "sanctioned_load_kw", "min_value": min_kw_val, "max_value": max_kw_val, "distribution": load_distribution}} if (cons_rng_label or cons_rng_op) else {}),
        },
        records_returned_count=len(items),
        source_record_ids=[i["customer_id"] for i in items],
        summary=summary,
    )


def _parse_time_hint_hhmm(time_hint: Optional[str]) -> Optional[tuple[int, int]]:
    """Parse clock time like '4:50 PM', '16:50', or '9 am' into (hour_24, minute)."""
    if not time_hint:
        return None
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", str(time_hint).strip(), re.IGNORECASE)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2) or 0)
    ampm = (m.group(3) or "").lower()
    if ampm == "pm" and hh < 12:
        hh += 12
    elif ampm == "am" and hh == 12:
        hh = 0
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return (hh, mm)


def _redact_trace_arguments(value: Any) -> Any:
    """Recursively sanitize child trace arguments against sensitive keys or raw SQL leakage."""
    if isinstance(value, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in value.items():
            kl = str(k).lower()
            if any(s in kl for s in ("password", "secret", "token", "jwt", "key", "auth")):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = _redact_trace_arguments(v)
        return cleaned
    if isinstance(value, list):
        return [_redact_trace_arguments(v) for v in value[:15]]
    if isinstance(value, str):
        if re.search(r"(?:SELECT\s+|INSERT\s+INTO|UPDATE\s+|DELETE\s+FROM|postgresql://|Traceback)", value, re.IGNORECASE):
            return "[REDACTED]"
        return value[:180]
    return value


def _serialize_audit_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        k: (
            _redact_trace_arguments(v)
            if k == "tool_parameters"
            else (str(v) if isinstance(v, uuid.UUID) else (v.isoformat() if hasattr(v, "isoformat") else v))
        )
        for k, v in row.items()
    }


def _analyze_single_audit_case(parent: Dict[str, Any], traces: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Produce complete, factual causal diagnosis separating authorization vs execution across parent & child traces."""
    pol = str(parent.get("overall_policy_decision") or "").upper()
    st = str(parent.get("overall_status") or "").upper()
    resolved_intent = parent.get("resolved_intent")
    denial_reason = parent.get("denial_reason")
    err_summary = parent.get("error_summary")
    is_planner_err = bool(
        st == "FAILED"
        and (
            (denial_reason and "llm intent planning failure" in str(denial_reason).lower())
            or (pol == "DENY" and not resolved_intent)
        )
    )

    if st == "SUCCESS" and pol == "PERMIT":
        quadrant = "PERMIT_SUCCESS"
        auth_expl = f"Permitted by PolicyEngine for role '{parent.get('user_role')}' within division scope '{parent.get('division_scope')}'."
        exec_expl = f"Executed successfully across {len(traces)} child tool trace(s)."
        failure_stage = None
        failure_cause = None
        denial_cause_category: Optional[str] = None
    elif is_planner_err:
        quadrant = "TECHNICAL_PLANNER_FAILURE"
        auth_expl = (
            "No PolicyEngine authorization denial occurred; the legacy parent row carries overall_policy_decision='DENY' "
            "alongside overall_status='FAILED' solely because intent resolution aborted before tool planning."
        )
        failure_stage = "LLM_INTENT_PLANNER"
        failure_cause = str(err_summary or denial_reason or "LLM planner unavailable or returned an invalid response.")
        exec_expl = f"Failed technically at stage '{failure_stage}': {failure_cause}."
        denial_cause_category = "NONE_TECHNICAL_FAILURE"
    elif pol == "DENY" or st == "DENIED":
        quadrant = "POLICY_DENY"
        auth_expl = str(denial_reason or "Blocked by deterministic PolicyEngine (RBAC, division boundary, or read-only guard).")
        denied_trace = next((t for t in traces if str(t.get("execution_status") or "").upper() == "DENIED" or str(t.get("tool_policy_decision") or "").upper() == "DENY"), None)
        failure_stage = f"POLICY_ENGINE_STEP_{denied_trace['step_index']}" if denied_trace else "POLICY_ENGINE"
        failure_cause = auth_expl
        exec_expl = (
            f"Blocked by PolicyEngine before tool dispatch ({len(traces)} child trace row(s) recorded)."
            if not traces
            else f"Stopped at PolicyEngine on step {denied_trace['step_index'] if denied_trace else '?'}."
        )
        reason_l = auth_expl.lower()
        if any(tok in reason_l for tok in ("division", "outside your authorized division", "authorized scope", "visakhapatnam-")):
            denial_cause_category = "DIVISION_BOUNDARY"
        elif any(tok in reason_l for tok in ("role", "authorized", "permission", "customer service", "read-only", "phase 1", "allowlist", "restricted")):
            denial_cause_category = "ROLE_OR_CAPABILITY_POLICY"
        else:
            denial_cause_category = "POLICY_OTHER"
    else:
        quadrant = "PERMIT_EXECUTION_FAILED"
        auth_expl = f"Permitted by PolicyEngine for role '{parent.get('user_role')}' (scope '{parent.get('division_scope')}'); authorization did NOT block this request."
        err_trace = next((t for t in traces if str(t.get("execution_status") or "").upper() in ("ERROR", "FAILED")), None)
        if err_trace:
            failure_stage = f"TOOL_EXECUTION_STEP_{err_trace['step_index']} ({err_trace.get('tool_name')})"
            failure_cause = str(err_trace.get("error_details") or err_summary or "Tool execution error.")
        else:
            failure_stage = "EXECUTION_OR_LOOKUP"
            failure_cause = str(err_summary or "Execution failed after authorization.")
        exec_expl = f"Permitted at policy stage, then failed during '{failure_stage}': {failure_cause}."
        denial_cause_category = "NONE_TECHNICAL_FAILURE"

    tools_summary: List[str] = []
    for t in traces:
        args_txt = ", ".join(f"{k}={v}" for k, v in (t.get("tool_parameters") or {}).items() if v is not None)
        t_desc = (
            f"Step {t.get('step_index')}: {t.get('tool_name')}({args_txt}) -> "
            f"policy={t.get('tool_policy_decision')}, status={t.get('execution_status')}, "
            f"records={t.get('records_returned_count') or 0}, latency={t.get('execution_time_ms') or 0}ms"
        )
        if t.get("error_details"):
            t_desc += f", error='{t['error_details']}'"
        elif t.get("denial_reason"):
            t_desc += f", denial='{t['denial_reason']}'"
        tools_summary.append(t_desc)

    if traces:
        child_note = "Child tool trace(s): " + " | ".join(tools_summary) + "."
    else:
        if is_planner_err:
            child_note = "No child tools executed because the request failed during LLM intent resolution before tool dispatch."
        elif quadrant == "POLICY_DENY":
            child_note = "No child tool execution succeeded because PolicyEngine rejected execution before database query dispatch."
        else:
            child_note = "No child tools executed (handled directly as contextual/conversational/navigation response)."

    ret_at = parent.get("retrieved_at")
    narrative = (
        f"Audit Case `{parent.get('request_id')}` (at {ret_at}, caller `{parent.get('user_id')}` / role `{parent.get('user_role')}`, "
        f"scope `{parent.get('division_scope')}`): User query=\"{parent.get('raw_user_query')}\". "
        f"Resolved intent: `{resolved_intent or 'none'}`. Classification: **{quadrant}** (policy={pol}, status={st}). "
        f"Authorization: {auth_expl} Execution: {exec_expl} {child_note}"
    )
    return {
        "request_id": str(parent.get("request_id")),
        "raw_user_query": parent.get("raw_user_query"),
        "retrieved_at": ret_at,
        "user_id": parent.get("user_id"),
        "user_role": parent.get("user_role"),
        "division_scope": parent.get("division_scope"),
        "resolved_intent": resolved_intent,
        "authorization_decision": pol,
        "authorization_reason": auth_expl,
        "denial_cause_category": denial_cause_category,
        "execution_status": st,
        "classification_quadrant": quadrant,
        "failure_stage": failure_stage,
        "failure_cause": failure_cause,
        "child_trace_count": len(traces),
        "tools_summary": tools_summary,
        "narrative": narrative,
    }


async def handle_get_audit_analytics(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    **kwargs,
):
    from backend.app.gateway.tool_registry import ToolExecutionResult

    audit_repo = AuditRepository(session)
    caller_norm = _normalize_division_token(division_scope)

    async def _build_single_case_response(parent_raw: Dict[str, Any]) -> ToolExecutionResult:
        if caller_norm != "ALL" and _normalize_division_token(parent_raw["division_scope"]) != caller_norm:
            raise DivisionAccessDeniedError(
                f"Access denied: Audit log '{parent_raw['request_id']}' belongs to '{parent_raw['division_scope']}', "
                f"outside authorized scope '{caller_norm}'."
            )
        req_uuid = uuid.UUID(str(parent_raw["request_id"]))
        traces_raw = await audit_repo.get_traces_for_request(req_uuid)
        parent_ser = _serialize_audit_row(parent_raw)
        traces_ser = [_serialize_audit_row(t) for t in traces_raw]
        analysis = _analyze_single_audit_case(parent_ser, traces_ser)
        return ToolExecutionResult(
            data={
                "audit_record": parent_ser,
                "traces": traces_ser,
                "audit_case_analysis": analysis,
                "filters_applied": {
                    "division_scope": division_scope,
                    "overall_status": parent_ser.get("overall_status"),
                    "policy_decision": parent_ser.get("overall_policy_decision"),
                    "user_role": parent_ser.get("user_role"),
                },
            },
            records_returned_count=1 + len(traces_ser),
            source_record_ids=[str(req_uuid)],
            summary=analysis["narrative"],
        )

    req_id_str = (arguments.get("request_id") or "").strip()
    if req_id_str:
        # Support full UUIDv4 OR unambiguous >=6-char hex prefix (e.g. 'd4f19e8e')
        try:
            req_uuid = uuid.UUID(req_id_str)
            parent = await audit_repo.get_query_audit_log(req_uuid)
            if not parent:
                raise EntityNotFoundError(f"Audit log '{req_id_str}' not found.")
            return await _build_single_case_response(parent)
        except ValueError:
            clean_prefix = req_id_str.lower()
            if not re.fullmatch(r"[0-9a-f-]{6,35}", clean_prefix):
                raise EntityNotFoundError(f"Invalid audit request ID or prefix '{req_id_str}'.")
            prefix_rows = (
                await session.execute(
                    text(
                        "SELECT request_id, session_id, user_id, user_role, division_scope, "
                        "       raw_user_query, resolved_intent, overall_policy_decision, denial_reason, "
                        "       overall_status, total_execution_time_ms, error_summary, retrieved_at "
                        "FROM audit.gateway_query_audit_log "
                        "WHERE (:scope = 'ALL' OR division_scope = :scope) "
                        "  AND LOWER(CAST(request_id AS TEXT)) LIKE :pfx "
                        "ORDER BY retrieved_at DESC LIMIT 6;"
                    ),
                    {"scope": division_scope, "pfx": f"{clean_prefix}%"},
                )
            ).mappings().all()
            if not prefix_rows:
                raise EntityNotFoundError(f"Audit log matching prefix '{req_id_str}' was not found.")
            if len(prefix_rows) == 1:
                return await _build_single_case_response(dict(prefix_rows[0]))
            cands = [_serialize_audit_row(dict(r)) for r in prefix_rows[:5]]
            numbered = "; ".join(
                f"{i+1}) {str(c['request_id'])[:8]} ({c.get('retrieved_at')}, {c.get('user_role')}, {c.get('overall_status')}): \"{str(c.get('raw_user_query') or '')[:45]}\""
                for i, c in enumerate(cands)
            )
            return ToolExecutionResult(
                data={
                    "division_scope": division_scope,
                    "clarification_needed": True,
                    "candidate_audit_ids": [c["request_id"] for c in cands],
                    "candidates": cands,
                    "recent_entries": cands,
                    "total_matching_queries": len(prefix_rows),
                    "filters_applied": {"division_scope": division_scope, "search": req_id_str},
                },
                records_returned_count=len(cands),
                source_record_ids=[c["request_id"] for c in cands],
                summary=(
                    f"Multiple audit records matched prefix '{req_id_str}'. Candidates: {numbered}. "
                    f"Reply with 'the first one', 'the second one', or the full request UUID."
                ),
            )

    where_clauses = ["(:scope = 'ALL' OR division_scope = :scope)"]
    req_limit = int(arguments.get("limit") or 10)
    params: Dict[str, Any] = {"scope": division_scope, "limit": req_limit}
    if arguments.get("overall_status"):
        where_clauses.append("overall_status = :overall_status")
        params["overall_status"] = arguments["overall_status"]
    failure_stage_arg = str(arguments.get("failure_stage") or "").strip().lower()
    if failure_stage_arg == "planner":
        where_clauses.append(
            "(overall_status = 'FAILED' AND ("
            "resolved_intent IS NULL "
            "OR COALESCE(denial_reason, '') ILIKE '%llm intent%' "
            "OR COALESCE(error_summary, '') ILIKE '%llm%' "
            "OR COALESCE(error_summary, '') ILIKE '%ollama%' "
            "OR COALESCE(error_summary, '') ILIKE '%planner%'"
            "))"
        )
    elif failure_stage_arg == "tool_execution":
        where_clauses.append(
            "(overall_status = 'FAILED' AND resolved_intent IS NOT NULL AND NOT COALESCE(denial_reason, '') ILIKE '%llm intent%')"
        )
    if arguments.get("policy_decision"):
        where_clauses.append("overall_policy_decision = :policy_decision")
        params["policy_decision"] = arguments["policy_decision"]
    if arguments.get("user_role"):
        where_clauses.append("user_role = :user_role")
        params["user_role"] = arguments["user_role"]
    if arguments.get("user_id"):
        where_clauses.append("user_id = :user_id")
        params["user_id"] = str(arguments["user_id"]).strip()
    search_txt = (arguments.get("search") or "").strip()
    if search_txt:
        where_clauses.append(
            "(CAST(request_id AS TEXT) ILIKE :search_q OR raw_user_query ILIKE :search_q OR COALESCE(resolved_intent, '') ILIKE :search_q OR COALESCE(denial_reason, '') ILIKE :search_q OR COALESCE(error_summary, '') ILIKE :search_q OR COALESCE(user_id, '') ILIKE :search_q OR COALESCE(user_role, '') ILIKE :search_q)"
        )
        params["search_q"] = f"%{search_txt}%"
    parsed_hm = _parse_time_hint_hhmm(arguments.get("time_hint"))
    if parsed_hm:
        params["th_hh"] = parsed_hm[0]
        params["th_mm"] = parsed_hm[1]
        where_clauses.append(
            "(ABS(EXTRACT(EPOCH FROM ((retrieved_at AT TIME ZONE 'Asia/Kolkata')::time - make_time(CAST(:th_hh AS int), CAST(:th_mm AS int), 0)))) <= 900 "
            "OR ABS(EXTRACT(EPOCH FROM ((retrieved_at AT TIME ZONE 'UTC')::time - make_time(CAST(:th_hh AS int), CAST(:th_mm AS int), 0)))) <= 900)"
        )
    aud_dt_label = _apply_temporal_range_args("retrieved_at", arguments, where_clauses, params, prefix="aud_dt")
    min_exec_ms = arguments.get("min_exec_ms")
    max_exec_ms = arguments.get("max_exec_ms")
    min_exec_incl = bool(arguments.get("min_inclusive", True))
    max_exec_incl = bool(arguments.get("max_inclusive", True))
    aud_ms_label = None
    if min_exec_ms is not None or max_exec_ms is not None:
        cl_ms, rp_ms = build_sql_range_clauses(
            "total_execution_time_ms", kind="numeric",
            lower_bound=min_exec_ms, upper_bound=max_exec_ms,
            lower_inclusive=min_exec_incl, upper_inclusive=max_exec_incl,
            prefix="aud_ms",
        )
        where_clauses.extend(cl_ms)
        params.update(rp_ms)
        aud_ms_label = format_bounds_label(
            kind="numeric", attribute="total_execution_time_ms",
            lower_bound=min_exec_ms, upper_bound=max_exec_ms,
            lower_inclusive=min_exec_incl, upper_inclusive=max_exec_incl,
            unit="ms",
        )
    aud_rng_op = arguments.get("range_operation")

    where_sql = " AND ".join(where_clauses)
    totals_rows = (
        await session.execute(
            text(
                f"SELECT overall_policy_decision, overall_status, count(*) "
                f"FROM audit.gateway_query_audit_log WHERE {where_sql} "
                f"GROUP BY overall_policy_decision, overall_status ORDER BY 1, 2;"
            ),
            params,
        )
    ).fetchall()
    breakdown = [
        {"policy_decision": r[0], "overall_status": r[1], "count": int(r[2])}
        for r in totals_rows
    ]
    total_queries = sum(b["count"] for b in breakdown)
    success_count = sum(b["count"] for b in breakdown if b["overall_status"] == "SUCCESS")
    # Do not count technical FAILED rows (which may carry policy_decision='DENY') as authorization denials
    denied_count = sum(
        b["count"]
        for b in breakdown
        if b["overall_status"] == "DENIED" or (b["policy_decision"] == "DENY" and b["overall_status"] != "FAILED")
    )
    failed_count = sum(b["count"] for b in breakdown if b["overall_status"] == "FAILED")
    failed_permit_count = sum(b["count"] for b in breakdown if b["overall_status"] == "FAILED" and b["policy_decision"] == "PERMIT")
    failed_deny_count = sum(b["count"] for b in breakdown if b["overall_status"] == "FAILED" and b["policy_decision"] != "PERMIT")

    denial_reasons_rows = (
        await session.execute(
            text(
                f"SELECT COALESCE(denial_reason, 'Policy/RBAC restriction'), count(*) AS cnt "
                f"FROM audit.gateway_query_audit_log "
                f"WHERE {where_sql} AND (overall_status = 'DENIED' OR (overall_policy_decision = 'DENY' AND overall_status != 'FAILED')) "
                f"GROUP BY 1 ORDER BY cnt DESC LIMIT 5;"
            ),
            params,
        )
    ).fetchall()
    top_denials = [{"reason": r[0], "count": int(r[1])} for r in denial_reasons_rows]

    def _format_audit_ts(ts_val: Any) -> str:
        if not ts_val:
            return "unknown time"
        try:
            dt = datetime.fromisoformat(str(ts_val).replace("Z", "+00:00"))
            ist_dt = dt.astimezone(timezone(timedelta(hours=5, minutes=30)))
            utc_dt = dt.astimezone(timezone.utc)
            return f"{ist_dt.strftime('%Y-%m-%d %H:%M IST')} / {utc_dt.strftime('%H:%M UTC')}"
        except Exception:
            return str(ts_val)

    cands_order = (
        "ORDER BY LEAST("
        "ABS(EXTRACT(EPOCH FROM ((retrieved_at AT TIME ZONE 'Asia/Kolkata')::time - make_time(CAST(:th_hh AS int), CAST(:th_mm AS int), 0)))), "
        "ABS(EXTRACT(EPOCH FROM ((retrieved_at AT TIME ZONE 'UTC')::time - make_time(CAST(:th_hh AS int), CAST(:th_mm AS int), 0))))"
        ") ASC, retrieved_at DESC"
        if parsed_hm
        else "ORDER BY retrieved_at DESC"
    )
    recent_rows = (
        await session.execute(
            text(
                f"SELECT request_id, session_id, user_id, user_role, division_scope, raw_user_query, resolved_intent, "
                f"overall_policy_decision, overall_status, denial_reason, error_summary, total_execution_time_ms, retrieved_at "
                f"FROM audit.gateway_query_audit_log WHERE {where_sql} "
                f"{cands_order} LIMIT :limit;"
            ),
            params,
        )
    ).mappings().all()

    cand_idx = arguments.get("candidate_index")
    if cand_idx is not None and recent_rows:
        idx0 = int(cand_idx) - 1
        if 0 <= idx0 < len(recent_rows):
            return await _build_single_case_response(dict(recent_rows[idx0]))

    if total_queries == 1 and len(recent_rows) == 1:
        return await _build_single_case_response(dict(recent_rows[0]))

    recent_items = [_serialize_audit_row(dict(r)) for r in recent_rows]
    # If time_hint or search returned 2..5 ambiguous candidate rows when user looked up a specific case (limit <= 5)
    is_ambiguous_case_lookup = bool(
        (parsed_hm or (search_txt and req_limit <= 5))
        and 2 <= len(recent_items) <= 5
        and req_limit <= 5
    )

    active_filters = [f"scope '{division_scope}'"]
    if arguments.get("user_role"):
        active_filters.append(f"user_role='{arguments['user_role']}'")
    if arguments.get("policy_decision"):
        active_filters.append(f"policy_decision='{arguments['policy_decision']}'")
    if arguments.get("overall_status"):
        active_filters.append(f"overall_status='{arguments['overall_status']}'")
    if search_txt:
        active_filters.append(f"search='{search_txt}'")
    if arguments.get("time_hint"):
        active_filters.append(f"time='{arguments['time_hint']}'")
    if failure_stage_arg in ("planner", "tool_execution"):
        active_filters.append(f"failure_stage='{failure_stage_arg}'")
    if aud_dt_label:
        active_filters.append(f"retrieved_at={aud_dt_label}")
    if aud_ms_label:
        active_filters.append(aud_ms_label)
    filter_desc = ", ".join(active_filters)
    aud_mm: Optional[Dict[str, Any]] = None
    if aud_rng_op in ("minimum", "maximum", "min_max") or aud_dt_label or aud_ms_label:
        aud_mm_row = (
            await session.execute(
                text(
                    f"SELECT MIN(retrieved_at) AS min_ts, MAX(retrieved_at) AS max_ts, "
                    f"MIN(total_execution_time_ms) AS min_ms, MAX(total_execution_time_ms) AS max_ms "
                    f"FROM audit.gateway_query_audit_log WHERE {where_sql};"
                ),
                params,
            )
        ).mappings().first()
        if aud_mm_row:
            aud_mm = {
                "min_retrieved_at": aud_mm_row["min_ts"].isoformat() if hasattr(aud_mm_row["min_ts"], "isoformat") else aud_mm_row["min_ts"],
                "max_retrieved_at": aud_mm_row["max_ts"].isoformat() if hasattr(aud_mm_row["max_ts"], "isoformat") else aud_mm_row["max_ts"],
                "min_execution_time_ms": aud_mm_row["min_ms"],
                "max_execution_time_ms": aud_mm_row["max_ms"],
            }

    if total_queries == 0:
        summary = f"No audit log records matched filters ({filter_desc})."
    elif is_ambiguous_case_lookup:
        numbered = "; ".join(
            f"{i+1}) {str(c['request_id'])[:8]} ({_format_audit_ts(c.get('retrieved_at'))}, {c.get('user_role')}, {c.get('overall_status')}): \"{str(c.get('raw_user_query') or '')[:45]}\""
            for i, c in enumerate(recent_items)
        )
        summary = (
            f"Found {total_queries} audit records matching ({filter_desc}). Top {len(recent_items)} candidates: {numbered}. "
            f"Reply with 'the first one', 'the second one', or a request UUID prefix to inspect full traces."
        )
    elif arguments.get("overall_status") == "FAILED":
        summary = (
            f"Governance Audit Summary ({filter_desc}): {total_queries:,} logged gateway request(s) with execution overall_status='FAILED' "
            f"({failed_permit_count:,} PERMIT-path execution/lookup failures and {failed_deny_count:,} DENY-path failure records). "
            f"Policy denials logged under overall_status='DENIED' are tracked separately from overall_status='FAILED'."
        )
    else:
        mm_aud_note = ""
        if aud_mm and aud_rng_op in ("minimum", "maximum", "min_max"):
            mm_aud_note = f" [execution_time_ms min={aud_mm['min_execution_time_ms']}, max={aud_mm['max_execution_time_ms']}; earliest={aud_mm['min_retrieved_at']}, latest={aud_mm['max_retrieved_at']}]"
        summary = (
            f"Governance Audit Summary ({filter_desc}): {total_queries:,} matching logged request(s) — "
            f"{success_count:,} SUCCESS, {denied_count:,} policy DENIED/DENY, and {failed_count:,} failed request(s) "
            f"(execution overall_status='FAILED': {failed_permit_count:,} PERMIT, {failed_deny_count:,} DENY).{mm_aud_note} "
            + (f"Top denial reason: {top_denials[0]['reason']} ({top_denials[0]['count']}x)." if top_denials else "")
        ).strip()
    return ToolExecutionResult(
        data={
            "division_scope": division_scope,
            "filters_applied": {
                "division_scope": division_scope,
                "user_role": arguments.get("user_role"),
                "user_id": arguments.get("user_id"),
                "policy_decision": arguments.get("policy_decision"),
                "overall_status": arguments.get("overall_status"),
                "failure_stage": failure_stage_arg or None,
                "search": search_txt or None,
                "time_hint": arguments.get("time_hint"),
            },
            "total_matching_queries": total_queries,
            "success_queries_count": success_count,
            "denied_queries_count": denied_count,
            "failed_queries_count": failed_count,
            "failed_permit_queries_count": failed_permit_count,
            "failed_deny_queries_count": failed_deny_count,
            "decision_breakdown": breakdown,
            "top_denial_reasons": top_denials,
            "clarification_needed": is_ambiguous_case_lookup,
            "candidate_audit_ids": [c["request_id"] for c in recent_items] if is_ambiguous_case_lookup else [],
            "candidates": recent_items if is_ambiguous_case_lookup else [],
            "recent_entries": recent_items,
            **({"range_stats": aud_mm} if aud_mm else {}),
        },
        records_returned_count=len(recent_items),
        source_record_ids=[i["request_id"] for i in recent_items],
        summary=summary,
    )


async def handle_get_system_provenance(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    **kwargs,
):
    from backend.app.gateway.tool_registry import ToolExecutionResult

    schemas_meta = [
        ("network_gis", "Network GIS (Substations, Feeders, DTS, Poles, Area Boundaries)", ["substation", "feeder", "transformer", "pole", "area_boundary"]),
        ("cis", "Customer Information System (Consumers, Service Connections, Complaints)", ["consumer", "service_connection", "complaint"]),
        ("oms", "Outage Management System (Outage Incidents)", ["outage"]),
        ("wfm", "Workforce Management (Field Maintenance Work Orders)", ["work_order"]),
        ("audit", "Governance & Audit Trail (Append-Only Query & Trace Logs)", ["gateway_query_audit_log", "tool_execution_trace"]),
    ]
    filter_schema = arguments.get("schema_name")
    schemas_out = []
    total_rows = 0
    for s_name, desc, tables in schemas_meta:
        if filter_schema and s_name != filter_schema:
            continue
        table_counts = {}
        schema_rows = 0
        for tbl in tables:
            cnt = (await session.execute(text(f"SELECT count(*) FROM {s_name}.{tbl};"))).scalar() or 0
            table_counts[tbl] = int(cnt)
            schema_rows += int(cnt)
        total_rows += schema_rows
        schemas_out.append(
            {
                "schema_name": s_name,
                "description": desc,
                "tables": table_counts,
                "total_records": schema_rows,
            }
        )

    data = {
        "database_engine": "PostgreSQL 16 (5 Logical Utility Schemas)",
        "data_origin": "SYNTHETIC_CALIBRATED_DEMO",
        "is_live_telemetry": False,
        "runtime_db_role": "gateway_app_role (SELECT on operational schemas; INSERT + SELECT on audit schema)",
        "schemas": schemas_out,
        "total_records_across_schemas": total_rows,
        "disclosure": (
            "All operational data is hosted across five logical schemas (network_gis, cis, oms, wfm, audit) "
            "using calibrated synthetic Visakhapatnam demonstration fixtures rather than live APEPDCL SCADA/AMI servers."
        ),
    }
    schema_summary = ", ".join(f"{s['schema_name']} ({s['total_records']:,} rows)" for s in schemas_out)
    summary = (
        f"System Data Provenance (PostgreSQL 16 synthetic grid, zero live telemetry): {schema_summary}."
    )
    return ToolExecutionResult(
        data=data,
        records_returned_count=len(schemas_out),
        source_record_ids=[s["schema_name"] for s in schemas_out],
        summary=summary,
    )
