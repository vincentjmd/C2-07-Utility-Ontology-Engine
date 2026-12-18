# C2-07 Final Product Development Implementation Roadmap
## Sequential Staged Delivery Plan with Representative Dataset Expansion Gate

**Document Version:** 2.1 (Revised per Review Audit)  
**Date Created:** 2026-11-27  
**Last Updated:** 2026-11-27  
**Project:** TechBharat AI CoE Cohort #2 — C2-07 Utility Ontology Engine  
**Author:** Vincent (Platform & Backend Lead)  
**Target Delivery Date:** November 29, 2026  

---

## 1. Staged Execution Overview & Current Progress

```mermaid
flowchart LR
    S1["Stage 1: Health Readiness\n(Completed & Verified)"] --> S2["Stage 2: Core UX Elevation\n(Completed & Verified)"]
    S2 --> S3["Stage 3: Dataset Calibration & Density\n(Current Milestone — Review Gate)"]
    S3 --> S4["Stage 4: Read-Only Backend APIs\n(Dashboard & Provenance Endpoints)"]
    S4 --> S5["Stage 5: Workspace UI & Dashboard\n(Wire Real APIs, Disclose Demo)"]
    S5 --> S6["Stage 6: Final E2E Verification\n(Full Regression & Hand-Off)"]

    classDef done fill:#D1E7DD,stroke:#0F5132,color:#0F5132;
    classDef active fill:#FFF3CD,stroke:#664D03,color:#664D03;
    classDef pending fill:#E2E3E5,stroke:#41464B,color:#41464B;

    class S1,S2 done;
    class S3 active;
    class S4,S5,S6 pending;
```

---

## 2. Stage Breakdown & Verification Gates

### Stage 1: Database Readiness & Health Integration
* **Status:** **COMPLETED & VERIFIED**
* **Commits:** `c3e161d`, `989541c`, `091f0a3`, `445359a`
* **Deliverables:**
  - `GET /health` executes `SELECT 1` through async database session.
  - Returns HTTP 200 with `{"status": "healthy", "service": "utility-ontology-engine", "database": "connected"}` when connected.
  - Returns HTTP 503 Service Unavailable without leaking connection credentials when database is unreachable.
  - Autouse fixture in `tests/test_health_readiness.py` snapshots and restores pre-existing dependency overrides without state pollution.
* **Verified Test Results:** 268/268 backend pytest tests passing cleanly.

---

### Stage 2: Core UX Elevation Integration
* **Status:** **COMPLETED & VERIFIED**
* **Commits:** `a43cb6b` (cherry-pick of `aee8a61`), `aa5f04d` (cherry-pick of `f6538bd`)
* **Deliverables:**
  - `EvidenceDrawer.tsx`: Human-readable query summaries, entity domain badges, execution parameters, collapsed technical JSON, and explicit synthetic data disclosures.
  - `AuditTraceViewer.tsx`: Master-detail view of parent gateway queries and child tool execution traces, friendly operation names, structured parameter tables, route masking for operator cleanliness, and automated test activity tagging.
  - `TopologyExplorer.tsx`: 6-stage physical power journey (33/11kV Substation $\rightarrow$ 11kV Feeder $\rightarrow$ 11kV/415V DTS $\rightarrow$ LT Pole $\rightarrow$ Service Connection $\rightarrow$ Consumer Meter), Simple vs Technical engineering views, nominal voltage references (33 kV $\rightarrow$ 11 kV $\rightarrow$ 415/240 V), and missing-relationship warning indicators.
* **Verified Test Results:** 53/53 frontend Vitest tests passing; `tsc && vite build` completed in 8.68s with 0 errors, 0 warnings.

---

### Stage 3: Representative Dataset Expansion & Official-Statistics Calibration (CURRENT GATE)
* **Status:** **DESIGN & RESEARCH DELIVERABLES REVISED (Awaiting Team/Mentor Approval)**
* **Deliverables Updated:**
  1. `docs/data/OFFICIAL_PUBLIC_UTILITY_STATISTICS_REGISTER.md` (v1.1): Official public statistics register from APEPDCL and APERC. Authoritatively documents 7,540,565 consumers, 1,047 substations, 4,903 feeders, and 353,575 transformers company-wide, plus 1,072,306 consumers and 142 substations in Visakhapatnam Circle. Documents raw mathematical aggregate of 21.32 consumers/DTS company-wide without causal speculation. Formally disclaims unverified circle transformer count.
  2. `docs/data/REPRESENTATIVE_DATASET_EXPANSION_SPECIFICATION.md` (v1.1): Profile specification targeting 4 substations, 20 feeders, 300 transformers, 13,501 poles, and 12,001 consumers/connections across Central, North, and South divisions. Deterministic arithmetic verified: Central 3,601/4,001 (allocating edge cases), North 3,600/4,000, South 4,800/5,500. Exactly 70 active outages, 230 restored outages, 300 work orders, 550 complaints as synthetic demonstration volumes.
  3. `docs/data/CONSUMER_AND_GRID_DENSITY_DECISION_NOTE.md` (v1.1): Comprehensive density analysis comparing prototype fixtures, Solution Design guidelines, APEPDCL empirical ratios (21.32 consumers/DTS), and urban density practices. Clearly labels density claims (40–120 consumers/DTS, 70–80% in-line poles, 20–30% tap-off poles, 3–6 connections/pole) as illustrative synthetic modeling assumptions requiring mentor/team approval. Recommends Option A.
  4. `docs/data/EXPANDED_DATASET_TEST_AND_VALIDATION_PLAN.md` (v1.1): 12-category test matrix covering table counts, PK uniqueness, composite FK integrity, division isolation, geographic bounds, and GIS query performance at 13,501-pole / 12,001-consumer scale.
* **Security & Authorization Alignment:**
  - Resolved `customer_service_agent` authorization scope: Backend JWT provides authoritative circle-wide (`ALL`) access (`backend/app/routers/auth.py`), while frontend dropdown in `AppHeader.tsx` is strictly an operator viewing convenience filter, never an authorization control. Backend RBAC is the sole gatekeeper with consumer PII redaction enforced at the query layer.
* **Execution Boundary:**
  - **Option A is a proposal pending formal mentor/team approval.**
  - **No bulk generation or database seeding will begin until Option A is approved.**
  - **`utility_ontology_staging` remains 100% untouched and isolated.**

---

### Stage 4: Read-Only Backend Dashboard & Provenance APIs
* **Status:** **PLANNED (To commence upon Stage 3 sign-off)**
* **Objective:** Deliver authoritative, division-scoped backend endpoints to eliminate any frontend mock fixtures (`devApiFixtures.ts`).
* **Planned Endpoints:**
  1. `GET /api/v1/dashboard/metrics`:
     - Division-scoped SQL aggregations querying actual table counts from `network_gis`, `cis`, `oms`, `wfm`.
     - Returns true grid health, active vs restored outage counts, and APERC tariff category breakdown.
     - Includes explicit provenance metadata: `{"data_origin": "SYNTHETIC_TEST_GRID", "is_live_telemetry": false}`.
  2. `GET /api/v1/provenance/sources`:
     - Reports database connectivity, table row counts, and last `source_updated_at` timestamps for the 4 logical schemas.
     - **Truthful System Architecture:** Clearly discloses that `network_gis`, `cis`, `oms`, and `wfm` are logical PostgreSQL schemas within the application database, avoiding false claims that they represent live, independent utility external servers.
* **Test Plan:** Add backend unit and integration tests verifying division isolation and schema accuracy.

---

### Stage 5: Role-Based Workspace UI & Dashboard Integration
* **Status:** **PLANNED**
* **Objective:** Deliver a cohesive product experience across all 4 operator roles.
* **Target Components:**
  - `DashboardView.tsx`: Wire directly to `/api/v1/dashboard/metrics`.
  - `SourceHealthPanel.tsx`: Wire directly to `/api/v1/provenance/sources`.
  - `RoleWorkspaceContainer.tsx`: Render role-specific workspace headers and PII notices for `control_room`, `field_engineer`, `customer_service`, and `auditor`.
  - `AppHeader.tsx`: Connect navigation between Console, Dashboard, Topology, and Governance Audit.
* **Strict Safety Boundaries:**
  - Permanently remove all write hooks, status update modals, and dispatches.
  - Disclose synthetic demo snapshot on all dashboard cards.
  - Reliability indices policy: Explicitly label SAIFI, SAIDI, CAIDI as demonstration metrics derived from synthetic event intervals.

---

### Stage 6: Final End-to-End Verification & Production Deliverable Hand-Off
* **Status:** **PLANNED (Final Delivery)**
* **Activities:**
  - Full backend regression run (`pytest -v`, all 268+ tests passing).
  - Full frontend test run (`npm test -- --run`).
  - Frontend production build (`npm run build`).
  - Synchronize `README.md` test badges and architecture diagram.
  - Validate that `data/`, `deliverables/`, and the dataset worktree remain completely untouched.
  - Final report for cohort evaluation.
