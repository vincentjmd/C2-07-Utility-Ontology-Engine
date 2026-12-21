"""Pydantic Schemas for GIS Spatial Filtering and GeoJSON Serialization.

Enforces:
1. Strict schema validation with extra="forbid".
2. GeoJSON specification compliance (RFC 7946):
   - Coordinate order: [longitude, latitude].
   - Point geometry for assets.
   - Polygon geometry for area boundary bounding boxes.
3. Coordinate boundary validation:
   - Latitude: [-90.0, 90.0]
   - Longitude: [-180.0, 180.0]
   - min_bounds <= max_bounds
   - Finite numeric values.
4. Minimal asset properties with STRICT zero-PII guarantee (no consumer details).
"""

import math
import re
from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# -----------------------------------------------------------------------------
# Coordinate Validation Helper
# -----------------------------------------------------------------------------

def validate_bounding_box(
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
) -> None:
    """Validate bounding box coordinate constraints.
    
    Raises:
        ValueError: If any coordinate is non-finite, out of range, or min > max.
    """
    for val, name in [
        (min_lat, "min_latitude"),
        (max_lat, "max_latitude"),
        (min_lon, "min_longitude"),
        (max_lon, "max_longitude"),
    ]:
        if not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(f"Coordinate '{name}' must be a finite numeric value, got: {val}")

    if not (-90.0 <= min_lat <= 90.0):
        raise ValueError(f"min_latitude ({min_lat}) must be between -90.0 and 90.0")
    if not (-90.0 <= max_lat <= 90.0):
        raise ValueError(f"max_latitude ({max_lat}) must be between -90.0 and 90.0")
    if not (-180.0 <= min_lon <= 180.0):
        raise ValueError(f"min_longitude ({min_lon}) must be between -180.0 and 180.0")
    if not (-180.0 <= max_lon <= 180.0):
        raise ValueError(f"max_longitude ({max_lon}) must be between -180.0 and 180.0")

    if min_lat > max_lat:
        raise ValueError(f"Invalid latitude bounds: min_latitude ({min_lat}) cannot exceed max_latitude ({max_lat})")
    if min_lon > max_lon:
        raise ValueError(f"Invalid longitude bounds: min_longitude ({min_lon}) cannot exceed max_longitude ({max_lon})")


# -----------------------------------------------------------------------------
# Tool Parameter Schemas (Strict extra="forbid")
# -----------------------------------------------------------------------------

class SearchAssetsByGeographicAreaParams(BaseModel):
    """Input parameters for search_assets_by_geographic_area tool."""
    model_config = ConfigDict(extra="forbid")

    area_name: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Name of locality or circle-wide area (e.g. 'Siripuram', 'Visakhapatnam')",
    )
    asset_type: Optional[Literal["substation", "transformer", "pole", "all"]] = Field(
        default="all",
        description="Type of assets to retrieve: 'substation', 'transformer', 'pole', or 'all' (default: 'all')",
    )
    status_filter: Optional[str] = Field(
        default=None,
        description="Optional status filter (e.g. 'ACTIVE', 'IN_SERVICE')",
    )
    min_capacity_kva: Optional[float] = Field(
        default=None,
        description="Optional lower bound on distribution transformer capacity_kva.",
    )
    max_capacity_kva: Optional[float] = Field(
        default=None,
        description="Optional upper bound on distribution transformer capacity_kva.",
    )
    min_inclusive: bool = Field(
        default=True,
        description="Whether min_capacity_kva lower bound is inclusive (>=) vs exclusive (>).",
    )
    max_inclusive: bool = Field(
        default=True,
        description="Whether max_capacity_kva upper bound is inclusive (<=) vs exclusive (<).",
    )

    @field_validator("area_name")
    @classmethod
    def validate_area_name_not_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("area_name cannot be empty or whitespace")
        return s


class GetPolesByTransformerParams(BaseModel):
    """Input parameters for get_poles_by_transformer tool."""
    model_config = ConfigDict(extra="forbid")

    transformer_id: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Unique Distribution Transformer identifier (e.g. 'DTS-VSP-001-01-010', 'DTS-VSP-0001', or 'TR-0001')",
    )

    @field_validator("transformer_id")
    @classmethod
    def validate_canonical_transformer_id(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("transformer_id cannot be empty or whitespace")
        if not re.match(r"^DTS-[A-Z0-9]+(?:-[A-Z0-9]+)+$", s, re.IGNORECASE):
            raise ValueError(
                f"Invalid transformer_id format: '{s}'. Expected canonical format 'DTS-<REGION>-<NUMBER>' "
                f"or 'DTS-<REGION>-<FEEDER>-<SECTION>-<NUMBER>' (e.g. 'DTS-VSP-001-01-010' or 'DTS-VSP-0001')."
            )
        return s.upper()


class BoundingBoxSearchParams(BaseModel):
    """Direct bounding box search query parameters."""
    model_config = ConfigDict(extra="forbid")

    min_latitude: float = Field(..., ge=-90.0, le=90.0, description="South bounding latitude")
    max_latitude: float = Field(..., ge=-90.0, le=90.0, description="North bounding latitude")
    min_longitude: float = Field(..., ge=-180.0, le=180.0, description="West bounding longitude")
    max_longitude: float = Field(..., ge=-180.0, le=180.0, description="East bounding longitude")
    asset_type: Optional[Literal["substation", "transformer", "all"]] = Field(
        default="all",
        description="Type of assets to filter",
    )
    limit: Optional[int] = Field(
        default=500,
        ge=1,
        le=2000,
        description="Maximum records to return",
    )

    @model_validator(mode="after")
    def validate_bounds(self) -> "BoundingBoxSearchParams":
        validate_bounding_box(
            self.min_latitude,
            self.max_latitude,
            self.min_longitude,
            self.max_longitude,
        )
        return self


# -----------------------------------------------------------------------------
# GeoJSON RFC 7946 Specification Models
# -----------------------------------------------------------------------------

class PointGeometry(BaseModel):
    """GeoJSON Point Geometry: coordinates in [longitude, latitude] order."""
    model_config = ConfigDict(extra="forbid")
    type: Literal["Point"] = "Point"
    coordinates: List[float] = Field(
        ...,
        min_length=2,
        max_length=2,
        description="[longitude, latitude] coordinates in decimal degrees",
    )

    @field_validator("coordinates")
    @classmethod
    def validate_point_coords(cls, v: List[float]) -> List[float]:
        lon, lat = v[0], v[1]
        if not math.isfinite(lon) or not (-180.0 <= lon <= 180.0):
            raise ValueError(f"Longitude must be a finite float between -180.0 and 180.0, got: {lon}")
        if not math.isfinite(lat) or not (-90.0 <= lat <= 90.0):
            raise ValueError(f"Latitude must be a finite float between -90.0 and 90.0, got: {lat}")
        return v


class PolygonGeometry(BaseModel):
    """GeoJSON Polygon Geometry: exterior ring of [longitude, latitude] coordinates."""
    model_config = ConfigDict(extra="forbid")
    type: Literal["Polygon"] = "Polygon"
    coordinates: List[List[List[float]]] = Field(
        ...,
        description="Array of linear ring coordinate arrays, with [longitude, latitude] points",
    )

    @field_validator("coordinates")
    @classmethod
    def validate_polygon_coords(cls, rings: List[List[List[float]]]) -> List[List[List[float]]]:
        if not rings:
            raise ValueError("Polygon must have at least one linear ring")
        for ring in rings:
            if len(ring) < 4:
                raise ValueError("A linear ring must have at least 4 positions")
            if ring[0] != ring[-1]:
                raise ValueError("A linear ring must be closed (first and last coordinate identical)")
            for pt in ring:
                if len(pt) < 2:
                    raise ValueError("Each point must have at least 2 coordinates [lon, lat]")
                lon, lat = pt[0], pt[1]
                if not math.isfinite(lon) or not (-180.0 <= lon <= 180.0):
                    raise ValueError(f"Polygon longitude out of range: {lon}")
                if not math.isfinite(lat) or not (-90.0 <= lat <= 90.0):
                    raise ValueError(f"Polygon latitude out of range: {lat}")
        return rings


class GeoJSONFeature(BaseModel):
    """GeoJSON Feature object."""
    model_config = ConfigDict(extra="forbid")
    type: Literal["Feature"] = "Feature"
    id: str = Field(..., description="Unique feature identifier")
    geometry: Union[PointGeometry, PolygonGeometry] = Field(..., description="Feature geometry")
    properties: Dict[str, Any] = Field(default_factory=dict, description="Feature properties (strictly zero PII)")


class GeoJSONFeatureCollection(BaseModel):
    """GeoJSON FeatureCollection object."""
    model_config = ConfigDict(extra="forbid")
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: List[GeoJSONFeature] = Field(default_factory=list, description="Array of GeoJSON Features")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Metadata such as area, bounds, result count")


# -----------------------------------------------------------------------------
# Minimal Asset Properties (Strictly Zero Consumer PII)
# -----------------------------------------------------------------------------

class SubstationProperties(BaseModel):
    """Minimal substation properties for map display."""
    model_config = ConfigDict(extra="forbid")
    asset_id: str
    asset_type: Literal["substation"] = "substation"
    substation_name: str
    division_id: str
    area_id: str
    status: str
    voltage_kv: float
    capacity_mva: float
    source_updated_at: str


class TransformerProperties(BaseModel):
    """Minimal distribution transformer properties for map display."""
    model_config = ConfigDict(extra="forbid")
    asset_id: str
    asset_type: Literal["transformer"] = "transformer"
    transformer_code: str
    division_id: str
    feeder_id: str
    area_id: str
    status: str
    capacity_kva: float
    source_updated_at: str
    active_outage_count: int = 0
    restored_outage_count: int = 0
    conflict_count: int = 0
    outage_status: Optional[str] = None
    latest_outage_id: Optional[str] = None


class PoleProperties(BaseModel):
    """Minimal pole properties for map drilldown display."""
    model_config = ConfigDict(extra="forbid")
    asset_id: str
    asset_type: Literal["pole"] = "pole"
    pole_code: str
    division_id: str
    transformer_id: Optional[str] = None
    pole_type: str
    status: str
    mapping_status: str
    source_updated_at: str


class AreaBoundaryProperties(BaseModel):
    """Area boundary polygon properties."""
    model_config = ConfigDict(extra="forbid")
    area_id: str
    area_name: str
    division_id: str
    asset_type: Literal["area_boundary"] = "area_boundary"
    center_latitude: float
    center_longitude: float
    source_updated_at: str
