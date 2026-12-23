"""Deterministic SQL Repository for GIS Spatial Filtering & Asset Queries.

Strict constraints:
- Parameterized SQL queries only (no dynamic string concatenation).
- Execution via asyncpg connection under gateway_app_role.
- Case-insensitive area matching using LOWER(area_name).
- Post-resolution division filtering: area extent resolved first, but assets strictly
  filtered by caller's verified JWT division_scope.
- Bounding box coordinate validation (lat: [-90, 90], lon: [-180, 180], min <= max).
- Standard GeoJSON RFC 7946 output with [longitude, latitude] coordinates.
- Strictly zero consumer PII.
"""

from decimal import Decimal
import math
from typing import Any, Dict, List, Literal, Optional, Tuple
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.schemas.range_filter import build_sql_range_clauses
from backend.app.repositories.network_repository import (
    EntityNotFoundError,
    DivisionAccessDeniedError,
)
from backend.app.schemas.gis import (
    validate_bounding_box,
    PointGeometry,
    PolygonGeometry,
    GeoJSONFeature,
    GeoJSONFeatureCollection,
    SubstationProperties,
    TransformerProperties,
    PoleProperties,
    AreaBoundaryProperties,
)


class AreaNotFoundError(EntityNotFoundError):
    """Raised when an area boundary name cannot be found."""
    pass


class AmbiguousAreaError(Exception):
    """Raised when an area name is ambiguous or resolves to conflicting extents."""
    pass


class InvalidCoordinateBoundsError(Exception):
    """Raised when coordinates or bounding box constraints are invalid."""
    pass


class GisRepository:
    """Repository providing deterministic spatial queries and GeoJSON serialization."""

    def __init__(self, session: AsyncSession):
        self.session = session

    # -------------------------------------------------------------------------
    # 1. Area Boundary Resolution
    # -------------------------------------------------------------------------

    async def resolve_area_boundaries(
        self,
        area_name: str,
        division_scope: str,
    ) -> List[Dict[str, Any]]:
        """Resolve geographic extent(s) for a named area.
        
        Supports:
        - Exact and case-insensitive locality matching.
        - Circle-wide boundary ('Visakhapatnam' where division_id = 'ALL').
        - Multi-boundary resolution across matching records.
        - Strict cross-division boundary isolation.
        """
        cleaned_area = area_name.strip()
        if not cleaned_area:
            raise AreaNotFoundError("Area name cannot be empty.")

        # Query boundaries matching area name accessible to this division scope
        stmt = text("""
            SELECT
                area_id,
                area_name,
                division_id,
                min_latitude,
                max_latitude,
                min_longitude,
                max_longitude,
                center_latitude,
                center_longitude,
                source_updated_at
            FROM network_gis.area_boundary
            WHERE LOWER(area_name) = LOWER(:area_name)
              AND (division_id = :division_scope OR division_id = 'ALL' OR :division_scope = 'ALL')
            ORDER BY area_id ASC;
        """)
        result = await self.session.execute(
            stmt,
            {"area_name": cleaned_area, "division_scope": division_scope},
        )
        rows = result.mappings().all()

        if not rows:
            # Check whether the area exists in ANY division to give precise security error
            check_stmt = text("""
                SELECT area_id, area_name, division_id
                FROM network_gis.area_boundary
                WHERE LOWER(area_name) = LOWER(:area_name)
                LIMIT 1;
            """)
            check_res = await self.session.execute(check_stmt, {"area_name": cleaned_area})
            other_row = check_res.mappings().first()
            if other_row:
                raise DivisionAccessDeniedError(
                    f"Access denied: Area '{cleaned_area}' is located in division '{other_row['division_id']}', "
                    f"which is outside your authorized division scope '{division_scope}'."
                )
            raise AreaNotFoundError(f"Area '{cleaned_area}' was not found in registered network boundaries.")

        return [dict(r) for r in rows]

    # -------------------------------------------------------------------------
    # 2. Search Assets by Geographic Area
    # -------------------------------------------------------------------------

    async def search_assets_by_geographic_area(
        self,
        area_name: str,
        division_scope: str,
        asset_type: Literal["substation", "transformer", "pole", "all"] = "all",
        limit: int = 2000,
        status_filter: Optional[str] = None,
        min_capacity_kva: Optional[float] = None,
        max_capacity_kva: Optional[float] = None,
        min_inclusive: bool = True,
        max_inclusive: bool = True,
        outage_status: Optional[Literal["ALL", "ACTIVE", "RESTORED"]] = None,
    ) -> GeoJSONFeatureCollection:
        """Search electrical assets within a named area, applying post-resolution division filtering.
        
        INVARIANTS:
        1. Bounding box resolved from network_gis.area_boundary first.
        2. Assets strictly filtered by caller's verified JWT division_scope.
           A circle-wide boundary ('Visakhapatnam' / division_id = 'ALL') NEVER grants
           access to assets outside caller's verified division.
        3. Coordinates formatted as [longitude, latitude].
        4. Absolutely no consumer PII returned.
        """
        boundaries = await self.resolve_area_boundaries(
            area_name=area_name,
            division_scope=division_scope,
        )

        # Aggregate bounding box across matching boundaries
        min_lat = min(float(b["min_latitude"]) for b in boundaries)
        max_lat = max(float(b["max_latitude"]) for b in boundaries)
        min_lon = min(float(b["min_longitude"]) for b in boundaries)
        max_lon = max(float(b["max_longitude"]) for b in boundaries)

        validate_bounding_box(min_lat, max_lat, min_lon, max_lon)

        features: List[GeoJSONFeature] = []

        # 1. Add area boundary Polygon feature(s)
        for b in boundaries:
            b_min_lat = float(b["min_latitude"])
            b_max_lat = float(b["max_latitude"])
            b_min_lon = float(b["min_longitude"])
            b_max_lon = float(b["max_longitude"])

            # Closed rectangle: SW -> SE -> NE -> NW -> SW [lon, lat]
            polygon_ring = [
                [b_min_lon, b_min_lat],
                [b_max_lon, b_min_lat],
                [b_max_lon, b_max_lat],
                [b_min_lon, b_max_lat],
                [b_min_lon, b_min_lat],
            ]

            features.append(
                GeoJSONFeature(
                    id=b["area_id"],
                    geometry=PolygonGeometry(coordinates=[polygon_ring]),
                    properties=AreaBoundaryProperties(
                        area_id=b["area_id"],
                        area_name=b["area_name"],
                        division_id=b["division_id"],
                        center_latitude=float(b["center_latitude"]),
                        center_longitude=float(b["center_longitude"]),
                        source_updated_at=b["source_updated_at"].isoformat() if hasattr(b["source_updated_at"], "isoformat") else str(b["source_updated_at"]),
                    ).model_dump(),
                )
            )

        matching_area_ids = [b["area_id"] for b in boundaries if b.get("area_id") and b["area_id"] != "AREA-VSP-CIRCLE"]
        norm_outage_status = outage_status.upper() if outage_status else None

        # 2. Query Substations within bbox if requested (excluded when outage_status specifically filters ACTIVE/RESTORED transformer outages)
        if asset_type in ("substation", "all") and norm_outage_status not in ("ACTIVE", "RESTORED"):
            sub_sql = """
                SELECT
                    s.substation_id,
                    s.substation_name,
                    s.division_id,
                    s.area_id,
                    s.status,
                    s.voltage_kv,
                    s.capacity_mva,
                    s.latitude,
                    s.longitude,
                    s.source_updated_at
                FROM network_gis.substation s
                WHERE s.latitude BETWEEN :min_lat AND :max_lat
                  AND s.longitude BETWEEN :min_lon AND :max_lon
                  AND (:division_scope = 'ALL' OR s.division_id = :division_scope)
            """
            sub_params: Dict[str, Any] = {
                "min_lat": min_lat,
                "max_lat": max_lat,
                "min_lon": min_lon,
                "max_lon": max_lon,
                "division_scope": division_scope,
                "limit": limit,
            }
            if matching_area_ids:
                sub_sql += " AND s.area_id = ANY(:matching_area_ids)"
                sub_params["matching_area_ids"] = matching_area_ids
            if status_filter:
                if status_filter.upper() in ("ACTIVE", "IN_SERVICE"):
                    sub_sql += " AND s.status = 'ACTIVE'"
                else:
                    sub_sql += " AND s.status ILIKE :status_filter"
                    sub_params["status_filter"] = f"%{status_filter}%"
            sub_sql += " ORDER BY s.substation_id ASC LIMIT :limit;"

            sub_res = await self.session.execute(text(sub_sql), sub_params)
            for s in sub_res.mappings().all():
                lon = float(s["longitude"])
                lat = float(s["latitude"])
                features.append(
                    GeoJSONFeature(
                        id=s["substation_id"],
                        geometry=PointGeometry(coordinates=[lon, lat]),
                        properties=SubstationProperties(
                            asset_id=s["substation_id"],
                            substation_name=s["substation_name"],
                            division_id=s["division_id"],
                            area_id=s["area_id"],
                            status=s["status"],
                            voltage_kv=float(s["voltage_kv"]),
                            capacity_mva=float(s["capacity_mva"]),
                            source_updated_at=s["source_updated_at"].isoformat() if hasattr(s["source_updated_at"], "isoformat") else str(s["source_updated_at"]),
                        ).model_dump(),
                    )
                )

        # 3. Query Distribution Transformers within bbox if requested (including aggregated OMS/WFM outage counts)
        if asset_type in ("transformer", "all"):
            dts_sql = """
                SELECT
                    t.transformer_id,
                    t.transformer_code,
                    t.division_id,
                    t.feeder_id,
                    t.area_id,
                    t.status,
                    t.capacity_kva,
                    t.latitude,
                    t.longitude,
                    t.source_updated_at,
                    COALESCE(oa.active_outage_count, 0) AS active_outage_count,
                    COALESCE(oa.restored_outage_count, 0) AS restored_outage_count,
                    COALESCE(oa.conflict_count, 0) AS conflict_count,
                    oa.latest_outage_id
                FROM network_gis.transformer t
                LEFT JOIN (
                    SELECT
                        o.affected_transformer_id AS transformer_id,
                        COUNT(DISTINCT o.outage_id) FILTER (WHERE o.status = 'ACTIVE') AS active_outage_count,
                        COUNT(DISTINCT o.outage_id) FILTER (WHERE o.status = 'RESTORED') AS restored_outage_count,
                        COUNT(DISTINCT o.outage_id) FILTER (WHERE o.status = 'RESTORED' AND w.status = 'ON_SITE') AS conflict_count,
                        COALESCE(
                            MAX(o.outage_id) FILTER (WHERE o.status = 'ACTIVE'),
                            MAX(o.outage_id) FILTER (WHERE o.status = 'RESTORED')
                        ) AS latest_outage_id
                    FROM oms.outage o
                    LEFT JOIN wfm.work_order w ON w.outage_id = o.outage_id
                    WHERE o.affected_transformer_id IS NOT NULL
                    GROUP BY o.affected_transformer_id
                ) oa ON oa.transformer_id = t.transformer_id
                WHERE t.latitude BETWEEN :min_lat AND :max_lat
                  AND t.longitude BETWEEN :min_lon AND :max_lon
                  AND (:division_scope = 'ALL' OR t.division_id = :division_scope)
            """
            dts_params: Dict[str, Any] = {
                "min_lat": min_lat,
                "max_lat": max_lat,
                "min_lon": min_lon,
                "max_lon": max_lon,
                "division_scope": division_scope,
                "limit": limit,
            }
            if matching_area_ids:
                dts_sql += " AND t.area_id = ANY(:matching_area_ids)"
                dts_params["matching_area_ids"] = matching_area_ids
            if norm_outage_status == "ACTIVE":
                dts_sql += " AND COALESCE(oa.active_outage_count, 0) > 0"
            elif norm_outage_status == "RESTORED":
                dts_sql += " AND COALESCE(oa.restored_outage_count, 0) > 0"
            if status_filter:
                if status_filter.upper() in ("ACTIVE", "IN_SERVICE"):
                    dts_sql += " AND t.status = 'IN_SERVICE'"
                else:
                    dts_sql += " AND t.status ILIKE :status_filter"
                    dts_params["status_filter"] = f"%{status_filter}%"
            if min_capacity_kva is not None or max_capacity_kva is not None:
                rng_clauses, rng_params = build_sql_range_clauses(
                    "t.capacity_kva",
                    kind="numeric",
                    lower_bound=min_capacity_kva,
                    upper_bound=max_capacity_kva,
                    lower_inclusive=min_inclusive,
                    upper_inclusive=max_inclusive,
                    prefix="cap",
                )
                for cl in rng_clauses:
                    dts_sql += f" AND {cl}"
                dts_params.update(rng_params)
            dts_sql += " ORDER BY t.transformer_id ASC LIMIT :limit;"

            dts_res = await self.session.execute(text(dts_sql), dts_params)
            for t in dts_res.mappings().all():
                lon = float(t["longitude"])
                lat = float(t["latitude"])
                act_cnt = int(t["active_outage_count"] or 0)
                res_cnt = int(t["restored_outage_count"] or 0)
                conf_cnt = int(t["conflict_count"] or 0)
                out_st = (
                    "CONFLICT"
                    if conf_cnt > 0
                    else ("ACTIVE" if act_cnt > 0 else ("RESTORED" if res_cnt > 0 else "NONE"))
                )
                features.append(
                    GeoJSONFeature(
                        id=t["transformer_id"],
                        geometry=PointGeometry(coordinates=[lon, lat]),
                        properties=TransformerProperties(
                            asset_id=t["transformer_id"],
                            transformer_code=t["transformer_code"],
                            division_id=t["division_id"],
                            feeder_id=t["feeder_id"],
                            area_id=t["area_id"],
                            status=t["status"],
                            capacity_kva=float(t["capacity_kva"]),
                            source_updated_at=t["source_updated_at"].isoformat() if hasattr(t["source_updated_at"], "isoformat") else str(t["source_updated_at"]),
                            active_outage_count=act_cnt,
                            restored_outage_count=res_cnt,
                            conflict_count=conf_cnt,
                            outage_status=out_st,
                            latest_outage_id=t["latest_outage_id"],
                        ).model_dump(),
                    )
                )

        # 4. Query Poles within bbox if explicitly requested (Tier 3 drilldown)
        pole_total_count: Optional[int] = None
        if asset_type == "pole":
            pole_where_clause = """
                FROM network_gis.pole p
                WHERE p.latitude BETWEEN :min_lat AND :max_lat
                  AND p.longitude BETWEEN :min_lon AND :max_lon
                  AND (:division_scope = 'ALL' OR p.division_id = :division_scope)
            """
            pole_params: Dict[str, Any] = {
                "min_lat": min_lat,
                "max_lat": max_lat,
                "min_lon": min_lon,
                "max_lon": max_lon,
                "division_scope": division_scope,
                "limit": limit,
            }
            if matching_area_ids:
                pole_where_clause += """
                    AND (
                        p.transformer_id IN (SELECT transformer_id FROM network_gis.transformer WHERE area_id = ANY(:matching_area_ids))
                        OR (p.transformer_id IS NULL AND p.latitude BETWEEN :min_lat AND :max_lat AND p.longitude BETWEEN :min_lon AND :max_lon)
                    )
                """
                pole_params["matching_area_ids"] = matching_area_ids
            if status_filter:
                if status_filter.upper() in ("ACTIVE", "IN_SERVICE"):
                    pole_where_clause += " AND p.status = 'ACTIVE'"
                else:
                    pole_where_clause += " AND (p.status ILIKE :status_filter OR p.mapping_status ILIKE :status_filter)"
                    pole_params["status_filter"] = f"%{status_filter}%"

            pole_count_params = {k: v for k, v in pole_params.items() if k != "limit"}
            pole_total_count = int(
                (await self.session.execute(text(f"SELECT COUNT(*) {pole_where_clause}"), pole_count_params)).scalar() or 0
            )
            pole_sql = f"""
                SELECT
                    p.pole_id,
                    p.pole_code,
                    p.division_id,
                    p.transformer_id,
                    p.pole_type,
                    p.status,
                    p.mapping_status,
                    p.latitude,
                    p.longitude,
                    p.source_updated_at
                {pole_where_clause}
                ORDER BY p.pole_id ASC LIMIT :limit;
            """

            pole_res = await self.session.execute(text(pole_sql), pole_params)
            for p in pole_res.mappings().all():
                lon = float(p["longitude"])
                lat = float(p["latitude"])
                features.append(
                    GeoJSONFeature(
                        id=p["pole_id"],
                        geometry=PointGeometry(coordinates=[lon, lat]),
                        properties=PoleProperties(
                            asset_id=p["pole_id"],
                            pole_code=p["pole_code"],
                            division_id=p["division_id"],
                            transformer_id=p["transformer_id"],
                            pole_type=p["pole_type"],
                            status=p["status"],
                            mapping_status=p["mapping_status"],
                            source_updated_at=p["source_updated_at"].isoformat() if hasattr(p["source_updated_at"], "isoformat") else str(p["source_updated_at"]),
                        ).model_dump(),
                    )
                )

        asset_features = [f for f in features if f.properties.get("asset_type") != "area_boundary"]
        total_matching = pole_total_count if pole_total_count is not None else len(asset_features)
        metadata = {
            "area_name": area_name,
            "division_scope": division_scope,
            "asset_type_requested": asset_type,
            "bounding_box": {
                "min_latitude": min_lat,
                "max_latitude": max_lat,
                "min_longitude": min_lon,
                "max_longitude": max_lon,
            },
            "boundaries_resolved_count": len(boundaries),
            "asset_features_count": len(asset_features),
            "total_matching_assets": total_matching,
            "truncated_at_limit": total_matching > len(asset_features),
            "total_features": len(features),
        }

        return GeoJSONFeatureCollection(
            features=features,
            metadata=metadata,
        )

    # -------------------------------------------------------------------------
    # 3. Direct Bounding Box Query
    # -------------------------------------------------------------------------

    async def search_assets_by_bounding_box(
        self,
        min_lat: float,
        max_lat: float,
        min_lon: float,
        max_lon: float,
        division_scope: str,
        asset_type: Literal["substation", "transformer", "all"] = "all",
        limit: int = 500,
    ) -> GeoJSONFeatureCollection:
        """Search assets within an explicit bounding box, strictly applying user's division_scope."""
        try:
            validate_bounding_box(min_lat, max_lat, min_lon, max_lon)
        except ValueError as e:
            raise InvalidCoordinateBoundsError(str(e))

        features: List[GeoJSONFeature] = []

        if asset_type in ("substation", "all"):
            sub_stmt = text("""
                SELECT
                    s.substation_id,
                    s.substation_name,
                    s.division_id,
                    s.area_id,
                    s.status,
                    s.voltage_kv,
                    s.capacity_mva,
                    s.latitude,
                    s.longitude,
                    s.source_updated_at
                FROM network_gis.substation s
                WHERE s.latitude BETWEEN :min_lat AND :max_lat
                  AND s.longitude BETWEEN :min_lon AND :max_lon
                  AND (:division_scope = 'ALL' OR s.division_id = :division_scope)
                ORDER BY s.substation_id ASC
                LIMIT :limit;
            """)
            sub_res = await self.session.execute(
                sub_stmt,
                {
                    "min_lat": min_lat,
                    "max_lat": max_lat,
                    "min_lon": min_lon,
                    "max_lon": max_lon,
                    "division_scope": division_scope,
                    "limit": limit,
                },
            )
            for s in sub_res.mappings().all():
                features.append(
                    GeoJSONFeature(
                        id=s["substation_id"],
                        geometry=PointGeometry(coordinates=[float(s["longitude"]), float(s["latitude"])]),
                        properties=SubstationProperties(
                            asset_id=s["substation_id"],
                            substation_name=s["substation_name"],
                            division_id=s["division_id"],
                            area_id=s["area_id"],
                            status=s["status"],
                            voltage_kv=float(s["voltage_kv"]),
                            capacity_mva=float(s["capacity_mva"]),
                            source_updated_at=s["source_updated_at"].isoformat() if hasattr(s["source_updated_at"], "isoformat") else str(s["source_updated_at"]),
                        ).model_dump(),
                    )
                )

        if asset_type in ("transformer", "all"):
            dts_stmt = text("""
                SELECT
                    t.transformer_id,
                    t.transformer_code,
                    t.division_id,
                    t.feeder_id,
                    t.area_id,
                    t.status,
                    t.capacity_kva,
                    t.latitude,
                    t.longitude,
                    t.source_updated_at
                FROM network_gis.transformer t
                WHERE t.latitude BETWEEN :min_lat AND :max_lat
                  AND t.longitude BETWEEN :min_lon AND :max_lon
                  AND (:division_scope = 'ALL' OR t.division_id = :division_scope)
                ORDER BY t.transformer_id ASC
                LIMIT :limit;
            """)
            dts_res = await self.session.execute(
                dts_stmt,
                {
                    "min_lat": min_lat,
                    "max_lat": max_lat,
                    "min_lon": min_lon,
                    "max_lon": max_lon,
                    "division_scope": division_scope,
                    "limit": limit,
                },
            )
            for t in dts_res.mappings().all():
                features.append(
                    GeoJSONFeature(
                        id=t["transformer_id"],
                        geometry=PointGeometry(coordinates=[float(t["longitude"]), float(t["latitude"])]),
                        properties=TransformerProperties(
                            asset_id=t["transformer_id"],
                            transformer_code=t["transformer_code"],
                            division_id=t["division_id"],
                            feeder_id=t["feeder_id"],
                            area_id=t["area_id"],
                            status=t["status"],
                            capacity_kva=float(t["capacity_kva"]),
                            source_updated_at=t["source_updated_at"].isoformat() if hasattr(t["source_updated_at"], "isoformat") else str(t["source_updated_at"]),
                        ).model_dump(),
                    )
                )

        metadata = {
            "bounding_box": {
                "min_latitude": min_lat,
                "max_latitude": max_lat,
                "min_longitude": min_lon,
                "max_longitude": max_lon,
            },
            "division_scope": division_scope,
            "total_features": len(features),
        }

        return GeoJSONFeatureCollection(
            features=features,
            metadata=metadata,
        )

    # -------------------------------------------------------------------------
    # 4. On-Demand Pole Drilldown by Transformer
    # -------------------------------------------------------------------------

    async def get_poles_by_transformer(
        self,
        transformer_id: str,
        division_scope: str,
        limit: int = 500,
    ) -> GeoJSONFeatureCollection:
        """Query physical poles connected to a distribution transformer (Tier 3 on-demand drilldown).
        
        INVARIANTS:
        1. Transformer verified for existence.
        2. Caller division scope enforced on transformer and poles.
        3. Coordinates formatted as [longitude, latitude].
        4. Zero consumer PII returned.
        """
        cleaned_id = transformer_id.strip()
        if not cleaned_id:
            raise AreaNotFoundError("Transformer ID cannot be empty.")

        # Check transformer existence and division authorization
        dts_check_stmt = text("""
            SELECT t.transformer_id, t.transformer_code, t.division_id,
                   t.feeder_id, t.status, t.capacity_kva, t.area_id,
                   ab.area_name, t.latitude, t.longitude
            FROM network_gis.transformer t
            LEFT JOIN network_gis.area_boundary ab
              ON ab.area_id = t.area_id AND ab.division_id = t.division_id
            WHERE UPPER(t.transformer_id) = UPPER(:transformer_id)
               OR UPPER(t.transformer_code) = UPPER(:transformer_id);
        """)
        dts_res = await self.session.execute(dts_check_stmt, {"transformer_id": cleaned_id})
        dts_row = dts_res.mappings().first()

        if not dts_row:
            raise AreaNotFoundError(f"Distribution transformer '{cleaned_id}' not found.")

        if division_scope != "ALL" and dts_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Transformer '{cleaned_id}' belongs to division '{dts_row['division_id']}', "
                f"which is outside your authorized division scope '{division_scope}'."
            )

        actual_transformer_id = dts_row["transformer_id"]

        # Retrieve connected poles
        pole_stmt = text("""
            SELECT
                p.pole_id,
                p.pole_code,
                p.transformer_id,
                p.division_id,
                p.pole_type,
                p.status,
                p.mapping_status,
                p.latitude,
                p.longitude,
                p.source_updated_at
            FROM network_gis.pole p
            WHERE p.transformer_id = :transformer_id
              AND (:division_scope = 'ALL' OR p.division_id = :division_scope)
            ORDER BY p.pole_id ASC
            LIMIT :limit;
        """)
        pole_res = await self.session.execute(
            pole_stmt,
            {
                "transformer_id": actual_transformer_id,
                "division_scope": division_scope,
                "limit": limit,
            },
        )
        pole_rows = pole_res.mappings().all()

        features: List[GeoJSONFeature] = []
        for p in pole_rows:
            lon = float(p["longitude"])
            lat = float(p["latitude"])
            features.append(
                GeoJSONFeature(
                    id=p["pole_id"],
                    geometry=PointGeometry(coordinates=[lon, lat]),
                    properties=PoleProperties(
                        asset_id=p["pole_id"],
                        pole_code=p["pole_code"],
                        division_id=p["division_id"],
                        transformer_id=p["transformer_id"],
                        pole_type=p["pole_type"],
                        status=p["status"],
                        mapping_status=p["mapping_status"],
                        source_updated_at=p["source_updated_at"].isoformat() if hasattr(p["source_updated_at"], "isoformat") else str(p["source_updated_at"]),
                    ).model_dump(),
                )
            )

        metadata = {
            "transformer_id": actual_transformer_id,
            "requested_transformer_id": cleaned_id,
            "transformer_code": dts_row["transformer_code"],
            "division_id": dts_row["division_id"],
            "feeder_id": dts_row["feeder_id"],
            "transformer_status": dts_row["status"],
            "capacity_kva": float(dts_row["capacity_kva"]) if dts_row["capacity_kva"] is not None else None,
            "area_id": dts_row["area_id"],
            "area_name": dts_row["area_name"],
            "total_poles": len(features),
        }

        return GeoJSONFeatureCollection(
            features=features,
            metadata=metadata,
        )

    # -------------------------------------------------------------------------
    # 5. List Authorized Area Boundaries
    # -------------------------------------------------------------------------

    async def list_authorized_areas(self, division_scope: str) -> List[Dict[str, Any]]:
        """List area boundary summaries visible to the caller's division scope."""
        stmt = text("""
            SELECT
                area_id,
                area_name,
                division_id,
                min_latitude,
                max_latitude,
                min_longitude,
                max_longitude,
                center_latitude,
                center_longitude
            FROM network_gis.area_boundary
            WHERE (:division_scope = 'ALL' OR division_id = :division_scope OR division_id = 'ALL')
            ORDER BY area_name ASC;
        """)
        result = await self.session.execute(stmt, {"division_scope": division_scope})
        return [
            {
                "area_id": r["area_id"],
                "area_name": r["area_name"],
                "division_id": r["division_id"],
                "bounding_box": {
                    "min_latitude": float(r["min_latitude"]),
                    "max_latitude": float(r["max_latitude"]),
                    "min_longitude": float(r["min_longitude"]),
                    "max_longitude": float(r["max_longitude"]),
                },
                "center": [float(r["center_longitude"]), float(r["center_latitude"])],
            }
            for r in result.mappings().all()
        ]
