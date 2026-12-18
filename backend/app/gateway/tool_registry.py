"""Tool Registry for LLM Gateway.

Defines approved read-only tools, strict Pydantic argument schemas (with extra="forbid"),
role permissions, and repository execution handlers.

INCREMENTAL REGISTRATION RULE:
- Stage 3 tools:
  1. get_consumer_upstream_hierarchy
  2. get_transformer_hierarchy
  3. get_pole_connected_consumers
- Stage 4 tools:
  4. search_assets_by_geographic_area
  5. get_poles_by_transformer
- Stage 5 tools:
  6. get_consumer_outage_status
  7. get_outage_details

Total registered tools in Stage 5: exactly 7.
"""

import math
import re
from typing import Any, Callable, Coroutine, Dict, List, Literal, Optional, Set, Tuple, Type
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.schemas.range_filter import build_sql_range_clauses, format_bounds_label
from backend.app.gateway.entity_resolver import (
    AmbiguousEntityError,
    EntityResolutionResult,
    resolve_entity_for_tool,
)
from backend.app.repositories.network_repository import NetworkRepository, DivisionAccessDeniedError, EntityNotFoundError
from backend.app.repositories.gis_repository import GisRepository
from backend.app.repositories.operational_repository import OperationalRepository
from backend.app.gateway.feature_tools import (
    GetDashboardKpisParams,
    GetWorkOrderDetailsParams,
    GetComplaintDetailsParams,
    SearchConsumerDirectoryParams,
    GetAuditAnalyticsParams,
    GetSystemProvenanceParams,
    handle_get_dashboard_kpis,
    handle_get_work_order_details,
    handle_get_complaint_details,
    handle_search_consumer_directory,
    handle_get_audit_analytics,
    handle_get_system_provenance,
)
from backend.app.schemas.gis import (
    SearchAssetsByGeographicAreaParams,
    GetPolesByTransformerParams,
)
from backend.app.schemas.operational import (
    GetConsumerOutageStatusParams,
    GetOutageDetailsParams,
)


# -----------------------------------------------------------------------------
# Tool Input Schemas (Strict extra="forbid" validation)
# -----------------------------------------------------------------------------

class GetTransformerHierarchyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transformer_id: str = Field(..., description="Unique Distribution Transformer identifier (e.g. 'DTS-VSP-001-01-010', 'DTS-VSP-0001', or 'TR-0001')")

    @field_validator("transformer_id")
    @classmethod
    def validate_canonical_transformer_id(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("transformer_id cannot be empty or whitespace")
        if not re.match(r"^(?:DTS-[A-Z0-9]+(?:-[A-Z0-9]+)+|TR-\d+|\d{1,6})$", s, re.IGNORECASE):
            raise ValueError(
                f"Invalid transformer_id format: '{s}'. Expected canonical format 'DTS-<REGION>-<NUMBER>', "
                f"short code 'TR-<NUMBER>', or numeric suffix (e.g. 'DTS-VSP-0001' or 'TR-0001')."
            )
        return s.upper()


class GetConsumerUpstreamHierarchyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: str = Field(..., description="Unique Consumer / Customer account ID (e.g. 'CONS-VSP-0000001')")


class GetPoleConnectedConsumersParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pole_id: str = Field(..., description="Unique physical distribution pole identifier (e.g. 'POL-VSP-000001' or 'P-00001')")


class GetPoleDetailsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pole_id: str = Field(..., description="Unique physical distribution pole identifier or code (e.g. 'POL-VSP-000001' or 'P-00001')")


class GetTransformerDetailsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transformer_id: str = Field(..., description="Unique Distribution Transformer identifier (e.g. 'DTS-VSP-001-01-010', 'DTS-VSP-0001', or 'TR-0001')")

    @field_validator("transformer_id")
    @classmethod
    def validate_canonical_transformer_id(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("transformer_id cannot be empty or whitespace")
        if not re.match(r"^(?:DTS-[A-Z0-9]+(?:-[A-Z0-9]+)+|TR-\d+|\d{1,6})$", s, re.IGNORECASE):
            raise ValueError(
                f"Invalid transformer_id format: '{s}'. Expected canonical format 'DTS-<REGION>-<NUMBER>', "
                f"short code 'TR-<NUMBER>', or numeric suffix (e.g. 'DTS-VSP-0001' or 'TR-0001')."
            )
        return s.upper()


class CountUtilityEntitiesParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: Literal["pole", "transformer", "feeder", "substation", "consumer", "outage"] = Field(
        ...,
        description="Entity type to count: 'pole', 'transformer', 'feeder', 'substation', 'consumer', or 'outage'."
    )
    area_name: Optional[str] = Field(None, description="Optional locality or circle boundary name to filter by spatial bounds")
    division: Optional[str] = Field(None, description="Optional target operational division ('VISAKHAPATNAM-NORTH', 'VISAKHAPATNAM-SOUTH', 'VISAKHAPATNAM-CENTRAL')")
    status_filter: Optional[str] = Field(None, description="Optional status filter (e.g. 'ACTIVE', 'IN_SERVICE', 'RESTORED')")
    attribute: Optional[Literal["capacity_kva", "sanctioned_load_kw", "voltage_kv", "operating_voltage_kv", "capacity_mva", "max_capacity_amps", "outage_start_at", "restoration_at", "source_updated_at"]] = Field(None, description="Optional attribute to apply range or min/max filter against.")
    min_value: Optional[float] = Field(None, description="Optional numeric lower bound.")
    max_value: Optional[float] = Field(None, description="Optional numeric upper bound.")
    min_inclusive: bool = Field(True, description="True for >= lower bound, False for exclusive >.")
    max_inclusive: bool = Field(True, description="True for <= upper bound, False for exclusive <.")
    start_date: Optional[str] = Field(None, description="Optional ISO start date/datetime filter.")
    end_date: Optional[str] = Field(None, description="Optional ISO end date/datetime filter.")
    start_inclusive: bool = Field(True, description="True for >= start_date, False for exclusive >.")
    end_inclusive: bool = Field(True, description="True for <= end_date, False for exclusive <.")
    time_from: Optional[str] = Field(None, description="Optional local time-of-day lower bound ('HH:MM').")
    time_to: Optional[str] = Field(None, description="Optional local time-of-day upper bound ('HH:MM').")
    timezone: str = Field("Asia/Kolkata", description="Timezone for date/time range filtering.")
    range_operation: Optional[Literal["count", "list", "comparison", "minimum", "maximum", "min_max", "distribution"]] = Field(None, description="Optional range operation ('count', 'list', 'min_max', 'minimum', 'maximum', 'distribution', 'comparison').")


class GetOutageBreakdownParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    division: Optional[str] = Field(None, description="Optional target division ('VISAKHAPATNAM-NORTH', 'VISAKHAPATNAM-SOUTH', 'VISAKHAPATNAM-CENTRAL')")
    status_filter: Optional[str] = Field(None, description="Optional status filter ('ACTIVE' or 'RESTORED')")
    start_date: Optional[str] = Field(None, description="Optional ISO start date/datetime filter on outage_start_at.")
    end_date: Optional[str] = Field(None, description="Optional ISO end date/datetime filter on outage_start_at.")
    start_inclusive: bool = Field(True, description="True for >= start_date, False for exclusive >.")
    end_inclusive: bool = Field(True, description="True for <= end_date, False for exclusive <.")
    time_from: Optional[str] = Field(None, description="Optional local time-of-day lower bound ('HH:MM').")
    time_to: Optional[str] = Field(None, description="Optional local time-of-day upper bound ('HH:MM').")
    timezone: str = Field("Asia/Kolkata", description="Timezone for date/time range filtering.")
    range_operation: Optional[Literal["count", "list", "comparison", "minimum", "maximum", "min_max", "distribution"]] = Field(None, description="Optional range operation.")


class GetSubstationDownstreamTreeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    substation_id: str = Field(..., description="Unique 33/11kV Substation ID (e.g. 'SUB-VSP-001')")


class GetFeederDownstreamTreeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feeder_id: str = Field(..., description="Unique 11kV Feeder ID (e.g. 'FDR-VSP-001')")


class LookupSessionPermissionsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_action: Optional[str] = Field(None, description="Optional operational action to test authorization for (e.g. 'update_outage_status', 'dispatch', 'data_access_scope')")
    target_area: Optional[str] = Field(None, description="Optional locality name to verify geographic/feature access authorization against JWT scope.")


class GetOutageAffectedTransformersParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    area_name: Optional[str] = Field(None, description="Optional registered locality or circle boundary name (e.g. 'Siripuram', 'Madhurawada', 'Gajuwaka').")
    division: Optional[str] = Field(None, description="Optional target division ('VISAKHAPATNAM-NORTH', 'VISAKHAPATNAM-SOUTH', 'VISAKHAPATNAM-CENTRAL').")
    status_filter: Optional[Literal["ACTIVE", "RESTORED", "ALL"]] = Field(
        "ACTIVE",
        description="Optional outage status filter ('ACTIVE', 'RESTORED', or 'ALL'). Defaults to 'ACTIVE'.",
    )


# -----------------------------------------------------------------------------
# Tool Definition & Execution Handlers
# -----------------------------------------------------------------------------

class ToolExecutionResult:
    """Encapsulates structured data returned by a tool handler."""

    def __init__(
        self,
        data: Any,
        records_returned_count: int,
        source_record_ids: List[str],
        summary: str,
    ):
        self.data = data
        self.records_returned_count = records_returned_count
        self.source_record_ids = source_record_ids
        self.summary = summary

    def to_dict(self) -> Dict[str, Any]:
        return {
            "data": self.data.model_dump() if hasattr(self.data, "model_dump") else self.data,
            "records_returned_count": self.records_returned_count,
            "source_record_ids": self.source_record_ids,
            "summary": self.summary,
        }


class ToolDefinition:
    """Metadata, validation schema, and handler for an approved tool."""

    def __init__(
        self,
        name: str,
        description: str,
        parameters_schema: Dict[str, Any],
        param_model: Type[BaseModel],
        allowed_roles: Set[str],
        handler: Callable[[AsyncSession, Dict[str, Any], str], Coroutine[Any, Any, ToolExecutionResult]],
    ):
        self.name = name
        self.description = description
        self.parameters_schema = parameters_schema
        self.param_model = param_model
        self.allowed_roles = allowed_roles
        self.handler = handler


# -----------------------------------------------------------------------------
# Handlers for Stage 3 Hierarchy Tools
# -----------------------------------------------------------------------------

async def _resolve_canonical_entity(
    session: AsyncSession,
    *,
    entity_type: str,
    raw_identifier: str,
    division_scope: str,
    caller_role: str = "control_room",
) -> Tuple[str, EntityResolutionResult]:
    """Resolve canonical DB ID via UniversalEntityResolver with fail-closed division/role/ambiguity guards."""
    res = await resolve_entity_for_tool(
        session,
        entity_type=entity_type,
        raw_identifier=raw_identifier,
        division_scope=division_scope,
        caller_role=caller_role,
    )
    if res.status == "ROLE_RESTRICTED":
        raise PermissionError(res.denial_reason or f"Access denied for entity type '{entity_type}'.")
    if res.status == "CROSS_DIVISION_DENIED":
        raise DivisionAccessDeniedError(
            res.denial_reason or f"Access denied: '{raw_identifier}' is outside division scope '{division_scope}'."
        )
    if res.status == "AMBIGUOUS":
        raise AmbiguousEntityError(
            res.clarification_message or f"Multiple {entity_type} records matched '{raw_identifier}'.",
            entity_type=res.entity_type,
            original_input=res.original_input,
            candidates=res.candidates,
        )
    if res.status == "RESOLVED" and res.canonical_id:
        return res.canonical_id, res
    return (res.normalized_input or raw_identifier.strip().upper()), res


async def handle_get_consumer_upstream_hierarchy(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = NetworkRepository(session)
    raw_cid = arguments["customer_id"]
    customer_id, _ = await _resolve_canonical_entity(
        session,
        entity_type="consumer",
        raw_identifier=raw_cid,
        division_scope=division_scope,
        caller_role=caller_role,
    )
    res = await repo.get_consumer_upstream_hierarchy(customer_id=customer_id, division_scope=division_scope)

    source_ids = res.path_summary
    count = len(source_ids)

    if res.topology_status == "CONNECTED":
        summary = (
            f"Consumer '{res.customer_id}' is fully connected to Substation '{res.substation.substation_name}' ({res.substation.substation_id}) "
            f"via Feeder '{res.feeder.feeder_name}' ({res.feeder.feeder_id}), "
            f"Transformer '{res.transformer.transformer_code}' ({res.transformer.transformer_id}), "
            f"and Pole '{res.pole.pole_code}' ({res.pole.pole_id})."
        )
    else:
        summary = f"Consumer '{res.customer_id}' has topology status '{res.topology_status}': {res.gap_reason}"

    return ToolExecutionResult(
        data=res,
        records_returned_count=count,
        source_record_ids=source_ids,
        summary=summary,
    )


async def _resolve_partial_network_id(
    session: AsyncSession,
    table: str,
    id_col: str,
    raw_id: str,
    pad_len: int,
    division_scope: str,
) -> str:
    """Resolve short numeric IDs (e.g. '0001' -> 'DTS-VSP-0001', '008' -> 'FDR-VSP-008') safely."""
    clean = (raw_id or "").strip().upper()
    if re.fullmatch(r"\d{1,6}", clean):
        from sqlalchemy import text
        suf = clean.zfill(pad_len)
        stmt = text(
            f"SELECT {id_col} FROM {table} "
            f"WHERE (:scope = 'ALL' OR division_id = :scope) AND UPPER({id_col}) LIKE :suf "
            f"ORDER BY {id_col} ASC LIMIT 3;"
        )
        rows = (await session.execute(stmt, {"scope": division_scope, "suf": f"%{suf}"})).fetchall()
        if len(rows) == 1:
            return str(rows[0][0])
    return clean


async def handle_get_transformer_hierarchy(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = NetworkRepository(session)
    transformer_id, _ = await _resolve_canonical_entity(
        session,
        entity_type="transformer",
        raw_identifier=arguments["transformer_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )
    res = await repo.get_transformer_hierarchy(transformer_id=transformer_id, division_scope=division_scope)

    source_ids = [res.transformer.transformer_id]
    if res.upstream_feeder:
        source_ids.append(res.upstream_feeder.feeder_id)
    if res.upstream_substation:
        source_ids.append(res.upstream_substation.substation_id)
    for p in res.poles:
        source_ids.append(p.pole.pole_id)

    feeder_str = f"Feeder '{res.upstream_feeder.feeder_name}' ({res.upstream_feeder.feeder_id})" if res.upstream_feeder else "Feeder 'UNLINKED'"
    sub_str = f", Substation '{res.upstream_substation.substation_name}' ({res.upstream_substation.substation_id})" if res.upstream_substation else ""
    summary = (
        f"Distribution Transformer '{res.transformer.transformer_code}' ({res.transformer.transformer_id}) "
        f"serves {res.total_poles} poles and {res.total_consumers} consumers. "
        f"Upstream: {feeder_str}{sub_str}."
    )

    return ToolExecutionResult(
        data=res,
        records_returned_count=1 + len(res.poles),
        source_record_ids=source_ids,
        summary=summary,
    )


async def handle_get_pole_connected_consumers(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = NetworkRepository(session)
    pole_id, _ = await _resolve_canonical_entity(
        session,
        entity_type="pole",
        raw_identifier=arguments["pole_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )
    res = await repo.get_pole_connected_consumers(pole_id=pole_id, division_scope=division_scope)

    source_ids = [res.pole.pole_id] + [c.customer_id for c in res.consumers]
    summary = f"Pole '{res.pole.pole_code}' ({res.pole.pole_id}) has {res.total_consumers} directly connected consumer accounts."

    return ToolExecutionResult(
        data=res,
        records_returned_count=len(res.consumers),
        source_record_ids=source_ids,
        summary=summary,
    )


# -----------------------------------------------------------------------------
# Handlers for Stage 4 GIS Tools
# -----------------------------------------------------------------------------

def format_asset_count(asset_type: str, count: int) -> str:
    """Format asset type and count into natural, human-readable terminology."""
    special_plurals = {
        "area_boundary": ("area boundary", "area boundaries"),
        "substation": ("substation", "substations"),
        "feeder": ("feeder", "feeders"),
        "transformer": ("transformer", "transformers"),
        "pole": ("pole", "poles"),
        "consumer": ("consumer", "consumers"),
    }
    if asset_type in special_plurals:
        singular, plural = special_plurals[asset_type]
        label = singular if count == 1 else plural
    else:
        clean = asset_type.replace("_", " ")
        if count == 1:
            label = clean
        elif clean.endswith(("s", "x", "z", "ch", "sh")):
            label = f"{clean}es"
        elif clean.endswith("y") and len(clean) > 1 and clean[-2] not in "aeiou":
            label = f"{clean[:-1]}ies"
        else:
            label = f"{clean}s"
    return f"{count} {label}"


async def handle_search_assets_by_geographic_area(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    **kwargs,
) -> ToolExecutionResult:
    repo = GisRepository(session)
    area_name = arguments["area_name"]
    min_cap = arguments.get("min_capacity_kva")
    max_cap = arguments.get("max_capacity_kva")
    min_incl = bool(arguments.get("min_inclusive", True))
    max_incl = bool(arguments.get("max_inclusive", True))
    asset_type = arguments.get("asset_type", "all")
    if (min_cap is not None or max_cap is not None) and asset_type == "all":
        asset_type = "transformer"
    status_filter = arguments.get("status_filter")

    geojson_result = await repo.search_assets_by_geographic_area(
        area_name=area_name,
        division_scope=division_scope,
        asset_type=asset_type,
        status_filter=status_filter,
        min_capacity_kva=min_cap,
        max_capacity_kva=max_cap,
        min_inclusive=min_incl,
        max_inclusive=max_incl,
    )

    # Exclude boundary polygon from operational asset counts and source IDs
    asset_features = [f for f in geojson_result.features if f.properties.get("asset_type") != "area_boundary"]
    source_ids = [f.id for f in asset_features]
    asset_count = len(asset_features)

    # Count assets by type
    asset_counts: Dict[str, int] = {}
    for f in asset_features:
        atype = f.properties.get("asset_type", "asset")
        asset_counts[atype] = asset_counts.get(atype, 0) + 1

    counts_str = ", ".join(format_asset_count(t, cnt) for t, cnt in sorted(asset_counts.items())) if asset_counts else "0 assets"
    status_str = f" with status '{status_filter}'" if status_filter else ""
    cap_str = ""
    if min_cap is not None or max_cap is not None:
        cap_lbl = format_bounds_label(
            kind="numeric", attribute="capacity_kva",
            lower_bound=min_cap, upper_bound=max_cap,
            lower_inclusive=min_incl, upper_inclusive=max_incl, unit="kVA",
        )
        cap_str = f" matching range [{cap_lbl}]"
    meta = geojson_result.metadata or {}
    total_matching = int(meta.get("total_matching_assets") or asset_count)
    limit_note = (
        f" (showing {asset_count:,} of {total_matching:,} total matching assets due to the {asset_count:,}-feature map query cap)"
        if meta.get("truncated_at_limit") and total_matching > asset_count
        else ""
    )
    caps = [f.properties.get("capacity_kva") for f in asset_features if f.properties.get("capacity_kva") is not None]
    minmax_note = f" (capacity range: min={min(caps)} kVA, max={max(caps)} kVA)" if caps and (min_cap is not None or max_cap is not None) else ""
    summary = (
        f"Area '{area_name}' resolved with {asset_count} asset(s) ({counts_str}){status_str}{cap_str} "
        f"for authorized division scope '{division_scope}'{minmax_note}{limit_note}."
    )

    return ToolExecutionResult(
        data=geojson_result,
        records_returned_count=asset_count,
        source_record_ids=source_ids,
        summary=summary,
    )


async def handle_get_pole_details(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = NetworkRepository(session)
    pole_id, res_meta = await _resolve_canonical_entity(
        session,
        entity_type="pole",
        raw_identifier=arguments["pole_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )
    pole_node = await repo.get_pole_details(pole_id=pole_id, division_scope=division_scope)

    enrich_row = (
        await session.execute(
            text(
                """
                SELECT
                    t.transformer_code,
                    t.feeder_id,
                    f.feeder_name,
                    f.substation_id,
                    ab.area_name,
                    (
                        SELECT COUNT(*)
                        FROM cis.service_connection sc
                        WHERE sc.pole_id = p.pole_id
                    ) AS connected_consumers_count
                FROM network_gis.pole p
                LEFT JOIN network_gis.transformer t ON t.transformer_id = p.transformer_id
                LEFT JOIN network_gis.feeder f ON f.feeder_id = t.feeder_id
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE p.pole_id = :pid;
                """
            ),
            {"pid": pole_node.pole_id},
        )
    ).mappings().first()

    payload = pole_node.model_dump()
    if enrich_row:
        payload.update(
            {
                "area_name": enrich_row["area_name"],
                "upstream_transformer_code": enrich_row["transformer_code"],
                "upstream_feeder_id": enrich_row["feeder_id"],
                "upstream_feeder_name": enrich_row["feeder_name"],
                "upstream_substation_id": enrich_row["substation_id"],
                "connected_consumers_count": int(enrich_row["connected_consumers_count"] or 0),
                "resolution": res_meta.to_metadata(),
            }
        )

    transformer_ref = (
        f"connected to transformer '{enrich_row['transformer_code'] or pole_node.transformer_id}' ({pole_node.transformer_id})"
        if pole_node.transformer_id and enrich_row
        else (f"connected to transformer '{pole_node.transformer_id}'" if pole_node.transformer_id else "unmapped to transformer")
    )
    loc_str = f", area={enrich_row['area_name']}" if enrich_row and enrich_row["area_name"] else ""
    cons_cnt = int(enrich_row["connected_consumers_count"] or 0) if enrich_row else 0
    summary = (
        f"Pole '{pole_node.pole_code}' ({pole_node.pole_id}) details: type={pole_node.pole_type}, "
        f"status={pole_node.status}, mapping={pole_node.mapping_status}, division={pole_node.division_id}{loc_str}, "
        f"{transformer_ref}, connected_consumers={cons_cnt}, coordinates=({pole_node.latitude}, {pole_node.longitude})."
    )
    return ToolExecutionResult(
        data=payload,
        records_returned_count=1,
        source_record_ids=[pole_node.pole_id],
        summary=summary,
    )


async def handle_get_transformer_details(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = NetworkRepository(session)
    transformer_id, res_meta = await _resolve_canonical_entity(
        session,
        entity_type="transformer",
        raw_identifier=arguments["transformer_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )
    t_node = await repo.get_transformer_details(transformer_id=transformer_id, division_scope=division_scope)

    enrich_row = (
        await session.execute(
            text(
                """
                SELECT
                    ab.area_name,
                    f.feeder_name,
                    f.operating_voltage_kv,
                    s.substation_id,
                    s.substation_name,
                    (SELECT COUNT(*) FROM network_gis.pole p WHERE p.transformer_id = t.transformer_id) AS total_poles,
                    (
                        SELECT COUNT(*)
                        FROM cis.service_connection sc
                        JOIN network_gis.pole p ON p.pole_id = sc.pole_id
                        WHERE p.transformer_id = t.transformer_id
                    ) AS total_consumers,
                    (
                        SELECT COUNT(*)
                        FROM oms.outage o
                        WHERE o.affected_transformer_id = t.transformer_id AND o.status = 'ACTIVE'
                    ) AS active_outage_count
                FROM network_gis.transformer t
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                LEFT JOIN network_gis.feeder f ON f.feeder_id = t.feeder_id
                LEFT JOIN network_gis.substation s ON s.substation_id = f.substation_id
                WHERE t.transformer_id = :tid;
                """
            ),
            {"tid": t_node.transformer_id},
        )
    ).mappings().first()

    payload = t_node.model_dump()
    if enrich_row:
        payload.update(
            {
                "area_name": enrich_row["area_name"],
                "feeder_name": enrich_row["feeder_name"],
                "nominal_primary_voltage_kv": float(enrich_row["operating_voltage_kv"]) if enrich_row["operating_voltage_kv"] is not None else None,
                "substation_id": enrich_row["substation_id"],
                "substation_name": enrich_row["substation_name"],
                "total_poles": int(enrich_row["total_poles"] or 0),
                "total_consumers": int(enrich_row["total_consumers"] or 0),
                "active_outage_count": int(enrich_row["active_outage_count"] or 0),
                "resolution": res_meta.to_metadata(),
            }
        )

    area_label = (enrich_row["area_name"] if enrich_row and enrich_row["area_name"] else t_node.area_id)
    feeder_ref = f"feeder '{t_node.feeder_id}'" + (f" ({enrich_row['feeder_name']})" if enrich_row and enrich_row["feeder_name"] else "")
    sub_ref = f", substation '{enrich_row['substation_id']}'" if enrich_row and enrich_row["substation_id"] else ""
    rel_counts = (
        f", connected_poles={int(enrich_row['total_poles'] or 0)}, connected_consumers={int(enrich_row['total_consumers'] or 0)}, "
        f"active_outages={int(enrich_row['active_outage_count'] or 0)}"
        if enrich_row
        else ""
    )
    summary = (
        f"Distribution Transformer '{t_node.transformer_code}' ({t_node.transformer_id}) details: "
        f"capacity={t_node.capacity_kva} kVA, status={t_node.status}, division={t_node.division_id}, "
        f"area={area_label} ({t_node.area_id}), {feeder_ref}{sub_ref}{rel_counts}, "
        f"coordinates=({t_node.latitude}, {t_node.longitude})."
    )
    return ToolExecutionResult(
        data=payload,
        records_returned_count=1,
        source_record_ids=[t_node.transformer_id],
        summary=summary,
    )


async def handle_count_utility_entities(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    **kwargs,
) -> ToolExecutionResult:
    caller_role = kwargs.get("caller_role")
    entity_type = arguments["entity_type"]
    if caller_role == "customer_service" and entity_type in ("pole", "transformer", "feeder", "substation"):
        raise PermissionError(
            f"Direct network infrastructure asset queries for '{entity_type}' are restricted for customer_service role. "
            f"Permitted entity types for customer_service: consumer, outage."
        )

    # 1. Enforce Division Authorization Scope
    target_division = arguments.get("division")
    effective_division = division_scope
    if target_division:
        clean_target = target_division.upper().strip()
        if division_scope != "ALL" and clean_target != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Requested division '{clean_target}' is outside your authorized division scope '{division_scope}'."
            )
        effective_division = clean_target

    repo = NetworkRepository(session)
    area_name = arguments.get("area_name")
    status_filter = arguments.get("status_filter")
    status_norm = str(status_filter).strip().upper() if status_filter else None
    r_attr = arguments.get("attribute")
    r_min = arguments.get("min_value")
    r_max = arguments.get("max_value")
    r_min_incl = bool(arguments.get("min_inclusive", True))
    r_max_incl = bool(arguments.get("max_inclusive", True))
    r_start = arguments.get("start_date")
    r_end = arguments.get("end_date")
    r_start_incl = bool(arguments.get("start_inclusive", True))
    r_end_incl = bool(arguments.get("end_inclusive", True))
    r_tfrom = arguments.get("time_from")
    r_tto = arguments.get("time_to")
    r_tz = str(arguments.get("timezone") or "Asia/Kolkata")
    r_op = arguments.get("range_operation")

    res = await repo.count_entities(
        entity_type=entity_type,
        area_name=area_name,
        division_scope=effective_division,
        status_filter=status_filter,
        attribute=r_attr,
        min_value=r_min,
        max_value=r_max,
        min_inclusive=r_min_incl,
        max_inclusive=r_max_incl,
        start_date=r_start,
        end_date=r_end,
        start_inclusive=r_start_incl,
        end_inclusive=r_end_incl,
        time_from=r_tfrom,
        time_to=r_tto,
        timezone_name=r_tz,
        range_operation=r_op,
    )
    count = res["count"]
    label = format_asset_count(entity_type, count)
    area_str = f" in '{area_name}'" if area_name else ""
    div_str = f" in division '{effective_division}'" if target_division and not area_name else ""
    status_str = f" with status '{status_filter}'" if status_filter else ""

    # Include active vs restored breakdown for outage counts
    breakdown_str = ""
    if entity_type == "outage" and not (r_start or r_end or r_tfrom or r_tto or r_op):
        try:
            if not status_filter:
                active_res = await repo.count_entities(entity_type="outage", area_name=area_name, division_scope=effective_division, status_filter="ACTIVE")
                restored_res = await repo.count_entities(entity_type="outage", area_name=area_name, division_scope=effective_division, status_filter="RESTORED")
                breakdown_str = f" ({active_res['count']} active, {restored_res['count']} restored)"
                res["active_count"] = active_res["count"]
                res["restored_count"] = restored_res["count"]
            elif status_norm == "ACTIVE":
                restored_res = await repo.count_entities(entity_type="outage", area_name=area_name, division_scope=effective_division, status_filter="RESTORED")
                res["active_count"] = count
                res["restored_count"] = restored_res["count"]
            elif status_norm == "RESTORED":
                active_res = await repo.count_entities(entity_type="outage", area_name=area_name, division_scope=effective_division, status_filter="ACTIVE")
                res["active_count"] = active_res["count"]
                res["restored_count"] = count
        except Exception:
            pass

    total_domain = res.get("total_domain_records")
    unmapped_count = res.get("unmapped_records_count")

    mapping_disclosure = ""
    if area_name and entity_type == "consumer":
        mapping_disclosure = (
            f" (Area consumer count is resolved via service connections linked to mapped physical poles; "
            f"{total_domain} total domain consumer accounts across enclosing scope, with {unmapped_count} unmapped account(s) "
            f"excluded from spatial tallies)."
        )
    elif area_name and entity_type == "outage":
        extra_alt = (
            f" [{res['active_count']} active, {res['restored_count']} restored in '{area_name}']"
            if ("active_count" in res and "restored_count" in res)
            else ""
        )
        mapping_disclosure = (
            f" (Filtered area outage count for '{area_name}'{status_str} is resolved via geographically mapped transformers or feeders: {count}{extra_alt}. "
            f"Enclosing division scope '{effective_division}' total across all localities: {total_domain}, with {unmapped_count} unresolvable records)."
        )
    elif area_name and entity_type == "feeder":
        mapping_disclosure = (
            f" (Area feeder count is resolved via distribution transformers served in '{area_name}'; "
            f"{total_domain} total domain feeders in scope)."
        )
    elif area_name and total_domain is not None:
        unmapped_note = f", with {unmapped_count} unmapped/unresolved" if unmapped_count else ""
        mapping_disclosure = (
            f" (Direct GIS coordinate resolution in '{area_name}'; {total_domain} total domain {entity_type}s in scope{unmapped_note})."
        )

    scope_display = f"division '{effective_division}'" if target_division else f"authorized division scope '{division_scope}'"

    if area_name and area_name.lower() in ("visakhapatnam", "vizag", "vsp"):
        notice = (
            f"Notice: {count} is the count in the available synthetic demonstration dataset (calibrated Siripuram and "
            f"Madhurawada corridors) and not a complete real-world Visakhapatnam inventory."
        )
    else:
        notice = (
            f"Notice: The count ({count}) reflects the available synthetic demonstration dataset (calibrated Siripuram "
            f"and Madhurawada corridors) and does not represent an exhaustive real-world municipal inventory."
        )

    if status_filter == "PENDING_POLE_ALLOCATION":
        acct_note = " (account: CONS-EDGE-PENDING-01)" if count > 0 and (not target_division or target_division == "VISAKHAPATNAM-CENTRAL") else ""
        summary = (
            f"Counted {count} consumer accounts pending pole allocation for {scope_display}{acct_note}. {notice}"
        )
    else:
        if caller_role == "customer_service":
            res.pop("affected_transformer_ids", None)
            res.pop("distinct_affected_transformer_count", None)
            tx_note = ""
        else:
            tx_ids = res.get("affected_transformer_ids") or []
            distinct_tx = res.get("distinct_affected_transformer_count")
            if entity_type == "outage" and tx_ids:
                prefix = f" ({distinct_tx} distinct affected transformer(s))" if distinct_tx is not None else ""
                tx_note = f"{prefix} Affected transformer(s): {', '.join(tx_ids)}."
            else:
                tx_note = ""
        summary = (
            f"Counted {label}{div_str}{area_str}{status_str}{breakdown_str} for {scope_display}."
        )
        r_stats = res.get("range_stats") or {}
        if r_stats:
            rng_bits = []
            if r_min is not None or r_max is not None:
                rng_bits.append(format_bounds_label(kind="numeric", attribute=r_stats.get("attribute"), lower_bound=r_min, upper_bound=r_max, lower_inclusive=r_min_incl, upper_inclusive=r_max_incl, unit=r_stats.get("unit")))
            elif r_start is not None or r_end is not None:
                rng_bits.append(format_bounds_label(kind="datetime", attribute=r_stats.get("attribute"), lower_bound=r_start, upper_bound=r_end, lower_inclusive=r_start_incl, upper_inclusive=r_end_incl))
            elif r_tfrom is not None or r_tto is not None:
                rng_bits.append(format_bounds_label(kind="time_of_day", attribute=r_stats.get("attribute"), lower_bound=r_tfrom, upper_bound=r_tto, lower_inclusive=r_start_incl, upper_inclusive=r_end_incl))
            if r_stats.get("min_value") is not None or r_stats.get("max_value") is not None:
                u = f" {r_stats.get('unit')}" if r_stats.get("unit") and r_stats.get("range_kind") == "numeric" else ""
                rng_bits.append(f"min={r_stats.get('min_value')}{u}, max={r_stats.get('max_value')}{u}")
            if r_stats.get("distribution"):
                dist_txt = ", ".join(f"{d['value']}: {d['count']}" for d in r_stats["distribution"][:8])
                rng_bits.append(f"distribution=[{dist_txt}]")
            if r_stats.get("sample_records"):
                samp_ids = ", ".join(f"{s['record_id']} ({s.get(r_stats.get('attribute'))})" for s in r_stats["sample_records"][:5])
                rng_bits.append(f"sample records: {samp_ids}")
            if rng_bits:
                summary += " Range filter [" + "; ".join(rng_bits) + "]."
        summary += f"{tx_note}{mapping_disclosure} {notice}"

    if area_name:
        res["area_name"] = area_name
    if status_norm:
        res["status_filter"] = status_norm

    src_rec_ids = [str(s["record_id"]) for s in (res.get("sample_records") or []) if s.get("record_id")]
    return ToolExecutionResult(
        data=res,
        records_returned_count=count,
        source_record_ids=src_rec_ids,
        summary=summary,
    )


async def handle_get_outage_breakdown(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    """Retrieve operational outage breakdown and division comparison."""
    target_div = arguments.get("division")
    if target_div:
        target_div_clean = target_div.upper().strip()
        if division_scope != "ALL" and target_div_clean != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Requested division '{target_div_clean}' is outside your authorized division scope '{division_scope}'."
            )
        effective_scope = target_div_clean
    else:
        effective_scope = division_scope

    status_filter = arguments.get("status_filter")
    status_norm = str(status_filter).strip().upper() if status_filter else None
    r_start = arguments.get("start_date")
    r_end = arguments.get("end_date")
    r_start_incl = bool(arguments.get("start_inclusive", True))
    r_end_incl = bool(arguments.get("end_inclusive", True))
    r_tfrom = arguments.get("time_from")
    r_tto = arguments.get("time_to")
    r_tz = str(arguments.get("timezone") or "Asia/Kolkata")
    r_op = arguments.get("range_operation")

    rng_clauses: List[str] = []
    rng_params: Dict[str, Any] = {}
    if r_tfrom or r_tto:
        rng_clauses, rng_params = build_sql_range_clauses(
            "o.outage_start_at", kind="time_of_day",
            lower_bound=r_tfrom, upper_bound=r_tto,
            lower_inclusive=r_start_incl, upper_inclusive=r_end_incl,
            tz_name=r_tz, prefix="bd_tod",
        )
    elif r_start or r_end:
        rng_clauses, rng_params = build_sql_range_clauses(
            "o.outage_start_at", kind="datetime",
            lower_bound=r_start, upper_bound=r_end,
            lower_inclusive=r_start_incl, upper_inclusive=r_end_incl,
            tz_name=r_tz, prefix="bd_dt",
        )

    from sqlalchemy import text
    extra_rng_sql = "".join(f" AND {c}" for c in rng_clauses)
    sql = text(f"""
        SELECT division_id, status, count(*)
        FROM oms.outage o
        WHERE (:scope = 'ALL' OR o.division_id = :scope)
          {extra_rng_sql}
        GROUP BY division_id, status
        ORDER BY division_id, status;
    """)
    db_res = await session.execute(sql, {"scope": effective_scope, **rng_params})
    rows = db_res.fetchall()

    breakdown: Dict[str, Dict[str, int]] = {
        "VISAKHAPATNAM-NORTH": {"active": 0, "restored": 0, "total": 0},
        "VISAKHAPATNAM-CENTRAL": {"active": 0, "restored": 0, "total": 0},
        "VISAKHAPATNAM-SOUTH": {"active": 0, "restored": 0, "total": 0},
    }
    for div, st, cnt in rows:
        if div in breakdown:
            if st == "ACTIVE":
                breakdown[div]["active"] = cnt
            elif st == "RESTORED":
                breakdown[div]["restored"] = cnt
            breakdown[div]["total"] += cnt

    if effective_scope != "ALL":
        breakdown = {effective_scope: breakdown.get(effective_scope, {"active": 0, "restored": 0, "total": 0})}

    total_active = sum(b["active"] for b in breakdown.values())
    total_restored = sum(b["restored"] for b in breakdown.values())
    grand_total = sum(b["total"] for b in breakdown.values())

    max_active = max(b["active"] for b in breakdown.values()) if breakdown else 0
    highest_divs = [div.replace("VISAKHAPATNAM-", "").title() for div, b in breakdown.items() if b["active"] == max_active]

    if len(breakdown) > 1:
        if len(highest_divs) == 1:
            comparison_note = f"{highest_divs[0]} Division has the highest number of active outages ({max_active})."
        else:
            comparison_note = f"{' and '.join(highest_divs)} Divisions are tied with the highest active outages ({max_active} each)."
    else:
        comparison_note = ""

    div_summaries = []
    for div, b in breakdown.items():
        name = div.replace("VISAKHAPATNAM-", "").title()
        if status_norm == "ACTIVE":
            div_summaries.append(f"{name} ({b['active']} active, {b['total']} total; {b['restored']} restored excluded)")
        elif status_norm == "RESTORED":
            div_summaries.append(f"{name} ({b['restored']} restored, {b['total']} total; {b['active']} active excluded)")
        else:
            div_summaries.append(f"{name} ({b['active']} active, {b['restored']} restored, {b['total']} total)")

    if status_norm == "ACTIVE":
        summary = (
            f"Active Outages Breakdown (status_filter=ACTIVE): {'; '.join(div_summaries)}. "
            f"Filtered Total: {total_active} active ({total_restored} restored excluded, {grand_total} total). {comparison_note}"
        ).strip()
    elif status_norm == "RESTORED":
        summary = (
            f"Restored Outages Breakdown (status_filter=RESTORED): {'; '.join(div_summaries)}. "
            f"Filtered Total: {total_restored} restored ({total_active} active excluded, {grand_total} total)."
        ).strip()
    else:
        summary = (
            f"Operational Outage Breakdown: {'; '.join(div_summaries)}. "
            f"Circle Total: {total_active} active, {total_restored} restored ({grand_total} total). {comparison_note}"
        ).strip()

    labels = ["North", "Central", "South"] if effective_scope == "ALL" else [effective_scope.replace("VISAKHAPATNAM-", "").title()]
    chart_metric_key = "restored" if status_norm == "RESTORED" else "active"
    series = [
        breakdown.get("VISAKHAPATNAM-NORTH", {}).get(chart_metric_key, 0),
        breakdown.get("VISAKHAPATNAM-CENTRAL", {}).get(chart_metric_key, 0),
        breakdown.get("VISAKHAPATNAM-SOUTH", {}).get(chart_metric_key, 0),
    ] if effective_scope == "ALL" else [breakdown[effective_scope][chart_metric_key]]

    chart_data = {
        "type": "bar",
        "title": "Restored Outages by Division" if status_norm == "RESTORED" else "Active Outages by Division",
        "labels": labels,
        "series": series,
    }

    range_note = ""
    sample_outages: List[Dict[str, Any]] = []
    min_outage_ts = None
    max_outage_ts = None
    if rng_clauses or r_op in ("minimum", "maximum", "min_max", "list", "comparison"):
        status_sql_extra = " AND o.status = :out_st_f" if status_norm in ("ACTIVE", "RESTORED") else ""
        st_bind = {"out_st_f": status_norm} if status_norm in ("ACTIVE", "RESTORED") else {}
        mm_row = (
            await session.execute(
                text(f"SELECT MIN(o.outage_start_at) AS min_ts, MAX(o.outage_start_at) AS max_ts FROM oms.outage o WHERE (:scope = 'ALL' OR o.division_id = :scope){status_sql_extra}{extra_rng_sql}"),
                {"scope": effective_scope, **st_bind, **rng_params},
            )
        ).mappings().first()
        if mm_row:
            min_outage_ts = mm_row["min_ts"].isoformat() if hasattr(mm_row["min_ts"], "isoformat") else mm_row["min_ts"]
            max_outage_ts = mm_row["max_ts"].isoformat() if hasattr(mm_row["max_ts"], "isoformat") else mm_row["max_ts"]
        samp_rows = (
            await session.execute(
                text(
                    f"SELECT o.outage_id, o.division_id, o.status, o.cause_code, o.outage_start_at, o.restoration_at "
                    f"FROM oms.outage o WHERE (:scope = 'ALL' OR o.division_id = :scope){status_sql_extra}{extra_rng_sql} "
                    f"ORDER BY o.outage_start_at DESC, o.outage_id ASC LIMIT 15;"
                ),
                {"scope": effective_scope, **st_bind, **rng_params},
            )
        ).mappings().all()
        sample_outages = [
            {
                "outage_id": r["outage_id"],
                "division_id": r["division_id"],
                "status": r["status"],
                "cause_code": r["cause_code"],
                "outage_start_at": r["outage_start_at"].isoformat() if hasattr(r["outage_start_at"], "isoformat") else r["outage_start_at"],
                "restoration_at": r["restoration_at"].isoformat() if hasattr(r["restoration_at"], "isoformat") else r["restoration_at"],
            }
            for r in samp_rows
        ]
        lbl = (
            format_bounds_label(kind="time_of_day", attribute="outage_start_at", lower_bound=r_tfrom, upper_bound=r_tto, lower_inclusive=r_start_incl, upper_inclusive=r_end_incl)
            if (r_tfrom or r_tto)
            else format_bounds_label(kind="datetime", attribute="outage_start_at", lower_bound=r_start, upper_bound=r_end, lower_inclusive=r_start_incl, upper_inclusive=r_end_incl)
        )
        samp_str = ", ".join(o["outage_id"] for o in sample_outages[:5])
        range_note = f" Interval [{lbl}]" + (f" (earliest={min_outage_ts}, latest={max_outage_ts})" if min_outage_ts else "") + (f"; matching records: {samp_str}" if samp_str else "") + "."
        summary = (summary + range_note).strip()

    result_data: Dict[str, Any] = {
        "breakdown": breakdown,
        "division_scope": effective_scope,
        "total_active": total_active,
        "total_restored": total_restored,
        "grand_total": grand_total,
        "highest_active_divisions": highest_divs,
        "chart_data": chart_data,
        **({"status_filter": status_norm} if status_norm else {}),
        **(
            {"filtered_outage_counts": {div: b[chart_metric_key] for div, b in breakdown.items()}}
            if status_norm in ("ACTIVE", "RESTORED")
            else {}
        ),
        **({"outages": sample_outages, "min_outage_start_at": min_outage_ts, "max_outage_start_at": max_outage_ts} if (rng_clauses or r_op) else {}),
    }

    # Fetch affected transformer IDs and authoritative area extents only for GIS-authorized roles
    # (never expose infrastructure inventories or GIS localities to customer_service)
    if caller_role != "customer_service":
        target_outage_status = "RESTORED" if (status_filter and str(status_filter).strip().upper() == "RESTORED") else "ACTIVE"
        status_t_query = text(
            f"""
            SELECT DISTINCT o.affected_transformer_id, ab.area_name
            FROM oms.outage o
            LEFT JOIN network_gis.transformer t
              ON o.affected_transformer_id = t.transformer_id
             AND o.division_id = t.division_id
            LEFT JOIN network_gis.area_boundary ab
              ON t.area_id = ab.area_id
             AND t.division_id = ab.division_id
            WHERE o.status = :outage_status
              AND o.affected_transformer_id IS NOT NULL
              AND (:scope = 'ALL' OR o.division_id = :scope)
              {extra_rng_sql}
            ORDER BY o.affected_transformer_id;
            """
        )
        status_t_res = await session.execute(status_t_query, {"scope": effective_scope, "outage_status": target_outage_status, **rng_params})
        rows_status = status_t_res.fetchall()
        t_ids = [r[0] for r in rows_status]
        if target_outage_status == "RESTORED":
            result_data["restored_transformer_ids"] = t_ids
            result_data["highlight_status"] = "RESTORED"
        else:
            result_data["active_transformer_ids"] = t_ids
            result_data["highlight_status"] = "OUTAGE_ACTIVE"
        area_names = sorted({r[1] for r in rows_status if r[1]})
        if area_names:
            result_data["affected_area_names"] = area_names
            if len(area_names) == 1:
                result_data["affected_area_name"] = area_names[0]
            elif division_scope == "ALL":
                result_data["affected_area_name"] = "Visakhapatnam"
            else:
                result_data["affected_area_name"] = area_names[0]

    return ToolExecutionResult(
        data=result_data,
        records_returned_count=int(grand_total),
        source_record_ids=list(breakdown.keys()),
        summary=summary,
    )


async def handle_get_substation_downstream_tree(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    """Retrieve full downstream network tree starting at a 33/11kV Substation."""
    repo = NetworkRepository(session)
    substation_id, res_meta = await _resolve_canonical_entity(
        session,
        entity_type="substation",
        raw_identifier=arguments["substation_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )
    tree = await repo.get_substation_downstream_tree(
        substation_id=substation_id,
        division_scope=division_scope,
        include_consumers=False,
    )
    area_row = (
        await session.execute(
            text("SELECT area_name FROM network_gis.area_boundary WHERE area_id = :aid LIMIT 1;"),
            {"aid": tree.substation.area_id},
        )
    ).mappings().first()
    payload = tree.model_dump()
    payload["area_name"] = area_row["area_name"] if area_row else tree.substation.area_id
    payload["resolution"] = res_meta.to_metadata()
    summary = (
        f"Substation '{tree.substation.substation_name}' ({tree.substation.substation_id}, status={tree.substation.status}, "
        f"rated_voltage={tree.substation.voltage_kv} kV, rated_capacity={tree.substation.capacity_mva} MVA, area={payload['area_name']}) "
        f"feeds {tree.total_feeders} 11kV feeders, {tree.total_transformers} distribution transformers, "
        f"{tree.total_poles} poles, and serves {tree.total_consumers} consumers "
        f"in division '{tree.substation.division_id}'."
    )
    return ToolExecutionResult(
        data=payload,
        records_returned_count=tree.total_consumers,
        source_record_ids=[tree.substation.substation_id],
        summary=summary,
    )


async def handle_get_feeder_downstream_tree(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    """Retrieve downstream transformers, poles, and consumer counts under an 11kV Feeder."""
    repo = NetworkRepository(session)
    feeder_id, res_meta = await _resolve_canonical_entity(
        session,
        entity_type="feeder",
        raw_identifier=arguments["feeder_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )
    tree = await repo.get_feeder_downstream_tree(
        feeder_id=feeder_id,
        division_scope=division_scope,
        include_consumers=False,
    )
    out_rows = (
        await session.execute(
            text(
                "SELECT outage_id, status, cause_code, outage_start_at FROM oms.outage "
                "WHERE affected_feeder_id = :fid AND status = 'ACTIVE' ORDER BY outage_start_at DESC;"
            ),
            {"fid": tree.feeder.feeder_id},
        )
    ).mappings().all()
    rated_mva = round(
        math.sqrt(3) * float(tree.feeder.operating_voltage_kv) * float(tree.feeder.max_capacity_amps) / 1000.0,
        2,
    )
    total_dts_kva = round(sum(float(t.transformer.capacity_kva) for t in tree.transformers), 2)
    payload = tree.model_dump()
    payload["rated_apparent_power_mva"] = rated_mva
    payload["total_downstream_transformer_kva"] = total_dts_kva
    payload["active_outages"] = [
        {
            "outage_id": r["outage_id"],
            "status": r["status"],
            "cause_code": r["cause_code"],
            "outage_start_at": r["outage_start_at"].isoformat() if hasattr(r["outage_start_at"], "isoformat") else r["outage_start_at"],
        }
        for r in out_rows
    ]
    payload["resolution"] = res_meta.to_metadata()

    summary = (
        f"Feeder '{tree.feeder.feeder_name}' ({tree.feeder.feeder_id}, status={tree.feeder.status}, "
        f"nominal_voltage={tree.feeder.operating_voltage_kv} kV, max_rated_ampacity={tree.feeder.max_capacity_amps} A, "
        f"derived_thermal_ceiling={rated_mva} MVA) feeds {tree.total_transformers} distribution transformers "
        f"(total installed DTS capacity {total_dts_kva} kVA), {tree.total_poles} poles, and {tree.total_consumers} consumers "
        f"from substation '{tree.feeder.substation_id}' in division '{tree.feeder.division_id}'."
    )
    return ToolExecutionResult(
        data=payload,
        records_returned_count=tree.total_consumers,
        source_record_ids=[tree.feeder.feeder_id],
        summary=summary,
    )


async def handle_lookup_session_permissions(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    check_action = arguments.get("check_action")
    target_area = (arguments.get("target_area") or "").strip() or None
    allowed_tools = sorted([t.name for t in tool_registry._tools.values() if caller_role in t.allowed_roles])

    from sqlalchemy import text
    from backend.app.gateway.workspace_explainer import FEATURE_DESCRIPTIONS, _ROLE_ALLOWED_TABS

    # Authoritative locality lookup strictly from verified JWT division_scope
    auth_rows = (
        await session.execute(
            text(
                "SELECT area_id, area_name, division_id "
                "FROM network_gis.area_boundary "
                "WHERE area_id != 'AREA-VSP-CIRCLE' "
                "ORDER BY division_id ASC, area_name ASC;"
            )
        )
    ).mappings().all()
    permitted_areas = [
        {"area_id": r["area_id"], "area_name": r["area_name"], "division_id": r["division_id"]}
        for r in auth_rows
        if division_scope == "ALL" or r["division_id"] == division_scope
    ]
    authorized_localities = [a["area_name"] for a in permitted_areas] if caller_role != "customer_service" else []
    authorized_feature_names = [
        FEATURE_DESCRIPTIONS[(caller_role, t)]["name"]
        for t in _ROLE_ALLOWED_TABS.get(caller_role, ())
        if (caller_role, t) in FEATURE_DESCRIPTIONS
    ]

    target_area_check: Optional[Dict[str, Any]] = None
    if target_area:
        matched_row = next((r for r in auth_rows if r["area_name"].lower() == target_area.lower()), None)
        if caller_role == "customer_service":
            target_area_check = {
                "target_area": matched_row["area_name"] if matched_row else target_area,
                "decision": "RESTRICTED_GIS",
                "permitted_for_gis": False,
                "permitted_for_consumers": True,
                "explanation": (
                    f"Physical GIS infrastructure inspection of '{matched_row['area_name'] if matched_row else target_area}' is RESTRICTED "
                    f"under Customer Service data-minimization rules (no GIS map, coordinates, transformers, or poles exposed). "
                    f"You ARE permitted to look up consumer accounts and complaint records in Consumer Directory / Customer Lookup without GIS assets."
                ),
            }
        elif not matched_row:
            target_area_check = {
                "target_area": target_area,
                "decision": "NOT_MODELED",
                "permitted_for_gis": False,
                "explanation": f"'{target_area}' is not one of the modeled Visakhapatnam demonstration localities ({', '.join(authorized_localities)}).",
            }
        elif division_scope == "ALL" or matched_row["division_id"] == division_scope:
            target_area_check = {
                "target_area": matched_row["area_name"],
                "division_id": matched_row["division_id"],
                "decision": "ALLOWED",
                "permitted_for_gis": True,
                "explanation": (
                    f"ALLOWED: As '{caller_role}' with JWT assigned division '{division_scope}', "
                    f"you are authorized to inspect '{matched_row['area_name']}' (division: {matched_row['division_id']})."
                ),
            }
        else:
            target_area_check = {
                "target_area": matched_row["area_name"],
                "division_id": matched_row["division_id"],
                "decision": "DENIED_DIVISION",
                "permitted_for_gis": False,
                "explanation": (
                    f"NOT PERMITTED: '{matched_row['area_name']}' belongs to division '{matched_row['division_id']}', "
                    f"outside your JWT assigned division scope '{division_scope}'."
                ),
            }

    role_descriptions = {
        "control_room": "Control Room Operator with circle-wide visibility across all operational divisions.",
        "field_engineer": f"Field Engineer with operational access strictly scoped to division '{division_scope}'.",
        "customer_service": "Customer Service Agent with read access to consumer accounts and outage status (PII-protected; GIS restricted).",
        "auditor": "Compliance Auditor with read-only access to all domain records and governance audit logs.",
    }
    role_desc = role_descriptions.get(caller_role, f"Role: {caller_role}")

    # Capabilities
    capabilities = []
    if caller_role in ("control_room", "field_engineer", "auditor"):
        capabilities.append(f"Inspect upstream and downstream electrical hierarchy (transformers, poles, feeders, substations) under scope '{division_scope}'.")
        capabilities.append(f"Retrieve physical pole attributes, coordinates, and GIS mapping status via get_pole_details.")
        capabilities.append(f"Retrieve physical transformer attributes, capacity, and specifications via get_transformer_details.")
        capabilities.append(f"Execute GIS spatial asset searches under scope '{division_scope}'.")
        capabilities.append(f"View detailed outage records and linked work orders under scope '{division_scope}'.")
    if caller_role in ("control_room", "field_engineer", "customer_service", "auditor"):
        capabilities.append("Trace consumer upstream power supply path to feeding substation.")
        capabilities.append("Check consumer active power outage status and power restoration status.")
        capabilities.append("Query entity counts and statistics across permitted utility tables.")
    if caller_role in ("control_room", "auditor"):
        capabilities.append("Inspect governance audit query logs and tool execution traces.")

    # Prohibitions
    prohibitions = [
        "Conversational operational writes, breaker trips, and remote switching are strictly disabled.",
        "Field crew dispatch and work order creation are disabled in read-only conversational mode.",
        "Operational record status updates (e.g. outage updates) are write operations not permitted in this read-only POC.",
        "Direct database modifications (INSERT, UPDATE, DELETE) are permanently revoked for gateway sessions.",
    ]
    if caller_role == "field_engineer":
        prohibitions.append(f"Cross-division access to assets outside '{division_scope}' is strictly denied by the policy engine.")
    elif caller_role == "customer_service":
        prohibitions.append("Direct GIS spatial asset searches, transformer internal hierarchy lookups, and physical pole details are restricted for this role.")

    action_decision = None
    if check_action:
        if check_action in ("update_outage_status", "update_outage", "update_work_order", "update", "modify", "write"):
            action_decision = {
                "action": check_action,
                "tool_execution_decision": "PERMIT",
                "action_decision": "DENIED",
                "decision": "DENIED",
                "restriction_category": "READ_ONLY",
                "explanation": (
                    "Operational updates such as updating an outage status ('update_outage_status') are write operations that are "
                    "strictly PROHIBITED in this read-only conversational POC. The gateway provides read permissions to inspect outage status "
                    "and details (via 'get_consumer_outage_status' and 'get_outage_details'), but outage updates are not available in the current read-only POC."
                ),
            }
        elif check_action in ("dispatch_crew", "dispatch", "switch", "breaker_switching"):
            action_decision = {
                "action": check_action,
                "tool_execution_decision": "PERMIT",
                "action_decision": "DENIED",
                "decision": "DENIED",
                "restriction_category": "UNSUPPORTED",
                "explanation": f"Operational action '{check_action}' is disabled in this demonstration environment.",
            }
        elif check_action in ("data_access_scope", "data_access", "access_data", "accessible_data"):
            if caller_role == "customer_service":
                desc = (
                    f"Assigned Division (JWT): 'ALL' (consumer & complaint scope ONLY). "
                    f"Authorized GIS Localities: 0 (Direct network GIS infrastructure queries — coordinates, transformers, feeders, substations, and poles — are RESTRICTED). "
                    f"Authorized Features: {', '.join(authorized_feature_names)}. "
                    f"Permitted Data: Access to consumer accounts and consumer outage statuses (PII-minimized), individual consumer Supply Path, complaint dockets, and division outage counts (without GIS asset IDs or coordinates)."
                )
            elif caller_role == "auditor":
                loc_cnt = len(authorized_localities)
                loc_list = ", ".join(authorized_localities)
                desc = (
                    f"Assigned Division (JWT): '{division_scope}'. "
                    f"Authorized Localities ({loc_cnt} {'locality' if loc_cnt == 1 else 'localities'}): {loc_list}. "
                    f"Authorized Features ({len(authorized_feature_names)}): {', '.join(authorized_feature_names)}. "
                    f"Permitted Network Access: Regulatory Auditor holds full compliance read-only access across '{division_scope}' including audit logs, tool traces, schema provenance, GIS infrastructure, topology trees, and outages."
                )
            elif caller_role == "field_engineer":
                loc_cnt = len(authorized_localities)
                loc_list = ", ".join(authorized_localities)
                desc = (
                    f"Assigned Division (JWT): '{division_scope}'. "
                    f"Authorized Localities ({loc_cnt} {'locality' if loc_cnt == 1 else 'localities'}): {loc_list}. "
                    f"Authorized Features ({len(authorized_feature_names)}): {', '.join(authorized_feature_names)}. "
                    f"Permitted Network Access: GIS infrastructure (substations, feeders, transformers, poles), topology trees, and outages strictly under '{division_scope}'. "
                    f"Cross-division queries outside '{division_scope}' will be denied."
                )
            else:
                loc_cnt = len(authorized_localities)
                loc_list = ", ".join(authorized_localities)
                scope_phrase = (
                    "circle-wide read access across ALL divisions"
                    if division_scope == "ALL"
                    else f"read access strictly under '{division_scope}'"
                )
                desc = (
                    f"Assigned Division (JWT): '{division_scope}'. "
                    f"Authorized Localities ({loc_cnt} {'locality' if loc_cnt == 1 else 'localities'}): {loc_list}. "
                    f"Authorized Features ({len(authorized_feature_names)}): {', '.join(authorized_feature_names)}. "
                    f"Permitted Network Access: {scope_phrase} covering GIS infrastructure (substations, feeders, transformers, poles), topology trees, and outages."
                )
            if target_area_check:
                desc = f"{target_area_check['explanation']} | {desc}"
            action_decision = {
                "action": check_action,
                "tool_execution_decision": "PERMIT",
                "action_decision": "ALLOWED" if (not target_area_check or target_area_check["decision"] == "ALLOWED") else "RESTRICTED",
                "decision": target_area_check["decision"] if target_area_check else "ALLOWED",
                "restriction_category": "SCOPED_READ",
                "explanation": desc,
            }
        elif check_action in ("restricted_operations", "restricted", "restrictions", "restricted_for_my_role"):
            role_specific = ""
            if caller_role == "customer_service":
                role_specific = " For customer_service, direct GIS spatial asset searches, transformer internal hierarchies, and pole details are restricted."
            elif caller_role == "field_engineer":
                role_specific = f" For field_engineer, accessing assets outside division '{division_scope}' is strictly restricted."
            action_decision = {
                "action": check_action,
                "tool_execution_decision": "PERMIT",
                "action_decision": "RESTRICTED",
                "decision": "RESTRICTED",
                "restriction_category": "READ_ONLY_POC",
                "explanation": (
                    f"Operational write operations (grid switching, crew dispatch, outage status updates, direct database modification) "
                    f"are strictly restricted across all roles in this read-only POC.{role_specific}"
                ),
            }
        else:
            action_decision = {
                "action": check_action,
                "tool_execution_decision": "PERMIT",
                "action_decision": "DENIED",
                "decision": "DENIED",
                "restriction_category": "UNSUPPORTED",
                "explanation": f"Action '{check_action}' is not supported or permitted via natural language queries.",
            }

    data = {
        "user_role": caller_role,
        "division_scope": division_scope,
        "assigned_division": division_scope,
        "authorized_localities": authorized_localities,
        "authorized_localities_count": len(authorized_localities),
        "authorized_features": authorized_feature_names,
        "gis_access_restricted": caller_role == "customer_service",
        "target_area_check": target_area_check,
        "role_description": role_desc,
        "tool_execution_authorization": "PERMIT",
        "allowed_tools": allowed_tools,
        "permitted_capabilities": capabilities,
        "prohibited_operations": prohibitions,
        "action_check": action_decision,
    }

    if action_decision:
        summary = (
            f"[ACTION-LEVEL DECISION: {action_decision['decision']} ({action_decision['restriction_category']})] "
            f"(Note: Permission inquiry tool execution is PERMITTED for this session, but requested operational action is {action_decision['decision']}). "
            f"{action_decision['explanation']}"
        )
    else:
        tools_str = ", ".join(allowed_tools)
        summary = (
            f"Authenticated as '{caller_role}' (scope: '{division_scope}'). "
            f"Permitted tools: {tools_str}. "
            f"Security boundary: Read-only access enforced. Operational writes, switching, and dispatch are disabled in conversational mode."
        )

    return ToolExecutionResult(
        data=data,
        records_returned_count=len(allowed_tools),
        source_record_ids=[],
        summary=summary,
    )


async def handle_get_poles_by_transformer(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = GisRepository(session)
    transformer_id, _ = await _resolve_canonical_entity(
        session,
        entity_type="transformer",
        raw_identifier=arguments["transformer_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )

    geojson_result = await repo.get_poles_by_transformer(
        transformer_id=transformer_id,
        division_scope=division_scope,
    )

    source_ids = [f.id for f in geojson_result.features]
    count = len(geojson_result.features)
    transformer_code = geojson_result.metadata.get("transformer_code", transformer_id) if geojson_result.metadata else transformer_id

    summary = (
        f"Retrieved {count} physical poles connected to Distribution Transformer "
        f"'{transformer_code}' ({transformer_id}) under division scope '{division_scope}'."
    )

    return ToolExecutionResult(
        data=geojson_result,
        records_returned_count=count,
        source_record_ids=source_ids,
        summary=summary,
    )


# -----------------------------------------------------------------------------
# Handlers for Stage 5 Operational Queries & Conflict Detection Tools
# -----------------------------------------------------------------------------

async def handle_get_consumer_outage_status(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = OperationalRepository(session)
    customer_id, _ = await _resolve_canonical_entity(
        session,
        entity_type="consumer",
        raw_identifier=arguments["customer_id"],
        division_scope=division_scope,
        caller_role=caller_role,
    )
    res = await repo.get_consumer_outage_status(
        customer_id=customer_id,
        division_scope=division_scope,
        caller_role=caller_role,
    )

    source_ids = [res.customer.customer_id]
    if res.service_connection:
        source_ids.append(res.service_connection.connection_id)
    if res.network_path.pole_id:
        source_ids.append(res.network_path.pole_id)
    if res.network_path.transformer_id:
        source_ids.append(res.network_path.transformer_id)
    if res.network_path.feeder_id:
        source_ids.append(res.network_path.feeder_id)
    for o in res.outages:
        source_ids.append(o.outage_id)
        for w in o.work_orders:
            source_ids.append(w.work_order_id)
    for c in res.complaints:
        source_ids.append(c.complaint_id)

    # Unique source IDs preserving order
    deduped_source_ids = list(dict.fromkeys(source_ids))

    if res.has_active_outage:
        summary = (
            f"Consumer '{customer_id}' has {res.active_outages_count} active upstream outage incident record(s) "
            f"linked to connected Transformer '{res.network_path.transformer_code or res.network_path.transformer_id}' "
            f"or Feeder '{res.network_path.feeder_name or res.network_path.feeder_id}' (upstream supply interrupted)."
        )
    elif not res.network_path.is_complete:
        summary = (
            f"Consumer '{customer_id}' has incomplete network hierarchy: {res.network_path.gap_reason}."
        )
    else:
        if res.restored_outages_count > 0:
            status_note = " (OMS status: RESTORED)"
        elif res.cancelled_outages_count > 0:
            status_note = " (OMS status: CANCELLED)"
        else:
            status_note = ""
        summary = (
            f"Consumer '{customer_id}' power supply normal{status_note}; no active electrical outages detected on connected "
            f"Transformer '{res.network_path.transformer_code or res.network_path.transformer_id}'."
        )

    return ToolExecutionResult(
        data=res,
        records_returned_count=len(res.outages),
        source_record_ids=deduped_source_ids,
        summary=summary,
    )


async def handle_get_outage_details(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    repo = OperationalRepository(session)
    outage_id = arguments["outage_id"]
    res = await repo.get_outage_details(
        outage_id=outage_id,
        division_scope=division_scope,
    )

    source_ids = [res.outage_id]
    if res.affected_transformer_id:
        source_ids.append(res.affected_transformer_id)
    if res.affected_feeder_id:
        source_ids.append(res.affected_feeder_id)
    for w in res.work_orders:
        source_ids.append(w.work_order_id)
    for c in res.complaints:
        source_ids.append(c.complaint_id)

    deduped_source_ids = list(dict.fromkeys(source_ids))

    restoration_str = (
        f", restoration_at: {res.restoration_at.isoformat()}"
        if res.restoration_at is not None
        else ", restoration_at: None (active or unrecorded)"
    )
    summary = (
        f"Outage '{res.outage_id}' status: {res.status}, cause: {res.cause_code}{restoration_str}. "
        f"{len(res.work_orders)} associated work order(s), {res.linked_complaints_count} linked complaint(s)."
    )

    return ToolExecutionResult(
        data=res,
        records_returned_count=1 + len(res.work_orders),
        source_record_ids=deduped_source_ids,
        summary=summary,
    )


async def handle_get_outage_affected_transformers(
    session: AsyncSession,
    arguments: Dict[str, Any],
    division_scope: str,
    caller_role: str = "control_room",
    **kwargs,
) -> ToolExecutionResult:
    """Retrieve distinct distribution transformers associated with matching outage records."""
    if caller_role == "customer_service":
        raise PermissionError(
            "Direct outage-affected distribution transformer queries are restricted for customer_service role."
        )

    repo = OperationalRepository(session)
    res = await repo.get_outage_affected_transformers(
        area_name=arguments.get("area_name"),
        division=arguments.get("division"),
        status_filter=arguments.get("status_filter") or "ACTIVE",
        division_scope=division_scope,
    )

    if res.area_name:
        scope_desc = f"area '{res.area_name}' (division scope: '{res.division_scope}')"
    elif res.division_scope != "ALL":
        scope_desc = f"division '{res.division_scope}'"
    else:
        scope_desc = "authorized circle scope 'ALL'"

    st_label = res.status_filter if res.status_filter != "ALL" else "ACTIVE/RESTORED"
    header = (
        f"Distinct affected transformers in {scope_desc}: "
        f"{res.distinct_affected_transformers_count} distinct distribution transformer(s) with {st_label} outages "
        f"(outage records: {res.matching_outage_records_count}; "
        f"total distribution transformers in scope: {res.total_transformers_in_scope})."
    )

    if res.distinct_affected_transformers_count == 0:
        detail_part = f" No distribution transformers have {st_label} outages in {scope_desc}."
    else:
        grouped: Dict[tuple, List[Any]] = {}
        for item in res.affected_transformers:
            key = (item.division_id, item.area_name or "Unspecified Locality")
            grouped.setdefault(key, []).append(item)

        group_strs: List[str] = []
        for (div_id, loc_label), items in grouped.items():
            div_short = div_id.replace("VISAKHAPATNAM-", "")
            item_tokens: List[str] = []
            for it in items:
                code_part = f" ({it.transformer_code})" if it.transformer_code else ""
                cnt_part = f" [{it.outage_count} outages]" if it.outage_count > 1 else ""
                item_tokens.append(f"{it.transformer_id}{code_part}{cnt_part}")
            group_outage_sum = sum(it.outage_count for it in items)
            group_strs.append(
                f"{div_short} / {loc_label} ({len(items)} transformer(s), {group_outage_sum} outage record(s)): "
                + ", ".join(item_tokens)
            )
        detail_part = " Affected transformers by division and locality — " + "; ".join(group_strs) + "."

    unresolved_notes: List[str] = []
    if res.unresolved_outage_count > 0:
        unresolved_notes.append(
            f"Unresolved transformer associations: {res.unresolved_outage_count} matching outage record(s) "
            f"({', '.join(res.unresolved_outage_ids)}) could not be associated with a distribution transformer record."
        )
    if res.unassociated_division_outage_count > 0:
        unresolved_notes.append(
            f"{res.unassociated_division_outage_count} unlocalized outage record(s) in the enclosing division "
            f"have neither a transformer nor feeder association."
        )
    if not unresolved_notes:
        unresolved_notes.append("Unresolved transformer associations: 0 outage records in scope lack a transformer link.")

    summary = f"{header}{detail_part} {' '.join(unresolved_notes)}"
    source_ids = list(dict.fromkeys(res.affected_transformer_ids + res.unresolved_outage_ids))

    return ToolExecutionResult(
        data=res,
        records_returned_count=res.distinct_affected_transformers_count,
        source_record_ids=source_ids,
        summary=summary,
    )


# -----------------------------------------------------------------------------
# Registry Class
# -----------------------------------------------------------------------------

class ToolRegistry:
    """Central registry for gateway tools."""

    def __init__(self):
        self._tools: Dict[str, ToolDefinition] = {}
        self._register_stage3_tools()
        self._register_stage4_tools()
        self._register_stage5_tools()
        self._register_intelligence_tools()
        self._register_feature_tools()

    def _register_stage3_tools(self):
        # 1. get_consumer_upstream_hierarchy
        self.register_tool(
            ToolDefinition(
                name="get_consumer_upstream_hierarchy",
                description="Retrieve full upstream electrical supply path from a consumer account to its feeding substation.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "customer_id": {
                            "type": "string",
                            "description": "Unique consumer account ID (e.g. 'CONS-VSP-0000001').",
                        }
                    },
                    "required": ["customer_id"],
                    "additionalProperties": False,
                },
                param_model=GetConsumerUpstreamHierarchyParams,
                allowed_roles={"control_room", "field_engineer", "customer_service", "auditor"},
                handler=handle_get_consumer_upstream_hierarchy,
            )
        )

        # 2. get_transformer_hierarchy
        self.register_tool(
            ToolDefinition(
                name="get_transformer_hierarchy",
                description="Upstream and downstream electrical traversal for a distribution transformer.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "transformer_id": {
                            "type": "string",
                            "description": "Unique Distribution Transformer identifier (e.g. 'DTS-VSP-0001').",
                        }
                    },
                    "required": ["transformer_id"],
                    "additionalProperties": False,
                },
                param_model=GetTransformerHierarchyParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_transformer_hierarchy,
            )
        )

        # 3. get_pole_connected_consumers
        self.register_tool(
            ToolDefinition(
                name="get_pole_connected_consumers",
                description="List all consumer accounts physically connected to a specified pole.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "pole_id": {
                            "type": "string",
                            "description": "Unique physical pole ID (e.g. 'POL-VSP-000001').",
                        }
                    },
                    "required": ["pole_id"],
                    "additionalProperties": False,
                },
                param_model=GetPoleConnectedConsumersParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_pole_connected_consumers,
            )
        )

    def _register_stage4_tools(self):
        # 4. search_assets_by_geographic_area
        self.register_tool(
            ToolDefinition(
                name="search_assets_by_geographic_area",
                description=(
                    "Locate coordinate-enabled distribution transformers and substations in a named locality "
                    "or circle-wide area, strictly filtered by caller division scope."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "area_name": {
                            "type": "string",
                            "description": "Name of locality or circle-wide area (e.g. 'Siripuram', 'Visakhapatnam').",
                        },
                        "asset_type": {
                            "type": "string",
                            "enum": ["substation", "transformer", "pole", "all"],
                            "description": "Type of assets to retrieve: 'substation', 'transformer', 'pole', or 'all' (default: 'all').",
                        },
                        "status_filter": {
                            "type": "string",
                            "description": "Optional status filter (e.g. 'ACTIVE', 'IN_SERVICE').",
                        },
                    },
                    "required": ["area_name"],
                    "additionalProperties": False,
                },
                param_model=SearchAssetsByGeographicAreaParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_search_assets_by_geographic_area,
            )
        )

        # 5. get_poles_by_transformer (On-Demand GIS Drilldown)
        self.register_tool(
            ToolDefinition(
                name="get_poles_by_transformer",
                description=(
                    "Query coordinate-enabled physical poles connected to a specific distribution transformer "
                    "for high-zoom map drilldown."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "transformer_id": {
                            "type": "string",
                            "description": "Unique Distribution Transformer identifier (e.g. 'DTS-VSP-0001').",
                        }
                    },
                    "required": ["transformer_id"],
                    "additionalProperties": False,
                },
                param_model=GetPolesByTransformerParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_poles_by_transformer,
            )
        )

    def _register_stage5_tools(self):
        # 6. get_consumer_outage_status
        self.register_tool(
            ToolDefinition(
                name="get_consumer_outage_status",
                description=(
                    "Determine whether a specific consumer is affected by an active outage by correlating "
                    "their consumer account, service connection, and network hierarchy with OMS outage records "
                    "and associated WFM work orders."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "customer_id": {
                            "type": "string",
                            "description": "Unique consumer account ID (e.g. 'CONS-VSP-0000001').",
                        }
                    },
                    "required": ["customer_id"],
                    "additionalProperties": False,
                },
                param_model=GetConsumerOutageStatusParams,
                allowed_roles={"control_room", "field_engineer", "customer_service", "auditor"},
                handler=handle_get_consumer_outage_status,
            )
        )

        # 7. get_outage_details
        self.register_tool(
            ToolDefinition(
                name="get_outage_details",
                description=(
                    "Retrieve a detailed, evidence-grounded view of a specific OMS outage, its affected network assets, "
                    "associated WFM work orders, linked CIS complaints, and deterministically detected conflicts."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "outage_id": {
                            "type": "string",
                            "description": "Unique OMS Outage record ID (e.g. 'OUT-VSP-ACT-0001' or 'OUT-CONFLICT-01').",
                        }
                    },
                    "required": ["outage_id"],
                    "additionalProperties": False,
                },
                param_model=GetOutageDetailsParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_outage_details,
            )
        )

    def _register_intelligence_tools(self):
        # 8. count_utility_entities
        self.register_tool(
            ToolDefinition(
                name="count_utility_entities",
                description=(
                    "Count distribution utility entities (poles, transformers, feeders, substations, consumers, outages) "
                    "with optional geographic area and status constraints, strictly filtered by caller division scope."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "entity_type": {
                            "type": "string",
                            "enum": ["pole", "transformer", "feeder", "substation", "consumer", "outage"],
                            "description": "Entity category to count: 'pole', 'transformer', 'feeder', 'substation', 'consumer', or 'outage'.",
                        },
                        "area_name": {
                            "type": "string",
                            "description": "Optional registered locality or circle boundary name (e.g. 'Visakhapatnam', 'Madhurawada').",
                        },
                        "division": {
                            "type": "string",
                            "description": "Optional operational division ('VISAKHAPATNAM-NORTH', 'VISAKHAPATNAM-SOUTH', 'VISAKHAPATNAM-CENTRAL').",
                        },
                        "status_filter": {
                            "type": "string",
                            "description": "Optional status filter, e.g. 'ACTIVE', 'IN_SERVICE', 'RESTORED'.",
                        },
                    },
                    "required": ["entity_type"],
                    "additionalProperties": False,
                },
                param_model=CountUtilityEntitiesParams,
                allowed_roles={"control_room", "field_engineer", "customer_service", "auditor"},
                handler=handle_count_utility_entities,
            )
        )

        # 9. get_outage_breakdown (Operational Outage Breakdown & Division Comparison)
        self.register_tool(
            ToolDefinition(
                name="get_outage_breakdown",
                description=(
                    "Retrieve comparative operational outage counts, active vs restored breakdown across divisions, "
                    "and identify divisions with the highest active outage burden."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "division": {
                            "type": "string",
                            "description": "Optional target division ('VISAKHAPATNAM-NORTH', 'VISAKHAPATNAM-SOUTH', 'VISAKHAPATNAM-CENTRAL').",
                        },
                        "status_filter": {
                            "type": "string",
                            "description": "Optional status constraint ('ACTIVE' or 'RESTORED').",
                        },
                    },
                    "additionalProperties": False,
                },
                param_model=GetOutageBreakdownParams,
                allowed_roles={"control_room", "field_engineer", "customer_service", "auditor"},
                handler=handle_get_outage_breakdown,
            )
        )

        # 10. get_substation_downstream_tree
        self.register_tool(
            ToolDefinition(
                name="get_substation_downstream_tree",
                description=(
                    "Retrieve the downstream hierarchy, feeder corridors, distribution transformers, LT poles, "
                    "and consumer tallies served by a 33/11kV Substation."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "substation_id": {
                            "type": "string",
                            "description": "Unique 33/11kV Substation identifier (e.g. 'SUB-VSP-001', 'SUB-VSP-002').",
                        }
                    },
                    "required": ["substation_id"],
                    "additionalProperties": False,
                },
                param_model=GetSubstationDownstreamTreeParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_substation_downstream_tree,
            )
        )

        # 11. get_feeder_downstream_tree
        self.register_tool(
            ToolDefinition(
                name="get_feeder_downstream_tree",
                description=(
                    "Retrieve downstream distribution transformers, LT poles, and connected consumer counts "
                    "under an 11kV Feeder corridor."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "feeder_id": {
                            "type": "string",
                            "description": "Unique 11kV Feeder identifier (e.g. 'FDR-VSP-001', 'FDR-VSP-004').",
                        }
                    },
                    "required": ["feeder_id"],
                    "additionalProperties": False,
                },
                param_model=GetFeederDownstreamTreeParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_feeder_downstream_tree,
            )
        )

        # 12. lookup_session_permissions
        self.register_tool(
            ToolDefinition(
                name="lookup_session_permissions",
                description=(
                    "Retrieve the authoritative operational capabilities, permitted tools, data division scope, "
                    "and security restrictions associated with the caller's verified authenticated session."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "check_action": {
                            "type": "string",
                            "description": "Optional specific operational action to check authorization for (e.g. 'update_outage_status', 'dispatch').",
                        },
                    },
                    "additionalProperties": False,
                },
                param_model=LookupSessionPermissionsParams,
                allowed_roles={"control_room", "field_engineer", "customer_service", "auditor"},
                handler=handle_lookup_session_permissions,
            )
        )

        # 13. get_pole_details (Dedicated Entity Detail Retrieval)
        self.register_tool(
            ToolDefinition(
                name="get_pole_details",
                description="Retrieve physical attributes, coordinates, and GIS mapping status for a specific distribution pole.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "pole_id": {
                            "type": "string",
                            "description": "Unique physical pole identifier or code (e.g. 'POL-VSP-000001' or 'P-00001').",
                        }
                    },
                    "required": ["pole_id"],
                    "additionalProperties": False,
                },
                param_model=GetPoleDetailsParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_pole_details,
            )
        )

        # 14. get_transformer_details (Dedicated Entity Detail Retrieval)
        self.register_tool(
            ToolDefinition(
                name="get_transformer_details",
                description="Retrieve physical attributes, specifications, capacity, and coordinates for a specific distribution transformer without hierarchy or connected poles.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "transformer_id": {
                            "type": "string",
                            "description": "Unique Distribution Transformer identifier or code (e.g. 'DTS-VSP-0001' or 'TR-0001').",
                        }
                    },
                    "required": ["transformer_id"],
                    "additionalProperties": False,
                },
                param_model=GetTransformerDetailsParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_transformer_details,
            )
        )

    def _register_feature_tools(self):
        # 15. get_dashboard_kpis
        self.register_tool(
            ToolDefinition(
                name="get_dashboard_kpis",
                description=(
                    "Retrieve live PostgreSQL Grid Dashboard KPIs: grid inventory counts, operational outages/work orders/"
                    "complaints/conflicts, consumer categories, and IEEE 1366 SAIFI/SAIDI/CAIDI indices (role & division scoped)."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "division": {"type": "string", "description": "Optional division filter."},
                        "focus": {"type": "string", "description": "Optional focus: overview, inventory, outages, reliability, work_orders, complaints, categories."},
                        "status_filter": {
                            "type": "string",
                            "enum": ["ACTIVE", "RESTORED", "ALL"],
                            "description": "Optional outage status filter ('ACTIVE', 'RESTORED', or 'ALL').",
                        },
                    },
                    "additionalProperties": False,
                },
                param_model=GetDashboardKpisParams,
                allowed_roles={"control_room", "field_engineer", "customer_service", "auditor"},
                handler=handle_get_dashboard_kpis,
            )
        )

        # 16. get_work_order_details
        self.register_tool(
            ToolDefinition(
                name="get_work_order_details",
                description="Retrieve WFM field maintenance work order details (WO-* or partial ID) or division work order summaries joined with OMS outages.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "work_order_id": {"type": "string", "description": "Work Order ID or suffix (e.g. 'WO-VSP-0103' or '0103')."},
                        "outage_id": {"type": "string", "description": "Optional linked Outage ID or suffix."},
                        "transformer_id": {"type": "string", "description": "Optional Transformer ID (e.g. 'DTS-VSP-0092') to check linked outages and crews."},
                        "division": {"type": "string", "description": "Optional division filter."},
                        "status_filter": {"type": "string", "description": "Optional status ('CREATED', 'ASSIGNED', 'EN_ROUTE', 'ON_SITE', 'COMPLETED', 'OPEN')."},
                        "priority": {"type": "string", "description": "Optional priority ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW')."},
                        "locality": {"type": "string", "description": "Optional locality filter (e.g. 'Madhurawada')."},
                        "search": {"type": "string", "description": "Optional partial work order, feeder, asset, or outage search text."},
                    },
                    "additionalProperties": False,
                },
                param_model=GetWorkOrderDetailsParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_work_order_details,
            )
        )

        # 17. get_complaint_details
        self.register_tool(
            ToolDefinition(
                name="get_complaint_details",
                description="Retrieve CIS customer complaint dockets (CMP-* or partial ID) or summaries filtered by consumer, division, locality, status, category, or search.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "complaint_id": {"type": "string", "description": "Complaint ID or partial suffix (e.g. 'CMP-VSP-00001')."},
                        "customer_id": {"type": "string", "description": "Optional Consumer ID."},
                        "division": {"type": "string", "description": "Optional division filter."},
                        "status_filter": {"type": "string", "description": "Optional status ('REGISTERED', 'ACKNOWLEDGED', 'IN_PROGRESS', 'RESOLVED', 'CLOSED', 'OPEN')."},
                        "category": {"type": "string", "description": "Optional category ('NO_POWER', 'VOLTAGE_FLUCTUATION', 'SPARKING', 'BILLING')."},
                        "locality": {"type": "string", "description": "Optional locality filter."},
                        "search": {"type": "string", "description": "Optional partial ID or complaint search text."},
                    },
                    "additionalProperties": False,
                },
                param_model=GetComplaintDetailsParams,
                allowed_roles={"control_room", "customer_service", "auditor"},
                handler=handle_get_complaint_details,
            )
        )

        # 18. search_consumer_directory
        self.register_tool(
            ToolDefinition(
                name="search_consumer_directory",
                description="Search and summarize the Consumer Directory by query, division, locality, connection_status, or supply_status (PII-minimized for CS).",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Optional ID or meter search string."},
                        "division": {"type": "string", "description": "Optional division filter."},
                        "locality": {"type": "string", "description": "Optional locality filter."},
                        "connection_status": {"type": "string", "description": "Optional CONNECTED or PENDING_POLE_ALLOCATION."},
                        "supply_status": {"type": "string", "description": "Optional UPSTREAM_OUTAGE_DETECTED, NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED, NOT_ENERGIZED_NOT_APPLICABLE."},
                        "limit": {"type": "integer", "description": "Sample limit (1-25)."},
                    },
                    "additionalProperties": False,
                },
                param_model=SearchConsumerDirectoryParams,
                allowed_roles={"control_room", "customer_service", "auditor"},
                handler=handle_search_consumer_directory,
            )
        )

        # 19. get_audit_analytics
        self.register_tool(
            ToolDefinition(
                name="get_audit_analytics",
                description="Retrieve governance audit analytics, denied-query counts, top denial reasons, search/time-filtered audit logs, or inspect a request UUID/prefix with full parent/child traces.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "request_id": {"type": "string", "description": "Optional full audit UUIDv4 or hex prefix (e.g. 'd4f19e8e')."},
                        "overall_status": {"type": "string", "description": "Optional SUCCESS, DENIED, FAILED."},
                        "policy_decision": {"type": "string", "description": "Optional PERMIT or DENY."},
                        "user_role": {"type": "string", "description": "Optional role filter."},
                        "user_id": {"type": "string", "description": "Optional user_id filter."},
                        "search": {"type": "string", "description": "Optional free-text search over request ID, query, intent, or reason."},
                        "time_hint": {"type": "string", "description": "Optional local time hint such as '4:50 PM' or '16:50'."},
                        "failure_stage": {"type": "string", "description": "Optional failure stage filter: 'planner', 'tool_execution', or 'all'."},
                        "candidate_index": {"type": "integer", "description": "Optional 1-based ordinal selection index across matching audit candidates."},
                        "limit": {"type": "integer", "description": "Recent entries limit (1-25)."},
                    },
                    "additionalProperties": False,
                },
                param_model=GetAuditAnalyticsParams,
                allowed_roles={"auditor", "control_room"},
                handler=handle_get_audit_analytics,
            )
        )

        # 20. get_system_provenance
        self.register_tool(
            ToolDefinition(
                name="get_system_provenance",
                description="Retrieve live PostgreSQL 16 schema health, table row counts across network_gis/cis/oms/wfm/audit, and data provenance disclosures.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "schema_name": {"type": "string", "description": "Optional schema ('network_gis', 'cis', 'oms', 'wfm', 'audit')."},
                    },
                    "additionalProperties": False,
                },
                param_model=GetSystemProvenanceParams,
                allowed_roles={"control_room", "field_engineer", "customer_service", "auditor"},
                handler=handle_get_system_provenance,
            )
        )

        # 21. get_outage_affected_transformers
        self.register_tool(
            ToolDefinition(
                name="get_outage_affected_transformers",
                description=(
                    "Retrieve distinct distribution transformer IDs, transformer codes, division/locality context, "
                    "matching outage counts, total transformer counts, and unresolved outage counts for outage-affected transformers."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "area_name": {
                            "type": "string",
                            "description": "Optional registered locality or circle boundary name (e.g. 'Siripuram', 'Madhurawada').",
                        },
                        "division": {
                            "type": "string",
                            "description": "Optional operational division ('VISAKHAPATNAM-NORTH', 'VISAKHAPATNAM-SOUTH', 'VISAKHAPATNAM-CENTRAL').",
                        },
                        "status_filter": {
                            "type": "string",
                            "enum": ["ACTIVE", "RESTORED", "ALL"],
                            "description": "Outage status filter ('ACTIVE', 'RESTORED', or 'ALL'). Defaults to 'ACTIVE'.",
                        },
                    },
                    "additionalProperties": False,
                },
                param_model=GetOutageAffectedTransformersParams,
                allowed_roles={"control_room", "field_engineer", "auditor"},
                handler=handle_get_outage_affected_transformers,
            )
        )

    def register_tool(self, tool_def: ToolDefinition):
        self._tools[tool_def.name] = tool_def

    def get_tool(self, tool_name: str) -> Optional[ToolDefinition]:
        return self._tools.get(tool_name)

    def is_tool_allowed(self, tool_name: str) -> bool:
        return tool_name in self._tools

    def list_tools_for_role(self, role: str) -> List[Dict[str, Any]]:
        """Return OpenAI / Anthropic compatible tool definitions for tools permitted for this role."""
        tools = []
        for t in self._tools.values():
            if role in t.allowed_roles:
                tools.append({
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters_schema,
                    },
                })
        return tools

    def list_all_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters_schema,
                },
            }
            for t in self._tools.values()
        ]


# Singleton instance
tool_registry = ToolRegistry()
