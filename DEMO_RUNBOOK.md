# C2-07 Utility Ontology Engine: Complete Demo & Local Review Runbook

**TechBharat AI CoE Cohort #2 — Final Product Release**  
**Target Repository:** `C2-07-Utility-Ontology-Engine`  
**Branch:** `main`  
**Dataset Scale:** Option A (Representative Visakhapatnam Network, 38,984 entities)

---

## 1. System Requirements & Prerequisites

Ensure the following runtimes and services are available on the host machine:
- **Operating System:** Windows 10/11, macOS, or Linux (Ubuntu 22.04+)
- **Python:** Python 3.11, 3.12, or 3.13 (with `venv` and `pip`)
- **Node.js:** Node.js v18+ or v20+ (with `npm` v9+)
- **PostgreSQL:** PostgreSQL 16 (running locally on port `5432` with PostGIS extensions enabled)
- **Ollama (Local LLM):** Ollama `0.40+` running at `http://localhost:11434` with `qwen3:4b-instruct` pulled (`ollama pull qwen3:4b-instruct`). Minimum ~3 GB free RAM/VRAM recommended for local `4b` model inference (`num_ctx=4096`, `think=false`). Optional offline deterministic fallback is available via `APP_LLM_PROVIDER=mock`.

---

## 2. Environment Configuration

The application uses environment variables loaded from `.env` in the repository root (gitignored).

> **Security Boundary Distinction:**
> - **Local Development Credentials:** Generate your own random local passwords and signing keys in `.env` (or run `.\setup.ps1` to generate them automatically). Never reuse local values in production.
> - **Synthetic Demonstration Data:** All `38,984` grid/consumer rows are synthetic Visakhapatnam demonstration fixtures; zero real consumer PII or live telemetry is used.
> - **Production Secrets:** Production deployments inject strong random credentials via secure environment/Secret Manager variables (`APP_ENV=production` rejects development placeholders).
> - **Reviewer Access Gate:** Live Cloud Run uses a secret `DEMO_ACCESS_CODE` for reviewer authentication (`POST /api/v1/auth/reviewer-session`), never stored in this repository.

Create `.env` from `.env.example` and replace the placeholder tokens (`<LOCAL_DATABASE_PASSWORD>`, `<LOCAL_ADMIN_PASSWORD>`, `<GENERATE_A_RANDOM_LOCAL_JWT_SECRET>`):
```env
# Application Settings
APP_ENV=development
PORT=8000
HOST=0.0.0.0
CORS_ORIGINS=["http://localhost:3000","http://localhost:5173","http://127.0.0.1:3000","http://127.0.0.1:5173"]

# Database Connections (Replace placeholders with your local PostgreSQL role passwords)
DATABASE_URL=postgresql+asyncpg://gateway_app_role:<LOCAL_DATABASE_PASSWORD>@127.0.0.1:5432/utility_ontology_expanded
ADMIN_DATABASE_URL=postgresql+psycopg2://utility_admin_role:<LOCAL_ADMIN_PASSWORD>@127.0.0.1:5432/utility_ontology_expanded

# Authentication (Generate a random >=32-char local secret; never commit .env)
ENABLE_DEMO_AUTH=true
JWT_SECRET_KEY=<GENERATE_A_RANDOM_LOCAL_JWT_SECRET>
JWT_ALGORITHM=HS256
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60

# Natural Language Intent Resolver (Local Ollama with Qwen3 4B Instruct)
APP_LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen3:4b-instruct
OLLAMA_TIMEOUT=45.0
OLLAMA_NUM_CTX=4096
OLLAMA_THINK=false

# GIS Map Tiles
OSM_TILE_URL=https://tile.openstreetmap.org/{z}/{x}/{y}.png
OSM_ATTRIBUTION=&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors
```

> **Note on Staging Isolation:**  
> For running regression unit tests against the baseline staging calibration, point `DATABASE_URL` to `utility_ontology_staging`. For running the full product UI, operational dashboard, and 38,984-entity demonstration, point to `utility_ontology_expanded`.

---

## 3. Database Initialization & Seeding

### Step A: Apply Alembic Schema Migrations
```powershell
# From repository root
.\.venv\Scripts\Activate.ps1
alembic upgrade head
```

### Step B: Populate Calibrated Option A Dataset
The database seeding tool includes a **fail-closed guard** that strictly prevents modifying or reseeding `utility_ontology_staging`. Always seed into an expanded or isolated database (using your `ADMIN_DATABASE_URL` password):
```powershell
python scripts/seed_database.py --scale=expanded --target-db-url="postgresql+psycopg2://utility_admin_role:<LOCAL_ADMIN_PASSWORD>@127.0.0.1:5432/utility_ontology_expanded" --force-reset
```
*Seeding completes deterministically in ~14–19 seconds and produces exactly 38,984 records.*

---

## 4. Launching the Application

### Terminal 1: Backend API Gateway
```powershell
.\.venv\Scripts\Activate.ps1
$env:DATABASE_URL="postgresql+asyncpg://gateway_app_role:<LOCAL_DATABASE_PASSWORD>@127.0.0.1:5432/utility_ontology_expanded"
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```
*Verify readiness at: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) (returns `{"status":"HEALTHY","database_connected":true}`)*

### Terminal 2: Frontend Web Application
```powershell
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```
*Access web interface at: [http://127.0.0.1:5173](http://127.0.0.1:5173)*

---

## 5. Reviewer Demonstration Walkthrough (5 Minutes)

### Stage 1: Operational Console & Real Data Glance Bar
1. Navigate to [http://127.0.0.1:5173](http://127.0.0.1:5173).
2. Observe the persistent **Synthetic Data Notice** at top:
   `DEMO ENVIRONMENT — SYNTHETIC DATA: Assets, consumers, and GIS coordinates are synthetic demonstration fixtures. No live APEPDCL grid data is accessed.`
3. Verify the **Active Identity Card**:
   - Role: `control_room` | Scope: `ALL` | API: `ONLINE`.
4. Observe the **Bottom Glance Bar**:
   - Grid Status: `11kV Feeder In-Service`
   - Active Outages: `70`
   - Restored: `230`
   - Conflicts Detected: `1` (`OUT-CONFLICT-01` / `WO-CONFLICT-01`)
   - Notice: `Phase 1 Read-Only • Dispatches Disabled`.

### Stage 2: Calibrated Grid Dashboard & IEEE 1366 Indices
1. Click the **Grid Dashboard** tab in the navigation bar.
2. Review the **Grid Inventory KPIs** (derived from PostgreSQL):
   - Primary Substations: `4` (33/11 kV)
   - 11 kV Feeders: `20`
   - Distribution Transformers: `300` (11kV / 415V)
   - LT Distribution Poles: `13,501` (`2,700` service tap-off, `10,800` in-line)
   - Consumer Accounts: `12,001`
   - Service Connections: `12,001`
3. Review the **IEEE 1366 Reliability Indices**:
   - SAIFI: `0.981` interruptions/customer/year
   - SAIDI: `115.78` minutes/customer/year (~1.93 hours)
   - CAIDI: `150.12` minutes/interruption (2.50 hours average restoration duration)
   - Notice: Prominent synthetic demonstration disclosure attached.
4. Review the **APERC Tariff Breakdown**:
   - Domestic (Cat I): `8,589`
   - Commercial (Cat II): `2,160`
   - Industrial (Cat III): `739`
   - Agricultural / Gen (Cat IV/V): `513`
5. Review the **PostgreSQL Data Tier & Logical Schema Health**:
   - All 5 schemas (`network_gis`, `cis`, `oms`, `wfm`, `audit`) report `ONLINE` with record counts.
   - Truthful disclosure confirms all operational domains reside in logical schemas in PostgreSQL.

### Stage 3: GIS Spatial Inspection & Real OpenStreetMap Road Corridors
1. Return to the **Operational Console** tab and focus on the Leaflet NetworkMap.
2. Select **Visakhapatnam (City-Wide Overview)** from the locality filter:
   - Observe the metropolitan scope spanning **28.56 km** across Central, North, and South divisions.
   - Observe the **4 Primary 33/11kV Substations** (`SUB-VSP-001` through `SUB-VSP-004`).
   - Observe the **20 Feeder Backbone Routes** rendered in distinct corridor colors.
   - Observe the **Level-of-Detail (LOD)** badge: `City / Locality Overview (LOD 1)`.
   - Evidence screenshot: [`docs/screenshots/09_gis_citywide_overview_osm.png`](docs/screenshots/09_gis_citywide_overview_osm.png).
3. Select **Siripuram (Central)** (or **Kurmannapalem (South)**, **Madhurawada (North)**):
   - Map zooms to the locality corridor view (zoom 15).
   - Observe distribution transformers and feeder routes following actual OpenStreetMap road network geometry (4,341 real road polylines) rather than rectangular grids or radial formulas.
   - Evidence screenshot: [`docs/screenshots/10_gis_locality_corridors_osm.png`](docs/screenshots/10_gis_locality_corridors_osm.png).
4. Click on transformer `DTS-VSP-0001` or an individual asset to drill down:
   - Map zooms to street level (zoom 16+).
   - LOD badge updates to: `Street Inspection (LOD 2)`.
   - Solid blue LT conductor lines trace in-line poles directly along OSM road centerlines (0.04m average deviation).
   - Amber markers and dashed branch lines show service tap-off delivery poles offset 12m laterally into premises.
   - Click any pole (e.g., `POL-VSP-000003` / `P-00003`):
     - Review popup: confirms physical ID, category (`IN_LINE` or `TAP_OFF`), parent transformer, road-snapped coordinates, and division.
   - Evidence screenshot: [`docs/screenshots/11_gis_street_inspection_osm.png`](docs/screenshots/11_gis_street_inspection_osm.png).

### Stage 4: Role-Based Scoping & Boundary Isolation
1. Open the profile dropdown in the top right (currently `Control Room Operator`).
2. Switch to **Field Engineer (North)**:
   - Header claims immediately reflect `field_engineer` scoped to `VISAKHAPATNAM-NORTH`.
   - Grid Dashboard dynamically scopes to North Division:
     `1 Substation`, `6 Feeders`, `90 Transformers`, `4,000 Poles`, `3,600 Consumers`.
3. Try searching Central assets:
   - Notice that cross-division requests are rejected with deterministic HTTP 403.

### Stage 5: 6-Stage Electrical Topology Tree
1. Click the **Topology Explorer** tab.
2. Switch to `Control Room Operator` and inspect consumer `CONS-VSP-0000001`.
3. Observe the complete 6-stage upstream tree:
   `Substation (SUB-VSP-001)` $\to$ `Feeder (FDR-VSP-001)` $\to$ `Transformer (DTS-VSP-0001)` $\to$ `Pole (POL-VSP-000001)` $\to$ `Meter (CONN-VSP-0000001)` $\to$ `Consumer (CONS-VSP-0000001)`.

### Stage 6: Append-Only Governance & Audit Trail
1. Click the **Governance & Audit Trace** tab.
2. Observe all recent interactions logged in `audit.gateway_query_audit_log`.
3. Filter by `PERMIT` or `DENY` to inspect cryptographic JWT claim evaluations and execution latencies.

---

## 6. Automated Verification Commands & Test Reconciliation

### 6.1 Pytest Suite Collection Reconciliation (339 Tests)
The complete backend automated test suite collects and passes **339 tests** across 20 test files (`328` offline/deterministic tests using `MockLLMService` via `tests/conftest.py` isolation + `11` live Qwen gateway integration tests):

| Test Suite / File | Collected Tests | Domain & Scope |
|---|---:|---|
| `tests/test_citywide_gis_distribution.py` | 5 | Real OSM vector snapping, multi-locality coverage, 28.5 km span, 0.04m road proximity |
| `tests/test_conversational_context_awareness.py` | 9 | Context-aware static disclosures, coverage/division explanations, structured contracts |
| `tests/test_conversational_evaluation.py` | 3 | 50-query evaluation suite, 5-persona role matrix, unseen paraphrases |
| `tests/test_conversational_intelligence.py` | 34 | Natural language queries, policy enforcement, multi-role synthesis |
| `tests/test_dashboard_api.py` | 12 | IEEE 1366 reliability indices, role-based division isolation, APERC tariffs |
| `tests/test_e2e_evaluation.py` | 1 | End-to-end evaluation runner across 4 personas |
| `tests/test_expanded_dataset_validation.py` | 13 | 12-category test matrix, geographic bounding, foreign-key integrity |
| `tests/test_health_readiness.py` | 6 | `SELECT 1` DB readiness probe, degraded states, override cleanup |
| `tests/test_mentor_data_package.py` | 10 | Delivery export package validation and schema completeness |
| `tests/test_qwen_ollama_integration.py` | 11 | Live `qwen3:4b-instruct` (`/api/chat`) gateway paraphrases, IDs, feature tools, coreference, multi-step comparisons, Edge Case A/B, F-03–F-06 hardening & Stage 2 NLU checks, RBAC/CS boundaries, GIS actions, fail-closed errors |
| `tests/test_sample_data_export.py` | 4 | CSV/JSON sample data export verification |
| `tests/test_seed_generator_offline.py` | 5 | Offline deterministic seeder generator integrity |
| `tests/test_seed_geography.py` | 12 | Locality bounding, substation assignments, corridor distribution |
| `tests/test_stage1_database.py` | 7 | PostgreSQL schema initialization and connection pool safety |
| `tests/test_stage2_hierarchy.py` | 25 | 6-stage electrical topology traversal and gap detection |
| `tests/test_stage3_gateway.py` | 63 | Gateway router, intent classification, schema validation |
| `tests/test_stage4_gis.py` | 55 | GIS spatial filtering, JWT scoping, GeoJSON serialization |
| `tests/test_stage5_operational.py` | 44 | OMS/WFM conflict detection, outage detail queries, 20-tool registry & data minimization |
| `tests/test_stage6_audit_api.py` | 5 | Append-only audit log querying and parent-child correlation |
| `tests/test_universal_feature_tools.py` | 14 | Feature tools (KPIs, WO, CMP, Directory, Audit, Provenance), CS context sanitization, Edge Case A/B, `VARCHAR(64)` persistence, coreference & bounded 3-step plans, F-03–F-07 hardening, Part 12 walkthrough NLU fixes, plus closure QA root-cause regression checks |
| **Total Collected Tests** | **339** | **100% Passing (Isolated Disposable `utility_ontology_expanded_test` DB)** |

*(Note on test reconciliation: Earlier partial report tables listed 290/295 tests prior to real-world GIS spatial tests, 327 tests prior to Edge Case A/B + `VARCHAR(64)` multi-step audit persistence additions, 338 tests at the initial walkthrough pass, and now **339 tests** (`328` deterministic in `18.75s` + `11` live Qwen in `271.35s`) post-closure-pass.)*

### 6.2 Point-Asset Coordinate Uniqueness Audit
Verified against the live `utility_ontology_expanded` PostgreSQL database:

| Entity Type | Total Rows | Distinct (Latitude, Longitude) | Overlap / Duplicates |
|---|---:|---:|---:|
| Primary Substations | 4 | 4 | 0 |
| Distribution Transformers (DTS) | 300 | 300 | 0 |
| Physical Distribution Poles | 13,501 | 13,501 | 0 |
| **Combined Physical Point Assets** | **13,805** | **13,805** | **0** |

*Note: Coordinate uniqueness strictly applies to the 13,805 coordinate-bearing physical point assets. Non-point operational and relational entities (feeders, consumers, service connections, outages, work orders, complaints, area polygons) rely on relational foreign keys and do not hold individual point coordinates.*

---

## 7. Safety Invariants & Boundary Summary

1. **Zero Operational Writes in Phase 1:** All mutation endpoints, dispatch actions, switching commands, and work order creation forms are strictly disabled.
2. **Authoritative JWT RBAC:** Client headers (`X-Role`, `X-Division`) cannot override cryptographic JWT claims.
3. **Fail-Closed Seeder:** Scripts refuse execution if connected to `utility_ontology_staging`.
4. **Data Minimization:** No customer PII is leaked in dashboard aggregations, conversational explanations, or GIS payloads.
