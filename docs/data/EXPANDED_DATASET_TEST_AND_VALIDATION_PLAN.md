# Expanded Dataset Integrity, Performance & Security Test Plan
## Verification Suite for Representative Grid Profile (Stage 3 Gate)

**Document Version:** 1.1 (Revised per Review Audit)  
**Date Created:** 2026-11-27  
**Last Updated:** 2026-11-27  
**Project:** TechBharat AI CoE Cohort #2 — C2-07 Utility Ontology Engine  
**Author:** Vincent (Platform & Backend Lead)  
**Target Profile:** 4 Substations, 20 Feeders, 300 Transformers, 13,501 Poles, 12,001 Consumers & Connections  

---

## 1. Test Architecture & Database Isolation Policy

> [!CAUTION]
> **Cardinal Environmental Protection Invariant:**
> The active staging database **`utility_ontology_staging`** (running on PostgreSQL 16 at `127.0.0.1:5432`) must **NEVER** be initialized, reseeded, migrated, reset, or modified during dataset expansion testing.
> 
> All validation tests for the representative profile must execute against either:
> 1. An isolated, dedicated test database instance (e.g. `utility_ontology_expanded_test`) configured with an independently verified connection string.
> 2. Standalone offline in-memory/mock schema validation generators (`tests/test_seed_generator_offline.py`).

---

## 2. Comprehensive Test Verification Matrix

The test plan defines 12 mandatory validation categories to be automated in `pytest`:

```mermaid
flowchart TD
    subgraph DataIntegrity ["A. Data Integrity & Relational Verification"]
        T1["Test 1: Exact Table Counts"]
        T2["Test 2: Primary Key Uniqueness"]
        T3["Test 3: Foreign Key Referential Integrity"]
        T4["Test 4: Cross-Division Isolation"]
    end

    subgraph SpatialFidelity ["B. Spatial & Electrical Graph Correctness"]
        T5["Test 5: Geographic Bounds Verification"]
        T6["Test 6: Consumer-Connection 1:1 Binding"]
        T7["Test 7: Transformer-to-Pole Topological Links"]
        T12["Test 12: GIS Query Performance & Pagination"]
    end

    subgraph OperationalFidelity ["C. Operational Life-Cycle & Governance"]
        T8["Test 8: Outage Timestamps & Status Validity"]
        T9["Test 9: Work-Order & OMS Consistency / Conflicts"]
        T10["Test 10: Deterministic Reproducibility (Seed)"]
        T11["Test 11: Repeated-Query Determinism"]
    end
```

### Detailed Category Specifications:

| Category | Target Tables / Schemas | Verification Objective | Assertion / Pass Criteria | Failure Action |
| :--- | :--- | :--- | :--- | :--- |
| **1. Exact Generated Table Counts** | All 10 domain tables across `network_gis`, `cis`, `oms`, `wfm` | Verify generated row counts match planning profile targets exactly across all three divisions. | Exact count assertions:<br>• **Substations:** 4 (Central: 1, North: 1, South: 2)<br>• **Feeders:** 20 (Central: 6, North: 6, South: 8)<br>• **Transformers (DTS):** 300 (Central: 90, North: 90, South: 120)<br>• **Poles:** 13,501 (Central: 4,001, North: 4,000, South: 5,500)<br>• **Consumers:** 12,001 (Central: 3,601, North: 3,600, South: 4,800)<br>• **Connections:** 12,001 (Central: 3,601, North: 3,600, South: 4,800)<br>• **Active Outages:** 70 (Central: 25, North: 20, South: 25)<br>• **Restored Outages:** 230 (Central: 75, North: 75, South: 80)<br>• **Work Orders:** 300 (Central: 100, North: 90, South: 110)<br>• **Complaints:** 550 (Central: 180, North: 170, South: 200) | Fail-fast build. |
| **2. Primary-Key Uniqueness** | All tables (`area_boundary` through `tool_execution_trace`) | Guarantee zero primary-key collisions. | `SELECT id, COUNT(*) FROM table GROUP BY id HAVING COUNT(*) > 1` returns 0 rows across all tables. | Immediate abort. |
| **3. Foreign-Key Referential Integrity** | `network_gis`, `cis`, `oms`, `wfm` | Verify 100% referential integrity without orphan records. | Zero orphan child records across Feeder $\rightarrow$ Substation, DTS $\rightarrow$ Feeder, Pole $\rightarrow$ DTS, Connection $\rightarrow$ Pole, Connection $\rightarrow$ Consumer, Complaint $\rightarrow$ Consumer, Work Order $\rightarrow$ Outage. | Prevent commit. |
| **4. Database-Enforced Division Isolation** | Composite foreign keys `(parent_id, division_id)` | Prove cross-division relationships are rejected at PostgreSQL engine level. | Attempting to link a North transformer to a Central feeder raises `psycopg2.IntegrityError` (violates composite FK). Runtime queries with division scope return 0 cross-division records. | Enforce database security. |
| **5. Geographic Bounding Verification** | `network_gis.substation`, `transformer`, `pole` | Verify all coordinates lie strictly within assigned locality envelopes. | For every asset, `min_lat <= lat <= max_lat` and `min_lon <= lon <= max_lon` against its assigned `area_id` in `network_gis.area_boundary`. No assets in the Bay of Bengal or outside circle bounds. | Re-calibrate coordinates. |
| **6. Consumer & Service Connection Binding** | `cis.consumer`, `cis.service_connection` | Verify 1:1 account-to-service connection mapping and meter consistency. | Every consumer owns exactly one active service connection (except unmapped edge case `CONS-EDGE-PENDING-01`). Every connection possesses a valid meter number and sanctioned kW load matching APERC category. | Flag relational defect. |
| **7. Transformer / Pole Topology Distribution** | `network_gis.transformer`, `network_gis.pole` | Verify realistic fan-out and valid parent transformer assignments. | Average 45.0 poles per DTS. Every mapped pole references an existing transformer in the same division. Nullable pole `POL-EDGE-GAP-001` has `transformer_id IS NULL` and `mapping_status = 'UNRESOLVED_SURVEY'`. | Correct generator logic. |
| **8. Outage Lifecycle & Timestamp Validity** | `oms.outage` | Verify chronological timestamp progression and status semantics. | `outage_start_at <= source_updated_at`. If `status = 'RESTORED'`, `restoration_at IS NOT NULL` and `restoration_at >= outage_start_at`. If `status = 'ACTIVE'`, `restoration_at IS NULL` (never invented). | Prevent false ETR claim. |
| **9. Work-Order & Outage Consistency / Conflicts** | `oms.outage`, `wfm.work_order` | Validate clean agreement on normal records and intentional detection on conflict records. | Clean outages have aligned work orders (`RESTORED` $\rightarrow$ `COMPLETED`). Outage `OUT-CONFLICT-01` (`RESTORED`) paired with `WO-CONFLICT-01` (`ON_SITE`/`REPAIRING`) deterministically triggers `OMS_WFM_STATUS_CONFLICT` alert. | Fail discrepancy tests. |
| **10. Deterministic Generation (Seed Verification)** | Generator CLI | Prove identical seeds produce bit-for-bit identical database rows. | Running generator twice with `--seed=20261130` outputs identical SHA-256 table checksums and record counts. | Fix non-deterministic PRNG. |
| **11. Repeated-Query Determinism** | FastAPI Gateway `/api/v1/gateway/query` | Guarantee semantic parser and tool execution return consistent, identical answers across 10 repeated queries. | 10 consecutive identical queries (e.g. `"How many poles are in Siripuram?"`) return identical counts and explanations with 100% precision. | Eliminate stochastic jitter. |
| **12. GIS Query Performance & Pagination** | `GET /api/v1/gis/area/{area}/assets` | Verify sub-50ms database query execution and pagination limits at 13,501-pole scale. | Area asset retrieval executes under 50ms using spatial index. Default limit (500) and gateway limit (2,000) enforce pagination flags without silent truncation. | Optimize spatial indexes. |

---

## 3. Performance & Resource Benchmarking Targets

At the expanded 13,501-pole / 12,001-consumer profile, the test harness enforces the following execution performance thresholds:

| Operation | Baseline Prototype (`demo` 2.4k poles) | Target Threshold (`expanded` 13.5k poles) | Hard Timeout Limit |
| :--- | :---: | :---: | :---: |
| **Full DB Seeding Duration (Bulk Insert)** | ~12.6 seconds | **< 35.0 seconds** | 60 seconds |
| **Area GIS Query (`Siripuram` ~1,500 assets)** | ~18 ms | **< 45 ms** | 100 ms |
| **Upstream Hierarchy Path Traversal** | ~8 ms | **< 15 ms** | 50 ms |
| **Scalar Asset Count Query (Indexed)** | ~4 ms | **< 8 ms** | 25 ms |
| **Full Pytest Suite Run (268+ tests)** | ~8.5 seconds | **< 18.0 seconds** | 30 seconds |
