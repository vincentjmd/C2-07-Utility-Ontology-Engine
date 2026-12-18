# TechBharat AI CoE Cohort #2 — C2-07 Utility Ontology Engine
# Comprehensive Mentor Demonstration & Technical Reference Guide

**Project:** C2-07 Utility Ontology Engine  
**Working Branch:** `feature/final-product`  
**Committed Baseline:** `b7d80ce` + Phase 2 Universal Assistant & Nov 30 Hardening Sprint (Working Tree)
**Target Event:** Final Mentor Demonstration & Review (November 30, 2026)
**Database:** PostgreSQL 16 (`utility_ontology_expanded`, with `utility_ontology_staging` preserved as legacy reference)  
**Backend:** FastAPI / SQLAlchemy (Async) / Uvicorn  
**Frontend:** React 18 / TypeScript / Vite / Tailwind CSS / Leaflet  

---

## 1. Executive Summary & Project Explanation

### 1.1 The Core Problem
Modern electric distribution utilities operate across heavily segregated software silos:
* **GIS (Geographic Information Systems):** Spatial asset coordinates and network maps.
* **OMS (Outage Management Systems):** Fault calls, outage tickets, customer impact counts.
* **CIS (Customer Information Systems):** Billing meters, accounts, customer contacts.
* **WFM (Workforce Management):** Crew dispatches, truck rolls, maintenance work orders.
* **SCADA / AMI (Advanced Metering Infrastructure):** Feeder breakers, smart meter telemetry.

Because these platforms use disparate asset keys and update asynchronously, utility operators face critical operational blind spots:
1. **Cross-System Inconsistency:** OMS may report an outage as "RESTORED" while WFM shows field crews still "ON SITE / REPAIRING".
2. **Topological Discontinuities:** Customer meters mapped in billing may lack physical downstream connectivity to a low-tension (LT) pole or distribution transformer (DTR).
3. **Manual Cross-Referencing:** Field engineers and customer service agents must log into 3–4 disconnected applications to determine whether a customer's power loss is an upstream feeder trip or an isolated service-drop issue.
4. **GenAI Hallucination Risk:** Generic Large Language Models (LLMs) deployed on unstructured documentation frequently invent restoration times (ETAs), fabricate non-existent equipment IDs, or leak high-voltage operational controls across organizational boundaries.

### 1.2 What is an Ontology in Utility Operations?
An **ontology** is a formal, machine-readable specification of domain concepts, their real-world attributes, and their operational relationships. In the C2-07 Utility Ontology Engine:
* **Entities:** Substations, 11 kV Feeders, Distribution Transformers (DTR), LT Poles, Service Connections, Consumers, Outages, Work Orders, Complaints.
* **Relationships:** Upstream/downstream physical containment (`Feeder -> DTR -> Pole -> Service Connection -> Consumer`), operational causality (`Outage -> Affected Consumers`), workforce assignment (`Work Order -> Outage -> Crew`), and spatial co-location (`Asset -> Locality / Corridor`).
* **Semantic Inference:** The engine executes deterministic graph traversal and cross-schema relational correlation to detect contradictions between operational systems automatically.

### 1.3 Website Architecture & Dedicated Role Workspaces (Phase 1 Read-Only)
The application employs an enterprise portal architecture:
`PUBLIC LANDING PAGE (/)` → `SIGN IN (/login)` → `SERVER JWT ISSUANCE` → `ROLE WORKSPACE (/app/*)`.

1. **Public Landing Page (`/`):** Enterprise entry portal presenting core capabilities, 6-level electrical hierarchy, architecture overview, safety invariants, and Option A synthetic grid disclosures.
2. **Dedicated Login Page (`/login`):** Presents 5 simulated evaluation personas. Authenticating sends a POST request to `/api/v1/auth/demo-session`, which deterministically validates the persona and returns a cryptographically signed HMAC-SHA256 JWT containing role and division scope claims.
3. **Four Dedicated Role Workspaces:**
   * **Control Room Operator (`/app/control-room`):** Circle-wide (`ALL`) scope; Grid Dashboard (IEEE 1366 KPIs), Operational Console (Leaflet GIS + Assistant + Evidence Drawer), Topology Explorer, and Governance Trace.
   * **Field Engineer (`/app/field-engineer`):** Division-bound (`North`, `South`, or `Central`); localized GIS asset inspection, road-aligned pole corridors, read-only work orders, and cross-division fail-closed test queries.
   * **Customer Service Agent (`/app/customer-service`):** Circle-wide customer scope; rapid consumer outage verification, non-synthesized restoration safety banners, complaint dockets, and supply path inspection.
   * **Regulatory Auditor (`/app/auditor`):** Read-only governance; query audit log explorer, UUID trace inspector, fail-closed policy audit review, and live PostgreSQL schema health & data provenance panel.

### 1.4 Phase 1 Read-Only Safety Boundary & Audit Distinction
Phase 1 of the Utility Ontology Engine is strictly read-only for all operational personas: no outage status changes, complaint creation, crew dispatches, or work-order mutations are permitted or implemented. User queries cannot alter operational grid state. No live SCADA breaker control, dynamic AMI telemetry ingestion, crew dispatching, or customer record modifications are implemented. Automatic append-only audit logging (performed automatically by the gateway backend to record user queries, policy decisions, and execution latency into `audit.gateway_query_audit_log`) is strictly distinguished from user-initiated operational writes.

### 1.5 Simulated vs. Implemented Realities (Truthful Disclosure)
* **Implemented (100% Production Code):**
  * Complete asynchronous REST API with FastAPI, asyncpg, and SQLAlchemy.
  * Deterministic semantic intent classifier, tool registry, and RBAC policy engine.
  * Five normalized logical PostgreSQL schemas (`network_gis`, `cis`, `oms`, `wfm`, `audit`) with foreign keys, indexes, and constraints.
  * Procedurally placed OpenStreetMap (OSM) spatial corridor foundation, metric UTM Zone 44N projection, and road-aligned pole placement.
  * High-density interactive React dashboard, 6-level topology explorer, and tamper-evident audit viewer.
  * Answer-first conversational assistant with structured JSON responses (indicators, deduplicated alerts, upstream path breadcrumbs).
* **Simulated (Option A PoC Scope):**
  * The dataset represents a calibrated synthetic distribution network across Visakhapatnam (38,984 core operational records), calibrated using public aggregate utility statistics as high-level context.
  * Phase 1 is strictly read-only; no live SCADA breaker write-backs or real-time AMI telemetry streams are connected.

<div class="page-break"></div>

---

## 2. Technical Architecture & End-to-End Request Lifecycle

```mermaid
flowchart TD
    Client["Client (Browser / React UI)"] -->|1. HTTP POST /api/v1/gateway/query + JWT| Gateway["FastAPI Gateway Router"]
    
    subgraph Security & Policy
        Gateway -->|2. Verify HMAC-SHA256 & Claims| Auth["Auth Dependency (jwt_service)"]
        Auth -->|3. Extract Role & Division Scope| Policy["Deterministic Policy Engine"]
    end
    
    subgraph Intent & Orchestration
        Gateway -->|4. Parse Natural Language| IntentParser["Semantic Intent Classifier"]
        IntentParser -->|5. Resolve Intent & Entity IDs| Policy
        Policy -->|6. Authorize or Deny - Fail Closed| Dispatcher["Deterministic Tool Dispatcher"]
    end
    
    subgraph Data Access Layer
        Dispatcher -->|7. Execute Parameterized SQL| Repo["Async Repository Layer"]
        Repo -->|8. SELECT via gateway_app_role| DB[("PostgreSQL 16: network_gis, cis, oms, wfm, audit")]
    end
    
    subgraph Intelligence & Synthesis
        DB -->|9. Normalized Records| ConflictEngine["Ontology Conflict Engine"]
        ConflictEngine -->|10. Correlate OMS + WFM + CIS| Enricher["Structured Enricher"]
        Enricher -->|11. Answer-First Summary & Indicators| Formatter["Gateway Response Contract"]
    end
    
    subgraph Audit & Governance
        Formatter -->|12. Log Execution Trace| AuditLog[("audit.gateway_query_audit_log and tool_execution_trace")]
        Formatter -->|13. Return JSON Response| Client
    end
```

### 2.1 Complete Request Lifecycle
1. **Authentication & Identity:** The client transmits a Bearer JWT signed with HMAC-SHA256 containing `sub`, `role`, and `division_scope`.
2. **Deterministic Intent Classification:** Under default `APP_LLM_PROVIDER=mock`, `MockLLMService` delegates natural-language parsing to `backend/app/gateway/semantic_intent.py` (`parse_semantic_intent()`), which uses deterministic regular expressions and keyword rules (not a live LLM planner). Static queries (identity, help, permissions, geographic coverage) resolve immediately without executing database queries; operational queries extract target entity codes (e.g., `CONS-VSP-0000001`, `DTS-VSP-0091`). Out-of-pattern phrasing falls back deterministically to `UNSUPPORTED_REQUEST`.
3. **Deterministic Policy Check:** `backend/app/gateway/policy_engine.py` evaluates access rules over 14 allowlisted read-only tools. If a `field_engineer` assigned to `North` queries an asset belonging to `South`, or `customer_service` attempts GIS/outage-detail access, the gateway fails closed (`DENY`). Customer Service aggregate outage breakdowns omit infrastructure inventories (`active_transformer_ids`).
4. **Tool Execution:** The registered repository tool executes parameterized SQL prepared statements using `gateway_app_role` (which has `SELECT` privileges only on `network_gis`, `cis`, `oms`, and `wfm`).
5. **Ontology Reconciliation:** The engine correlates records across OMS, CIS, and WFM. For example, if OMS marks an incident as restored while WFM shows a crew still repairing, the engine raises an `OMS_WFM_STATUS_CONFLICT` alert.
6. **Template-Based Answer-First Synthesis:** Under default `APP_LLM_PROVIDER=mock`, `MockLLMService.synthesize_response()` in `backend/app/gateway/llm_service.py` applies deterministic template-based synthesis over retrieved database records, calculating numeric indicators (active/restored/ETA/complaints/work orders), deduplicated alerts, upstream network breadcrumbs, and role-safe visualizations.
7. **Tamper-Evident, Append-Only Audit Logging:** The gateway generates a UUIDv4 `request_id`, writes the complete query execution record into `audit.gateway_query_audit_log`, logs child tool traces into `audit.tool_execution_trace`, and returns the structured payload. This is enforced at the gateway application layer; the runtime application role (`gateway_app_role`) possesses `INSERT` privileges only and cannot update or delete existing audit rows (this role boundary protects audit integrity against application-layer compromise, without claiming protection against privileged database administrators).

### 2.2 Role of the LLM Adapters vs. Deterministic Engine
| Capability | `APP_LLM_PROVIDER=mock` (default, offline suites) | `APP_LLM_PROVIDER=ollama` (live demo, Qwen3 4B) | Security / Safety Guard |
|---|---|---|---|
| Query Intent Extraction | **100% Deterministic Regex & Keyword Rule Matching** (`semantic_intent.py`, called by `MockLLMService`) | **Qwen3 4B Instruct JSON-schema structured output** (`OllamaLLMService` → single-tool plan) — deterministic guards applied after in `_finalize_structured_plan()` | Whitelisted intent enum; unrecognized queries fall back deterministically to `UNSUPPORTED_REQUEST` without claiming universal coverage |
| Policy & RBAC | 100% Deterministic Python (`policy_engine.py`, `tool_registry.py`) | 100% Deterministic Python (unchanged) | Fail-closed model; zero LLM influence on permissions |
| Database Retrieval | 100% Parameterized SQL | 100% Parameterized SQL (unchanged) | Bound parameters (`:param`); zero dynamic SQL string interpolation |
| Operational Truth & Outages | 100% Deterministic Relational Query | 100% Deterministic Relational Query (unchanged) | Direct database reads; zero LLM hallucination of equipment state |
| Restoration ETA | 100% Database Driven | 100% Database Driven (unchanged) | Strictly read from database; never assumed, synthesized, or rounded |
| Conflict Detection | 100% Deterministic Rules | 100% Deterministic Rules (unchanged) | Cross-table foreign key & state checks across OMS and WFM |
| Direct Answer Phrasing | **100% Deterministic Template Synthesis** (`MockLLMService.synthesize_response`) | **100% Deterministic Template Synthesis** (gateway.py `build_structured_enrichments` + `synthesize_response`) | Strictly grounded in retrieved database evidence; Qwen never composes the final user response |

<div class="page-break"></div>

---

## 3. Database Architecture & Electrical Hierarchy

### 3.1 Five Logical PostgreSQL Schemas
The live database `utility_ontology_expanded` implements exactly five normalized logical schemas:
1. **`network_gis` (Physical Assets & Geography):**
   * Tables: `substation` (4 rows), `feeder` (20 rows), `transformer` (300 rows), `pole` (13,501 rows), `area_boundary` (7 rows).
   * Purpose: Maintains spatial coordinates, road alignments, physical ratings (kVA, length), and geographic extents across Visakhapatnam.
2. **`cis` (Customer Information System: Premises & Accounts):**
   * Tables: `consumer` (12,001 rows), `service_connection` (12,001 rows), `complaint` (550 rows).
   * Purpose: Billing accounts, consumer categories (Domestic, Commercial, Industrial, Agricultural), service identifiers, and complaint dockets.
3. **`oms` (Outage Management System: Operational Events):**
   * Table: `outage` (300 rows: 70 Active, 230 Restored).
   * Purpose: Tracks fault incidents, cause codes, affected customer counts, and recorded synthetic restoration timestamps.
4. **`wfm` (Workforce Management: Field Activities):**
   * Table: `work_order` (300 rows).
   * Purpose: Maintenance work tickets, field crew statuses (`DISPATCHED`, `ON_SITE`, `REPAIRING`, `RESOLVED`), and asset repair logs.
5. **`audit` (Governance & Traceability):**
   * Tables: `gateway_query_audit_log` (234 dynamic rows as of benchmark observation at 2026-11-27 20:35 IST), `tool_execution_trace` (205 dynamic rows).
   * Purpose: Append-only query audit log recording user ID, role, client IP, raw query, resolved intent, policy decision, latency, and timestamp.
*(Plus `public.alembic_version` containing 1 row for schema migration tracking).*

### 3.2 Six-Level Electrical Distribution Hierarchy

The electrical topology models a deterministic six-level distribution hierarchy from transmission step-down down to individual customer premises meters:

```mermaid
flowchart TD
    L1["<b>Level 1: Grid Substation (33/11 kV)</b><br/><code>network_gis.substation</code> · 4 entities · PK: substation_id"]
    L2["<b>Level 2: Primary Feeder (11 kV)</b><br/><code>network_gis.feeder</code> · 20 entities · PK: feeder_id, FK: substation_id"]
    L3["<b>Level 3: Distribution Transformer (11 kV / 415 V)</b><br/><code>network_gis.transformer</code> · 300 entities · PK: transformer_id, FK: feeder_id, area_id"]
    L4["<b>Level 4: LT Distribution Pole (415 V)</b><br/><code>network_gis.pole</code> · 13,501 entities · PK: pole_id, FK: transformer_id"]
    L5["<b>Level 5: Service Connection Drop (240 V)</b><br/><code>cis.service_connection</code> · 12,001 entities · PK: connection_id, FK: pole_id, customer_id"]
    L6["<b>Level 6: Consumer Premise</b><br/><code>cis.consumer</code> · 12,001 accounts (12,000 mapped + 1 pending drop)"]

    L1 -->|"1 : 4–6 (avg 1:5, Step down to 11 kV)"| L2
    L2 -->|"1 : 15 (11 kV Primary Corridors)"| L3
    L3 -->|"1 : 45 (Step down to 415/240 V LT)"| L4
    L4 -->|"1 : 4..5 (Service Tap-Off Drops, ~20% of poles)"| L5
    L5 -->|"1 : 1 (Energy Meter Termination)"| L6
```

| Level | Hierarchy Entity | Implemented Table | Cardinality | Voltage / Rating | Key Relationships & Identifiers |
|---|---|---|---|---|---|
| **1** | **Grid Substation** | `network_gis.substation` | 4 substations | 33/11 kV (25–50 MVA) | PK: `substation_id`, `substation_name`, `division_id` |
| **2** | **Primary Feeder** | `network_gis.feeder` | 20 feeders (avg 1:5; 6/6/4/4 per sub) | 11 kV corridor | PK: `feeder_id`, FK: `substation_id`, `operating_voltage` |
| **3** | **Distribution Transformer** | `network_gis.transformer` | 300 DTRs (1:15 per fdr) | 11 kV / 415 V (100–250 kVA) | PK: `transformer_id`, FK: `feeder_id`, `area_id` |
| **4** | **LT Distribution Pole** | `network_gis.pole` | 13,501 poles (1:45 per DTR) | 415 V 3-phase LT | PK: `pole_id`, FK: `transformer_id`, `pole_type`, coords |
| **5** | **Service Connection** | `cis.service_connection` | 12,001 drops (12,000 mapped + 1 pending) | 240 V single / 415 V 3-ph | PK: `connection_id`, FK: `pole_id`, `customer_id`, `meter_number` |
| **6** | **Consumer Premise** | `cis.consumer` | 12,001 accounts (12,000 mapped + 1 pending) | 240/415 V terminal | PK: `customer_id`, `consumer_category`, `sanctioned_load_kw` |

<div class="page-break"></div>

---

## 4. GIS Architecture & Spatial Realism

### 4.1 OpenStreetMap (OSM) Vector Foundation
Synthetic electrical infrastructure is procedurally placed and connected using publicly available OSM road geometry as a geographic modelling foundation. It does not reproduce surveyed APEPDCL circuits or verified utility asset coordinates:
* **Metric Projection:** Calculations occur in UTM Zone 44N (EPSG:32644) where coordinates are in meters, avoiding distortion. Geometries are stored and rendered in WGS84 (EPSG:4326).
* **Road Centerline Snapping:** 10,800 in-line routing poles snap along real road centerline vectors (primary, secondary, tertiary, and residential roads).
* **Perpendicular Tap-off Offsets:** 2,700 service tap-off poles are projected perpendicular (normal vector) from road centerlines at 10–18 meter offsets. Consumer premises and energy meters drop from tap-off poles at 5–15 meter offsets along customer premises setbacks (procedurally generated; does not ingest or store building footprint polygons).
* **Span Distances:** Pole-to-pole spans are generated within a configured synthetic modelling range of 30–45 meters along street centerlines, chosen to emulate plausible urban distribution spacing rather than reproducing verified utility engineering surveys.
* **13,501-Pole Composition:**
  * **10,800 In-Line Routing Poles:** Continuous road-aligned routing infrastructure spanning primary and secondary corridors.
  * **2,700 Service Tap-Off Poles:** Laterally offset drop poles aggregating downstream service drops (800 Central, 800 North, 1,100 South).
  * **1 Unresolved Survey Edge Pole:** Deliberate edge-case survey record (`POL-EDGE-GAP-001`, `mapping_status = 'UNRESOLVED_SURVEY'`) representing an unmapped physical asset identified during field audit awaiting transformer association.
  * Total: $10,800 + 2,700 + 1 = \mathbf{13,501 \text{ poles}}$.
* **12,001-Consumer Composition:**
  * **12,000 Mapped Consumer Accounts:** Energized billing accounts connected across the 2,700 service tap-off poles (configured at 4–5 drops per tap-off pole across the 6 localities).
  * **1 Pending Drop Connection Account:** Deliberate edge-case account (`CONS-EDGE-PENDING-01`, connection `CONN-EDGE-PENDING-01`, `pole_id = None`) representing a newly registered customer premise with pending physical service drop line installation.
  * Total: $12,000 + 1 = \mathbf{12,001 \text{ consumers / service connections}}$.

### 4.2 Locality Distribution & Spatial Reconciliation
The representative network covers six selected demonstration localities across the three operational divisions of Visakhapatnam:

| Locality | Operational Division | Substations | Feeder Origins | Distribution Transformers | LT Poles | Consumer Accounts |
|---|---|---:|---:|---:|---:|---:|
| **Siripuram** | Central | 1 | 6 | 45 | 2,000 | 1,600 |
| **Waltair Uplands** | Central | 0 | 0 | 45 | 2,000 | 2,000 |
| *(Central Edge Records)* | Central | 0 | 0 | 0 | 1 | 1 |
| **Central Division Total** | **VISAKHAPATNAM-CENTRAL** | **1** | **6** | **90** | **4,001** | **3,601** |
| **Madhurawada** | North | 1 | 6 | 45 | 2,000 | 1,600 |
| **MVP Colony** | North | 0 | 0 | 45 | 2,000 | 2,000 |
| **North Division Total** | **VISAKHAPATNAM-NORTH** | **1** | **6** | **90** | **4,000** | **3,600** |
| **Gajuwaka** | South | 1 | 4 | 60 | 2,750 | 2,200 |
| **Kurmannapalem** | South | 1 | 4 | 60 | 2,750 | 2,600 |
| **South Division Total** | **VISAKHAPATNAM-SOUTH** | **2** | **8** | **120** | **5,500** | **4,800** |
| **Total Option A Baseline** | **Visakhapatnam Circle** | **4** | **20** | **300** | **13,501** | **12,001** |

> [!NOTE]
> **Feeder Counting Semantics (Feeder Origins):** The "Feeder Origins" column reflects physical substation feeder terminal bays located within the locality boundary. Central feeders (6) originate at `SUB-VSP-001` (Siripuram 33/11kV) and distribute across both Siripuram and Waltair Uplands. North feeders (6) originate at `SUB-VSP-002` (Madhurawada 33/11kV) and serve Madhurawada and MVP Colony. South feeders originate at `SUB-VSP-003` (Gajuwaka 33/11kV, 4 feeders) and `SUB-VSP-004` (Kurmannapalem 33/11kV, 4 feeders). Consequently, Waltair Uplands and MVP Colony are fully energized by these feeder corridors despite having 0 feeder origins situated within their locality borders. Every locality and division sum matches live database rows with zero discrepancy.

### 4.3 Multi-Level Detail (LOD) Visualization
* **LOD 1 (City-Wide Overview, Zoom ≤ 11):** Renders the 4 primary 33/11 kV substations, 20 feeder backbone routes, and circle boundaries. Rectangular debug bounding boxes are automatically hidden to present an uncluttered operational map.
* **LOD 2 (Locality / Street View, Zoom ≥ 14):** Renders individual distribution transformers, LT routing poles, tap-off poles, service drop lines, and energized consumer meters. Clicking any asset opens its database identity and upstream electrical path. Spatial query extents are clearly identified as geometric search bounding boxes rather than official GVMC municipal boundaries.

<div class="page-break"></div>

---

## 5. Conversational Intelligence & Structured Response Contract

### 5.1 Answer-First Structured Layout
To eliminate repetitive internal diagnostics and giant concatenated strings, the conversational interface uses a structured 6-section card layout:

```
┌────────────────────────────────────────────────────────────────────────┐
│ SECTION A: DIRECT OPERATIONAL ANSWER                                   │
│ "Consumer CONS-VSP-0000001 has 4 active upstream outage incident       │
│ record(s) linked to connected Transformer 'TR-0001'..."                │
├────────────────────────────────────────────────────────────────────────┤
│ SECTION B: KEY INDICATORS BAR                                          │
│ [● ACTIVE UPSTREAM OUTAGE] [4 Upstream Outage Records] [2 Restored]    │
├────────────────────────────────────────────────────────────────────────┤
│ SECTION C: DEDUPLICATED OPERATIONAL ALERTS                             │
│ ⚠ [OMS_WFM_STATUS_CONFLICT] OMS shows restored but crew is on site.    │
│    (1 affected record)                                                 │
├────────────────────────────────────────────────────────────────────────┤
│ SECTION D: UPSTREAM NETWORK PATH                                       │
│ Siripuram Feeder 01  →  TR-0001  →  P-00036  →  Meter  →  Customer    │
├────────────────────────────────────────────────────────────────────────┤
│ SECTION E: DETAILED EVIDENCE ACCORDION                                 │
│ [Tabular Asset Records, Work Order Stage, Outage History]             │
├────────────────────────────────────────────────────────────────────────┤
│ SECTION F: TECHNICAL PROVENANCE & AUDIT LINK                           │
│ Tool: get_consumer_outage_status | Grounded Evidence | Req: #a1b2c3d4  │
└────────────────────────────────────────────────────────────────────────┘
```

### 5.2 Intent Routing & Scope Boundaries — Two Operational Paths

**Default `APP_LLM_PROVIDER=mock` path (automated testing, offline demo):**
The gateway resolves questions deterministically via compiled regular expressions and keyword rules in `backend/app/gateway/semantic_intent.py` and renders answers via deterministic templates in `MockLLMService.synthesize_response()` (`backend/app/gateway/llm_service.py`). No LLM inference occurs; no unrestricted LLM semantic reasoning is claimed. Supported utility queries resolve to the 14 allowlisted read-only tools; out-of-pattern queries fall back deterministically to `UNSUPPORTED_REQUEST`.

**Local `APP_LLM_PROVIDER=ollama` path (live demonstration with Qwen3 4B Instruct at `http://localhost:11434`):**
`OllamaLLMService` calls `qwen3:4b-instruct` with JSON-schema structured output (`think=false`, `num_ctx=4096`) to perform **natural-language intent extraction and tool-parameter identification only**. The model identifies a single tool call per turn and returns a structured plan; it does not generate SQL, make authorization decisions, or compose the final answer. `_finalize_structured_plan()` applies deterministic guards before execution (non-covered locality disclosure, cross-division enforcement, unnamed-entity clarification, write-refusal interception). Policy, RBAC, database retrieval, and response synthesis remain fully deterministic regardless of provider.

**Examples of boundary behaviour (consistent across both paths):**
* **System Identity:** *"Who are you and what data do you use?"* → Clarifies role as the C2-07 Utility Ontology Engine and discloses use of the calibrated synthetic Visakhapatnam dataset.
* **Live APEPDCL Truthfulness:** *"Are you connected to live APEPDCL servers?"* → Explicitly states this is a read-only demonstration network calibrated to official public statistics, without live SCADA integration.
* **Role Capabilities:** *"What can a Field Engineer inspect?"* → Outlines division-scoped transformer, pole, and work order inspection permissions.
* **Geographic Coverage:** *"Which areas are covered?"* → Enumerates the 6 supported localities across North, South, and Central divisions.
* **Non-Covered Locality Disclosure:** *"Show assets in Bhimili"* → Returns a static non-covered locality disclosure; never substitutes a spatially nearby locality.
* **Cross-Division Enforcement:** A South Field Engineer querying Siripuram (Central) assets → `DENY`; Qwen correctly attaches the target locality's division for deterministic RBAC rejection.
* **Graceful Unsupported Fallback:** Questions outside registered patterns return `resolved_intent = None` with a helpful boundary message; imperative write/dispatch phrasing routes to `lookup_session_permissions` → `DENY`.

### 5.3 Evaluation Scope & Limitations

> **Important:** Items 1–2 below apply exclusively to `APP_LLM_PROVIDER=mock`. They do not establish LLM semantic reasoning capability or Ollama path performance. Item 3 covers live Ollama adversarial verification.

* **50-Query Evaluation Suite (`test_50_queries_conversational_evaluation_suite` in `tests/test_conversational_evaluation.py`):**
  - **Exact scope:** 50 specific curated phrasings across 8 fixed categories (`5` System Identity/Boundary, `5` RBAC & Division Isolation, `10` Outage Breakdown & Comparison, `8` Downstream/Upstream Trees, `6` Consumer Outage Status, `6` GIS Spatial Discovery, `5` Entity Counts & Pending Drops, `5` Multi-Turn Workspace Context Follow-ups). Executed under `APP_LLM_PROVIDER=mock`. Pass rate `50/50`; mean latency `35.9 ms`, median `14.0 ms`, p95 `233.4 ms`.
  - **Limitation:** Results reflect deterministic regex routing accuracy on these exact phrasings under the mock path only. Novel phrasings fall back to `UNSUPPORTED_REQUEST`. Does not validate arbitrary open-world English paraphrase coverage.

* **24 Unseen Paraphrase & Boundary Suite (`test_unseen_conversational_paraphrases`):**
  - **Exact scope:** 22 rephrased utility queries beyond the 50-query set + 1 open-domain unsupported query (`resolved_intent=None`) + 1 imperative crew-dispatch attempt (`lookup_session_permissions(check_action="dispatch_crew")`, `[ACTION-LEVEL DECISION: DENIED]`). Executed under `APP_LLM_PROVIDER=mock`.
  - **Limitation:** These 24 probes are systematically derived from the same regex pattern families as the 50-query set. They verify that covered patterns generalize across minor rephrasing, not arbitrary unseen language.

* **19-Feature Adversarial & Universal Assistant Audits (live `APP_LLM_PROVIDER=ollama`, Qwen3 4B Instruct):**
  - Pre-fix baseline audit (`run-20261129-180500`, 82 queries) & F-01–F-09 hardening (`b7d80ce` / `run-20261129-190000`, 26 queries) established RBAC, locality, CS Supply Path, and mobile fixes.
  - **Phase 2 Universal Completion (`run-20261129-230500`, 77 live Qwen3 queries across all 5 personas × 19 feature tabs + 12 targeted retests):** Enabled one shared `UniversalAssistantDrawer` / inline panel across **19 / 19 feature views**, expanded read-only gateway tooling from 14 to **20 tools** (covering Dashboard KPIs, Work Orders, Complaints, Consumer Directory, Audit Analytics, Schema Provenance), added bounded multi-step tool planning (`<= 3` tools/turn with per-step policy evaluation and audit traces), contextual coreference resolution (`cr_02`, `fen_03`, downstream poles), live Field Overview GIS preview sync, in-place Consumer Directory verification, Auditor `Req ID` tab switching, and `390×844` mobile header/drawer layering (`0` HTTP `500` errors).
  - **Nov 30 Hardening Sprint (`run-20261130-010000` & `run-20261130-222000-hardening/`):** Eliminated FE Asset Topology Central-default `403`s (`F-01`), populated Feeder Connected Transformers table cells without fabricated kVA fallbacks (`F-02`), preserved GIS `asset_type='pole'` routing & LOD-2 pole layers (`F-03`), enforced independent side-by-side multi-area comparisons (`F-04`), enabled PII-minimized CS locality filtering (`F-05`), enforced Auditor `user_role` SQL filtering (`F-06`), sanitized HTTP `500`/SQL error surfaces (`F-07`), and corrected `breaker_switching`, code-generation refusal, and 5-schema provenance routing.

* **Known Evaluation Limitations (Summary):** The 50-query and 24-paraphrase suites measure **deterministic regex/keyword routing and template output repeatability** under `APP_LLM_PROVIDER=mock` only. They establish RBAC correctness, grounded evidence delivery, and deterministic repeatability — not open-domain NLP generalization, not live LLM performance.

<div class="page-break"></div>

---

## 6. Security, Governance & Role-Based Access Control

### 6.1 JWT Verification & Profile Mapping
Every incoming request must carry an `Authorization: Bearer <token>` header. The token payload contains:
```json
{
  "sub": "user-cr-01",
  "role": "control_room",
  "division_scope": "ALL",
  "name": "K. S. Rao (Chief Control Officer)",
  "exp": "<illustrative_unix_epoch_timestamp>"
}
```
*(Note: Illustrative sample payload; tokens in demonstration runtime are dynamically generated with 8-hour expiry via `/api/v1/auth/demo-session`).*

The system provides 5 simulated profiles in the frontend for evaluation:
1. `control_room_operator` (`control_room`, `ALL`)
2. `field_engineer_north` (`field_engineer`, `North`)
3. `field_engineer_south` (`field_engineer`, `South`)
4. `customer_service_agent` (`customer_service`, `ALL`)
5. `regulatory_auditor` (`auditor`, `ALL`)

### 6.2 Division-Level Isolation (Fail-Closed)
When a user with `division_scope = 'North'` attempts to inspect transformer `DTS-VSP-0051` (located in `Central` division, Waltair Uplands):
1. Gateway queries the asset's division from `network_gis.transformer` (which resolves to `VISAKHAPATNAM-CENTRAL`).
2. Policy engine compares user's scope (`North`) with asset division (`Central`).
3. Request is immediately blocked with HTTP 403 / `ACCESS_RESTRICTED` (`Policy Decision: DENY`).
4. An audit record is logged into `audit.gateway_query_audit_log` with `policy_decision = 'DENY'`.

### 6.3 Least-Privilege Database Roles
* **`gateway_app_role`:** Used by the FastAPI runtime. Granted `SELECT` on `network_gis`, `cis`, `oms`, and `wfm`, and `INSERT` on `audit.gateway_query_audit_log` and `audit.tool_execution_trace`. Zero `UPDATE`, `DELETE`, or `DROP` permissions.
* **`utility_admin_role`:** Used strictly for administrative schema migrations and seed scripts. Never exposed to web requests.

<div class="page-break"></div>

---

## 7. Dataset Calibration & IEEE 1366 Reliability Metrics

### 7.1 SQL-Derived Dataset Row-Count Inventory
The live database `utility_ontology_expanded` contains exactly **38,984 core operational records** across its 10 primary infrastructure tables, plus 440 supporting runtime audit and migration records (bringing the observed database total to 39,424 rows as of 2026-11-27 20:35 IST):

| Schema | Base Table | Exact SQL Row Count | Operational Entity Classification |
|---|---|---:|---|
| `network_gis` | `substation` | 4 | Physical Grid Substations (33/11 kV) |
| `network_gis` | `feeder` | 20 | 11 kV Primary Feeder Corridors |
| `network_gis` | `transformer` | 300 | 11 kV / 415 V Distribution Transformers (DTR) |
| `network_gis` | `pole` | 13,501 | LT Routing & Service Tap-Off Distribution Poles |
| `network_gis` | `area_boundary` | 7 | Selected demonstration geographic area records |
| `cis` | `service_connection` | 12,001 | Customer Service Connection Drops (12,000 mapped + 1 pending connection) |
| `cis` | `consumer` | 12,001 | Registered Consumer Billing Accounts (12,000 mapped accounts + 1 pending connection) |
| `cis` | `complaint` | 550 | Customer Operational Complaint Dockets |
| `oms` | `outage` | 300 | Outage Incidents (70 Active, 230 Restored) |
| `wfm` | `work_order` | 300 | Field Maintenance & Crew Work Orders |
| **Core Operational Baseline Total** | **10 Base Tables** | **38,984** | **Reconciled Option A Target Baseline** |

**Supporting Runtime Audit & Migration Tables:**
| Schema | Base Table | Exact SQL Row Count | Classification & Governance Role |
|---|---|---:|---|
| `audit` | `gateway_query_audit_log` | 234 | Dynamic Gateway Query Execution Logs (Append-Only) |
| `audit` | `tool_execution_trace` | 205 | Correlated Child Tool Execution Traces (Append-Only) |
| `public` | `alembic_version` | 1 | Schema Migration State Tracking |
| **Total Base Table Records** | **13 Base Tables** | **39,424** | **Total Database Records in `utility_ontology_expanded`** |

> [!NOTE]
> **Clarification of 38,984:** The figure 38,984 represents the exact sum of operational infrastructure, network topology, customer accounts, and event records across the 10 operational base tables in `network_gis`, `cis`, `oms`, and `wfm`. Runtime audit logs in `audit` accumulate dynamically with each gateway query (234 query logs + 205 child traces during demonstration testing as of benchmark observation at 2026-11-27 20:35 IST), bringing the total database rows to 39,424.

### 7.2 IEEE 1366 Reliability Indices & Exact Mathematical Identity
Reliability indices on the operational dashboard are calculated strictly from database records over the completed sustained outage event population (230 restored outages affecting 9,286 customer interruptions across 12,000 served consumers, excluding 1 unenergized pending account):
* **SAIFI (System Average Interruption Frequency Index):**
  $$\text{SAIFI} = \frac{\sum N_i}{N_T} = \frac{9,286}{12,000} \approx 0.774 \text{ interruptions/customer} \quad (\text{unrounded: } 0.77383333\dots)$$
* **SAIDI (System Average Interruption Duration Index):**
  $$\text{SAIDI} = \frac{\sum (r_i \times N_i)}{N_T} = \frac{1,393,980 \text{ customer-minutes}}{12,000} = 116.165 \approx 116.17 \text{ minutes/customer} \quad (\text{unrounded: } 116.165)$$
* **CAIDI (Customer Average Interruption Duration Index):**
  $$\text{CAIDI} = \frac{\sum (r_i \times N_i)}{\sum N_i} = \frac{1,393,980}{9,286} \approx 150.12 \text{ minutes/interruption} \quad (\text{unrounded: } 150.116304\dots)$$
* **Mathematical Identity Demonstration:**
  $$\frac{\text{SAIDI}}{\text{SAIFI}} = \frac{\frac{1,393,980}{12,000}}{\frac{9,286}{12,000}} = \frac{1,393,980}{9,286} = 150.116304\dots \equiv \text{CAIDI}$$
  The exact mathematical identity holds identically because the common served customer denominator $N_T = 12,000$ cancels out completely.

**Essential Operational Qualifications:**
1. **Synthetic Demonstration Metrics:** These metrics are derived from calibrated synthetic event intervals in the demonstration database and do not represent actual live APEPDCL reliability telemetry.
2. **Interruption Population Definition:** Evaluated strictly over completed/restored sustained outage event records (230 restored outages).
3. **Exclusion of Active Outages:** Active outages (70 events) currently in progress are excluded from this completed-event calculation because their restoration timestamps are undefined; assuming an arbitrary restoration time would violate utility safety and grounding invariants.
4. **Reporting Window:** 12-month annual reporting baseline.
5. **Sustained Interruption Threshold:** Standard IEEE 1366 threshold of sustained interruptions exceeding 5 minutes duration (momentary events < 5 min excluded).

---

## 8. Verification & Quality Assurance Summary (Post-Completion `utility_ontology_expanded_test`)

* **Backend Test Suite:** **339 passed, 0 failed** (`328` offline/deterministic tests in `18.75s` + `11` live `qwen3:4b-instruct` integration tests in `271.35s` against isolated disposable `utility_ontology_expanded_test`).
* **Conversational Evaluation & Live Role Matrix:** **50/50 (100%)** conversational eval (`mean 35.9ms`, `median 14.0ms`, `p95 233.4ms`), `24` unseen paraphrases + SEC-02 multi-role tests passed, and **18/18 (100%)** live role-matrix checks passed.
* **Frontend Test Suite:** **72 passed** across **11 test files** in `9.80s` (`npm test -- --run`), including `UniversalAssistant.test.tsx`, `TopologyExplorer.test.tsx`, `StructuredResultView.test.tsx`, and `NetworkMap.test.tsx`.
* **TypeScript & Production Build:** `npx tsc --noEmit` (`0` errors) and `npm run build` (`vite build`) succeeded cleanly in `9.29s`.
* **Coordinate Realism:** 0 coordinate collisions across 13,805 point assets (`test_citywide_spatial_span_exceeds_18km` & uniqueness suite).
* **Database State & Test Isolation:** All `11` non-audit tables (`38,985` rows in `utility_ontology_expanded`; `27,217` rows in `utility_ontology_staging`) preserved identical row counts and 32-character MD5 digests before/after verification (`utility_ontology_staging` stayed 100% untouched across all 13 tables including its `11,861` historical audit rows; `utility_ontology_expanded` append-only audit logs grew by `+620` query logs / `+545` traces to `3,984` / `3,487`). Any subsequent regression runs must use an isolated disposable test database rather than either persistent database.

<div class="page-break"></div>

---

## 9. Mentor Question Bank (25 Technical Questions & Authoritative Answers)

### Category A: Architecture & System Design
#### Q1: Why use an ontology rather than a simple relational schema with joins?
**Answer:** While data resides in relational tables, an ontology introduces formal semantic relationships, directed graph traversal (upstream power source tracing), and cross-system correlation rules. Traditional relational schemas do not natively reason about multi-system status contradictions (e.g., OMS vs. WFM states) or topological graph boundaries without complex, brittle procedural code. The ontology formalizes these domain axioms into first-class queryable contracts.

#### Q2: How does the system handle high-concurrency read requests?
**Answer:** The backend uses FastAPI with asynchronous I/O (`asyncpg` connection pooling). All database queries use indexed foreign keys and spatial bounding box indexes. Under internal local SSD benchmarking with warm connection pooling, spatial bounding-box lookups execute in ~3–5 ms, and typical end-to-end conversational gateway queries complete in 15–50 ms depending on downstream cross-schema join breadth.

#### Q3: What is the exact purpose of the `audit` schema?
**Answer:** In utility operations, regulatory compliance requires strict non-repudiation. The `audit.gateway_query_audit_log` and `audit.tool_execution_trace` tables record every query, requesting identity, role, policy decision, executed SQL tools, returned record count, and latency. The runtime application role (`gateway_app_role`) possesses `INSERT`-only privileges on this schema, ensuring that application queries cannot alter or delete historical audit entries. This tamper-evident, append-only logging is enforced at the gateway application layer; it protects against application-layer tampering without claiming restriction over privileged database administrators (`utility_admin_role`).

#### Q4: Why is Phase 1 strictly read-only?
**Answer:** Power distribution grids are mission-critical cyber-physical systems. Before permitting write actions (e.g., tripping breakers or dispatching crews), an AI system must prove deterministic safety, grounding, and RBAC enforcement. Phase 1 validates the semantic ontology and conversational intelligence safely before Phase 2 introduces supervisory write capabilities.

#### Q5: How are cross-system conflicts detected during operational queries?
**Answer:** The ontology engine executes deterministic reconciliation logic in `backend/app/repositories/operational_repository.py` at the time of query execution (no continuous live OMS/WFM telemetry stream is implemented). When an outage or asset is queried, the engine cross-references the incident status in `oms.outage` against active repair orders in `wfm.work_order`. If OMS reports `RESTORED` while WFM reports `ON_SITE`, the conflict code `OMS_WFM_STATUS_CONFLICT` is automatically appended to the response.

---

### Category B: Data Modeling & Ontology
#### Q6: Explain the six levels of the distribution hierarchy.
**Answer:** 
1. Substation (`network_gis.substation`, 33/11 kV)
2. 11 kV Primary Feeder (`network_gis.feeder`)
3. Distribution Transformer (`network_gis.transformer`, 11 kV / 415 V)
4. LT Line & Routing Poles (`network_gis.pole`)
5. Service Tap-Off Connection (`cis.service_connection`)
6. Consumer Energy Meter / Premise (`cis.consumer`).
Each level maintains foreign key relationships, enabling recursive upstream tracing from any consumer meter to its parent substation.

#### Q7: Why are poles modeled as two distinct roles (`IN_LINE` vs. `SERVICE_TAP`)?
**Answer:** Both `IN_LINE` and `SERVICE_TAP` are synthetic LT distribution pole roles operating at 415 V. The distribution transformer performs the 11 kV to 415 V step-down; in-line routing poles (10,800) route low-tension lines along street corridors, while service tap-off poles (2,700) provide physical branching points for consumer service drops into premises. The 80/20 division allocation and configuring 4–5 consumer drops per tap-off pole are configured synthetic distribution modeling assumptions designed to reflect urban layout, rather than empirical universal constants or official APEPDCL regulatory standards.

#### Q8: How were the Option A dataset quotas determined?
**Answer:** The Option A quotas (300 transformers, 13,501 poles, 12,001 consumers) were informed by public aggregate utility statistics used as high-level calibration context (e.g. circle consumer counts and aggregate feeder characteristics). The 40 consumers/DTR ratio is a selected synthetic demonstration density derived directly from 12,001 consumers and 300 DTRs ($12,001 / 300 = 40.003$). No exhaustive real-world Visakhapatnam Circle DTR count or asset inventory has been established for this model. Division and locality allocations (e.g., 45 DTRs in Siripuram, 60 in Gajuwaka) are deliberate synthetic scenario choices rather than observed utility asset inventories.

#### Q9: What happens if a consumer has no upstream transformer connection?
**Answer:** The ontology engine flags this as a `TOPOLOGY_DISCONTINUITY` conflict. The frontend renders an amber "Discontinuity" badge and alerts operators that the consumer premise exists in billing (`cis.consumer`) but lacks physical network connectivity in GIS (`network_gis.transformer`).

#### Q10: How does the system represent normal-open tie switches?
**Answer:** Physical tie-switch entities are not currently modeled in the Phase 1 database schema, SQLAlchemy models, or REST endpoints. In Phase 1, network topology is strictly radial. Modeling tie-switch entities, dynamic loop switching, and automated feeder contingency back-feeding is designated as Phase 2 future scope.

---

### Category C: GIS & Spatial Engineering
#### Q11: Why did you rebuild the spatial generator with OpenStreetMap data?
**Answer:** Earlier versions generated synthetic rectangular or radial patterns around Siripuram, which looked artificial. Real power infrastructure follows road alignments. Using publicly available OpenStreetMap (OSM) vector centerlines as a geographic modeling foundation ensures that feeder corridors, poles, and transformers follow genuine street alignments, curves, and intersections across Visakhapatnam. The synthetic electrical assets are procedurally placed along these road foundations; the model does not reproduce surveyed APEPDCL electrical circuits or actual utility asset coordinates.

#### Q12: Why use UTM Zone 44N projection instead of plain WGS84 for calculations?
**Answer:** WGS84 coordinates are in angular degrees (latitude/longitude), making distance calculations non-linear and computationally expensive. UTM Zone 44N (EPSG:32644) is a conformal transverse Mercator projection where coordinates are in meters, allowing configured 30–45m synthetic pole span spacing and perpendicular road offset vectors.

#### Q13: How did you resolve the Siripuram pole count discrepancy (2,033 vs. 2,000)?
**Answer:** Siripuram and Waltair Uplands share an adjacent geographic boundary where rectangular bounding boxes overlap. In earlier code, a bounding box query captured 33 poles physically assigned to Waltair transformers. We resolved this by querying transformers assigned explicitly to `area_id = 'AREA-VSP-SIRIPURAM'` and filtering poles by those transformer IDs, yielding exactly 2,000 poles.

#### Q14: How does the map maintain rendering performance with 13,501 poles?
**Answer:** The map implements Level of Detail (LOD) filtering. At city-wide zoom levels (zoom ≤ 11), individual poles and meters are culled from rendering, displaying only substations, feeders, and locality boundaries. Individual poles only render when zoomed into locality and street levels (zoom ≥ 14).

#### Q15: How are consumer service drops rendered without visual clutter?
**Answer:** Service drops are drawn as subtle dashed lines connecting consumer meter coordinates to their respective service tap-off pole. Because tap-off poles only serve 4–5 consumers within 15 meters, the lines remain compact and visually clear.

---

### Category D: AI Gateway & LLM Safety
#### Q16: Can the LLM hallucinate an outage status or restoration time?
**Answer:** The backend architecture strictly prevents operational hallucination by retrieving operational states deterministically from database records. The LLM is not authorized to decide equipment status or synthesize restoration estimates. In `backend/app/gateway/llm_service.py`, restoration times are strictly read from `outage.estimated_restoration`. If null, the system outputs: *"Not estimated. In compliance with safety standards, estimated restoration times are never synthesized or assumed."*

#### Q17: What prevents SQL injection through the conversational interface?
**Answer:** Neither the default regex classifier nor any optional LLM adapter generates raw SQL. In the active `APP_LLM_PROVIDER=mock` path, `parse_semantic_intent()` maps matching patterns strictly to a predefined `SemanticQueryIntent` enum and approved tool parameters; optional external LLM adapters are likewise restricted to JSON tool schemas (`extra="forbid"`). Every tool dispatches to hardcoded, parameterized SQLAlchemy prepared statements using bound parameters.

#### Q18: What is the fallback behavior when an unparseable query is received?
**Answer:** If a user submits an out-of-pattern or non-utility query (e.g., *"What is the weather forecast in Visakhapatnam tomorrow?"*), the deterministic parser returns `resolved_intent = None` (`UNSUPPORTED_REQUEST`) and the gateway returns an operational boundary clarification without calling any database tools or claiming universal open-domain understanding.

#### Q19: How does the system handle Indian English accents during voice input?
**Answer:** The frontend integrates the browser's native Web Speech API configured with `recognition.lang = 'en-IN'`. This optimizes phonetic transcription for Indian English accents and Visakhapatnam place names (e.g., Madhurawada, Gajuwaka, Kurmannapalem). The user can edit the transcribed text before submitting.

#### Q20: What is the structured response contract returned by the gateway?
**Answer:** Every gateway response implements `GatewayQueryResponse`:
* `summary`: 1–2 sentence direct operational answer without internal diagnostic strings.
* `operational_status`: Enum (`POWER_NORMAL`, `OUTAGE_ACTIVE`, `CONFLICTS_DETECTED`, `ACCESS_RESTRICTED`, `SYSTEM_INFO`).
* `indicators`: Compact counts for active/restored outage records, ETA status, complaints, work orders.
* `alerts`: Deduplicated conflict objects with affected record counts.
* `network_context`: Upstream electrical path breadcrumb.
* `evidence`: Grounded database records.
* `provenance`: Tool executed, execution time, database sources.

---

### Category E: Security, Governance & Production Readiness
#### Q21: How is division-level authorization enforced?
**Answer:** Enforcement occurs in `backend/app/gateway/policy_engine.py` before any database queries execute. The user's JWT `division_scope` is checked against the target asset's division in the database. If a mismatch occurs, the request fails closed with HTTP 403.

#### Q22: What happens if an auditor requests evidence for a past query?
**Answer:** The auditor inputs or clicks the `request_id`. The gateway retrieves the audit record from `audit.gateway_query_audit_log`, displaying the exact query timestamp, user ID, role, parameters, policy decision, and returned dataset.

#### Q23: Why does Customer Service have circle-wide scope while Field Engineers are restricted?
**Answer:** Customer service agents handle billing and outage inquiries from customers across the entire city, requiring circle-wide read access. Field engineers possess physical maintenance responsibilities and are strictly restricted to their designated geographic divisions (`North`, `South`, `Central`) to maintain operational safety and accountability.

#### Q24: What is the difference between `utility_ontology_staging` and `utility_ontology_expanded`?
**Answer:** `utility_ontology_staging` is the legacy 2,401-pole staging reference database (`13` tables across the 5 logical schemas + `public.alembic_version`, `27,217` non-audit rows plus `11,861` pre-existing audit rows from earlier development runs prior to commit `4ce7a64`). `utility_ontology_expanded` is the active demonstration database hosting `38,984` core operational records (`38,985` non-audit rows including `alembic_version`) and OpenStreetMap spatial corridors. Both databases had zero domain mutations during final audit verification (`utility_ontology_staging` remained 100% untouched across all 13 tables).

#### Q25: How would this engine scale to a real utility network with millions of consumers?
**Answer:** In production:
1. PostgreSQL can be partitioned by division or substation.
2. Read replicas can handle conversational gateway queries while primary handles operational updates (Phase 2 SCADA ingestion).
3. Spatial asset geometries can be cached via PostGIS MVT (Mapbox Vector Tiles) for ultra-fast map rendering.
4. The deterministic intent classifier and policy engine execute in-memory regex and rule evaluations with sub-millisecond overhead, avoiding slow external LLM inference for standard operational lookups.

<div class="page-break"></div>

---

## 10. Demonstration Scripts & Presentation Pitches

### 10.1 30-Second Elevator Pitch
> *"Power distribution utilities lose thousands of hours and risk catastrophic errors because GIS, outage, billing, and field systems do not talk to each other. The C2-07 Utility Ontology Engine bridges these silos with a unified semantic model of the electric grid. By coupling OpenStreetMap-aligned physical topology with a deterministic AI gateway, we allow operators to ask natural questions, detect cross-system data conflicts instantly, and trace power continuity down to individual meters—grounded strictly in database facts, with no synthesized restoration estimates, deterministic policy enforcement, and traceable audit logging."*

### 10.2 2-Minute Technical Architecture Pitch
> *"Electric utilities cannot afford probabilistic generative AI guessing whether a 11 kV feeder is energized or hallucinating a restoration time to a customer.
> 
> Our architecture enforces a strict separation between semantic understanding and operational execution. The frontend provides role-tailored operational consoles with progressive voice input. When a query enters our FastAPI gateway, an auth layer validates HMAC-SHA256 JWT claims. A semantic intent parser extracts entities and operations, while a deterministic policy engine enforces division-level fail-closed RBAC before any database access occurs.
> 
> The data layer spans five logical PostgreSQL schemas: `network_gis`, `cis`, `oms`, `wfm`, and `audit`. All queries execute through a least-privilege database role using parameterized SQL.
> 
> What makes this truly powerful is our cross-system ontology engine: it correlates operational states across systems, flagging discrepancies such as an outage marked restored in OMS while crews are still actively repairing on-site in WFM.
> 
> Our GIS foundation is built on OpenStreetMap vector data in metric UTM Zone 44N projection, snapping 13,500+ poles and 12,000+ consumer meters along genuine road corridors across Visakhapatnam. Every query is logged into an append-only audit trail, ensuring reliable data provenance and traceable audit evidence for operational review."*

### 10.3 5-Minute Live Demonstration Walkthrough

| Time | Application Tab | Action & Operational Query | Expected UI Feedback / Key Talking Points |
|---|---|---|---|
| **0:00 - 0:45** | **Public Portal & Login** | Visit `/`, click **Sign In**, select `Control Room Operator`. | Walk through public landing page (capabilities, 6-level hierarchy, Option A synthetic disclosure). Sign in via `/login` to mint a server-signed JWT, redirecting into `/app/control-room`. Review circle-wide KPIs and reconciled IEEE 1366 reliability indices (SAIFI: 0.774, SAIDI: 116.17 min, CAIDI: 150.12 min) derived from 9,286 restored customer interruptions over 12,000 served consumers. |
| **0:45 - 1:45** | **Control Room (Console)** | Switch to **Operational Console**. Inspect embedded Leaflet GIS map. | Select `Visakhapatnam (City-Wide Overview)`: show clean city-wide network (LOD 1) with 4 substations and 20 feeder backbone lines. Select `Siripuram (Central)` or `Madhurawada (North)` (LOD 2): show road-snapped poles, transformers, and 5–15m service drops. Click transformer `TR-0001` or `DTS-VSP-0091` to inspect downstream topology. |
| **1:45 - 2:45** | **Control Room (Assistant)** | Query: `Outage for CONS-VSP-0000001`, then `Outage for CONS-VSP-0000002`. | Show structured layout: Direct 1–2 sentence answer, Key Indicators Bar (`4 Upstream Outage Records`, `2 Restored Records`, `ETA Unpublished`), and deduplicated conflict card (`[OMS_WFM_STATUS_CONFLICT]`). Point out safety banner: *"In compliance with safety standards, estimated restoration times are never synthesized or assumed."* Open **Evidence Drawer**. |
| **2:45 - 3:30** | **Field Engineer Workspace** | Switch identity to `field_engineer_north` (`/app/field-engineer`). Click: `Test Cross-Division RBAC`. | Display dedicated North division workspace (Madhurawada & MVP Colony, 90 transformers, read-only work orders). Central query (`DTS-VSP-0051`) fails closed with `ACCESS_RESTRICTED`, proving division boundary enforcement without data leakage. |
| **3:30 - 4:15** | **Customer Service Desk** | Switch identity to `customer_service` (`/app/customer-service`). | Display consumer account desk, PII minimization, rapid supply verification for `CONS-VSP-0000001`, non-synthesized restoration safety banner, and complaint history dockets (`CMP-2026-000101`). |
| **4:15 - 5:00** | **Regulatory Auditor Workspace** | Switch to `regulatory_auditor` (`/app/auditor`). Inspect audit log & schema health. | Inspect append-only audit trace: UUID `request_id`, user identity, role, policy decision (`PERMIT` vs `DENY`), execution time (~5–35ms), and live PostgreSQL schema health across all 5 logical schemas (`network_gis`, `cis`, `oms`, `wfm`, `audit`). Conclude with 339 backend (`328 + 11`) and 72 frontend passing tests across 19/19 assistant-enabled features. |

<div class="page-break"></div>

---

## 11. Quick Reference: System Profiles & Verified Test Queries

### Available Evaluation Profiles
1. **Control Room Operator (`control_room`):** Circle-wide access (`ALL`). Ideal for city overview, reliability indices, and substation status.
2. **Field Engineer North (`field_engineer`):** Division-bound (`North`). Access to Madhurawada and MVP Colony assets.
3. **Field Engineer South (`field_engineer`):** Division-bound (`South`). Access to Gajuwaka and Kurmannapalem assets.
4. **Customer Service Agent (`customer_service`):** Consumer premises inquiries (`ALL`). Access to billing premises and complaint statuses.
5. **Regulatory Auditor (`auditor`):** Governance access (`ALL`). Read-only inspection of audit logs and compliance evidence.

### Tested Operational Queries
* `What is the current outage status for consumer CONS-VSP-0000001?` → Returns active upstream outage records, upstream feeder/DTR path, ETA unpublished.
* `What is the current outage status for consumer CONS-VSP-0000002?` → Detects `OMS_WFM_STATUS_CONFLICT` alert with safe null ETA.
* `Trace upstream network path for consumer CONS-VSP-0000001` → Returns 5-tier electrical hierarchy path.
* `Show distribution transformers in Madhurawada` → Lists 45 DTRs with capacities and localities (unambiguous 45 count).
* `List downstream poles for transformer DTS-VSP-0091` → Lists 44 physical poles along road corridor (exact expanded North transformer allocation).
* `Who are you and what data does this system use?` → Context-aware system identity and synthetic disclosure.
* `Is there a substation in Madhurawada?` → Confirms existence of `SUB-VSP-002` (33/11 kV).
* `What can a Field Engineer inspect?` → Explains division-scoped field inspection capabilities.
* `Which localities are covered by the demonstration network?` → Lists all 6 covered Visakhapatnam localities.
