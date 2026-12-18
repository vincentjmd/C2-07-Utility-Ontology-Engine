"""Deterministic SQL Repository for Operational Outage & Cross-System Correlation.

Strict Constraints:
- Parameterized SQL queries only (no dynamic string interpolation).
- Enforces caller's division authorization scope. Never trusts user-supplied division inputs.
- Cross-system joins across cis.consumer, cis.service_connection, network_gis assets,
  oms.outage, wfm.work_order, and cis.complaint.
- Zero invented values: restoration_at remains None if missing or active.
- Provenance tracking with explicit source_updated_at versus retrieved_at distinction.
"""

from datetime import datetime, timezone
from decimal import Decimal
import re
from typing import Dict, List, Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.schemas.operational import (
    ConsumerSummary,
    ServiceConnectionSummary,
    NetworkPathSummary,
    WorkOrderSummary,
    ComplaintSummary,
    OutageSummary,
    ConsumerOutageStatusResponse,
    OutageDetailsResponse,
    AffectedTransformerItem,
    DivisionOutageTransformerSummary,
    OutageAffectedTransformersResponse,
    WorkOrderListItem,
    WorkOrderListResponse,
)
from backend.app.repositories.network_repository import (
    EntityNotFoundError,
    DivisionAccessDeniedError,
    mask_contact_phone,
)
from backend.app.services.conflict_detector import detect_operational_conflicts


class OperationalRepository:
    """Repository providing deterministic cross-system queries across CIS, OMS, WFM, and GIS."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_consumer_outage_status(
        self,
        customer_id: str,
        division_scope: str = "ALL",
        caller_role: str = "control_room",
    ) -> ConsumerOutageStatusResponse:
        """Trace consumer network path, find active/historical outages, work orders, complaints,
        and deterministically evaluate conflicts with role-based data minimization.
        """
        retrieved_at = datetime.now(timezone.utc)

        # ---------------------------------------------------------------------
        # 1. Fetch Consumer with Parameterized Query & Least-Privilege Projection
        # ---------------------------------------------------------------------
        if caller_role == "control_room":
            # Control room receives operational network & outage context plus customer context
            consumer_query = text(
                """
                SELECT customer_id, customer_name, division_id, account_status,
                       consumer_category, sanctioned_load_kw, billing_address,
                       contact_phone_mask, source_updated_at
                FROM cis.consumer
                WHERE customer_id = :customer_id;
                """
            )
        elif caller_role in ("field_engineer", "auditor"):
            # Field engineers & auditors do NOT receive personal consumer PII (name, billing address, phone).
            # Technical and governance fields (tariff category, sanctioned load) are preserved.
            consumer_query = text(
                """
                SELECT customer_id,
                       CAST(NULL AS VARCHAR) AS customer_name,
                       division_id,
                       account_status,
                       consumer_category,
                       sanctioned_load_kw,
                       CAST(NULL AS TEXT) AS billing_address,
                       CAST(NULL AS VARCHAR) AS contact_phone_mask,
                       source_updated_at
                FROM cis.consumer
                WHERE customer_id = :customer_id;
                """
            )
        else:
            # Customer service does NOT receive personal PII, tariff category, or electrical load
            consumer_query = text(
                """
                SELECT customer_id,
                       CAST(NULL AS VARCHAR) AS customer_name,
                       division_id,
                       account_status,
                       CAST(NULL AS VARCHAR) AS consumer_category,
                       CAST(NULL AS NUMERIC) AS sanctioned_load_kw,
                       CAST(NULL AS TEXT) AS billing_address,
                       CAST(NULL AS VARCHAR) AS contact_phone_mask,
                       source_updated_at
                FROM cis.consumer
                WHERE customer_id = :customer_id;
                """
            )
        c_res = await self.session.execute(consumer_query, {"customer_id": customer_id})
        c_row = c_res.mappings().first()

        if not c_row:
            raise EntityNotFoundError(f"Consumer '{customer_id}' not found.")

        # Division scope authorization check
        if division_scope != "ALL" and c_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Consumer '{customer_id}' belongs to division '{c_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        consumer_summary = ConsumerSummary(
            customer_id=c_row["customer_id"],
            customer_name=c_row["customer_name"],
            division_id=c_row["division_id"],
            account_status=c_row["account_status"],
            consumer_category=c_row["consumer_category"],
            sanctioned_load_kw=Decimal(str(c_row["sanctioned_load_kw"])) if c_row["sanctioned_load_kw"] is not None else None,
            billing_address=c_row["billing_address"],
            contact_phone_mask=mask_contact_phone(c_row["contact_phone_mask"]) if c_row["contact_phone_mask"] else None,
            source_updated_at=c_row["source_updated_at"],
        )

        division_id = consumer_summary.division_id

        # ---------------------------------------------------------------------
        # 2. Fetch Service Connection & Network Hierarchy Path
        # ---------------------------------------------------------------------
        if caller_role == "customer_service":
            # Customer service does not receive physical meter serial number or electrical phase
            conn_query = text(
                """
                SELECT connection_id, customer_id, pole_id, division_id,
                       connection_status,
                       CAST(NULL AS VARCHAR) AS meter_number,
                       CAST(NULL AS VARCHAR) AS phase_type,
                       source_updated_at
                FROM cis.service_connection
                WHERE customer_id = :customer_id;
                """
            )
        else:
            # Operational & technical roles (field_engineer, auditor, control_room) receive meter & phase specs
            conn_query = text(
                """
                SELECT connection_id, customer_id, pole_id, division_id,
                       connection_status, meter_number, phase_type, source_updated_at
                FROM cis.service_connection
                WHERE customer_id = :customer_id;
                """
            )
        conn_res = await self.session.execute(conn_query, {"customer_id": customer_id})
        conn_row = conn_res.mappings().first()

        service_conn_summary: Optional[ServiceConnectionSummary] = None
        network_path = NetworkPathSummary(is_complete=False)

        if not conn_row:
            network_path = NetworkPathSummary(
                is_complete=False,
                gap_reason=f"Consumer '{customer_id}' has no active service connection record in cis.service_connection."
            )
        else:
            service_conn_summary = ServiceConnectionSummary(
                connection_id=conn_row["connection_id"],
                customer_id=conn_row["customer_id"],
                pole_id=conn_row["pole_id"],
                division_id=conn_row["division_id"],
                connection_status=conn_row["connection_status"],
                meter_number=conn_row["meter_number"],
                phase_type=conn_row["phase_type"],
                source_updated_at=conn_row["source_updated_at"],
            )

            if not conn_row["pole_id"]:
                network_path = NetworkPathSummary(
                    is_complete=False,
                    gap_reason=(
                        f"Service connection '{conn_row['connection_id']}' is in status '{conn_row['connection_status']}'. "
                        "No physical pole link exists in GIS records."
                    )
                )
            else:
                pole_id = conn_row["pole_id"]
                pole_query = text(
                    """
                    SELECT pole_id, transformer_id, division_id, pole_code,
                           pole_type, status, mapping_status, latitude, longitude, source_updated_at
                    FROM network_gis.pole
                    WHERE pole_id = :pole_id;
                    """
                )
                p_res = await self.session.execute(pole_query, {"pole_id": pole_id})
                p_row = p_res.mappings().first()

                if not p_row:
                    network_path = NetworkPathSummary(
                        pole_id=pole_id,
                        is_complete=False,
                        gap_reason=f"Pole '{pole_id}' referenced by service connection does not exist in network_gis records."
                    )
                elif not p_row["transformer_id"]:
                    network_path = NetworkPathSummary(
                        pole_id=pole_id,
                        pole_code=p_row["pole_code"],
                        is_complete=False,
                        gap_reason=f"Pole '{pole_id}' exists in GIS, but its upstream distribution transformer relationship is UNRESOLVED."
                    )
                else:
                    transformer_id = p_row["transformer_id"]
                    t_query = text(
                        """
                        SELECT transformer_id, transformer_code, feeder_id, division_id
                        FROM network_gis.transformer
                        WHERE transformer_id = :transformer_id;
                        """
                    )
                    t_res = await self.session.execute(t_query, {"transformer_id": transformer_id})
                    t_row = t_res.mappings().first()

                    feeder_id = t_row["feeder_id"] if t_row else None
                    transformer_code = t_row["transformer_code"] if t_row else None

                    feeder_name = None
                    substation_id = None
                    substation_name = None

                    if feeder_id:
                        f_query = text(
                            """
                            SELECT feeder_id, feeder_name, substation_id, division_id
                            FROM network_gis.feeder
                            WHERE feeder_id = :feeder_id;
                            """
                        )
                        f_res = await self.session.execute(f_query, {"feeder_id": feeder_id})
                        f_row = f_res.mappings().first()
                        if f_row:
                            feeder_name = f_row["feeder_name"]
                            substation_id = f_row["substation_id"]

                    if substation_id:
                        s_query = text(
                            """
                            SELECT substation_id, substation_name, division_id
                            FROM network_gis.substation
                            WHERE substation_id = :substation_id;
                            """
                        )
                        s_res = await self.session.execute(s_query, {"substation_id": substation_id})
                        s_row = s_res.mappings().first()
                        if s_row:
                            substation_name = s_row["substation_name"]

                    network_path = NetworkPathSummary(
                        pole_id=pole_id,
                        pole_code=p_row["pole_code"],
                        transformer_id=transformer_id,
                        transformer_code=transformer_code,
                        feeder_id=feeder_id,
                        feeder_name=feeder_name,
                        substation_id=substation_id,
                        substation_name=substation_name,
                        is_complete=True,
                        gap_reason=None,
                    )

        # ---------------------------------------------------------------------
        # 3. Find Outages Affecting Connected Transformer or Upstream Feeder
        # ---------------------------------------------------------------------
        outage_summaries: List[OutageSummary] = []
        wos_by_outage: Dict[str, List[WorkOrderSummary]] = {}

        if network_path.is_complete and network_path.transformer_id:
            outage_query = text(
                """
                SELECT outage_id, division_id, affected_transformer_id, affected_feeder_id,
                       status, cause_code, outage_start_at, restoration_at, source_updated_at
                FROM oms.outage
                WHERE division_id = :division_id
                  AND (
                      affected_transformer_id = :transformer_id
                      OR (affected_feeder_id = :feeder_id AND affected_transformer_id IS NULL)
                  )
                ORDER BY outage_start_at DESC;
                """
            )
            o_res = await self.session.execute(
                outage_query,
                {
                    "division_id": division_id,
                    "transformer_id": network_path.transformer_id,
                    "feeder_id": network_path.feeder_id,
                },
            )
            outage_rows = o_res.mappings().all()

            if outage_rows:
                outage_ids = [r["outage_id"] for r in outage_rows]
                wo_query = text(
                    """
                    SELECT work_order_id, outage_id, division_id, status, restoration_status,
                           assigned_crew_id, priority, source_updated_at
                    FROM wfm.work_order
                    WHERE outage_id = ANY(:outage_ids) AND division_id = :division_id
                    ORDER BY source_updated_at DESC;
                    """
                )
                wo_res = await self.session.execute(
                    wo_query,
                    {"outage_ids": outage_ids, "division_id": division_id},
                )
                for w in wo_res.mappings().all():
                    wo_sum = WorkOrderSummary(
                        work_order_id=w["work_order_id"],
                        outage_id=w["outage_id"],
                        division_id=w["division_id"],
                        status=w["status"],
                        restoration_status=w["restoration_status"],
                        assigned_crew_id=w["assigned_crew_id"],
                        priority=w["priority"],
                        source_updated_at=w["source_updated_at"],
                    )
                    wos_by_outage.setdefault(w["outage_id"], []).append(wo_sum)

                for r in outage_rows:
                    scope = (
                        "TRANSFORMER"
                        if r["affected_transformer_id"] == network_path.transformer_id
                        else "FEEDER"
                    )
                    linked_wos = wos_by_outage.get(r["outage_id"], [])
                    outage_summaries.append(
                        OutageSummary(
                            outage_id=r["outage_id"],
                            division_id=r["division_id"],
                            affected_transformer_id=r["affected_transformer_id"],
                            affected_feeder_id=r["affected_feeder_id"],
                            outage_scope=scope,
                            status=r["status"],
                            cause_code=r["cause_code"],
                            outage_start_at=r["outage_start_at"],
                            restoration_at=r["restoration_at"],
                            source_updated_at=r["source_updated_at"],
                            work_orders=linked_wos,
                        )
                    )

        # ---------------------------------------------------------------------
        # 4. Fetch CIS Complaints for this Consumer
        # ---------------------------------------------------------------------
        cmp_query = text(
            """
            SELECT complaint_id, customer_id, division_id, related_outage_id,
                   category, status, complaint_text, complaint_created_at, complaint_updated_at
            FROM cis.complaint
            WHERE customer_id = :customer_id AND division_id = :division_id
            ORDER BY complaint_created_at DESC;
            """
        )
        cmp_res = await self.session.execute(
            cmp_query,
            {"customer_id": customer_id, "division_id": division_id},
        )
        complaints: List[ComplaintSummary] = [
            ComplaintSummary(
                complaint_id=c["complaint_id"],
                customer_id=c["customer_id"],
                division_id=c["division_id"],
                related_outage_id=c["related_outage_id"],
                category=c["category"],
                status=c["status"],
                complaint_text=c["complaint_text"],
                complaint_created_at=c["complaint_created_at"],
                complaint_updated_at=c["complaint_updated_at"],
            )
            for c in cmp_res.mappings().all()
        ]

        # ---------------------------------------------------------------------
        # 5. Deterministic Conflict & Anomaly Detection
        # ---------------------------------------------------------------------
        detected_conflicts = detect_operational_conflicts(
            outages=outage_summaries,
            work_orders_by_outage=wos_by_outage,
            network_path=network_path,
            staleness_threshold_hours=settings.DEMO_STALENESS_THRESHOLD_HOURS,
            as_of=retrieved_at,
        )

        active_count = len([o for o in outage_summaries if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
        restored_count = len([o for o in outage_summaries if o.status == "RESTORED"])
        cancelled_count = len([o for o in outage_summaries if o.status == "CANCELLED"])
        has_active = active_count > 0
        has_discrepancy = len(detected_conflicts) > 0

        return ConsumerOutageStatusResponse(
            customer=consumer_summary,
            service_connection=service_conn_summary,
            network_path=network_path,
            has_active_outage=has_active,
            has_unresolved_discrepancy=has_discrepancy,
            active_outages_count=active_count,
            restored_outages_count=restored_count,
            cancelled_outages_count=cancelled_count,
            outages=outage_summaries,
            complaints=complaints,
            detected_conflicts=detected_conflicts,
            staleness_threshold_hours=settings.DEMO_STALENESS_THRESHOLD_HOURS,
            retrieved_at=retrieved_at,
        )

    async def get_outage_details(
        self,
        outage_id: str,
        division_scope: str = "ALL",
    ) -> OutageDetailsResponse:
        """Retrieve evidence-grounded view of a single outage, its network assets,

        associated WFM work orders, linked CIS complaints, and detected conflicts.
        """
        retrieved_at = datetime.now(timezone.utc)

        # ---------------------------------------------------------------------
        # 1. Fetch Outage Record (Exact ID -> normalized numeric suffix when bare digits/short OUT-NNNN -> transparent missing-record disclosure)
        # ---------------------------------------------------------------------
        outage_clean = outage_id.strip().upper()
        outage_query = text(
            """
            SELECT outage_id, division_id, affected_transformer_id, affected_feeder_id,
                   status, cause_code, outage_start_at, restoration_at, source_updated_at
            FROM oms.outage
            WHERE UPPER(outage_id) = :outage_id;
            """
        )
        o_res = await self.session.execute(outage_query, {"outage_id": outage_clean})
        o_row = o_res.mappings().first()

        if not o_row:
            m_bare = re.fullmatch(r"(?:OUT-)?(\d{1,6})", outage_clean)
            if m_bare:
                suf = m_bare.group(1).zfill(4)
                cand_res = await self.session.execute(
                    text(
                        "SELECT outage_id, division_id, affected_transformer_id, affected_feeder_id, "
                        "       status, cause_code, outage_start_at, restoration_at, source_updated_at "
                        "FROM oms.outage "
                        "WHERE (:scope = 'ALL' OR division_id = :scope) "
                        "  AND UPPER(outage_id) LIKE :suf "
                        "ORDER BY CASE WHEN status = 'ACTIVE' THEN 0 ELSE 1 END, outage_id LIMIT 6;"
                    ),
                    {"scope": division_scope, "suf": f"%{suf}"},
                )
                cands = cand_res.mappings().all()
                if len(cands) == 1:
                    o_row = cands[0]
                    outage_clean = o_row["outage_id"]
                elif len(cands) > 1:
                    opts = ", ".join(f"{c['outage_id']} ({c['status']})" for c in cands[:5])
                    raise EntityNotFoundError(
                        f"Multiple outages matched numeric suffix '{m_bare.group(1)}': {opts}. Please specify an exact outage ID."
                    )

        if not o_row:
            hints: List[str] = []
            # Check if any authorized WFM work order references this unlinked/missing outage_id
            wo_ref_res = await self.session.execute(
                text(
                    "SELECT work_order_id, division_id, status FROM wfm.work_order "
                    "WHERE (:scope = 'ALL' OR division_id = :scope) AND UPPER(COALESCE(outage_id, '')) = :oid LIMIT 3;"
                ),
                {"scope": division_scope, "oid": outage_clean},
            )
            wo_refs = wo_ref_res.mappings().all()
            if wo_refs:
                hints.append(
                    "Referenced by WFM work order(s): "
                    + ", ".join(f"{r['work_order_id']} ({r['status']})" for r in wo_refs)
                )
            m_tail = re.search(r"(\d{3,6})$", outage_clean)
            if m_tail:
                alt_res = await self.session.execute(
                    text(
                        "SELECT outage_id, division_id, status FROM oms.outage "
                        "WHERE (:scope = 'ALL' OR division_id = :scope) AND UPPER(outage_id) LIKE :otail "
                        "ORDER BY outage_id LIMIT 3;"
                    ),
                    {"scope": division_scope, "otail": f"%{m_tail.group(1)}"},
                )
                alts = alt_res.mappings().all()
                if alts:
                    hints.append(
                        f"Closest authorized OMS match(es) by suffix '{m_tail.group(1)}': "
                        + ", ".join(f"{r['outage_id']} ({r['division_id']}, {r['status']})" for r in alts)
                    )
            hint_str = (" " + "; ".join(hints) + ".") if hints else ""
            raise EntityNotFoundError(f"Outage '{outage_clean}' not found in oms.outage.{hint_str}")

        outage_id = o_row["outage_id"]

        # Division scope authorization check
        if division_scope != "ALL" and o_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Outage '{outage_id}' belongs to division '{o_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        division_id = o_row["division_id"]

        # ---------------------------------------------------------------------
        # 2. Resolve Affected Network Asset Descriptors
        # ---------------------------------------------------------------------
        transformer_code: Optional[str] = None
        if o_row["affected_transformer_id"]:
            t_query = text(
                """
                SELECT transformer_code FROM network_gis.transformer
                WHERE transformer_id = :t_id;
                """
            )
            t_res = await self.session.execute(t_query, {"t_id": o_row["affected_transformer_id"]})
            t_row = t_res.mappings().first()
            if t_row:
                transformer_code = t_row["transformer_code"]

        feeder_name: Optional[str] = None
        if o_row["affected_feeder_id"]:
            f_query = text(
                """
                SELECT feeder_name FROM network_gis.feeder
                WHERE feeder_id = :f_id;
                """
            )
            f_res = await self.session.execute(f_query, {"f_id": o_row["affected_feeder_id"]})
            f_row = f_res.mappings().first()
            if f_row:
                feeder_name = f_row["feeder_name"]

        # ---------------------------------------------------------------------
        # 3. Retrieve Associated WFM Work Orders
        # ---------------------------------------------------------------------
        wo_query = text(
            """
            SELECT work_order_id, outage_id, division_id, status, restoration_status,
                   assigned_crew_id, priority, source_updated_at
            FROM wfm.work_order
            WHERE outage_id = :outage_id AND division_id = :division_id
            ORDER BY source_updated_at DESC;
            """
        )
        wo_res = await self.session.execute(wo_query, {"outage_id": outage_id, "division_id": division_id})
        work_orders: List[WorkOrderSummary] = [
            WorkOrderSummary(
                work_order_id=w["work_order_id"],
                outage_id=w["outage_id"],
                division_id=w["division_id"],
                status=w["status"],
                restoration_status=w["restoration_status"],
                assigned_crew_id=w["assigned_crew_id"],
                priority=w["priority"],
                source_updated_at=w["source_updated_at"],
            )
            for w in wo_res.mappings().all()
        ]

        # ---------------------------------------------------------------------
        # 4. Retrieve Linked CIS Complaints
        # ---------------------------------------------------------------------
        cmp_query = text(
            """
            SELECT complaint_id, customer_id, division_id, related_outage_id,
                   category, status, complaint_text, complaint_created_at, complaint_updated_at
            FROM cis.complaint
            WHERE related_outage_id = :outage_id AND division_id = :division_id
            ORDER BY complaint_created_at DESC;
            """
        )
        cmp_res = await self.session.execute(cmp_query, {"outage_id": outage_id, "division_id": division_id})
        complaints: List[ComplaintSummary] = [
            ComplaintSummary(
                complaint_id=c["complaint_id"],
                customer_id=c["customer_id"],
                division_id=c["division_id"],
                related_outage_id=c["related_outage_id"],
                category=c["category"],
                status=c["status"],
                complaint_text=c["complaint_text"],
                complaint_created_at=c["complaint_created_at"],
                complaint_updated_at=c["complaint_updated_at"],
            )
            for c in cmp_res.mappings().all()
        ]

        # ---------------------------------------------------------------------
        # 5. Deterministic Conflict Detection
        # ---------------------------------------------------------------------
        outage_scope = "TRANSFORMER" if o_row["affected_transformer_id"] else "FEEDER"
        single_outage = OutageSummary(
            outage_id=o_row["outage_id"],
            division_id=o_row["division_id"],
            affected_transformer_id=o_row["affected_transformer_id"],
            affected_feeder_id=o_row["affected_feeder_id"],
            outage_scope=outage_scope,
            status=o_row["status"],
            cause_code=o_row["cause_code"],
            outage_start_at=o_row["outage_start_at"],
            restoration_at=o_row["restoration_at"],
            source_updated_at=o_row["source_updated_at"],
            work_orders=work_orders,
        )

        detected_conflicts = detect_operational_conflicts(
            outages=[single_outage],
            work_orders_by_outage={outage_id: work_orders},
            staleness_threshold_hours=settings.DEMO_STALENESS_THRESHOLD_HOURS,
            as_of=retrieved_at,
        )

        has_discrepancy = len(detected_conflicts) > 0

        return OutageDetailsResponse(
            outage_id=o_row["outage_id"],
            division_id=division_id,
            affected_transformer_id=o_row["affected_transformer_id"],
            affected_transformer_code=transformer_code,
            affected_feeder_id=o_row["affected_feeder_id"],
            affected_feeder_name=feeder_name,
            status=o_row["status"],
            cause_code=o_row["cause_code"],
            outage_start_at=o_row["outage_start_at"],
            restoration_at=o_row["restoration_at"],
            source_updated_at=o_row["source_updated_at"],
            work_orders=work_orders,
            linked_complaints_count=len(complaints),
            complaints=complaints,
            has_unresolved_discrepancy=has_discrepancy,
            detected_conflicts=detected_conflicts,
            staleness_threshold_hours=settings.DEMO_STALENESS_THRESHOLD_HOURS,
            retrieved_at=retrieved_at,
        )

    async def get_outage_affected_transformers(
        self,
        area_name: Optional[str] = None,
        division: Optional[str] = None,
        status_filter: Optional[str] = "ACTIVE",
        division_scope: str = "ALL",
    ) -> OutageAffectedTransformersResponse:
        """Retrieve distinct distribution transformers associated with matching outage records.

        Strictly parameterized, read-only, division-isolated, and explicitly separates:
        - distinct affected transformer count & grounded IDs
        - matching outage record count
        - total transformer inventory count in the queried scope
        - unresolved outage records lacking a resolvable transformer association
        """
        retrieved_at = datetime.now(timezone.utc)
        div_aliases = {
            "ALL": "ALL",
            "ALL DIVISIONS": "ALL",
            "NORTH": "VISAKHAPATNAM-NORTH",
            "SOUTH": "VISAKHAPATNAM-SOUTH",
            "CENTRAL": "VISAKHAPATNAM-CENTRAL",
            "VISAKHAPATNAM-NORTH": "VISAKHAPATNAM-NORTH",
            "VISAKHAPATNAM-SOUTH": "VISAKHAPATNAM-SOUTH",
            "VISAKHAPATNAM-CENTRAL": "VISAKHAPATNAM-CENTRAL",
        }
        caller_norm = div_aliases.get((division_scope or "ALL").strip().upper(), (division_scope or "ALL").strip().upper())

        if division and str(division).strip():
            target_div = div_aliases.get(str(division).strip().upper(), str(division).strip().upper())
            if caller_norm != "ALL" and target_div != caller_norm:
                raise DivisionAccessDeniedError(
                    f"Access denied: Requested division '{target_div}' is outside caller authorized scope '{caller_norm}'."
                )
            effective_division = target_div
        else:
            effective_division = caller_norm

        raw_status = (status_filter or "ACTIVE").strip().upper()
        if raw_status not in ("ACTIVE", "RESTORED", "ALL"):
            raw_status = "ACTIVE"

        bbox = None
        canonical_area_name: Optional[str] = None
        area_divisions: List[str] = []
        if area_name and str(area_name).strip():
            clean_area = str(area_name).strip()
            area_res = await self.session.execute(
                text(
                    """
                    SELECT area_id, area_name, division_id,
                           min_latitude, max_latitude, min_longitude, max_longitude
                    FROM network_gis.area_boundary
                    WHERE LOWER(area_name) = LOWER(:area_name)
                      AND (division_id = :effective_division OR division_id = 'ALL' OR :effective_division = 'ALL')
                    ORDER BY area_id ASC;
                    """
                ),
                {"area_name": clean_area, "effective_division": effective_division},
            )
            area_rows = area_res.mappings().all()
            if not area_rows:
                other_row = (
                    await self.session.execute(
                        text(
                            """
                            SELECT area_id, area_name, division_id
                            FROM network_gis.area_boundary
                            WHERE LOWER(area_name) = LOWER(:area_name)
                            LIMIT 1;
                            """
                        ),
                        {"area_name": clean_area},
                    )
                ).mappings().first()
                if other_row:
                    raise DivisionAccessDeniedError(
                        f"Access denied: Area '{clean_area}' is located in division '{other_row['division_id']}', "
                        f"which is outside caller authorized scope '{effective_division}'."
                    )
                raise EntityNotFoundError(f"Area '{clean_area}' not found in registered boundaries.")

            bbox = (
                min(float(r["min_latitude"]) for r in area_rows),
                max(float(r["max_latitude"]) for r in area_rows),
                min(float(r["min_longitude"]) for r in area_rows),
                max(float(r["max_longitude"]) for r in area_rows),
            )
            canonical_area_name = area_rows[0]["area_name"]
            area_divisions = sorted({r["division_id"] for r in area_rows if r["division_id"] != "ALL"})

        base_params: Dict[str, Any] = {
            "effective_division": effective_division,
            "target_status": raw_status,
        }
        bbox_clause = ""
        if bbox:
            base_params.update({
                "min_lat": bbox[0],
                "max_lat": bbox[1],
                "min_lon": bbox[2],
                "max_lon": bbox[3],
            })
            bbox_clause = (
                " AND t.latitude BETWEEN :min_lat AND :max_lat"
                " AND t.longitude BETWEEN :min_lon AND :max_lon"
            )

        # 1. Total transformer inventory in the exact same scope
        tot_sql = text(
            f"""
            SELECT COUNT(*)
            FROM network_gis.transformer t
            WHERE (:effective_division = 'ALL' OR t.division_id = :effective_division)
            {bbox_clause};
            """
        )
        total_transformers_in_scope = int((await self.session.execute(tot_sql, base_params)).scalar() or 0)

        # 2. Distinct affected transformers + per-transformer outage IDs + division/locality context
        tx_sql = text(
            f"""
            SELECT t.transformer_id,
                   t.transformer_code,
                   t.division_id,
                   ab.area_name,
                   t.feeder_id,
                   CAST(t.capacity_kva AS FLOAT) AS capacity_kva,
                   t.status,
                   COUNT(DISTINCT o.outage_id) AS outage_count,
                   ARRAY_AGG(DISTINCT o.outage_id ORDER BY o.outage_id) AS outage_ids
            FROM oms.outage o
            JOIN network_gis.transformer t
              ON t.transformer_id = o.affected_transformer_id
             AND t.division_id = o.division_id
            LEFT JOIN network_gis.area_boundary ab
              ON ab.area_id = t.area_id
             AND ab.division_id = t.division_id
            WHERE (:effective_division = 'ALL' OR o.division_id = :effective_division)
              AND (:target_status = 'ALL' OR o.status = :target_status)
              {bbox_clause}
            GROUP BY t.transformer_id, t.transformer_code, t.division_id, ab.area_name, t.feeder_id, t.capacity_kva, t.status
            ORDER BY t.transformer_id ASC;
            """
        )
        tx_rows = (await self.session.execute(tx_sql, base_params)).mappings().all()

        affected_transformers: List[AffectedTransformerItem] = []
        resolved_outage_ids = set()
        div_agg: Dict[str, Dict[str, Any]] = {}
        area_names_set = set()

        for r in tx_rows:
            outage_ids_list = [str(oid) for oid in (r["outage_ids"] or []) if oid]
            resolved_outage_ids.update(outage_ids_list)
            area_val = r["area_name"]
            if area_val:
                area_names_set.add(area_val)

            item = AffectedTransformerItem(
                transformer_id=r["transformer_id"],
                transformer_code=r["transformer_code"],
                division_id=r["division_id"],
                area_name=area_val,
                feeder_id=r["feeder_id"],
                capacity_kva=r["capacity_kva"],
                status=r["status"],
                outage_count=int(r["outage_count"] or len(outage_ids_list)),
                outage_ids=outage_ids_list,
            )
            affected_transformers.append(item)

            d_entry = div_agg.setdefault(
                r["division_id"],
                {"tx_ids": set(), "outage_ids": set(), "areas": set()},
            )
            d_entry["tx_ids"].add(r["transformer_id"])
            d_entry["outage_ids"].update(outage_ids_list)
            if area_val:
                d_entry["areas"].add(area_val)

        # 3. Unresolved outage records (missing or unresolvable transformer association)
        unassociated_division_outage_count = 0
        if bbox:
            unres_feeder_sql = text(
                """
                SELECT DISTINCT o.outage_id, o.division_id
                FROM oms.outage o
                LEFT JOIN network_gis.transformer t
                  ON t.transformer_id = o.affected_transformer_id
                 AND t.division_id = o.division_id
                WHERE (:effective_division = 'ALL' OR o.division_id = :effective_division)
                  AND (:target_status = 'ALL' OR o.status = :target_status)
                  AND t.transformer_id IS NULL
                  AND o.affected_feeder_id IS NOT NULL
                  AND EXISTS (
                      SELECT 1
                      FROM network_gis.transformer tf
                      WHERE tf.feeder_id = o.affected_feeder_id
                        AND tf.division_id = o.division_id
                        AND tf.latitude BETWEEN :min_lat AND :max_lat
                        AND tf.longitude BETWEEN :min_lon AND :max_lon
                  )
                ORDER BY o.outage_id ASC;
                """
            )
            unres_rows = (await self.session.execute(unres_feeder_sql, base_params)).fetchall()
            unresolved_outage_ids = [r[0] for r in unres_rows]
            for oid, div_id in unres_rows:
                d_entry = div_agg.setdefault(div_id, {"tx_ids": set(), "outage_ids": set(), "areas": set()})
                d_entry["outage_ids"].add(oid)

            if area_divisions:
                unlinked_div_sql = text(
                    """
                    SELECT COUNT(DISTINCT o.outage_id)
                    FROM oms.outage o
                    LEFT JOIN network_gis.transformer t
                      ON t.transformer_id = o.affected_transformer_id
                     AND t.division_id = o.division_id
                    WHERE o.division_id = ANY(:area_divs)
                      AND (:effective_division = 'ALL' OR o.division_id = :effective_division)
                      AND (:target_status = 'ALL' OR o.status = :target_status)
                      AND t.transformer_id IS NULL
                      AND o.affected_feeder_id IS NULL;
                    """
                )
                unassociated_division_outage_count = int(
                    (
                        await self.session.execute(
                            unlinked_div_sql,
                            {
                                "area_divs": area_divisions,
                                "effective_division": effective_division,
                                "target_status": raw_status,
                            },
                        )
                    ).scalar()
                    or 0
                )
        else:
            unres_sql = text(
                """
                SELECT DISTINCT o.outage_id, o.division_id
                FROM oms.outage o
                LEFT JOIN network_gis.transformer t
                  ON t.transformer_id = o.affected_transformer_id
                 AND t.division_id = o.division_id
                WHERE (:effective_division = 'ALL' OR o.division_id = :effective_division)
                  AND (:target_status = 'ALL' OR o.status = :target_status)
                  AND t.transformer_id IS NULL
                ORDER BY o.outage_id ASC;
                """
            )
            unres_rows = (await self.session.execute(unres_sql, base_params)).fetchall()
            unresolved_outage_ids = [r[0] for r in unres_rows]
            for oid, div_id in unres_rows:
                d_entry = div_agg.setdefault(div_id, {"tx_ids": set(), "outage_ids": set(), "areas": set()})
                d_entry["outage_ids"].add(oid)

        matching_outage_records_count = len(resolved_outage_ids | set(unresolved_outage_ids))
        division_summary = [
            DivisionOutageTransformerSummary(
                division_id=div_id,
                distinct_affected_transformers_count=len(d["tx_ids"]),
                matching_outage_records_count=len(d["outage_ids"]),
                areas=sorted(d["areas"]),
            )
            for div_id, d in sorted(div_agg.items())
        ]

        affected_area_names = sorted(area_names_set)
        if canonical_area_name:
            affected_area_name = canonical_area_name
        elif len(affected_area_names) == 1:
            affected_area_name = affected_area_names[0]
        elif len(affected_area_names) > 1 and caller_norm == "ALL":
            affected_area_name = "Visakhapatnam"
        elif affected_area_names:
            affected_area_name = affected_area_names[0]
        else:
            affected_area_name = None

        return OutageAffectedTransformersResponse(
            status_filter=raw_status,
            division_scope=effective_division,
            caller_division_scope=caller_norm,
            area_name=canonical_area_name,
            distinct_affected_transformers_count=len(affected_transformers),
            matching_outage_records_count=matching_outage_records_count,
            total_transformers_in_scope=total_transformers_in_scope,
            unresolved_outage_count=len(unresolved_outage_ids),
            unresolved_outage_ids=unresolved_outage_ids,
            unassociated_division_outage_count=unassociated_division_outage_count,
            affected_transformer_ids=[item.transformer_id for item in affected_transformers],
            affected_transformers=affected_transformers,
            division_summary=division_summary,
            affected_area_names=affected_area_names,
            affected_area_name=affected_area_name,
            is_synthetic=True,
            coverage_note=(
                "Counts reflect the available synthetic demonstration dataset "
                "(calibrated Siripuram, Madhurawada, and Gajuwaka corridors) and do not represent a live municipal inventory."
            ),
            retrieved_at=retrieved_at,
        )

    async def list_work_orders(
        self,
        division_scope: str = "ALL",
        status_filter: Optional[str] = None,
        priority: Optional[str] = None,
        locality: Optional[str] = None,
        work_order_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> WorkOrderListResponse:
        """Return authoritative division-scoped WFM work orders joined with OMS outage & transformer metadata."""
        retrieved_at = datetime.now(timezone.utc)
        scope = (division_scope or "ALL").strip().upper()
        st_filter = status_filter.strip().upper() if status_filter and status_filter.strip().upper() != "ALL" else None
        prio_filter = priority.strip().upper() if priority and priority.strip().upper() != "ALL" else None
        loc_filter = locality.strip() if locality and locality.strip().upper() != "ALL" else None
        wo_filter = work_order_id.strip() if work_order_id and work_order_id.strip() else None

        where_clauses = ["(:scope = 'ALL' OR w.division_id = :scope)"]
        params: Dict[str, object] = {"scope": scope, "limit": limit, "offset": offset}
        if st_filter == "OPEN":
            where_clauses.append("w.status != 'COMPLETED'")
        elif st_filter:
            where_clauses.append("w.status = :st_filter")
            params["st_filter"] = st_filter
        if prio_filter:
            where_clauses.append("UPPER(COALESCE(w.priority, '')) = :prio_filter")
            params["prio_filter"] = prio_filter
        if loc_filter:
            where_clauses.append("LOWER(COALESCE(ab.area_name, '')) = LOWER(:loc_filter)")
            params["loc_filter"] = loc_filter
        if wo_filter:
            where_clauses.append("(w.work_order_id ILIKE :wo_q OR o.outage_id ILIKE :wo_q OR COALESCE(o.affected_transformer_id, '') ILIKE :wo_q)")
            params["wo_q"] = f"%{wo_filter}%"

        where_sql = " AND ".join(where_clauses)
        counts_sql = text(
            f"""
            SELECT
                COUNT(*) AS total_matching,
                COUNT(*) FILTER (WHERE w.status != 'COMPLETED') AS open_count,
                COUNT(*) FILTER (WHERE w.status = 'COMPLETED') AS completed_count,
                COUNT(*) FILTER (WHERE o.status = 'RESTORED' AND w.status = 'ON_SITE') AS conflict_count
            FROM wfm.work_order w
            LEFT JOIN oms.outage o ON w.outage_id = o.outage_id
            LEFT JOIN network_gis.transformer t ON o.affected_transformer_id = t.transformer_id
            LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
            WHERE {where_sql};
            """
        )
        c_row = (await self.session.execute(counts_sql, params)).mappings().first()

        rows_sql = text(
            f"""
            SELECT w.work_order_id, w.division_id, w.outage_id, o.status AS outage_status,
                   w.assigned_crew_id, w.priority, w.status, w.restoration_status,
                   o.affected_transformer_id, t.transformer_code AS affected_transformer_code,
                   ab.area_name, w.source_updated_at
            FROM wfm.work_order w
            LEFT JOIN oms.outage o ON w.outage_id = o.outage_id
            LEFT JOIN network_gis.transformer t ON o.affected_transformer_id = t.transformer_id
            LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
            WHERE {where_sql}
            ORDER BY CASE WHEN o.status = 'RESTORED' AND w.status = 'ON_SITE' THEN 0
                          WHEN w.status != 'COMPLETED' THEN 1
                          ELSE 2 END,
                     w.work_order_id ASC
            LIMIT :limit OFFSET :offset;
            """
        )
        rows = (await self.session.execute(rows_sql, params)).mappings().all()
        items: List[WorkOrderListItem] = []
        for r in rows:
            has_conflict = r["outage_status"] == "RESTORED" and r["status"] == "ON_SITE"
            conflict_summary = (
                "OMS outage RESTORED while WFM crew status remains ON_SITE"
                if has_conflict
                else None
            )
            items.append(
                WorkOrderListItem(
                    work_order_id=r["work_order_id"],
                    division_id=r["division_id"],
                    outage_id=r["outage_id"],
                    outage_status=r["outage_status"],
                    assigned_crew_id=r["assigned_crew_id"],
                    priority=r["priority"],
                    status=r["status"],
                    restoration_status=r["restoration_status"],
                    affected_transformer_id=r["affected_transformer_id"],
                    affected_transformer_code=r["affected_transformer_code"],
                    area_name=r["area_name"],
                    has_conflict=has_conflict,
                    conflict_summary=conflict_summary,
                    source_updated_at=r["source_updated_at"],
                )
            )
        return WorkOrderListResponse(
            total_matching=int(c_row["total_matching"] or 0) if c_row else 0,
            open_count=int(c_row["open_count"] or 0) if c_row else 0,
            completed_count=int(c_row["completed_count"] or 0) if c_row else 0,
            conflict_count=int(c_row["conflict_count"] or 0) if c_row else 0,
            division_scope=scope,
            items=items,
            retrieved_at=retrieved_at,
        )
