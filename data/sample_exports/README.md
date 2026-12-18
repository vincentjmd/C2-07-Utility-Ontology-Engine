# C2-07 Utility Ontology Engine — Representative Sample Datasets

**Export Date:** `2026-11-27 10:53:27 UTC`
**Database Engine:** PostgreSQL 16.6 (`utility_ontology_db`)

---

## 1. Executive Summary & Synthetic Data Disclosure

> [!IMPORTANT]
> **Synthetic Data Disclosure:** All geographical coordinates, administrative boundaries, substation names, feeder topologies, transformers, poles, consumer account records, outage events, work orders, and complaints contained in this directory are **entirely synthetic demonstration fixtures**.
> They are algorithmically generated for spatial filtering validation, role-based boundary testing, and UI ontology demonstration. They do **not** contain or represent real-world confidential, operational, or customer data of the Andhra Pradesh Eastern Power Distribution Company Limited (APEPDCL) or the Government of Andhra Pradesh.
> All consumer names are fictional, addresses are synthetic, and telephone numbers follow strict masked patterns (`+91-XXXXX-#####`).

This sample dataset package exports **representative records (~10–15 rows per table)** from the live PostgreSQL database (`utility_ontology_db`). It provides a self-contained, offline view of the multi-schema ontology and foreign-key integrity.

---

## 2. Directory & Schema Structure

The sample files are organised strictly according to the 5 operational database schemas:

```text
data/sample_exports/
├── README.md                           <- Technical documentation & inspection guide
├── export_manifest.csv                 <- Table-by-table row count inventory & export date
├── data_dictionary.csv                 <- Schema data dictionary (PK/FK/types/descriptions)
├── joined_operational_example.csv      <- Multi-system joined operational traversal
├── network_gis/                        <- Physical Power Grid & Geospatial Topology
│   ├── area_boundary.csv               (7 rows: municipal division polygons)
│   ├── substation.csv                  (2 rows: 33/11kV substations)
│   ├── feeder.csv                      (6 rows: 11kV distribution feeders)
│   ├── transformer.csv                 (15 rows: distribution transformers DTS)
│   └── pole.csv                        (15 rows: low-tension utility poles)
├── cis/                                <- Customer Information System
│   ├── consumer.csv                    (15 rows: customer accounts with masked PII)
│   ├── service_connection.csv          (15 rows: electrical connections & meters)
│   └── complaint.csv                   (12 rows: grievance & no-power complaints)
├── oms/                                <- Outage Management System
│   └── outage.csv                      (12 rows: active, restored, cancelled & edge cases)
├── wfm/                                <- Workforce Management System
│   └── work_order.csv                  (9 rows: field crew dispatches & restoration stages)
└── audit/                              <- Governance & Policy Audit Logs
    ├── gateway_query_audit_log.csv     (12 rows: query requests & policy decisions)
    └── tool_execution_trace.csv        (11 rows: deterministic tool execution traces)
```

---

## 3. Referential Integrity Guarantee

The sample package was exported using a **coherent slice strategy** rather than uncoordinated random sampling:
1. `feeder.substation_id` references valid rows in `substation.csv`.
2. `transformer.feeder_id` references valid rows in `feeder.csv`.
3. `transformer.area_id` references valid rows in `area_boundary.csv`.
4. `pole.transformer_id` references valid rows in `transformer.csv`.
5. `service_connection.pole_id` references valid rows in `pole.csv`.
6. `service_connection.customer_id` references valid rows in `consumer.csv`.
7. `outage.affected_transformer_id` references valid rows in `transformer.csv`.
8. `work_order.outage_id` references valid rows in `outage.csv`.
9. `complaint.customer_id` references valid rows in `consumer.csv`.
10. `complaint.related_outage_id` references valid rows in `outage.csv` (or is empty).
11. `tool_execution_trace.request_id` references valid rows in `gateway_query_audit_log.csv`.

---

## 4. Joined Operational Traversal Example

The file `joined_operational_example.csv` demonstrates an end-to-end traversal across all 5 operational systems:
- **Consumer:** `CONS-VSP-0000001` (*Consumer 1*, Central Division)
- **Meter / Connection:** `MTR-VSP-0000001` / `CONN-VSP-0000001`
- **Utility Pole:** `POL-VSP-000001` (`P-00001`)
- **Distribution Transformer:** `DTS-VSP-0001` (`TR-0001`, Siripuram Area)
- **11kV Feeder:** `FDR-VSP-001` (*Siripuram 33/11kV Substation Feeder 1*)
- **33/11kV Substation:** `SUB-VSP-001` (*Siripuram 33/11kV Substation*)
- **Active Outage:** `OUT-VSP-ACT-0001` (Status: `ACTIVE`, Cause: `EQUIPMENT_FAILURE`, ETA: `None`)
- **Dispatched Work Order:** `WO-VSP-0001` (Status: `ON_SITE`, Stage: `REPAIRING`, Crew: `CREW-NTRAL-02`, Priority: `CRITICAL`)
- **Linked Customer Complaint:** `CMP-VSP-00001` (Category: `NO_POWER`, Status: `IN_PROGRESS`)

---

## 5. Instructions for Validating the CSV Files

### In Any Standard Spreadsheet Application:
1. Open any CSV file in `data/sample_exports/<schema>/`.
2. Confirm UTF-8 encoding.
3. Review column names and data types against `data_dictionary.csv`.

### Via Automated Verification Script:
From the repository root directory, run the Python exporter and validation test suite:

**PowerShell (Windows):**
```powershell
$env:PYTHONPATH="."
python scripts/export_sample_data.py
pytest tests/test_sample_data_export.py
```

**Bash / Zsh (Linux / macOS):**
```bash
export PYTHONPATH="."
python scripts/export_sample_data.py
pytest tests/test_sample_data_export.py
```

### Live Database Source of Truth:
PostgreSQL remains the live source of truth for the application. To inspect the full database counts:
```bash
python scripts/seed_database.py --check-only
```
