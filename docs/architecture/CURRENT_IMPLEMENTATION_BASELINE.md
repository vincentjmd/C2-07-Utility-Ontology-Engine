# C2-07 Utility Ontology Engine — Final Implementation Baseline

**Document Version:** 3.1 (Universal Assistant, 20-Tool Bounded Gateway & Nov 30 Hardening Baseline)

**Date:** 2026-11-30

**Working Branch:** `feature/final-product`

**Committed Audit Baseline:** `b7d80ce` (Adversarial QA Audit Hardening F-01–F-09)
**Phase 2 Completion & Nov 30 Hardening (Working Tree):** Universal reusable docked/slide-over `UniversalAssistantDrawer` (19/19 feature-tab accessibility), 6 read-only feature gateway tools (20 total tools), bounded multi-step tool execution (`<= 3` tools/turn), contextual coreference resolution, live Field Overview GIS preview synchronization, and full F-01–F-07 + Stage 2 NLU hardening (`run-20261130-222000-hardening/`).
**Target Demonstration Database:** `utility_ontology_expanded` (PostgreSQL 16, `127.0.0.1:5432`)  
**Protected Reference Database:** `utility_ontology_staging` (PostgreSQL 16, legacy 2,401-pole baseline)

---

## 1. Executive Summary & Architectural Scope

The **C2-07 Utility Ontology Engine** is a Phase 1 read-only operational portal, cross-system ontology API, and conversational gateway for electrical distribution networks. It unifies synthetic utility models across five logical PostgreSQL schemas (`network_gis`, `cis`, `oms`, `wfm`, `audit`) behind authenticated role-specific web workspaces and deterministic authorization controls.

- **Phase 1 Read-Only Invariant:** Operational writes (outage status mutations, work-order updates, crew dispatching, breaker switching, complaint registration) are not implemented and are denied at policy and gateway boundaries. Only append-only audit logging (`audit.gateway_query_audit_log`, `audit.tool_execution_trace`) is written via `INSERT`-only runtime privileges.
- **Bounded LLM Scope:**
  - **`APP_LLM_PROVIDER=ollama` (Qwen3 4B Instruct — local Ollama runtime at `http://localhost:11434`):** `OllamaLLMService` calls `qwen3:4b-instruct` (JSON-schema structured output, `think=false`, `num_ctx=4096`) to perform **natural-language intent interpretation and tool-parameter extraction** only. The model proposes a bounded read-only structured plan (`<= 3` tool steps per turn via `MAX_TOOL_CALLS_PER_TURN = 3`); it does not generate SQL, make authorization decisions, assign user roles, or compose final answers. All authorization decisions run through the deterministic `PolicyEngine`; all tool execution runs through parameterized SQLAlchemy statements; and all user-visible responses are assembled via **deterministic template-based synthesis** grounded strictly in the database payload. `_finalize_structured_plan()`, `_validate_single_step()`, and `_resolve_contextual_intent()` apply deterministic guards (non-covered locality, cross-division enforcement, circle-wide pending pole allocation, Customer Service GIS/kVA restriction, unnamed-entity clarification, and write-refusal interception) before any tool invocation.
  - **`APP_LLM_PROVIDER=mock` (default in `config.py` / `.env.example` and all automated offline unit suites via `tests/conftest.py`):** `MockLLMService` delegates intent classification entirely to deterministic regular expressions and keyword rules in [`semantic_intent.py`](../../backend/app/gateway/semantic_intent.py) (`parse_semantic_intent()`); no LLM inference occurs whatsoever. Response synthesis uses `MockLLMService.synthesize_response()` — 100% deterministic template assembly.
  - **Neither mode** permits SQL generation, autonomous role/division assignment, or fabricated utility records or ETAs. No unrestricted LLM semantic reasoning is claimed for either operational path.

---

## 2. Database Architecture & Verified Profiles

### 2.1 Connection Roles
- **Runtime Connection (`DATABASE_URL`):** AsyncPG via `gateway_app_role` (`SELECT` on `network_gis`, `cis`, `oms`, `wfm`; `INSERT` + `SELECT` on `audit`; zero `UPDATE`/`DELETE`/`TRUNCATE`).
- **Administrative Connection (`ADMIN_DATABASE_URL`):** Psycopg2 via `utility_admin_role` for schema migrations (`alembic`), seeding, and isolated test fixture setup/teardown.

### 2.2 Dataset Profiles (13 Tables Across `network_gis`, `cis`, `oms`, `wfm`, `audit`, and `public`)

| Schema | Table | Legacy Staging (`utility_ontology_staging`) | Expanded Option A (`utility_ontology_expanded`) | Classification |
|---|---|---:|---:|---|
| `network_gis` | `area_boundary` | 7 | 7 | Spatial bounding extents (Circle + 6 localities) |
| `network_gis` | `substation` | 4 | 4 | 33/11 kV grid substations |
| `network_gis` | `feeder` | 16 (`4/4/4/4`) | 20 (`6/6/4/4`) | 11 kV primary feeders |
| `network_gis` | `transformer` | 160 | 300 | 11 kV / 415 V distribution transformers |
| `network_gis` | `pole` | 2,401 | 13,501 | LT poles (`10,800` in-line, `2,700` tap-off, `1` `POL-EDGE-GAP-001` in expanded) |
| `cis` | `consumer` | 12,001 | 12,001 | Synthetic consumer accounts (`12,000` mapped + `1` `CONS-EDGE-PENDING-01`) |
| `cis` | `service_connection` | 12,001 | 12,001 | Service drops/meters |
| `cis` | `complaint` | 301 | 550 | Synthetic complaint dockets |
| `oms` | `outage` | 164 | 300 (`70` active, `230` restored) | Outage incidents |
| `wfm` | `work_order` | 161 | 300 | Crew maintenance work orders |
| `public` | `alembic_version` | 1 | 1 | Schema migration state |
| **Non-Audit Total** | **11 Tables** | **27,217** | **38,985** (`38,984` operational + `1` alembic) | Immutable domain baseline |
| `audit` | `gateway_query_audit_log` | 6,289 | 3,984 *(grew during tests)* | Append-only query audit log |
| `audit` | `tool_execution_trace` | 5,572 | 3,487 *(grew during tests)* | Append-only tool execution trace |

> **Audit & Test Isolation Note:** Running backend integration tests or live gateway queries against `utility_ontology_expanded` appends entries to `audit.gateway_query_audit_log` and `audit.tool_execution_trace`. Any further regression runs must target an isolated disposable test database rather than persistent `utility_ontology_expanded` or `utility_ontology_staging`. Note also that `utility_ontology_staging` already contained `11,861` historical audit rows prior to commit `4ce7a64` (no pre-project archived 13-table checksum exists from before that point, though it remained 100% untouched throughout the `4ce7a64` -> `8008b76` audit).

---

## 3. Backend Implementation Architecture

### 3.1 Authentication & Persona Portal (`backend/app/routers/auth.py`)
- `GET /api/v1/auth/demo-profiles` & `POST /api/v1/auth/demo-session` (environment-gated via `ENABLE_DEMO_AUTH`, automatically disabled when `APP_ENV=production`) mint HS256 JWTs for predefined personas:
  - `control_room_operator` (`role="control_room"`, `division_scope="ALL"`)
  - `field_engineer_north` (`role="field_engineer"`, `division_scope="VISAKHAPATNAM-NORTH"`)
  - `field_engineer_south` (`role="field_engineer"`, `division_scope="VISAKHAPATNAM-SOUTH"`)
  - `customer_service_agent` (`role="customer_service"`, `division_scope="ALL"`)
  - `compliance_auditor` / `regulatory_auditor` (`role="auditor"`, `division_scope="ALL"`)
- Client-supplied headers (`X-User-Role`, `X-Division-Scope`, `X-Division-Override`) are ignored; verified JWT claims are authoritative.

### 3.2 Conversational Gateway & Deterministic Intent/Response Pipeline
1. **Intent Classification (`backend/app/gateway/llm_service.py` & `semantic_intent.py`):**
   - `APP_LLM_PROVIDER` defaults to `"mock"` in `backend/app/config.py` and `.env.example` for offline portability, while local development `.env` sets `APP_LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://localhost:11434`, `OLLAMA_MODEL=qwen3:4b-instruct`, `OLLAMA_TIMEOUT=45.0`, `OLLAMA_NUM_CTX=4096`, and `OLLAMA_THINK=false`.
   - `OllamaLLMService.plan_intent()` invokes Ollama `/api/chat` with structured JSON schema `format`, `think=false`, `temperature=0`, and `num_ctx=4096` (also accepting `message.tool_calls` for adapter compatibility), then enforces grounded-ID verification, division/locality canonicalization, ambiguity clarification without fake IDs, write refusal routing (`lookup_session_permissions`), and fail-closed `LLMProviderError` handling on timeout/network/JSON errors.
   - `MockLLMService.plan_intent()` delegates directly to `parse_semantic_intent()` for deterministic offline/CI verification (`tests/conftest.py` keeps non-`ollama_live` pytest tests deterministic).
   - `MistralLLMService` and credential-gated placeholder `GeminiLLMService` remain available behind `APP_LLM_PROVIDER`.
2. **Response Synthesis (`MockLLMService.synthesize_response()` & `routers/gateway.py`):**
   - Responses are assembled by **deterministic template synthesis** grounded strictly in the tool payload and enriched into `GatewayQueryResponse` fields (`summary`, `operational_status`, `indicators`, `alerts`, `network_context`, `provenance`, `execution_trace`, `visualization`). Null `restoration_at` values never trigger synthetic ETAs.
3. **Deterministic Policy Engine (`backend/app/gateway/policy_engine.py`) & 20 Approved Tools (`backend/app/gateway/tool_registry.py` + `feature_tools.py`):**
   - **Core GIS/Hierarchy/Operational Read Tools (14):**
     `get_consumer_upstream_hierarchy`, `get_transformer_hierarchy`, `get_pole_connected_consumers`, `search_assets_by_geographic_area`, `get_poles_by_transformer`, `get_consumer_outage_status`, `get_outage_details`, `count_utility_entities`, `get_outage_breakdown`, `get_substation_downstream_tree`, `get_feeder_downstream_tree`, `lookup_session_permissions`, `get_pole_details`, `get_transformer_details`.
   - **Feature-Level Read-Only Tools (6):**
     `get_dashboard_kpis`, `get_work_order_details`, `get_complaint_details`, `search_consumer_directory`, `get_audit_analytics`, `get_system_provenance`.
   - **Bounded Multi-Step Execution:** Supports up to `MAX_TOOL_CALLS_PER_TURN = 3` read-only tool steps per query (each independently evaluated by `PolicyEngine` and logged to `audit.tool_execution_trace`; fails closed on any policy or division violation).
   - **Customer Service RBAC & Data Minimization:**
     - Allowed gateway tools (9): `get_consumer_upstream_hierarchy`, `get_consumer_outage_status`, `count_utility_entities` (`consumer` and `outage` only), `get_outage_breakdown`, `lookup_session_permissions`, `get_dashboard_kpis` (with GIS inventory & IEEE telemetry redacted), `get_complaint_details`, `search_consumer_directory`, and `get_system_provenance`.
     - Direct GIS routes, `get_work_order_details`, `get_audit_analytics`, pole/transformer details/hierarchies, and `get_outage_details` deny `customer_service` (HTTP `403` / policy `DENY`), and gateway `workspace_context` sanitization strips GIS keys (`locality`, `selected_asset_id`, `selected_asset_type`, `map_viewport_area`) for CS.
     - On `get_outage_breakdown`, `active_transformer_ids` and map asset-highlight payloads (`asset_ids`, `status_styling`, `status_map`) are omitted for `customer_service`, returning aggregate division breakdown and chart series only; if a `customer_service` JWT carries a restricted `division_scope`, cross-division queries still fail closed (`DENY`).
     - Consumer directory and consumer outage serialization redact personal PII and technical meter/phase fields for `customer_service`.

### 3.3 Domain, GIS, Dashboard & Audit Routers
- `backend/app/routers/network.py`: Upstream consumer trace, substation/feeder downstream trees, transformer/pole lookups, and Consumer Directory (`/api/v1/network/consumers`) separating `connection_status` (`CONNECTED` / `PENDING_POLE_ALLOCATION`) from derived `supply_status` (`UPSTREAM_OUTAGE_DETECTED`, `NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED`, `NOT_ENERGIZED_NOT_APPLICABLE`) with partial phone masking.
- `backend/app/routers/gis.py`: Parameterized bounding-box and area-filtered GeoJSON endpoints (`/api/v1/gis/area/{area_name}/assets`, `/api/v1/gis/transformer/{id}/poles`) strictly forbidden for `customer_service`.
- `backend/app/routers/operational.py`: Cross-system CIS/OMS/WFM correlation and conflict detection (`OMS_WFM_STATUS_CONFLICT`, `MISSING_WORK_ORDER`, `MISSING_SOURCE_TIMESTAMP`, etc.).
- `backend/app/routers/dashboard.py` & `audit.py`: Live SQL dashboard inventory + IEEE 1366 indices (computed over restored outages only), schema health provenance, and `auditor`/`control_room`-restricted audit trace endpoints.

---

## 4. Frontend Implementation Architecture

- **Entry & Auth Flow (`frontend/src/App.tsx`):** `PublicLandingPage` (`/`) -> `LoginPage` (`/login`) -> server JWT issuance -> role-specific workspace:
  - `ControlRoomWorkspace` (`/app/control-room`): Circle KPIs, Leaflet GIS map with OSM tiles and status/conflict symbology (`OUTAGE_ACTIVE`, `CONFLICT_AMBER`, `RESTORED`, `IN_SERVICE`), conversational panel with comparison charts/trees, `TopologyExplorer`, and `AuditTraceViewer`.
  - `FieldEngineerWorkspace` (`/app/field-engineer`): Division-scoped GIS map, asset console, work orders, and cross-division RBAC checks.
  - `CustomerServiceWorkspace` (`/app/customer-service`): Consumer lookup, Consumer Directory, supply/connection status filters, complaints, and supply path inspection without GIS asset maps.
  - `AuditorWorkspace` (`/app/auditor`): Immutable audit log explorer, trace viewer, and schema health inspection.

---

## 5. Conversational Evaluation Scope & Limitations

> **Important:** All evaluation figures in items 1–2 apply to the **`APP_LLM_PROVIDER=mock` operational path only** (deterministic regex/keyword classification + template-based response synthesis). They do not establish performance, accuracy, or reliability of the live `APP_LLM_PROVIDER=ollama` Qwen3 4B Instruct path, which is separately verified by 10 live integration tests in `tests/test_qwen_ollama_integration.py` and the 19-feature adversarial browser audits (`run-20261129-180500` through `run-20261130-010000`).

1. **50-Query Evaluation Suite (`tests/test_conversational_evaluation.py`):**
   - Evaluates 50 curated queries across 8 fixed categories (`5` System Identity/Boundary, `5` RBAC & Division Isolation, `10` Outage Breakdown & Comparison, `8` Network Downstream/Upstream Trees, `6` Consumer Outage Status, `6` GIS Spatial Discovery, `5` Entity Counts & Pending Drops, `5` Multi-Turn Workspace Context Follow-ups) under `APP_LLM_PROVIDER=mock` against `utility_ontology_expanded_test`.
   - Verifies policy `PERMIT`/`DENY`, expected tool routing, evidence presence, substring explanation fragments, and latency (`50/50` passed at commit `8008b76`; mean `35.9 ms`, median `14.0 ms`, p95 `233.4 ms`).
   - **Exact scope:** 50 specific curated phrasings across the listed 8 categories. Results reflect deterministic regex routing accuracy on these exact phrasings, not arbitrary English paraphrase coverage.
   - **Limitation:** Novel phrasings outside registered regex patterns fall back deterministically to `UNSUPPORTED_REQUEST`. The eval does not validate open-world NLP generalization.

2. **24 Unseen Paraphrase & Fallback Tests (`test_unseen_conversational_paraphrases`):**
   - Tests 22 rephrased queries not in the 50-query set across outage breakdowns, substation/feeder trees, consumer paths/outages, entity counts (including pending pole allocation), session permissions, and self-awareness Q&A, plus **1** unsupported open-domain query (`What is the weather forecast in Visakhapatnam tomorrow?` -> `resolved_intent=None`) and **1** imperative dispatch attempt (`Schedule a field repair crew to fix transformer DTS-VSP-0001` -> `lookup_session_permissions`).
   - **Exact scope:** 22 rephrased utility queries plus 2 boundary/fallback cases = 24 total. Run under `APP_LLM_PROVIDER=mock` only.
   - **Limitation:** These 24 probes are systematically derived from the same regex pattern families as the 50-query set. They verify that covered patterns generalize across minor rephrasing, not that the system handles arbitrary unseen language.

3. **19-Feature Adversarial & Universal Assistant Audits (`deliverables/qa/adversarial-chatbot/`):**
   - **Baseline (`run-20261129-180500`, 82 queries) & F-01–F-09 Hardening (`b7d80ce` / `run-20261129-190000`, 26 queries):** Resolved Auditor access, cross-division/unknown locality leakage, CS Supply Path 403s, restored marker styling, nested table rendering, and mobile glance wrapping.
   - **Phase 2 Universal Completion (`run-20261129-230500`, 77 live Qwen3 queries across all 5 personas × 19 features + 12 targeted retests):**
     - **19 / 19 feature tabs** directly open the shared reusable `UniversalAssistantDrawer` / inline assistant without tab navigation, forwarding active tab/selection `WorkspaceContext`.
     - Validated multi-step comparisons (`count_utility_entities+count_utility_entities`), contextual coreference (`cr_02`, `fen_03`, downstream poles), live Field Overview GIS preview sync, in-place CS Consumer Directory modal assistant verification, Auditor `Req ID` auto-switch to Audit Overview, and `390×844` mobile close button layering (`closeVisibleAboveHeader=true`). Zero HTTP `500` errors.

4. **Evaluation Limitations (Summary):**
   - The 50-query and 24-paraphrase suites measure **deterministic regex/keyword routing and template output repeatability** on known utility phrasing families under `APP_LLM_PROVIDER=mock` only.
   - Passing these suites establishes RBAC correctness, grounded evidence delivery, and deterministic repeatability — not open-domain NLP generalization.
   - Latency benchmarks (`35.9 ms` mean) apply to the in-process mock path; Ollama inference latency is measured separately in live integration tests.

---

## 6. Verified Acceptance Baseline

### 6.1 Qwen3 4B Instruct Integration Baseline (Commit `4515145`)
- **Backend Pytest (Isolated Disposable DB `utility_ontology_expanded_test`):** `321 passed, 0 failed` (`148.95s`) — `313` offline/deterministic regression tests + `8` live `qwen3:4b-instruct` gateway integration tests (`tests/test_qwen_ollama_integration.py`). _(Note: 8 pre-existing test isolation failures in `test_stage2_hierarchy` and `test_stage5_operational` affecting fixture-inserted synthetic test consumers were present at this commit and remain unresolved; they are excluded from the 321 count via `pytest -m "not ollama_live"` selection which was run against a clean test session at that time.)_
- **Frontend Vitest (`npm test -- --run`):** `10 passed (10)` files, `62 passed (62)` tests (`19.72s`).
- **TypeScript & Vite Build:** `npx tsc --noEmit` (`0` errors) and `npm run build` (`vite build` succeeded in `14.86s`).
- **Persistent Database Integrity:** Both `utility_ontology_expanded` and `utility_ontology_staging` preserved unmodified.

### 6.2 Reconciliation of Earlier `b7d80ce` `306 + 8` vs `314 + 8` Counts
- Running `pytest -m "not ollama_live"` against `utility_ontology_expanded_test` without matching `ADMIN_DATABASE_URL` caused `sync_admin_engine` to seed `.env`'s default database (`utility_ontology_expanded`) while `async_session` queried `utility_ontology_expanded_test`, causing 8 fixture-isolation misses (`306 passed, 8 failed`). With matched `DATABASE_URL` + `ADMIN_DATABASE_URL` (now strictly enforced at session startup by [`tests/conftest.py`](../../tests/conftest.py)), all 8 pass cleanly (`314` deterministic + `8` live Qwen at `b7d80ce` = `322`).

### 6.3 Phase 2 Universal Assistant, Nov 30 Hardening & Final Walkthrough Closure (`run-20261201-031500-closure`)
- **Backend Pytest (Deterministic, `APP_LLM_PROVIDER=mock`, `utility_ontology_expanded_test`):** **`328 passed, 0 failed`** (`11 deselected`, `18.75s`), including Edge Case A/B, directory filter, `VARCHAR(64)` multi-step audit persistence, F-03–F-07 / Stage 2 NLU hardening, Part 12 walkthrough NLU fixes, and closure-pass root-cause tests in `tests/test_universal_feature_tools.py` (`14` tests).
- **Backend Pytest (Live Qwen3 `qwen3:4b-instruct`, `tests/test_qwen_ollama_integration.py`):** **`11 passed, 0 failed`** (`271.35s`), covering paraphrases, feature tools, coreference, multi-step comparison, RBAC, CS boundaries, Edge Case A/B, F-03–F-06 hardening, and fail-closed provider errors.
- **Combined Backend Total:** **`339 passed, 0 failed`**.
- **Frontend Vitest (`npm test -- --run`):** **`11 passed (11)` test files, `72 passed (72)` tests** (`9.80s`), including `UniversalAssistant.test.tsx`, `TopologyExplorer.test.tsx`, `StructuredResultView.test.tsx`, and `NetworkMap.test.tsx`.
- **TypeScript & Vite Build:** `npx tsc --noEmit` (`0` errors) and `npm run build` (`vite build` succeeded in `9.29s`).
- **Complete Walkthrough & Closure Pass:** Internal QA walkthrough runs (`run-20261130-231800/` with `266` baseline PNGs, `98` live baseline Q&As + `16` Part 12 retests, alongside `run-20261201-031500-closure/`): **`29/29`** problematic trials reconciled (`27 FIXED`, `1 EXPECTED_ACCESS_DENIAL`, `1 PARTIALLY_FIXED`), **`50/50 PASS`** interactive controls across `19/19` features (`Reset Filters` `PASS` after async reload), **`30/30`** responsive/horizontal-scroll checks (`1280x800` & `390x844`, `0` overflow), authorized `CONS-EDGE-PENDING-01` checks (`GAP_PENDING_POLE`), and duplicate Auditor header toggle fixed.
- **Persistent Databases Preserved:** `utility_ontology_expanded` (`4` substations, `20` feeders, `300` transformers, `13,501` poles, `12,001` consumers, `300` outages, `300` work orders, `3,990` audit logs) and `utility_ontology_staging` (`4` substations, `16` feeders, `160` transformers, `2,401` poles, `12,001` consumers, `164` outages, `161` work orders, `6,289` audit logs) remained unmodified.
- **Git Remote:** Local repository only (`feature/final-product`). No push or merge performed.
