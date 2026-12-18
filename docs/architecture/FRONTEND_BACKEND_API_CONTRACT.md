# C2-07 Utility Ontology Engine — Frontend/Backend API Contract

**Contract Version:** 2.1 (Frozen Baseline & Phase 2 Target Specification)
**Date:** 2026-11-21
**Lead Architect:** Vincent (Platform & Backend Lead)
**Consumer Lead:** Vanshika (Frontend & Product Lead)
**Backend Base URL:** `http://127.0.0.1:8000`
**Frontend Base URL:** `http://127.0.0.1:5173`

> [!NOTE]
> **Endpoint Implementation Status Legend:**
> - `[STATUS: IMPLEMENTED & VERIFIED IN BASELINE]`: Active in codebase, backed by automated tests, fully functional on port 8000.
> - `[STATUS: PROPOSED / TARGET FOR PHASE 2 INTEGRATION]`: Specification frozen for Nov 30 integration sprint. Vanshika may mock against these schemas; Vincent will deliver matching endpoints.

---

## 1. Authentication & Security Contract

### 1.1 Transport & Token Protocol [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* All requests to protected endpoints must include a standard HTTP Authorization header:
  ```http
  Authorization: Bearer <JWT_ACCESS_TOKEN>
  ```
* **Token Algorithm:** HMAC-SHA256 (`HS256`).
* **Token Expiration:** 480 minutes (8 hours) for development and demonstration sessions.
* **Token Claims Payload:**
  ```json
  {
    "sub": "control_room_operator",
    "user_id": "usr_cr_01",
    "role": "control_room",
    "division_scope": "ALL",
    "exp": 1795300000,
    "iat": 1795271200
  }
  ```

### 1.2 Multi-Tenant Division Isolation Rules [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* Every query parameter referencing an asset, area, consumer, or outage is evaluated against the caller's `division_scope`:
  * `ALL`: Permitted to query any asset across Visakhapatnam.
  * `VISAKHAPATNAM-NORTH`: Only permitted to access assets within the North division (e.g., Madhurawada, Rushikonda).
  * `VISAKHAPATNAM-CENTRAL`: Only permitted to access Central division assets (e.g., Siripuram, Asilmetta).
  * `VISAKHAPATNAM-SOUTH`: Only permitted to access South division assets (e.g., Gajuwaka).
* **Cross-Division Violation Response:** HTTP `403 Forbidden` with standardized error payload:
  ```json
  {
    "detail": "Access denied: Asset 'DTS-VSP-0001' belongs to division 'VISAKHAPATNAM-CENTRAL', which is outside your authorized division scope 'VISAKHAPATNAM-NORTH'."
  }
  ```

---

## 2. Role-Based Access Control (RBAC) Permission Matrix

| Endpoint Group | `control_room` | `field_engineer` (North/South) | `customer_service` | `auditor` | Baseline Status |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Auth** (`/auth/me`, `/auth/login`) | ALLOW | ALLOW | ALLOW | ALLOW | `[IMPLEMENTED]` |
| **NL Gateway** (`/gateway/query`) | ALLOW | ALLOW (Scoped) | ALLOW (No GIS/No DTS) | ALLOW (Audit Only) | `[IMPLEMENTED]` |
| **Network Hierarchy** (`/network/*`) | ALLOW | ALLOW (Scoped) | RESTRICTED (Consumer only) | ALLOW | `[IMPLEMENTED]` |
| **GIS Spatial** (`/gis/*`) | ALLOW | ALLOW (Scoped) | DENIED (403) | ALLOW | `[IMPLEMENTED]` |
| **Operational Drilldown** (`/operational/*`) | ALLOW | ALLOW (Scoped) | ALLOW (Masked PII) | ALLOW | `[IMPLEMENTED]` |
| **Status Update** (`/operational/status-update`)| ALLOW | ALLOW (Scoped) | DENIED (403) | DENIED (403) | `[IMPLEMENTED]` |
| **Audit Logs** (`/audit/*`) | DENIED (403) | DENIED (403) | DENIED (403) | ALLOW | `[IMPLEMENTED]` |
| **Dashboard Metrics** (`/dashboard/metrics`) | ALLOW | ALLOW (Scoped) | ALLOW (High-level) | ALLOW | `[PROPOSED PHASE 2]` |
| **Entity Search** (`/network/search`) | ALLOW | ALLOW (Scoped) | ALLOW (Consumers) | ALLOW | `[PROPOSED PHASE 2]` |

---

## 3. Authenticated Session Endpoints

### 3.1 Demo Profile Authentication [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `POST`
* **Route:** `/api/v1/auth/login`
* **Headers:** `Content-Type: application/json`
* **Request Body:**
  ```json
  {
    "username": "control_room_operator",
    "password": "demo_password"
  }
  ```
  *(Supported usernames: `control_room_operator`, `field_engineer_north`, `field_engineer_south`, `customer_service_agent`, `auditor`)*
* **Success Response (`200 OK`):**
  ```json
  {
    "access_token": "eyJhbGciOi...",
    "token_type": "bearer",
    "user_id": "usr_cr_01",
    "username": "control_room_operator",
    "role": "control_room",
    "division_scope": "ALL",
    "full_name": "Senior Control Room Operator",
    "expires_in_minutes": 480
  }
  ```

### 3.2 Current User Profile [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/auth/me`
* **Headers:** `Authorization: Bearer <TOKEN>`
* **Success Response (`200 OK`):** Same object as login response.

---

## 4. Dashboard Metrics & KPI Contract [STATUS: PROPOSED / TARGET FOR PHASE 2 INTEGRATION]

*(Phase 2 API — Vincent to implement aggregation services; Vanshika to consume)*

### 4.1 Dashboard Metrics Summary
* **Method:** `GET`
* **Route:** `/api/v1/dashboard/metrics`
* **Headers:** `Authorization: Bearer <TOKEN>`
* **Query Parameters:**
  * `division` (optional string, e.g. `VISAKHAPATNAM-NORTH`. Defaults to caller's JWT scope)
  * `area_name` (optional string, e.g. `Madhurawada`)
* **KPI Metric Definitions:**
  * **SAIFI** (System Average Interruption Frequency Index): $\text{Total Customer Interruptions} / \text{Total Customers Served}$
  * **SAIDI** (System Average Interruption Duration Index): $\sum (\text{Duration} \times \text{Affected Customers}) / \text{Total Customers Served}$ (in minutes)
  * **CAIDI** (Customer Average Interruption Duration Index): $\text{SAIDI} / \text{SAIFI}$
* **Success Response (`200 OK`):**
  ```json
  {
    "timestamp_utc": "2026-11-21T15:30:00Z",
    "division_scope": "ALL",
    "grid_health": {
      "total_substations": 2,
      "total_feeders": 6,
      "total_transformers": 30,
      "active_transformers": 29,
      "degraded_transformers": 1,
      "total_poles": 301,
      "unmapped_poles": 1
    },
    "customer_metrics": {
      "total_consumers": 1501,
      "domestic_consumers": 1200,
      "commercial_consumers": 250,
      "industrial_consumers": 51,
      "pending_connections": 1
    },
    "outage_summary": {
      "active_outages": 3,
      "restored_outages_24h": 31,
      "affected_consumers_current": 142,
      "open_work_orders": 3,
      "discrepant_conflicts": 1
    },
    "reliability_indices": {
      "saifi_monthly": 0.42,
      "saidi_minutes_monthly": 18.5,
      "caidi_minutes": 44.0,
      "benchmark_standard": "CEA_2021_URBAN_NORM"
    },
    "chart_series": {
      "outage_types_donut": [
        {"label": "Equipment Failure", "count": 18, "percentage": 52.9},
        {"label": "Planned Maintenance", "count": 10, "percentage": 29.4},
        {"label": "Feeder Trip", "count": 6, "percentage": 17.7}
      ],
      "tariff_breakdown_bar": [
        {"tariff": "DOMESTIC", "count": 1200, "load_kw": 3600.0},
        {"tariff": "COMMERCIAL", "count": 250, "load_kw": 1875.0},
        {"tariff": "INDUSTRIAL", "count": 51, "load_kw": 2550.0}
      ]
    },
    "provenance": {
      "data_source": "utility_ontology_db",
      "calculation_method": "REALTIME_SQL_AGGREGATE",
      "freshness_seconds": 0
    }
  }
  ```

---

## 5. Entity Search & Hierarchy Exploration Endpoints

### 5.1 Upstream Consumer Hierarchy [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/network/consumer/{customer_id}/upstream`
* **Headers:** `Authorization: Bearer <TOKEN>`
* **Success Response (`200 OK`):** Full 6-tier upstream path (Consumer &rarr; Service Connection &rarr; Pole &rarr; Transformer &rarr; Feeder &rarr; Substation).

### 5.2 Downstream Transformer Tree [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/network/transformer/{transformer_id}/hierarchy`
* **Success Response (`200 OK`):** Returns transformer metadata, parent feeder, parent substation, and array of connected poles with count of linked meters.

### 5.3 Pole Connected Consumers [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/network/pole/{pole_id}/consumers`
* **Success Response (`200 OK`):** Returns pole details and array of connected consumers (sanitized per caller role).

### 5.4 Unified Entity Search [STATUS: PROPOSED / TARGET FOR PHASE 2 INTEGRATION]
* **Method:** `GET`
* **Route:** `/api/v1/network/search`
* **Headers:** `Authorization: Bearer <TOKEN>`
* **Query Parameters:** `q` (free-text string, e.g. `Siripuram`, `DTS-VSP-0001`), `entity_type` (optional filter: `consumer`, `transformer`, `feeder`, `substation`, `all`)
* **Success Response (`200 OK`):**
  ```json
  {
    "query": "Siripuram",
    "total_results": 2,
    "results": [
      {
        "entity_type": "substation",
        "entity_id": "SUB-VSP-001",
        "display_name": "Siripuram 33/11kV Substation",
        "division_id": "VISAKHAPATNAM-CENTRAL",
        "area_name": "Siripuram"
      },
      {
        "entity_type": "feeder",
        "entity_id": "FDR-VSP-001-01",
        "display_name": "Siripuram Commercial Feeder",
        "division_id": "VISAKHAPATNAM-CENTRAL",
        "parent_id": "SUB-VSP-001"
      }
    ]
  }
  ```

### 5.5 Topology Summary Statistics [STATUS: PROPOSED / TARGET FOR PHASE 2 INTEGRATION]
* **Method:** `GET`
* **Route:** `/api/v1/network/statistics`
* **Success Response (`200 OK`):** Asset counts, connection ratios, and verified topological gap counts across the network.

---

## 6. Geographic Information System (GIS) Endpoints

### 6.1 Registered Area Boundaries [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/gis/areas`
* **Success Response (`200 OK`):** GeoJSON FeatureCollection containing polygons for all 7 registered areas in Visakhapatnam.

### 6.2 Assets by Geographic Area [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/gis/assets/area`
* **Query Parameters:**
  * `area_name` (string, required, e.g. `Madhurawada`)
  * `asset_type` (optional: `substation`, `transformer`, `pole`, `all`)
* **Success Response (`200 OK`):** Standard RFC 7946 GeoJSON FeatureCollection.

### 6.3 Spatial Bounding Box Filter [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/gis/assets/bbox`
* **Query Parameters:** `min_lat`, `min_lon`, `max_lat`, `max_lon`, `asset_type`
* **Success Response (`200 OK`):** GeoJSON FeatureCollection bounded by spatial rectangle.

---

## 7. Conversational AI Gateway Contract

### 7.1 Natural Language Query [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `POST`
* **Route:** `/api/v1/gateway/query`
* **Headers:** `Authorization: Bearer <TOKEN>`, `Content-Type: application/json`
* **Request Body:**
  ```json
  {
    "query": "Which transformers are affected by outages in Madhurawada?",
    "session_id": "sess_1732185600"
  }
  ```
* **Success Response (`200 OK`):**
  ```json
  {
    "request_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "query": "Which transformers are affected by outages in Madhurawada?",
    "resolved_intent": "SEARCH_ASSETS_BY_GEOGRAPHIC_AREA",
    "overall_policy_decision": "PERMIT",
    "denial_reason": null,
    "natural_language_response": "Found 1 distribution transformer currently affected by active outages in Madhurawada (VISAKHAPATNAM-NORTH).",
    "structured_data": {
      "transformers": [
        {
          "transformer_id": "DTS-VSP-0016",
          "transformer_code": "DTS-VSP-002-01",
          "area_name": "Madhurawada",
          "has_active_outage": true
        }
      ]
    },
    "evidence_drawer": {
      "claims": [
        "1 distribution transformer in Madhurawada has an active interruption.",
        "Feeder FDR-VSP-002-01 is currently energized."
      ],
      "tools_executed": [
        {
          "tool_name": "search_assets_by_geographic_area",
          "parameters": {"area_name": "Madhurawada", "asset_type": "transformer"},
          "execution_time_ms": 14,
          "records_returned": 15
        }
      ],
      "sql_provenance": "SELECT * FROM network_gis.transformer WHERE area_name = 'Madhurawada'",
      "grounding_confidence": 1.0,
      "provenance": "SYNTHETIC_TEST_GRID",
      "audit_request_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"
    },
    "execution_duration_ms": 42
  }
  ```

#### 7.1.1 Evidence, Confidence & Provenance Semantics
> [!IMPORTANT]
> **Strict Semantic Distinctions for Evidence & Grounding:**
> 1. **Deterministic Tool Execution ≠ Factual Accuracy:** Successful execution of a database tool indicates only that the SQL statement or ORM method completed without error. It does **not** prove real-world physical ground truth.
> 2. **Intent Interpretation vs Data Accuracy:** `resolved_intent` reflects the semantic parser's interpretation of the user query. The accuracy of this interpretation is distinct from whether the underlying database rows exist.
> 3. **Grounding Confidence Semantics:** The `grounding_confidence` score measures structural alignment between the synthesized natural language text and the raw database response rows (i.e. zero fabricated entity IDs). **It must NEVER be represented as "1.0 real-world factual accuracy."**
> 4. **Mandatory Synthetic Data Disclosures:** All demonstration entities in the local database (transformers, poles, meters, consumers) are programmatically generated and carry `provenance: "SYNTHETIC_TEST_GRID"`. Real grid infrastructure coordinates and customer accounts are isolated per Indian DPDP Act 2023 and national grid guidelines.

### 7.2 Clarification Response Schema [STATUS: PROPOSED / TARGET FOR PHASE 2 INTEGRATION]
When a user query is ambiguous, underspecified, or spans multiple entity candidates, the gateway returns a structured clarification object rather than hallucinating an answer:
```json
{
  "request_id": "8a09fb2e-128a-4c28-98e1-5e2632bca012",
  "clarification_needed": true,
  "clarification_prompt": "Multiple electrical assets match 'Siripuram'. Which asset do you want to inspect?",
  "suggested_options": [
    {
      "label": "Siripuram 33/11kV Substation",
      "entity_type": "substation",
      "entity_id": "SUB-VSP-001"
    },
    {
      "label": "Siripuram Commercial Feeder (11kV)",
      "entity_type": "feeder",
      "entity_id": "FDR-VSP-001-01"
    }
  ],
  "session_context": {
    "session_id": "sess_1732185600",
    "turn_index": 2,
    "last_intent": "RESOLVE_ASSET_DISAMBIGUATION"
  }
}
```

### 7.3 Structured Chart Specifications [STATUS: PROPOSED / TARGET FOR PHASE 2 INTEGRATION]
When a query asks for aggregated statistics, the gateway includes a structured `chart_spec` object that the frontend `StructuredResultView` can render directly:
```json
{
  "chart_spec": {
    "chart_type": "donut",
    "title": "Outage Causes in Visakhapatnam North",
    "series": [
      {"label": "Equipment Breakdown", "value": 12},
      {"label": "Vegetation Contact", "value": 5},
      {"label": "Feeder Overload", "value": 3}
    ],
    "x_axis_label": "Interruption Category",
    "y_axis_label": "Occurrences"
  }
}
```

### 7.4 Documented Conversational-Intelligence Deficiencies (Phase 2 Backlog)
> [!IMPORTANT]
> The conversational gateway currently exhibits **three known failure modes** which are under active remediation on `feature/vincent-intelligence`:
> 1. **Pole Count Tool Inversion:** Inquiries regarding pole counts often invoke `get_pole_connected_consumers` with an invalid ID instead of counting poles.
> 2. **Heterogeneous Asset Pollution on Geographic Count:** Querying "poles in Madhurawada" returns mixed assets (substations and transformers) because `asset_type` defaults to `all`.
> 3. **User Permission Identity Disconnect:** Asking "What are my permissions?" treats the query as a database search rather than reading the authenticated user's JWT claims.

---

## 8. Operational Context & Discrepancy Detection

### 8.1 Consumer Outage Context [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/operational/consumers/{customer_id}/outage-context`
* **Success Response (`200 OK`):** Active interruption status, connected feeder status, and linked work orders.

### 8.2 Cross-System Operational Conflicts [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/operational/conflicts`
* **Success Response (`200 OK`):** Returns detected conflicts (e.g., OMS status `RESTORED` while WFM crew status is `ON_SITE` or `REPAIRING`).

### 8.3 Approved Record Status Update [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `POST`
* **Route:** `/api/v1/operational/status-update`
* **Headers:** `Authorization: Bearer <TOKEN>`, `Content-Type: application/json`
* **State Machine Transitions (Enforced):**
  * Work Orders: `ASSIGNED` &rarr; `ON_SITE` &rarr; `REPAIRING` &rarr; `COMPLETED`
  * Outages: `ACTIVE` &rarr; `UNDER_REPAIR` &rarr; `RESTORED`
* **Success Response (`200 OK`):** Returns update confirmation with audit persistence confirmation.

---

## 9. Governance & Audit Telemetry Endpoints

### 9.1 Audit Query Log [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/audit/logs`
* **Query Parameters:** `limit`, `offset`, `policy_decision`
* **Access Requirement:** Role must be `auditor` or `control_room`.

### 9.2 Tool Execution Traces [STATUS: IMPLEMENTED & VERIFIED IN BASELINE]
* **Method:** `GET`
* **Route:** `/api/v1/audit/logs/{request_id}/traces`
* **Success Response (`200 OK`):** Array of deterministic tool execution steps with parameters, execution duration, and record counts.

---

## 10. TypeScript Client Interfaces (For Frontend Usage)

```typescript
// Authentication & Identity
export type UserRole = 'control_room' | 'field_engineer' | 'customer_service' | 'auditor';
export type DivisionScope = 'ALL' | 'VISAKHAPATNAM-NORTH' | 'VISAKHAPATNAM-CENTRAL' | 'VISAKHAPATNAM-SOUTH';

export interface UserSession {
  access_token: string;
  token_type: string;
  user_id: string;
  username: string;
  role: UserRole;
  division_scope: DivisionScope;
  full_name: string;
}

// Gateway Interaction
export interface GatewayQueryRequest {
  query: string;
  session_id?: string;
}

export interface ToolExecutionDetail {
  tool_name: string;
  parameters: Record<string, any>;
  execution_time_ms: number;
  records_returned: number;
}

export interface EvidenceDrawerData {
  claims: string[];
  tools_executed: ToolExecutionDetail[];
  sql_provenance?: string;
  grounding_confidence: number;
  audit_request_id: string;
}

// [IMPLEMENTED] Active Gateway Response
export interface GatewayQueryResponse {
  request_id: string;
  query: string;
  resolved_intent: string;
  overall_policy_decision: 'PERMIT' | 'DENY';
  denial_reason?: string | null;
  natural_language_response: string;
  structured_data: any;
  evidence_drawer: EvidenceDrawerData;
  execution_duration_ms: number;
  chart_spec?: ChartSpecification | null; // Optional Phase 2
}

// [PROPOSED PHASE 2] Structured Chart Specification
export interface ChartSeriesItem {
  label: string;
  value: number;
}

export interface ChartSpecification {
  chart_type: 'donut' | 'bar' | 'time_series';
  title: string;
  series: ChartSeriesItem[];
  x_axis_label?: string;
  y_axis_label?: string;
}

// [PROPOSED PHASE 2] Clarification & Multi-turn Session Context
export interface DisambiguationOption {
  label: string;
  entity_type: string;
  entity_id: string;
}

export interface SessionContext {
  session_id: string;
  turn_index: number;
  last_intent?: string;
}

export interface ClarificationResponse {
  request_id: string;
  clarification_needed: true;
  clarification_prompt: string;
  suggested_options: DisambiguationOption[];
  session_context: SessionContext;
}
```
