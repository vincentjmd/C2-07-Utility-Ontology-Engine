"""Unified Domain Entity, Attribute, Relationship & Terminology Catalog for C2-07.

Grounds all 11 persisted utility/governance entity models, their exact stored columns,
computable derived metrics, explicitly absent telemetry/SCADA/billing attributes,
role-based visibility rules, entity-specific identifier normalization patterns,
and electrical concept distinctions directly against PostgreSQL schemas.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple


ALL_OPERATIONAL_ROLES: Tuple[str, ...] = (
    "control_room",
    "field_engineer",
    "customer_service",
    "auditor",
    "executive",
)
TECHNICAL_AND_GOVERNANCE_ROLES: Tuple[str, ...] = (
    "control_room",
    "field_engineer",
    "auditor",
    "executive",
)
PII_AUTHORIZED_ROLES: Tuple[str, ...] = ("control_room",)


@dataclass(frozen=True)
class AttributeSpec:
    name: str
    label: str
    value_type: str
    unit: Optional[str] = None
    stored: bool = True
    derived: bool = False
    available: bool = True
    table_column: Optional[str] = None
    aliases: Tuple[str, ...] = ()
    allowed_roles: Tuple[str, ...] = ALL_OPERATIONAL_ROLES
    note: Optional[str] = None


@dataclass(frozen=True)
class RelationshipSpec:
    name: str
    target_entity: str
    direction: str  # "upstream" | "downstream" | "cross_system" | "spatial"
    fk_column: str
    tool_names: Tuple[str, ...]
    description: str


@dataclass(frozen=True)
class EntitySpec:
    entity_type: str
    display_name: str
    table_name: str
    primary_id_col: str
    display_code_col: Optional[str]
    division_col: Optional[str]
    canonical_regex: str
    display_code_regex: Optional[str]
    canonical_prefix: str
    code_prefix: Optional[str]
    pad_length: int
    code_pad_length: Optional[int]
    restricted_for_customer_service: bool
    stored_attributes: Tuple[AttributeSpec, ...]
    derived_attributes: Tuple[AttributeSpec, ...]
    unavailable_attributes: Tuple[AttributeSpec, ...]
    relationships: Tuple[RelationshipSpec, ...]
    primary_tools: Tuple[str, ...]


@dataclass(frozen=True)
class ConceptDistinction:
    key: str
    asked_terms: Tuple[str, ...]
    stored_equivalent: Optional[str]
    absent_concept: str
    explanation: str


# -----------------------------------------------------------------------------
# Authoritative 11-Entity Domain Catalog (Verified Against backend/app/models/*)
# -----------------------------------------------------------------------------

DOMAIN_ENTITY_CATALOG: Dict[str, EntitySpec] = {
    "substation": EntitySpec(
        entity_type="substation",
        display_name="33/11kV Distribution Substation",
        table_name="network_gis.substation",
        primary_id_col="substation_id",
        display_code_col="substation_name",
        division_col="division_id",
        canonical_regex=r"^SUB-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=None,
        canonical_prefix="SUB-VSP-",
        code_prefix=None,
        pad_length=3,
        code_pad_length=None,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("substation_id", "Substation ID", "string", table_column="substation_id", aliases=("id", "substation id"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("substation_name", "Substation Name", "string", table_column="substation_name", aliases=("name", "substation name"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division", "zone"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("area_id", "Area ID", "string", table_column="area_id", aliases=("area id",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("status", "Operational Status", "string", table_column="status", aliases=("status", "state"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("voltage_kv", "Primary Voltage Rating", "decimal", unit="kV", table_column="voltage_kv", aliases=("voltage", "voltage rating", "nominal voltage", "kv", "voltage level"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("capacity_mva", "Rated Transformer Capacity", "decimal", unit="MVA", table_column="capacity_mva", aliases=("capacity", "rated capacity", "mva", "rating"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("latitude", "GIS Latitude", "decimal", unit="deg", table_column="latitude", aliases=("latitude", "lat", "coordinates", "location", "gps", "gis"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("longitude", "GIS Longitude", "decimal", unit="deg", table_column="longitude", aliases=("longitude", "lon", "lng", "coordinates", "location", "gps", "gis"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at", "source timestamp", "provenance"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        derived_attributes=(
            AttributeSpec("area_name", "Locality / Area Name", "string", stored=False, derived=True, aliases=("locality", "area", "area name"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_feeders", "Connected 11kV Feeders Count", "integer", stored=False, derived=True, aliases=("feeder count", "how many feeders", "feeders"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_transformers", "Downstream Distribution Transformers", "integer", stored=False, derived=True, aliases=("transformer count", "how many transformers", "dts count"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_poles", "Downstream LT Poles", "integer", stored=False, derived=True, aliases=("pole count", "how many poles"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_consumers", "Downstream Connected Consumers", "integer", stored=False, derived=True, aliases=("consumer count", "how many consumers", "customers served"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        unavailable_attributes=(
            AttributeSpec("live_power_mw", "Instantaneous / Live Substation Power Flow", "decimal", unit="MW", stored=False, available=False, aliases=("live power", "actual power", "power flow", "power output", "the power of", "generation", "megawatt", "mw", "real-time power", "scada power", "loading percentage", "substation load"), note="Only static rated capacity_mva and nominal voltage_kv exist in network_gis.substation; live SCADA MW/MVA telemetry is absent."),
            AttributeSpec("live_current_amps", "Live Busbar Current", "decimal", unit="A", stored=False, available=False, aliases=("live current", "amps", "amperage", "current reading", "busbar current"), note="No live SCADA current telemetry is modeled on substations."),
            AttributeSpec("measured_voltage_kv", "Live Busbar Measured Voltage", "decimal", unit="kV", stored=False, available=False, aliases=("voltage reading", "measured voltage", "live voltage"), note="Only nominal rated voltage_kv is persisted."),
        ),
        relationships=(
            RelationshipSpec("area", "area_boundary", "spatial", "area_id", ("search_assets_by_geographic_area",), "Geographic area containing the substation"),
            RelationshipSpec("outgoing_feeders", "feeder", "downstream", "substation_id", ("get_substation_downstream_tree",), "11kV feeders originating from this substation"),
        ),
        primary_tools=("get_substation_downstream_tree", "search_assets_by_geographic_area", "count_utility_entities"),
    ),

    "feeder": EntitySpec(
        entity_type="feeder",
        display_name="11kV Primary Feeder",
        table_name="network_gis.feeder",
        primary_id_col="feeder_id",
        display_code_col="feeder_name",
        division_col="division_id",
        canonical_regex=r"^FDR-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=None,
        canonical_prefix="FDR-VSP-",
        code_prefix=None,
        pad_length=3,
        code_pad_length=None,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("feeder_id", "Feeder ID", "string", table_column="feeder_id", aliases=("id", "feeder id"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("feeder_name", "Feeder Name", "string", table_column="feeder_name", aliases=("name", "feeder name"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("substation_id", "Upstream Substation ID", "string", table_column="substation_id", aliases=("substation", "upstream substation", "parent substation"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("status", "Feeder Status", "string", table_column="status", aliases=("status", "state", "energized"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("operating_voltage_kv", "Nominal Operating Voltage", "decimal", unit="kV", table_column="operating_voltage_kv", aliases=("operating voltage", "voltage", "voltage rating", "kv", "nominal voltage"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("max_capacity_amps", "Maximum Rated Ampacity", "decimal", unit="A", table_column="max_capacity_amps", aliases=("max capacity", "ampacity", "rated current", "max current", "capacity amps", "maximum current", "amps rating"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at", "source timestamp"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        derived_attributes=(
            AttributeSpec("rated_apparent_power_mva", "Derived Rated Apparent Power Ceiling", "decimal", unit="MVA", stored=False, derived=True, aliases=("rated power", "apparent power ceiling", "thermal mva", "rated mva"), note="Derived strictly from sqrt(3) * operating_voltage_kv * max_capacity_amps / 1000; static thermal ceiling, NOT live power flow."),
            AttributeSpec("upstream_substation_name", "Upstream Substation Name", "string", stored=False, derived=True, aliases=("substation name", "parent substation"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_transformers", "Downstream Distribution Transformers", "integer", stored=False, derived=True, aliases=("transformers", "transformer count", "how many transformers"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_downstream_transformer_kva", "Sum of Installed Downstream DTS Capacity", "decimal", unit="kVA", stored=False, derived=True, aliases=("installed kva", "downstream capacity"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_poles", "Downstream LT Poles", "integer", stored=False, derived=True, aliases=("poles", "pole count"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_consumers", "Downstream Connected Consumers", "integer", stored=False, derived=True, aliases=("consumers", "consumer count"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("active_outage_ids", "Active Outages on Feeder", "list", stored=False, derived=True, aliases=("outages", "active outages", "faults"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        unavailable_attributes=(
            AttributeSpec("live_feeder_loading", "Live Feeder Loading / Current / Power Flow", "decimal", unit="% / A / MW", stored=False, available=False, aliases=("feeder loading", "live load", "actual load", "current load", "loading", "load percentage", "amperage", "live amps", "power flow", "active power", "reactive power", "power factor", "frequency", "phase current"), note="No live SCADA loading or real-time current (A)/kW telemetry exists on network_gis.feeder; only static rated max_capacity_amps and nominal operating_voltage_kv are stored."),
            AttributeSpec("measured_voltage_kv", "Live Measured Feeder Voltage", "decimal", unit="kV", stored=False, available=False, aliases=("voltage reading", "measured voltage", "live voltage"), note="Only nominal operating_voltage_kv rating is stored."),
        ),
        relationships=(
            RelationshipSpec("upstream_substation", "substation", "upstream", "substation_id", ("get_feeder_downstream_tree",), "33/11kV substation feeding this 11kV line"),
            RelationshipSpec("downstream_transformers", "transformer", "downstream", "feeder_id", ("get_feeder_downstream_tree",), "Distribution transformers fed by this feeder"),
            RelationshipSpec("outages", "outage", "cross_system", "affected_feeder_id", ("get_feeder_downstream_tree", "get_outage_breakdown"), "OMS outages affecting this feeder"),
        ),
        primary_tools=("get_feeder_downstream_tree", "count_utility_entities"),
    ),

    "transformer": EntitySpec(
        entity_type="transformer",
        display_name="Distribution Transformer (DTS)",
        table_name="network_gis.transformer",
        primary_id_col="transformer_id",
        display_code_col="transformer_code",
        division_col="division_id",
        canonical_regex=r"^DTS-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=r"^TR-\d{1,6}$",
        canonical_prefix="DTS-VSP-",
        code_prefix="TR-",
        pad_length=4,
        code_pad_length=4,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("transformer_id", "Transformer ID", "string", table_column="transformer_id", aliases=("id", "transformer id", "canonical id"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("transformer_code", "Asset Code", "string", table_column="transformer_code", aliases=("code", "transformer code", "tr code", "asset tag"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("feeder_id", "Upstream 11kV Feeder ID", "string", table_column="feeder_id", aliases=("feeder", "upstream feeder", "parent feeder", "fed by"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("area_id", "Area ID", "string", table_column="area_id", aliases=("area id",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("status", "Operational Status", "string", table_column="status", aliases=("status", "state", "in service"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("capacity_kva", "Rated Capacity", "decimal", unit="kVA", table_column="capacity_kva", aliases=("capacity", "kva", "rating", "rated capacity", "capacity kva", "size"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("latitude", "GIS Latitude", "decimal", unit="deg", table_column="latitude", aliases=("latitude", "lat", "coordinates", "location", "gps", "gis"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("longitude", "GIS Longitude", "decimal", unit="deg", table_column="longitude", aliases=("longitude", "lon", "lng", "coordinates", "location", "gps", "gis"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at", "source timestamp", "provenance"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        derived_attributes=(
            AttributeSpec("area_name", "Locality / Area Name", "string", stored=False, derived=True, aliases=("locality", "area", "area name", "neighborhood"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("upstream_feeder_name", "Upstream Feeder Name", "string", stored=False, derived=True, aliases=("feeder name",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("upstream_substation_id", "Upstream Substation ID", "string", stored=False, derived=True, aliases=("substation", "upstream substation"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("upstream_substation_name", "Upstream Substation Name", "string", stored=False, derived=True, aliases=("substation name",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_poles", "Connected LT Poles Count", "integer", stored=False, derived=True, aliases=("poles", "pole count", "connected poles", "how many poles"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_consumers", "Connected Consumers Count", "integer", stored=False, derived=True, aliases=("consumers", "customers", "consumer count", "how many consumers", "connected consumers"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("active_outage_count", "Active Outage Count", "integer", stored=False, derived=True, aliases=("active outages", "outages", "outage status", "has outage"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        unavailable_attributes=(
            AttributeSpec("transformer_loading_pct", "Live Transformer Loading / Load Factor / kW Load", "decimal", unit="% / kW", stored=False, available=False, aliases=("loading", "load factor", "percentage load", "live load", "actual load", "current load", "oil temperature", "winding temperature", "tap position", "earth resistance", "measured secondary voltage", "phase imbalance", "live amps"), note="Only static rated capacity_kva is stored in network_gis.transformer; live SCADA loading %, winding/oil temperature, and LT secondary voltage telemetry are not stored in PostgreSQL."),
        ),
        relationships=(
            RelationshipSpec("upstream_feeder", "feeder", "upstream", "feeder_id", ("get_transformer_hierarchy",), "Upstream 11kV feeder"),
            RelationshipSpec("connected_poles", "pole", "downstream", "transformer_id", ("get_poles_by_transformer", "get_transformer_hierarchy"), "LT poles fed by this transformer"),
            RelationshipSpec("outages", "outage", "cross_system", "affected_transformer_id", ("get_transformer_details", "get_outage_affected_transformers"), "OMS outages affecting this transformer"),
        ),
        primary_tools=("get_transformer_details", "get_poles_by_transformer", "get_transformer_hierarchy", "search_assets_by_geographic_area", "count_utility_entities"),
    ),

    "pole": EntitySpec(
        entity_type="pole",
        display_name="LT Distribution Pole",
        table_name="network_gis.pole",
        primary_id_col="pole_id",
        display_code_col="pole_code",
        division_col="division_id",
        canonical_regex=r"^POL-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=r"^P-(?:\d{1,6}|GAP-\d+)$",
        canonical_prefix="POL-VSP-",
        code_prefix="P-",
        pad_length=6,
        code_pad_length=5,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("pole_id", "Pole ID", "string", table_column="pole_id", aliases=("id", "pole id"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("pole_code", "Pole Tag Code", "string", table_column="pole_code", aliases=("code", "pole code", "tag", "pole tag"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("transformer_id", "Upstream Transformer ID", "string", table_column="transformer_id", aliases=("transformer", "upstream transformer", "parent transformer", "dts"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("pole_type", "Pole Construction Type", "string", table_column="pole_type", aliases=("type", "pole type", "construction", "material", "pscc"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("status", "Operational Status", "string", table_column="status", aliases=("status", "state"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("mapping_status", "GIS Mapping Status", "string", table_column="mapping_status", aliases=("mapping", "mapping status", "survey status", "mapped", "unresolved"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("latitude", "GIS Latitude", "decimal", unit="deg", table_column="latitude", aliases=("latitude", "lat", "coordinates", "location", "gps", "gis"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("longitude", "GIS Longitude", "decimal", unit="deg", table_column="longitude", aliases=("longitude", "lon", "lng", "coordinates", "location", "gps", "gis"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at", "source timestamp"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        derived_attributes=(
            AttributeSpec("upstream_feeder_id", "Upstream Feeder ID", "string", stored=False, derived=True, aliases=("feeder", "upstream feeder"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("upstream_substation_id", "Upstream Substation ID", "string", stored=False, derived=True, aliases=("substation", "upstream substation"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("total_consumers", "Connected Consumers Count", "integer", stored=False, derived=True, aliases=("consumers", "customers", "connected consumers", "how many consumers"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        unavailable_attributes=(
            AttributeSpec("pole_height_or_earth_resistance", "Physical Height / Span Length / Earth Resistance", "decimal", stored=False, available=False, aliases=("height", "pole height", "span length", "earth resistance", "earthing", "cross arm", "insulator", "voltage"), note="Only pole_type, status, mapping_status, transformer_id, and GIS coordinates are persisted on network_gis.pole."),
        ),
        relationships=(
            RelationshipSpec("upstream_transformer", "transformer", "upstream", "transformer_id", ("get_pole_details", "get_pole_connected_consumers"), "Parent distribution transformer"),
            RelationshipSpec("connected_consumers", "consumer", "downstream", "pole_id", ("get_pole_connected_consumers",), "Consumers served via service_connection from this pole"),
        ),
        primary_tools=("get_pole_details", "get_pole_connected_consumers", "get_poles_by_transformer", "search_assets_by_geographic_area"),
    ),

    "consumer": EntitySpec(
        entity_type="consumer",
        display_name="Consumer Account",
        table_name="cis.consumer",
        primary_id_col="customer_id",
        display_code_col=None,
        division_col="division_id",
        canonical_regex=r"^CONS-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=None,
        canonical_prefix="CONS-VSP-",
        code_prefix=None,
        pad_length=7,
        code_pad_length=None,
        restricted_for_customer_service=False,
        stored_attributes=(
            AttributeSpec("customer_id", "Consumer Account ID", "string", table_column="customer_id", aliases=("id", "consumer id", "account id", "customer id", "account number"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("account_status", "Account Status", "string", table_column="account_status", aliases=("account status", "status", "active"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("consumer_category", "Tariff / Consumer Category", "string", table_column="consumer_category", aliases=("category", "tariff", "tariff category", "consumer category", "class"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES, note="Redacted for customer_service under Role Data Minimization Matrix."),
            AttributeSpec("sanctioned_load_kw", "Sanctioned Load", "decimal", unit="kW", table_column="sanctioned_load_kw", aliases=("sanctioned load", "load", "kw", "connected load", "load kw", "sanctioned"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES, note="Redacted for customer_service under Role Data Minimization Matrix."),
            AttributeSpec("customer_name", "Account Holder Name", "string", table_column="customer_name", aliases=("name", "customer name", "consumer name"), allowed_roles=PII_AUTHORIZED_ROLES, note="Personal PII: restricted exclusively to control_room."),
            AttributeSpec("billing_address", "Billing Premises Address", "string", table_column="billing_address", aliases=("address", "billing address", "premises", "street address"), allowed_roles=PII_AUTHORIZED_ROLES, note="Personal PII: restricted exclusively to control_room."),
            AttributeSpec("contact_phone_mask", "Masked Contact Phone", "string", table_column="contact_phone_mask", aliases=("phone", "mobile", "contact", "phone mask"), allowed_roles=PII_AUTHORIZED_ROLES, note="Masked PII: restricted exclusively to control_room (unmasked phone never exposed)."),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at", "source timestamp"), allowed_roles=ALL_OPERATIONAL_ROLES),
        ),
        derived_attributes=(
            AttributeSpec("connection_status", "Service Connection Status", "string", stored=False, derived=True, aliases=("connection status", "pole allocation", "connected"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("supply_status", "Derived Supply Condition", "string", stored=False, derived=True, aliases=("supply status", "power", "power status", "electricity", "outage status"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("meter_number", "Meter Serial Number", "string", stored=False, derived=True, aliases=("meter", "meter number", "meter id", "meter serial"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES, note="Redacted for customer_service."),
            AttributeSpec("phase_type", "Electrical Phase Configuration", "string", stored=False, derived=True, aliases=("phase", "phase type", "1 phase", "3 phase"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES, note="Redacted for customer_service."),
            AttributeSpec("locality", "Locality / Area", "string", stored=False, derived=True, aliases=("locality", "area", "neighborhood"), allowed_roles=ALL_OPERATIONAL_ROLES),
        ),
        unavailable_attributes=(
            AttributeSpec("actual_consumption_kwh", "Live Consumption / Smart Meter kWh Reading / Arrears", "decimal", unit="kWh / kVA / INR", stored=False, available=False, aliases=("consumption", "kwh", "units consumed", "smart meter", "meter reading", "contract demand", "billing dues", "arrears", "bill amount", "instantaneous load"), note="Only static sanctioned_load_kw and consumer_category exist on cis.consumer; smart-meter kWh readings, contract demand kVA, and billing ledgers/arrears are not modeled."),
        ),
        relationships=(
            RelationshipSpec("service_connection", "service_connection", "downstream", "customer_id", ("get_consumer_upstream_hierarchy", "get_consumer_outage_status", "search_consumer_directory"), "Physical meter & pole service drop"),
            RelationshipSpec("upstream_hierarchy", "transformer", "upstream", "pole_id", ("get_consumer_upstream_hierarchy",), "Pole -> Transformer -> Feeder -> Substation chain"),
            RelationshipSpec("complaints", "complaint", "cross_system", "customer_id", ("get_consumer_outage_status", "get_complaint_details"), "CIS customer complaints"),
            RelationshipSpec("outages", "outage", "cross_system", "affected_transformer_id", ("get_consumer_outage_status",), "Upstream transformer/feeder OMS outages"),
        ),
        primary_tools=("get_consumer_outage_status", "get_consumer_upstream_hierarchy", "search_consumer_directory", "get_complaint_details"),
    ),

    "service_connection": EntitySpec(
        entity_type="service_connection",
        display_name="Service Connection & Revenue Meter",
        table_name="cis.service_connection",
        primary_id_col="connection_id",
        display_code_col="meter_number",
        division_col="division_id",
        canonical_regex=r"^CONN-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=r"^MTR-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        canonical_prefix="CONN-VSP-",
        code_prefix="MTR-VSP-",
        pad_length=7,
        code_pad_length=7,
        restricted_for_customer_service=False,
        stored_attributes=(
            AttributeSpec("connection_id", "Connection ID", "string", table_column="connection_id", aliases=("connection id",), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("customer_id", "Consumer ID", "string", table_column="customer_id", aliases=("consumer", "customer", "account"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("pole_id", "Connected LT Pole ID", "string", table_column="pole_id", aliases=("pole", "lt pole"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("connection_status", "Connection Status", "string", table_column="connection_status", aliases=("connection status", "status"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("meter_number", "Meter Serial Number", "string", table_column="meter_number", aliases=("meter", "meter number", "meter serial", "mtr"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("phase_type", "Phase Type", "string", table_column="phase_type", aliases=("phase", "phase type"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at",), allowed_roles=ALL_OPERATIONAL_ROLES),
        ),
        derived_attributes=(),
        unavailable_attributes=(
            AttributeSpec("meter_telemetry", "Live Meter Voltage / Current / kWh Reading", "decimal", stored=False, available=False, aliases=("meter reading", "kwh", "live voltage", "live current", "power factor", "tamper"), note="No live AMI/smart-meter telemetry exists on cis.service_connection."),
        ),
        relationships=(
            RelationshipSpec("consumer", "consumer", "upstream", "customer_id", ("get_consumer_upstream_hierarchy", "search_consumer_directory"), "Consumer account owner"),
            RelationshipSpec("pole", "pole", "upstream", "pole_id", ("get_consumer_upstream_hierarchy", "get_pole_connected_consumers"), "Supplying LT pole"),
        ),
        primary_tools=("search_consumer_directory", "get_consumer_upstream_hierarchy", "get_consumer_outage_status"),
    ),

    "outage": EntitySpec(
        entity_type="outage",
        display_name="OMS Outage Incident",
        table_name="oms.outage",
        primary_id_col="outage_id",
        display_code_col=None,
        division_col="division_id",
        canonical_regex=r"^OUT-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=None,
        canonical_prefix="OUT-VSP-ACT-",
        code_prefix=None,
        pad_length=4,
        code_pad_length=None,
        restricted_for_customer_service=False,  # Aggregate outage breakdown allowed; specific GIS outage asset inspection blocked for CS
        stored_attributes=(
            AttributeSpec("outage_id", "Outage ID", "string", table_column="outage_id", aliases=("outage id", "incident id"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("affected_transformer_id", "Affected Transformer ID", "string", table_column="affected_transformer_id", aliases=("affected transformer", "transformer", "dts"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("affected_feeder_id", "Affected Feeder ID", "string", table_column="affected_feeder_id", aliases=("affected feeder", "feeder"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("status", "OMS Status", "string", table_column="status", aliases=("status", "state", "active", "restored"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("cause_code", "Cause Code", "string", table_column="cause_code", aliases=("cause", "cause code", "reason", "fault"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("outage_start_at", "Outage Start Time", "datetime", table_column="outage_start_at", aliases=("start", "started at", "outage start", "when started", "begin"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("restoration_at", "Actual Restoration Timestamp", "datetime", table_column="restoration_at", aliases=("restoration", "restored at", "restoration time", "eta", "estimated restoration"), allowed_roles=ALL_OPERATIONAL_ROLES, note="Remains NULL while active; ETA is never synthesized."),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at", "source timestamp"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        derived_attributes=(
            AttributeSpec("outage_duration", "Recorded Outage Duration", "duration", stored=False, derived=True, aliases=("duration", "how long"), note="Computable only when restoration_at is non-null."),
            AttributeSpec("linked_work_orders_count", "Linked Work Orders", "integer", stored=False, derived=True, aliases=("work orders", "crews"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("linked_complaints_count", "Linked Complaints", "integer", stored=False, derived=True, aliases=("complaints",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        unavailable_attributes=(
            AttributeSpec("fault_telemetry", "Fault Current / Fault Distance Telemetry", "decimal", stored=False, available=False, aliases=("fault current", "fault amps", "fault distance"), note="Relay fault current and distance-to-fault telemetry are not stored in oms.outage."),
        ),
        relationships=(
            RelationshipSpec("affected_transformer", "transformer", "upstream", "affected_transformer_id", ("get_outage_details", "get_outage_affected_transformers"), "Affected distribution transformer"),
            RelationshipSpec("affected_feeder", "feeder", "upstream", "affected_feeder_id", ("get_outage_details",), "Affected 11kV feeder"),
            RelationshipSpec("work_orders", "work_order", "downstream", "outage_id", ("get_outage_details", "get_work_order_details"), "WFM restoration work orders"),
            RelationshipSpec("complaints", "complaint", "cross_system", "related_outage_id", ("get_outage_details", "get_complaint_details"), "Linked CIS complaints"),
        ),
        primary_tools=("get_outage_details", "get_outage_breakdown", "get_outage_affected_transformers", "count_utility_entities"),
    ),

    "work_order": EntitySpec(
        entity_type="work_order",
        display_name="WFM Field Work Order",
        table_name="wfm.work_order",
        primary_id_col="work_order_id",
        display_code_col=None,
        division_col="division_id",
        canonical_regex=r"^WO-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=None,
        canonical_prefix="WO-VSP-",
        code_prefix=None,
        pad_length=4,
        code_pad_length=None,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("work_order_id", "Work Order ID", "string", table_column="work_order_id", aliases=("id", "work order id", "ticket id"), allowed_roles=("control_room", "field_engineer")),
            AttributeSpec("outage_id", "Linked Outage ID", "string", table_column="outage_id", aliases=("outage", "outage id"), allowed_roles=("control_room", "field_engineer")),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=("control_room", "field_engineer")),
            AttributeSpec("status", "Work Order Status", "string", table_column="status", aliases=("status", "state"), allowed_roles=("control_room", "field_engineer")),
            AttributeSpec("restoration_status", "Crew Restoration Activity", "string", table_column="restoration_status", aliases=("restoration status", "repair status", "repairing"), allowed_roles=("control_room", "field_engineer")),
            AttributeSpec("assigned_crew_id", "Assigned Field Crew ID", "string", table_column="assigned_crew_id", aliases=("crew", "assigned crew", "crew id", "technician"), allowed_roles=("control_room", "field_engineer")),
            AttributeSpec("priority", "Dispatch Priority", "string", table_column="priority", aliases=("priority", "severity", "critical", "urgent"), allowed_roles=("control_room", "field_engineer")),
            AttributeSpec("source_updated_at", "Source Updated At", "datetime", table_column="source_updated_at", aliases=("updated at", "timestamp"), allowed_roles=("control_room", "field_engineer")),
        ),
        derived_attributes=(),
        unavailable_attributes=(
            AttributeSpec("crew_gps", "Live Crew GPS / Phone / Repair Cost", "string", stored=False, available=False, aliases=("crew location", "crew gps", "crew coordinates", "crew phone", "cost"), note="Live crew GPS telemetry, crew personal phone, and material costs are not stored in wfm.work_order."),
        ),
        relationships=(
            RelationshipSpec("outage", "outage", "upstream", "outage_id", ("get_work_order_details", "get_outage_details"), "Parent OMS outage"),
        ),
        primary_tools=("get_work_order_details",),
    ),

    "complaint": EntitySpec(
        entity_type="complaint",
        display_name="CIS Consumer Complaint",
        table_name="cis.complaint",
        primary_id_col="complaint_id",
        display_code_col=None,
        division_col="division_id",
        canonical_regex=r"^CMP-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=None,
        canonical_prefix="CMP-VSP-",
        code_prefix=None,
        pad_length=5,
        code_pad_length=None,
        restricted_for_customer_service=False,
        stored_attributes=(
            AttributeSpec("complaint_id", "Complaint ID", "string", table_column="complaint_id", aliases=("id", "complaint id", "docket id"), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("customer_id", "Consumer ID", "string", table_column="customer_id", aliases=("consumer", "customer", "account"), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("related_outage_id", "Linked Outage ID", "string", table_column="related_outage_id", aliases=("outage", "related outage"), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("category", "Complaint Category", "string", table_column="category", aliases=("category", "type"), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("status", "Complaint Status", "string", table_column="status", aliases=("status", "state"), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("complaint_text", "Complaint Description", "string", table_column="complaint_text", aliases=("text", "description", "summary", "issue"), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("complaint_created_at", "Created Timestamp", "datetime", table_column="complaint_created_at", aliases=("created at", "registered at", "timestamp"), allowed_roles=("control_room", "customer_service", "auditor")),
            AttributeSpec("complaint_updated_at", "Updated Timestamp", "datetime", table_column="complaint_updated_at", aliases=("updated at",), allowed_roles=("control_room", "customer_service", "auditor")),
        ),
        derived_attributes=(),
        unavailable_attributes=(),
        relationships=(
            RelationshipSpec("consumer", "consumer", "upstream", "customer_id", ("get_complaint_details", "get_consumer_outage_status"), "Reporting consumer"),
            RelationshipSpec("related_outage", "outage", "cross_system", "related_outage_id", ("get_complaint_details", "get_outage_details"), "Correlated OMS outage"),
        ),
        primary_tools=("get_complaint_details", "get_consumer_outage_status"),
    ),

    "area_boundary": EntitySpec(
        entity_type="area_boundary",
        display_name="Geographic Locality / Area Boundary",
        table_name="network_gis.area_boundary",
        primary_id_col="area_id",
        display_code_col="area_name",
        division_col="division_id",
        canonical_regex=r"^AREA-[A-Z0-9]+(?:-[A-Z0-9]+)+$",
        display_code_regex=None,
        canonical_prefix="AREA-VSP-",
        code_prefix=None,
        pad_length=0,
        code_pad_length=None,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("area_id", "Area ID", "string", table_column="area_id", aliases=("area id",), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("area_name", "Locality Name", "string", table_column="area_name", aliases=("area", "locality", "name"), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("division_id", "Operational Division", "string", table_column="division_id", aliases=("division",), allowed_roles=ALL_OPERATIONAL_ROLES),
            AttributeSpec("min_latitude", "Bounding Box Min Lat", "decimal", table_column="min_latitude", aliases=("bounds", "bounding box", "extent"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("max_latitude", "Bounding Box Max Lat", "decimal", table_column="max_latitude", aliases=("bounds", "bounding box"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("min_longitude", "Bounding Box Min Lon", "decimal", table_column="min_longitude", aliases=("bounds", "bounding box"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("max_longitude", "Bounding Box Max Lon", "decimal", table_column="max_longitude", aliases=("bounds", "bounding box"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("center_latitude", "Center Latitude", "decimal", table_column="center_latitude", aliases=("center", "coordinates"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
            AttributeSpec("center_longitude", "Center Longitude", "decimal", table_column="center_longitude", aliases=("center", "coordinates"), allowed_roles=TECHNICAL_AND_GOVERNANCE_ROLES),
        ),
        derived_attributes=(),
        unavailable_attributes=(),
        relationships=(
            RelationshipSpec("substations", "substation", "downstream", "area_id", ("search_assets_by_geographic_area",), "Substations within area"),
            RelationshipSpec("transformers", "transformer", "downstream", "area_id", ("search_assets_by_geographic_area",), "Transformers within area"),
        ),
        primary_tools=("search_assets_by_geographic_area", "count_utility_entities"),
    ),

    "audit_log": EntitySpec(
        entity_type="audit_log",
        display_name="Gateway Audit & Tool Execution Trace",
        table_name="audit.gateway_query_audit_log",
        primary_id_col="request_id",
        display_code_col=None,
        division_col="division_scope",
        canonical_regex=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        display_code_regex=None,
        canonical_prefix="",
        code_prefix=None,
        pad_length=0,
        code_pad_length=None,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("request_id", "Audit Request UUID", "uuid", table_column="request_id", aliases=("request id", "uuid"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("user_role", "Caller Profile Role", "string", table_column="user_role", aliases=("role",), allowed_roles=("control_room", "auditor")),
            AttributeSpec("division_scope", "Authorized Division Scope", "string", table_column="division_scope", aliases=("division", "scope"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("resolved_intent", "Resolved Tool Intent", "string", table_column="resolved_intent", aliases=("intent", "tool"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("overall_policy_decision", "Policy Decision", "string", table_column="overall_policy_decision", aliases=("policy", "permit", "deny"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("denial_reason", "Denial Reason", "string", table_column="denial_reason", aliases=("denial reason", "why denied"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("overall_status", "Overall Execution Status", "string", table_column="overall_status", aliases=("status", "failed", "success", "denied"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("total_execution_time_ms", "Execution Time", "integer", unit="ms", table_column="total_execution_time_ms", aliases=("latency", "execution time", "duration ms"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("error_summary", "Error Summary", "string", table_column="error_summary", aliases=("error", "failure reason"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("retrieved_at", "Timestamp", "datetime", table_column="retrieved_at", aliases=("time", "timestamp"), allowed_roles=("control_room", "auditor")),
        ),
        derived_attributes=(),
        unavailable_attributes=(),
        relationships=(
            RelationshipSpec(
                "execution_traces",
                "tool_execution_trace",
                "downstream",
                "request_id",
                ("get_audit_analytics",),
                "Child step-level tool execution traces correlated by request_id",
            ),
        ),
        primary_tools=("get_audit_analytics",),
    ),

    "tool_execution_trace": EntitySpec(
        entity_type="tool_execution_trace",
        display_name="Child Tool Execution Trace",
        table_name="audit.tool_execution_trace",
        primary_id_col="trace_id",
        display_code_col=None,
        division_col=None,
        canonical_regex=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        display_code_regex=None,
        canonical_prefix="",
        code_prefix=None,
        pad_length=0,
        code_pad_length=None,
        restricted_for_customer_service=True,
        stored_attributes=(
            AttributeSpec("trace_id", "Tool Trace UUID", "uuid", table_column="trace_id", aliases=("trace id", "uuid"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("request_id", "Parent Request UUID", "uuid", table_column="request_id", aliases=("request id", "parent request"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("step_index", "Execution Step Index", "integer", table_column="step_index", aliases=("step", "step index"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("tool_name", "Executed Tool Name", "string", table_column="tool_name", aliases=("tool", "tool name"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("tool_parameters", "Validated Tool Parameters", "jsonb", table_column="tool_parameters", aliases=("parameters", "arguments"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("tool_policy_decision", "Tool Policy Decision", "string", table_column="tool_policy_decision", aliases=("tool decision", "policy decision"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("denial_reason", "Tool Denial Reason", "string", table_column="denial_reason", aliases=("denial reason",), allowed_roles=("control_room", "auditor")),
            AttributeSpec("execution_status", "Tool Execution Status", "string", table_column="execution_status", aliases=("execution status", "status"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("records_returned_count", "Records Returned Count", "integer", table_column="records_returned_count", aliases=("records count", "returned count"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("source_record_ids", "Cited Source Record IDs", "jsonb", table_column="source_record_ids", aliases=("source record ids", "evidence ids"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("execution_time_ms", "Tool Latency", "integer", unit="ms", table_column="execution_time_ms", aliases=("tool latency", "execution time"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("error_details", "Error Details", "string", table_column="error_details", aliases=("error details", "failure details"), allowed_roles=("control_room", "auditor")),
            AttributeSpec("executed_at", "Executed Timestamp", "datetime", table_column="executed_at", aliases=("executed at", "timestamp"), allowed_roles=("control_room", "auditor")),
        ),
        derived_attributes=(),
        unavailable_attributes=(),
        relationships=(
            RelationshipSpec(
                "parent_audit_log",
                "audit_log",
                "upstream",
                "request_id",
                ("get_audit_analytics",),
                "Parent gateway query audit record",
            ),
        ),
        primary_tools=("get_audit_analytics",),
    ),
}


CONCEPT_DISTINCTIONS: Tuple[ConceptDistinction, ...] = (
    ConceptDistinction(
        key="transformer_capacity_vs_loading",
        asked_terms=("loading", "load factor", "percentage load", "live load", "actual load"),
        stored_equivalent="capacity_kva (static rated nameplate capacity in kVA)",
        absent_concept="Live transformer loading (%) or instantaneous kW/kVA demand",
        explanation="Transformer 'capacity_kva' is its static rated nameplate limit (e.g., 63 kVA), NOT live percentage loading or instantaneous kW draw (which requires SCADA/AMI telemetry not stored in this Phase 1 database).",
    ),
    ConceptDistinction(
        key="feeder_ampacity_vs_live_current",
        asked_terms=("feeder loading", "loading", "live current", "amps", "amperage", "amperes", "phase current", "power flow", "actual power"),
        stored_equivalent="max_capacity_amps (rated ampacity in A) and operating_voltage_kv (nominal kV), from which theoretical thermal ceiling MVA = sqrt(3) * kV * A / 1000 can be derived",
        absent_concept="Live feeder load, measured amperes, or instantaneous power flow (MW/kW/kVA)",
        explanation="Feeder 'max_capacity_amps' is the maximum continuous current rating (nameplate thermal limit), NOT live measured current flow; live feeder amps/power flow telemetry is unavailable.",
    ),
    ConceptDistinction(
        key="nominal_voltage_vs_measured_voltage",
        asked_terms=("measured voltage", "voltage reading", "live voltage", "actual voltage"),
        stored_equivalent="substation.voltage_kv / feeder.operating_voltage_kv (nominal rated class, e.g., 33 kV / 11 kV)",
        absent_concept="Instantaneous measured bus/terminal voltage readings",
        explanation="The schema records nominal rated voltage classes (33 kV on substations, 11 kV on feeders), NOT live measured voltage telemetry.",
    ),
    ConceptDistinction(
        key="sanctioned_load_vs_contract_demand_vs_kwh",
        asked_terms=("contract demand", "actual consumption", "kwh", "units consumed", "smart meter reading", "live demand"),
        stored_equivalent="cis.consumer.sanctioned_load_kw (contractually sanctioned load limit in kW)",
        absent_concept="Contract demand (kVA), live demand, or energy consumption (kWh)",
        explanation="'sanctioned_load_kw' is the registered sanctioned load limit in kW for the CIS consumer account; smart-meter kWh consumption and billing contract demand (kVA) are not stored.",
    ),
    ConceptDistinction(
        key="phase_type_vs_phase_loading",
        asked_terms=("phase loading", "phase current", "phase imbalance", "r phase", "y phase", "b phase"),
        stored_equivalent="cis.service_connection.phase_type (1_PHASE / 3_PHASE connection configuration)",
        absent_concept="Per-phase live current or phase imbalance telemetry",
        explanation="'phase_type' identifies whether the service connection is wired as 1_PHASE or 3_PHASE; live per-phase currents are not stored.",
    ),
    ConceptDistinction(
        key="status_layers_distinction",
        asked_terms=("connection status", "supply status", "account status", "mapping status"),
        stored_equivalent="cis.consumer.account_status, cis.service_connection.connection_status, oms.outage/network derived supply_status, network_gis.pole.mapping_status",
        absent_concept="",
        explanation="account_status is billing/account standing, connection_status tracks physical service drop/pole allocation, supply_status reflects active upstream outages along the energized path, and pole mapping_status tracks GIS survey completion.",
    ),
    ConceptDistinction(
        key="substation_capacity_vs_power_output",
        asked_terms=("substation power", "power output", "generation", "megawatt", "mw", "real-time power", "live power"),
        stored_equivalent="capacity_mva (rated transformer MVA) and voltage_kv (nominal kV)",
        absent_concept="Live substation power flow, active MW load, or generation telemetry",
        explanation="Substation 'capacity_mva' is static MVA rating; live MW/MVAR power flow and SCADA substation telemetry are unavailable in PostgreSQL.",
    ),
)


_LIVE_TELEMETRY_PATTERNS: Tuple[Tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"\b(?:live\s+(?:load|amps|amperage|current|voltage|power|frequency)|scada|smart\s*meter|meter\s+reading|kwh|units?\s+consumed|earth\s+resistance|oil\s+temp(?:erature)?|winding\s+temp(?:erature)?|tap\s+position|frequency|power\s+factor|phase\s+current|phase\s+loading|crew\s+(?:location|gps|coordinates)|loading\s*%|percentage\s+load|load\s+percentage|actual\s+(?:load|consumption|power|voltage|current)|power\s+flow|reactive\s+power|contract\s+demand|billing\s+(?:arrears|dues|amount)|generation\s+mw)\b", re.IGNORECASE),
        "live_telemetry_or_unmodeled_field",
        "Instantaneous SCADA telemetry, live electrical measurements (amps, kW/MW flow, measured voltage, frequency, earth resistance), smart-meter kWh readings, and billing ledgers are not stored in the Phase 1 PostgreSQL schema.",
    ),
)

_STATIC_VS_TELEMETRY_AMBIGUOUS_POWER = re.compile(
    r"\b(?:what\s+is\s+(?:the\s+)?power\b|how\s+much\s+power\b|power\s+output\b|substation\s+power\b|feeder\s+load(?:ing)?\b|transformer\s+load(?:ing)?\b)\b",
    re.IGNORECASE,
)


def get_entity_spec(entity_type: str) -> Optional[EntitySpec]:
    return DOMAIN_ENTITY_CATALOG.get(str(entity_type or "").strip().lower())


def match_attribute_intent(query: str, entity_type: Optional[str] = None) -> Dict[str, Any]:
    """Identify requested stored attributes, derived attributes, unavailable attributes, and concept notes."""
    q = (query or "").strip()
    q_low = q.lower()
    specs: Sequence[EntitySpec] = (
        [DOMAIN_ENTITY_CATALOG[entity_type]]
        if entity_type and entity_type in DOMAIN_ENTITY_CATALOG
        else list(DOMAIN_ENTITY_CATALOG.values())
    )

    stored_hits: List[str] = []
    derived_hits: List[str] = []
    unavailable_hits: List[Dict[str, str]] = []
    distinctions: List[Dict[str, str]] = []

    for spec in specs:
        for attr in spec.stored_attributes:
            for al in attr.aliases:
                if re.search(rf"\b{re.escape(al.lower())}\b", q_low):
                    if attr.name not in stored_hits:
                        stored_hits.append(attr.name)
                    break
        for attr in spec.derived_attributes:
            for al in attr.aliases:
                if re.search(rf"\b{re.escape(al.lower())}\b", q_low):
                    if attr.name not in derived_hits:
                        derived_hits.append(attr.name)
                    break
        for attr in spec.unavailable_attributes:
            for al in attr.aliases:
                if re.search(rf"\b{re.escape(al.lower())}\b", q_low):
                    if not any(u["attribute"] == attr.name for u in unavailable_hits):
                        unavailable_hits.append(
                            {
                                "entity_type": spec.entity_type,
                                "attribute": attr.name,
                                "label": attr.label,
                                "reason": attr.note or "Not stored in PostgreSQL schema.",
                            }
                        )
                    break

    for rx, attr_key, reason in _LIVE_TELEMETRY_PATTERNS:
        m = rx.search(q_low)
        if m and not unavailable_hits:
            unavailable_hits.append(
                {
                    "entity_type": entity_type or "unknown",
                    "attribute": attr_key,
                    "label": m.group(0),
                    "reason": reason,
                }
            )

    if _STATIC_VS_TELEMETRY_AMBIGUOUS_POWER.search(q_low) and not unavailable_hits:
        unavailable_hits.append(
            {
                "entity_type": entity_type or "unknown",
                "attribute": "live_power_or_loading",
                "label": "live power / loading",
                "reason": "Live MW/kW power flow and percentage loading are unavailable (no live SCADA telemetry), though static rated specifications (voltage_kv / capacity_mva / operating_voltage_kv / max_capacity_amps / capacity_kva) are stored.",
            }
        )

    for dist in CONCEPT_DISTINCTIONS:
        if any(re.search(rf"\b{re.escape(t)}\b", q_low) for t in dist.asked_terms):
            distinctions.append(
                {
                    "key": dist.key,
                    "stored_equivalent": dist.stored_equivalent or "",
                    "absent_concept": dist.absent_concept,
                    "explanation": dist.explanation,
                }
            )

    return {
        "stored_attributes": stored_hits,
        "derived_attributes": derived_hits,
        "unavailable_attributes": unavailable_hits,
        "distinctions": distinctions,
        "asks_unavailable_telemetry": bool(unavailable_hits),
    }


def normalize_identifier_candidate(entity_type: Optional[str], raw_token: str) -> Dict[str, Any]:
    """Apply entity-type-aware identifier normalization without blind cross-entity guessing."""
    raw = (raw_token or "").strip().upper()
    et = str(entity_type or "").strip().lower()
    if not raw:
        return {"entity_type": et or "unknown", "raw": raw, "exact_candidates": [], "suffix_pattern": None}

    candidates: List[str] = [raw]
    suffix_pat: Optional[str] = None
    inferred_type = et or "unknown"

    # Detect explicit prefix hints when entity_type is omitted
    if inferred_type in ("", "unknown"):
        if raw.startswith(("DTS-", "TR-")):
            inferred_type = "transformer"
        elif raw.startswith(("POL-", "P-")):
            inferred_type = "pole"
        elif raw.startswith("FDR-"):
            inferred_type = "feeder"
        elif raw.startswith("SUB-"):
            inferred_type = "substation"
        elif raw.startswith("CONS-"):
            inferred_type = "consumer"
        elif raw.startswith(("CONN-", "MTR-")):
            inferred_type = "service_connection"
        elif raw.startswith("OUT-"):
            inferred_type = "outage"
        elif raw.startswith("WO-"):
            inferred_type = "work_order"
        elif raw.startswith("CMP-"):
            inferred_type = "complaint"
        elif raw.startswith("AREA-"):
            inferred_type = "area_boundary"
        elif re.fullmatch(DOMAIN_ENTITY_CATALOG["audit_log"].canonical_regex, raw, re.IGNORECASE):
            inferred_type = "audit_log"

    if inferred_type == "transformer":
        m_dts = re.fullmatch(r"DTS-(\d{1,4})", raw)
        m_tr = re.fullmatch(r"TR-(\d{1,4})", raw)
        m_num = re.fullmatch(r"(\d{1,4})", raw)
        if m_tr:
            num = m_tr.group(1).zfill(4)
            candidates = [f"TR-{num}", f"DTS-VSP-{num}", raw]
            suffix_pat = f"%-{num}"
        elif m_dts:
            num = m_dts.group(1).zfill(4)
            candidates = [f"DTS-VSP-{num}", f"TR-{num}"]
            suffix_pat = f"%-{num}"
        elif m_num:
            num = m_num.group(1).zfill(4)
            candidates = [f"DTS-VSP-{num}", f"TR-{num}"]
            suffix_pat = f"%-{num}"

    elif inferred_type == "pole":
        m_pol = re.fullmatch(r"POL-(\d{1,6})", raw)
        m_p = re.fullmatch(r"P-(\d{1,6})", raw)
        m_num = re.fullmatch(r"(\d{1,6})", raw)
        if m_p:
            raw_d = m_p.group(1)
            candidates = [f"P-{raw_d.zfill(5)}", f"POL-VSP-{raw_d.zfill(6)}", raw]
            suffix_pat = f"%-{raw_d.zfill(6)}"
        elif m_pol:
            raw_d = m_pol.group(1)
            candidates = [f"POL-VSP-{raw_d.zfill(6)}", f"P-{raw_d.zfill(5)}", raw]
            suffix_pat = f"%-{raw_d.zfill(6)}"
        elif m_num:
            raw_d = m_num.group(1)
            candidates = [f"POL-VSP-{raw_d.zfill(6)}", f"P-{raw_d.zfill(5)}"]
            suffix_pat = f"%-{raw_d.zfill(6)}"

    elif inferred_type == "feeder":
        m_f = re.fullmatch(r"(?:FDR-)?(\d{1,3})", raw)
        if m_f:
            num = m_f.group(1).zfill(3)
            candidates = [f"FDR-VSP-{num}"]
            suffix_pat = f"%-{num}"

    elif inferred_type == "substation":
        m_s = re.fullmatch(r"(?:SUB-)?(\d{1,3})", raw)
        if m_s:
            num = m_s.group(1).zfill(3)
            candidates = [f"SUB-VSP-{num}"]
            suffix_pat = f"%-{num}"

    elif inferred_type == "consumer":
        m_c = re.fullmatch(r"(?:CONS-)?(\d{1,7})", raw)
        if m_c:
            digits = m_c.group(1)
            candidates = [f"CONS-VSP-{digits.zfill(7)}"]
            suffix_pat = f"%{digits}"

    elif inferred_type == "service_connection":
        m_conn = re.fullmatch(r"(?:CONN-)?(\d{1,7})", raw)
        m_mtr = re.fullmatch(r"MTR-(\d{1,7})", raw)
        if m_mtr:
            num = m_mtr.group(1).zfill(7)
            candidates = [f"MTR-VSP-{num}", f"CONN-VSP-{num}"]
        elif m_conn:
            num = m_conn.group(1).zfill(7)
            candidates = [f"CONN-VSP-{num}", f"MTR-VSP-{num}"]

    elif inferred_type == "outage":
        m_o = re.fullmatch(r"(?:OUT-)?(\d{1,4})", raw)
        if m_o:
            num = m_o.group(1).zfill(4)
            candidates = [f"OUT-VSP-ACT-{num}", f"OUT-VSP-RES-{num}"]
            suffix_pat = f"%-{num}"

    elif inferred_type == "work_order":
        m_w = re.fullmatch(r"(?:WO-)?(\d{1,4})", raw)
        if m_w:
            num = m_w.group(1).zfill(4)
            candidates = [f"WO-VSP-{num}"]
            suffix_pat = f"%-{num}"

    elif inferred_type == "complaint":
        m_cmp = re.fullmatch(r"(?:CMP-)?(\d{1,5})", raw)
        if m_cmp:
            num = m_cmp.group(1).zfill(5)
            candidates = [f"CMP-VSP-{num}"]
            suffix_pat = f"%-{num}"

    deduped = list(dict.fromkeys(c for c in candidates if c))
    return {
        "entity_type": inferred_type,
        "raw": raw,
        "exact_candidates": deduped,
        "suffix_pattern": suffix_pat,
    }


def build_domain_catalog_summary() -> Dict[str, Any]:
    """Serializable view of the domain catalog for documentation, tests, and system prompts."""
    return {
        etype: {
            "table_name": spec.table_name,
            "primary_id_col": spec.primary_id_col,
            "display_code_col": spec.display_code_col,
            "stored_attributes": [a.name for a in spec.stored_attributes],
            "derived_attributes": [a.name for a in spec.derived_attributes],
            "unavailable_attributes": [a.name for a in spec.unavailable_attributes],
            "relationships": [
                {"name": r.name, "target_entity": r.target_entity, "direction": r.direction}
                for r in spec.relationships
            ],
            "primary_tools": list(spec.primary_tools),
            "restricted_for_customer_service": spec.restricted_for_customer_service,
        }
        for etype, spec in DOMAIN_ENTITY_CATALOG.items()
    }
