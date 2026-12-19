# C2-07 Utility Ontology Engine

**Governed Natural-Language Operational Intelligence & Deterministic LLM Gateway for Electrical Distribution Networks**

**Live Demo:** **[`https://c207-utility-engine-fiju2mb3ma-el.a.run.app`](https://c207-utility-engine-fiju2mb3ma-el.a.run.app)** *(Production Cloud Run — requires TechBharat Reviewer Access Code; see [Live Deployment & Access](#15-deployment-architecture--live-status))*

> **SYNTHETIC DEMONSTRATION NOTICE:**  
> All substations, 11 kV feeders, distribution transformers (DTS), poles, consumers, service connections, geographic coordinates, outages, work orders, and complaints in this project are **synthetic demonstration data** calibrated to public aggregate utility statistics (**APEPDCL FY2023-24** and **APERC FY2024-25**) for a simulated **Visakhapatnam** distribution network. **No live APEPDCL grid telemetry, SCADA feeds, or real consumer PII are accessed.**

---

## Demo Video

> **[Demo Video — Coming Soon / Placeholder]**  
> *The final narrated walkthrough video is being prepared and will be linked here once published (`<YOUTUBE_OR_DEMO_VIDEO_URL>`).*

---

## 1. The Utility Infrastructure Problem

Electric distribution utilities rely on siloed operational systems that rarely share a common structural context cleanly for conversational or cross-domain analysis:

- **Customer Information System (CIS):** Consumer billing accounts, revenue meters, service drops, tariff categories, and customer complaints.
- **Geographic Information System (GIS):** Spatial asset coordinates, corridor geometry, 33/11 kV substations, 11 kV feeders, distribution transformers, and low-tension poles.
- **Outage Management System (OMS):** Active and restored outage incidents, cause codes, and timestamps.
- **Workforce Management (WFM):** Field crew dispatches, maintenance work orders, and repair statuses.

Operations engineers, customer service representatives, and auditors frequently spend manual effort cross-referencing disconnected IDs—and face operational risks if probabilistic LLMs generate raw SQL, hallucinate grid topology, invent restoration ETAs, expose PII, or leak data across geographic divisions.

---

## 2. Project Objectives & Proposed Solution

Developed under the **TechBharat AI CoE (Cohort #2)** program, **C2-07 Utility Ontology Engine** connects physical grid topology (`Substation -> 11 kV Feeder -> Distribution Transformer -> Pole -> Service Connection -> Consumer`) with operational OMS, WFM, CIS, and Audit schemas inside one structured **PostgreSQL 16 ontology** and exposes it through a **policy-enforced, read-only LLM Gateway**:

1. **Eliminate LLM SQL Generation:** Models emit constrained structured JSON intent frames (`responseJsonSchema`) only—never SQL, code, or direct database queries.
2. **Enforce Deterministic Authorization:** Every call passes through a gateway `PolicyEngine` validating cryptographically signed JWT claims (`role`, `division_scope`), strict Pydantic tool parameter schemas (`extra="forbid"`), division boundaries, and read-only rules before parameterized SQL executes.
3. **Preserve Auditability & Truthfulness:** Parent gateway requests and child tool executions are logged to `audit.gateway_query_audit_log` and `audit.tool_execution_trace`. Missing restoration ETAs remain explicitly marked **unpublished**, OMS/WFM record conflicts (`OMS=RESTORED` vs. `WFM=REPAIRING`) are surfaced transparently, and live SCADA/telemetry requests fail cleanly.

---

## 3. Key Capabilities & Representative User Queries

- **19 Role-Gated Operational Views:** Control Room (`Grid Dashboard`, `Operational Console`, `Topology Explorer`, `Governance & Audit Trace`), Field Engineer North & South (`Field Overview` with **My Assigned Coverage**, `Local GIS`, `Asset Topology`, `Work Orders (Read-Only)`), Customer Service (`Customer Lookup`, `Complaint History`, `Consumer Directory`, `Supply Path`), and Regulatory / Compliance Auditor (`Audit Overview`, `Access Governance`, `Data Provenance`).
- **6-Stage Upstream & Downstream Ontology Traversal:** Traces exact connected lineage from revenue meter / consumer up to feeding substation and down to individual poles/customers.
- **Interactive Spatial GIS Map:** Street-level Leaflet + OpenStreetMap visualization across Visakhapatnam divisions with bounding-box spatial filters and LOD markers.
- **Synthetic IEEE 1366 Reliability Indices & Cross-System Conflict Detection:** Computes SAIFI/SAIDI/CAIDI demonstration indices on simulated outage intervals and surfaces contradictory OMS vs. WFM statuses.

### Representative Natural-Language Queries

| Persona | Representative Prompt | Governed Behavior |
| :--- | :--- | :--- |
| **Control Room Operator** | *"Summarize grid KPIs and SAIFI/SAIDI."* | Invokes `get_dashboard_kpis`, returns verified counts and synthetic IEEE 1366 benchmarks. |
| **Control Room Operator** | *"What poles are connected to transformer 0129?"* | Resolves `TR-0129` -> `DTS-VSP-0129`, executes `get_poles_by_transformer`, highlights markers on GIS map. |
| **Customer Service Agent** | *"Show open complaints in Siripuram."* | Calls `get_complaint_details` under 9-tool allowlist; masks consumer phones and redacts GIS coordinates. |
| **Field Engineer (North)** | *"Show open work orders in North"* vs. *"Inspect transformer DTS-VSP-0051"* | North `WO-*` succeeds (`VISAKHAPATNAM-NORTH`); Central `DTS-VSP-0051` triggers deterministic **`HTTP 403` / `DENY`** division violation. |
| **Field Engineer (South)** | *"Inspect work order WO-VSP-0191 and its linked outage."* | Returns South `WO-VSP-0191`, `OUT-VSP-ACT-0193`, `TR-0182`, `CREW-SOUTH-02` (`REPAIRING`), and honest **`ETA Unpublished`**. |
| **Compliance / Regulatory Auditor** | *"Show recent failed queries and inspect parent request trace."* | Executes `get_audit_analytics` across `audit` tables, keeping denied/503/403 traces distinct without masking failures. |

---

## 4. Visual Demonstrations (Verified Screenshots)

| Landing Portal & Connected Schema Scale | Grid Dashboard & Synthetic Reliability KPIs |
| :---: | :---: |
| ![Public Landing Page](docs/screenshots/01_public_landing_page.png) | ![Grid Dashboard Metrics](docs/screenshots/14_grid_dashboard_metrics.png) |

| 6-Stage Network Topology Explorer | Visakhapatnam Spatial GIS Filter (Leaflet + OSM) |
| :---: | :---: |
| ![Topology Explorer](docs/screenshots/05_topology_explorer.png) | ![GIS Corridors Map](docs/screenshots/10_gis_locality_corridors_osm.png) |

| Governance Audit Trail & Cross-Division `DENY` Evidence |
| :---: |
| ![Governance Audit Trace Viewer](docs/screenshots/17_audit_trace_viewer.png) |

---

## 5. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend & Gateway** | Python (`3.11+` / `3.13` in container), FastAPI, Uvicorn, SQLAlchemy 2 (Async `asyncpg` + Sync `psycopg2`), Alembic, Pydantic v2, `pydantic-settings`, `pyjwt[crypto]`, `httpx` |
| **Database** | PostgreSQL 16 (5 logical schemas + separate runtime `gateway_app_role` vs. admin `utility_admin_role`) |
| **LLM Inference Providers** | **Production (Cloud Run):** Google Gemini REST (`gemini-3.5-flash-lite`) · **Local Default:** Ollama (`qwen3:4b-instruct`) · **Optional Cloud:** Mistral (`mistral-small-2603`) · **Offline / CI:** `MockLLMService` |
| **Frontend Portal** | React 18, TypeScript 5.5, Vite 5.4, Tailwind CSS 3.4, Leaflet + `react-leaflet` (OpenStreetMap tiles) |
| **Testing & QA** | Pytest, `pytest-asyncio`, Vitest (`jsdom`, `@testing-library/react`), TypeScript (`tsc --noEmit`) |
| **Cloud Infrastructure** | Google Cloud Run, Cloud SQL for PostgreSQL 16, Artifact Registry, Google Secret Manager |

---

## 6. System Architecture

```mermaid
flowchart TD
    subgraph UI ["Frontend Portal (React 18 + TypeScript + Tailwind + Leaflet)"]
        UI_Gate["Landing Page & Reviewer Access Gate"]
        UI_Workspaces["Role Workspaces & 19 Operational Views"]
        UI_Chat["Persistent AI Assistant & Structured Evidence Cards"]
        UI_Audit["Governance & Audit Trace Viewer"]
    end

    subgraph GW ["FastAPI Backend & LLM Gateway"]
        Auth["Server-Authoritative JWT Auth + Rate Limiting"]
        USUE["Semantic Understanding Engine & Entity Resolver"]
        Policy["PolicyEngine (RBAC, Tool Allowlists, Division Scope, Read-Only)"]
        Tools["Parameterized Read-Only Tool Registry (21 Tools / 9 CS / 18 FE)"]
    end

    subgraph LLM ["Pluggable LLM Inference"]
        Gemini["Cloud Run: Google Gemini REST (gemini-3.5-flash-lite)"]
        Ollama["Local Default: Ollama (qwen3:4b-instruct)"]
        Mock["Offline / CI: MockLLMService"]
    end

    subgraph DB ["PostgreSQL 16 (5 Logical Schemas in 1 DB)"]
        S_GIS["network_gis (area_boundary, substation, feeder, transformer, pole)"]
        S_CIS["cis (consumer, service_connection, complaint)"]
        S_OMS["oms (outage)"]
        S_WFM["wfm (work_order)"]
        S_AUD["audit (gateway_query_audit_log, tool_execution_trace)"]
    end

    UI --> Auth
    Auth --> USUE
    USUE <--> LLM
    USUE --> Policy
    Policy -->|PERMIT| Tools
    Policy -->|DENY| S_AUD
    Tools --> DB
    Tools --> S_AUD
    DB --> UI
```

---

## 7. AI Gateway, Tool Registry & Policy Engine

Every natural-language request sent to `POST /api/v1/gateway/query` passes through a deterministic server-controlled pipeline (`backend/app/gateway/`):

1. **Identity Authority (`core/auth.py`):** Extracts `sub`, `role`, and `division_scope` exclusively from the HMAC-SHA256 JWT. Forged client headers or body overrides are ignored.
2. **Semantic Understanding & Entity Resolution (`semantic_engine.py`, `entity_resolver.py`):** Maps user phrasing into a bounded semantic frame (`SemanticFrame`) and structured tool arguments (bounded up to `<= 3` chained tool steps for compound requests). Refuse/unsupported operational actions (e.g., *"open breaker"*, *"dispatch crew"*, *"run SQL"*) never execute writes.
3. **Deterministic Policy Evaluation (`policy_engine.py`):** Checks role tool allowlists, strict Pydantic schemas (`extra="forbid"`), division boundaries (`VISAKHAPATNAM-NORTH` / `VISAKHAPATNAM-SOUTH`), and read-only constraints.
4. **Parameterized Tool Execution (`tool_registry.py`, `feature_tools.py`):** Executes audited SQLAlchemy queries through `gateway_app_role` and returns structured cards, UI sync actions, and verifiable source IDs.
5. **Dual-Level Audit Logging (`audit.gateway_query_audit_log`, `audit.tool_execution_trace`):** Logs parent request decisions (`PERMIT` / `DENY`, status, error sanitization) and every child tool step.

---

## 8. Available Utility Tools (`21` Whitelisted Read-Only Tools)

| Category | Tool Name | Purpose |
| :--- | :--- | :--- |
| **Topology & Hierarchy** | `get_consumer_upstream_hierarchy` | Trace 6-stage path from consumer meter up to origin substation |
| | `get_transformer_hierarchy` | Upstream & downstream traversal for a distribution transformer |
| | `get_substation_downstream_tree` | Feeder corridors, DTS, poles, and consumer counts under a substation |
| | `get_feeder_downstream_tree` | Downstream transformers, poles, and consumer counts under a feeder |
| | `get_pole_connected_consumers` | List consumer connections mapped to a physical LT pole |
| | `get_poles_by_transformer` | Query coordinate-enabled poles attached to a DTS |
| **Spatial & Assets (GIS)** | `search_assets_by_geographic_area` | Locate coordinate-enabled transformers & substations by locality |
| | `get_pole_details` | Physical attributes & GIS coordinates of a distribution pole |
| | `get_transformer_details` | Capacity (kVA), status, feeder, division & coordinates for a DTS |
| | `count_utility_entities` | Parameterized entity counts by type, division, or locality |
| **Outages, Work Orders & KPIs** | `get_consumer_outage_status` | Correlate consumer supply path with OMS active outages |
| | `get_outage_details` | Outage metadata, timestamps & OMS/WFM conflict context |
| | `get_outage_affected_transformers` | Distinct transformers affected by division outages |
| | `get_outage_breakdown` | Comparative active vs. restored outage breakdowns across divisions |
| | `get_work_order_details` | Read-only WFM maintenance work orders & assigned crew states |
| | `get_dashboard_kpis` | Live PostgreSQL inventory KPIs, disturbance counts & synthetic IEEE 1366 indices |
| **Customer Operations** | `get_complaint_details` | Read-only CIS customer complaint dockets & locality summaries |
| | `search_consumer_directory` | Filter consumers by ID, locality, connection state, or outage condition |
| **Governance & Provenance** | `lookup_session_permissions` | Authoritative caller role, scope, and permitted tool allowlist |
| | `get_audit_analytics` | Audit log summaries, denials (`HTTP 403`), and parent/child traces |
| | `get_system_provenance` | PostgreSQL 16 schema row counts across all 5 logical schemas |

---

## 9. RBAC, Division Isolation, PII Rules & Audit Security

| Operational Role | Division Scope | Tool Allowlist | Key Enforcement Guardrails |
| :--- | :--- | :---: | :--- |
| **`control_room`** (`control_room_operator`) | `ALL` | `21 / 21` | Full circle-wide read visibility across GIS, topology, OMS, WFM, CIS, and audit |
| **`field_engineer`** (`field_engineer_north` / `_south`) | `VISAKHAPATNAM-NORTH` or `VISAKHAPATNAM-SOUTH` | `18 / 21` | Cross-division asset lookups return **`HTTP 403`** / **`DENY`**; read-only work orders (no crew dispatch) |
| **`customer_service`** (`customer_service_agent`) | `ALL` | `9 / 21` | Phones masked (`+91-XX...`); physical GIS coordinates, poles, work orders, and audit tools denied |
| **`auditor`** (`compliance_auditor` / `regulatory_auditor` UI profiles) | `ALL` | `21 / 21` | Full read-only governance, `HTTP 403` / `503` trace inspection, zero operational mutations |

> *Note:* Authentication exposes **6 predefined server-side persona entries** (matching the UI dropdown: `Control Room Operator`, `Customer Service Agent`, `Field Engineer (North Division)`, `Field Engineer (South Division)`, `Compliance Auditor`, and `Regulatory Auditor`, where the two auditor profiles share the read-only `auditor` role). At the database tier, PostgreSQL grants `gateway_app_role` `SELECT` on `network_gis`, `cis`, `oms`, `wfm`, and `SELECT`/`INSERT` only on `audit` tables (updates/deletes revoked).

---

## 10. Synthetic Dataset Description

The database uses **one synthetic dataset (`scale=expanded`, `38,984` core domain rows)** across 5 logical schemas (`network_gis`, `cis`, `oms`, `wfm`, `audit`), representing a road-snapped Visakhapatnam urban grid model across Central (`Siripuram`, `Waltair Uplands`), North (`Madhurawada`, `MVP Colony`), and South (`Gajuwaka`, `Kurmannapalem`) zones:

- `network_gis`: `area_boundary` (`7`), `substation` (`4`), `feeder` (`20`), `transformer` (`300`), `pole` (`13,501`)
- `cis`: `consumer` (`12,001`), `service_connection` (`12,001`), `complaint` (`550`)
- `oms`: `outage` (`300`)
- `wfm`: `work_order` (`300`)
- `audit`: `gateway_query_audit_log`, `tool_execution_trace`

Sample exported snapshots and data dictionary documentation are committed in `data/sample_exports/` for inspection without running PostgreSQL.

---

## 11. Local Setup & Installation

### Option A: Automated Windows PowerShell Setup (Recommended on Windows)
Prerequisites: **Python 3.11+**, **Node.js 18+**, and **PostgreSQL 16**.

```powershell
git clone https://github.com/vincentjmd/C2-07-Utility-Ontology-Engine.git
cd C2-07-Utility-Ontology-Engine

# Inspect what setup will configure, then run setup
.\setup.ps1 -DryRun
.\setup.ps1

# Start PostgreSQL, FastAPI (:8000), and Vite frontend (:5173)
.\start.ps1

# Stop services cleanly
.\stop.ps1
```

### Option B: Manual Setup (Cross-Platform)
```powershell
# 1. Python virtual environment & dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure environment variables (or run .\setup.ps1 to generate random local values)
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
# Replace <LOCAL_DATABASE_PASSWORD>, <LOCAL_ADMIN_PASSWORD>, and <GENERATE_A_RANDOM_LOCAL_JWT_SECRET> in .env

# 3. Initialize database roles with matching local passwords, run migrations, and seed dataset (Section 13)
psql -U postgres -h 127.0.0.1 -p 5432 -v app_pw="<LOCAL_DATABASE_PASSWORD>" -v admin_pw="<LOCAL_ADMIN_PASSWORD>" -f scripts/init_database.sql
alembic upgrade head
python -m scripts.seed_database --scale=expanded

# 4. Run Backend (FastAPI) & Frontend (Vite) in separate terminals
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
cd frontend; npm install; npm run dev
```

Access locally: Frontend `http://127.0.0.1:5173` · Backend Health `http://127.0.0.1:8000/health` · OpenAPI Docs `http://127.0.0.1:8000/docs`.

> **Note on `docker-compose.yml`:** The root `docker-compose.yml` provides a local-only Compose profile requiring `POSTGRES_PASSWORD` and `JWT_SECRET_KEY` in your `.env` (no hardcoded credentials). For full Windows automation or production parity, prefer the native setup above or the root single-container `Dockerfile`.

---

## 12. Environment Configuration (`.env.example` & `frontend/.env.example`)

Copy `.env.example` to `.env` (gitignored) and `frontend/.env.example` to `frontend/.env` (gitignored). `.\setup.ps1` populates `.env` with randomly generated local credentials automatically. Never commit `.env` or real keys.

> **Security & Environment Separation:**
> - **Local Development Credentials:** Developer-supplied (or `.\setup.ps1`-generated) PostgreSQL passwords and local JWT keys in `.env` are valid only when `APP_ENV=development`.
> - **Synthetic Demonstration Data:** All `38,984` domain rows are synthetic Visakhapatnam grid/consumer models, never live utility or customer PII.
> - **Production Secrets:** Managed cloud deployments inject real secrets (`DATABASE_URL`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`, `DEMO_ACCESS_CODE`) through Google Secret Manager; `APP_ENV=production` rejects development placeholders automatically.
> - **Reviewer Access Gate:** Live Cloud Run requires a non-public `DEMO_ACCESS_CODE` via `POST /api/v1/auth/reviewer-session`; this code is never committed or documented in the repository.

| Variable | Default / Safe Placeholder | Purpose |
| :--- | :--- | :--- |
| `APP_ENV` | `development` | Enables local demo auth; `production` disables `/demo-session` (`404`) & enables rate limiting |
| `DATABASE_URL` | `postgresql+asyncpg://gateway_app_role:<LOCAL_DATABASE_PASSWORD>@127.0.0.1:5432/utility_ontology_db` | Least-privilege async runtime role |
| `ADMIN_DATABASE_URL` | `postgresql+psycopg2://utility_admin_role:<LOCAL_ADMIN_PASSWORD>@127.0.0.1:5432/utility_ontology_db` | Admin role used only by Alembic migrations & seed script |
| `ENABLE_DEMO_AUTH` | `true` | Local demo login toggle (automatically forced `false` in `production`) |
| `DEMO_ACCESS_CODE` | `""` (empty locally; `>=12` chars in prod) | Production reviewer passcode gate (`POST /api/v1/auth/reviewer-session`) |
| `JWT_SECRET_KEY` | `<GENERATE_A_RANDOM_LOCAL_JWT_SECRET>` | Must be `>=32` strong random characters without dev markers in production |
| `APP_LLM_PROVIDER` | `ollama` (`mock` \| `ollama` \| `mistral` \| `gemini`) | Active LLM backend (`ollama` runs local `qwen3:4b-instruct`; `gemini` uses `GEMINI_API_KEY`) |
| `GEMINI_API_KEY` | `""` | Google Gemini REST key (set via Secret Manager in Cloud Run) |
| `VITE_API_BASE_URL` | `""` (same-origin on Cloud Run; optional `http://127.0.0.1:8000` locally) | Frontend API base URL |

---

## 13. Database Setup & Seeding

1. **Create database & split roles (`utility_admin_role`, `gateway_app_role`) using your local passwords from `.env`:**
   ```powershell
   psql -U postgres -h 127.0.0.1 -p 5432 -v app_pw="<LOCAL_DATABASE_PASSWORD>" -v admin_pw="<LOCAL_ADMIN_PASSWORD>" -f scripts/init_database.sql
   ```
2. **Apply Alembic schema migrations (`001_initial_schemas`, `002_role_permissions`):**
   ```powershell
   alembic upgrade head
   ```
3. **Seed synthetic utility graph (`--scale=expanded` -> `38,984` domain rows):**
   ```powershell
   python -m scripts.seed_database --scale=expanded
   ```
   *(Supports `--scale=test`, `--scale=demo`, `--scale=expanded`, and `--scale=mentor_full`. Includes a fail-closed guard blocking accidental writes to `utility_ontology_staging` unless explicitly authorized.)*

---

## 14. Testing Instructions & Verified Test Results

All checks below were executed directly from this public-release directory against an isolated PostgreSQL 16 test database (`utility_ontology_expanded_test` on `127.0.0.1:15432`, seeded with `38,984` synthetic rows) with `APP_LLM_PROVIDER=mock`, leaving persistent databases and live Cloud Run untouched:

### Frontend Tests, TypeScript & Build (`frontend/`)
```powershell
cd frontend
npx vitest run
npx tsc --noEmit
npm run build
```
*(Run `npm run build` before running `test_cloudrun_deployment_security.py` so `frontend/dist/` exists for the single-container SPA serving check.)*

- **Vitest:** **`17 / 17` test files passed (`109 / 109` tests)** (`12.64 s`)
- **TypeScript (`tsc --noEmit`):** **Passed (`0` errors)**
- **Production Bundle (`vite build`):** **Passed (`dist/assets/index-2lUjqElI.js` `851.86 kB`, `9.41 s`)**

### Backend Regression Suites (Isolated PostgreSQL Test DB)
Set both `DATABASE_URL` and `ADMIN_DATABASE_URL` to your isolated test database before running `pytest` (enforced by `tests/conftest.py`):

```powershell
# Targeted 9-module Cloud Run / Semantic / Filter regression suite
pytest tests/test_negated_outage_consumer_filters.py tests/test_universal_feature_tools.py tests/test_usue_focused_updates.py tests/test_range_queries.py tests/test_semantic_remediation_suite.py tests/test_stage5_operational.py tests/test_gemini_provider.py tests/test_field_engineer_coverage.py tests/test_cloudrun_deployment_security.py -m "not gemini_live and not ollama_live" -q

# Full deterministic collection (excluding live external Ollama / Gemini suites)
pytest -m "not ollama_live and not gemini_live" -q --tb=short
```
- **Targeted 9-Module Suite:** **`118` passed, `0` failed** (`3` live LLM tests deselected, `28.96 s`)
- **Full Deterministic Suite (`451` collected, `19` live LLM tests deselected):** **`422` passed, `0` failed, `10` skipped** (`86.59 s`)
  - All `18` dataset & spatial-realism checks (`test_citywide_gis_distribution.py`, `test_expanded_dataset_validation.py`) pass cleanly using the configured isolated test database.
  - `2` public-release sample export & migration security checks in `tests/test_mentor_data_package.py` pass; the `10` checks targeting the excluded internal mentor-delivery archive (`deliverables/C2-07_Mentor_Data_Delivery_20261121`) report as explicitly skipped.

---

## 15. Deployment Architecture & Live Status

- **Cloud Hosting:** Single-service Google Cloud Run deployment (public HTTPS ingress)
- **Live URL:** `https://c207-utility-engine-fiju2mb3ma-el.a.run.app`
- **Container Packaging:** Single-service multi-stage `Dockerfile` (Node 20 builds React SPA -> Python 3.13 slim + Uvicorn serves static SPA + `/api/*` + `/health` on `$PORT=8080`).
- **Managed Services:** Managed Cloud SQL PostgreSQL 16 (`gateway_app_role`), Google Secret Manager runtime credentials (`GEMINI_API_KEY`, `DATABASE_URL`, `JWT_SECRET_KEY`, `DEMO_ACCESS_CODE`), Google Gemini REST API (`gemini-3.5-flash-lite`), and per-IP rate limiting + reviewer passcode gate.
- **Verified Live Checks:** `GET /health` -> `HTTP 200` (`database: connected`), `GET /api/v1/auth/session-mode` -> `HTTP 200` (`app_env: production`, `demo_auth_enabled: false`, `reviewer_gate_enabled: true`, `requires_access_code: true`), `GET /api/v1/auth/demo-profiles` -> `HTTP 404`, `POST /api/v1/auth/reviewer-session` (empty code) -> `HTTP 401`.
- **Deployed vs. Repository Parity Notice:** The currently live `:v2` Cloud Run service (`Last-Modified: Wed, 16 Dec 2026 06:23:05 GMT`) predates the final Consumer Directory negated-outage filter fix included in this repository (verified locally in `tests/test_negated_outage_consumer_filters.py` and Vitest).

---

## 16. Project Limitations & Future Scope

1. **Read-Only Phase 1 Scope:** Crew dispatch (`wfm`), switching operations, and complaint mutations are intentionally blocked.
2. **Synthetic Data Only:** Grid assets, reliability metrics, and consumers are synthetic demonstration records—zero live SCADA/AMI telemetry or real customer records.
3. **Known Multi-Turn / Edge-Case NLU Limitations:** Under live Gemini evaluation, follow-up work-order outage ID coreference (`A8`), division exclusion after comparison (`C17`), compound 3-entity Field Engineer requests (`D19`), and partial-digit directory searches (`E_SETUP`/`E22`) exhibit remaining edge cases.
4. **Excluded Internal Deliverable Checks:** `10` checks in `tests/test_mentor_data_package.py` inspect an internal-only mentor delivery archive omitted from the public repository and report as explicitly skipped unless that archive is present locally.
5. **Future Roadmap:** Live Cloud Run `:v3` rollout for the negated-outage fix, OIDC/SSO identity integration, gated Phase 2 WFM write workflows, and real-time telemetry adapters.

---

## 17. Team Contributions & Mentor Acknowledgements

- **Program:** TechBharat AI CoE — Cohort #2 (`C2-07`)
- **Contributors:**
  - **Vincent John Mark** (`vincentjmd`) — Backend Architecture, PostgreSQL Ontology & Synthetic Dataset Engineering, LLM Gateway (`USUE`), RBAC Policy Engine, Audit Traceability, QA Automation, and GCP Cloud Run Deployment.
  - **Vanshika Trikha** (`vnshika-hyy`) — React / TypeScript Frontend Portal, 19 Operational Workspaces, Interactive Leaflet GIS UI, Structured Evidence & Audit Visualization.
- **Acknowledgements:** Gratitude to our TechBharat AI mentors and programme coordination team for architectural guidance, domain reviews, and cloud infrastructure support.

---

## 18. Repository & Reference Links

- **Live Cloud Run Application (Reviewer Gate Protected):** [`https://c207-utility-engine-fiju2mb3ma-el.a.run.app`](https://c207-utility-engine-fiju2mb3ma-el.a.run.app)
- **Target Public GitHub Repository:** [`https://github.com/vincentjmd/C2-07-Utility-Ontology-Engine`](https://github.com/vincentjmd/C2-07-Utility-Ontology-Engine) *(pending creation under `vincentjmd`)*
- **Solution Design Specification:** [`C2-07_Utility_Ontology_Engine_Solution_Design_v1.2.pdf`](C2-07_Utility_Ontology_Engine_Solution_Design_v1.2.pdf)
- **Architecture Baseline & Guides:** [`docs/architecture/CURRENT_IMPLEMENTATION_BASELINE.md`](docs/architecture/CURRENT_IMPLEMENTATION_BASELINE.md) · [`docs/MENTOR_DEMONSTRATION_GUIDE.md`](docs/MENTOR_DEMONSTRATION_GUIDE.md)
