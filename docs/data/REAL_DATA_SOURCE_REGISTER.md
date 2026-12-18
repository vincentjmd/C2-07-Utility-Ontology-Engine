# Real-World Utility & Geographic Data Source Register
## Technical Access Assessment (Not an Authoritative Legal Opinion)

**Document Version:** 1.1 (Verified Access Assessment)
**Date:** 2026-11-21
**Project:** C2-07 Utility Ontology Engine
**Author:** Vincent (Platform & Data Architect)

> [!NOTE]
> **Disclaimer & Assessment Scope:**
> This document constitutes a **technical access assessment** evaluating candidate utility data sources against system integration feasibility, observable interface protocols, and published terms of service. It does **not** constitute an authoritative legal opinion. Final enterprise integration into production discom infrastructure requires formal sign-off from APEPDCL legal, IT, and SCADA security authorities.

---

## 1. Technical Governance & Protective Integration Principles

Electrical utility datasets operate under strict cybersecurity and regulatory guidelines (Electricity Act 2003, CEA Cyber Security Guidelines 2021, APERC regulations, and DPDP Act 2023).

> [!CAUTION]
> **Integration Principles:**
> 1. **Public Web Visibility ≠ Ingestion Authorization:** Public display of tabular data or dashboards on consumer or government portals does not convey programmatic harvesting or automated ingestion rights.
> 2. **No Security Bypasses:** Under no circumstances shall agents, scripts, or adapters attempt to bypass CAPTCHAs, Cloudflare/WAF challenges, session tokens, or TLS certificate verification.
> 3. **Consumer PII Isolation:** Real consumer account details (meter numbers, names, phone numbers, tariff billing records) must never be ingested into unencrypted or shared development environments.
> 4. **Strict Provenance Tagging:** Any metric or visual asset sourced from external systems must carry explicit provenance metadata (`OFFICIAL_PUBLIC`, `PUBLIC_SECONDARY`, `SYNTHETIC`, `SIMULATED`, or `DERIVED`).

---

## 2. Technical Source Evaluation Register

Below is the technical access assessment of candidate external data sources for the Visakhapatnam distribution circle.

---

### Source 1: APEPDCL Outage Management System (OMS)
* **Entity Owner:** Andhra Pradesh Eastern Power Distribution Company Limited (APEPDCL).
* **Official URL:** `https://www.apeasternpower.com/` (Outage & Interruption Portal)
* **Domain Category:** Grid Interruption & Outage Telemetry.
* **Accessible Fields:** Outage ID, Circle (Visakhapatnam), Division (North / Central / South), Substation Name, Feeder Name, Interruption Type (Planned / Breakdown), Start Time, Expected Restoration Time (ETR), Outage Status.
* **Geographic Scope:** Eastern AP (Visakhapatnam, Vizianagaram, Srikakulam, East/West Godavari).
* **API Availability:** **NOT DOCUMENTED**. No public REST/OpenAPI endpoint exists. Web portal displays rendered HTML tables backed by session cookies.
* **Programmatic Accessibility:** **UNVERIFIED / NOT DOCUMENTED**. Direct scraping is unthrottled, lacks API contracts, and is subject to session invalidation.
* **Permitted Automated Ingestion:** **PERMISSION REQUIRED**. Public web visibility allows read-only viewing in a browser; automated harvesting is not authorized.
* **PoC Implementation Strategy:** Model synthetic outage records based directly on real APEPDCL outage categorization schemas (`PLANNED_MAINTENANCE`, `FEEDER_TRIP`, `EQUIPMENT_FAILURE`), with simulated event feeds (`SIMULATED`).

---

### Source 2: APEPDCL Real-Time Feeder Monitoring System (RTFMS)
* **Entity Owner:** APEPDCL & Power Finance Corporation (PFC / RDSS).
* **Official URL:** Internal enterprise SCADA infrastructure; state summary reporting via `https://www.apeasternpower.com/`
* **Domain Category:** 11kV Feeder SCADA Telemetry & Energy Accounting.
* **Accessible Fields:** Feeder Code, Substation Code, Voltage (kV), Current (Amps), Power Factor, Active Load (MW), Interruption Counts.
* **Geographic Scope:** All 11kV distribution feeders in Visakhapatnam Circle.
* **API Availability:** **NOT DOCUMENTED**. Internal SCADA/MODBUS/DNP3 gateway; zero public API.
* **Programmatic Accessibility:** **NO**. Restricted behind enterprise VPN and IP whitelisting.
* **Permitted Automated Ingestion:** **PERMISSION-CONTROLLED / OPERATIONALLY SENSITIVE**. Governed by CEA Cyber Security Guidelines 2021 and utility operational security policies.
* **PoC Implementation Strategy:** Mirror canonical feeder schemas (`FDR-VSP-001-01`) using synthetic electrical load profiles following diurnal curve patterns (`SYNTHETIC`).

---

### Source 3: APEPDCL 33kV & 11kV Geographic Information System (GIS)
* **Entity Owner:** APEPDCL Operation & Planning Directorate.
* **Official URL:** Enterprise internal GIS (ArcGIS / QGIS Server).
* **Domain Category:** Network Spatial Topology & Physical Assets.
* **Accessible Fields:** Asset Code, Equipment Class (Substation, 11kV Feeder, 11kV/415V DTS, LT Pole), Latitude, Longitude, Capacity (kVA).
* **Geographic Scope:** Greater Visakhapatnam City and suburban circles.
* **API Availability:** **NOT DOCUMENTED**. Internal WMS/WFS services; no public endpoint.
* **Programmatic Accessibility:** **NO**. Requires internal enterprise credentials.
* **Permitted Automated Ingestion:** **PERMISSION-CONTROLLED / OPERATIONALLY SENSITIVE**. Precise physical distribution coordinates are protected under national utility security guidelines.
* **PoC Implementation Strategy:** Generate referentially verified synthetic coordinates clustered realistically around verified public landmarks in Visakhapatnam (Siripuram and Madhurawada), explicitly labeled as `SYNTHETIC_DEMO_GRID`.

---

### Source 4: APTRANSCO Substation Regulatory Filings
* **Entity Owner:** Transmission Corporation of Andhra Pradesh Limited (APTRANSCO).
* **Official URL:** `https://aptransco.gov.in/` and APERC Tariff Petitions (`https://aperc.gov.in/`)
* **Domain Category:** Bulk Transmission Grid (220kV / 132kV / 33kV).
* **Accessible Fields:** Grid Substation Name, Voltage Class (220/33kV, 132/33kV), Interconnecting Transformers (ICTs), Installed MVA Capacity.
* **Geographic Scope:** State of Andhra Pradesh.
* **API Availability:** **NOT DOCUMENTED / NO API**. Published as public PDF gazettes and APERC regulatory filings.
* **Programmatic Accessibility:** **MANUAL EXTRACTION ONLY**.
* **Permitted Automated Ingestion:** **PERMISSION REQUIRED FOR AUTOMATION** (Public viewing and static reference permitted under open regulatory proceedings).
* **PoC Implementation Strategy:** Use real APTRANSCO bulk supply substations as authoritative upstream source references (`SUB-VSP-001` fed by 132/33kV Visakhapatnam Town Grid) (`OFFICIAL_PUBLIC`).

---

### Source 5: AP Vidyut Pravah (Ministry of Power / POSOCO)
* **Entity Owner:** Ministry of Power, Government of India & Grid-India (formerly POSOCO).
* **Official URL:** `https://vidyutpravah.in/`
* **Domain Category:** Macro Power Supply & Demand Telemetry.
* **Accessible Fields:** State-level Demand (MW), Peak Met (MW), Energy Deficit %, Current Day Shortage.
* **Geographic Scope:** Andhra Pradesh state-level and Southern Regional Grid (SR).
* **API Availability:** **NOT DOCUMENTED**. While the web application dynamically displays telemetry, there is **no published OpenAPI/REST specification or developer developer documentation** granting public API integration rights.
* **Programmatic Accessibility:** **UNVERIFIED / BROWSER-VIEW ONLY**. Endpoints are internal frontend service calls not guaranteed by any public SLA or developer contract.
* **Permitted Automated Ingestion:** **PERMISSION REQUIRED**. Public consumer visibility does not equate to documented automated programmatic ingestion.
* **PoC Implementation Strategy:** Reference macro demand/supply numbers as ambient background grid indicators in executive dashboards (`OFFICIAL_PUBLIC`).

---

### Source 6: National Power Portal (NPP) & Central Electricity Authority (CEA)
* **Entity Owner:** Central Electricity Authority (CEA), Ministry of Power.
* **Official URL:** `https://npp.gov.in/` and Open Government Data Platform (`https://data.gov.in/`)
* **Domain Category:** Standardized Technical Norms & Distribution Reliability Benchmarks.
* **Accessible Fields:** SAIFI (Frequency Index), SAIDI (Duration Index), CAIDI, Technical & Commercial (AT&C) Loss percentages.
* **Geographic Scope:** Discom-level reporting (APEPDCL aggregate).
* **API Availability:** **NOT DOCUMENTED FOR REST** (Periodic batch CSV/XLS report downloads are provided on `npp.gov.in`; certain macro datasets are published on `data.gov.in`).
* **Programmatic Accessibility:** **BATCH FILE DOWNLOAD ONLY**.
* **Permitted Automated Ingestion:** **PERMITTED FOR PUBLISHED REPORTS** under Open Government Data (OGD) License India.
* **PoC Implementation Strategy:** Adopt CEA-standard calculation formulas for SAIDI/SAIFI in the KPI metrics engine (`DERIVED`).

---

### Source 7: Greater Visakhapatnam Municipal Corporation (GVMC) 120-Ward Delimitation
* **Entity Owner:** GVMC / Government of Andhra Pradesh (MA&UD Department).
* **Official URL:** `https://www.gvmc.gov.in/` and AP State Gazette (G.O. Ms. No. 120 MA&UD)
* **Domain Category:** Administrative Geography & Urban Bounding Polygons.
* **Accessible Fields:** Ward Number (1 through 120), Zone (Zone 1 to Zone 8), Administrative Revenue Division, Landmark Localities.
* **Geographic Scope:** GVMC municipal limits.
* **API Availability:** **NOT DOCUMENTED**. Municipal GIS viewer hosted on portal; no public WFS/GeoJSON download API.
* **Programmatic Accessibility:** **NO / PORTAL VIEWER ONLY**.
* **Permitted Automated Ingestion:** **PERMISSION REQUIRED / PENDING ACQUISITION**.
* **Repository Status:** Authoritative digital GeoJSON boundary polygons for the 120 wards are **NOT LOCATED IN REPOSITORY / PENDING EXTERNAL ACQUISITION**. Currently, `network_gis.area_boundary` contains 7 synthetic bounding boxes.
* **PoC Implementation Strategy:** Model 7 major locality boundaries in Phase 1; acquire and ingest authoritative 120-ward GeoJSON polygons during Phase 2.

---

### Source 8: OpenStreetMap (OSM) & Overpass Turbo
* **Entity Owner:** OpenStreetMap Foundation & Global Volunteer Community.
* **Official URLs:**
  * Project Homepage & Legal Attribution: `https://www.openstreetmap.org/copyright`
  * Overpass API Documentation: `https://wiki.openstreetmap.org/wiki/Overpass_API`
  * Official Tile Usage Policy: `https://operations.osmfoundation.org/policies/tiles/`
* **Domain Category:** Base Topography, Road Networks, Landmarks & Buildings.
* **Accessible Fields:** Road centre-lines, building footprints, area boundaries, named locality nodes, public amenities.
* **Geographic Scope:** Worldwide / Visakhapatnam Metropolitan Area.
* **Interface & License Distinction:**
  1. **Database Licensing (ODbL 1.0):** Raw vector data is open and reusable under the Open Database License, requiring mandatory attribution: *"© OpenStreetMap contributors"*.
  2. **Overpass API Usage:** Querying vector nodes via Overpass QL is rate-limited (max 1 concurrent query/IP) and intended for targeted queries, not bulk automated scraping.
  3. **Standard Community Tile Server Policy:**
     - The standard raster tile service (`tile.openstreetmap.org`) is strictly for **live, interactive on-demand browser rendering** with valid HTTP `User-Agent` identification.
     - **Explicit Prohibition:** Bulk tile downloading, automated tile scraping, raster prefetching, and high-volume offline caching are **strictly forbidden** by the OSM Foundation tile usage policy.
* **Programmatic Accessibility:** **CONDITIONAL**. Permitted for live interactive Leaflet map viewing; strictly forbidden for bulk prefetching or offline tile harvesting.
* **PoC Implementation Strategy:** Used exclusively as an interactive basemap tile provider in `NetworkMap.tsx` with attribution, conforming strictly to the official tile usage policy.

---

## 3. Comprehensive Technical Access Assessment Matrix

| Candidate Data Source | Official Source URL | Publicly Viewable? | Publicly Downloadable? | Documented API Available? | Programmatically Accessible? | Permitted Automated Ingestion? | Technical Governance & PoC Handling |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **1. APEPDCL OMS** | `https://www.apeasternpower.com/` | YES | NO | **NOT DOCUMENTED** | **UNVERIFIED** | **PERMISSION REQUIRED** | Simulated outage stream (`SIMULATED`) |
| **2. APEPDCL RTFMS** | `https://www.apeasternpower.com/` | PARTIAL | NO | **NOT DOCUMENTED** | **NO** (VPN Whitelisted) | **PERMISSION-CONTROLLED** | Synthetic diurnal curves (`SYNTHETIC`) |
| **3. APEPDCL 33/11kV GIS** | Internal Enterprise GIS | NO | NO | **NOT DOCUMENTED** | **NO** (Role Portal) | **PERMISSION-CONTROLLED** | Referentially grounded GIS (`SYNTHETIC`) |
| **4. APTRANSCO Grid Data** | `https://aptransco.gov.in/` | YES | YES (PDFs) | **NOT DOCUMENTED** | **MANUAL ONLY** | **PERMISSION REQUIRED (AUTO)** | Upstream substation names (`OFFICIAL_PUBLIC`) |
| **5. AP Vidyut Pravah** | `https://vidyutpravah.in/` | YES | PARTIAL | **NOT DOCUMENTED** | **UNVERIFIED** | **PERMISSION REQUIRED** | Circle-level supply indicators (`OFFICIAL_PUBLIC`) |
| **6. CEA / NPP Benchmarks** | `https://npp.gov.in/` | YES | YES (CSVs) | **NOT DOCUMENTED (Batch file)**| **BATCH DOWNLOAD**| **PERMITTED (OGD India)** | Standardized reliability formulas (`DERIVED`) |
| **7. GVMC 120-Ward Delimitation** | `https://www.gvmc.gov.in/` | YES | PARTIAL | **NOT DOCUMENTED** | **NO** (Viewer only) | **PERMISSION REQUIRED / PENDING** | *Pending acquisition - not yet in repo* |
| **8. OpenStreetMap (OSM)** | `https://www.openstreetmap.org/` | YES | YES (PBF) | **YES (Overpass/Tiles)**| **CONDITIONAL (Policy)**| **ODbL (Tiles Interactive Only)**| Interactive Leaflet basemap; bulk tile scraping prohibited |
