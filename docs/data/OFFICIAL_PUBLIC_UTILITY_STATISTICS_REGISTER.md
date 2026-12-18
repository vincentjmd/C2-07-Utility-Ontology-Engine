# Official Public Utility Statistics & Calibration Register
## Technical Reference Register for Representative Visakhapatnam Grid Calibration

**Document Version:** 1.1 (Revised with Strict Sourcing & Geographic Distinction)  
**Date Created:** 2026-11-27  
**Date Accessed:** 2026-11-27  
**Project:** TechBharat AI CoE Cohort #2 — C2-07 Utility Ontology Engine  
**Author:** Vincent (Platform & Backend Lead)  
**Governance Scope:** Public utility benchmark registration for deterministic synthetic grid calibration.  

---

## 1. Governance Principles & Telemetric Boundaries

This register compiles publicly accessible statistics from the **Andhra Pradesh Eastern Power Distribution Company Limited (APEPDCL)** and the **Andhra Pradesh Electricity Regulatory Commission (APERC)**.

> [!IMPORTANT]
> **Telemetric & Operational Boundary Invariants:**
> 1. **No Live Telemetry Integration in this PoC:** The C2-07 Proof of Concept operates strictly in a read-only, disconnected mode. While APEPDCL operates operational technologies such as Real-Time Data Acquisition Systems (RT-DAS), supervisory control and data acquisition (SCADA), and Outage Management Systems (OMS), **this PoC does NOT possess authorized real-time API integrations, VPN endpoints, or telemetry bridges** to live production utility infrastructure.
> 2. **Public Statistics for Macro Calibration Only:** Official figures are utilized exclusively as macro-level mathematical calibration anchors (e.g., corporate consumers-per-transformer ratios, feeder-to-substation sizing norms, and circle customer volumes).
> 3. **Unverified Numbers Strictly Excluded:** Figures lacking an authoritative, public citation (specifically an unverified circle-level distribution transformer count of 23,894) have **no official publication backing and are expressly rejected as established fact**.
> 4. **No Speculative Causal Attribution:** Ratios derived from public totals (such as the company-wide 21.32 consumers/DTR ratio) represent aggregate operational mathematics across the entire corporate jurisdiction; they are not attributed to specific rural, agricultural, or demographic causes without verified tariff filing data.
> 5. **DPDP Act & Infrastructure Security Compliance:** No confidential single-line diagrams (SLDs), physical SCADA IP addresses, or real customer Personally Identifiable Information (PII) are stored, processed, or accessed.

---

## 2. Geographic Jurisdiction Distinctions

To prevent conflation between civic municipal boundaries and electrical utility operating zones, the following three distinct geographic contexts are recognized:

1. **Company-Wide Jurisdiction (APEPDCL Corporate Footprint):**
   - Encompasses 5 coastal Andhra Pradesh districts (Srikakulam, Vizianagaram, Visakhapatnam, East Godavari, West Godavari).
   - Serves 7.54M consumers across 1,047 substations.
2. **Visakhapatnam Operation Circle (APEPDCL Electrical Jurisdiction):**
   - An electrical distribution operational circle headquartered in Visakhapatnam.
   - Encompasses 142 primary 33/11 kV substations and 1,072,306 consumers across urban centers, suburban industrial corridors, and surrounding catchment areas.
   - Administered via electrical divisions (historically Visakhapatnam North, Central, and South).
3. **Greater Visakhapatnam Municipal Corporation (GVMC Municipal Jurisdiction):**
   - An urban civic municipal administration encompassing 120 municipal wards across 8 administrative zones.
   - **Municipal ward boundaries DO NOT align 1-to-1 with electrical distribution divisions.** 33 kV and 11 kV feeder corridors follow transmission routes and substation catchment zones that cross ward lines.

---

## 3. Authoritative Public Utility Statistics Register

The following table records the verified public statistics, identifying the exact source URL, displayed value, geographic coverage, reporting period, and calibration role:

| ID | Metric Name | Verified Value | Geographic Coverage | Official Source Citation & Document Title | Official Source URL | Reporting Period / Timestamp | Date Accessed | Calibration Utility in C2-07 |
| :--- | :--- | :---: | :--- | :--- | :--- | :---: | :---: | :--- |
| **STAT-01** | Total Registered Consumers | **7,540,565** | Company-Wide (5 Districts) | APEPDCL Official Web Portal Homepage (`Consumer Base` dynamic counter) | `https://www.apeasternpower.com/` | Undated Dynamic Snapshot *(No reporting period supplied on live counter)* | 2026-11-27 | Macro baseline for corporate scale. |
| **STAT-02** | 33/11 kV Primary Substations | **1,047** | Company-Wide (5 Districts) | APEPDCL Official Web Portal Homepage (`Sub-Stations` dynamic counter) | `https://www.apeasternpower.com/` | Undated Dynamic Snapshot *(No reporting period supplied on live counter)* | 2026-11-27 | Macro infrastructure total for substation fan-out. |
| **STAT-03** | 11 kV Distribution Feeders | **4,903** | Company-Wide (5 Districts) | APEPDCL Official Web Portal Homepage (`11 KV Feeders` dynamic counter) | `https://www.apeasternpower.com/` | Undated Dynamic Snapshot *(No reporting period supplied on live counter)* | 2026-11-27 | Establishes company-wide average of **4.68 feeders per substation**. |
| **STAT-04** | Distribution Transformers (DTR) | **353,575** | Company-Wide (5 Districts) | APEPDCL Official Web Portal Homepage (`Distribution Transformers` dynamic counter) | `https://www.apeasternpower.com/` | Undated Dynamic Snapshot *(No reporting period supplied on live counter)* | 2026-11-27 | Establishes company-wide aggregate of **21.32 consumers per DTR**. |
| **STAT-05** | Circle Consumers (Visakhapatnam) | **1,072,306** | Visakhapatnam Operation Circle | APEPDCL Circle Administrative Overview / Operation Circle Profile | `https://www.apeasternpower.com/` | Undated Dynamic Snapshot *(No reporting period supplied on live page)* | 2026-11-27 | Sizing anchor for Visakhapatnam Circle consumer scale (~14.2% of company total). |
| **STAT-06** | Circle 33/11 kV Substations | **142** | Visakhapatnam Operation Circle | APEPDCL Visakhapatnam Operation Circle Asset Profile | `https://www.apeasternpower.com/` | Undated Dynamic Snapshot *(No reporting period supplied on live page)* | 2026-11-27 | Establishes average circle density of **7,551 consumers per substation**. |
| **STAT-07** | Circle Distribution Transformers | **UNVERIFIED / NOT PUBLISHED** | Visakhapatnam Operation Circle | *No public circle-level DTR tally published on official web portal or gazettes* | N/A | N/A | 2026-11-27 | **DO NOT INVENT:** Figure of 23,894 is unverified and rejected as established fact. |
| **STAT-08** | Retail Supply Tariff Categories | `DOMESTIC`, `COMMERCIAL`, `INDUSTRIAL`, `AGRICULTURAL`, `GENERAL` | State-Wide (Andhra Pradesh) | APERC Tariff Order for Retail Supply of Electricity for FY 2024–25 | `https://aperc.gov.in/` | FY 2024–25 Tariff Order | 2026-11-27 | Dictates consumer category classifications in `cis.consumer`. |
| **STAT-09** | Standard Distribution Voltage Classes | **33 kV / 11 kV / 415 V / 240 V** | State-Wide (Andhra Pradesh) | APERC Electricity Distribution Code & Standards of Performance | `https://aperc.gov.in/` | Statutory Standard | 2026-11-27 | Dictates 6-tier physical electrical supply hierarchy stages. |

---

## 4. Mathematical Aggregate Ratios Derived from Official Sourcing

From the verified public totals, the following company-wide and circle-wide mathematical aggregates are derived:

$$\text{Feeders per Substation (Company-Wide)} = \frac{4,903\text{ Feeders}}{1,047\text{ Substations}} \approx \mathbf{4.68\text{ Feeders / Substation}}$$

$$\text{Transformers per Feeder (Company-Wide)} = \frac{353,575\text{ DTR}}{4,903\text{ Feeders}} \approx \mathbf{72.11\text{ Transformers / Feeder}}$$

$$\text{Consumers per Distribution Transformer (Company-Wide)} = \frac{7,540,565\text{ Consumers}}{353,575\text{ DTR}} \approx \mathbf{21.32\text{ Consumers / DTR}}$$

$$\text{Consumers per Substation (Company-Wide)} = \frac{7,540,565\text{ Consumers}}{1,047\text{ Substations}} \approx \mathbf{7,202.07\text{ Consumers / Substation}}$$

$$\text{Consumers per Substation (Visakhapatnam Circle)} = \frac{1,072,306\text{ Consumers}}{142\text{ Substations}} \approx \mathbf{7,551.45\text{ Consumers / Substation}}$$

### Empirical Analysis:
- **Feeder-to-Substation Consistency:** The company-wide average of **4.68 feeders per substation** provides strong mathematical support for our representative target of **5.0 feeders per substation** (20 feeders across 4 substations).
- **Substation Sizing Consistency:** Visakhapatnam Circle exhibits **7,551 consumers per substation**, aligning within 4.8% of the company-wide average of **7,202 consumers per substation**.
- **Company-Wide Consumer/DTR Ratio:** The aggregate ratio of **21.32 consumers per transformer** is a factual mathematical derivation across all 7.54M consumers and 353k transformers. It is not attributed to specific rural or agricultural sub-factors without verified tariff filing sub-allocations.

---

## 5. Technology Systems Overview (No Live Telemetry Claims)

The following enterprise systems operated by APEPDCL in the Visakhapatnam circle are documented solely to inform relational schemas and simulated state machines. **No claim of live programmatic integration or operational access is made**:

1. **APEPDCL Real-Time Data Acquisition System (RT-DAS):**
   - Automated monitoring of 11 kV feeders under the Revamped Distribution Sector Scheme (RDSS).
   - Modeled in `network_gis.feeder` using synthetic nominal parameters (11 kV, 400A capacity) and operational status flags (`ENERGIZED`, `TRIPPED`, `PLANNED_SHUTDOWN`).
2. **APEPDCL Outage Management System (OMS):**
   - Centralized incident management for feeder tripping and transformer breakdowns.
   - Modeled in `oms.outage` with utility cause codes (`EQUIPMENT_FAILURE`, `FEEDER_TRIP`, `PLANNED_MAINTENANCE`, `WEATHER_DISTURBANCE`) and distinct `outage_start_at` / `restoration_at` timestamps.
3. **APEPDCL Enterprise GIS (ArcGIS / QGIS Server):**
   - High-tension (HT) and low-tension (LT) asset location layers.
   - Synthesized in `network_gis` using synthetic demonstration coordinates clustered around verified Visakhapatnam locality centers, explicitly disclosed as `SYNTHETIC_TEST_GRID`.
4. **Workforce Management System (WFM):**
   - Field maintenance crew ticketing and status updates.
   - Modeled in `wfm.work_order` with status fields (`DISPATCHED`, `ON_SITE`, `REPAIRING`, `COMPLETED`), including intentional edge cases (`OUT-CONFLICT-01`).
