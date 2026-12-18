"""Pydantic schemas for utility network hierarchy traversal and topology inspection."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class TopologyStatus(str, Enum):
    """Canonical topology status for upstream hierarchy resolution."""
    CONNECTED = "CONNECTED"
    GAP_NO_SERVICE_CONNECTION = "GAP_NO_SERVICE_CONNECTION"
    GAP_PENDING_POLE = "GAP_PENDING_POLE"
    GAP_UNRESOLVED_POLE = "GAP_UNRESOLVED_POLE"
    GAP_MISSING_PARENT = "GAP_MISSING_PARENT"


# ---------------------------------------------------------
# Node Schemas for Individual Network Hierarchy Entities
# ---------------------------------------------------------

class SubstationNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    substation_id: str = Field(..., description="Unique Substation identifier")
    substation_name: str = Field(..., description="Name of the 33/11kV Substation")
    division_id: str = Field(..., description="Operational division ID")
    area_id: str = Field(..., description="Geographic area reference ID")
    status: str = Field(..., description="Operational status (e.g. ACTIVE)")
    voltage_kv: Decimal = Field(..., description="Rated operating voltage in kV")
    capacity_mva: Decimal = Field(..., description="Rated transformer capacity in MVA")
    latitude: Optional[Decimal] = Field(None, description="GIS Latitude")
    longitude: Optional[Decimal] = Field(None, description="GIS Longitude")
    source_updated_at: datetime = Field(..., description="Source system update timestamp")


class FeederNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    feeder_id: str = Field(..., description="Unique Feeder identifier")
    substation_id: str = Field(..., description="Parent Substation ID")
    division_id: str = Field(..., description="Operational division ID")
    feeder_name: str = Field(..., description="Feeder designation / name")
    status: str = Field(..., description="Operational status (e.g. ENERGIZED)")
    operating_voltage_kv: Decimal = Field(..., description="Operating voltage in kV")
    max_capacity_amps: Decimal = Field(..., description="Maximum rated current in Amperes")
    source_updated_at: datetime = Field(..., description="Source system update timestamp")


class TransformerNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transformer_id: str = Field(..., description="Unique Distribution Transformer identifier")
    feeder_id: str = Field(..., description="Parent 11kV Feeder ID")
    transformer_code: str = Field(..., description="Utility asset code")
    division_id: str = Field(..., description="Operational division ID")
    area_id: str = Field(..., description="Geographic area ID")
    status: str = Field(..., description="Operational status (e.g. IN_SERVICE)")
    capacity_kva: Decimal = Field(..., description="Capacity in kVA")
    latitude: Optional[Decimal] = Field(None, description="GIS Latitude")
    longitude: Optional[Decimal] = Field(None, description="GIS Longitude")
    source_updated_at: datetime = Field(..., description="Source system update timestamp")


class PoleNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pole_id: str = Field(..., description="Unique Pole identifier")
    transformer_id: Optional[str] = Field(None, description="Parent Transformer ID (NULL if unmapped)")
    division_id: str = Field(..., description="Operational division ID")
    pole_code: str = Field(..., description="Physical tag code on pole")
    pole_type: str = Field(..., description="Pole construction type (e.g. CONCRETE_PSCC)")
    status: str = Field(..., description="Operational status")
    mapping_status: str = Field(..., description="GIS mapping status (MAPPED, UNRESOLVED_SURVEY)")
    latitude: Optional[Decimal] = Field(None, description="GIS Latitude")
    longitude: Optional[Decimal] = Field(None, description="GIS Longitude")
    source_updated_at: datetime = Field(..., description="Source system update timestamp")


class ServiceConnectionNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    connection_id: str = Field(..., description="Unique Service Connection identifier")
    customer_id: str = Field(..., description="Consumer ID served by this connection")
    pole_id: Optional[str] = Field(None, description="Parent Pole ID (NULL if pending allocation)")
    division_id: str = Field(..., description="Operational division ID")
    connection_status: str = Field(..., description="Status (CONNECTED, PENDING_POLE_ALLOCATION)")
    meter_number: str = Field(..., description="Physical meter serial number")
    phase_type: str = Field(..., description="Phase configuration (1_PHASE, 3_PHASE)")
    source_updated_at: datetime = Field(..., description="Source system update timestamp")


class ConsumerNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    customer_id: str = Field(..., description="Unique Consumer identifier")
    customer_name: str = Field(..., description="Customer / Account holder name")
    division_id: str = Field(..., description="Operational division ID")
    account_status: str = Field(..., description="Account status (ACTIVE, SUSPENDED)")
    consumer_category: str = Field(..., description="Tariff category (DOMESTIC, COMMERCIAL)")
    sanctioned_load_kw: Decimal = Field(..., description="Sanctioned load in kW")
    billing_address: str = Field(..., description="Billing address")
    contact_phone_mask: Optional[str] = Field(None, description="Masked phone number")
    source_updated_at: datetime = Field(..., description="Source system update timestamp")


# ---------------------------------------------------------
# Upstream Traversal Schemas
# ---------------------------------------------------------

class ConsumerUpstreamHierarchyResponse(BaseModel):
    customer_id: str
    division_id: str
    topology_status: TopologyStatus = Field(
        ...,
        description="Canonical topology status: CONNECTED, GAP_NO_SERVICE_CONNECTION, GAP_PENDING_POLE, GAP_UNRESOLVED_POLE, GAP_MISSING_PARENT"
    )
    missing_parent_entity: Optional[str] = Field(
        None,
        description="Identifies the missing parent entity tier if topology_status == GAP_MISSING_PARENT ('pole', 'transformer', 'feeder', 'substation')"
    )
    gap_reason: Optional[str] = Field(
        None,
        description="Detailed explanation of topological gap or missing parent if applicable"
    )
    consumer: ConsumerNode
    service_connection: Optional[ServiceConnectionNode] = None
    pole: Optional[PoleNode] = None
    transformer: Optional[TransformerNode] = None
    feeder: Optional[FeederNode] = None
    substation: Optional[SubstationNode] = None
    path_summary: List[str] = Field(
        default_factory=list,
        description="Sequential upstream asset identifiers from consumer to substation"
    )
    retrieved_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp when hierarchy was resolved"
    )


# ---------------------------------------------------------
# Downstream Tree Schemas
# ---------------------------------------------------------

class PoleTreeNode(BaseModel):
    pole: PoleNode
    connected_consumer_count: int = 0
    consumers: Optional[List[ConsumerNode]] = None


class TransformerTreeNode(BaseModel):
    transformer: TransformerNode
    poles: List[PoleTreeNode] = Field(default_factory=list)
    total_pole_count: int = 0
    total_consumer_count: int = 0


class FeederTreeNode(BaseModel):
    feeder: FeederNode
    transformers: List[TransformerTreeNode] = Field(default_factory=list)
    total_transformer_count: int = 0
    total_pole_count: int = 0
    total_consumer_count: int = 0


class FeederDownstreamTreeResponse(BaseModel):
    feeder: FeederNode
    upstream_substation: Optional[SubstationNode] = None
    transformers: List[TransformerTreeNode] = Field(default_factory=list)
    total_transformers: int
    total_poles: int
    total_consumers: int
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SubstationDownstreamTreeResponse(BaseModel):
    substation: SubstationNode
    feeders: List[FeederTreeNode] = Field(default_factory=list)
    total_feeders: int
    total_transformers: int
    total_poles: int
    total_consumers: int
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TransformerHierarchyResponse(BaseModel):
    transformer: TransformerNode
    upstream_feeder: Optional[FeederNode] = None
    upstream_substation: Optional[SubstationNode] = None
    poles: List[PoleTreeNode] = Field(default_factory=list)
    total_poles: int
    total_consumers: int
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PoleConnectedConsumersResponse(BaseModel):
    pole: PoleNode
    upstream_transformer: Optional[TransformerNode] = None
    upstream_feeder: Optional[FeederNode] = None
    upstream_substation: Optional[SubstationNode] = None
    consumers: List[ConsumerNode] = Field(default_factory=list)
    total_consumers: int
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------
# Consumer Directory & CIS Operational Schemas
# ---------------------------------------------------------

class ConsumerDirectoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    customer_id: str
    customer_name: str
    division_id: str
    account_status: str
    consumer_category: str
    sanctioned_load_kw: Decimal
    billing_address: str
    contact_phone_mask: Optional[str] = None
    connection_id: Optional[str] = None
    meter_number: Optional[str] = None
    connection_status: Optional[str] = None
    phase_type: Optional[str] = None
    pole_id: Optional[str] = None
    pole_type: Optional[str] = None
    transformer_id: Optional[str] = None
    feeder_id: Optional[str] = None
    substation_id: Optional[str] = None
    locality: str
    supply_status: str = Field("UNKNOWN", description="Supply condition: UPSTREAM_OUTAGE_DETECTED, NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED, NOT_ENERGIZED_NOT_APPLICABLE, UNKNOWN")
    active_outage_id: Optional[str] = None
    active_outage_status: Optional[str] = None
    active_outage_cause: Optional[str] = None


class ConsumerDirectoryResponse(BaseModel):
    items: List[ConsumerDirectoryItem]
    total: int = Field(..., description="Count of records matching current filters")
    limit: int
    offset: int
    division_scope: str
    total_accounts: int = Field(12001, description="Total consumer accounts across network")
    connected_count: int = Field(12000, description="Total connected / pole allocated accounts")
    pending_count: int = Field(1, description="Total pending pole allocation accounts")


class ConsumerComplaintItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    complaint_id: str
    customer_id: str
    division_id: str
    locality: Optional[str] = None
    related_outage_id: Optional[str] = None
    category: str
    status: str
    complaint_text: str
    complaint_created_at: datetime
    complaint_updated_at: Optional[datetime] = None


class ComplaintListResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_matching: int = 0
    open_count: int = 0
    closed_count: int = 0
    division_scope: str = "ALL"
    items: List[ConsumerComplaintItem] = Field(default_factory=list)
