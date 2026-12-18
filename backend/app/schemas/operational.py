"""Strict Pydantic v2 Schemas for Stage 5 Cross-System Operational Queries and Conflict Detection.

Constraints:
- ConfigDict(extra="forbid") enforced across all models.
- Canonical identifier validation via regex (rejecting malformed, empty, or whitespace strings).
- Strict typing, explicit nullability, and stable ordering.
- Zero invented values: restoration_at remains None if missing or active.
- Provenance tracking with explicit source_updated_at versus retrieved_at distinction.
"""

from datetime import datetime
from decimal import Decimal
from enum import Enum
import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


# -----------------------------------------------------------------------------
# Canonical Conflict Categories & Severities
# -----------------------------------------------------------------------------

class ConflictCode(str, Enum):
    OMS_WFM_STATUS_CONFLICT = "OMS_WFM_STATUS_CONFLICT"
    ACTIVE_OUTAGE_WITH_CLOSED_WORK_ORDER = "ACTIVE_OUTAGE_WITH_CLOSED_WORK_ORDER"
    MISSING_WORK_ORDER = "MISSING_WORK_ORDER"
    MULTIPLE_ACTIVE_OUTAGES = "MULTIPLE_ACTIVE_OUTAGES"
    MISSING_RESTORATION_TIMESTAMP = "MISSING_RESTORATION_TIMESTAMP"
    MISSING_SOURCE_TIMESTAMP = "MISSING_SOURCE_TIMESTAMP"
    STALE_SOURCE_RECORD = "STALE_SOURCE_RECORD"
    INCOMPLETE_NETWORK_PATH = "INCOMPLETE_NETWORK_PATH"


class ConflictSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ConflictRecord(BaseModel):
    """Machine-readable conflict or anomaly detected across source systems."""
    model_config = ConfigDict(extra="forbid")

    conflict_code: ConflictCode = Field(..., description="Machine-readable conflict identifier")
    severity: ConflictSeverity = Field(..., description="Conflict severity level")
    description: str = Field(..., description="Deterministic human-readable explanation of the discrepancy")
    affected_source_record_ids: List[str] = Field(
        default_factory=list,
        description="IDs of underlying records exhibiting the conflict (e.g. outage_id, work_order_id, customer_id)"
    )
    source_systems_involved: List[str] = Field(
        default_factory=list,
        description="Source systems in conflict: 'OMS', 'WFM', 'CIS', 'NETWORK_GIS'"
    )
    verification_required: bool = Field(
        default=True,
        description="Indicates manual source-system or field verification is required. Never auto-resolved."
    )


# -----------------------------------------------------------------------------
# Tool Input Schemas (extra="forbid")
# -----------------------------------------------------------------------------

class GetConsumerOutageStatusParams(BaseModel):
    """Input parameters for get_consumer_outage_status tool."""
    model_config = ConfigDict(extra="forbid")

    customer_id: str = Field(
        ...,
        description="Unique consumer account ID (e.g. 'CONS-VSP-0000001' or 'CONS-EDGE-PENDING-01')"
    )

    @field_validator("customer_id")
    @classmethod
    def validate_canonical_customer_id(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("customer_id cannot be empty or whitespace")
        if not (
            re.match(r"^CONS-[A-Z0-9]+(?:-[A-Z0-9]+)+$", s, re.IGNORECASE)
            or re.fullmatch(r"(?:CONS-)?\d{1,7}", s, re.IGNORECASE)
        ):
            raise ValueError(
                f"Invalid customer_id format: '{s}'. Expected canonical format 'CONS-<REGION>-<NUMBER>' "
                f"or numeric ID (e.g. 'CONS-VSP-0000001', '832')."
            )
        return s.upper()


class GetOutageDetailsParams(BaseModel):
    """Input parameters for get_outage_details tool."""
    model_config = ConfigDict(extra="forbid")

    outage_id: str = Field(
        ...,
        description="Unique OMS outage record ID (e.g. 'OUT-VSP-ACT-0001', 'OUT-CONFLICT-01', 'OUT-VSP-2026-102')"
    )

    @field_validator("outage_id")
    @classmethod
    def validate_canonical_outage_id(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("outage_id cannot be empty or whitespace")
        if not (
            re.match(r"^OUT-[A-Z0-9]+(?:-[A-Z0-9]+)+$", s, re.IGNORECASE)
            or re.fullmatch(r"(?:OUT-)?\d{1,6}", s, re.IGNORECASE)
        ):
            raise ValueError(
                f"Invalid outage_id format: '{s}'. Expected canonical format 'OUT-<REGION>-<NUMBER>' "
                f"or 'OUT-<DESCRIPTOR>' (e.g. 'OUT-VSP-ACT-0001', 'OUT-CONFLICT-01', 'OUT-VSP-2026-102')."
            )
        return s.upper()


# -----------------------------------------------------------------------------
# Role Data Minimization & Privacy Matrix
# -----------------------------------------------------------------------------

ROLE_DATA_PRIVACY_MATRIX: Dict[str, Dict[str, Any]] = {
    "customer_service": {
        "description": "Consumer/account ID, account status, network path, OMS outage status, WFM status, conflict indicators. No unnecessary personal, billing, meter, or engineering details.",
        "allowed_consumer_fields": {"customer_id", "division_id", "account_status", "source_updated_at"},
        "redacted_consumer_fields": {"customer_name", "billing_address", "contact_phone_mask", "consumer_category", "sanctioned_load_kw"},
        "allowed_service_conn_fields": {"connection_id", "customer_id", "pole_id", "division_id", "connection_status", "source_updated_at"},
        "redacted_service_conn_fields": {"meter_number", "phase_type"},
    },
    "field_engineer": {
        "description": "Network identifiers, technical topology, service-connection, and meter information. No personal PII (customer name, billing address, contact phone).",
        "allowed_consumer_fields": {"customer_id", "division_id", "account_status", "consumer_category", "sanctioned_load_kw", "source_updated_at"},
        "redacted_consumer_fields": {"customer_name", "billing_address", "contact_phone_mask"},
        "allowed_service_conn_fields": {"connection_id", "customer_id", "pole_id", "division_id", "connection_status", "meter_number", "phase_type", "source_updated_at"},
        "redacted_service_conn_fields": set(),
    },
    "auditor": {
        "description": "Evidence, provenance, source identifiers, tariff categories, and technical audit data. No unrestricted consumer personal PII.",
        "allowed_consumer_fields": {"customer_id", "division_id", "account_status", "consumer_category", "sanctioned_load_kw", "source_updated_at"},
        "redacted_consumer_fields": {"customer_name", "billing_address", "contact_phone_mask"},
        "allowed_service_conn_fields": {"connection_id", "customer_id", "pole_id", "division_id", "connection_status", "meter_number", "phase_type", "source_updated_at"},
        "redacted_service_conn_fields": set(),
    },
    "control_room": {
        "description": "Full operational network and outage information plus customer context justified for control-room dispatch.",
        "allowed_consumer_fields": {"customer_id", "customer_name", "division_id", "account_status", "consumer_category", "sanctioned_load_kw", "billing_address", "contact_phone_mask", "source_updated_at"},
        "redacted_consumer_fields": set(),
        "allowed_service_conn_fields": {"connection_id", "customer_id", "pole_id", "division_id", "connection_status", "meter_number", "phase_type", "source_updated_at"},
        "redacted_service_conn_fields": set(),
    },
}


# -----------------------------------------------------------------------------
# Entity & Correlation Summary Models
# -----------------------------------------------------------------------------

class ConsumerSummary(BaseModel):
    """Grounded consumer details from cis.consumer, with role-based data minimization."""
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    customer_name: Optional[str] = Field(None, description="Consumer full name (minimized/redacted for customer_service, field_engineer, auditor roles; present only for control_room)")
    division_id: str
    account_status: str
    consumer_category: Optional[str] = Field(None, description="Tariff category (minimized for customer_service role; present for field_engineer, auditor, control_room)")
    sanctioned_load_kw: Optional[Decimal] = Field(None, description="Sanctioned load in kW (minimized for customer_service role; present for field_engineer, auditor, control_room)")
    billing_address: Optional[str] = Field(None, description="Billing premises address (minimized/redacted for customer_service, field_engineer, auditor roles; present only for control_room)")
    contact_phone_mask: Optional[str] = Field(None, description="Masked contact phone (minimized/redacted for customer_service, field_engineer, auditor roles; present only for control_room)")
    source_updated_at: Optional[datetime] = None


class ServiceConnectionSummary(BaseModel):
    """Grounded connection details from cis.service_connection, with role-based data minimization."""
    model_config = ConfigDict(extra="forbid")

    connection_id: str
    customer_id: str
    pole_id: Optional[str] = None
    division_id: str
    connection_status: str
    meter_number: Optional[str] = Field(None, description="Physical meter serial number (minimized for customer_service role; present for field_engineer, auditor, control_room)")
    phase_type: Optional[str] = Field(None, description="Electrical phase type (minimized for customer_service role; present for field_engineer, auditor, control_room)")
    source_updated_at: Optional[datetime] = None


class NetworkPathSummary(BaseModel):
    """Grounded upstream network path from connection to substation."""
    model_config = ConfigDict(extra="forbid")

    pole_id: Optional[str] = None
    pole_code: Optional[str] = None
    transformer_id: Optional[str] = None
    transformer_code: Optional[str] = None
    feeder_id: Optional[str] = None
    feeder_name: Optional[str] = None
    substation_id: Optional[str] = None
    substation_name: Optional[str] = None
    is_complete: bool = True
    gap_reason: Optional[str] = None


class WorkOrderSummary(BaseModel):
    """Grounded field work order details from wfm.work_order."""
    model_config = ConfigDict(extra="forbid")

    work_order_id: str
    outage_id: str
    division_id: str
    status: str  # CREATED, ASSIGNED, EN_ROUTE, ON_SITE, COMPLETED
    restoration_status: str  # PENDING_INSPECTION, REPAIRING, TESTING, POWER_RESTORED
    assigned_crew_id: str
    priority: str
    source_updated_at: Optional[datetime] = None


class ComplaintSummary(BaseModel):
    """Grounded customer complaint details from cis.complaint."""
    model_config = ConfigDict(extra="forbid")

    complaint_id: str
    customer_id: str
    division_id: str
    related_outage_id: Optional[str] = None
    category: str
    status: str
    complaint_text: str
    complaint_created_at: datetime
    complaint_updated_at: datetime


class OutageSummary(BaseModel):
    """Grounded outage details from oms.outage."""
    model_config = ConfigDict(extra="forbid")

    outage_id: str
    division_id: str
    affected_transformer_id: Optional[str] = None
    affected_feeder_id: Optional[str] = None
    outage_scope: str = Field(..., description="'TRANSFORMER' or 'FEEDER'")
    status: str  # ACTIVE, PARTIALLY_RESTORED, RESTORED, CANCELLED
    cause_code: str
    outage_start_at: datetime
    restoration_at: Optional[datetime] = None  # NULL when active or missing. Never invented.
    source_updated_at: Optional[datetime] = None
    work_orders: List[WorkOrderSummary] = Field(default_factory=list)


# -----------------------------------------------------------------------------
# Tool Response Models
# -----------------------------------------------------------------------------

class ConsumerOutageStatusResponse(BaseModel):
    """Full grounded operational response for get_consumer_outage_status."""
    model_config = ConfigDict(extra="forbid")

    customer: ConsumerSummary
    service_connection: Optional[ServiceConnectionSummary] = None
    network_path: NetworkPathSummary
    has_active_outage: bool = Field(
        ...,
        description="True if and only if at least one applicable OMS outage record is in ACTIVE or PARTIALLY_RESTORED status."
    )
    has_unresolved_discrepancy: bool = Field(
        default=False,
        description="True if any cross-system discrepancies, status conflicts, or data anomalies were detected."
    )
    active_outages_count: int = Field(
        default=0,
        description="Count of applicable outages with status in ACTIVE or PARTIALLY_RESTORED."
    )
    restored_outages_count: int = Field(
        default=0,
        description="Count of applicable outages with status in RESTORED."
    )
    cancelled_outages_count: int = Field(
        default=0,
        description="Count of applicable outages with status in CANCELLED."
    )
    outages: List[OutageSummary] = Field(default_factory=list)
    complaints: List[ComplaintSummary] = Field(default_factory=list)
    detected_conflicts: List[ConflictRecord] = Field(default_factory=list)
    staleness_threshold_hours: int = 24
    retrieved_at: datetime

    def serialize_for_role(self, caller_role: str) -> Dict[str, Any]:
        """Serialize response strictly enforcing role-specific data minimization rules."""
        data = self.model_dump()
        spec = ROLE_DATA_PRIVACY_MATRIX.get(caller_role, ROLE_DATA_PRIVACY_MATRIX["customer_service"])
        for redacted_f in spec["redacted_consumer_fields"]:
            if redacted_f in data["customer"]:
                data["customer"][redacted_f] = None
        if data.get("service_connection"):
            for redacted_f in spec["redacted_service_conn_fields"]:
                if redacted_f in data["service_connection"]:
                    data["service_connection"][redacted_f] = None
        return data


class OutageDetailsResponse(BaseModel):
    """Full grounded operational response for get_outage_details."""
    model_config = ConfigDict(extra="forbid")

    outage_id: str
    division_id: str
    affected_transformer_id: Optional[str] = None
    affected_transformer_code: Optional[str] = None
    affected_feeder_id: Optional[str] = None
    affected_feeder_name: Optional[str] = None
    status: str
    cause_code: str
    outage_start_at: datetime
    restoration_at: Optional[datetime] = None  # Explicitly null if missing or active
    source_updated_at: Optional[datetime] = None
    work_orders: List[WorkOrderSummary] = Field(default_factory=list)
    linked_complaints_count: int = 0
    complaints: List[ComplaintSummary] = Field(default_factory=list)
    has_unresolved_discrepancy: bool = Field(
        default=False,
        description="True if any cross-system discrepancies or status conflicts were detected."
    )
    detected_conflicts: List[ConflictRecord] = Field(default_factory=list)
    staleness_threshold_hours: int = 24
    retrieved_at: datetime


# -----------------------------------------------------------------------------
# Explicit Role-Specific Operational Response Models
# -----------------------------------------------------------------------------

class CustomerServiceConsumerOutageStatusResponse(ConsumerOutageStatusResponse):
    """Explicit role response model for customer_service (strict PII, load, & meter redaction)."""
    pass


class FieldEngineerConsumerOutageStatusResponse(ConsumerOutageStatusResponse):
    """Explicit role response model for field_engineer (personal PII redacted; meter, phase, & load preserved)."""
    pass


class AuditorConsumerOutageStatusResponse(ConsumerOutageStatusResponse):
    """Explicit role response model for auditor (personal PII redacted; audit provenance, meter, & load preserved)."""
    pass


class ControlRoomConsumerOutageStatusResponse(ConsumerOutageStatusResponse):
    """Explicit role response model for control_room (full operational and justified customer context)."""
    pass


class AffectedTransformerItem(BaseModel):
    """Grounded distribution transformer associated with one or more matching outage records."""
    model_config = ConfigDict(extra="forbid")

    transformer_id: str
    transformer_code: Optional[str] = None
    division_id: str
    area_name: Optional[str] = None
    feeder_id: Optional[str] = None
    capacity_kva: Optional[float] = None
    status: Optional[str] = None
    outage_count: int = 1
    outage_ids: List[str] = Field(default_factory=list)


class DivisionOutageTransformerSummary(BaseModel):
    """Per-division breakdown of distinct outage-affected transformers and outage records."""
    model_config = ConfigDict(extra="forbid")

    division_id: str
    distinct_affected_transformers_count: int = 0
    matching_outage_records_count: int = 0
    areas: List[str] = Field(default_factory=list)


class OutageAffectedTransformersResponse(BaseModel):
    """Grounded response for distinct transformers affected by outage records within authorized scope."""
    model_config = ConfigDict(extra="forbid")

    status_filter: str = "ACTIVE"
    division_scope: str = "ALL"
    caller_division_scope: str = "ALL"
    area_name: Optional[str] = None
    distinct_affected_transformers_count: int = 0
    matching_outage_records_count: int = 0
    total_transformers_in_scope: int = 0
    unresolved_outage_count: int = 0
    unresolved_outage_ids: List[str] = Field(default_factory=list)
    unassociated_division_outage_count: int = 0
    affected_transformer_ids: List[str] = Field(default_factory=list)
    affected_transformers: List[AffectedTransformerItem] = Field(default_factory=list)
    division_summary: List[DivisionOutageTransformerSummary] = Field(default_factory=list)
    affected_area_names: List[str] = Field(default_factory=list)
    affected_area_name: Optional[str] = None
    is_synthetic: bool = True
    coverage_note: str = ""
    retrieved_at: datetime


class WorkOrderListItem(BaseModel):
    """Grounded WFM work order record for authorized operational views."""
    model_config = ConfigDict(extra="forbid")

    work_order_id: str
    division_id: str
    outage_id: Optional[str] = None
    outage_status: Optional[str] = None
    assigned_crew_id: Optional[str] = None
    priority: Optional[str] = None
    status: str
    restoration_status: Optional[str] = None
    affected_transformer_id: Optional[str] = None
    affected_transformer_code: Optional[str] = None
    area_name: Optional[str] = None
    has_conflict: bool = False
    conflict_summary: Optional[str] = None
    source_updated_at: Optional[datetime] = None


class WorkOrderListResponse(BaseModel):
    """Paginated list of WFM work orders within caller division scope."""
    model_config = ConfigDict(extra="forbid")

    total_matching: int = 0
    open_count: int = 0
    completed_count: int = 0
    conflict_count: int = 0
    division_scope: str = "ALL"
    items: List[WorkOrderListItem] = Field(default_factory=list)
    retrieved_at: datetime
