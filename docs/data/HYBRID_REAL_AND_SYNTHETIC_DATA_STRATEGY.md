# Hybrid Real-World and Synthetic Data Strategy

**Document Version:** 1.0
**Date:** 2026-11-21
**Project:** C2-07 Utility Ontology Engine
**Author:** Vincent (Platform & Backend Lead)

---

## 1. Architectural Philosophy: The Grounded Hybrid Approach

In utility AI engineering, training or demonstrating on raw production customer databases presents catastrophic risks:
1. **PII and Regulatory Violations:** Exposing real consumer phone numbers, names, addresses, and billing history violates India's Digital Personal Data Protection (DPDP) Act 2023.
2. **National Grid Security:** Real high-voltage geospatial network coordinates and single-line diagrams (SLDs) are operationally sensitive assets governed by national grid security guidelines and strict permission controls.
3. **Imperfect Real Data:** Real utility datasets frequently suffer from legacy schema fragmentation, missing pole tags, unrecorded jumper wire bypasses, and uncoordinated outage records.

To deliver a **fully demonstrable, mathematically intact, and safe enterprise solution**, the C2-07 Utility Ontology Engine implements a **Hybrid Real-and-Synthetic Strategy**:
* **Real Public Geography:** Authentic administrative boundaries, roads, municipal ward polygons, and landmarks from GVMC (final 120-ward delimitation) and OpenStreetMap.
* **Referentially Grounded Synthetic Grid:** 100% structurally verified 6-tier electrical distribution hierarchy (Substations &rarr; Feeders &rarr; Transformers &rarr; Poles &rarr; Meters &rarr; Consumers) with zero broken foreign keys.
* **Controlled Operational Fixtures:** Deterministic simulation fixtures designed to test and prove edge-case handling (conflict alerts, unassigned work orders, and survey gaps).

---

## 2. Standardized Provenance Taxonomy

Every table, API response payload, and dashboard metric card must explicitly declare its data provenance using this 6-tier taxonomy:

```mermaid
graph TD
    classDef real fill:#D1E7DD,stroke:#0F5132,color:#0F5132;
    classDef synth fill:#CFE2FF,stroke:#084298,color:#084298;
    classDef calc fill:#FFF3CD,stroke:#664D03,color:#664D03;

    OP["1. OFFICIAL_PUBLIC<br/>(Govt Gazettes, GVMC 120 Wards, OGD Feeds)"]:::real
    PS["2. PUBLIC_SECONDARY<br/>(OpenStreetMap Basemaps, News Reports)"]:::real
    SY["3. SYNTHETIC<br/>(Seed Generator: Transformers, Poles, Meters, Consumers)"]:::synth
    SI["4. SIMULATED<br/>(Dynamic Outages, Crew Dispatches, Grievance Streams)"]:::synth
    DE["5. DERIVED<br/>(Calculated SAIDI/SAIFI, Aggregated kVA, Topology Trees)"]:::calc
    UN["6. UNKNOWN<br/>(Legacy / Unverified External Imports)"]:::calc
```

### 2.1 Provenance Class Definitions

1. **`OFFICIAL_PUBLIC`**
   * *Definition:* Authoritative public data published by government entities, regulatory bodies, or discom official gazettes.
   * *Current Project Artifacts:* GVMC 120-ward administrative boundaries, CEA reliability formula standards, APERC tariff categorization schedules (`DOMESTIC`, `COMMERCIAL`, `INDUSTRIAL`).
   * *Usage Boundary:* Direct geometric or reference layer; strictly unclassified.

2. **`PUBLIC_SECONDARY`**
   * *Definition:* Community-sourced or open-licensed geospatial datasets.
   * *Current Project Artifacts:* OpenStreetMap vector tiles, road geometries, locality centroid coordinates (Siripuram, Madhurawada, Rushikonda, Gajuwaka).
   * *Usage Boundary:* Visualization basemaps; must include legal attribution.

3. **`SYNTHETIC`**
   * *Definition:* Programmatically generated relational entities modeled after real utility engineering schemas, adhering to 100% referential integrity and strict multi-tenant division isolation.
   * *Current Project Artifacts:* 1,501 consumers, 1,501 service connections, 301 poles, 30 transformers, 6 feeders, 2 substations.
   * *Usage Boundary:* Core application entities; phones are masked (`+91-XXXXX-#####`), and names are sequential fixtures (`Consumer 0000001`).

4. **`SIMULATED`**
   * *Definition:* Dynamic runtime events representing physical state changes, grid disturbances, crew updates, or telemetry pings.
   * *Current Project Artifacts:* 34 OMS outage events, 31 WFM work orders, 61 consumer complaints.
   * *Usage Boundary:* Operational drilldown and cross-system correlation; contains deliberate edge cases (`OUT-CONFLICT-01`).

5. **`DERIVED`**
   * *Definition:* Aggregated metrics, statistical rollups, upstream/downstream network graphs, or composite conflict determinations calculated by the application engine.
   * *Current Project Artifacts:* Upstream topology paths, conflict detection alerts (`OMS_WFM_STATUS_CONFLICT`), dashboard load summaries.
   * *Usage Boundary:* Cached or real-time query outputs; always links to underlying primary entity IDs.

6. **`UNKNOWN`**
   * *Definition:* Any data point whose origin, surveying methodology, or transformation pipeline cannot be verified against the schema registry.
   * *Rule:* **Forbidden in production.** Unverified inputs are rejected by the API schema validation layer.

---

## 3. The Anti-Hallucination Disconnection Rule

> [!IMPORTANT]
> **Cardinal Engineering Rule for C2-07:**
> Under no circumstances shall real public outage reports or real external consumer data be automatically linked to synthetic grid entities without an authoritative, verified network mapping.

* **The Problem:** If a public news feed or portal announces *"Feeder tripped in Siripuram"*, naively linking this event to synthetic transformer `DTS-VSP-0001` or synthetic consumer `CONS-VSP-0000001` creates a **false operational claim (AI hallucination)**.
* **The Solution:**
  1. Real-world administrative geography (GVMC 120 wards) provides the **spatial container**.
  2. The synthetic electrical network provides the **topological graph**.
  3. Real and synthetic layers are joined **only at the spatial container boundary level** (e.g., Ward 14 contains synthetic Substation `SUB-VSP-001`), never at the individual consumer meter level unless an authentic utility asset-to-consumer meter index exists.

---

## 4. Administrative Geography & Electrical Operational Boundaries

> [!WARNING]
> **Boundary Misalignment & Unverified Numeric Grouping Rejection:**
> In municipal administration, the Greater Visakhapatnam Municipal Corporation (GVMC) encompasses 120 wards organized across 8 administrative zones.
> **Municipal ward boundaries DO NOT align 1-to-1 with APEPDCL electrical operational divisions (North, Central, South).**
> - Electrical distribution divisions follow 33kV and 11kV high-tension (HT) feeder corridors and substation catchment zones, which cross municipal ward boundaries.
> - Any simplistic sequential grouping (such as assuming "Wards 1–18 = North, 19–75 = Central, 76–120 = South") is **factually invalid, mathematically unverified, and rejected**.
> - Furthermore, authoritative digital GeoJSON boundary polygons for the 120 wards are **NOT YET INGESTED IN THIS REPOSITORY** (they are an external government asset pending formal acquisition).
> - Currently, `network_gis.area_boundary` contains only **7 synthetic/approximated locality bounding polygons** (`Madhurawada`, `Rushikonda`, `Yendada`, `Siripuram`, `Asilmetta`, `Dwaraka Nagar`, `Gajuwaka`).

```mermaid
flowchart TD
    subgraph Municipal ["Municipal Administration (GVMC)"]
        Wards["120 Municipal Wards (8 Zones)<br/>[PENDING EXTERNAL GEOJSON INGESTION]"]
    end
    subgraph Electrical ["Electrical Distribution (APEPDCL)"]
        DivNorth["VISAKHAPATNAM-NORTH<br/>(Feeder Corridors: Madhurawada, Rushikonda)"]
        DivCentral["VISAKHAPATNAM-CENTRAL<br/>(Feeder Corridors: Siripuram, Asilmetta)"]
        DivSouth["VISAKHAPATNAM-SOUTH<br/>(Feeder Corridors: Gajuwaka Industrial)"]
    end
    Wards -.->|"Feeder Corridors Cross Ward Lines"| DivNorth
    Wards -.->|"Feeder Corridors Cross Ward Lines"| DivCentral
    Wards -.->|"Feeder Corridors Cross Ward Lines"| DivSouth
```

---

## 5. Conversational AI Gateway: Known Deficiencies & Phase 2 Targets

While the deterministic tool registry and multi-tenant division isolation are fully verified, the natural language query gateway (`/api/v1/gateway/query`) has **three known conversational-intelligence failures** that must not be claimed as complete:

1. **Pole Count Tool Inversion:**
   - *Failure:* Inquiries such as *"How many poles are in Siripuram?"* cause the tool-calling logic to invoke `get_pole_connected_consumers` rather than an asset enumeration tool.
   - *Root Cause:* The model binds the term "poles" to consumer connection tools, passing a string area name to a tool requiring a specific `pole_id`.
   - *Target Fix:* Introduce dedicated `count_network_assets` tool and explicit schema docstrings.

2. **Heterogeneous Asset Pollution on Geographic Count:**
   - *Failure:* Requesting *"poles in Madhurawada"* invokes `search_assets_by_geographic_area` with default `asset_type=all`, returning a mixed list of substations, feeders, and transformers (17 features total: 1 substation, 1 feeder, 15 transformers, 0 poles).
   - *Root Cause:* Absence of type-filtering constraint in prompt decomposition.
   - *Target Fix:* Enforce exact `asset_type` parameter extraction from query text.

3. **User Permission Identity Disconnect:**
   - *Failure:* Asking *"What permissions do I have?"* or *"Can I access South division?"* fails to resolve the authenticated caller's permissions.
   - *Root Cause:* The gateway routes the query as an external utility domain search instead of inspecting the caller's JWT claims (`role`, `division_scope`).
   - *Target Fix:* Implement an internal `get_caller_identity_and_permissions` tool that grounds responses in the active session context.

---

## 6. Implementation Roadmap for Real-World Data Ingestion

When official utility shapefiles or automated data feeds are cleared for integration:

```mermaid
flowchart TD
    Raw["1. Ingestion Adapter<br/>(CSV / GeoJSON / WFS API)"] --> Validation["2. Schema & PII Sanitizer<br/>(Mask phone/names, validate coordinates)"]
    Validation --> Provenance["3. Provenance Stamping<br/>(Assign OFFICIAL_PUBLIC / SYNTHETIC)"]
    Provenance --> Staging["4. Staging Validation Table<br/>(Verify FKs, check division isolation)"]
    Staging --> Production[("5. Live PostgreSQL Database<br/>(utility_ontology_db)")]
```

1. **Phase 1 (Current Baseline):** Complete synthetic domain baseline (3,474 rows) + real OSM basemap + real GVMC bounding boxes.
2. **Phase 2 (Nov 30 PoC):** Ingest official GVMC 120-ward GeoJSON polygon boundaries (`OFFICIAL_PUBLIC`) and link them to registered area codes.
3. **Phase 3 (Post-PoC Enterprise):** Connect authenticated Discom WFS GIS connectors into a separate staging schema before promoting to `network_gis`.
