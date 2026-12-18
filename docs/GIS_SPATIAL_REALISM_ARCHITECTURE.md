# Visakhapatnam Real GIS Spatial Foundation Architecture

**TechBharat AI CoE Cohort #2 — C2-07 Utility Ontology Engine**  
**Component:** Real-World Spatial Geometry & Distribution Network Ingestion  
**Status:** Approved & Implemented Baseline  
**Data Sources:** OpenStreetMap (ODbL 1.0), APEPDCL Operational Statistics, APERC Tariff Standards  

---

## 1. Executive Summary

Previous iterations of the spatial dataset utilized synthetic procedural formulas (initially rectangular coordinate grids, followed by radial feeder corridors around Siripuram). While mathematically continuous, radial generation concentrated infrastructure within a single ~2 km radius and lacked the authenticity of real urban road alignments across Visakhapatnam.

The **Real GIS Spatial Foundation** completely replaces artificial geometry with actual road vector data from **OpenStreetMap (OSM)** across the entire Visakhapatnam metropolitan area. Distribution assets (substations, feeders, distribution transformers, in-line poles, and service tap-offs) are snapped directly onto verified road network centerlines across **six distinct localities** spanning over **28.5 kilometers** from Kurmannapalem in the southwest to Madhurawada in the northeast.

All Option A exact quotas (38,984 database records) and relational hierarchies remain 100% preserved.

---

## 2. City-Wide Spatial Extent & Division Allocations

The infrastructure is distributed across three operational divisions and six municipal localities:

```
                                  [NORTH DIVISION]
                             Madhurawada (45 DTS, 2,000 Poles)
                                            │
                                            ▼
                               MVP Colony (45 DTS, 2,000 Poles)
                                            │
                                            ▼
                                 [CENTRAL DIVISION]
                               Siripuram (45 DTS, 2,000 Poles)
                                            │
                                            ▼
                           Waltair Uplands (45 DTS, 2,001 Poles)
                                            │
                                            ▼
                                  [SOUTH DIVISION]
                                Gajuwaka (60 DTS, 2,750 Poles)
                                            │
                                            ▼
                            Kurmannapalem (60 DTS, 2,750 Poles)
```

### Locality Geographic Bounding & Allocations

| Locality | Division | Latitude Bounds | Longitude Bounds | Substation ID | Feeders | Transformers | Poles (In-line / Tap-off) | Consumers |
|---|---|---|---|---|---:|---:|---:|---:|
| **Siripuram** | Central | [17.7150, 17.7280] | [83.3050, 83.3220] | `SUB-VSP-001` | 3 | 45 | 2,000 (1,600 / 400) | 1,800 |
| **Waltair Uplands** | Central | [17.7200, 17.7330] | [83.3180, 83.3350] | `SUB-VSP-001` | 3 | 45 | 2,001 (1,600 / 401) | 1,801 |
| **Madhurawada** | North | [17.7950, 17.8200] | [83.3450, 83.3700] | `SUB-VSP-002` | 3 | 45 | 2,000 (1,600 / 400) | 1,800 |
| **MVP Colony** | North | [17.7380, 17.7550] | [83.3280, 83.3480] | `SUB-VSP-002` | 3 | 45 | 2,000 (1,600 / 400) | 1,800 |
| **Gajuwaka** | South | [17.6850, 17.7050] | [83.2050, 83.2280] | `SUB-VSP-003` | 4 | 60 | 2,750 (2,200 / 550) | 2,400 |
| **Kurmannapalem** | South | [17.6700, 17.6900] | [83.1500, 83.1750] | `SUB-VSP-004` | 4 | 60 | 2,750 (2,200 / 550) | 2,400 |
| **Total** | **3 Divisions** | **[17.670, 17.820]** | **[83.150, 83.370]** | **4 Substations** | **20** | **300** | **13,501** | **12,001** |

- **North-South Extent:** 16.64 km
- **Diagonal Spatial Span:** **28.56 km**
- **Substations:**
  - `SUB-VSP-001`: Siripuram 33/11kV Substation (`17.721500°N, 83.313500°E`)
  - `SUB-VSP-002`: Madhurawada 33/11kV Substation (`17.807500°N, 83.357500°E`)
  - `SUB-VSP-003`: Gajuwaka 33/11kV Substation (`17.695000°N, 83.216500°E`)
  - `SUB-VSP-004`: Kurmannapalem 33/11kV Substation (`17.680000°N, 83.162500°E`)

---

## 3. Road Vector Acquisition & Licensing Compliance

Road centerlines were acquired from OpenStreetMap using the Overpass API query pipeline in `scripts/acquire_osm_roads.py`.

### Road Classification Filter
To capture realistic electrical distribution rights-of-way, road ways were filtered to:
- `highway = primary` (major arterial distribution corridors)
- `highway = secondary` (sub-arterial corridors)
- `highway = tertiary` (neighborhood feeder corridors)
- `highway = residential` (urban residential distribution streets)
- `highway = living_street` / `unclassified` (local distribution corridors)

### Dataset Metrics
- **Total Road Segments:** 4,341 polyline ways
- **Total Ingested Road Length:** 822.63 kilometers
- **Storage Location:** `backend/app/data/osm_roads_visakhapatnam.json`
- **License & Provenance:** Open Data Commons Open Database License (ODbL 1.0). Attribution displayed in the map UI and provenance registry:
  `Map data © OpenStreetMap contributors, ODbL 1.0`

---

## 4. Geometric & Spatial Engineering Pipeline

The network synthesis engine (`RoadSnappedNetworkBuilder` in `scripts/seed_database.py`) executes five mathematical stages:

### 4.1 Metric Coordinate Projection
Geographic coordinates (WGS84 `EPSG:4326`) are projected to planar metric coordinates using **UTM Zone 44N** (`EPSG:32644`), which covers the East Coast of India:
$$x, y = \text{Project}_{\text{UTM44N}}(\text{lon}, \text{lat})$$
All Euclidean distances, linear interpolations, and perpendicular offsets are calculated in true meters, eliminating longitude-dependent degree distortion.

### 4.2 Strict Bounding Polygon Clipping
OSM roads frequently extend beyond municipal bounds. Clamping coordinates directly to bounding box edges created artificial corner accumulations and perpendicular offset errors.
The generator constructs a `shapely.geometry.Polygon` for each locality and intersects road polylines:
$$\text{ClippedRoads} = \text{Roads} \cap \text{LocalityPolygon}$$
Only segments completely internal to the locality are used, guaranteeing zero border-clamping artifacts.

### 4.3 Centerline In-Line Pole Placement
In-line poles (`POL-*-INLINE`) are spaced along the road centerlines at exact **35-meter spans** using parameterized linear interpolation along `shapely.geometry.LineString`:
$$\text{Point}(d) = \text{line.interpolate}(d), \quad d \in [0, \text{length}], \quad \Delta d = 35\text{ m}$$
Average measured distance from in-line poles to the nearest OSM road centerline is **0.04 meters**.

### 4.4 Perpendicular Lateral Tap-Off Placement
Service tap-off poles (`POL-*-TAPOFF`) represent poles that branch off distribution mains to deliver service to customer premises.
For an in-line pole at coordinate $(x_0, y_0)$ with tangent direction vector $\vec{v} = (dx, dy)$:
1. The unit normal vector is computed:
   $$\hat{n} = \left(-\frac{dy}{\|\vec{v}\|}, \frac{dx}{\|\vec{v}\|}\right)$$
2. The tap-off position is offset laterally by **12 meters** into the premises side of the street:
   $$\vec{P}_{\text{tapoff}} = \vec{P}_{\text{inline}} \pm 12 \cdot \hat{n}$$
3. The coordinate is projected back to WGS84 and micro-jittered to guarantee uniqueness.

### 4.5 Zero-Collision Deduplication Guarantee
To ensure PostGIS indexing integrity and deterministic spatial lookups:
- All 13,805 point assets (4 substations, 300 transformers, 13,501 poles) are tracked in a coordinate quantization registry with micro-degree precision ($10^{-6}$ degrees $\approx 0.11$ meters).
- Any collision triggers an automatic 0.3m orthogonal push along the road normal until a vacant cell is found.
- **SQL Verification Result:** 13,805 distinct coordinates across 13,805 rows (0 collisions).

---

## 5. Quantitative Spatial Validation

The implementation is verified by the automated test suite `tests/test_citywide_gis_distribution.py`:

```powershell
pytest tests/test_citywide_gis_distribution.py -v
```

### Results Matrix

| Metric | Target / Requirement | Measured Value | Status |
|---|---|---|:---:|
| **City-Wide North-South Span** | $\ge 15.0$ km | **16.64 km** | PASSED |
| **Total Spatial Diagonal Span** | $\ge 20.0$ km | **28.56 km** | PASSED |
| **Multi-Locality Asset Distribution** | Assets in all 6 localities | **6 of 6 localities populated** | PASSED |
| **In-Line Pole Road Proximity** | Average distance $< 10.0$ m | **0.04 m** | PASSED |
| **Point-Asset Coordinate Uniqueness** | 100% distinct (0 duplicates) | **13,805 / 13,805 distinct (0 duplicates)** | PASSED |
| **Option A Total Record Quota** | Exactly 38,984 rows | **38,984 rows** | PASSED |

---

## 6. Frontend Visual Hierarchy & Level-of-Detail (LOD)

The React Leaflet visualization (`frontend/src/components/NetworkMap.tsx`) provides seamless inspection from metropolitan scale down to individual pole hardware:

```
[Zoom 10 - 13: LOD 1 — City & Locality Overview]
  • 4 Substation Hubs (33/11kV markers with power icon)
  • 20 Feeder Backbone Routes (Distinct color-coded corridor paths)
  • 300 Distribution Transformers (11kV / 415V markers)
  • Dynamic badge: "City / Locality Overview (LOD 1)"

[Zoom 14 - 18+: LOD 2 — Street Inspection]
  • In-Line Distribution Poles (35m road centerline markers)
  • Service Tap-Off Poles (12m amber offset markers)
  • Blue Solid LT Conductor Lines
  • Amber Dashed Service Drop Branch Lines
  • Interactive Click Popup with full ontology properties
  • Dynamic badge: "Street Inspection (LOD 2)"
```

### Locality Selection & Center Coordinates
The user interface includes quick-zoom navigation presets in `#area-select`:
- **Visakhapatnam (City-Wide Overview):** Center `[17.740, 83.260]`, Zoom `11`
- **Siripuram (Central):** Center `[17.7215, 83.3135]`, Zoom `15`
- **Waltair Uplands (Central):** Center `[17.7265, 83.3265]`, Zoom `15`
- **Madhurawada (North):** Center `[17.8075, 83.3575]`, Zoom `15`
- **MVP Colony (North):** Center `[17.7465, 83.3380]`, Zoom `15`
- **Gajuwaka (South):** Center `[17.6950, 83.2165]`, Zoom `15`
- **Kurmannapalem (South):** Center `[17.6800, 83.1625]`, Zoom `15`

---

## 7. Photographic Demonstration Evidence

| Screenshot ID | Description | Location in Repo |
|---|---|---|
| `09_gis_citywide_overview_osm.png` | City-Wide Overview: 4 substations, 20 feeder corridors, and 300 transformers across 28.5 km | `docs/screenshots/09_gis_citywide_overview_osm.png` |
| `10_gis_locality_corridors_osm.png` | Locality Exploration: Siripuram road-aligned corridors with distinct feeder colors | `docs/screenshots/10_gis_locality_corridors_osm.png` |
| `11_gis_street_inspection_osm.png` | Street Inspection: Road-snapped poles, conductors, tap-off service drops, and popup inspector | `docs/screenshots/11_gis_street_inspection_osm.png` |

---

## 8. Summary of Preserved Invariants

1. **Database Isolation:** `utility_ontology_staging` remains completely untouched. All expanded GIS operations reside exclusively in `utility_ontology_expanded`.
2. **Untracked Directories:** `data/` and `deliverables/` remain strictly untouched and untracked.
3. **Phase 1 Read-Only:** All spatial and ontology queries remain strictly read-only.
4. **Authoritative JWT Scoping:** Division-level scoping enforced by backend cryptography (`field_engineer` to North Division, `customer_service` to Central, `control_room` to Circle-wide).
