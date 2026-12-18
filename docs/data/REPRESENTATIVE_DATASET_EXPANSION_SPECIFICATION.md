# Representative Dataset Expansion Specification (Stage 3 Planning Target)
## Deterministic Synthetic Profile Calibrated to Visakhapatnam Urban Grid Norms

**Document Version:** 1.1 (Revised per Review Audit)  
**Date Created:** 2026-11-27  
**Last Updated:** 2026-11-27  
**Project:** TechBharat AI CoE Cohort #2 — C2-07 Utility Ontology Engine  
**Author:** Vincent (Platform & Backend Lead)  
**Status:** **PROPOSED PLANNING SPECIFICATION (Awaiting Mentor & Team Approval)**  

---

## 1. Executive Summary & Objective

The objective of this specification is to define a deterministic, representative synthetic dataset profile for an illustrative slice of the Visakhapatnam metropolitan power distribution network. The profile expands upon the existing prototype fixtures while strictly adhering to:
1. **Mathematical calibration against verified public utility statistics** (APEPDCL & APERC).
2. **100% composite foreign-key referential integrity** across the 5 logical schemas (`network_gis`, `cis`, `oms`, `wfm`, `audit`).
3. **Database-enforced multi-tenant division isolation** (`VISAKHAPATNAM-NORTH`, `VISAKHAPATNAM-CENTRAL`, `VISAKHAPATNAM-SOUTH`).
4. **Reproducible pseudo-random seed generation** guaranteeing repeatable query evaluation.
5. **Phase 1 read-only boundaries** and explicit synthetic disclosure badges.
6. **Clear distinction between administrative boundaries**: Visakhapatnam Operation Circle (142 substations, 1.07M consumers) vs GVMC municipal city boundaries (120 wards). The 4-substation dataset represents a **synthetic demonstration subnetwork**, not actual APEPDCL assets.

---

## 2. Infrastructure Sizing Targets & Sizing Comparison

The representative profile establishes a balanced, realistic urban distribution network across 4 substations and 3 operational divisions:

| Entity / Dimension | Baseline Prototype (`demo` Scale) | **Stage 3 Representative Target** | Exact Sizing / Ratio | Structural & Calibration Rationale |
| :--- | :---: | :---: | :---: | :--- |
| **Primary Substations (33/11 kV)** | 4 | **4** | 1 Central, 1 North, 2 South | Synthetic demonstration subnetwork serving the 3 operational divisions. |
| **11 kV Distribution Feeders** | 16 | **20** | Exactly **5.0 feeders / substation** | Calibrated to APEPDCL corporate average of 4.68 feeders/substation. |
| **Distribution Transformers (DTS)** | 160 | **300** | Exactly **15.0 DTS / feeder** | Aligns with urban distribution corridor engineering conventions. |
| **LT Distribution Poles** | 2,401 | **13,501** | Exactly **45.0 poles / DTS** (avg) | Structural in-line routing poles (conductor spans) plus service tap-off poles. |
| **Service Connections & Consumers** | 12,001 | **12,001** | Preserved Planning Baseline | Exactly **40.0 consumers / DTS** average across 300 transformers. |
| **Active Outages (OMS)** | 40 | **70** | Synthetic Demonstration Count | Deterministic snapshot of active fault conditions across 20 feeders. |
| **Restored Outages (OMS)** | 120 | **230** | Synthetic Demonstration Count | Deterministic 24h historical restoration records for reliability index auditing. |
| **Total Outages (OMS)** | 160 | **300** | $70\text{ Active} + 230\text{ Restored}$ | Exactly 300 total outage event records. |
| **Work Orders (WFM)** | 160 | **300** | Synthetic Demonstration Count | Field maintenance tickets mapped to active, restored, and preventative events. |
| **Consumer Complaints (CIS)** | 300 | **550** | Synthetic Demonstration Count | Inquiries, voltage complaints, and billing issues mapped to consumers and outages. |

> [!NOTE]
> All operational event volumes (outages, work orders, complaints) are **synthetic demonstration quantities** calibrated to test system observability, master-detail tracing, and discrepancy detection. They do **not** represent statistically observed fault or failure rates from APEPDCL.

---

## 3. Division Allocation & Spatial Envelope

To ensure geographic fidelity, mathematical precision, and rigorous cross-division isolation testing, the expanded profile is distributed across three configured operational divisions.

### 3.1 Division Topological Hierarchy

```
                                  VISAKHAPATNAM CIRCLE DEMO (4 Substations, 20 Feeders, 300 DTS)
                                                              │
                   ┌──────────────────────────────────────────┼──────────────────────────────────────────┐
                   ▼                                          ▼                                          ▼
      VISAKHAPATNAM-CENTRAL                       VISAKHAPATNAM-NORTH                        VISAKHAPATNAM-SOUTH
   • 1 Substation (SUB-VSP-001)               • 1 Substation (SUB-VSP-002)               • 2 Substations (SUB-003, SUB-004)
   • 6 Feeders (FDR-001 to 006)               • 6 Feeders (FDR-007 to 012)               • 8 Feeders (FDR-013 to 020)
   • 90 Transformers (DTS)                    • 90 Transformers (DTS)                    • 120 Transformers (DTS)
   • 4,001 Poles (incl. POL-EDGE-GAP-001)     • 4,000 Poles                              • 5,500 Poles
   • 3,601 Consumers (incl. CONS-EDGE-01)     • 3,600 Consumers                          • 4,800 Consumers
   • 3,601 Connections (incl. CONN-EDGE-01)   • 3,600 Connections                        • 4,800 Connections
   • 25 Active / 75 Restored Outages          • 20 Active / 75 Restored Outages          • 25 Active / 80 Restored Outages
   • 100 Work Orders                          • 90 Work Orders                           • 110 Work Orders
   • 180 Complaints                           • 170 Complaints                           • 200 Complaints
   • Siripuram, Waltair, Asilmetta            • Madhurawada, Rushikonda, Yendada         • Gajuwaka, Kurmannapalem
```

### 3.2 Exact Division Breakdown & Arithmetic Verification

All counts are strictly deterministic and sum exactly to the circle planning totals:

| Metric | Central Division (`VISAKHAPATNAM-CENTRAL`) | North Division (`VISAKHAPATNAM-NORTH`) | South Division (`VISAKHAPATNAM-SOUTH`) | Sum Verification (Total Target) |
| :--- | :---: | :---: | :---: | :---: |
| **Substations** | 1 (`SUB-VSP-001`) | 1 (`SUB-VSP-002`) | 2 (`SUB-VSP-003`, `SUB-VSP-004`) | $1 + 1 + 2 = \mathbf{4}$ |
| **Feeders** | 6 | 6 | 8 | $6 + 6 + 8 = \mathbf{20}$ |
| **Transformers (DTS)** | 90 | 90 | 120 | $90 + 90 + 120 = \mathbf{300}$ |
| **LT Distribution Poles** | 4,001 *(Includes `POL-EDGE-GAP-001`)* | 4,000 | 5,500 | $4,001 + 4,000 + 5,500 = \mathbf{13,501}$ |
| **Consumer Accounts** | 3,601 *(Includes `CONS-EDGE-PENDING-01`)* | 3,600 | 4,800 | $3,601 + 3,600 + 4,800 = \mathbf{12,001}$ |
| **Service Connections** | 3,601 *(Includes `CONN-EDGE-PENDING-01`)* | 3,600 | 4,800 | $3,601 + 3,600 + 4,800 = \mathbf{12,001}$ |
| **Active Outages (OMS)** | 25 | 20 | 25 | $25 + 20 + 25 = \mathbf{70}$ |
| **Restored Outages (OMS)** | 75 | 75 | 80 | $75 + 75 + 80 = \mathbf{230}$ |
| **Total Outages (OMS)** | 100 | 95 | 105 | $100 + 95 + 105 = \mathbf{300}$ |
| **Work Orders (WFM)** | 100 | 90 | 110 | $100 + 90 + 110 = \mathbf{300}$ |
| **Customer Complaints (CIS)** | 180 | 170 | 200 | $180 + 170 + 200 = \mathbf{550}$ |
| **Primary Localities Covered** | Siripuram, Waltair Uplands, Asilmetta, Dwaraka Nagar | Madhurawada, Rushikonda, Yendada, IT SEZ | Gajuwaka, Steel Plant, Kurmannapalem | **7 Distinct Localities** |

> [!IMPORTANT]
> **Arithmetic Resolution of Edge Cases:**
> In accordance with the relational schema in `scripts/seed_database.py`, edge case assets are explicitly assigned to `VISAKHAPATNAM-CENTRAL`:
> - `CONS-EDGE-PENDING-01`: `division_id = 'VISAKHAPATNAM-CENTRAL'`
> - `CONN-EDGE-PENDING-01`: `division_id = 'VISAKHAPATNAM-CENTRAL'`
> - `POL-EDGE-GAP-001`: `division_id = 'VISAKHAPATNAM-CENTRAL'`
> Consequently, Central division contains exactly 3,601 consumers, 3,601 connections, and 4,001 poles. The division totals sum exactly to **12,001 consumers**, **12,001 connections**, and **13,501 poles** without arithmetic discrepancies or unassigned records.

---

## 4. Entity Specifications & Technical Characteristics

### 4.1 Transformer & Feeder Specifications
- **Voltage Classes:** Primary 33 kV step-down to 11 kV; secondary 11 kV step-down to 415 V (three-phase) / 240 V (single-phase).
- **Transformer Capacities:** Modeled across standard Indian utility ratings:
  - `25 kVA` (5%): Light commercial or residential dead-ends.
  - `63 kVA` (25%): Low-density residential lanes.
  - `100 kVA` (45%): Standard urban distribution standard.
  - `250 kVA` (20%): Dense residential apartment corridors and commercial markets.
  - `500 kVA` (5%): Industrial commercial centers.
- **Operating Status:** ~95% `IN_SERVICE`, ~3% `FAILED` / `MAINTENANCE`, ~2% `ISOLATED`.

### 4.2 Low-Tension (LT) Distribution Poles
- **Pole Construction Types:**
  - `CONCRETE_PSCC` (Pre-stressed Cement Concrete): 70% (standard urban street distribution).
  - `STEEL_TUBULAR`: 20% (heavy-traffic intersections and corner spans).
  - `RAIL_POLE`: 10% (legacy transmission feeder spurs).
- **Spatial Distribution:** Poles distributed along feeder corridors within 0.00015° to 0.0012° cluster radii from their assigned distribution transformer, remaining strictly within the bounding box of their assigned locality polygon.

### 4.3 Consumer & Service Connection Classifications
In accordance with APERC tariff classifications:
- **`DOMESTIC` (Category I):** 72% of total accounts (sanctioned load 1.0 – 5.0 kW; single-phase `1_PHASE` or three-phase `3_PHASE`).
- **`COMMERCIAL` (Category II):** 18% of total accounts (sanctioned load 3.0 – 25.0 kW; retail shops, offices, restaurants).
- **`INDUSTRIAL` (Category III):** 6% of total accounts (sanctioned load 20.0 – 100.0 kW; small factories, workshops, flour mills).
- **`AGRICULTURAL / GENERAL` (Category IV/V):** 4% of total accounts (water pumping, street lighting, public institutions).

---

## 5. Security Architecture & Customer Service Authorization Scope

### 5.1 Role-Based Access Control (RBAC) Governance

All five simulated operator personas in `AppHeader.tsx` map strictly to the four authorized backend roles defined in `backend/app/auth.py`:

| Persona / Display Label | Backend Role Claim (`role`) | Backend Division Scope (`division_scope`) | Data Access Scope | PII Redaction Policy |
| :--- | :--- | :--- | :--- | :--- |
| **Control Room Operator** | `control_room` | `ALL` | Full circle network topology, active outages, telemetry. | Full operational visibility; unredacted grid identifiers. |
| **Customer Service Agent** | `customer_service` | `ALL` | Full circle read access for complaint intake & consumer status. | **Strict PII Redaction**: Consumer phone, email, and meter reading masked. |
| **Field Engineer (North)** | `field_engineer` | `VISAKHAPATNAM-NORTH` | Strictly isolated to North division assets, outages, and work orders. | Operational work orders in North only; cross-division access forbidden. |
| **Field Engineer (South)** | `field_engineer` | `VISAKHAPATNAM-SOUTH` | Strictly isolated to South division assets, outages, and work orders. | Operational work orders in South only; cross-division access forbidden. |
| **Compliance Auditor** | `auditor` | `ALL` | Full circle read-only access to audit traces and execution logs. | Complete audit trail visibility; cannot issue queries or operational overrides. |

### 5.2 Resolution of Customer Service Authorization Scope

> [!IMPORTANT]
> **Authoritative Security Decision:**
> 1. **Backend JWT Authorization Authority:** The intended and enforced authorization scope for `customer_service_agent` is **circle-wide (`ALL`)**, cryptographically signed in the backend JWT claims (`backend/app/routers/auth.py`). Customer service personnel in a centralized utility call center must be able to address inquiries from consumers across any division in the circle.
> 2. **Frontend Division Dropdown is UI-Only:** The division selector in the frontend header (`AppHeader.tsx`) is strictly an **operator viewing convenience filter** to help call center agents focus on a specific division while speaking to a customer. It is **never an authorization control**.
> 3. **Non-Bypassable Backend Enforcement:** Backend RBAC remains the sole authoritative gatekeeper. When a user with a restricted division scope (such as `field_engineer_north`) queries the database, the backend SQL layer dynamically enforces `WHERE division_id = :division_id`. Client-side tampering cannot bypass backend authorization.
> 4. **Consumer PII Redaction:** Consumer personal PII (mobile phone, email, precise home address) is redacted at the backend query layer for all customer service queries in compliance with utility consumer data protection guidelines.

---

## 6. Engineered Anomaly & Operational Edge-Case Suite

To validate the deterministic gateway's truthfulness, reasoning, and policy boundaries at the expanded scale, specific reference edge cases are deterministically embedded:

1. **Topological Gap — Unmapped Distribution Pole (`POL-EDGE-GAP-001`):**
   - Pole located in Central division with `transformer_id = NULL` and `mapping_status = 'UNRESOLVED_SURVEY'`.
   - *Expected Engine Behavior:* Upstream tracing reports the pole as unmapped without crashing or synthesizing a false parent transformer.
2. **Pending Service Connection (`CONN-EDGE-PENDING-01`):**
   - Service connection for consumer `CONS-EDGE-PENDING-01` with `pole_id = NULL` and `connection_status = 'PENDING_POLE_ALLOCATION'`.
   - *Expected Engine Behavior:* Tracing from consumer reports pending physical allocation; no false pole ID is hallucinated.
3. **Cross-System Discrepancy — OMS vs WFM Conflict (`OUT-CONFLICT-01` vs `WO-CONFLICT-01`):**
   - OMS records outage as `RESTORED` at 14:00 UTC, while WFM records work order as `ON_SITE` / `REPAIRING` at 14:15 UTC.
   - *Expected Engine Behavior:* Engine flags the conflict explicitly: `"Status Discrepancy Detected: OMS Outage OUT-CONFLICT-01 indicates RESTORED, but WFM Work Order WO-CONFLICT-01 indicates ON_SITE / REPAIRING."`
4. **Active Outage with Unknown Restoration ETA (`OUT-ACTIVE-NOETA`):**
   - Active equipment failure outage where `restoration_at = NULL`.
   - *Expected Engine Behavior:* Engine explicitly informs the caller: `"Restoration timestamp is not provided in source OMS records; restoration is not estimated."`
5. **Stale Record Latency Detection (`OUT-STALE-01`):**
   - Outage ticket with `source_updated_at` older than 48 hours without restoration closure.
   - *Expected Engine Behavior:* Engine flags the latency condition in the evidence drawer.
6. **Isolated Feeder Protection:**
   - Feeder `FDR-VSP-005` in North division configured with multiple transformers, allowing isolation testing where transformer outages do not bleed across sibling branches.

---

## 7. Seed Reproducibility & Generation Invariants

- **Pseudo-Random Number Generator Seed:** Fixed deterministic seed `SEED = 20261130` for standard generation.
- **Timestamp Reproducibility:** Base simulation reference timestamp fixed to `2026-11-26T00:00:00Z` with deterministic offsets.
- **Runtime Timestamps Distinct from Source Timestamps:**
  - `source_updated_at`: Embedded in database records as the simulated historical operational timestamp.
  - `retrieved_at` / `executed_at`: Captured at runtime by PostgreSQL `clock_timestamp()` upon actual gateway query execution.
