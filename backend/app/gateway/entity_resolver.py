"""Universal Domain Entity Resolution Layer for C2-07.

Implements a deterministic, DB-backed, role- and division-scoped 7-tier entity
resolver across all utility GIS, CIS, OMS, WFM, and Audit entities:
  1. Exact canonical identifier
  2. Exact display/asset code (TR-0129, P-05686, MTR-..., area_name, etc.)
  3. Entity-type-specific identifier normalization + scoped lookup (0129 -> DTS-VSP-0129)
  4. Explicit UI workspace context selection (map/table row selection)
  5. Conversational history reference (respecting rejected candidates)
  6. Locality or relationship description lookup
  7. Honest ambiguity disambiguation (max 5 candidates) or explicit NOT_FOUND
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Literal, Optional, Sequence
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.gateway.domain_catalog import (
    DOMAIN_ENTITY_CATALOG,
    normalize_identifier_candidate,
)


ResolutionStatus = Literal[
    "RESOLVED",
    "AMBIGUOUS",
    "NOT_FOUND",
    "CROSS_DIVISION_DENIED",
    "ROLE_RESTRICTED",
]

MAX_DISAMBIGUATION_CANDIDATES = 5


class AmbiguousEntityError(Exception):
    """Raised when an entity reference matches multiple authorized records requiring clarification."""

    def __init__(
        self,
        message: str,
        *,
        entity_type: str,
        original_input: str,
        candidates: List[Dict[str, Any]],
    ) -> None:
        super().__init__(message)
        self.entity_type = entity_type
        self.original_input = original_input
        self.candidates = candidates[:MAX_DISAMBIGUATION_CANDIDATES]


@dataclass
class EntityResolutionResult:
    status: ResolutionStatus
    entity_type: str
    original_input: str
    canonical_id: Optional[str] = None
    display_code: Optional[str] = None
    division_id: Optional[str] = None
    resolution_tier: str = "none"
    normalized_input: Optional[str] = None
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    rejected_candidates: List[str] = field(default_factory=list)
    clarification_message: Optional[str] = None
    not_found_reason: Optional[str] = None
    denial_reason: Optional[str] = None
    matched_record: Optional[Dict[str, Any]] = None

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "entity_type": self.entity_type,
            "original_input": self.original_input,
            "normalized_input": self.normalized_input,
            "canonical_id": self.canonical_id,
            "display_code": self.display_code,
            "division_id": self.division_id,
            "resolution_tier": self.resolution_tier,
            "candidate_count": len(self.candidates),
            "rejected_candidates": list(self.rejected_candidates),
        }


def _infer_entity_type(raw_token: str, explicit_hint: Optional[str] = None) -> str:
    hint = str(explicit_hint or "").strip().lower()
    if hint and hint != "unknown":
        return hint
    up = (raw_token or "").strip().upper()
    if up.startswith(("DTS-", "TR-")):
        return "transformer"
    if up.startswith(("POL-", "P-")):
        return "pole"
    if up.startswith("FDR-"):
        return "feeder"
    if up.startswith("SUB-"):
        return "substation"
    if up.startswith("CONS-"):
        return "consumer"
    if up.startswith(("CONN-", "MTR-")):
        return "service_connection"
    if up.startswith("OUT-"):
        return "outage"
    if up.startswith("WO-"):
        return "work_order"
    if up.startswith("CMP-"):
        return "complaint"
    if up.startswith("AREA-"):
        return "area_boundary"
    if re.fullmatch(DOMAIN_ENTITY_CATALOG["audit_log"].canonical_regex, up, re.IGNORECASE):
        return "audit_log"
    return "unknown"


class UniversalEntityResolver:
    """Profile- and division-aware entity resolver grounded strictly in PostgreSQL."""

    def __init__(
        self,
        session: AsyncSession,
        division_scope: str = "ALL",
        caller_role: str = "control_room",
    ) -> None:
        self.session = session
        self.division_scope = (division_scope or "ALL").strip().upper()
        self.caller_role = (caller_role or "control_room").strip().lower()

    def _is_role_restricted(self, entity_type: str) -> bool:
        if self.caller_role != "customer_service":
            return False
        spec = DOMAIN_ENTITY_CATALOG.get(entity_type)
        return bool(spec and spec.restricted_for_customer_service)

    async def resolve(
        self,
        raw_token: Optional[str],
        *,
        expected_entity_type: Optional[str] = None,
        locality: Optional[str] = None,
        user_context: Optional[Dict[str, Any]] = None,
        suffix_only: bool = False,
        match_mode: Literal["auto", "exact", "contains"] = "auto",
    ) -> EntityResolutionResult:
        """Resolve an entity identifier, display code, context item, or suffix reference."""
        raw = (raw_token or "").strip()
        et = _infer_entity_type(raw, expected_entity_type)

        if et != "unknown" and self._is_role_restricted(et):
            return EntityResolutionResult(
                status="ROLE_RESTRICTED",
                entity_type=et,
                original_input=raw,
                denial_reason=(
                    f"Access denied: Entity type '{et}' belongs to restricted infrastructure/dispatch "
                    f"records outside Customer Service authorization."
                ),
            )

        rejected_set = {
            str(r).strip().upper()
            for r in ((user_context or {}).get("rejected_entity_ids") or [])
            if str(r).strip()
        }

        # Tiers 1-3: Explicit ID / display code / entity-normalized numeric lookup
        if raw:
            if et == "unknown":
                return await self._resolve_without_entity_type(raw, locality=locality, rejected_set=rejected_set)
            res = await self._resolve_typed_identifier(
                entity_type=et,
                raw=raw,
                locality=locality,
                rejected_set=rejected_set,
                suffix_only=suffix_only,
                match_mode=match_mode,
            )
            if res.status != "NOT_FOUND" or raw:
                return res

        # Tier 4 & Tier 5: Context selection & recent conversational entities
        ctx_res = await self._resolve_from_context(
            entity_type=et,
            user_context=user_context or {},
            rejected_set=rejected_set,
        )
        if ctx_res is not None:
            return ctx_res

        return EntityResolutionResult(
            status="NOT_FOUND",
            entity_type=et,
            original_input=raw,
            not_found_reason=f"No {et if et != 'unknown' else 'utility'} identifier was provided or active in session context.",
        )

    async def _resolve_without_entity_type(
        self,
        raw: str,
        *,
        locality: Optional[str],
        rejected_set: set[str],
    ) -> EntityResolutionResult:
        """Probe unambiguous display patterns only when entity type was unspecified."""
        up = raw.upper()
        for prefix_et in (
            "transformer",
            "pole",
            "feeder",
            "substation",
            "consumer",
            "service_connection",
            "outage",
            "work_order",
            "complaint",
            "area_boundary",
            "audit_log",
        ):
            inferred = _infer_entity_type(up, None)
            if inferred == prefix_et:
                return await self._resolve_typed_identifier(
                    entity_type=prefix_et,
                    raw=raw,
                    locality=locality,
                    rejected_set=rejected_set,
                )

        # Bare digits without entity type: check ambiguous matches across authorized entity tables
        if re.fullmatch(r"\d{1,7}", up):
            cands: List[Dict[str, Any]] = []
            for probe_et in ("transformer", "pole", "feeder", "substation", "consumer", "work_order", "complaint", "outage"):
                if self._is_role_restricted(probe_et):
                    continue
                sub_res = await self._resolve_typed_identifier(
                    entity_type=probe_et,
                    raw=up,
                    locality=locality,
                    rejected_set=rejected_set,
                )
                if sub_res.status == "RESOLVED" and sub_res.matched_record:
                    cands.append(self._format_candidate(probe_et, sub_res.matched_record))
                elif sub_res.status == "AMBIGUOUS":
                    cands.extend(sub_res.candidates)
            if len(cands) == 1:
                only = cands[0]
                return EntityResolutionResult(
                    status="RESOLVED",
                    entity_type=only["entity_type"],
                    original_input=raw,
                    canonical_id=only["canonical_id"],
                    display_code=only.get("display_code"),
                    division_id=only.get("division_id"),
                    resolution_tier="normalized_entity_id",
                    normalized_input=only["canonical_id"],
                    matched_record=only,
                )
            if len(cands) > 1:
                trimmed = cands[:MAX_DISAMBIGUATION_CANDIDATES]
                return EntityResolutionResult(
                    status="AMBIGUOUS",
                    entity_type="unknown",
                    original_input=raw,
                    candidates=trimmed,
                    clarification_message=self._build_clarification_prompt(raw, "utility entity", trimmed),
                )

        return EntityResolutionResult(
            status="NOT_FOUND",
            entity_type="unknown",
            original_input=raw,
            not_found_reason=f"Unable to map '{raw}' to any supported utility entity.",
        )

    async def _resolve_typed_identifier(
        self,
        *,
        entity_type: str,
        raw: str,
        locality: Optional[str],
        rejected_set: set[str],
        suffix_only: bool = False,
        match_mode: Literal["auto", "exact", "contains"] = "auto",
    ) -> EntityResolutionResult:
        norm = normalize_identifier_candidate(entity_type, raw)
        exact_cands: List[str] = norm["exact_candidates"]
        suffix_pat: Optional[str] = norm["suffix_pattern"]
        raw_up = raw.strip().upper()

        # Fetch rows matching exact canonical/display candidates first
        all_rows: List[Dict[str, Any]] = []
        tier = "exact_canonical_id"

        if not suffix_only and match_mode != "contains":
            exact_rows = await self._query_candidates(
                entity_type=entity_type,
                exact_tokens=exact_cands,
                suffix_pat=None,
                contains_token=None,
                locality=locality,
            )
            if exact_rows:
                all_rows = exact_rows
                if raw_up == str(exact_rows[0]["canonical_id"]).upper():
                    tier = "exact_canonical_id"
                elif exact_rows[0].get("display_code") and raw_up == str(exact_rows[0]["display_code"]).upper():
                    tier = "exact_display_code"
                else:
                    tier = "normalized_entity_id"

        # Fallback: numeric suffix or explicit contains search ONLY when not already uniquely resolved
        if not all_rows and (suffix_only or match_mode == "contains" or suffix_pat):
            if match_mode == "contains":
                all_rows = await self._query_candidates(
                    entity_type=entity_type,
                    exact_tokens=[],
                    suffix_pat=None,
                    contains_token=raw_up,
                    locality=locality,
                )
                tier = "normalized_entity_id"
            elif suffix_pat:
                all_rows = await self._query_candidates(
                    entity_type=entity_type,
                    exact_tokens=[],
                    suffix_pat=suffix_pat,
                    contains_token=None,
                    locality=locality,
                )
                tier = "normalized_entity_id"

        # If locality filter narrowed to 0, re-check without locality so we don't hide cross-locality errors unless division blocks
        if not all_rows and locality and match_mode != "contains":
            unfiltered = await self._query_candidates(
                entity_type=entity_type,
                exact_tokens=exact_cands if not suffix_only else [],
                suffix_pat=suffix_pat if (suffix_only or not exact_cands) else None,
                contains_token=None,
                locality=None,
            )
            if unfiltered:
                all_rows = unfiltered

        if not all_rows:
            return EntityResolutionResult(
                status="NOT_FOUND",
                entity_type=entity_type,
                original_input=raw,
                normalized_input=exact_cands[0] if exact_cands else raw_up,
                not_found_reason=f"{entity_type.replace('_', ' ').title()} '{raw}' was not found in authoritative records.",
            )

        # Filter rejected IDs if non-empty and alternatives remain
        if rejected_set:
            non_rejected = [r for r in all_rows if str(r["canonical_id"]).upper() not in rejected_set]
            if non_rejected:
                all_rows = non_rejected

        # Apply caller division scope authorization
        scoped_rows = [
            r
            for r in all_rows
            if self.division_scope == "ALL"
            or str(r.get("division_id") or "").upper() in (self.division_scope, "ALL")
        ]

        if not scoped_rows:
            first_out = all_rows[0]
            return EntityResolutionResult(
                status="CROSS_DIVISION_DENIED",
                entity_type=entity_type,
                original_input=raw,
                canonical_id=str(first_out["canonical_id"]),
                display_code=first_out.get("display_code"),
                division_id=first_out.get("division_id"),
                normalized_input=str(first_out["canonical_id"]),
                denial_reason=(
                    f"Access denied: {entity_type.replace('_', ' ').title()} '{first_out['canonical_id']}' "
                    f"belongs to division '{first_out.get('division_id')}', which is outside your authorized "
                    f"division scope '{self.division_scope}'."
                ),
            )

        # If locality explicitly requested and narrows >1 down cleanly, prefer locality match
        if locality and len(scoped_rows) > 1:
            loc_low = locality.strip().lower()
            loc_rows = [r for r in scoped_rows if str(r.get("locality") or "").lower() == loc_low]
            if loc_rows:
                scoped_rows = loc_rows

        if len(scoped_rows) == 1:
            match = scoped_rows[0]
            return EntityResolutionResult(
                status="RESOLVED",
                entity_type=entity_type,
                original_input=raw,
                canonical_id=str(match["canonical_id"]),
                display_code=match.get("display_code"),
                division_id=match.get("division_id"),
                resolution_tier=tier,
                normalized_input=str(match["canonical_id"]),
                matched_record=match,
            )

        cands = [self._format_candidate(entity_type, r) for r in scoped_rows[:MAX_DISAMBIGUATION_CANDIDATES]]
        return EntityResolutionResult(
            status="AMBIGUOUS",
            entity_type=entity_type,
            original_input=raw,
            normalized_input=exact_cands[0] if exact_cands else raw_up,
            resolution_tier=tier,
            candidates=cands,
            clarification_message=self._build_clarification_prompt(raw, entity_type, cands),
        )

    async def _resolve_from_context(
        self,
        *,
        entity_type: str,
        user_context: Dict[str, Any],
        rejected_set: set[str],
    ) -> Optional[EntityResolutionResult]:
        selected_candidates: List[tuple[str, str, str]] = []
        sel_asset = user_context.get("selected_asset_id")
        sel_asset_type = str(user_context.get("selected_asset_type") or "").strip().lower()
        sel_cons = user_context.get("selected_consumer_id")

        if sel_cons and entity_type in ("consumer", "unknown"):
            selected_candidates.append(("consumer", str(sel_cons), "context_selection"))
        if sel_asset:
            inferred_sel_et = _infer_entity_type(str(sel_asset), sel_asset_type or None)
            if entity_type in ("unknown", inferred_sel_et):
                selected_candidates.append((inferred_sel_et, str(sel_asset), "context_selection"))

        for ent in reversed(user_context.get("last_discussed_entities") or []):
            if not isinstance(ent, dict) or not ent.get("id"):
                continue
            ent_id = str(ent["id"]).strip()
            ent_t = _infer_entity_type(ent_id, ent.get("type"))
            if entity_type in ("unknown", ent_t):
                selected_candidates.append((ent_t, ent_id, "conversational_reference"))

        for cand_et, cand_id, tier_name in selected_candidates:
            if cand_id.upper() in rejected_set:
                continue
            if self._is_role_restricted(cand_et):
                return EntityResolutionResult(
                    status="ROLE_RESTRICTED",
                    entity_type=cand_et,
                    original_input=cand_id,
                    denial_reason=f"Access denied: '{cand_et}' is restricted for Customer Service.",
                )
            sub_res = await self._resolve_typed_identifier(
                entity_type=cand_et,
                raw=cand_id,
                locality=None,
                rejected_set=rejected_set,
            )
            if sub_res.status == "RESOLVED":
                sub_res.resolution_tier = tier_name
                return sub_res
        return None

    async def _query_candidates(
        self,
        *,
        entity_type: str,
        exact_tokens: Sequence[str],
        suffix_pat: Optional[str],
        contains_token: Optional[str],
        locality: Optional[str],
    ) -> List[Dict[str, Any]]:
        """Execute parameterized SQL candidate queries per entity table."""
        sql_map = {
            "transformer": """
                SELECT t.transformer_id AS canonical_id,
                       t.transformer_code AS display_code,
                       t.division_id,
                       COALESCE(ab.area_name, t.area_id) AS locality,
                       t.status,
                       t.feeder_id AS parent_id
                FROM network_gis.transformer t
                LEFT JOIN network_gis.area_boundary ab
                  ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE {cond}
                ORDER BY t.transformer_id ASC
                LIMIT 6;
            """,
            "pole": """
                SELECT p.pole_id AS canonical_id,
                       p.pole_code AS display_code,
                       p.division_id,
                       ab.area_name AS locality,
                       p.status,
                       p.transformer_id AS parent_id
                FROM network_gis.pole p
                LEFT JOIN network_gis.transformer t ON t.transformer_id = p.transformer_id
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE {cond}
                ORDER BY p.pole_id ASC
                LIMIT 6;
            """,
            "feeder": """
                SELECT f.feeder_id AS canonical_id,
                       f.feeder_name AS display_code,
                       f.division_id,
                       CAST(NULL AS VARCHAR) AS locality,
                       f.status,
                       f.substation_id AS parent_id
                FROM network_gis.feeder f
                WHERE {cond}
                ORDER BY f.feeder_id ASC
                LIMIT 6;
            """,
            "substation": """
                SELECT s.substation_id AS canonical_id,
                       s.substation_name AS display_code,
                       s.division_id,
                       COALESCE(ab.area_name, s.area_id) AS locality,
                       s.status,
                       s.area_id AS parent_id
                FROM network_gis.substation s
                LEFT JOIN network_gis.area_boundary ab
                  ON ab.area_id = s.area_id AND ab.division_id = s.division_id
                WHERE {cond}
                ORDER BY s.substation_id ASC
                LIMIT 6;
            """,
            "consumer": """
                SELECT c.customer_id AS canonical_id,
                       sc.meter_number AS display_code,
                       c.division_id,
                       ab.area_name AS locality,
                       c.account_status AS status,
                       sc.pole_id AS parent_id
                FROM cis.consumer c
                LEFT JOIN cis.service_connection sc ON sc.customer_id = c.customer_id AND sc.division_id = c.division_id
                LEFT JOIN network_gis.pole p ON p.pole_id = sc.pole_id AND p.division_id = sc.division_id
                LEFT JOIN network_gis.transformer t ON t.transformer_id = p.transformer_id AND t.division_id = p.division_id
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE {cond}
                ORDER BY c.customer_id ASC
                LIMIT 6;
            """,
            "service_connection": """
                SELECT sc.connection_id AS canonical_id,
                       sc.meter_number AS display_code,
                       sc.division_id,
                       ab.area_name AS locality,
                       sc.connection_status AS status,
                       sc.customer_id AS parent_id
                FROM cis.service_connection sc
                LEFT JOIN network_gis.pole p ON p.pole_id = sc.pole_id AND p.division_id = sc.division_id
                LEFT JOIN network_gis.transformer t ON t.transformer_id = p.transformer_id AND t.division_id = p.division_id
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE {cond}
                ORDER BY sc.connection_id ASC
                LIMIT 6;
            """,
            "outage": """
                SELECT o.outage_id AS canonical_id,
                       o.cause_code AS display_code,
                       o.division_id,
                       ab.area_name AS locality,
                       o.status,
                       COALESCE(o.affected_transformer_id, o.affected_feeder_id) AS parent_id
                FROM oms.outage o
                LEFT JOIN network_gis.transformer t ON t.transformer_id = o.affected_transformer_id
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE {cond}
                ORDER BY CASE WHEN o.status = 'ACTIVE' THEN 0 ELSE 1 END, o.outage_id ASC
                LIMIT 6;
            """,
            "work_order": """
                SELECT w.work_order_id AS canonical_id,
                       w.priority AS display_code,
                       w.division_id,
                       ab.area_name AS locality,
                       w.status,
                       w.outage_id AS parent_id
                FROM wfm.work_order w
                LEFT JOIN oms.outage o ON o.outage_id = w.outage_id
                LEFT JOIN network_gis.transformer t ON t.transformer_id = o.affected_transformer_id
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE {cond}
                ORDER BY w.work_order_id ASC
                LIMIT 6;
            """,
            "complaint": """
                SELECT cmp.complaint_id AS canonical_id,
                       cmp.category AS display_code,
                       cmp.division_id,
                       ab.area_name AS locality,
                       cmp.status,
                       cmp.customer_id AS parent_id
                FROM cis.complaint cmp
                LEFT JOIN cis.service_connection sc ON sc.customer_id = cmp.customer_id AND sc.division_id = cmp.division_id
                LEFT JOIN network_gis.pole p ON p.pole_id = sc.pole_id AND p.division_id = sc.division_id
                LEFT JOIN network_gis.transformer t ON t.transformer_id = p.transformer_id AND t.division_id = p.division_id
                LEFT JOIN network_gis.area_boundary ab ON ab.area_id = t.area_id AND ab.division_id = t.division_id
                WHERE {cond}
                ORDER BY cmp.complaint_id ASC
                LIMIT 6;
            """,
            "area_boundary": """
                SELECT ab.area_id AS canonical_id,
                       ab.area_name AS display_code,
                       ab.division_id,
                       ab.area_name AS locality,
                       'ACTIVE' AS status,
                       CAST(NULL AS VARCHAR) AS parent_id
                FROM network_gis.area_boundary ab
                WHERE {cond}
                ORDER BY ab.area_id ASC
                LIMIT 6;
            """,
        }
        template = sql_map.get(entity_type)
        if not template:
            return []

        col_pairs = {
            "transformer": ("t.transformer_id", "t.transformer_code"),
            "pole": ("p.pole_id", "p.pole_code"),
            "feeder": ("f.feeder_id", "f.feeder_name"),
            "substation": ("s.substation_id", "s.substation_name"),
            "consumer": ("c.customer_id", "sc.meter_number"),
            "service_connection": ("sc.connection_id", "sc.meter_number"),
            "outage": ("o.outage_id", None),
            "work_order": ("w.work_order_id", None),
            "complaint": ("cmp.complaint_id", None),
            "area_boundary": ("ab.area_id", "ab.area_name"),
        }
        id_col, code_col = col_pairs[entity_type]
        params: Dict[str, Any] = {}
        cond_parts: List[str] = []

        if exact_tokens:
            params["exact_tokens"] = [t.upper() for t in exact_tokens]
            if code_col:
                cond_parts.append(f"(UPPER({id_col}) = ANY(:exact_tokens) OR UPPER({code_col}) = ANY(:exact_tokens))")
            else:
                cond_parts.append(f"UPPER({id_col}) = ANY(:exact_tokens)")
        elif suffix_pat:
            params["suffix_pat"] = suffix_pat.upper()
            if code_col:
                cond_parts.append(f"(UPPER({id_col}) LIKE :suffix_pat OR UPPER({code_col}) LIKE :suffix_pat)")
            else:
                cond_parts.append(f"UPPER({id_col}) LIKE :suffix_pat")
        elif contains_token:
            params["contains_pat"] = f"%{contains_token.upper()}%"
            if code_col:
                cond_parts.append(f"(UPPER({id_col}) LIKE :contains_pat OR UPPER({code_col}) LIKE :contains_pat)")
            else:
                cond_parts.append(f"UPPER({id_col}) LIKE :contains_pat")
        else:
            return []

        sql_text = template.format(cond=" AND ".join(cond_parts))
        rows = (await self.session.execute(text(sql_text), params)).mappings().all()
        return [dict(r) for r in rows]

    @staticmethod
    def _format_candidate(entity_type: str, row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "entity_type": entity_type,
            "canonical_id": str(row.get("canonical_id") or ""),
            "display_code": row.get("display_code"),
            "division_id": row.get("division_id"),
            "locality": row.get("locality"),
            "status": row.get("status"),
            "parent_id": row.get("parent_id"),
        }

    @staticmethod
    def _build_clarification_prompt(raw: str, entity_type: str, candidates: List[Dict[str, Any]]) -> str:
        et_label = entity_type.replace("_", " ")
        lines = [
            f"Multiple {et_label} records matched '{raw}' within your authorized scope. Please confirm which one you mean:"
        ]
        for idx, c in enumerate(candidates[:MAX_DISAMBIGUATION_CANDIDATES], start=1):
            parts = [f"`{c['canonical_id']}`"]
            if c.get("display_code") and c.get("display_code") != c.get("canonical_id"):
                parts.append(f"code `{c['display_code']}`")
            if c.get("division_id"):
                parts.append(str(c["division_id"]))
            if c.get("locality"):
                parts.append(str(c["locality"]))
            if c.get("status"):
                parts.append(f"status={c['status']}")
            lines.append(f"{idx}. " + " · ".join(parts))
        return "\n".join(lines)


async def resolve_entity_for_tool(
    session: AsyncSession,
    *,
    entity_type: str,
    raw_identifier: str,
    division_scope: str,
    caller_role: str = "control_room",
    suffix_only: bool = False,
) -> EntityResolutionResult:
    """Resolve an identifier for tool execution, preserving canonical exact/code normalization."""
    resolver = UniversalEntityResolver(session, division_scope=division_scope, caller_role=caller_role)
    return await resolver.resolve(
        raw_identifier,
        expected_entity_type=entity_type,
        suffix_only=suffix_only,
    )
