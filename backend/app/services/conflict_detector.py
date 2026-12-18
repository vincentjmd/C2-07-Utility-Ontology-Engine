"""Deterministic Conflict and Anomaly Detection Engine for Operational Queries.

Rules:
1. Zero LLM Guesswork: All comparisons between OMS, WFM, CIS, and GIS rely strictly
   on explicit, deterministic code-driven validation rules.
2. Machine-Readable Codes: Emits standardized ConflictCode identifiers, severities,
   source record IDs, and affected source systems.
3. No Automatic Resolution: Discrepancies are flagged with verification_required=True.
   Never silently overwrite OMS with WFM or vice versa.
4. Zero Invented Timestamps: Missing restoration timestamps remain null and are flagged.
5. Repeatability: Deterministic ordering and pure-function evaluations.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from backend.app.schemas.operational import (
    ConflictCode,
    ConflictRecord,
    ConflictSeverity,
    NetworkPathSummary,
    OutageSummary,
    WorkOrderSummary,
)


def detect_operational_conflicts(
    outages: List[OutageSummary],
    work_orders_by_outage: Optional[Dict[str, List[WorkOrderSummary]]] = None,
    network_path: Optional[NetworkPathSummary] = None,
    staleness_threshold_hours: int = 24,
    as_of: Optional[datetime] = None,
) -> List[ConflictRecord]:
    """Pure, deterministic evaluation of cross-system discrepancies.

    Parameters:
        outages: List of relevant OutageSummary records.
        work_orders_by_outage: Mapping of outage_id -> list of WorkOrderSummary records.
        network_path: Upstream topology path (if evaluating consumer outage status).
        staleness_threshold_hours: Demonstration threshold for flagging stale records.
        as_of: Reference time for staleness calculations (defaults to datetime.now(timezone.utc)).

    Returns:
        Deterministic list of ConflictRecord instances sorted by severity and conflict_code.
    """
    conflicts: List[ConflictRecord] = []
    now = as_of or datetime.now(timezone.utc)
    wos_map = work_orders_by_outage or {}

    # -------------------------------------------------------------------------
    # 1. Incomplete Network Path Check
    # -------------------------------------------------------------------------
    if network_path and not network_path.is_complete:
        affected_ids = []
        if network_path.pole_id:
            affected_ids.append(network_path.pole_id)
        if network_path.transformer_id:
            affected_ids.append(network_path.transformer_id)

        conflicts.append(
            ConflictRecord(
                conflict_code=ConflictCode.INCOMPLETE_NETWORK_PATH,
                severity=ConflictSeverity.HIGH,
                description=(
                    f"Consumer network hierarchy path is incomplete: {network_path.gap_reason}. "
                    "Upstream electrical outage correlation cannot be fully guaranteed."
                ),
                affected_source_record_ids=affected_ids,
                source_systems_involved=["CIS", "NETWORK_GIS"],
                verification_required=True,
            )
        )

    # -------------------------------------------------------------------------
    # 2. Multiple Active Outages Check (Consumer Scope)
    # -------------------------------------------------------------------------
    active_outages = [o for o in outages if o.status in ("ACTIVE", "PARTIALLY_RESTORED")]
    if len(active_outages) >= 2:
        outage_ids = [o.outage_id for o in active_outages]
        scopes = {o.outage_scope for o in active_outages}
        scope_str = " and ".join(sorted(list(scopes))) if len(scopes) > 1 else list(scopes)[0]
        conflicts.append(
            ConflictRecord(
                conflict_code=ConflictCode.MULTIPLE_ACTIVE_OUTAGES,
                severity=ConflictSeverity.HIGH,
                description=(
                    f"Consumer is affected by {len(active_outages)} concurrent active outage records "
                    f"({', '.join(outage_ids)}) across {scope_str} network levels."
                ),
                affected_source_record_ids=outage_ids,
                source_systems_involved=["OMS"],
                verification_required=True,
            )
        )

    # -------------------------------------------------------------------------
    # 3. Per-Outage Operational & Cross-System Checks
    # -------------------------------------------------------------------------
    for outage in outages:
        linked_wos = wos_map.get(outage.outage_id, outage.work_orders or [])

        # Check A: Missing restoration timestamp for RESTORED outage
        if outage.status == "RESTORED" and outage.restoration_at is None:
            conflicts.append(
                ConflictRecord(
                    conflict_code=ConflictCode.MISSING_RESTORATION_TIMESTAMP,
                    severity=ConflictSeverity.MEDIUM,
                    description=(
                        f"Outage '{outage.outage_id}' is marked as RESTORED in OMS, "
                        "but the restoration timestamp ('restoration_at') is missing."
                    ),
                    affected_source_record_ids=[outage.outage_id],
                    source_systems_involved=["OMS"],
                    verification_required=True,
                )
            )

        # Check B: Missing or stale source timestamp on outage
        if outage.source_updated_at is None:
            conflicts.append(
                ConflictRecord(
                    conflict_code=ConflictCode.MISSING_SOURCE_TIMESTAMP,
                    severity=ConflictSeverity.HIGH,
                    description=(
                        f"Outage '{outage.outage_id}' is missing its source update timestamp "
                        "('source_updated_at' is null)."
                    ),
                    affected_source_record_ids=[outage.outage_id],
                    source_systems_involved=["OMS"],
                    verification_required=True,
                )
            )
        elif outage.status in ("ACTIVE", "PARTIALLY_RESTORED"):
            # Ensure timezone awareness
            outage_updated = outage.source_updated_at
            if outage_updated.tzinfo is None:
                outage_updated = outage_updated.replace(tzinfo=timezone.utc)
            hours_old = (now - outage_updated).total_seconds() / 3600.0

            if hours_old > staleness_threshold_hours:
                conflicts.append(
                    ConflictRecord(
                        conflict_code=ConflictCode.STALE_SOURCE_RECORD,
                        severity=ConflictSeverity.MEDIUM,
                        description=(
                            f"Active outage '{outage.outage_id}' has not been updated for {hours_old:.1f} hours "
                            f"(demonstration staleness threshold: {staleness_threshold_hours}h)."
                        ),
                        affected_source_record_ids=[outage.outage_id],
                        source_systems_involved=["OMS"],
                        verification_required=True,
                    )
                )

        # Check C: Work Order Cross-System Discrepancies
        if outage.status in ("ACTIVE", "PARTIALLY_RESTORED"):
            # Subcase C1: Active outage with 0 work orders
            if len(linked_wos) == 0:
                conflicts.append(
                    ConflictRecord(
                        conflict_code=ConflictCode.MISSING_WORK_ORDER,
                        severity=ConflictSeverity.HIGH,
                        description=(
                            f"Active outage '{outage.outage_id}' has no associated WFM work order "
                            "created or assigned for field dispatch."
                        ),
                        affected_source_record_ids=[outage.outage_id],
                        source_systems_involved=["OMS", "WFM"],
                        verification_required=True,
                    )
                )
            else:
                # Subcase C2: Active outage but all linked work orders are closed/completed
                all_completed = all(
                    w.status == "COMPLETED" or w.restoration_status == "POWER_RESTORED"
                    for w in linked_wos
                )
                if all_completed:
                    wo_ids = [w.work_order_id for w in linked_wos]
                    conflicts.append(
                        ConflictRecord(
                            conflict_code=ConflictCode.ACTIVE_OUTAGE_WITH_CLOSED_WORK_ORDER,
                            severity=ConflictSeverity.HIGH,
                            description=(
                                f"OMS reports outage '{outage.outage_id}' is ACTIVE, but all linked WFM work orders "
                                f"({', '.join(wo_ids)}) are marked COMPLETED / POWER_RESTORED."
                            ),
                            affected_source_record_ids=[outage.outage_id] + wo_ids,
                            source_systems_involved=["OMS", "WFM"],
                            verification_required=True,
                        )
                    )

        elif outage.status == "RESTORED":
            # Subcase C3: OMS says RESTORED, but WFM work order indicates unresolved work in progress
            open_wos = [
                w for w in linked_wos
                if w.status != "COMPLETED" or w.restoration_status in ("REPAIRING", "PENDING_INSPECTION", "TESTING")
            ]
            if open_wos:
                wo_details = [f"{w.work_order_id} ({w.status}/{w.restoration_status})" for w in open_wos]
                conflicts.append(
                    ConflictRecord(
                        conflict_code=ConflictCode.OMS_WFM_STATUS_CONFLICT,
                        severity=ConflictSeverity.HIGH,
                        description=(
                            f"OMS reports outage '{outage.outage_id}' as RESTORED, but linked WFM work order(s) "
                            f"{', '.join(wo_details)} indicate ongoing field repair."
                        ),
                        affected_source_record_ids=[outage.outage_id] + [w.work_order_id for w in open_wos],
                        source_systems_involved=["OMS", "WFM"],
                        verification_required=True,
                    )
                )

        # Check D: Work order source timestamp integrity and staleness
        for w in linked_wos:
            if w.source_updated_at is None:
                conflicts.append(
                    ConflictRecord(
                        conflict_code=ConflictCode.MISSING_SOURCE_TIMESTAMP,
                        severity=ConflictSeverity.MEDIUM,
                        description=(
                            f"Work order '{w.work_order_id}' is missing its source update timestamp "
                            "('source_updated_at' is null)."
                        ),
                        affected_source_record_ids=[w.work_order_id],
                        source_systems_involved=["WFM"],
                        verification_required=True,
                    )
                )
            elif w.status != "COMPLETED":
                wo_updated = w.source_updated_at
                if wo_updated.tzinfo is None:
                    wo_updated = wo_updated.replace(tzinfo=timezone.utc)
                wo_hours_old = (now - wo_updated).total_seconds() / 3600.0
                if wo_hours_old > staleness_threshold_hours:
                    conflicts.append(
                        ConflictRecord(
                            conflict_code=ConflictCode.STALE_SOURCE_RECORD,
                            severity=ConflictSeverity.MEDIUM,
                            description=(
                                f"Open work order '{w.work_order_id}' has not been updated for {wo_hours_old:.1f} hours "
                                f"(demonstration staleness threshold: {staleness_threshold_hours}h)."
                            ),
                            affected_source_record_ids=[w.work_order_id],
                            source_systems_involved=["WFM"],
                            verification_required=True,
                        )
                    )

    # Sort deterministically: highest severity first, then conflict code, then description
    severity_order = {
        ConflictSeverity.CRITICAL: 0,
        ConflictSeverity.HIGH: 1,
        ConflictSeverity.MEDIUM: 2,
        ConflictSeverity.LOW: 3,
    }
    conflicts.sort(key=lambda c: (severity_order.get(c.severity, 99), c.conflict_code.value, c.description))

    return conflicts
