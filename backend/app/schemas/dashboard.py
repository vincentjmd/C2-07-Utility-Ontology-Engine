"""Pydantic schemas for Dashboard Metrics & Provenance Sources APIs."""

from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class GridInventoryMetrics(BaseModel):
    """Structural grid asset inventory."""
    substations_count: int = Field(..., description="Total primary 33/11kV substations")
    feeders_count: int = Field(..., description="Total 11kV distribution feeders")
    transformers_count: int = Field(..., description="Total 11kV/415V distribution transformers (DTS)")
    poles_count: int = Field(..., description="Total low-tension distribution poles")
    in_line_poles_count: int = Field(..., description="Structural in-line routing poles (conductor corridor spans)")
    tap_off_poles_count: int = Field(..., description="Service tap-off poles with connected customer meters")
    consumers_count: int = Field(..., description="Total consumer accounts")
    connections_count: int = Field(..., description="Total physical service connections")


class OperationalStatusMetrics(BaseModel):
    """Operational life-cycle ticket status."""
    active_outages: int = Field(..., description="Currently active disturbance outages")
    restored_outages: int = Field(..., description="Restored historical outages in snapshot period")
    total_outages: int = Field(..., description="Total outage event records")
    open_work_orders: int = Field(..., description="Work orders currently ON_SITE or REPAIRING")
    completed_work_orders: int = Field(..., description="Completed maintenance work orders")
    total_work_orders: int = Field(..., description="Total field work orders")
    active_complaints: int = Field(..., description="Registered or in-progress customer complaints")
    total_complaints: int = Field(..., description="Total consumer complaints intake")
    conflicts_detected: int = Field(..., description="Cross-system status discrepancies detected between OMS and WFM")


class ReliabilityIndices(BaseModel):
    """IEEE 1366 reliability indices calculated from synthetic event intervals."""
    saifi: float = Field(..., description="System Average Interruption Frequency Index (interruptions/consumer)")
    saidi: float = Field(..., description="System Average Interruption Duration Index (minutes/consumer)")
    caidi: float = Field(..., description="Customer Average Interruption Duration Index (minutes/interruption)")
    is_synthetic_demonstration: bool = Field(True, description="Explicit synthetic disclosure flag")
    demonstration_disclosure: str = Field(
        "Demonstration metrics derived from simulated event intervals in synthetic test database.",
        description="Public notice clarifying demonstration status",
    )


class ConsumerCategoryBreakdown(BaseModel):
    """APERC consumer tariff category account breakdown."""
    domestic: int = Field(..., description="Category I: Domestic accounts (1.0-5.0 kW)")
    commercial: int = Field(..., description="Category II: Commercial accounts (3.0-25.0 kW)")
    industrial: int = Field(..., description="Category III: Industrial accounts (20.0-100.0 kW)")
    agricultural: int = Field(..., description="Category IV/V: Agricultural & general accounts")


class DashboardProvenanceMetadata(BaseModel):
    """Data provenance and environment authenticity notice."""
    data_origin: str = Field("SYNTHETIC_TEST_GRID", description="Data origin classification")
    is_live_telemetry: bool = Field(False, description="Explicit disclosure: zero live telemetry accessed")
    division_scope: str = Field(..., description="Caller's division authorization boundary")
    retrieved_at: str = Field(..., description="Runtime gateway query execution timestamp")
    database_connected: bool = Field(True, description="PostgreSQL database connectivity status")


class DashboardMetricsResponse(BaseModel):
    """Authoritative division-scoped operational metrics calculated from actual database records."""
    division_scope: str = Field(..., description="Division scope evaluated for these metrics")
    grid_inventory: GridInventoryMetrics
    operational_status: OperationalStatusMetrics
    reliability_indices: ReliabilityIndices
    consumer_categories: ConsumerCategoryBreakdown
    provenance: DashboardProvenanceMetadata


class SchemaSourceHealth(BaseModel):
    """Individual logical PostgreSQL schema health and record provenance."""
    schema_name: str = Field(..., description="Logical database schema (network_gis, cis, oms, wfm, audit)")
    display_name: str = Field(..., description="Human-friendly domain name")
    table_count: int = Field(..., description="Number of domain tables in this schema")
    total_records: int = Field(..., description="Actual row count in this schema")
    last_source_update: Optional[str] = Field(None, description="Most recent source_updated_at timestamp")
    status: str = Field("ONLINE", description="Logical schema availability status")


class ProvenanceSourcesResponse(BaseModel):
    """Accurate representation of database connectivity, logical PostgreSQL schema availability and data freshness."""
    overall_status: str = Field("HEALTHY", description="Overall engine data tier health")
    database_connected: bool = Field(True, description="PostgreSQL connection state")
    system_architecture_disclosure: str = Field(
        "All utility operational systems (network_gis, cis, oms, wfm, audit) are hosted as logical PostgreSQL schemas within the Utility Ontology Engine database rather than live external enterprise utility servers.",
        description="Truthful architectural disclosure",
    )
    schemas: List[SchemaSourceHealth]
    retrieved_at: str = Field(..., description="Timestamp of health check probe")


class ConsumerIdRange(BaseModel):
    """Verified contiguous consumer identifier range within an authorized division."""
    start_id: str = Field(..., description="First consumer identifier in this contiguous range")
    end_id: str = Field(..., description="Last consumer identifier in this contiguous range")
    count: int = Field(..., ge=1, description="Number of consumers in this contiguous range")


class AssignedCoverageResponse(BaseModel):
    """Authorized division-scoped consumer coverage summary for Field Engineers (zero PII)."""
    division_id: str = Field(..., description="Authenticated Field Engineer division identifier")
    division_label: str = Field(..., description="Human-readable division label")
    localities: List[str] = Field(default_factory=list, description="Authorized localities within the assigned division")
    accessible_consumers_count: int = Field(..., ge=0, description="Total consumer accounts accessible in this division")
    consumer_id_ranges: List[ConsumerIdRange] = Field(
        default_factory=list,
        description="Verified contiguous consumer ID ranges (multiple spans shown when non-contiguous)",
    )
    additional_ranges_count: int = Field(0, ge=0, description="Count of additional non-contiguous spans beyond displayed ranges")
    is_contiguous: bool = Field(True, description="True only when all consumer IDs form a single contiguous span")
    has_sufficient_range_data: bool = Field(True, description="True when verified records support explicit identifier ranges")
    coverage_description: str = Field(..., description="Concise plain-language summary of identifier coverage")
    scope_explanation: str = Field(..., description="Explanation of authorized topology inspection scope")
    retrieved_at: str = Field(..., description="UTC ISO-8601 retrieval timestamp")
