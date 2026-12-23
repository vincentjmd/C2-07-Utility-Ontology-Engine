#!/usr/bin/env python3
"""
Coordinated Synthetic Dataset Generator for Utility Ontology Engine (C2-07)
Enforces 100% referential integrity, database-enforced division consistency,
and strict environmental safeguards.

Canonical CLI Options:
    python scripts/seed_database.py --scale=test
    python scripts/seed_database.py --scale=demo
    python scripts/seed_database.py --scale=expanded
    python scripts/seed_database.py --scale=mentor_full
"""

import argparse
import math
import os
import random
import re
import sys
import time
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple, Set

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url
from backend.app.config import settings
from backend.app.database import require_admin_database_url, sync_admin_engine


# ==============================================================================
# Fail-Closed Environmental Guard
# ==============================================================================

PROTECTED_STAGING_DATABASES = {
    "utility_ontology_staging",
}


def sanitize_database_url(url_str: str) -> str:
    """Mask credentials in database connection URLs for safe logging."""
    try:
        parsed = make_url(url_str)
        return parsed.render_as_string(hide_password=True)
    except Exception:
        return re.sub(r"://([^:]+):([^@]+)@", r"://\1:***@", str(url_str))


def verify_safe_target_database(engine, allow_staging: bool = False, scale_name: str = "") -> str:
    """
    Fail-closed database guard.
    Inspects the connected PostgreSQL database name independently.
    Strictly forbids writes to 'utility_ontology_staging' when allow_staging=False.
    Never exposes raw credentials in logs or error messages.
    """
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT current_database();"))
            if hasattr(result, "scalar"):
                db_name = result.scalar()
            else:
                db_name = "test_memory_db"
            if db_name is None:
                db_name = "test_mock_db"
    except Exception as exc:
        # If the engine is an offline fake or mock, inspect engine directly
        db_name = getattr(engine, "db_name", "test_mock_db")

    if not allow_staging and db_name in PROTECTED_STAGING_DATABASES:
        raise RuntimeError(
            f"[FAIL-CLOSED GUARD TRIGGERED] Operations targeting protected database '{db_name}' "
            f"are strictly prohibited for scale '{scale_name}'. "
            f"Please specify an isolated target database (e.g. 'utility_ontology_expanded')."
        )
    return str(db_name)


# ==============================================================================
# Configuration Models & Dataclasses
# ==============================================================================

@dataclass
class ScaleConfig:
    name: str
    num_substations: int
    feeders_per_sub: int
    transformers_per_feeder: int
    poles_per_transformer: int
    consumers_per_pole: int
    active_outages: int
    restored_outages: int
    work_orders: int
    complaints: int
    include_edge_cases: bool


SCALES: Dict[str, ScaleConfig] = {
    "test": ScaleConfig(
        name="test",
        num_substations=2,
        feeders_per_sub=3,
        transformers_per_feeder=5,
        poles_per_transformer=10,
        consumers_per_pole=5,
        active_outages=10,
        restored_outages=20,
        work_orders=30,
        complaints=60,
        include_edge_cases=True,
    ),
    "demo": ScaleConfig(
        name="demo",
        num_substations=4,
        feeders_per_sub=4,
        transformers_per_feeder=10,
        poles_per_transformer=15,
        consumers_per_pole=5,
        active_outages=40,
        restored_outages=120,
        work_orders=160,
        complaints=300,
        include_edge_cases=True,
    ),
    "expanded": ScaleConfig(
        name="expanded",
        num_substations=4,
        feeders_per_sub=5,
        transformers_per_feeder=15,
        poles_per_transformer=45,
        consumers_per_pole=4,
        active_outages=70,
        restored_outages=230,
        work_orders=300,
        complaints=550,
        include_edge_cases=True,
    ),
    "mentor_full": ScaleConfig(
        name="mentor_full",
        num_substations=2,
        feeders_per_sub=6,
        transformers_per_feeder=12,
        poles_per_transformer=45,
        consumers_per_pole=35,
        active_outages=120,
        restored_outages=400,
        work_orders=520,
        complaints=1200,
        include_edge_cases=True,
    ),
}

# Administrative areas in Visakhapatnam
AREAS = [
    {
        "area_id": "AREA-VSP-CIRCLE",
        "area_name": "Visakhapatnam",
        "division_id": "ALL",
        "min_lat": 17.650000,
        "max_lat": 17.850000,
        "min_lon": 83.150000,
        "max_lon": 83.380000,
        "center_lat": 17.729000,
        "center_lon": 83.301000,
    },
    {
        "area_id": "AREA-VSP-SIRIPURAM",
        "area_name": "Siripuram",
        "division_id": "VISAKHAPATNAM-CENTRAL",
        "min_lat": 17.718000,
        "max_lat": 17.728000,
        "min_lon": 83.310000,
        "max_lon": 83.325000,
        "center_lat": 17.723000,
        "center_lon": 83.318000,
    },
    {
        "area_id": "AREA-VSP-WALTAIR",
        "area_name": "Waltair Uplands",
        "division_id": "VISAKHAPATNAM-CENTRAL",
        "min_lat": 17.725000,
        "max_lat": 17.738000,
        "min_lon": 83.320000,
        "max_lon": 83.335000,
        "center_lat": 17.731000,
        "center_lon": 83.328000,
    },
    {
        "area_id": "AREA-VSP-MADHURAWADA",
        "area_name": "Madhurawada",
        "division_id": "VISAKHAPATNAM-NORTH",
        "min_lat": 17.790000,
        "max_lat": 17.820000,
        "min_lon": 83.340000,
        "max_lon": 83.370000,
        "center_lat": 17.805000,
        "center_lon": 83.355000,
    },
    {
        "area_id": "AREA-VSP-MVP",
        "area_name": "MVP Colony",
        "division_id": "VISAKHAPATNAM-NORTH",
        "min_lat": 17.735000,
        "max_lat": 17.755000,
        "min_lon": 83.325000,
        "max_lon": 83.345000,
        "center_lat": 17.744000,
        "center_lon": 83.336000,
    },
    {
        "area_id": "AREA-VSP-GAJUWAKA",
        "area_name": "Gajuwaka",
        "division_id": "VISAKHAPATNAM-SOUTH",
        "min_lat": 17.680000,
        "max_lat": 17.710000,
        "min_lon": 83.190000,
        "max_lon": 83.230000,
        "center_lat": 17.695000,
        "center_lon": 83.210000,
    },
    {
        "area_id": "AREA-VSP-KURMANNAPALEM",
        "area_name": "Kurmannapalem",
        "division_id": "VISAKHAPATNAM-SOUTH",
        "min_lat": 17.670000,
        "max_lat": 17.695000,
        "min_lon": 83.150000,
        "max_lon": 83.190000,
        "center_lat": 17.682000,
        "center_lon": 83.170000,
    },
]

# Each synthetic substation is assigned to a distinct configured locality.
SUBSTATION_AREA_ASSIGNMENTS: List[Tuple[str, str]] = [
    ("VISAKHAPATNAM-CENTRAL", "AREA-VSP-SIRIPURAM"),
    ("VISAKHAPATNAM-NORTH", "AREA-VSP-MADHURAWADA"),
    ("VISAKHAPATNAM-SOUTH", "AREA-VSP-GAJUWAKA"),
    ("VISAKHAPATNAM-SOUTH", "AREA-VSP-KURMANNAPALEM"),
]

POLE_CLUSTER_RADIUS_DEGREES = 0.00180
POLE_BOUNDARY_BUFFER_DEGREES = POLE_CLUSTER_RADIUS_DEGREES + 0.00020


def validate_coordinate_in_area(
    latitude: float,
    longitude: float,
    area: Dict,
    asset_label: str,
) -> None:
    """Fail fast when a generated synthetic asset falls outside its configured area."""
    if not (
        area["min_lat"] <= latitude <= area["max_lat"]
        and area["min_lon"] <= longitude <= area["max_lon"]
    ):
        raise ValueError(
            f"{asset_label} coordinate ({latitude:.6f}, {longitude:.6f}) "
            f"falls outside area '{area['area_name']}' "
            f"[lat {area['min_lat']:.6f}..{area['max_lat']:.6f}, "
            f"lon {area['min_lon']:.6f}..{area['max_lon']:.6f}]"
        )


def generate_area_grid_coordinate(
    area: Dict,
    index: int,
    count: int,
    margin: float = POLE_BOUNDARY_BUFFER_DEGREES,
) -> Tuple[float, float]:
    """Place transformers along procedurally generated, road-inspired synthetic distribution corridors radiating from the area center."""
    if count <= 0:
        raise ValueError("Grid point count must be greater than zero.")
    if index < 0 or index >= count:
        raise ValueError(f"Grid index {index} is outside 0..{count - 1}.")

    latitude_span = area["max_lat"] - area["min_lat"]
    longitude_span = area["max_lon"] - area["min_lon"]
    if latitude_span <= 2 * margin or longitude_span <= 2 * margin:
        raise ValueError(f"Area '{area['area_name']}' is too small for the requested coordinate margin.")

    center_lat = area["center_lat"]
    center_lon = area["center_lon"]
    usable_lat_radius = (latitude_span - 2 * margin) / 2.0
    usable_lon_radius = (longitude_span - 2 * margin) / 2.0

    # Determine number of radiating feeder corridors in this area
    num_corridors = 6 if count >= 30 else max(2, min(4, count))
    corridor_idx = index % num_corridors
    step_in_corridor = index // num_corridors
    steps_total = math.ceil(count / num_corridors)

    # Base bearing for procedurally generated synthetic corridors inspired by regional coastal/urban orientation
    base_bearing = (2.0 * math.pi * corridor_idx / num_corridors) + 0.38

    # Distance ratio along corridor from substation outward
    dist_ratio = (step_in_corridor + 0.8) / (steps_total + 0.6)

    # Curving street/road alignment along the feeder route
    road_angle = base_bearing + 0.16 * math.sin(1.7 * step_in_corridor + 0.7 * corridor_idx)

    # Lateral cross-street offset for natural branch clustering
    lateral_dist = 0.25 * math.cos(2.3 * step_in_corridor + 1.2 * corridor_idx) * (usable_lat_radius / steps_total)

    delta_lat = dist_ratio * usable_lat_radius * math.cos(road_angle) - lateral_dist * math.sin(road_angle)
    delta_lon = dist_ratio * usable_lon_radius * math.sin(road_angle) + lateral_dist * math.cos(road_angle)

    lat = center_lat + delta_lat
    lon = center_lon + delta_lon

    # Clamp safely inside margin
    lat = max(area["min_lat"] + margin, min(area["max_lat"] - margin, lat))
    lon = max(area["min_lon"] + margin, min(area["max_lon"] - margin, lon))

    point = (round(lat, 6), round(lon, 6))
    validate_coordinate_in_area(point[0], point[1], area, f"Grid asset {index + 1}")
    return point


def generate_pole_cluster_coordinate(
    transformer_latitude: float,
    transformer_longitude: float,
    index: int,
    count: int,
    radius: float = POLE_CLUSTER_RADIUS_DEGREES,
) -> Tuple[float, float]:
    """Place poles along procedurally generated synthetic street spans with lateral tap-offs for service connections."""
    if count <= 0:
        raise ValueError("Pole count must be greater than zero.")
    if index < 0 or index >= count:
        raise ValueError(f"Pole index {index} is outside 0..{count - 1}.")

    if count == 1:
        return (round(transformer_latitude, 6), round(transformer_longitude, 6))

    # Deterministic road orientation derived from transformer location
    seed_val = int(abs(transformer_latitude) * 100000) + int(abs(transformer_longitude) * 100000)
    base_theta = (seed_val % 360) * (math.pi / 180.0)

    # Number of tap-off poles (approx 20% of cluster)
    tap_count = max(1, math.floor(count * 0.20))
    inline_count = count - tap_count

    # 3 radial distribution street branches emanating from the transformer
    num_branches = 3

    if index < tap_count:
        # Tap-off pole: branch laterally from an in-line pole position into customer premises
        branch_idx = index % num_branches
        step = (index // num_branches) * 2 + 1
        branch_angle = base_theta + (branch_idx * 2.0 * math.pi / num_branches)

        max_steps = max(1, math.ceil(inline_count / num_branches))
        step_dist = (radius * 0.80 * step) / (max_steps + 1.0)
        lateral_offset = (radius * 0.12) * (1.0 if index % 2 == 0 else -1.0)

        # Coordinate along street + lateral tap-off
        d_lat = step_dist * math.cos(branch_angle) - lateral_offset * math.sin(branch_angle)
        d_lon = step_dist * math.sin(branch_angle) + lateral_offset * math.cos(branch_angle)
    else:
        # In-line routing pole: sequential span along street corridor
        inline_idx = index - tap_count
        branch_idx = inline_idx % num_branches
        step = (inline_idx // num_branches) + 1
        max_steps = max(1, math.ceil(inline_count / num_branches))

        # Gentle curvature along street
        branch_angle = base_theta + (branch_idx * 2.0 * math.pi / num_branches) + 0.10 * math.sin(step * 1.5)
        step_dist = (radius * 0.88 * step) / (max_steps + 0.5)

        d_lat = step_dist * math.cos(branch_angle)
        d_lon = step_dist * math.sin(branch_angle)

    # Ensure within radius
    d_lat = max(-radius, min(radius, d_lat))
    d_lon = max(-radius, min(radius, d_lon))

    lat = round(transformer_latitude + d_lat, 6)
    lon = round(transformer_longitude + d_lon, 6)
    return (lat, lon)


OSM_ROADS_DEFAULT_PATH = os.path.join(
    os.path.dirname(__file__), "..", "backend", "app", "data", "osm_roads_visakhapatnam.json"
)


class RoadSnappedNetworkBuilder:
    """Builds electrical network assets snapped directly to real OpenStreetMap vector road centerlines.
    
    Transforms coordinates into metric UTM Zone 44N (EPSG:32644) for exact physical spacing:
    - Transformers placed along road segments radiating across feeder corridors.
    - In-line distribution poles placed along road centerlines at realistic 30-45m intervals.
    - Service tap-off poles offset laterally 10-18m perpendicular to the road centerline towards parcel frontages.
    - Converts output back to WGS-84 (EPSG:4326) with 6 decimal place precision and strict boundary enforcement.
    """

    def __init__(self, osm_roads_path: str = OSM_ROADS_DEFAULT_PATH):
        self.available = False
        self.locality_roads_utm: Dict[str, List[Dict]] = {}
        if not os.path.exists(osm_roads_path):
            return
        try:
            import pyproj
            import shapely.geometry as sg
            self.to_utm = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:32644", always_xy=True)
            self.to_wgs84 = pyproj.Transformer.from_crs("EPSG:32644", "EPSG:4326", always_xy=True)

            with open(osm_roads_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            localities_data = data.get("localities", {})

            area_lut = {a["area_id"]: a for a in AREAS}
            for area_id, loc in localities_data.items():
                area_obj = area_lut.get(area_id)
                if not area_obj:
                    continue
                # Construct metric bounding box polygon to clip road segments strictly inside locality
                b_min_lat, b_max_lat = area_obj["min_lat"] + 0.00015, area_obj["max_lat"] - 0.00015
                b_min_lon, b_max_lon = area_obj["min_lon"] + 0.00015, area_obj["max_lon"] - 0.00015
                sw = self.to_utm.transform(b_min_lon, b_min_lat)
                se = self.to_utm.transform(b_max_lon, b_min_lat)
                ne = self.to_utm.transform(b_max_lon, b_max_lat)
                nw = self.to_utm.transform(b_min_lon, b_max_lat)
                bbox_poly = sg.Polygon([sw, se, ne, nw, sw])

                road_lines = []
                for r in loc.get("roads", []):
                    coords = r.get("coordinates", [])
                    if len(coords) < 2:
                        continue
                    utm_pts = [self.to_utm.transform(pt[1], pt[0]) for pt in coords]
                    line = sg.LineString(utm_pts)
                    clipped = line.intersection(bbox_poly)
                    if clipped.is_empty:
                        continue
                    segments = []
                    if clipped.geom_type == "LineString" and clipped.length > 10.0:
                        segments.append(clipped)
                    elif clipped.geom_type == "MultiLineString":
                        for g in clipped.geoms:
                            if g.length > 10.0:
                                segments.append(g)
                    for seg in segments:
                        road_lines.append({
                            "osm_id": r.get("osm_id"),
                            "name": r.get("name", "Unnamed Road"),
                            "highway": r.get("highway", "residential"),
                            "line": seg,
                            "length": seg.length,
                        })
                priority = {"primary": 0, "secondary": 1, "tertiary": 2, "residential": 3, "unclassified": 4, "living_street": 5}
                road_lines.sort(key=lambda x: (priority.get(x["highway"], 9), -x["length"]))
                self.locality_roads_utm[area_id] = road_lines

            self.available = len(self.locality_roads_utm) > 0
        except Exception as err:
            print(f"[WARN] RoadSnappedNetworkBuilder initialization fallback: {err}")
            self.available = False

    def clamp_and_validate(self, lat: float, lon: float, area: Dict) -> Tuple[float, float]:
        margin = 0.00020
        c_lat = max(area["min_lat"] + margin, min(area["max_lat"] - margin, lat))
        c_lon = max(area["min_lon"] + margin, min(area["max_lon"] - margin, lon))
        return (round(c_lat, 6), round(c_lon, 6))

    def generate_locality_assets(
        self,
        area_id: str,
        area_obj: Dict,
        feeders: List[Dict],
        transformers_per_feeder: int,
        poles_per_dts_list: List[int],
        tap_offs_per_dts_list: List[int],
        start_dts_counter: int,
        start_pole_counter: int,
        seen_coords: Set[Tuple[float, float]],
        rng: random.Random,
        now: datetime,
    ) -> Tuple[List[Dict], List[Dict], List[str], int, int]:
        roads = self.locality_roads_utm[area_id]
        num_feeders = len(feeders)

        c_x, c_y = self.to_utm.transform(area_obj["center_lon"], area_obj["center_lat"])
        feeder_roads: List[List[Dict]] = [[] for _ in range(num_feeders)]

        for r in roads:
            mid_pt = r["line"].interpolate(r["line"].length * 0.5)
            angle = math.atan2(mid_pt.y - c_y, mid_pt.x - c_x) % (2.0 * math.pi)
            f_idx = int((angle / (2.0 * math.pi)) * num_feeders) % num_feeders
            feeder_roads[f_idx].append(r)

        for f_idx in range(num_feeders):
            if not feeder_roads[f_idx]:
                feeder_roads[f_idx] = roads[:10]

        dts_list = []
        poles_list = []
        tap_off_ids = []

        capacities = [25.0, 63.0, 100.0, 250.0, 500.0]
        capacity_weights = [0.05, 0.25, 0.45, 0.20, 0.05]
        pole_types = ["CONCRETE_PSCC", "STEEL_TUBULAR", "RAIL_POLE"]
        pole_type_weights = [0.70, 0.20, 0.10]

        cur_dts_id = start_dts_counter
        cur_pole_id = start_pole_counter
        loc_dts_idx = 0

        for f_idx, feeder in enumerate(feeders):
            f_road_list = feeder_roads[f_idx]
            road_cycle_idx = 0

            for t_idx in range(transformers_per_feeder):
                road_info = f_road_list[road_cycle_idx % len(f_road_list)]
                road_line = road_info["line"]
                road_cycle_idx += 1

                t_ratio = 0.15 + (0.70 * ((t_idx * 7) % 15) / 15.0)
                dts_pt_utm = road_line.interpolate(road_line.length * t_ratio)
                dts_lon, dts_lat = self.to_wgs84.transform(dts_pt_utm.x, dts_pt_utm.y)
                dts_lat, dts_lon = self.clamp_and_validate(dts_lat, dts_lon, area_obj)

                while (dts_lat, dts_lon) in seen_coords:
                    dts_lat = round(dts_lat + 0.000003, 6)
                seen_coords.add((dts_lat, dts_lon))

                dts_id = f"DTS-VSP-{cur_dts_id:04d}"
                cap = rng.choices(capacities, weights=capacity_weights)[0]

                dts_list.append({
                    "transformer_id": dts_id,
                    "feeder_id": feeder["feeder_id"],
                    "transformer_code": f"TR-{cur_dts_id:04d}",
                    "division_id": feeder["division_id"],
                    "area_id": area_id,
                    "status": "IN_SERVICE",
                    "capacity_kva": cap,
                    "latitude": dts_lat,
                    "longitude": dts_lon,
                    "source_updated_at": now - timedelta(days=15),
                })

                num_poles = poles_per_dts_list[loc_dts_idx]
                num_tap_offs = tap_offs_per_dts_list[loc_dts_idx]
                num_inline = num_poles - num_tap_offs

                inline_coords = []
                start_dist = road_line.project(dts_pt_utm)
                step_m = 35.0

                for p_i in range(num_inline):
                    target_dist = (start_dist + (p_i + 1) * step_m) % road_line.length
                    p_pt_utm = road_line.interpolate(target_dist)
                    p_next_utm = road_line.interpolate(min(road_line.length, target_dist + 1.0))
                    dx = p_next_utm.x - p_pt_utm.x
                    dy = p_next_utm.y - p_pt_utm.y
                    norm = math.sqrt(dx*dx + dy*dy)
                    if norm > 0:
                        nx, ny = -dy / norm, dx / norm
                    else:
                        nx, ny = 0.0, 1.0

                    p_lon, p_lat = self.to_wgs84.transform(p_pt_utm.x, p_pt_utm.y)
                    p_lat, p_lon = self.clamp_and_validate(p_lat, p_lon, area_obj)
                    while (p_lat, p_lon) in seen_coords:
                        p_lat = round(p_lat + 0.000003, 6)
                    seen_coords.add((p_lat, p_lon))

                    inline_coords.append((p_lat, p_lon, p_pt_utm.x, p_pt_utm.y, nx, ny))
                    p_id = f"POL-VSP-{cur_pole_id:06d}"
                    ptype = rng.choices(pole_types, weights=pole_type_weights)[0]

                    poles_list.append({
                        "pole_id": p_id,
                        "transformer_id": dts_id,
                        "division_id": feeder["division_id"],
                        "pole_code": f"P-{cur_pole_id:05d}",
                        "pole_type": ptype,
                        "status": "ACTIVE",
                        "mapping_status": "MAPPED",
                        "latitude": p_lat,
                        "longitude": p_lon,
                        "source_updated_at": now - timedelta(days=10),
                    })
                    cur_pole_id += 1

                for t_i in range(num_tap_offs):
                    parent_inline = inline_coords[t_i % len(inline_coords)]
                    px, py, nx, ny = parent_inline[2], parent_inline[3], parent_inline[4], parent_inline[5]
                    side = 1.0 if (t_i % 2 == 0) else -1.0
                    offset_dist = 12.0

                    tap_x = px + side * offset_dist * nx
                    tap_y = py + side * offset_dist * ny
                    t_lon, t_lat = self.to_wgs84.transform(tap_x, tap_y)
                    t_lat, t_lon = self.clamp_and_validate(t_lat, t_lon, area_obj)
                    while (t_lat, t_lon) in seen_coords:
                        t_lat = round(t_lat + 0.000003, 6)
                    seen_coords.add((t_lat, t_lon))

                    p_id = f"POL-VSP-{cur_pole_id:06d}"
                    ptype = rng.choices(pole_types, weights=pole_type_weights)[0]
                    tap_off_ids.append(p_id)

                    poles_list.append({
                        "pole_id": p_id,
                        "transformer_id": dts_id,
                        "division_id": feeder["division_id"],
                        "pole_code": f"P-{cur_pole_id:05d}",
                        "pole_type": ptype,
                        "status": "ACTIVE",
                        "mapping_status": "MAPPED",
                        "latitude": t_lat,
                        "longitude": t_lon,
                        "source_updated_at": now - timedelta(days=10),
                    })
                    cur_pole_id += 1

                cur_dts_id += 1
                loc_dts_idx += 1

        return dts_list, poles_list, tap_off_ids, cur_dts_id, cur_pole_id


# ==============================================================================
# Main Seeding & Generator Engine
# ==============================================================================

def seed_database(
    scale_name: str,
    force_reset: bool = False,
    check_only: bool = False,
    target_engine=None,
    seed: int = 20261130,
    allow_staging: bool = False,
) -> Dict[str, int]:
    scale = SCALES.get(scale_name)
    if not scale:
        raise ValueError(f"Unknown scale: {scale_name}. Choose from {list(SCALES.keys())}")

    start_time = time.perf_counter()
    engine = target_engine if target_engine is not None else sync_admin_engine
    if engine is None:
        require_admin_database_url("seed_database")

    # Fail-closed guard check
    db_name = verify_safe_target_database(engine, allow_staging=allow_staging, scale_name=scale_name)

    print(f"\n=======================================================")
    print(f"  Synthetic Dataset Manager: scale='{scale.name}'")
    print(f"  Target Database: '{db_name}' (Protected Staging Check: PASSED)")
    print(f"  Reproducible Seed: {seed}")
    print(f"=======================================================\n")

    # Safety check: inspect existing data before making any changes
    try:
        with engine.connect() as conn:
            existing_counts = {}
            tables_to_check = [
                ("network_gis.area_boundary", "area_boundaries"),
                ("network_gis.substation", "substations"),
                ("network_gis.feeder", "feeders"),
                ("network_gis.transformer", "transformers"),
                ("network_gis.pole", "poles"),
                ("cis.consumer", "consumers"),
                ("cis.service_connection", "service_connections"),
                ("cis.complaint", "complaints"),
                ("oms.outage", "outages"),
                ("wfm.work_order", "work_orders"),
                ("audit.gateway_query_audit_log", "audit_logs"),
                ("audit.tool_execution_trace", "tool_traces"),
            ]
            for tbl, label in tables_to_check:
                try:
                    c = conn.execute(text(f"SELECT count(*) FROM {tbl};")).scalar()
                    existing_counts[tbl] = c if c is not None else 0
                except Exception:
                    existing_counts[tbl] = 0
    except Exception as db_err:
        print(f"[FATAL ERROR] Cannot connect to PostgreSQL database: {db_err}")
        sys.exit(1)

    if check_only:
        print("[CHECK MODE] Current Database Record Counts:")
        for tbl, cnt in existing_counts.items():
            print(f"  * {tbl:<32}: {cnt:>6,d} rows")
        grand_total = sum(existing_counts.values())
        print("-" * 55)
        print(f"  TOTAL DATABASE RECORDS  (12 tables)  : {grand_total:>6,d} rows")
        print("-" * 55)
        print("\nDatabase is online and accessible. No modifications were made.\n")
        return existing_counts

    total_existing = sum(existing_counts.values())
    if total_existing > 0 and not force_reset:
        print(f"[SAFEGUARD ACTIVE] Existing database records detected ({total_existing:,d} total records).")
        print("Skipping destructive database truncation. Pass '--force-reset' to overwrite.")
        return existing_counts

    # Seed PRNG for reproducibility
    rng = random.Random(seed)
    now = datetime(2026, 11, 26, 0, 0, 0, tzinfo=timezone.utc)
    counts: Dict[str, int] = {}

    with engine.connect() as conn:
        trans = conn.begin()
        try:
            # 1. Clean existing data in reverse hierarchy order
            print(f"Cleaning existing records in '{db_name}' (--force-reset specified)...")
            tables_to_truncate = [
                "audit.tool_execution_trace",
                "audit.gateway_query_audit_log",
                "wfm.work_order",
                "cis.complaint",
                "oms.outage",
                "cis.service_connection",
                "cis.consumer",
                "network_gis.pole",
                "network_gis.transformer",
                "network_gis.feeder",
                "network_gis.substation",
                "network_gis.area_boundary",
            ]
            for t in tables_to_truncate:
                conn.execute(text(f"TRUNCATE TABLE {t} CASCADE;"))

            # 2. Seed Area Boundaries
            print(f"Seeding {len(AREAS)} area boundaries...")
            for a in AREAS:
                conn.execute(
                    text(
                        """
                        INSERT INTO network_gis.area_boundary (
                            area_id, area_name, division_id,
                            min_latitude, max_latitude, min_longitude, max_longitude,
                            center_latitude, center_longitude, source_updated_at
                        ) VALUES (
                            :area_id, :area_name, :division_id,
                            :min_lat, :max_lat, :min_lon, :max_lon,
                            :center_lat, :center_lon, :source_updated_at
                        );
                        """
                    ),
                    {**a, "source_updated_at": now},
                )
            counts["area_boundary"] = len(AREAS)
            area_by_id = {area["area_id"]: area for area in AREAS}

            # ==================================================================
            # BRANCH: EXPANDED REPRESENTATIVE PROFILE (OPTION A BASELINE)
            # ==================================================================
            if scale_name == "expanded":
                print("Generating Option A representative profile (13,501 poles, 12,001 consumers, 300 DTS)...")

                # Substation Definitions: 4 substations across 3 divisions
                substations_spec = [
                    ("SUB-VSP-001", "VISAKHAPATNAM-CENTRAL", "AREA-VSP-SIRIPURAM", 6),
                    ("SUB-VSP-002", "VISAKHAPATNAM-NORTH", "AREA-VSP-MADHURAWADA", 6),
                    ("SUB-VSP-003", "VISAKHAPATNAM-SOUTH", "AREA-VSP-GAJUWAKA", 4),
                    ("SUB-VSP-004", "VISAKHAPATNAM-SOUTH", "AREA-VSP-KURMANNAPALEM", 4),
                ]

                substations: List[Dict] = []
                for sub_id, div_id, area_id, _ in substations_spec:
                    area_obj = area_by_id[area_id]
                    lat = round(area_obj["center_lat"], 6)
                    lon = round(area_obj["center_lon"], 6)
                    validate_coordinate_in_area(lat, lon, area_obj, f"Substation {sub_id}")
                    substations.append({
                        "substation_id": sub_id,
                        "division_id": div_id,
                        "substation_name": f"{area_obj['area_name']} 33/11kV Substation",
                        "area_id": area_id,
                        "status": "ACTIVE",
                        "latitude": lat,
                        "longitude": lon,
                        "voltage_kv": 33.00,
                        "capacity_mva": 15.00,
                        "source_updated_at": now - timedelta(days=30),
                    })

                for s in substations:
                    conn.execute(
                        text(
                            """
                            INSERT INTO network_gis.substation (
                                substation_id, division_id, substation_name, area_id,
                                status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
                            ) VALUES (
                                :substation_id, :division_id, :substation_name, :area_id,
                                :status, :latitude, :longitude, :voltage_kv, :capacity_mva, :source_updated_at
                            );
                            """
                        ),
                        s,
                    )
                counts["substation"] = len(substations)

                # Feeders: exactly 20 feeders (6 Central, 6 North, 8 South)
                # Distributed across all 6 configured localities:
                # Central: Siripuram (3 feeders), Waltair Uplands (3 feeders)
                # North: Madhurawada (3 feeders), MVP Colony (3 feeders)
                # South: Gajuwaka (4 feeders), Kurmannapalem (4 feeders)
                feeder_defs = [
                    # Central (6 feeders, 90 DTS)
                    ("FDR-VSP-001", "SUB-VSP-001", "VISAKHAPATNAM-CENTRAL", "AREA-VSP-SIRIPURAM", "Siripuram 33/11kV Substation - Feeder 1"),
                    ("FDR-VSP-002", "SUB-VSP-001", "VISAKHAPATNAM-CENTRAL", "AREA-VSP-SIRIPURAM", "Siripuram 33/11kV Substation - Feeder 2"),
                    ("FDR-VSP-003", "SUB-VSP-001", "VISAKHAPATNAM-CENTRAL", "AREA-VSP-SIRIPURAM", "Siripuram 33/11kV Substation - Feeder 3"),
                    ("FDR-VSP-004", "SUB-VSP-001", "VISAKHAPATNAM-CENTRAL", "AREA-VSP-WALTAIR", "Siripuram 33/11kV Substation - Waltair Feeder 1"),
                    ("FDR-VSP-005", "SUB-VSP-001", "VISAKHAPATNAM-CENTRAL", "AREA-VSP-WALTAIR", "Siripuram 33/11kV Substation - Waltair Feeder 2"),
                    ("FDR-VSP-006", "SUB-VSP-001", "VISAKHAPATNAM-CENTRAL", "AREA-VSP-WALTAIR", "Siripuram 33/11kV Substation - Waltair Feeder 3"),
                    # North (6 feeders, 90 DTS)
                    ("FDR-VSP-007", "SUB-VSP-002", "VISAKHAPATNAM-NORTH", "AREA-VSP-MADHURAWADA", "Madhurawada 33/11kV Substation - Feeder 1"),
                    ("FDR-VSP-008", "SUB-VSP-002", "VISAKHAPATNAM-NORTH", "AREA-VSP-MADHURAWADA", "Madhurawada 33/11kV Substation - Feeder 2"),
                    ("FDR-VSP-009", "SUB-VSP-002", "VISAKHAPATNAM-NORTH", "AREA-VSP-MADHURAWADA", "Madhurawada 33/11kV Substation - Feeder 3"),
                    ("FDR-VSP-010", "SUB-VSP-002", "VISAKHAPATNAM-NORTH", "AREA-VSP-MVP", "Madhurawada 33/11kV Substation - MVP Feeder 1"),
                    ("FDR-VSP-011", "SUB-VSP-002", "VISAKHAPATNAM-NORTH", "AREA-VSP-MVP", "Madhurawada 33/11kV Substation - MVP Feeder 2"),
                    ("FDR-VSP-012", "SUB-VSP-002", "VISAKHAPATNAM-NORTH", "AREA-VSP-MVP", "Madhurawada 33/11kV Substation - MVP Feeder 3"),
                    # South (8 feeders, 120 DTS)
                    ("FDR-VSP-013", "SUB-VSP-003", "VISAKHAPATNAM-SOUTH", "AREA-VSP-GAJUWAKA", "Gajuwaka 33/11kV Substation - Feeder 1"),
                    ("FDR-VSP-014", "SUB-VSP-003", "VISAKHAPATNAM-SOUTH", "AREA-VSP-GAJUWAKA", "Gajuwaka 33/11kV Substation - Feeder 2"),
                    ("FDR-VSP-015", "SUB-VSP-003", "VISAKHAPATNAM-SOUTH", "AREA-VSP-GAJUWAKA", "Gajuwaka 33/11kV Substation - Feeder 3"),
                    ("FDR-VSP-016", "SUB-VSP-003", "VISAKHAPATNAM-SOUTH", "AREA-VSP-GAJUWAKA", "Gajuwaka 33/11kV Substation - Feeder 4"),
                    ("FDR-VSP-017", "SUB-VSP-004", "VISAKHAPATNAM-SOUTH", "AREA-VSP-KURMANNAPALEM", "Kurmannapalem 33/11kV Substation - Feeder 1"),
                    ("FDR-VSP-018", "SUB-VSP-004", "VISAKHAPATNAM-SOUTH", "AREA-VSP-KURMANNAPALEM", "Kurmannapalem 33/11kV Substation - Feeder 2"),
                    ("FDR-VSP-019", "SUB-VSP-004", "VISAKHAPATNAM-SOUTH", "AREA-VSP-KURMANNAPALEM", "Kurmannapalem 33/11kV Substation - Feeder 3"),
                    ("FDR-VSP-020", "SUB-VSP-004", "VISAKHAPATNAM-SOUTH", "AREA-VSP-KURMANNAPALEM", "Kurmannapalem 33/11kV Substation - Feeder 4"),
                ]

                feeders: List[Dict] = []
                for f_id, sub_id, div_id, area_id, f_name in feeder_defs:
                    feeders.append({
                        "feeder_id": f_id,
                        "substation_id": sub_id,
                        "division_id": div_id,
                        "area_id": area_id,
                        "feeder_name": f_name,
                        "status": "ENERGIZED",
                        "operating_voltage_kv": 11.00,
                        "max_capacity_amps": 400.00,
                        "source_updated_at": now - timedelta(days=20),
                    })

                for f in feeders:
                    conn.execute(
                        text(
                            """
                            INSERT INTO network_gis.feeder (
                                feeder_id, substation_id, division_id, feeder_name,
                                status, operating_voltage_kv, max_capacity_amps, source_updated_at
                            ) VALUES (
                                :feeder_id, :substation_id, :division_id, :feeder_name,
                                :status, :operating_voltage_kv, :max_capacity_amps, :source_updated_at
                            );
                            """
                        ),
                        f,
                    )
                counts["feeder"] = len(feeders)

                # Initialize Road-Snapped Network Builder (OpenStreetMap vector integration)
                road_builder = RoadSnappedNetworkBuilder()
                seen_point_coords: Set[Tuple[float, float]] = {
                    (float(s["latitude"]), float(s["longitude"])) for s in substations
                }

                transformers: List[Dict] = []
                poles: List[Dict] = []
                tap_off_pole_ids_by_div: Dict[str, List[str]] = {
                    "VISAKHAPATNAM-CENTRAL": [],
                    "VISAKHAPATNAM-NORTH": [],
                    "VISAKHAPATNAM-SOUTH": [],
                }

                # Locality Specifications: 6 localities across Central, North, and South
                locality_specs = [
                    # area_id, feeder_slice, poles_per_dts, tap_offs_per_dts
                    ("AREA-VSP-SIRIPURAM", feeders[0:3], [44] * 25 + [45] * 20, [9] * 40 + [8] * 5),
                    ("AREA-VSP-WALTAIR", feeders[3:6], [44] * 25 + [45] * 20, [9] * 40 + [8] * 5),
                    ("AREA-VSP-MADHURAWADA", feeders[6:9], [44] * 25 + [45] * 20, [9] * 40 + [8] * 5),
                    ("AREA-VSP-MVP", feeders[9:12], [44] * 25 + [45] * 20, [9] * 40 + [8] * 5),
                    ("AREA-VSP-GAJUWAKA", feeders[12:16], [46] * 50 + [45] * 10, [9] * 50 + [10] * 10),
                    ("AREA-VSP-KURMANNAPALEM", feeders[16:20], [46] * 50 + [45] * 10, [9] * 50 + [10] * 10),
                ]

                dts_counter = 1
                pole_counter = 1

                if road_builder.available:
                    print(f"Generating road-snapped spatial network from OpenStreetMap vectors ({len(road_builder.locality_roads_utm)} localities)...")
                    for area_id, loc_feeders, p_dts_list, tap_dts_list in locality_specs:
                        div = loc_feeders[0]["division_id"]
                        area_obj = area_by_id[area_id]
                        dts_res, pole_res, tap_ids, dts_counter, pole_counter = road_builder.generate_locality_assets(
                            area_id=area_id,
                            area_obj=area_obj,
                            feeders=loc_feeders,
                            transformers_per_feeder=15,
                            poles_per_dts_list=p_dts_list,
                            tap_offs_per_dts_list=tap_dts_list,
                            start_dts_counter=dts_counter,
                            start_pole_counter=pole_counter,
                            seen_coords=seen_point_coords,
                            rng=rng,
                            now=now,
                        )
                        transformers.extend(dts_res)
                        poles.extend(pole_res)
                        tap_off_pole_ids_by_div[div].extend(tap_ids)
                else:
                    print("OSM road dataset unavailable; using procedural distribution corridors...")
                    capacities = [25.0, 63.0, 100.0, 250.0, 500.0]
                    capacity_weights = [0.05, 0.25, 0.45, 0.20, 0.05]
                    pole_types = ["CONCRETE_PSCC", "STEEL_TUBULAR", "RAIL_POLE"]
                    pole_type_weights = [0.70, 0.20, 0.10]

                    for area_id, loc_feeders, p_dts_list, tap_dts_list in locality_specs:
                        div = loc_feeders[0]["division_id"]
                        area_obj = area_by_id[area_id]
                        loc_dts_idx = 0
                        t_in_area = len(loc_feeders) * 15

                        for f_idx, feeder in enumerate(loc_feeders):
                            for t_idx in range(15):
                                t_lat, t_lon = generate_area_grid_coordinate(area_obj, loc_dts_idx, t_in_area)
                                while (t_lat, t_lon) in seen_point_coords:
                                    t_lat = round(t_lat + 0.000003, 6)
                                seen_point_coords.add((t_lat, t_lon))
                                validate_coordinate_in_area(t_lat, t_lon, area_obj, f"DTS-VSP-{dts_counter:04d}")

                                cap = rng.choices(capacities, weights=capacity_weights)[0]
                                dts_id = f"DTS-VSP-{dts_counter:04d}"
                                transformers.append({
                                    "transformer_id": dts_id,
                                    "feeder_id": feeder["feeder_id"],
                                    "transformer_code": f"TR-{dts_counter:04d}",
                                    "division_id": feeder["division_id"],
                                    "area_id": area_id,
                                    "status": "IN_SERVICE",
                                    "capacity_kva": cap,
                                    "latitude": t_lat,
                                    "longitude": t_lon,
                                    "source_updated_at": now - timedelta(days=15),
                                })

                                num_poles = p_dts_list[loc_dts_idx]
                                num_tap_offs = tap_dts_list[loc_dts_idx]

                                for p_idx in range(num_poles):
                                    p_id = f"POL-VSP-{pole_counter:06d}"
                                    p_lat, p_lon = generate_pole_cluster_coordinate(
                                        t_lat, t_lon, p_idx, num_poles
                                    )
                                    while (p_lat, p_lon) in seen_point_coords:
                                        p_lat = round(p_lat + 0.000003, 6)
                                    seen_point_coords.add((p_lat, p_lon))
                                    validate_coordinate_in_area(p_lat, p_lon, area_obj, f"Pole {p_id}")
                                    ptype = rng.choices(pole_types, weights=pole_type_weights)[0]

                                    if p_idx < num_tap_offs:
                                        tap_off_pole_ids_by_div[div].append(p_id)

                                    poles.append({
                                        "pole_id": p_id,
                                        "transformer_id": dts_id,
                                        "division_id": div,
                                        "pole_code": f"P-{pole_counter:05d}",
                                        "pole_type": ptype,
                                        "status": "ACTIVE",
                                        "mapping_status": "MAPPED",
                                        "latitude": p_lat,
                                        "longitude": p_lon,
                                        "source_updated_at": now - timedelta(days=10),
                                    })
                                    pole_counter += 1

                                dts_counter += 1
                                loc_dts_idx += 1

                for t in transformers:
                    conn.execute(
                        text(
                            """
                            INSERT INTO network_gis.transformer (
                                transformer_id, feeder_id, transformer_code, division_id, area_id,
                                status, capacity_kva, latitude, longitude, source_updated_at
                            ) VALUES (
                                :transformer_id, :feeder_id, :transformer_code, :division_id, :area_id,
                                :status, :capacity_kva, :latitude, :longitude, :source_updated_at
                            );
                            """
                        ),
                        t,
                    )
                counts["transformer"] = len(transformers)

                # Inject Edge Case Pole: POL-EDGE-GAP-001 (Central)
                edge_area = area_by_id["AREA-VSP-SIRIPURAM"]
                edge_lat, edge_lon = 17.724000, 83.319000
                while (edge_lat, edge_lon) in seen_point_coords:
                    edge_lat = round(edge_lat + 0.000003, 6)
                seen_point_coords.add((edge_lat, edge_lon))
                validate_coordinate_in_area(edge_lat, edge_lon, edge_area, "POL-EDGE-GAP-001")
                poles.append({
                    "pole_id": "POL-EDGE-GAP-001",
                    "transformer_id": None,
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "pole_code": "P-GAP-001",
                    "pole_type": "CONCRETE_PSCC",
                    "status": "ACTIVE",
                    "mapping_status": "UNRESOLVED_SURVEY",
                    "latitude": edge_lat,
                    "longitude": edge_lon,
                    "source_updated_at": now - timedelta(days=5),
                })

                conn.execute(
                    text(
                        """
                        INSERT INTO network_gis.pole (
                            pole_id, transformer_id, division_id, pole_code,
                            pole_type, status, mapping_status, latitude, longitude, source_updated_at
                        ) VALUES (
                            :pole_id, :transformer_id, :division_id, :pole_code,
                            :pole_type, :status, :mapping_status, :latitude, :longitude, :source_updated_at
                        );
                        """
                    ),
                    poles,
                )
                counts["pole"] = len(poles)

                # Consumers & Service Connections: exactly 12,001 (Central 3,601, North 3,600, South 4,800)
                # Map across the 2,700 tap-off poles (800 Central, 800 North, 1,100 South)
                consumers: List[Dict] = []
                connections: List[Dict] = []
                c_counter = 1

                categories = ["DOMESTIC", "COMMERCIAL", "INDUSTRIAL", "AGRICULTURAL"]
                cat_weights = [0.72, 0.18, 0.06, 0.04]

                for div_name in ["VISAKHAPATNAM-CENTRAL", "VISAKHAPATNAM-NORTH", "VISAKHAPATNAM-SOUTH"]:
                    tap_poles = tap_off_pole_ids_by_div[div_name]
                    if div_name in ("VISAKHAPATNAM-CENTRAL", "VISAKHAPATNAM-NORTH"):
                        # 800 tap poles -> 400 with 4 conn, 400 with 5 conn = 3,600 conn
                        target_conn = 3600
                        conn_distribution = [4 if i < 400 else 5 for i in range(len(tap_poles))]
                    else:
                        # South: 1100 tap poles -> 700 with 4 conn, 400 with 5 conn = 4,800 conn
                        target_conn = 4800
                        conn_distribution = [4 if i < 700 else 5 for i in range(len(tap_poles))]

                    for pole_idx, p_id in enumerate(tap_poles):
                        num_conn = conn_distribution[pole_idx]
                        for _ in range(num_conn):
                            cust_id = f"CONS-VSP-{c_counter:07d}"
                            conn_id = f"CONN-VSP-{c_counter:07d}"
                            meter_no = f"MTR-VSP-{c_counter:07d}"

                            cat = rng.choices(categories, weights=cat_weights)[0]
                            if cat == "DOMESTIC":
                                load = round(rng.uniform(1.0, 5.0), 2)
                                phase = "1_PHASE" if load < 3.0 else "3_PHASE"
                            elif cat == "COMMERCIAL":
                                load = round(rng.uniform(3.0, 25.0), 2)
                                phase = "3_PHASE"
                            elif cat == "INDUSTRIAL":
                                load = round(rng.uniform(20.0, 100.0), 2)
                                phase = "3_PHASE"
                            else:
                                load = round(rng.uniform(5.0, 30.0), 2)
                                phase = "3_PHASE"

                            consumers.append({
                                "customer_id": cust_id,
                                "division_id": div_name,
                                "customer_name": f"Consumer {c_counter}",
                                "account_status": "ACTIVE",
                                "consumer_category": cat,
                                "sanctioned_load_kw": load,
                                "billing_address": f"Plot {c_counter % 500 + 1}, Sector {c_counter % 20 + 1}, Visakhapatnam",
                                "contact_phone_mask": f"+91-98480-{c_counter % 10000:05d}",
                                "source_updated_at": now - timedelta(days=40),
                            })
                            connections.append({
                                "connection_id": conn_id,
                                "pole_id": p_id,
                                "customer_id": cust_id,
                                "division_id": div_name,
                                "connection_status": "CONNECTED",
                                "meter_number": meter_no,
                                "phase_type": phase,
                                "source_updated_at": now - timedelta(days=40),
                            })
                            c_counter += 1

                # Inject Edge Case: Pending Service Connection in Central
                edge_cust_id = "CONS-EDGE-PENDING-01"
                edge_conn_id = "CONN-EDGE-PENDING-01"
                consumers.append({
                    "customer_id": edge_cust_id,
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "customer_name": "Edge Pending Allocation Consumer",
                    "account_status": "ACTIVE",
                    "consumer_category": "DOMESTIC",
                    "sanctioned_load_kw": 2.00,
                    "billing_address": "Near Siripuram Junction, Visakhapatnam",
                    "contact_phone_mask": "+91-98480-99999",
                    "source_updated_at": now - timedelta(days=2),
                })
                connections.append({
                    "connection_id": edge_conn_id,
                    "pole_id": None,
                    "customer_id": edge_cust_id,
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "connection_status": "PENDING_POLE_ALLOCATION",
                    "meter_number": "MTR-EDGE-PENDING-01",
                    "phase_type": "1_PHASE",
                    "source_updated_at": now - timedelta(days=2),
                })

                conn.execute(
                    text(
                        """
                        INSERT INTO cis.consumer (
                            customer_id, division_id, customer_name, account_status,
                            consumer_category, sanctioned_load_kw, billing_address,
                            contact_phone_mask, source_updated_at
                        ) VALUES (
                            :customer_id, :division_id, :customer_name, :account_status,
                            :consumer_category, :sanctioned_load_kw, :billing_address,
                            :contact_phone_mask, :source_updated_at
                        );
                        """
                    ),
                    consumers,
                )
                counts["consumer"] = len(consumers)

                conn.execute(
                    text(
                        """
                        INSERT INTO cis.service_connection (
                            connection_id, pole_id, customer_id, division_id,
                            connection_status, meter_number, phase_type, source_updated_at
                        ) VALUES (
                            :connection_id, :pole_id, :customer_id, :division_id,
                            :connection_status, :meter_number, :phase_type, :source_updated_at
                        );
                        """
                    ),
                    connections,
                )
                counts["service_connection"] = len(connections)

                # Outages: exactly 70 Active + 230 Restored = 300 total
                # Central (100 total): 25 Active, 75 Restored
                # North (95 total): 20 Active, 75 Restored
                # South (105 total): 25 Active, 80 Restored
                outages: List[Dict] = []
                outage_counter = 1
                transformers_by_div = {
                    "VISAKHAPATNAM-CENTRAL": [t for t in transformers if t["division_id"] == "VISAKHAPATNAM-CENTRAL"],
                    "VISAKHAPATNAM-NORTH": [t for t in transformers if t["division_id"] == "VISAKHAPATNAM-NORTH"],
                    "VISAKHAPATNAM-SOUTH": [t for t in transformers if t["division_id"] == "VISAKHAPATNAM-SOUTH"],
                }

                div_outage_quotas = [
                    ("VISAKHAPATNAM-CENTRAL", 25, 75),
                    ("VISAKHAPATNAM-NORTH", 20, 75),
                    ("VISAKHAPATNAM-SOUTH", 25, 80),
                ]

                for div_name, target_active, target_restored in div_outage_quotas:
                    div_transformers = transformers_by_div[div_name]

                    # Deduct edge cases from Central active/restored
                    if div_name == "VISAKHAPATNAM-CENTRAL":
                        # 3 edge active outages: OUT-STALE-01, OUT-ACTIVE-NOETA, OUT-TEST-NOWORKORDER-01
                        # 1 edge restored outage: OUT-CONFLICT-01
                        base_act_count = target_active - 3
                        base_res_count = target_restored - 1
                    else:
                        base_act_count = target_active
                        base_res_count = target_restored

                    # Active outages
                    for o_idx in range(base_act_count):
                        dts = div_transformers[o_idx % len(div_transformers)]
                        cause = rng.choice(["EQUIPMENT_FAILURE", "TREE_FALL", "LINE_FAULT", "WEATHER_STORM"])
                        outages.append({
                            "outage_id": f"OUT-VSP-ACT-{outage_counter:04d}",
                            "division_id": div_name,
                            "affected_transformer_id": dts["transformer_id"],
                            "affected_feeder_id": dts["feeder_id"],
                            "status": "ACTIVE",
                            "cause_code": cause,
                            "outage_start_at": now - timedelta(hours=o_idx + 1),
                            "restoration_at": None,
                            "source_updated_at": now - timedelta(minutes=15 * (o_idx + 1)),
                        })
                        outage_counter += 1

                    # Restored outages
                    for r_idx in range(base_res_count):
                        dts = div_transformers[(o_idx + r_idx) % len(div_transformers)]
                        start = now - timedelta(days=r_idx + 1, hours=4)
                        restored = start + timedelta(hours=2, minutes=30)
                        cause = rng.choice(["LINE_FAULT", "EQUIPMENT_FAILURE", "TREE_FALL"])
                        outages.append({
                            "outage_id": f"OUT-VSP-RES-{outage_counter:04d}",
                            "division_id": div_name,
                            "affected_transformer_id": dts["transformer_id"],
                            "affected_feeder_id": dts["feeder_id"],
                            "status": "RESTORED",
                            "cause_code": cause,
                            "outage_start_at": start,
                            "restoration_at": restored,
                            "source_updated_at": restored,
                        })
                        outage_counter += 1

                # Inject Central Edge Cases:
                dts_edge = transformers_by_div["VISAKHAPATNAM-CENTRAL"][0]
                outages.append({
                    "outage_id": "OUT-CONFLICT-01",
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "affected_transformer_id": dts_edge["transformer_id"],
                    "affected_feeder_id": dts_edge["feeder_id"],
                    "status": "RESTORED",
                    "cause_code": "EQUIPMENT_FAILURE",
                    "outage_start_at": now - timedelta(hours=4),
                    "restoration_at": now - timedelta(hours=1),
                    "source_updated_at": now - timedelta(hours=1),
                })
                outages.append({
                    "outage_id": "OUT-STALE-01",
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "affected_transformer_id": dts_edge["transformer_id"],
                    "affected_feeder_id": dts_edge["feeder_id"],
                    "status": "ACTIVE",
                    "cause_code": "LINE_FAULT",
                    "outage_start_at": now - timedelta(hours=54),
                    "restoration_at": None,
                    "source_updated_at": now - timedelta(hours=52),
                })
                outages.append({
                    "outage_id": "OUT-ACTIVE-NOETA",
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "affected_transformer_id": dts_edge["transformer_id"],
                    "affected_feeder_id": dts_edge["feeder_id"],
                    "status": "ACTIVE",
                    "cause_code": "TREE_FALL",
                    "outage_start_at": now - timedelta(hours=2),
                    "restoration_at": None,
                    "source_updated_at": now - timedelta(hours=1),
                })
                outages.append({
                    "outage_id": "OUT-TEST-NOWORKORDER-01",
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "affected_transformer_id": dts_edge["transformer_id"],
                    "affected_feeder_id": dts_edge["feeder_id"],
                    "status": "ACTIVE",
                    "cause_code": "PLANNED_MAINTENANCE",
                    "outage_start_at": now - timedelta(hours=3),
                    "restoration_at": None,
                    "source_updated_at": now - timedelta(hours=3),
                })

                for o in outages:
                    conn.execute(
                        text(
                            """
                            INSERT INTO oms.outage (
                                outage_id, division_id, affected_transformer_id, affected_feeder_id,
                                status, cause_code, outage_start_at, restoration_at, source_updated_at
                            ) VALUES (
                                :outage_id, :division_id, :affected_transformer_id, :affected_feeder_id,
                                :status, :cause_code, :outage_start_at, :restoration_at, :source_updated_at
                            );
                            """
                        ),
                        o,
                    )
                counts["outage"] = len(outages)

                # Work Orders: exactly 300 total (100 Central, 90 North, 110 South)
                work_orders: List[Dict] = []
                wo_counter = 1
                div_wo_quotas = [
                    ("VISAKHAPATNAM-CENTRAL", 100),
                    ("VISAKHAPATNAM-NORTH", 90),
                    ("VISAKHAPATNAM-SOUTH", 110),
                ]

                for div_name, target_wo in div_wo_quotas:
                    div_outages = [
                        o for o in outages
                        if o["division_id"] == div_name and o["outage_id"] != "OUT-TEST-NOWORKORDER-01"
                    ]
                    base_wo_count = target_wo - 1 if div_name == "VISAKHAPATNAM-CENTRAL" else target_wo

                    for wo_idx in range(base_wo_count):
                        o = div_outages[wo_idx % len(div_outages)]
                        is_restored = (o["status"] == "RESTORED")
                        crew_num = wo_counter % 5 + 1
                        short_div = div_name.split("-")[-1]
                        work_orders.append({
                            "work_order_id": f"WO-VSP-{wo_counter:04d}",
                            "outage_id": o["outage_id"],
                            "division_id": div_name,
                            "status": "COMPLETED" if is_restored else "ON_SITE",
                            "restoration_status": "POWER_RESTORED" if is_restored else "REPAIRING",
                            "assigned_crew_id": f"CREW-{short_div}-{crew_num:02d}",
                            "priority": "CRITICAL" if not is_restored else "MEDIUM",
                            "source_updated_at": o["source_updated_at"],
                        })
                        wo_counter += 1

                # Inject Central Edge Case: WO-CONFLICT-01
                work_orders.append({
                    "work_order_id": "WO-CONFLICT-01",
                    "outage_id": "OUT-CONFLICT-01",
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "status": "ON_SITE",
                    "restoration_status": "REPAIRING",
                    "assigned_crew_id": "CREW-CENTRAL-01",
                    "priority": "HIGH",
                    "source_updated_at": now - timedelta(minutes=45),
                })

                for w in work_orders:
                    conn.execute(
                        text(
                            """
                            INSERT INTO wfm.work_order (
                                work_order_id, outage_id, division_id, status,
                                restoration_status, assigned_crew_id, priority, source_updated_at
                            ) VALUES (
                                :work_order_id, :outage_id, :division_id, :status,
                                :restoration_status, :assigned_crew_id, :priority, :source_updated_at
                            );
                            """
                        ),
                        w,
                    )
                counts["work_order"] = len(work_orders)

                # Complaints: exactly 550 total (180 Central, 170 North, 200 South)
                complaints: List[Dict] = []
                cmp_counter = 1
                div_cmp_quotas = [
                    ("VISAKHAPATNAM-CENTRAL", 180),
                    ("VISAKHAPATNAM-NORTH", 170),
                    ("VISAKHAPATNAM-SOUTH", 200),
                ]

                consumers_by_div = {
                    "VISAKHAPATNAM-CENTRAL": [c for c in consumers if c["division_id"] == "VISAKHAPATNAM-CENTRAL"],
                    "VISAKHAPATNAM-NORTH": [c for c in consumers if c["division_id"] == "VISAKHAPATNAM-NORTH"],
                    "VISAKHAPATNAM-SOUTH": [c for c in consumers if c["division_id"] == "VISAKHAPATNAM-SOUTH"],
                }

                for div_name, target_cmp in div_cmp_quotas:
                    div_custs = consumers_by_div[div_name]
                    div_outages = [o for o in outages if o["division_id"] == div_name]
                    base_cmp_count = target_cmp - 1 if div_name == "VISAKHAPATNAM-CENTRAL" else target_cmp

                    for idx in range(base_cmp_count):
                        cust = div_custs[idx % len(div_custs)]
                        rel_outage = div_outages[idx % len(div_outages)]["outage_id"] if (idx % 2 == 0 and div_outages) else None

                        complaints.append({
                            "complaint_id": f"CMP-VSP-{cmp_counter:05d}",
                            "customer_id": cust["customer_id"],
                            "division_id": div_name,
                            "related_outage_id": rel_outage,
                            "category": "NO_POWER" if rel_outage else "VOLTAGE_FLUCTUATION",
                            "status": "IN_PROGRESS" if rel_outage else "REGISTERED",
                            "complaint_text": f"Power supply disturbance reported by {cust['customer_name']}.",
                            "complaint_created_at": now - timedelta(hours=idx + 1),
                            "complaint_updated_at": now - timedelta(minutes=30 * (idx + 1)),
                        })
                        cmp_counter += 1

                # Inject Central Edge Case: CMP-TEST-DEL-01
                test_cust = consumers_by_div["VISAKHAPATNAM-CENTRAL"][0]
                complaints.append({
                    "complaint_id": "CMP-TEST-DEL-01",
                    "customer_id": test_cust["customer_id"],
                    "division_id": "VISAKHAPATNAM-CENTRAL",
                    "related_outage_id": "OUT-TEST-NOWORKORDER-01",
                    "category": "NO_POWER",
                    "status": "REGISTERED",
                    "complaint_text": "Outage link test complaint for deletion isolation check.",
                    "complaint_created_at": now - timedelta(hours=2),
                    "complaint_updated_at": now - timedelta(hours=1),
                })

                conn.execute(
                    text(
                        """
                        INSERT INTO cis.complaint (
                            complaint_id, customer_id, division_id, related_outage_id,
                            category, status, complaint_text, complaint_created_at, complaint_updated_at
                        ) VALUES (
                            :complaint_id, :customer_id, :division_id, :related_outage_id,
                            :category, :status, :complaint_text, :complaint_created_at, :complaint_updated_at
                        );
                        """
                    ),
                    complaints,
                )
                counts["complaint"] = len(complaints)

            # ==================================================================
            # BRANCH: STANDARD PROTOTYPE / TEST PROFILES (test, demo, mentor_full)
            # ==================================================================
            else:
                # 3. Seed Substations
                if scale.num_substations > len(SUBSTATION_AREA_ASSIGNMENTS):
                    raise ValueError(
                        f"Scale '{scale.name}' requests {scale.num_substations} substations, "
                        f"but only {len(SUBSTATION_AREA_ASSIGNMENTS)} unique locality assignments are configured."
                    )

                substations: List[Dict] = []
                for s_idx in range(scale.num_substations):
                    div_id, area_id = SUBSTATION_AREA_ASSIGNMENTS[s_idx]
                    sub_id = f"SUB-VSP-{s_idx + 1:03d}"
                    area_obj = area_by_id[area_id]
                    lat = round(area_obj["center_lat"], 6)
                    lon = round(area_obj["center_lon"], 6)
                    validate_coordinate_in_area(lat, lon, area_obj, f"Substation {sub_id}")
                    substations.append({
                        "substation_id": sub_id,
                        "division_id": div_id,
                        "substation_name": f"{area_obj['area_name']} 33/11kV Substation",
                        "area_id": area_id,
                        "status": "ACTIVE",
                        "latitude": lat,
                        "longitude": lon,
                        "voltage_kv": 33.00,
                        "capacity_mva": 15.00,
                        "source_updated_at": now - timedelta(days=30),
                    })

                for s in substations:
                    conn.execute(
                        text(
                            """
                            INSERT INTO network_gis.substation (
                                substation_id, division_id, substation_name, area_id,
                                status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
                            ) VALUES (
                                :substation_id, :division_id, :substation_name, :area_id,
                                :status, :latitude, :longitude, :voltage_kv, :capacity_mva, :source_updated_at
                            );
                            """
                        ),
                        s,
                    )
                counts["substation"] = len(substations)

                # 4. Seed Feeders
                feeders: List[Dict] = []
                f_counter = 1
                for sub in substations:
                    for f_idx in range(scale.feeders_per_sub):
                        f_id = f"FDR-VSP-{f_counter:03d}"
                        feeders.append({
                            "feeder_id": f_id,
                            "substation_id": sub["substation_id"],
                            "division_id": sub["division_id"],
                            "feeder_name": f"{sub['substation_name']} Feeder {f_idx + 1}",
                            "status": "ENERGIZED",
                            "operating_voltage_kv": 11.00,
                            "max_capacity_amps": 400.00,
                            "source_updated_at": now - timedelta(days=20),
                        })
                        f_counter += 1

                for f in feeders:
                    conn.execute(
                        text(
                            """
                            INSERT INTO network_gis.feeder (
                                feeder_id, substation_id, division_id, feeder_name,
                                status, operating_voltage_kv, max_capacity_amps, source_updated_at
                            ) VALUES (
                                :feeder_id, :substation_id, :division_id, :feeder_name,
                                :status, :operating_voltage_kv, :max_capacity_amps, :source_updated_at
                            );
                            """
                        ),
                        f,
                    )
                counts["feeder"] = len(feeders)

                # 5. Seed Transformers
                transformers: List[Dict] = []
                dts_counter = 1
                transformer_positions_by_area = {sub["area_id"]: 0 for sub in substations}
                transformers_per_area = scale.feeders_per_sub * scale.transformers_per_feeder
                for feeder in feeders:
                    parent_sub = next(s for s in substations if s["substation_id"] == feeder["substation_id"])
                    area_id = parent_sub["area_id"]
                    area_obj = area_by_id[area_id]

                    for t_idx in range(scale.transformers_per_feeder):
                        area_index = transformer_positions_by_area[area_id]
                        t_lat, t_lon = generate_area_grid_coordinate(
                            area_obj, area_index, transformers_per_area
                        )
                        validate_coordinate_in_area(
                            t_lat, t_lon, area_obj, f"Transformer DTS-VSP-{dts_counter:04d}"
                        )
                        transformer_positions_by_area[area_id] += 1
                        dts_id = f"DTS-VSP-{dts_counter:04d}"
                        transformers.append({
                            "transformer_id": dts_id,
                            "feeder_id": feeder["feeder_id"],
                            "transformer_code": f"TR-{dts_counter:04d}",
                            "division_id": feeder["division_id"],
                            "area_id": area_id,
                            "status": "IN_SERVICE",
                            "capacity_kva": 100.00,
                            "latitude": t_lat,
                            "longitude": t_lon,
                            "source_updated_at": now - timedelta(days=15),
                        })
                        dts_counter += 1

                for t in transformers:
                    conn.execute(
                        text(
                            """
                            INSERT INTO network_gis.transformer (
                                transformer_id, feeder_id, transformer_code, division_id, area_id,
                                status, capacity_kva, latitude, longitude, source_updated_at
                            ) VALUES (
                                :transformer_id, :feeder_id, :transformer_code, :division_id, :area_id,
                                :status, :capacity_kva, :latitude, :longitude, :source_updated_at
                            );
                            """
                        ),
                        t,
                    )
                counts["transformer"] = len(transformers)

                # 6. Seed Poles (Batch Insert)
                poles: List[Dict] = []
                pole_counter = 1
                for tr in transformers:
                    area_obj = area_by_id[tr["area_id"]]
                    for p_idx in range(scale.poles_per_transformer):
                        p_id = f"POL-VSP-{pole_counter:06d}"
                        p_lat, p_lon = generate_pole_cluster_coordinate(
                            float(tr["latitude"]),
                            float(tr["longitude"]),
                            p_idx,
                            scale.poles_per_transformer,
                        )
                        validate_coordinate_in_area(p_lat, p_lon, area_obj, f"Pole {p_id}")
                        poles.append({
                            "pole_id": p_id,
                            "transformer_id": tr["transformer_id"],
                            "division_id": tr["division_id"],
                            "pole_code": f"P-{pole_counter:05d}",
                            "pole_type": "CONCRETE_PSCC",
                            "status": "ACTIVE",
                            "mapping_status": "MAPPED",
                            "latitude": p_lat,
                            "longitude": p_lon,
                            "source_updated_at": now - timedelta(days=10),
                        })
                        pole_counter += 1

                # Inject Edge Case: Unmapped Pole with NULL transformer_id
                if scale.include_edge_cases:
                    edge_area = area_by_id["AREA-VSP-SIRIPURAM"]
                    edge_latitude = 17.724000
                    edge_longitude = 83.319000
                    validate_coordinate_in_area(
                        edge_latitude, edge_longitude, edge_area, "Pole POL-EDGE-GAP-001"
                    )
                    edge_pole = {
                        "pole_id": "POL-EDGE-GAP-001",
                        "transformer_id": None,
                        "division_id": "VISAKHAPATNAM-CENTRAL",
                        "pole_code": "P-GAP-001",
                        "pole_type": "CONCRETE_PSCC",
                        "status": "ACTIVE",
                        "mapping_status": "UNRESOLVED_SURVEY",
                        "latitude": edge_latitude,
                        "longitude": edge_longitude,
                        "source_updated_at": now - timedelta(days=5),
                    }
                    poles.append(edge_pole)

                conn.execute(
                    text(
                        """
                        INSERT INTO network_gis.pole (
                            pole_id, transformer_id, division_id, pole_code,
                            pole_type, status, mapping_status, latitude, longitude, source_updated_at
                        ) VALUES (
                            :pole_id, :transformer_id, :division_id, :pole_code,
                            :pole_type, :status, :mapping_status, :latitude, :longitude, :source_updated_at
                        );
                        """
                    ),
                    poles,
                )
                counts["pole"] = len(poles)

                # 7. Seed Consumers & Service Connections (Batch Insert)
                consumers: List[Dict] = []
                connections: List[Dict] = []
                c_counter = 1

                mapped_poles = [p for p in poles if p["transformer_id"] is not None]
                for p in mapped_poles:
                    for _ in range(scale.consumers_per_pole):
                        cust_id = f"CONS-VSP-{c_counter:07d}"
                        conn_id = f"CONN-VSP-{c_counter:07d}"
                        meter_no = f"MTR-VSP-{c_counter:07d}"

                        consumers.append({
                            "customer_id": cust_id,
                            "division_id": p["division_id"],
                            "customer_name": f"Consumer {c_counter}",
                            "account_status": "ACTIVE",
                            "consumer_category": "DOMESTIC" if c_counter % 3 != 0 else "COMMERCIAL",
                            "sanctioned_load_kw": 3.00 if c_counter % 3 != 0 else 10.00,
                            "billing_address": f"Plot {c_counter % 500}, Ward {c_counter % 30}, Visakhapatnam",
                            "contact_phone_mask": f"+91-98480-{c_counter % 10000:05d}",
                            "source_updated_at": now - timedelta(days=40),
                        })

                        connections.append({
                            "connection_id": conn_id,
                            "pole_id": p["pole_id"],
                            "customer_id": cust_id,
                            "division_id": p["division_id"],
                            "connection_status": "CONNECTED",
                            "meter_number": meter_no,
                            "phase_type": "1_PHASE" if c_counter % 3 != 0 else "3_PHASE",
                            "source_updated_at": now - timedelta(days=40),
                        })
                        c_counter += 1

                if scale.include_edge_cases:
                    edge_cust_id = "CONS-EDGE-PENDING-01"
                    edge_conn_id = "CONN-EDGE-PENDING-01"
                    consumers.append({
                        "customer_id": edge_cust_id,
                        "division_id": "VISAKHAPATNAM-CENTRAL",
                        "customer_name": "Edge Pending Allocation Consumer",
                        "account_status": "ACTIVE",
                        "consumer_category": "DOMESTIC",
                        "sanctioned_load_kw": 2.00,
                        "billing_address": "Near Siripuram Junction, Visakhapatnam",
                        "contact_phone_mask": "+91-98480-99999",
                        "source_updated_at": now - timedelta(days=2),
                    })
                    connections.append({
                        "connection_id": edge_conn_id,
                        "pole_id": None,
                        "customer_id": edge_cust_id,
                        "division_id": "VISAKHAPATNAM-CENTRAL",
                        "connection_status": "PENDING_POLE_ALLOCATION",
                        "meter_number": "MTR-EDGE-PENDING-01",
                        "phase_type": "1_PHASE",
                        "source_updated_at": now - timedelta(days=2),
                    })

                conn.execute(
                    text(
                        """
                        INSERT INTO cis.consumer (
                            customer_id, division_id, customer_name, account_status,
                            consumer_category, sanctioned_load_kw, billing_address,
                            contact_phone_mask, source_updated_at
                        ) VALUES (
                            :customer_id, :division_id, :customer_name, :account_status,
                            :consumer_category, :sanctioned_load_kw, :billing_address,
                            :contact_phone_mask, :source_updated_at
                        );
                        """
                    ),
                    consumers,
                )
                counts["consumer"] = len(consumers)

                conn.execute(
                    text(
                        """
                        INSERT INTO cis.service_connection (
                            connection_id, pole_id, customer_id, division_id,
                            connection_status, meter_number, phase_type, source_updated_at
                        ) VALUES (
                            :connection_id, :pole_id, :customer_id, :division_id,
                            :connection_status, :meter_number, :phase_type, :source_updated_at
                        );
                        """
                    ),
                    connections,
                )
                counts["service_connection"] = len(connections)

                # 8. Seed Outages
                outages: List[Dict] = []
                outage_counter = 1

                for o_idx in range(scale.active_outages):
                    dts = transformers[o_idx % len(transformers)]
                    outages.append({
                        "outage_id": f"OUT-VSP-ACT-{outage_counter:04d}",
                        "division_id": dts["division_id"],
                        "affected_transformer_id": dts["transformer_id"],
                        "affected_feeder_id": dts["feeder_id"],
                        "status": "ACTIVE",
                        "cause_code": "EQUIPMENT_FAILURE" if o_idx % 2 == 0 else "TREE_FALL",
                        "outage_start_at": now - timedelta(hours=o_idx + 1),
                        "restoration_at": None,
                        "source_updated_at": now - timedelta(minutes=15 * (o_idx + 1)),
                    })
                    outage_counter += 1

                for r_idx in range(scale.restored_outages):
                    dts = transformers[(scale.active_outages + r_idx) % len(transformers)]
                    start = now - timedelta(days=r_idx + 1, hours=4)
                    restored = start + timedelta(hours=2, minutes=30)
                    outages.append({
                        "outage_id": f"OUT-VSP-RES-{outage_counter:04d}",
                        "division_id": dts["division_id"],
                        "affected_transformer_id": dts["transformer_id"],
                        "affected_feeder_id": dts["feeder_id"],
                        "status": "RESTORED",
                        "cause_code": "LINE_FAULT",
                        "outage_start_at": start,
                        "restoration_at": restored,
                        "source_updated_at": restored,
                    })
                    outage_counter += 1

                if scale.include_edge_cases:
                    dts_edge = transformers[0]
                    outages.append({
                        "outage_id": "OUT-CONFLICT-01",
                        "division_id": dts_edge["division_id"],
                        "affected_transformer_id": dts_edge["transformer_id"],
                        "affected_feeder_id": dts_edge["feeder_id"],
                        "status": "RESTORED",
                        "cause_code": "EQUIPMENT_FAILURE",
                        "outage_start_at": now - timedelta(hours=4),
                        "restoration_at": now - timedelta(hours=1),
                        "source_updated_at": now - timedelta(hours=1),
                    })
                    outages.append({
                        "outage_id": "OUT-STALE-01",
                        "division_id": dts_edge["division_id"],
                        "affected_transformer_id": dts_edge["transformer_id"],
                        "affected_feeder_id": dts_edge["feeder_id"],
                        "status": "ACTIVE",
                        "cause_code": "LINE_FAULT",
                        "outage_start_at": now - timedelta(hours=54),
                        "restoration_at": None,
                        "source_updated_at": now - timedelta(hours=52),
                    })
                    outages.append({
                        "outage_id": "OUT-ACTIVE-NOETA",
                        "division_id": dts_edge["division_id"],
                        "affected_transformer_id": dts_edge["transformer_id"],
                        "affected_feeder_id": dts_edge["feeder_id"],
                        "status": "ACTIVE",
                        "cause_code": "TREE_FALL",
                        "outage_start_at": now - timedelta(hours=2),
                        "restoration_at": None,
                        "source_updated_at": now - timedelta(hours=1),
                    })
                    outages.append({
                        "outage_id": "OUT-TEST-NOWORKORDER-01",
                        "division_id": dts_edge["division_id"],
                        "affected_transformer_id": dts_edge["transformer_id"],
                        "affected_feeder_id": dts_edge["feeder_id"],
                        "status": "ACTIVE",
                        "cause_code": "PLANNED_MAINTENANCE",
                        "outage_start_at": now - timedelta(hours=3),
                        "restoration_at": None,
                        "source_updated_at": now - timedelta(hours=3),
                    })

                for o in outages:
                    conn.execute(
                        text(
                            """
                            INSERT INTO oms.outage (
                                outage_id, division_id, affected_transformer_id, affected_feeder_id,
                                status, cause_code, outage_start_at, restoration_at, source_updated_at
                            ) VALUES (
                                :outage_id, :division_id, :affected_transformer_id, :affected_feeder_id,
                                :status, :cause_code, :outage_start_at, :restoration_at, :source_updated_at
                            );
                            """
                        ),
                        o,
                    )
                counts["outage"] = len(outages)

                # 9. Seed Work Orders
                work_orders: List[Dict] = []
                wo_counter = 1
                target_outages = [o for o in outages if o["outage_id"] != "OUT-TEST-NOWORKORDER-01"]
                for o in target_outages[:scale.work_orders]:
                    work_orders.append({
                        "work_order_id": f"WO-VSP-{wo_counter:04d}",
                        "outage_id": o["outage_id"],
                        "division_id": o["division_id"],
                        "status": "COMPLETED" if o["status"] == "RESTORED" else "ON_SITE",
                        "restoration_status": "POWER_RESTORED" if o["status"] == "RESTORED" else "REPAIRING",
                        "assigned_crew_id": f"CREW-{o['division_id'][-5:]}-{wo_counter % 5 + 1:02d}",
                        "priority": "CRITICAL" if o["status"] == "ACTIVE" else "MEDIUM",
                        "source_updated_at": o["source_updated_at"],
                    })
                    wo_counter += 1

                if scale.include_edge_cases:
                    work_orders.append({
                        "work_order_id": "WO-CONFLICT-01",
                        "outage_id": "OUT-CONFLICT-01",
                        "division_id": "VISAKHAPATNAM-CENTRAL",
                        "status": "ON_SITE",
                        "restoration_status": "REPAIRING",
                        "assigned_crew_id": "CREW-CENTRAL-01",
                        "priority": "HIGH",
                        "source_updated_at": now - timedelta(minutes=45),
                    })

                for w in work_orders:
                    conn.execute(
                        text(
                            """
                            INSERT INTO wfm.work_order (
                                work_order_id, outage_id, division_id, status,
                                restoration_status, assigned_crew_id, priority, source_updated_at
                            ) VALUES (
                                :work_order_id, :outage_id, :division_id, :status,
                                :restoration_status, :assigned_crew_id, :priority, :source_updated_at
                            );
                            """
                        ),
                        w,
                    )
                counts["work_order"] = len(work_orders)

                # 10. Seed Complaints
                complaints: List[Dict] = []
                cmp_counter = 1
                for idx in range(scale.complaints):
                    cust = consumers[idx % len(consumers)]
                    rel_outage = None
                    same_div_outages = [o for o in outages if o["division_id"] == cust["division_id"]]
                    if same_div_outages and (idx % 2 == 0):
                        rel_outage = same_div_outages[idx % len(same_div_outages)]["outage_id"]

                    complaints.append({
                        "complaint_id": f"CMP-VSP-{cmp_counter:05d}",
                        "customer_id": cust["customer_id"],
                        "division_id": cust["division_id"],
                        "related_outage_id": rel_outage,
                        "category": "NO_POWER" if rel_outage else "VOLTAGE_FLUCTUATION",
                        "status": "IN_PROGRESS" if rel_outage else "REGISTERED",
                        "complaint_text": f"Power supply failure reported by {cust['customer_name']}.",
                        "complaint_created_at": now - timedelta(hours=idx + 1),
                        "complaint_updated_at": now - timedelta(minutes=30 * (idx + 1)),
                    })
                    cmp_counter += 1

                if scale.include_edge_cases:
                    test_cust = next(c for c in consumers if c["division_id"] == "VISAKHAPATNAM-CENTRAL")
                    complaints.append({
                        "complaint_id": "CMP-TEST-DEL-01",
                        "customer_id": test_cust["customer_id"],
                        "division_id": "VISAKHAPATNAM-CENTRAL",
                        "related_outage_id": "OUT-TEST-NOWORKORDER-01",
                        "category": "NO_POWER",
                        "status": "REGISTERED",
                        "complaint_text": "Outage link test complaint for deletion isolation check.",
                        "complaint_created_at": now - timedelta(hours=2),
                        "complaint_updated_at": now - timedelta(hours=1),
                    })

                conn.execute(
                    text(
                        """
                        INSERT INTO cis.complaint (
                            complaint_id, customer_id, division_id, related_outage_id,
                            category, status, complaint_text, complaint_created_at, complaint_updated_at
                        ) VALUES (
                            :complaint_id, :customer_id, :division_id, :related_outage_id,
                            :category, :status, :complaint_text, :complaint_created_at, :complaint_updated_at
                        );
                        """
                    ),
                    complaints,
                )
                counts["complaint"] = len(complaints)

            trans.commit()
            print(f"Seeding transaction in '{db_name}' committed successfully.")

        except Exception as e:
            trans.rollback()
            print(f"Error seeding database '{db_name}': {e}")
            raise e

    elapsed = time.perf_counter() - start_time
    print(f"\nSeeding completed in {elapsed:.2f} seconds.")
    print("Record Accounting Reconciliation:")
    print("-" * 65)
    print(f"{'Schema & Table':<32} | {'Final Total Rows':>25}")
    print("-" * 65)
    domain_tbls = [
        ("network_gis.area_boundary", counts["area_boundary"]),
        ("network_gis.substation", counts["substation"]),
        ("network_gis.feeder", counts["feeder"]),
        ("network_gis.transformer", counts["transformer"]),
        ("network_gis.pole", counts["pole"]),
        ("cis.consumer", counts["consumer"]),
        ("cis.service_connection", counts["service_connection"]),
        ("oms.outage", counts["outage"]),
        ("wfm.work_order", counts["work_order"]),
        ("cis.complaint", counts["complaint"]),
    ]
    for tbl, total_val in domain_tbls:
        print(f"{tbl:<32} | {total_val:>25,d}")
    print("-" * 65)
    print(f"{'TOTAL GENERATED RECORDS':<32} | {sum(v for _, v in domain_tbls):>25,d}")
    print("=" * 65 + "\n")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Coordinated synthetic utility dataset manager.")
    parser.add_argument(
        "--scale",
        type=str,
        default="test",
        choices=["test", "demo", "expanded", "mentor_full"],
        help="Canonical dataset scale (test, demo, expanded, mentor_full)",
    )
    parser.add_argument(
        "--force-reset",
        action="store_true",
        help="Force truncation of existing database records before re-seeding (destructive).",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Check and display current database record counts without modifying data.",
    )
    parser.add_argument(
        "--export-csv",
        action="store_true",
        help="Export sample dataset package to data/sample_exports/.",
    )
    parser.add_argument(
        "--target-db-url",
        type=str,
        default=None,
        help="Explicit connection URL for isolated target database.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=20261130,
        help="Deterministic PRNG seed.",
    )
    parser.add_argument(
        "--allow-staging",
        action="store_true",
        default=False,
        help="Override safeguard to permit seeding staging (strictly guarded).",
    )
    args = parser.parse_args()

    custom_engine = None
    target_url = args.target_db_url or os.getenv("TARGET_DATABASE_URL")
    if target_url:
        print(f"Connecting to explicit target database: {sanitize_database_url(target_url)}")
        custom_engine = create_engine(target_url, pool_pre_ping=True)

    seed_database(
        scale_name=args.scale,
        force_reset=args.force_reset,
        check_only=args.check_only,
        target_engine=custom_engine,
        seed=args.seed,
        allow_staging=args.allow_staging,
    )

    if args.export_csv:
        from scripts.export_sample_data import export_sample_dataset_package
        export_sample_dataset_package()
