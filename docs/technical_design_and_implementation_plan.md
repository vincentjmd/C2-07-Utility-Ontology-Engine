# C2-07 – Utility Ontology Engine: Complete Technical Design & Implementation Plan (Version 1.8 – Approved Frozen Implementation Baseline)

> **Project:** TechBharat AI CoE Cohort #2 | C2-07  
> **Topic:** Governed Natural-Language Interface for Connected Electricity-Utility Data  
> **Fellow / Lead:** Vincent John Mark Dondapati  
> **Intern:** Vanshika Trikha  
> **Mentor:** Y. Anil Kumar  
> **Date:** 7 November 2026 | **Version:** 1.8 Approved Frozen Implementation Baseline  
> **Git Branch:** `ai/initial-implementation`

---

## Executive Summary & Boundary Invariants

The **Utility Ontology Engine (C2-07)** is an enterprise-grade LLM Gateway that bridges natural language queries with connected electricity distribution network data across multiple domain schemas (`network_gis`, `cis`, `oms`, `wfm`, and `audit`).

### Strict Boundary Invariants (Mandatory Workspace Rules)
1. **Read-Only Scope (Phase 1):** Strictly read-only queries. Zero operational writes, no switching commands, no crew dispatch, and no work-order updates.
2. **LLM Sandboxing & Tool Isolation:** The LLM **never** connects directly to PostgreSQL. The LLM **never** constructs or executes unrestricted/raw SQL. All queries are pre-defined parameterized backend repository functions exposed as approved tools.
3. **Gateway Authorization & Scope Enforcement:** Every tool request proposed by the LLM is intercepted and deterministically validated by the FastAPI gateway against:
   - Tool allowlist
   - Strict Pydantic input schema
   - User identity, authenticated role, and geographic/division scope
   - Read-only policy
4. **Data Provenance & Anti-Hallucination:**
   - Every returned claim must be grounded in source database records.
   - Source update timestamps (`source_updated_at`) are kept strictly distinct from retrieval timestamps (`retrieved_at`).
   - The engine **never** invents restoration estimates or missing topological links. If data is missing or conflicting (e.g. OMS vs WFM status discrepancy), the engine explicitly reports the gap/conflict as an exception.
5. **Database-Enforced Division Integrity & Security Boundary Definition:**
   - **Relational Integrity:** Cross-division parent-child relationships (including area boundaries, substations, feeders, transformers, poles, connections, complaints, outages, and work orders) are strictly prevented at the PostgreSQL engine level via composite foreign keys (`(parent_id, division_id)`). Missing topological links are represented using nullable foreign keys and explicit resolution flags. In PostgreSQL 16, nullable composite foreign keys use column-selective `ON DELETE SET NULL (column_name)` to preserve non-null division scoping.
   - **Security Boundary Clarification:** Composite foreign keys enforce *relational division integrity* at the database constraint level. They do **not** enforce read authorization. Read authorization is strictly enforced by verified JWT claims and gateway repository functions that deterministically inject division filters (`AND division_id = :user_division_scope`) into all parameterized queries before any data is returned. Cross-division `SELECT` protection is an application gateway responsibility.
6. **Database Role Separation, Least Privilege & Default Privileges:**
   - The application runtime connects to PostgreSQL exclusively via `gateway_app_role`.
   - `gateway_app_role` does **not** own any database schemas, tables, or sequences.
   - `gateway_app_role` is granted read-only (`SELECT`) privileges on operational domain schemas (`network_gis`, `cis`, `oms`, `wfm`) and strictly denied `INSERT`, `UPDATE`, `DELETE`, and `TRUNCATE`.
   - `gateway_app_role` is granted append-only privileges (`SELECT`, `INSERT`) on the `audit` schema, with `UPDATE`, `DELETE`, and `TRUNCATE` strictly revoked.
   - Default privileges (`ALTER DEFAULT PRIVILEGES`) are configured for the migration owner role (`utility_admin_role`) so that future tables created in operational schemas automatically grant only `SELECT`, and future tables in the audit schema grant only `SELECT, INSERT` to `gateway_app_role`, preserving runtime write and update restrictions permanently.

---

## 1. Requirements Traceability Matrix

| Requirement Area | Specification in PDF v1.2 | Architectural Governance Rule | Technical Plan Reference |
| :--- | :--- | :--- | :--- |
| **Relational Hierarchy** | Substation → Feeder → DTS → Pole → Connection → Consumer | PostgreSQL multi-schema (`network_gis`, `cis`, `oms`, `wfm`, `audit`); composite FKs | Section 2 (Database Architecture) |
| **Gateway Boundary** | LLM interprets intent; backend validates & queries | No raw SQL, no direct DB access, parameterized queries only | Section 4 & 5 (Gateway & Tools) |
| **Synthetic Dataset** | Realistic distribution, illustrative mentor sizing, Visakhapatnam geographic context | One connected dataset; synthetic GIS data disclosure; proposal approved before generation | Section 3 (Synthetic Design & Sizing) |
| **GIS Visualization** | Coordinates for DTS, poles, substations; area-based search | Multi-boundary resolution, city-wide search, post-resolution division filtering, OSM compliance | Section 6 (GIS & Mapping) |
| **Operational Correlation** | Connect outage (OMS), work orders (WFM), complaints (CIS) to network | Model status conflicts, stale timestamps, missing links via nullable FKs & selective SET NULL | Section 2 & 5 (Operational Correlation) |
| **Identity & Scope** | Role & division-level access control | Test denied requests before DB access; environment-gated demo JWTs with verified claims | Section 8 (Auth & Security) |
| **Audit & Governance** | Request ID, tool calls, policy decisions, timestamps, trace | Two-table parent-child audit structure; application-level append-only role | Section 8 (Audit Logging) |
| **Testing & Evaluation** | Repeatability, hierarchy correctness, GIS accuracy, gap handling | Labelled test suites; verify commands and pass counts; cross-division rejection tests | Section 10 (Testing & Evaluation) |
| **Voice Querying** | Optional voice input supported alongside text | Web Speech API with typed fallback; mock payload testing | Section 7.3 (Voice Input Architecture) |

---

## 2. Domain Semantic Model & Database Architecture

### 2.1 Logical Schema Architecture
One single PostgreSQL database with 5 logical schemas:
1. `network_gis`: Distribution assets, topological electrical connectivity, spatial coordinates, and division-scoped area boundaries (including circle-wide extent).
2. `cis`: Customer accounts, service connections, customer complaints.
3. `oms`: Outage events, affected network components, start/restoration times.
4. `wfm`: Field work orders, assigned crews, field status, restoration updates.
5. `audit`: Relational parent-child audit logs (`gateway_query_audit_log` and `tool_execution_trace`) configured with application-level append-only permissions.

```
                    ┌───────────────────────────────────────────────┐
                    │            POSTGRESQL DATABASE                │
                    └──────────────────────┬────────────────────────┘
                                           │
         ┌──────────────────┬──────────────┼──────────────┬──────────────────┐
         │                  │              │              │                  │
         ▼                  ▼              ▼              ▼                  ▼
┌─────────────────┐ ┌─────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────────────┐
│   network_gis   │ │     cis     │ │    oms     │ │    wfm     │ │       audit        │
├─────────────────┤ ├─────────────┤ ├────────────┤ ├────────────┤ ├────────────────────┤
│ • area_boundary │ │ • consumer  │ │ • outage   │ │ • work_    │ │ • gateway_query_   │
│ • substation    │ │ • service_  │ │            │ │   order    │ │   audit_log        │
│ • feeder        │ │   connection│ │            │ │            │ │   (Parent Request) │
│ • transformer   │ │ • complaint │ │            │ │            │ │ • tool_execution_  │
│ • pole          │ │             │ │            │ │            │ │   trace (Child)    │
└─────────────────┘ └─────────────┘ └────────────┘ └────────────┘ └────────────────────┘
```

---

### 2.2 Complete Entity-Relationship (ER) Diagram (with Database-Enforced Division Integrity)

```mermaid
erDiagram
    area_boundary ||--o{ substation : "bounds (same division 1:N)"
    area_boundary ||--o{ transformer : "bounds (same division 1:N)"
    
    substation ||--o{ feeder : "feeds (same division 1:N)"
    feeder ||--o{ transformer : "steps down (same division 1:N)"
    transformer ||--o{ pole : "distributes to (same division 1:N)"
    pole ||--o{ service_connection : "terminates at (same division 0..1:N)"
    consumer ||--o{ service_connection : "owns (same division 1:N)"
    consumer ||--o{ complaint : "files (same division 1:N)"
    
    transformer ||--o{ outage : "affected by (same division 0..1:N)"
    feeder ||--o{ outage : "affected by (same division 0..1:N)"
    
    outage ||--o{ work_order : "repaired by (same division 1:N)"
    outage ||--o{ complaint : "references (same division 0..1:N)"

    gateway_query_audit_log ||--o{ tool_execution_trace : "traces (1:N)"

    area_boundary {
        varchar area_id PK
        varchar division_id "UK (area_id, division_id)"
        varchar area_name "Expression Index: LOWER(area_name) per division"
        decimal min_latitude
        decimal max_latitude
        decimal min_longitude
        decimal max_longitude
        decimal center_latitude
        decimal center_longitude
        timestamptz source_updated_at
    }

    substation {
        varchar substation_id PK
        varchar division_id "UK (substation_id, division_id)"
        varchar area_id "FK (area_id, division_id)"
        varchar substation_name
        varchar status
        decimal latitude
        decimal longitude
        decimal voltage_kv
        decimal capacity_mva
        timestamptz source_updated_at
    }

    feeder {
        varchar feeder_id PK
        varchar division_id "UK (feeder_id, division_id)"
        varchar substation_id "FK (substation_id, division_id)"
        varchar feeder_name
        varchar status
        decimal operating_voltage_kv
        decimal max_capacity_amps
        timestamptz source_updated_at
    }

    transformer {
        varchar transformer_id PK
        varchar division_id "UK (transformer_id, division_id)"
        varchar feeder_id "FK (feeder_id, division_id)"
        varchar area_id "FK (area_id, division_id)"
        varchar transformer_code UK
        varchar status
        decimal capacity_kva
        decimal latitude
        decimal longitude
        timestamptz source_updated_at
    }

    pole {
        varchar pole_id PK
        varchar division_id "UK (pole_id, division_id)"
        varchar transformer_id "FK (transformer_id, division_id) NULLABLE"
        varchar pole_code
        varchar pole_type
        varchar status
        varchar mapping_status "MAPPED or UNRESOLVED_SURVEY"
        decimal latitude
        decimal longitude
        timestamptz source_updated_at
    }

    service_connection {
        varchar connection_id PK
        varchar division_id
        varchar pole_id "FK (pole_id, division_id) NULLABLE"
        varchar customer_id "FK (customer_id, division_id)"
        varchar connection_status "CONNECTED or PENDING_POLE_ALLOCATION"
        varchar meter_number UK
        varchar phase_type
        timestamptz source_updated_at
    }

    consumer {
        varchar customer_id PK
        varchar division_id "UK (customer_id, division_id)"
        varchar customer_name
        varchar account_status
        varchar consumer_category
        decimal sanctioned_load_kw
        varchar billing_address
        varchar contact_phone_mask
        timestamptz source_updated_at
    }

    outage {
        varchar outage_id PK
        varchar division_id "UK (outage_id, division_id)"
        varchar affected_transformer_id "FK (affected_transformer_id, division_id) NULLABLE"
        varchar affected_feeder_id "FK (affected_feeder_id, division_id) NULLABLE"
        varchar status
        varchar cause_code
        timestamptz outage_start_at
        timestamptz restoration_at "NULL when active; never invented"
        timestamptz source_updated_at
    }

    work_order {
        varchar work_order_id PK
        varchar division_id
        varchar outage_id "FK (outage_id, division_id)"
        varchar status
        varchar restoration_status
        varchar assigned_crew_id
        varchar priority
        timestamptz source_updated_at
    }

    complaint {
        varchar complaint_id PK
        varchar division_id
        varchar customer_id "FK (customer_id, division_id)"
        varchar related_outage_id "FK (related_outage_id, division_id) NULLABLE"
        varchar category
        varchar status
        text complaint_text
        timestamptz complaint_created_at
        timestamptz complaint_updated_at
    }

    gateway_query_audit_log {
        uuid request_id PK
        varchar session_id
        varchar user_id
        varchar user_role
        varchar division_scope
        text raw_user_query
        varchar resolved_intent
        varchar overall_policy_decision
        text denial_reason
        varchar overall_status
        int total_execution_time_ms
        text error_summary
        timestamptz retrieved_at
    }

    tool_execution_trace {
        uuid trace_id PK
        uuid request_id FK
        int step_index
        varchar tool_name
        jsonb tool_parameters
        varchar tool_policy_decision
        text denial_reason
        varchar execution_status
        int records_returned_count
        jsonb source_record_ids
        int execution_time_ms
        text error_details
        timestamptz executed_at
    }
```

---

### 2.3 Comprehensive Table & Column Definitions (with Database-Enforced Division Consistency)

#### Schema: `network_gis`

1. **`network_gis.area_boundary`**
   - `area_id` (VARCHAR(32), PRIMARY KEY): e.g. `'AREA-VSP-SIRIPURAM'`, `'AREA-VSP-CIRCLE'`
   - `division_id` (VARCHAR(32), NOT NULL): Division code (e.g. `'VISAKHAPATNAM-CENTRAL'`, or `'ALL'` for circle-wide search boundary)
   - `area_name` (VARCHAR(64), NOT NULL): Locality or circle name e.g. `'Siripuram'`, `'Madhurawada'`, `'Gajuwaka'`, `'MVP Colony'`, `'Visakhapatnam'`
   - `min_latitude` (NUMERIC(9,6), NOT NULL): Bounding box south bound
   - `max_latitude` (NUMERIC(9,6), NOT NULL): Bounding box north bound
   - `min_longitude` (NUMERIC(9,6), NOT NULL): Bounding box west bound
   - `max_longitude` (NUMERIC(9,6), NOT NULL): Bounding box east bound
   - `center_latitude` (NUMERIC(9,6), NOT NULL): Center point for map fly-to
   - `center_longitude` (NUMERIC(9,6), NOT NULL): Center point for map fly-to
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Indexes & Constraints:*
     - `uk_area_boundary_division`: `UNIQUE (area_id, division_id)` *(Required anchor for composite foreign keys from substation and transformer)*
     - `idx_area_division_name_unique`: PostgreSQL Unique Expression Index:
       ```sql
       CREATE UNIQUE INDEX idx_area_division_name_unique 
       ON network_gis.area_boundary (division_id, LOWER(area_name));
       ```
     - `idx_area_division`: `CREATE INDEX idx_area_division ON network_gis.area_boundary (division_id);`
     - *Boundary Role Distinction:* The circle-wide boundary (`division_id = 'ALL'`) is reserved strictly for geographic search and spatial resolution; all individual division assets must reference a boundary belonging to their own division.

2. **`network_gis.substation`**
   - `substation_id` (VARCHAR(32), PRIMARY KEY): e.g. `'SUB-VSP-001'`
   - `division_id` (VARCHAR(32), NOT NULL): e.g. `'VISAKHAPATNAM-CENTRAL'`
   - `area_id` (VARCHAR(32), NOT NULL)
   - `substation_name` (VARCHAR(128), NOT NULL): e.g. `'Siripuram 33/11kV Substation'`
   - `status` (VARCHAR(20), NOT NULL): `'OPERATIONAL'`, `'MAINTENANCE'`, `'DECOMMISSIONED'`
   - `latitude` (NUMERIC(9,6), NOT NULL): Latitude in EPSG:4326
   - `longitude` (NUMERIC(9,6), NOT NULL): Longitude in EPSG:4326
   - `voltage_kv` (NUMERIC(5,2), NOT NULL): e.g. `33.00`
   - `capacity_mva` (NUMERIC(5,2), NOT NULL): e.g. `15.00`
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Database-Enforced Division Integrity:*
     - `fk_substation_area_division`: `FOREIGN KEY (area_id, division_id) REFERENCES network_gis.area_boundary(area_id, division_id) ON DELETE RESTRICT`
     - `uk_substation_division`: `UNIQUE (substation_id, division_id)`
     - `idx_substation_coords` (`latitude`, `longitude`)

3. **`network_gis.feeder`**
   - `feeder_id` (VARCHAR(32), PRIMARY KEY): e.g. `'FDR-VSP-001-01'`
   - `substation_id` (VARCHAR(32), NOT NULL)
   - `division_id` (VARCHAR(32), NOT NULL)
   - `feeder_name` (VARCHAR(128), NOT NULL): e.g. `'Waltair Uplands Feeder 1'`
   - `status` (VARCHAR(20), NOT NULL): `'ENERGIZED'`, `'TRIPPED'`, `'PLANNED_SHUTDOWN'`
   - `operating_voltage_kv` (NUMERIC(5,2), NOT NULL DEFAULT 11.00)
   - `max_capacity_amps` (NUMERIC(6,2), NOT NULL DEFAULT 400.00)
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Database-Enforced Division Integrity:*
     - `fk_feeder_substation_division`: `FOREIGN KEY (substation_id, division_id) REFERENCES network_gis.substation(substation_id, division_id) ON DELETE RESTRICT`
     - `uk_feeder_division`: `UNIQUE (feeder_id, division_id)`

4. **`network_gis.transformer` (Distribution Transformer Substation - DTS)**
   - `transformer_id` (VARCHAR(32), PRIMARY KEY): e.g. `'DTS-VSP-001-01-010'`
   - `feeder_id` (VARCHAR(32), NOT NULL)
   - `division_id` (VARCHAR(32), NOT NULL)
   - `area_id` (VARCHAR(32), NOT NULL)
   - `transformer_code` (VARCHAR(64), NOT NULL UNIQUE): Utility plate code e.g. `'TR-1017'`
   - `status` (VARCHAR(20), NOT NULL): `'IN_SERVICE'`, `'FAILED'`, `'ISOLATED'`
   - `capacity_kva` (NUMERIC(6,2), NOT NULL DEFAULT 100.00)
   - `latitude` (NUMERIC(9,6), NOT NULL)
   - `longitude` (NUMERIC(9,6), NOT NULL)
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Database-Enforced Division Integrity:*
     - `fk_transformer_feeder_division`: `FOREIGN KEY (feeder_id, division_id) REFERENCES network_gis.feeder(feeder_id, division_id) ON DELETE RESTRICT`
     - `fk_transformer_area_division`: `FOREIGN KEY (area_id, division_id) REFERENCES network_gis.area_boundary(area_id, division_id) ON DELETE RESTRICT`
     - `uk_transformer_division`: `UNIQUE (transformer_id, division_id)`
     - `idx_dts_coords` (`latitude`, `longitude`)

5. **`network_gis.pole`**
   - `pole_id` (VARCHAR(32), PRIMARY KEY): e.g. `'POL-VSP-001-01-010-001'`
   - `transformer_id` (VARCHAR(32), **NULLABLE**): Nullable for unmapped poles.
   - `division_id` (VARCHAR(32), NOT NULL)
   - `pole_code` (VARCHAR(64), NOT NULL): e.g. `'P-401'`
   - `pole_type` (VARCHAR(32), NOT NULL): `'CONCRETE_PSCC'`, `'STEEL_TUBULAR'`, `'RAIL_POLE'`
   - `status` (VARCHAR(20), NOT NULL): `'ACTIVE'`, `'DAMAGED'`, `'REPLACED'`
   - `mapping_status` (VARCHAR(24), NOT NULL DEFAULT `'MAPPED'`): `'MAPPED'`, `'UNRESOLVED_SURVEY'`, `'FIELD_AUDIT_PENDING'`
   - `latitude` (NUMERIC(9,6), NOT NULL)
   - `longitude` (NUMERIC(9,6), NOT NULL)
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Database-Enforced Division Integrity (Referential Integrity Safe):*
     - `fk_pole_transformer_division`: `FOREIGN KEY (transformer_id, division_id) REFERENCES network_gis.transformer(transformer_id, division_id) ON DELETE RESTRICT`
       *(Under standard PostgreSQL `MATCH SIMPLE`, if `transformer_id IS NULL`, the foreign key check succeeds cleanly without error while preserving valid division_id).*
     - `uk_pole_division`: `UNIQUE (pole_id, division_id)`
     - `chk_pole_mapping`: `CHECK ((transformer_id IS NOT NULL AND mapping_status = 'MAPPED') OR (transformer_id IS NULL AND mapping_status != 'MAPPED'))`

---

#### Schema: `cis` (Customer Information System)

6. **`cis.consumer`**
   - `customer_id` (VARCHAR(32), PRIMARY KEY): e.g. `'CONS-VSP-90001'`
   - `division_id` (VARCHAR(32), NOT NULL)
   - `customer_name` (VARCHAR(128), NOT NULL): Synthetic full name
   - `account_status` (VARCHAR(20), NOT NULL): `'ACTIVE'`, `'SUSPENDED'`, `'DISCONNECTED'`
   - `consumer_category` (VARCHAR(32), NOT NULL): `'DOMESTIC'`, `'COMMERCIAL'`, `'INDUSTRIAL'`, `'AGRICULTURAL'`
   - `sanctioned_load_kw` (NUMERIC(6,2), NOT NULL DEFAULT 3.00)
   - `billing_address` (TEXT, NOT NULL): Anonymized synthetic address
   - `contact_phone_mask` (VARCHAR(20), NOT NULL): Synthetic masked phone e.g. `'+91-XXXXX-12345'`
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Constraints:*
     - `uk_consumer_division`: `UNIQUE (customer_id, division_id)`

7. **`cis.service_connection`**
   - `connection_id` (VARCHAR(32), PRIMARY KEY): e.g. `'CONN-VSP-80001'`
   - `pole_id` (VARCHAR(32), **NULLABLE**)
   - `customer_id` (VARCHAR(32), NOT NULL)
   - `division_id` (VARCHAR(32), NOT NULL)
   - `connection_status` (VARCHAR(32), NOT NULL DEFAULT `'CONNECTED'`): `'CONNECTED'`, `'PENDING_POLE_ALLOCATION'`, `'DISCONNECTED_DEFAULT'`
   - `meter_number` (VARCHAR(64), NOT NULL UNIQUE)
   - `phase_type` (VARCHAR(16), NOT NULL): `'1_PHASE'`, `'3_PHASE'`
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Database-Enforced Division Integrity:*
     - `fk_conn_pole_division`: `FOREIGN KEY (pole_id, division_id) REFERENCES network_gis.pole(pole_id, division_id) ON DELETE RESTRICT`
     - `fk_conn_customer_division`: `FOREIGN KEY (customer_id, division_id) REFERENCES cis.consumer(customer_id, division_id) ON DELETE RESTRICT`
     - `chk_conn_pole`: `CHECK ((pole_id IS NOT NULL AND connection_status != 'PENDING_POLE_ALLOCATION') OR (pole_id IS NULL AND connection_status = 'PENDING_POLE_ALLOCATION'))`

8. **`cis.complaint`**
   - `complaint_id` (VARCHAR(32), PRIMARY KEY): e.g. `'CMP-VSP-2026-0045'`
   - `customer_id` (VARCHAR(32), NOT NULL)
   - `division_id` (VARCHAR(32), NOT NULL)
   - `related_outage_id` (VARCHAR(32), NULL)
   - `category` (VARCHAR(32), NOT NULL): `'NO_POWER'`, `'VOLTAGE_FLUCTUATION'`, `'SPARKING'`, `'BILLING'`
   - `status` (VARCHAR(20), NOT NULL): `'REGISTERED'`, `'ACKNOWLEDGED'`, `'IN_PROGRESS'`, `'RESOLVED'`
   - `complaint_text` (TEXT, NOT NULL)
   - `complaint_created_at` (TIMESTAMPTZ, NOT NULL)
   - `complaint_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Database-Enforced Division Integrity (PostgreSQL 16 Column-Selective SET NULL):*
     - `fk_complaint_customer_division`: `FOREIGN KEY (customer_id, division_id) REFERENCES cis.consumer(customer_id, division_id) ON DELETE RESTRICT`
     - `fk_complaint_outage_division`: `FOREIGN KEY (related_outage_id, division_id) REFERENCES oms.outage(outage_id, division_id) ON DELETE SET NULL (related_outage_id)`
       *(Ensures that if an outage is deleted or unlinked, only `related_outage_id` is set to NULL while the complaint's `division_id` is safely preserved).*

---

#### Schema: `oms` (Outage Management System)

9. **`oms.outage`**
   - `outage_id` (VARCHAR(32), PRIMARY KEY): e.g. `'OUT-VSP-2026-102'`
   - `division_id` (VARCHAR(32), NOT NULL)
   - `affected_transformer_id` (VARCHAR(32), NULL)
   - `affected_feeder_id` (VARCHAR(32), NULL)
   - `status` (VARCHAR(20), NOT NULL): `'ACTIVE'`, `'PARTIALLY_RESTORED'`, `'RESTORED'`, `'CANCELLED'`
   - `cause_code` (VARCHAR(64), NOT NULL): `'EQUIPMENT_FAILURE'`, `'TREE_FALL'`, `'LINE_FAULT'`, `'PLANNED_MAINTENANCE'`
   - `outage_start_at` (TIMESTAMPTZ, NOT NULL)
   - `restoration_at` (TIMESTAMPTZ, NULL): NULL when active. **Never invented.**
   - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
   - *Database-Enforced Division Integrity (PostgreSQL 16 Column-Selective SET NULL):*
     - `fk_outage_transformer_division`: `FOREIGN KEY (affected_transformer_id, division_id) REFERENCES network_gis.transformer(transformer_id, division_id) ON DELETE SET NULL (affected_transformer_id)`
     - `fk_outage_feeder_division`: `FOREIGN KEY (affected_feeder_id, division_id) REFERENCES network_gis.feeder(feeder_id, division_id) ON DELETE SET NULL (affected_feeder_id)`
       *(Ensures only the nullable asset ID column is set to NULL on asset deletion, preserving the non-null `division_id`).*
     - `uk_outage_division`: `UNIQUE (outage_id, division_id)`
     - `chk_affected_asset`: `CHECK (affected_transformer_id IS NOT NULL OR affected_feeder_id IS NOT NULL)`

---

#### Schema: `wfm` (Workforce & Work Order Management)

10. **`wfm.work_order`**
    - `work_order_id` (VARCHAR(32), PRIMARY KEY): e.g. `'WO-VSP-2026-789'`
    - `outage_id` (VARCHAR(32), NOT NULL)
    - `division_id` (VARCHAR(32), NOT NULL)
    - `status` (VARCHAR(20), NOT NULL): `'CREATED'`, `'ASSIGNED'`, `'EN_ROUTE'`, `'ON_SITE'`, `'COMPLETED'`
    - `restoration_status` (VARCHAR(32), NOT NULL): `'PENDING_INSPECTION'`, `'REPAIRING'`, `'TESTING'`, `'POWER_RESTORED'`
    - `assigned_crew_id` (VARCHAR(32), NOT NULL): Synthetic crew code e.g. `'CREW-NORTH-04'`
    - `priority` (VARCHAR(16), NOT NULL): `'HIGH'`, `'MEDIUM'`, `'CRITICAL'`
    - `source_updated_at` (TIMESTAMPTZ, NOT NULL)
    - *Database-Enforced Division Integrity:*
      - `fk_work_order_outage_division`: `FOREIGN KEY (outage_id, division_id) REFERENCES oms.outage(outage_id, division_id) ON DELETE RESTRICT`

---

#### Schema: `audit` (Complete Parent-Child Audit Architecture)

11. **`audit.gateway_query_audit_log` (Parent Request Record)**
    - `request_id` (UUID, PRIMARY KEY DEFAULT gen_random_uuid())
    - `session_id` (VARCHAR(64), NULL)
    - `user_id` (VARCHAR(64), NOT NULL): Extracted from verified JWT (`sub`)
    - `user_role` (VARCHAR(32), NOT NULL): Extracted from verified JWT (`role`)
    - `division_scope` (VARCHAR(32), NOT NULL): Extracted from verified JWT (`division_scope`)
    - `raw_user_query` (TEXT, NOT NULL): Sanitized query
    - `resolved_intent` (VARCHAR(64), NULL)
    - `overall_policy_decision` (VARCHAR(16), NOT NULL): `'ALLOWED'`, `'DENIED'`
    - `denial_reason` (TEXT, NULL)
    - `overall_status` (VARCHAR(16), NOT NULL): `'SUCCESS'`, `'PARTIAL_SUCCESS'`, `'FAILED'`, `'DENIED'`
    - `total_execution_time_ms` (INT, NOT NULL)
    - `error_summary` (TEXT, NULL)
    - `retrieved_at` (TIMESTAMPTZ, NOT NULL DEFAULT clock_timestamp())
    - *Indexes:* `idx_audit_user` (`user_id`), `idx_audit_decision` (`overall_policy_decision`), `idx_audit_retrieved_at` (`retrieved_at`)

12. **`audit.tool_execution_trace` (Child Tool Execution Record - 1:N)**
    - `trace_id` (UUID, PRIMARY KEY DEFAULT gen_random_uuid())
    - `request_id` (UUID, NOT NULL, REFERENCES `audit.gateway_query_audit_log(request_id)` ON DELETE RESTRICT)
    - `step_index` (INT, NOT NULL): Execution order (1, 2, 3...)
    - `tool_name` (VARCHAR(64), NOT NULL)
    - `tool_parameters` (JSONB, NOT NULL)
    - `tool_policy_decision` (VARCHAR(16), NOT NULL): `'ALLOWED'`, `'DENIED'`
    - `denial_reason` (TEXT, NULL)
    - `execution_status` (VARCHAR(16), NOT NULL): `'SUCCESS'`, `'FAILED'`, `'SKIPPED'`
    - `records_returned_count` (INT, NOT NULL DEFAULT 0)
    - `source_record_ids` (JSONB, NULL): Primary keys touched (e.g. `["DTS-VSP-001", "FDR-VSP-01"]`)
    - `execution_time_ms` (INT, NOT NULL)
    - `error_details` (TEXT, NULL)
    - `executed_at` (TIMESTAMPTZ, NOT NULL DEFAULT clock_timestamp())
    - *Indexes:* `idx_trace_request` (`request_id`), `idx_trace_tool` (`tool_name`), `idx_trace_status` (`execution_status`)

---

### 2.4 Database Role Separation, Least Privilege & Default Privileges

To guarantee defense-in-depth and enforce strict read-only operation in Phase 1:
1. **Administrative Migration Role (`utility_admin_role` / `postgres`):**
   - Owns the database, schemas, tables, and sequences.
   - Executes DDL migrations via Alembic.
   - Never exposed to application web requests or API workers.
2. **Runtime Application Role (`gateway_app_role`):**
   - Used exclusively by the FastAPI backend connection pool via `DATABASE_URL`.
   - Owns zero database objects.
   - Granted read-only (`SELECT`) on operational schemas:
     ```sql
     GRANT USAGE ON SCHEMA network_gis, cis, oms, wfm TO gateway_app_role;
     GRANT SELECT ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm TO gateway_app_role;
     REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm FROM gateway_app_role;
     ```
   - Granted append-only (`SELECT, INSERT`) on audit schema:
     ```sql
     GRANT USAGE ON SCHEMA audit TO gateway_app_role;
     GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA audit TO gateway_app_role;
     REVOKE UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA audit FROM gateway_app_role;
     ```
3. **Default Privileges for Future Migrations:**
   To guarantee that future tables created by `utility_admin_role` automatically preserve the least-privilege boundary without manual grant interventions:
   ```sql
   -- Operational domain schemas: Read-only for runtime role
   ALTER DEFAULT PRIVILEGES FOR ROLE utility_admin_role IN SCHEMA network_gis, cis, oms, wfm
     GRANT SELECT ON TABLES TO gateway_app_role;

   -- Audit schema: Append-only for runtime role
   ALTER DEFAULT PRIVILEGES FOR ROLE utility_admin_role IN SCHEMA audit
     GRANT SELECT, INSERT ON TABLES TO gateway_app_role;
   ```
   This guarantees that `gateway_app_role` never inherits write permissions on operational tables or update/delete/truncate permissions on audit tables, even across future Alembic schema migrations.

---

### 2.5 Referential-Integrity-Safe Anomaly & Edge-Case Modeling

In accordance with project integrity invariants and PDF Section 4.3, edge cases and operational discrepancies are modeled **without violating relational foreign-key constraints**:

1. **Topological Gaps via Nullable Foreign Keys & Status Flags:**
   - **Case 1 (Unmapped Pole):** Pole `POL-EDGE-GAP-001` has `transformer_id = NULL` and `mapping_status = 'UNRESOLVED_SURVEY'`. Foreign key constraints remain 100% valid under `MATCH SIMPLE`.
     - *Gateway Behavior:* Upstream hierarchy lookup returns: `"Topology Gap: Pole POL-EDGE-GAP-001 exists in network_gis records, but its upstream distribution transformer relationship is UNRESOLVED (reason: UNRESOLVED_SURVEY). Parent feeder and substation cannot be determined."*
   - **Case 2 (Pending Service Connection):** Service connection `CONN-EDGE-PENDING-01` has `pole_id = NULL` and `connection_status = 'PENDING_POLE_ALLOCATION'`.
     - *Gateway Behavior:* Consumer hierarchy lookup returns: `"Service connection CONN-EDGE-PENDING-01 is in PENDING_POLE_ALLOCATION status. No physical pole link exists in GIS records."*
2. **OMS vs WFM Status Conflict:**
   - Outage `OUT-CONFLICT-01` has `status = 'RESTORED'` (`source_updated_at = 14:00`), but related Work Order `WO-CONFLICT-01` has `status = 'ON_SITE'` and `restoration_status = 'REPAIRING'` (`source_updated_at = 14:15`).
   - *Gateway Behavior:* The gateway checks both records, flags the discrepancy, and reports: *"Status Discrepancy Detected: OMS Outage OUT-CONFLICT-01 indicates RESTORED (source timestamp: 14:00), but WFM Work Order WO-CONFLICT-01 indicates ON_SITE / REPAIRING (source timestamp: 14:15). No resolution is assumed."*
3. **Stale Record Timestamp:**
   - Outage `OUT-STALE-01` with `source_updated_at` older than 48 hours without restoration status. Engine flags freshness latency in the evidence payload.
4. **Missing Restoration ETA:**
   - Outage `OUT-ACTIVE-NOETA` with `restoration_at = NULL`. Engine explicitly reports: *"Restoration timestamp is not provided in OMS source records."*

---

## 3. Coordinated Synthetic Dataset Design & Sizing

### 3.1 Geographic Anchor & Synthetic GIS Disclosure

> [!IMPORTANT]
> **Synthetic GIS Data Disclosure:** The Visakhapatnam geographic coordinates, administrative division boundaries, substation locations, feeder paths, transformer coordinates, and pole placements defined in this project are **entirely synthetic demonstration fixtures**. They are algorithmically generated for system testing, spatial filtering validation, and UI visualization. They do **not** represent the actual confidential, physical, or operational geospatial infrastructure of the Andhra Pradesh Eastern Power Distribution Company Limited (APEPDCL) or the Government of Andhra Pradesh.

- **Geographic Coverage:** Visakhapatnam Metropolitan Distribution Circle context.
- **Bounding Box:**
  - Latitude: `17.650000` to `17.850000` N
  - Longitude: `83.150000` to `83.400000` E
- **Geographic Divisions:**
  - `VISAKHAPATNAM-NORTH` (e.g. MVP Colony, Madhurawada, Rushikonda)
  - `VISAKHAPATNAM-SOUTH` (e.g. Gajuwaka, Steel Plant, Kurmannapalem)
  - `VISAKHAPATNAM-CENTRAL` (e.g. Siripuram, Jagadamba, Waltair Uplands)
  - Circle-Level Extent (`VISAKHAPATNAM` / `CIRCLE_WIDE`)

---

### 3.2 Sizing Analysis: Mentor Ratios vs Canonical CLI Fixtures

#### Mentor Illustrative Sizing Guidelines
- **5–10 feeders per substation**
- **10–15 transformers per feeder**
- **40–50 poles per transformer**
- **30–40 consumers per pole**

#### Mathematical Impact of Mentor Sizing Ratios
If calculated using the mentor's minimum ratios for just **1 single substation**:
$$1\text{ Substation} \times 5\text{ Feeders} \times 10\text{ DTS} \times 40\text{ Poles} \times 30\text{ Consumers} = \mathbf{60,000\text{ Consumers}}$$
At mentor mid-point ratios:
$$1\text{ Substation} \times 7.5\text{ Feeders} \times 12.5\text{ DTS} \times 45\text{ Poles} \times 35\text{ Consumers} \approx \mathbf{147,656\text{ Consumers}}$$

Generating 60,000 to 300,000+ consumers is appropriate for database load testing, but for rapid CI/CD automated test runs and live interactive Leaflet browser rendering without DOM lag, reduced-scale demonstration fixtures are essential.

---

### 3.3 Dataset Comparison Table (Canonical CLI Fixtures)

| Metric / Entity | Mentor Illustrative Sizing Guidelines | Canonical CLI: `test` (Automated Pytest CI) | Canonical CLI: `demo` (Rich UI & Map Clustering) | Canonical CLI: `mentor_full` (Full Scale Target) |
| :--- | :--- | :--- | :--- | :--- |
| **Purpose** | Sizing guidance | Sub-second CI test runs | UI demonstration & map clustering | Full relational volume verification |
| **Substations** | — | 2 | 4 | 2 |
| **Feeders** | 5–10 / sub | 6 (3 / sub) | 16 (4 / sub) | 12 (6 / sub) |
| **Transformers (DTS)** | 10–15 / feeder | 30 (5 / feeder) | 160 (10 / feeder) | 144 (12 / feeder) |
| **Poles** | 40–50 / DTS | 300 (10 / DTS) | 2,400 (15 / DTS) | 6,480 (45 / DTS) |
| **Service Connections & Consumers** | 30–40 / pole | 1,500 (5 / pole) | 12,000 (5 / pole) | 226,800 (35 / pole) |
| **Active Outages (OMS)** | Operational context | 10 | 40 | 120 |
| **Restored Outages (OMS)** | Operational context | 20 | 120 | 400 |
| **Work Orders (WFM)** | Operational context | 30 | 160 | 520 |
| **Customer Complaints (CIS)** | Operational context | 60 | 300 | 1,200 |
| **Labelled Edge Cases** | Gap/Conflict test cases | 10 | 30 | 80 |
| **Actual Ratios (Sub:Fdr:DTS:Pol:Cons)** | 1 : 5–10 : 50–150 : 2k–7.5k : 60k–300k | **1 : 3 : 15 : 150 : 750** | **1 : 4 : 40 : 600 : 3,000** | **1 : 6 : 72 : 3,240 : 113,400** |
| **Target Generation Duration** | — | *Target: < 2s* (Observed: ~2.0s) | *Target: < 10s* (Observed: 12.60s benchmark) | *Target: < 60s (unverified)* |

> [!NOTE]
> Duration targets were initial engineering estimates. During Stage 1 implementation benchmarking, `test` completed in ~2.0s (meeting target), while `demo` (27,216 rows) completed in a measured 12.60 seconds across all multi-schema insertions and foreign-key validations—recorded as an observed benchmark above the estimated 10-second target.

#### Scalable Generator Architecture
The synthetic generator (`scripts/seed_database.py`) is parameterized using a configurable dataclass:
```python
@dataclass
class ScaleConfig:
    feeders_per_substation: int
    transformers_per_feeder: int
    poles_per_transformer: int
    consumers_per_pole: int
```
Switching between canonical CLI fixtures `--scale=test` (1.5k consumers), `--scale=demo` (12k consumers), and `--scale=mentor_full` (226,800 consumers total across two substations, equivalent to 113,400 per substation) requires only passing the flag, preserving identical relational logic, composite foreign keys, and referential integrity.

#### Synthetic Dataset Reconciliation (Base Planned vs Injected Edge Cases)

| Schema & Table | Base Plan (`test`) | Edge Added (`test`) | Final Total (`test`) | Base Plan (`demo`) | Edge Added (`demo`) | Final Total (`demo`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `network_gis.area_boundary` | 7 | 0 | **7** | 7 | 0 | **7** |
| `network_gis.substation` | 2 | 0 | **2** | 4 | 0 | **4** |
| `network_gis.feeder` | 6 | 0 | **6** | 16 | 0 | **16** |
| `network_gis.transformer` | 30 | 0 | **30** | 160 | 0 | **160** |
| `network_gis.pole` | 300 | 1 | **301** | 2,400 | 1 | **2,401** |
| `cis.consumer` | 1,500 | 1 | **1,501** | 12,000 | 1 | **12,001** |
| `cis.service_connection` | 1,500 | 1 | **1,501** | 12,000 | 1 | **12,001** |
| `oms.outage` | 30 | 4 | **34** | 160 | 4 | **164** |
| `wfm.work_order` | 30 | 1 | **31** | 160 | 1 | **161** |
| `cis.complaint` | 60 | 1 | **61** | 300 | 1 | **301** |
| **TOTAL CONNECTED ROWS** | **3,465** | **9** | **3,474** | **27,207** | **9** | **27,216** |

**Injected Edge-Case Inventory:**
1. `POL-EDGE-GAP-001` (`transformer_id = NULL`, `mapping_status = 'UNRESOLVED_SURVEY'`).
2. `CONN-EDGE-PENDING-01` (`pole_id = NULL`, `connection_status = 'PENDING_POLE_ALLOCATION'`) & `CONS-EDGE-PENDING-01`.
3. `OUT-CONFLICT-01` (OMS indicates RESTORED @ 14:00) vs `WO-CONFLICT-01` (WFM indicates ON_SITE / REPAIRING @ 14:15).
4. `OUT-STALE-01` (> 48 hours without restoration update).
5. `OUT-ACTIVE-NOETA` (active outage with `restoration_at = NULL`).
6. `OUT-TEST-NOWORKORDER-01` (unassigned outage without work order) linked to `CMP-TEST-DEL-01`.

---

## 4. Backend Architecture & Gateway Control Plane

### 4.1 System Architectural Flow

```
   [ Utility User: React Frontend ]
                 │
                 ▼ (REST / JSON + Signed Demo JWT in Authorization Header)
   ┌────────────────────────────────────────────────────────────┐
   │             FastAPI Backend (Gateway Engine)               │
   ├────────────────────────────────────────────────────────────┤
   │ 1. Token Verification & User Context Middleware            │
   │    - Validates JWT signature, expiration, and issuer       │
   │    - Extracts verified sub, role, division_scope           │
   │    - Assigns unique request_id (UUID)                      │
   │                                                            │
   │ 2. Intent Resolution (Runtime LLM Planner)                 │
   │    User Query ──► LLM (Structured Function Calling API)    │
   │               ◄── Proposed Tool Call { name, arguments }   │
   │                                                            │
   │ 3. Deterministic Gateway Validation Engine                 │
   │    [Check A] Tool Allowlist Verification                   │
   │    [Check B] Pydantic Schema & Type Validation             │
   │    [Check C] Role-Based Tool Permission Check              │
   │    [Check D] Division / Geographic Scope Verification      │
   │    [Check E] Read-Only Policy Assertion                    │
   │                                                            │
   │ 4. Approved Tool Dispatch & Parameterized SQL Repository   │
   │    Invokes Backend Repository Function                     │
   │    Executes Parameterized SQL with division_scope filter   │
   │    (Verified JWT claims & repository filters enforce       │
   │     read authz; composite FKs enforce relational integrity)│
   │                                                            │
   │ 5. Evidence Assembly & Provenance Enrichment               │
   │    - Attaches source_updated_at and retrieved_at           │
   │    - Gathers source entity IDs                             │
   │    - Runs Anomaly, Gap & Conflict Detector                 │
   │                                                            │
   │ 6. Response Synthesis (LLM Explainer / Template Grounder)  │
   │    Generates final natural-language explanation strictly   │
   │    constrained to retrieved evidence + JSON payload.       │
   │                                                            │
   │ 7. Audit Logging (Asynchronous write to audit schema)      │
   │    - Inserts Parent: audit.gateway_query_audit_log         │
   │    - Inserts Child: audit.tool_execution_trace (1:N)       │
   └────────────────────────────────────────────────────────────┘
                 │
                 ▼
     [ PostgreSQL Domain Schemas ]
```

---

## 5. Approved Read-Only Tool Specifications

The LLM is constrained to selecting from the following fixed-schema tools. It is impossible for the model to submit arbitrary SQL strings.

### Tool Registry Definition

#### 1. `get_transformer_hierarchy`
- **Purpose:** Upstream and downstream electrical traversal for a given distribution transformer.
- **Input Schema:**
  ```json
  {
    "transformer_id": "DTS-VSP-001-01-010"
  }
  ```
- **Returns:**
  - Upstream: Feeder details (`feeder_id`, `feeder_name`), Substation details (`substation_id`, `substation_name`, `area_id`)
  - Downstream: List of connected poles, total count of downstream service connections and consumers.
  - Timestamps: `source_updated_at`, `retrieved_at`

#### 2. `get_consumer_upstream_hierarchy`
- **Purpose:** Full upstream trace from a single consumer account up to the feeding substation.
- **Input Schema:**
  ```json
  {
    "customer_id": "CONS-VSP-90001"
  }
  ```
- **Returns:**
  - Consumer details & account status
  - Service connection & meter ID
  - Connected Pole (`pole_id`, `pole_code`, `mapping_status`)
  - Distribution Transformer (`transformer_id`, `transformer_code`)
  - Feeder (`feeder_id`, `feeder_name`)
  - Substation (`substation_id`, `substation_name`)

#### 3. `search_assets_by_geographic_area`
- **Purpose:** Locate coordinate-enabled distribution transformers and substations in a named locality or circle-wide area.
- **Input Schema:**
  ```json
  {
    "area_name": "Siripuram",
    "asset_type": "transformer"
  }
  ```
- **Resolution Flow:** Resolves `area_name` via `network_gis.area_boundary` (supporting city-wide search and multi-boundary aggregation without arbitrary single-row selection), retrieves bounding box(es), and returns GeoJSON features strictly filtered post-resolution by the user's verified division scope.

#### 4. `get_consumer_outage_status`
- **Purpose:** Determine if a consumer is experiencing an active outage by correlating their network path with active OMS events.
- **Input Schema:**
  ```json
  {
    "customer_id": "CONS-VSP-90001"
  }
  ```
- **Returns:**
  - Network path (DTS ID, Feeder ID)
  - Active outage record (if present on DTS or Feeder), outage cause, start time, restoration time (NULL if unresolved).
  - Related work order status from WFM.
  - Conflict indicator (flags if OMS vs WFM status disagrees).

#### 5. `get_outage_details`
- **Purpose:** Detailed status and work-order trace for an outage ID.
- **Input Schema:**
  ```json
  {
    "outage_id": "OUT-VSP-2026-102"
  }
  ```
- **Returns:**
  - Outage record, affected feeder/DTS, start timestamp, restoration timestamp.
  - Associated work orders with crew IDs, work status, and restoration status.
  - Customer complaint count linked to this outage.

#### 6. `get_pole_connected_consumers`
- **Purpose:** Downstream query listing all consumers served by a specific pole.
- **Input Schema:**
  ```json
  {
    "pole_id": "POL-VSP-001-01-010-001"
  }
  ```
- **Returns:**
  - List of consumers (masked phone numbers, synthetic names, account status, load).

#### 7. `get_poles_by_transformer` (On-Demand GIS Drilldown)
- **Purpose:** Query coordinate-enabled poles connected to a specific distribution transformer for high-zoom map rendering.
- **Input Schema:**
  ```json
  {
    "transformer_id": "DTS-VSP-001-01-010"
  }
  ```
- **Returns:**
  - GeoJSON FeatureCollection of pole points with coordinates, pole code, and mapping status, filtered by user's division scope.

---

## 6. GIS Mapping & Geographical Query Design

### 6.1 Multi-Boundary Resolution, City-Wide Search & Post-Resolution Division Filtering

#### 1. Area Resolution Flow (Supporting Circle-Wide & Localities)
When a user asks: *"Show all transformers in Visakhapatnam"* or *"Show all transformers in Siripuram"*:
1. The gateway executes parameterized SQL to resolve the bounding area in `network_gis.area_boundary`:
   ```sql
   SELECT area_id, area_name, division_id, min_latitude, max_latitude, min_longitude, max_longitude, center_latitude, center_longitude
   FROM network_gis.area_boundary
   WHERE LOWER(area_name) = LOWER($1)
     AND (division_id = $user_division_scope OR division_id = 'ALL' OR $user_division_scope = 'ALL');
   ```
   - **Circle-Wide Resolution:** A query for `'Visakhapatnam'` matches `area_id = 'AREA-VSP-CIRCLE'` (`division_id = 'ALL'`), allowing users of any division to resolve the geographic bounding box.
   - **Multi-Boundary Resolution:** If multiple administrative divisions contain a locality with the same name, all authorized matching boundaries are retrieved. The system **never arbitrarily picks one boundary via `LIMIT 1`**.

#### 2. Strict Post-Resolution Asset Authorization Filtering
After the bounding area `[min_lat, max_lat, min_lon, max_lon]` is resolved, **every returned asset is strictly filtered by the verified user's division scope before leaving the database layer**:
```sql
SELECT t.transformer_id, t.transformer_code, t.status, t.capacity_kva, t.latitude, t.longitude, t.feeder_id, t.division_id, t.source_updated_at
FROM network_gis.transformer t
WHERE t.latitude BETWEEN $min_lat AND $max_lat
  AND t.longitude BETWEEN $min_lon AND $max_lon
  AND ($user_division_scope = 'ALL' OR t.division_id = $user_division_scope);
```
- **Invariant:** A field engineer scoped to `VISAKHAPATNAM-NORTH` querying `"Visakhapatnam"` will resolve the circle bounding box, but the database query **returns strictly North division assets**.
- **Zero Cross-Division Leakage:** Under no circumstances will assets outside the user's authenticated division scope be returned in map markers or tabular responses.

---

### 6.2 Tiered Spatial Asset Scope for Map Rendering
To prevent browser DOM/WebGL crashes when displaying thousands of assets, spatial assets are rendered using a **three-tier zoom strategy**:
1. **Tier 1 (Substations - Circle Overview, Zoom $z < 12$):** High-voltage substations are rendered as primary landmark pins.
2. **Tier 2 (Distribution Transformers - Locality View, Zoom $12 \le z < 16$):** Transformers matching the geographic area search are rendered as status-colored circular markers (e.g. green for operational, amber for maintenance, red for outage).
3. **Tier 3 (Poles - On-Demand Drilldown, Zoom $z \ge 16$ or Asset Selection):** Due to high volume (hundreds of poles per area), poles are **never** rendered circle-wide in the initial view. Instead, poles are loaded on-demand when the user clicks a specific transformer (`get_poles_by_transformer`) or zooms into a localized bounding box ($z \ge 17$). All pole queries enforce `AND division_id = :user_division_scope`.

---

### 6.3 Frontend Mapping Architecture & OSM Policy Compliance
- **Library:** Leaflet with React-Leaflet.
- **Tile Endpoint:** The official apex endpoint `https://tile.openstreetmap.org/{z}/{x}/{y}.png`.
- **Service Disclosure & Best-Effort Limitations:**
  > [!WARNING]
  > The public OpenStreetMap tile server is operated by the OpenStreetMap Foundation strictly as a **free, volunteer-resourced, best-effort service with NO Service Level Agreement (SLA)**. The OSM Operations Working Group reserves the right to rate-limit, throttle, or temporarily block traffic without notice if usage spikes or policy terms are breached. For mission-critical production environments, a dedicated commercial tile provider or self-hosted tile container must be used.
- **Browser Request Guidelines:**
  1. **Standard Browser User-Agent:** The browser client automatically attaches its native `User-Agent`. In accordance with W3C browser security specifications, the React frontend does not attempt to override forbidden browser headers. (Custom User-Agent identification is reserved strictly for non-browser backend HTTP scripts/clients).
  2. **Compliant Referrer-Policy:** The HTML/React application sets `Referrer-Policy: strict-origin-when-cross-origin` to ensure the OSM tile server receives a valid, authentic `Referer` header identifying the originating application domain.
  3. **Standard HTTP Caching:** The application honors HTTP `Cache-Control` response headers returned by the OSM tile servers, using standard browser memory/disk cache without aggressive cache-busting or forced re-fetching.
  4. **On-Demand Viewport Loading:** Tile requests are dispatched strictly on-demand as the user pans or zooms the map. No pre-fetching, scraping, or bulk tile harvesting.
  5. **Prominent Visible Attribution:** Non-negotiable attribution display in the bottom-right corner of the map view:
     `© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors`
  6. **Configurable Provider Architecture:** The tile URL template, attribution string, and max zoom are externalized in environment variables:
     - `VITE_MAP_TILE_URL=https://tile.openstreetmap.org/{z}/{x}/{y}.png`
     - `VITE_MAP_ATTRIBUTION=&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors`
     - `VITE_MAP_MAX_ZOOM=19`
     - Switching to an enterprise tile provider (e.g. MapTiler, Stadia, or self-hosted tile server) requires changing `.env` only.

---

## 7. Frontend Architecture (React.js)

### 7.1 Layout & Component Tree

```
┌────────────────────────────────────────────────────────────────────────┐
│ App Header: Brand, Active Division Scope, Simulated Demo Identity Bar  │
│ [SIMULATED DEMO IDENTITY: Field Engineer (North)] [Role Switcher Drop] │
├───────────────────────────────────┬────────────────────────────────────┤
│ Left Column: Conversational Gate  │ Right Column: Dynamic Spatial View │
│                                   │                                    │
│ ┌───────────────────────────────┐ │ ┌────────────────────────────────┐ │
│ │ Query Input Bar (Text + Mic)  │ │ │ Map Container (Leaflet / React)│ │
│ └───────────────────────────────┘ │ │ - Substation Pins (High-kV)    │ │
│ ┌───────────────────────────────┐ │ │ - DTS Markers (Color by status)│ │
│ │ Conversation History Stream   │ │ │ - On-Demand Pole Drilldown     │ │
│ │ - User Query Bubble           │ │ │ - Area Bounding Box Polygon    │ │
│ │ - Grounded Explanation        │ │ │ - Visible OSM Attribution Link │ │
│ │ - Hierarchy Path Breadcrumb   │ │ └────────────────────────────────┘ │
│ └───────────────────────────────┘ │ ┌────────────────────────────────┐ │
│ ┌───────────────────────────────┐ │ │ Network Topology Tree Viewer   │ │
│ │ Evidence & Provenance Drawer  │ │ │ (Substation > Feeder > DTS)    │ │
│ │ - Source Timestamps           │ │ └────────────────────────────────┘ │
│ │ - Discrepancy / Gap Flags     │ │                                    │
│ └───────────────────────────────┘ │                                    │
├───────────────────────────────────┴────────────────────────────────────┤
│ Bottom Dock: Governance & Audit Trail Drawer (Parent Request & Trace) │
└────────────────────────────────────────────────────────────────────────┘
```

---

### 7.2 UI Indicator for Simulated Demo Identities
To maintain transparency and ensure demo roles are never mistaken for production credentials:
- A persistent, prominent banner is rendered across the top navigation bar:
  `⚠️ DEMO ENVIRONMENT: Simulated Identity Mode Active — Role: [FIELD_ENGINEER] | Scope: [VISAKHAPATNAM-NORTH]`
- The role switcher dropdown is visually styled as a testing tool, with clear labels for each test profile.

---

### 7.3 Voice Input Architecture & Progressive Enhancement

In accordance with PDF Section 7.2 ("Should Have"), voice input is designed as a **progressive-enhancement feature**:

1. **Frontend Speech-to-Text (STT) Integration:**
   - The React frontend uses the native browser **Web Speech API** (`webkitSpeechRecognition` / `SpeechRecognition`), supported natively in Chromium-based browsers (Chrome, Edge).
   - A microphone toggle button is situated inside the query bar:
     - Click 1: Activates microphone, streams audio to browser STT engine.
     - Real-time speech transcription populates the text input field in real time.
     - Click 2 / Silence: Concludes transcription, allowing the user to review or edit the transcribed text before dispatching the query.
2. **Graceful Fallback:**
   - If the browser does not support the Web Speech API, or if microphone permissions are denied by the user:
     - The microphone icon is replaced with a tooltip: *"Speech recognition not supported in this browser; typed input active."*
     - The typed text interface remains fully functional with zero interruption.
3. **Automated Testing Strategy:**
   - Voice input does **not** introduce external audio hardware dependencies to the automated test suite.
   - All automated unit, integration, and evaluation tests execute against the backend REST endpoint (`/api/v1/query`) using textual payloads representing transcribed utterances (e.g. `"Show all transformers in Siripuram"`).
   - Voice testing in automated CI tests the identical gateway validation, tool routing, and evidence synthesis paths.
4. **Scope Classification:**
   - Voice input is categorized as an **optional, progressive enhancement**. Implementation begins with the core text interface; voice recognition controls are layered on during UI finalization if time permits.

---

## 8. Authentication, Authorization & Security Architecture

### 8.1 Backend-Controlled Signed Demo JWTs
The frontend **is never trusted** to submit unverified identity claims in plain HTTP headers. Instead:

1. **Environment Gating for Demo Session Endpoint:**
   - Endpoint: `POST /api/v1/auth/demo-session`
   - **Gating Rule:** The endpoint is enabled **only** when `ENABLE_DEMO_AUTH=true` is set in the backend environment. In any staging or production configuration where this flag is `false`, the endpoint immediately returns `HTTP 404 Not Found`.
2. **Predefined Server-Side Demo Profiles:**
   - `control_room_operator` -> Role: `control_room`, Division Scope: `ALL`
   - `customer_service_agent` -> Role: `customer_service`, Division Scope: `ALL`
   - `field_engineer_north` -> Role: `field_engineer`, Division Scope: `VISAKHAPATNAM-NORTH`
   - `field_engineer_south` -> Role: `field_engineer`, Division Scope: `VISAKHAPATNAM-SOUTH`
   - `compliance_auditor` -> Role: `auditor`, Division Scope: `ALL`
3. **Dynamic Token Issuance:**
   - Upon receiving a valid profile ID, the backend dynamically calculates `iat` (current UNIX epoch timestamp via `int(time.time())`) and `exp` (`iat + DEMO_TOKEN_EXPIRE_SECONDS`, default 3600 seconds).
   - Issues an HMAC-SHA256 signed JWT with distinct standard and application-specific claims:
     ```json
     {
       "sub": "usr_fe_north_01",
       "iss": "c2-07-utility-ontology-engine",
       "iat": "<runtime_generated_epoch_timestamp>",
       "exp": "<runtime_generated_epoch_timestamp_plus_expiry>",
       "role": "field_engineer",
       "division_scope": "VISAKHAPATNAM-NORTH"
     }
     ```
   - **Claims Taxonomy:**
     - *Standard Claims:* `sub` (subject), `iss` (issuer), `iat` (issued at), `exp` (expiration time).
     - *Application-Specific Claims:* `role` (assigned role), `division_scope` (geographic boundary).
4. **Gateway Verification Middleware:**
   - Every protected API endpoint requires `Authorization: Bearer <token>`.
   - Middleware cryptographically validates the signature and ensures `current_time < exp`.
   - Attaches verified claims to `request.state.user`.
5. **Division Scope Filtering Before Database Retrieval:**
   - All repository queries parameterize and filter by `division_scope`.
   - If a `field_engineer` assigned to `VISAKHAPATNAM-NORTH` queries an asset belonging to `VISAKHAPATNAM-SOUTH`:
     - The gateway detects the out-of-scope access.
     - Logs an entry in `audit.gateway_query_audit_log` with `overall_policy_decision = 'DENIED'`.
     - Returns `HTTP 403 Forbidden: Asset outside assigned division scope` **before any asset data is returned**.
6. **Future OIDC Migration Path:**
   - Because standard OIDC claim names (`sub`, `iss`, `iat`, `exp`) and standard role structures are used, migrating to Keycloak or Entra ID in Phase 2 requires changing only the JWT validation dependency in FastAPI (pointing to Keycloak's JWKS endpoint); zero downstream authorization policy code is modified.

---

### 8.2 Data Privacy, Masking & Sanitization

1. **Synthetic PII Masking:**
   - Customer phone numbers in `cis.consumer` are synthetic and pre-masked (`+91-XXXXX-12345`).
   - Customer addresses use generic synthetic locality descriptions.
2. **Role-Based Data Minimization:**
   - When a `field_engineer` queries a service connection, customer billing and personal details are omitted from the returned payload; only technical connection and meter details are provided.
3. **Audit Log Sanitization:**
   - Raw queries are scrubbed of any inadvertent sensitive tokens or passwords before insertion into `audit.gateway_query_audit_log`.

---

## 9. Technology Decision Register (5 Items for Approval)

The following 5 decisions represent architectural alternatives requiring evaluation and explicit approval.

---

### Decision 1: GIS Map Provider and Mapping Library

* **Option A: Leaflet + React-Leaflet with OpenStreetMap Tiles**
  - *Pros:* 100% open-source, no external API keys required, zero billing risk, lightweight, simple React integration, compliant with official OSM tile usage guidelines.
  - *Cons:* Raster tiles by default (less smooth zoom than WebGL vector tiles at high zoom levels); public tile servers are best-effort without SLA.
  - *Licensing & Cost:* Open source (BSD-2-Clause / MIT), free.
* **Option B: MapLibre GL JS + OpenMapTiles / Stadia / Maptiler**
  - *Pros:* High-performance WebGL vector tiles, continuous zoom, custom dark/light vector styling.
  - *Cons:* Requires vector tile hosting or third-party API key with rate limits, heavier bundle size.
  - *Licensing & Cost:* BSD-3-Clause (library); tile providers usually require commercial free-tier API keys.
* **Option C: Google Maps JavaScript API**
  - *Pros:* Familiar satellite view, high imagery detail.
  - *Cons:* Requires Google Cloud billing account, API keys, usage quotas, risk of unexpected billing; utility network assets should avoid proprietary commercial lock-in for internal PoCs.
  - *Licensing & Cost:* Proprietary; requires Google Cloud credit card activation.

> **Recommendation:** **Option A (Leaflet + React-Leaflet + OpenStreetMap apex endpoint `https://tile.openstreetmap.org/{z}/{x}/{y}.png`)** for Phase 1. It operates without commercial billing dependencies, conforms to the reproducible local setup requirement, and satisfies all map marker and bounding-box visualization needs. Tile configuration is externalized to `.env` for future provider swap.

---

### Decision 2: LLM Model and Serving Route (Runtime Application Gateway)

*Clarification:* This decision governs the **runtime application gateway LLM** invoked by the FastAPI backend to interpret utility queries, completely distinct from the development assistant model (Antigravity).

* **Candidate 1: Qwen Family (Mentor Baseline & Current Candidates)**
  - *Mentor Candidate:* `Qwen 3.5` (mentor-recommended open-source candidate).
  - *Additional Current Candidate:* `Qwen 3.6` (latest open-weight candidate evaluated for tool accuracy).
  - *Verified Release Candidates for Local Dev:* `Qwen2.5-7B-Instruct`, `Qwen2.5-14B-Instruct`, and `Qwen2.5-Coder` (7B/14B/32B) served via Ollama / vLLM.
  - *Pros:* Open weights, excellent structured tool/function calling benchmarks, zero commercial lock-in.
* **Candidate 2: Mistral Small 4 (119B Open-Weight, Mentor-Recommended)**
  - *Mentor Candidate:* `Mistral Small 4`.
  - *Official Model Identifier:* `mistral-small-2603`.
  - *Hardware & Deployment Architecture:*
    - **Hosted API Candidate (Baseline for PoC):** Given its 119B-parameter scale, Mistral Small 4 is evaluated via hosted inference (Mistral Cloud API). Running locally on development hardware (e.g. 4GB VRAM laptop) is technically infeasible.
    - **Local Deployment (Future Option):** Feasible only on dedicated high-memory GPU infrastructure (multi-A100/H100 clusters).
  - *Pros:* High reasoning speed, native JSON schema mode, high tool selection precision.
* **Candidate 3: Google Gemini Flash (TechBharat CoE Pathway)**
  - *Selected Model:* **Gemini 3.8 Flash** (`gemini-3.8-flash`) via Google GenAI SDK.
  - *Lifecycle Note:* `gemini-1.5-flash` and `gemini-2.0-flash` are excluded as they have been shut down/deprecated.
  - *Status:* Subject to TechBharat project credentials being provided and model availability verified for `gemini-3.8-flash` at deployment time.
  - *Pros:* Ultra-fast token latency, native structured tool calling, large context window.
* **Candidate 4: Deterministic Mock LLM Provider (Automated CI Testing)**
  - *Built-in Gateway Provider:* Rule-based regex/pattern intent mapper returning structured tool plans.
  - *Pros:* Zero latency, zero cost, network-free, 100% deterministic execution for pytest test suites.

> **Recommendation:** **Provider-Independent Abstract Gateway Architecture (`BaseLLMService`)**.
> The runtime engine uses an abstract interface. The active provider is set via `.env` (`APP_LLM_PROVIDER=mock | ollama | mistral | gemini`).
> 1. Use **Deterministic Mock Provider** for unit and integration testing.
> 2. Use **Ollama (Qwen 2.5/3.5/3.6)** locally or **Mistral Small 4 (`mistral-small-2603`) via hosted API** as primary evaluation models.
> 3. Activate **Gemini 3.8 Flash** immediately upon receipt and verification of TechBharat project credentials.

---

### Decision 3: Identity and Authorization Implementation

* **Option A: Backend-Controlled Signed Demo JWTs with Predefined Profiles (Environment-Gated)**
  - *Pros:* Zero external infrastructure overhead. Backend issues cryptographically signed JWTs with standard OIDC claims (`sub`, `iss`, `iat`, `exp`) and application claims (`role`, `division_scope`). Division scope filtering enforced at the repository level before database retrieval. 100% testable in automated pytest suites. Gated by `ENABLE_DEMO_AUTH=true`.
  - *Cons:* Predefined profiles rather than a live identity provider UI.
  - *Licensing & Cost:* MIT, zero cost.
* **Option B: Keycloak / Authentik OIDC Container in Docker Compose**
  - *Pros:* Full enterprise OIDC flows, JWT issuance, identity management UI.
  - *Cons:* High memory footprint (Keycloak requires >1GB RAM JVM), complex realm configuration, delays PoC delivery.
  - *Licensing & Cost:* Apache 2.0, open-source.

> **Recommendation:** **Option A (Backend-Controlled Signed Demo JWTs)** for Phase 1. Standard OIDC claim compatibility ensures seamless drop-in transition to Keycloak in Phase 2 with zero changes to downstream authorization logic.

---

### Decision 4: Synthetic Dataset Scale & Sizing (Canonical CLI Fixtures)

* **Analysis of Mentor Ratios:**
  Generating the full mentor illustrative ratios yields 60,000 to 300,000+ consumers per substation.
* **Recommendation:**
  Approve the **canonical three-tier approach** using the standardized CLI scale names:
  1. **`test` (Automated pytest suite):** 2 Substations, 6 Feeders, 30 Transformers, 300 Poles, 1,500 Consumers, 30 Outages, 30 Work Orders, 60 Complaints, 10 Labelled Edge Cases.
  2. **`demo` (Live Demo & Map Showcase):** 4 Substations, 16 Feeders, 160 Transformers, 2,400 Poles, 12,000 Consumers, 160 Outages, 160 Work Orders, 300 Complaints, 30 Labelled Edge Cases.
  3. **`mentor_full` (Future Scale Benchmark):** Full mentor-ratio scale-up fixture parameterized to generate **226,800 consumers total across two substations** (equivalent to **113,400 consumers per substation**: 2 substations × 6 feeders × 12 DTS × 45 poles × 35 consumers) using CLI `--scale=mentor_full`.

---

### Decision 5: Stack Invariants & Infrastructure

* **Database:** PostgreSQL 16 (logical schemas: `network_gis`, `cis`, `oms`, `wfm`, `audit`). No PostGIS extension required for Phase 1 bounding-box queries (`NUMERIC(9,6)` latitude/longitude with B-tree composite indexes).
* **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0 (asyncio) + asyncpg, Pydantic v2.
* **Frontend:** React 18, Vite, TypeScript, Tailwind CSS, Lucide React, Leaflet + React-Leaflet.
* **Containerization:** Clean `docker-compose.yml` defining PostgreSQL, FastAPI backend, and React frontend.

> **Recommendation:** Maintain this lightweight, robust, reproducible baseline.

---

## 10. Testing, Verification & Evaluation Strategy

In accordance with verification invariants, tests will be concrete executable pytest test cases:

```mermaid
flowchart TD
    subgraph TestSuites["Automated Test Suites (pytest)"]
        T1["Unit & Schema Integrity Tests\n(PK, FK, check constraints, non-null, nullable-safe gaps)"]
        T2["Database Division Integrity Tests\n(Composite FK rejection of cross-division links)"]
        T3["Hierarchy Traversal Tests\n(Consumer -> DTS -> Feeder -> Substation)"]
        T4["GIS & Spatial Query Tests\n(Multi-boundary resolution, city-wide search, post-resolution filter)"]
        T5["Query Repeatability Tests\n(Identical record sets across 5 rephrased queries)"]
        T6["Gateway Authorization Tests\n(Division scope boundary, 403 Forbidden checks, JWT verification)"]
        T7["Data Quality & Conflict Tests\n(OMS vs WFM status discrepancy, stale timestamps, missing ETAs)"]
        T8["Evidence & Audit Tests\n(Parent audit log, child tool traces, append-only role enforcement)"]
        T9["Runtime Privilege Verification Tests\n(gateway_app_role permissions and restriction assertions)"]
    end

    TestSuites --> Verification["Automated Test Runner & Coverage Report"]
    Verification --> Baseline["Verified Baseline (Zero Placeholder Tests)"]
```

### Explicit Database Integrity Test Cases (Stage 1 Quality Gate)
1. **Cross-Division Area Boundary Rejection:** Attempt to insert a Substation or Transformer referencing an `area_id` from another division. Assert that PostgreSQL strictly raises a composite foreign-key violation (`fk_substation_area_division` or `fk_transformer_area_division`).
2. **Case-Insensitive Area Uniqueness Rejection:** Attempt to insert duplicate area names within the same division differing only by casing (e.g. `'Siripuram'` and `'siripuram'` in `VISAKHAPATNAM-CENTRAL`). Assert that PostgreSQL strictly raises a unique index violation on `idx_area_division_name_unique`.
3. **Selective `ON DELETE SET NULL` Outage Preservation:** Set up a test outage referencing both an affected transformer AND an affected feeder (`affected_transformer_id` and `affected_feeder_id` both non-null). Delete the referenced transformer. Assert that `affected_transformer_id` becomes `NULL`, but the non-null `division_id` and `affected_feeder_id` remain intact, satisfying `chk_affected_asset`.
4. **Outage Affected Asset Check Constraint Enforcement:** On an outage that references only one affected asset, attempt to set that single reference to NULL (or attempt to insert an outage with both `affected_transformer_id` and `affected_feeder_id` as NULL). Assert that PostgreSQL strictly rejects the operation with a check constraint violation (`chk_affected_asset`).
5. **Complaint Outage Deletion Isolation:** Link a complaint to an unassigned outage that has no active work orders (work orders enforce `ON DELETE RESTRICT`). Delete the referenced outage. Assert that only `complaint.related_outage_id` is set to NULL while preserving the complaint record, customer reference, and `division_id`.
6. **Runtime Privilege Boundary Verification:** Connect as `gateway_app_role` and assert:
   - `SELECT` executes successfully on all tables in `network_gis`, `cis`, `oms`, `wfm`, and `audit`.
   - `INSERT`, `UPDATE`, `DELETE`, and `TRUNCATE` on operational domain tables fail with `permission denied`.
   - `INSERT` executes successfully on `audit.gateway_query_audit_log` and `audit.tool_execution_trace`.
   - `UPDATE`, `DELETE`, and `TRUNCATE` on audit tables fail with `permission denied`.

---

## 11. Phased Implementation Roadmap

Each stage represents an isolated quality gate. Implementation will not proceed to the next stage until the prior stage's acceptance checks pass and the user gives explicit approval.

```mermaid
flowchart LR
    S1["Stage 1: Schemas & Fixtures\n(PostgreSQL, Alembic, Synthetic Generator)"]
    S2["Stage 2: Deterministic Repositories\n(Hierarchy Queries & SQL Repositories)"]
    S3["Stage 3: Gateway & Tool Engine\n(FastAPI, Policy Engine, LLM Planner)"]
    S4["Stage 4: GIS & Map Visuals\n(Spatial queries, Leaflet Integration)"]
    S5["Stage 5: Operational Correlation\n(OMS, WFM, CIS & Conflict Detection)"]
    S6["Stage 6: React UI & Audit Trace\n(Split-view UI, Trace Drawer, E2E Eval)"]

    S1 --> S2 --> S3 --> S4 --> S5 --> S6
```

### Stage Breakdown & Quality Gates

#### Stage 1: Database Schemas, Migrations & Synthetic Data Generator
- **Deliverables:**
  - Alembic migrations creating schemas `network_gis`, `cis`, `oms`, `wfm`, `audit` and all 12 tables with composite foreign keys enforcing division integrity and PostgreSQL 16 selective `ON DELETE SET NULL (column_name)`.
  - Database role setup script configuring `utility_admin_role` and restricted `gateway_app_role`, with default privileges for future migrations.
  - Python synthetic data generation engine (`scripts/seed_database.py`) supporting canonical CLI options `--scale=test`, `--scale=demo`, and `--scale=mentor_full`.
  - Referential-integrity-safe anomaly injection logic (conflicts, unmapped poles via nullable FKs, stale dates).
- **Quality Gate:** Automated test verifying 100% referential integrity with zero constraint violations, and executing all 6 explicit database integrity and privilege test cases.

#### Stage 2: Deterministic Hierarchy Retrieval APIs & Repositories
- **Deliverables:**
  - Parameterized repository layer for multi-hop hierarchy lookups (upstream consumer to substation, downstream substation to consumers).
  - Fast unit and integration tests executing against the seeded PostgreSQL database.
- **Quality Gate:** 100% pass on labelled hierarchy path assertions.

#### Stage 3: LLM Gateway, Tool Registry & Deterministic Policy Engine
- **Deliverables:**
  - FastAPI gateway with Pydantic tool definitions.
  - Backend-signed demo JWT session endpoint (`/api/v1/auth/demo-session`), environment-gated by `ENABLE_DEMO_AUTH=true`.
  - Gateway security middleware (tool allowlist, role validation, division scope checking).
  - Pluggable LLM service adapter (`MockLLMService`, `OllamaLLMService`, `MistralLLMService`, `GeminiLLMService`).
  - Provenance & evidence assembler.
- **Quality Gate:** Authorization tests proving out-of-scope access is denied before database query execution; LLM tool selection tests with repeatable JSON schemas.

#### Stage 4: GIS Spatial Filtering & Map Integration
- **Deliverables:**
  - Multi-boundary and city-wide resolution queries in `network_gis.area_boundary`.
  - Post-resolution division filtering ensuring no cross-division leakage.
  - Spatial bounding-box and tiered zoom queries (substations, DTS, and on-demand pole drilldown).
  - GeoJSON serialization endpoints.
  - React frontend map view using Leaflet / OpenStreetMap apex endpoint with visible attribution, referrer policy, and standard caching.
- **Quality Gate:** Labelled coordinate search test matches exact asset counts within Visakhapatnam test bounds, verifying division filtering.

#### Stage 5: Cross-System Operational Queries (CIS, OMS, WFM) & Conflict Handling
- **Deliverables:**
  - Outage status correlation tools (`get_consumer_outage_status`, `get_outage_details`).
  - Work order status resolution.
  - Anomaly detection engine (detecting and explaining OMS vs WFM status discrepancies and missing restoration ETAs).
- **Quality Gate:** Test suite proving that status conflicts are identified and reported as exceptions without hallucinating resolution.

#### Stage 6: React Frontend, Trace UI & End-to-End Evaluation
- **Deliverables:**
  - Complete React UI (Conversational panel, interactive map, evidence drawer, parent/child audit trace UI, demo role switcher, simulated identity badge).
  - Optional Web Speech API microphone toggle with typed input fallback.
  - Comprehensive end-to-end evaluation script measuring latency, repeatability, and correctness.
  - `README.md` and `docker-compose.yml` for complete one-command local startup.
- **Quality Gate:** Demonstration of end-to-end user journeys (Hierarchy, Area GIS, Outage Correlation) with full audit trace.

---

## 12. Explicit Requirement Distinctions

To ensure 100% transparency, all design aspects are categorized below:

1. **Explicitly Stated in PDF v1.2:**
   - Hierarchy sequence: Substation → Feeder → DTS → Pole → Connection → Consumer.
   - Separate logical schemas: `network_gis`, `cis`, `oms`, `wfm`, `audit`.
   - Read-only Phase 1 constraint (no writes, switching, or dispatch).
   - No direct database access or raw SQL by the LLM.
   - Separate source update timestamp (`source_updated_at`) and retrieval timestamp (`retrieved_at`).
   - Reporting of missing links, stale values, and conflicting records.
   - Visakhapatnam geographic context for asset area queries.
   - Project milestone target: Network hierarchy demonstrated first by mid-November, full PoC by 10 December 2026.

2. **Decisions Already Confirmed by Mentor (Y. Anil Kumar):**
   - PostgreSQL as the sole relational database engine.
   - Evaluate Qwen (Qwen 3.5 baseline / 3.6 / 2.5) and Mistral Small 4; evaluate Gemini if credentials become available.
   - One connected coordinated synthetic dataset (no disconnected mocks).
   - Sizing guidelines (feeders/substation, transformers/feeder, poles/transformer, consumers/pole treated as illustrative sizing).
   - Text and optional voice-based query exploration.

3. **Our Technical Recommendations:**
   - Use **Database-Enforced Division Integrity** via composite foreign keys `(parent_id, division_id)` across all hierarchical, operational, and area-boundary tables, with PostgreSQL 16 selective `ON DELETE SET NULL (column_name)`.
   - Implement **Database Role Separation, Least Privilege & Default Privileges**: `utility_admin_role` for DDL migrations; runtime `gateway_app_role` with read-only on domain schemas and append-only on `audit`, with `ALTER DEFAULT PRIVILEGES` locking down future tables.
   - Clarify the **Security Boundary**: Composite foreign keys prevent topological mismatch in storage; verified JWT claims and parameterized division query filters enforce read authorization.
   - Use a **PostgreSQL Unique Expression Index** on `(division_id, LOWER(area_name))` to enforce case-insensitive area uniqueness per division.
   - Use **Post-Resolution Division Filtering** for GIS area searches: circle-wide boundaries (`'Visakhapatnam'`) are resolvable by all users, but returned assets are strictly scoped to the authenticated user's division before returning results.
   - Disclose all Visakhapatnam network assets and boundaries as **synthetic demonstration data**, with zero claim of representing confidential APEPDCL grid infrastructure.
   - Use **Leaflet + React-Leaflet + OpenStreetMap apex endpoint `https://tile.openstreetmap.org/{z}/{x}/{y}.png`** adhering to browser Referrer-Policy and standard caching, disclosing best-effort zero-SLA limitations.
   - Use a **three-tier spatial zoom strategy** for GIS rendering: Substations (low zoom) $\rightarrow$ DTS (medium zoom) $\rightarrow$ on-demand Pole drilldown (high zoom or click).
   - Standardize canonical CLI fixture names: `--scale=test`, `--scale=demo`, `--scale=mentor_full`.
   - Use **Environment-Gated Backend-Controlled Signed Demo JWTs** (`ENABLE_DEMO_AUTH=true`) with runtime-generated `iat`/`exp` and standard/application claim separation, with a prominent UI simulated identity banner.
   - Use a **pluggable LLM interface** (`BaseLLMService`) separating development AI tooling from the runtime application gateway model, supporting Ollama (local Qwen 2.5/3.5/3.6), Mistral Small 4 (`mistral-small-2603` hosted API), Gemini 3.8 Flash (upon key provisioning), and a deterministic Mock provider for CI testing.
   - Use the **Web Speech API** for optional voice input with a typed fallback, testing speech workflows via mock string payloads.

4. **Decisions Requiring User / Mentor Explicit Approval Before Implementation:**
   - [x] **Approved:** Selection of Leaflet + OpenStreetMap apex endpoint with zero-SLA disclosure and browser Referrer-Policy compliance.
   - [x] **Approved:** Pluggable runtime LLM gateway architecture (Mock for CI + Qwen 3.5/3.6/2.5 / Mistral Small 4 `mistral-small-2603` hosted API / Gemini 3.8 Flash).
   - [x] **Approved:** Environment-gated backend demo JWTs (`ENABLE_DEMO_AUTH=true`) with UI simulated identity badge.
   - [x] **Approved:** Canonical CLI dataset fixtures (`test`, `demo`, `mentor_full`).
   - [x] **Approved:** Database-Enforced Division Integrity, Default Privileges, and `gateway_app_role` Least Privilege.
   - [x] **Approved:** **Proceed to Stage 1 Only (Database Schemas, Migrations & Synthetic Data Generator)**.
