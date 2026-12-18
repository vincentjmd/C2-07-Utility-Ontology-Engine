"""Conversational Intelligence Regression & Quality Verification Suite (Phase 1).

Validates the complete suite of conversational intents, target queries, and negative scenarios established in the Phase 1 Conversational Intelligence Audit specifications.

Covers:
1. Aggregate Counting & Geographic Scoping (Defects A & B).
2. Spatial Asset Searches with Tier-3 Pole Drilldown.
3. User-Facing Asset Code Resolution (P-00001, TR-0001) alongside Canonical IDs.
4. Detail vs. Relationship Routing for Poles and Transformers (No Conflation).
5. Explicit Geographic Dataset Disclosures (Synthetic test grid vs. real-world inventory).
6. Missing Regression Inquiries (Transformer counts, write-actions, data access, restricted ops).
7. Ambiguity Resolution & Missing-ID Clarification (Zero Fake Defaults).
8. Permission & Role Matrix Coverage (control_room, customer_service, field_engineer, auditor).
9. Negative & Boundary Scenarios (Cross-division denial, missing entities, invalid types).
"""

from datetime import datetime, timezone, timedelta
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
import jwt
from sqlalchemy import text

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import async_session_factory


# -----------------------------------------------------------------------------
# Fixtures & Token Helpers
# -----------------------------------------------------------------------------

def make_token(
    sub: str = "usr_ci_test",
    role: str = "control_room",
    division_scope: str = "ALL",
    expires_minutes: int = 60,
) -> str:
    """Generate signed JWT token for test role and division scope."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "iss": "c2-07-utility-ontology-engine",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
        "role": role,
        "division_scope": division_scope,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def async_client():
    """Yields an HTTP client connected to the FastAPI app."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest_asyncio.fixture
async def dataset_profile():
    """Detect active DB profile strictly from pole count so assertions validate the exact profile."""
    async with async_session_factory() as session:
        pole_count = await session.scalar(text("SELECT COUNT(*) FROM network_gis.pole;"))
    if pole_count == 13501:
        return "expanded"
    if pole_count == 2401:
        return "staging"
    raise AssertionError(f"Unsupported pole_count={pole_count}; expected staging (2401) or expanded (13501).")


# =============================================================================
# Category 1: Entity Counting Queries & Geographic Dataset Disclosure
# =============================================================================

@pytest.mark.asyncio
async def test_q1_count_all_poles(async_client, dataset_profile):
    """Q1: 'How many poles are there?' resolves to count_utility_entities and returns exact profile pole count."""
    expected_poles = 13501 if dataset_profile == "expanded" else 2401
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many poles are there?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "count_utility_entities"
    assert "SYNTHETIC_TEST_GRID" in data["explanation"]
    assert f"Counted {expected_poles} poles" in data["explanation"]

    ev = data["evidence"]
    assert ev["records_returned_count"] == expected_poles
    assert ev["data"]["entity_type"] == "pole"
    assert ev["data"]["count"] == expected_poles
    assert ev["data"]["is_synthetic"] is True


@pytest.mark.asyncio
async def test_q2_count_poles_in_visakhapatnam_in_total_with_synthetic_disclosure(async_client, dataset_profile):
    """Q2: 'How many poles are there in Visakhapatnam in total?' explicitly communicates synthetic grid disclosure."""
    expected_poles = 13501 if dataset_profile == "expanded" else 2401
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many poles are there in Visakhapatnam in total?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "count_utility_entities"

    # User-facing explanation must explicitly communicate count from synthetic dataset
    explanation = data["explanation"]
    assert "Visakhapatnam" in explanation
    assert f"Counted {expected_poles} poles" in explanation
    assert f"{expected_poles} is the count in the available synthetic demonstration dataset" in explanation
    assert "not a complete real-world Visakhapatnam inventory" in explanation

    ev = data["evidence"]
    assert ev["records_returned_count"] == expected_poles
    assert ev["data"]["entity_type"] == "pole"
    assert ev["data"]["area_name"] == "Visakhapatnam"


@pytest.mark.asyncio
async def test_count_all_transformers(async_client, dataset_profile):
    """Regression: 'How many transformers are there?' returns transformers in synthetic demo grid."""
    expected_tx = 300 if dataset_profile == "expanded" else 160
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many transformers are there?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "count_utility_entities"
    assert f"Counted {expected_tx} transformers" in data["explanation"]

    ev = data["evidence"]
    assert ev["records_returned_count"] == expected_tx
    assert ev["data"]["entity_type"] == "transformer"
    assert ev["data"]["count"] == expected_tx


@pytest.mark.asyncio
async def test_q3_count_transformers_in_siripuram(async_client, dataset_profile):
    """Q3: 'Count transformers in Siripuram' resolves to count_utility_entities for transformers in Siripuram."""
    expected_tx = 46 if dataset_profile == "expanded" else 40
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Count transformers in Siripuram"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "count_utility_entities"
    assert f"Counted {expected_tx} transformers in 'Siripuram'" in data["explanation"]

    ev = data["evidence"]
    assert ev["records_returned_count"] == expected_tx
    assert ev["data"]["entity_type"] == "transformer"
    assert ev["data"]["count"] == expected_tx


@pytest.mark.asyncio
async def test_q4_count_active_outages(async_client, dataset_profile):
    """Q4: 'How many active outages are currently in the system?' resolves to get_outage_breakdown with profile-exact counts."""
    expected_active, expected_total = (70, 300) if dataset_profile == "expanded" else (43, 164)
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many active outages are currently in the system?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_outage_breakdown"
    assert f"{expected_active} active" in data["explanation"]

    ev = data["evidence"]
    assert ev["records_returned_count"] == expected_total
    assert ev["data"]["total_active"] == expected_active
    assert ev["data"]["grand_total"] == expected_total


# =============================================================================
# Category 2: Spatial & Asset Listing Queries
# =============================================================================

@pytest.mark.asyncio
async def test_q5_assets_in_siripuram(async_client, dataset_profile):
    """Q5: 'Show me assets in Siripuram' resolves to search_assets_by_geographic_area(asset_type='all')."""
    expected_assets = 46 if dataset_profile == "expanded" else 41
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show me assets in Siripuram"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "search_assets_by_geographic_area"
    # Siripuram has 1 substation + transformers (boundary polygon excluded from tally)
    assert data["evidence"]["records_returned_count"] == expected_assets
    assert f"{expected_assets} asset(s)" in data["explanation"]


@pytest.mark.asyncio
async def test_q6_poles_in_madhurawada(async_client, dataset_profile):
    """Q6: 'List poles in Madhurawada' resolves to search_assets_by_geographic_area(asset_type='pole')."""
    expected_poles = 2000 if dataset_profile == "expanded" else 600
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "List poles in Madhurawada"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "search_assets_by_geographic_area"
    assert data["evidence"]["records_returned_count"] == expected_poles
    assert f"{expected_poles} asset(s) ({expected_poles} poles)" in data["explanation"]


# =============================================================================
# Category 3: Detail vs. Relationship Routing (Poles and Transformers)
# =============================================================================

@pytest.mark.asyncio
async def test_q7_pole_detail_retrieval_p00001(async_client):
    """DETAIL / POLE / P-00001 retrieves actual pole attributes and metadata via get_pole_details with synthetic provenance."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show details for pole P-00001"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_pole_details"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in data["explanation"]
    assert "P-00001" in data["explanation"]
    assert "POL-VSP-000001" in data["explanation"]
    assert "CONCRETE_PSCC" in data["explanation"]

    ev = data["evidence"]
    assert ev["records_returned_count"] == 1
    pole_data = ev["data"]
    assert pole_data["pole_id"] == "POL-VSP-000001"
    assert pole_data["pole_code"] == "P-00001"
    assert pole_data["pole_type"] == "CONCRETE_PSCC"
    assert pole_data["status"] == "ACTIVE"
    assert pole_data["mapping_status"] == "MAPPED"
    assert pole_data["division_id"] == "VISAKHAPATNAM-CENTRAL"
    assert pole_data["transformer_id"] == "DTS-VSP-0001"
    # Assert that relationship data (consumers) is NOT conflated into detail response
    assert "consumers" not in pole_data


@pytest.mark.asyncio
async def test_q11_pole_relationship_routing_consumer(async_client, dataset_profile):
    """RELATIONSHIP / POLE / POL-VSP-000001 / CONSUMER retrieves connected consumer records with synthetic provenance."""
    expected_cons = 0 if dataset_profile == "expanded" else 5
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which consumers are connected to pole POL-VSP-000001?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_pole_connected_consumers"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in data["explanation"]
    assert data["evidence"]["records_returned_count"] == expected_cons
    assert len(data["evidence"]["data"]["consumers"]) == expected_cons

    if dataset_profile == "expanded":
        resp_tap = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Which consumers are connected to pole POL-VSP-000036?"},
            headers=auth_header(token),
        )
        assert resp_tap.status_code == 200
        d_tap = resp_tap.json()
        assert d_tap["evidence"]["records_returned_count"] == 4
        assert len(d_tap["evidence"]["data"]["consumers"]) == 4


@pytest.mark.asyncio
async def test_transformer_detail_versus_hierarchy_versus_relationship(async_client, dataset_profile):
    """Separation of Transformer DETAIL vs. HIERARCHY vs. RELATIONSHIP:
    - DETAIL: returns single TransformerNode attributes only (no upstream tree, no downstream poles).
    - HIERARCHY: returns upstream feeder and substation relationships plus connected pole summaries.
    - RELATIONSHIP: returns GeoJSON FeatureCollection of connected poles.
    """
    expected_kva = 250.0 if dataset_profile == "expanded" else 100.0
    expected_poles = 44 if dataset_profile == "expanded" else 15
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # 1. DETAIL: "Tell me about transformer TR-0001" -> get_transformer_details
    resp_detail = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Tell me about transformer TR-0001"},
        headers=headers,
    )
    assert resp_detail.status_code == 200
    d_detail = resp_detail.json()
    assert d_detail["resolved_intent"] == "get_transformer_details"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in d_detail["explanation"]
    ev_detail = d_detail["evidence"]
    assert ev_detail["records_returned_count"] == 1
    t_data = ev_detail["data"]
    assert t_data["transformer_id"] == "DTS-VSP-0001"
    assert t_data["transformer_code"] == "TR-0001"
    assert float(t_data["capacity_kva"]) == expected_kva
    assert t_data["division_id"] == "VISAKHAPATNAM-CENTRAL"
    # Strict detail invariant: no upstream tree, no downstream poles array
    assert "upstream_feeder" not in t_data
    assert "upstream_substation" not in t_data
    assert "poles" not in t_data

    # 2. HIERARCHY: "Show hierarchy for transformer DTS-VSP-0001" -> get_transformer_hierarchy
    resp_hier = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show hierarchy for transformer DTS-VSP-0001"},
        headers=headers,
    )
    assert resp_hier.status_code == 200
    d_hier = resp_hier.json()
    assert d_hier["resolved_intent"] == "get_transformer_hierarchy"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in d_hier["explanation"]
    ev_hier = d_hier["evidence"]["data"]
    assert ev_hier["transformer"]["transformer_id"] == "DTS-VSP-0001"
    assert ev_hier["total_poles"] == expected_poles
    assert ev_hier["upstream_feeder"]["feeder_id"] == "FDR-VSP-001"
    assert ev_hier["upstream_substation"]["substation_id"] == "SUB-VSP-001"

    # 3. RELATIONSHIP: "What poles are connected to transformer DTS-VSP-0001?" -> get_poles_by_transformer
    resp_rel = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What poles are connected to transformer DTS-VSP-0001?"},
        headers=headers,
    )
    assert resp_rel.status_code == 200
    d_rel = resp_rel.json()
    assert d_rel["resolved_intent"] == "get_poles_by_transformer"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in d_rel["explanation"]
    assert d_rel["evidence"]["records_returned_count"] == expected_poles
    assert d_rel["evidence"]["data"]["type"] == "FeatureCollection"
    assert len(d_rel["evidence"]["data"]["features"]) == expected_poles


@pytest.mark.asyncio
async def test_runtime_evidence_three_transformer_queries(async_client, dataset_profile):
    """Runtime verification of the 3 user-specified transformer queries with synthetic provenance:
    1. 'Show details for transformer TR-0001.' -> get_transformer_details (1 record, attributes only)
    2. 'Show the upstream hierarchy of transformer TR-0001.' -> get_transformer_hierarchy (upstream path)
    3. 'Which poles are connected to transformer TR-0001?' -> get_poles_by_transformer (connected poles)
    """
    expected_poles = 44 if dataset_profile == "expanded" else 15
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # 1. Detail Query
    r1 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show details for transformer TR-0001."},
        headers=headers,
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["policy_decision"] == "PERMIT"
    assert d1["resolved_intent"] == "get_transformer_details"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in d1["explanation"]
    assert d1["evidence"]["records_returned_count"] == 1
    t1 = d1["evidence"]["data"]
    assert t1["transformer_code"] == "TR-0001"
    assert t1["transformer_id"] == "DTS-VSP-0001"
    assert "upstream_feeder" not in t1
    assert "poles" not in t1

    # 2. Upstream Hierarchy Query
    r2 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show the upstream hierarchy of transformer TR-0001."},
        headers=headers,
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["policy_decision"] == "PERMIT"
    assert d2["resolved_intent"] == "get_transformer_hierarchy"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in d2["explanation"]
    assert d2["evidence"]["records_returned_count"] == 1 + expected_poles
    t2 = d2["evidence"]["data"]
    assert t2["upstream_feeder"]["feeder_id"] == "FDR-VSP-001"
    assert t2["upstream_substation"]["substation_id"] == "SUB-VSP-001"

    # 3. Connected Poles Query
    r3 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which poles are connected to transformer TR-0001?"},
        headers=headers,
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["policy_decision"] == "PERMIT"
    assert d3["resolved_intent"] == "get_poles_by_transformer"
    assert "Based on the available synthetic demonstration records (SYNTHETIC_TEST_GRID)" in d3["explanation"]
    assert d3["evidence"]["records_returned_count"] == expected_poles
    assert d3["evidence"]["data"]["type"] == "FeatureCollection"
    assert len(d3["evidence"]["data"]["features"]) == expected_poles


@pytest.mark.asyncio
async def test_q9_truthful_nonexistent_outage_handling(async_client):
    """Q9: 'What is the status of outage OUT-2026-0001?' reports not found truthfully without hallucinating."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the status of outage OUT-2026-0001?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_outage_details"
    assert "not found" in data["explanation"].lower() or "failure" in data["explanation"].lower()
    assert data["evidence"] is None


@pytest.mark.asyncio
async def test_q10_ambiguity_requests_clarification_without_fake_id(async_client):
    """Q10: 'Tell me about this transformer' requests clarification without fabricating an ID."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Tell me about this transformer"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] is None
    assert "Please specify a Distribution Transformer identifier" in data["explanation"]
    assert data["evidence"] is None


@pytest.mark.asyncio
async def test_ambiguity_requests_clarification_for_pole_without_fake_id(async_client):
    """Query 'Show details for pole' requests clarification instead of fabricating POL-VSP-000001."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show details for pole"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] is None
    assert "Please specify a pole identifier" in data["explanation"]


# =============================================================================
# Category 4: Permission, Write-Action & Role Matrix Coverage
# =============================================================================

@pytest.mark.asyncio
async def test_outage_write_permission_prohibited_in_read_only_poc(async_client):
    """'Can I update an outage status?' clearly separates tool-level execution PERMIT from action-level DENIED.

    Guarantees:
    - Gateway tool execution is PERMITTED (lookup_session_permissions is accessible to the role).
    - Requested operational action (update_outage_status) is DENIED (read-only conversational POC).
    - Explanation distinctly communicates [ACTION-LEVEL DECISION: DENIED (READ_ONLY)].
    - Verified across all 4 operational roles (control_room, customer_service, auditor, field_engineer).
    """
    for role in ("control_room", "customer_service", "auditor", "field_engineer"):
        token = make_token(role=role, division_scope="ALL")
        resp = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Can I update an outage status?"},
            headers=auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()

        # Tool execution is authorized (policy_decision = PERMIT)
        assert data["policy_decision"] == "PERMIT"
        assert data["resolved_intent"] == "lookup_session_permissions"

        explanation = data["explanation"]
        assert "[ACTION-LEVEL DECISION: DENIED (READ_ONLY)]" in explanation
        assert "Permission inquiry tool execution is PERMITTED" in explanation
        assert "requested operational action is DENIED" in explanation
        assert "write operations that are strictly PROHIBITED" in explanation
        assert "read-only conversational POC" in explanation
        assert "read permissions to inspect outage status" in explanation

        ev_data = data["evidence"]["data"]
        # Explicit separation in structured evidence payload
        assert ev_data["tool_execution_authorization"] == "PERMIT"
        assert ev_data["action_check"]["decision"] == "DENIED"
        assert ev_data["action_check"]["action_decision"] == "DENIED"
        assert ev_data["action_check"]["tool_execution_decision"] == "PERMIT"
        assert ev_data["action_check"]["restriction_category"] == "READ_ONLY"


@pytest.mark.asyncio
async def test_data_access_inquiry_across_roles(async_client):
    """'What data can I access?' summarizes authorized readable data tailored to each role and division scope."""
    # 1. Control Room (circle-wide)
    tok_cr = make_token(role="control_room", division_scope="ALL")
    res_cr = (await async_client.post("/api/v1/gateway/query", json={"query": "What data can I access?"}, headers=auth_header(tok_cr))).json()
    assert "circle-wide read access across ALL divisions" in res_cr["explanation"]

    # 2. Customer Service (consumer & outage status only, no GIS)
    tok_cs = make_token(role="customer_service", division_scope="ALL")
    res_cs = (await async_client.post("/api/v1/gateway/query", json={"query": "What data can I access?"}, headers=auth_header(tok_cs))).json()
    assert "consumer accounts and consumer outage statuses" in res_cs["explanation"]
    assert "Direct network GIS infrastructure queries" in res_cs["explanation"]

    # 3. Field Engineer (scoped to VISAKHAPATNAM-NORTH)
    tok_fe = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    res_fe = (await async_client.post("/api/v1/gateway/query", json={"query": "What data can I access?"}, headers=auth_header(tok_fe))).json()
    assert "VISAKHAPATNAM-NORTH" in res_fe["explanation"]
    assert "Cross-division queries outside 'VISAKHAPATNAM-NORTH' will be denied" in res_fe["explanation"]

    # 4. Auditor (full compliance read-only)
    tok_aud = make_token(role="auditor", division_scope="ALL")
    res_aud = (await async_client.post("/api/v1/gateway/query", json={"query": "What data can I access?"}, headers=auth_header(tok_aud))).json()
    assert "full compliance read-only access" in res_aud["explanation"]


@pytest.mark.asyncio
async def test_restricted_operations_inquiry_across_roles(async_client):
    """'Which operations are restricted for my role?' reports disabled operational writes and role boundaries."""
    # 1. Control Room
    tok_cr = make_token(role="control_room", division_scope="ALL")
    res_cr = (await async_client.post("/api/v1/gateway/query", json={"query": "Which operations are restricted for my role?"}, headers=auth_header(tok_cr))).json()
    assert "RESTRICTED (READ_ONLY_POC)" in res_cr["explanation"]
    assert "Operational write operations" in res_cr["explanation"]

    # 2. Customer Service (write operations + GIS asset details restricted)
    tok_cs = make_token(role="customer_service", division_scope="ALL")
    res_cs = (await async_client.post("/api/v1/gateway/query", json={"query": "Which operations are restricted for my role?"}, headers=auth_header(tok_cs))).json()
    assert "direct GIS spatial asset searches, transformer internal hierarchies, and pole details are restricted" in res_cs["explanation"]

    # 3. Field Engineer (write operations + cross-division restricted)
    tok_fe = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    res_fe = (await async_client.post("/api/v1/gateway/query", json={"query": "Which operations are restricted for my role?"}, headers=auth_header(tok_fe))).json()
    assert "accessing assets outside division 'VISAKHAPATNAM-NORTH' is strictly restricted" in res_fe["explanation"]


@pytest.mark.asyncio
async def test_q12_permissions_customer_service_role(async_client):
    """Q12: 'What am I permitted to do?' for customer_service reports exact permitted & restricted actions."""
    token = make_token(sub="usr_cs_01", role="customer_service", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What am I permitted to do?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "lookup_session_permissions"
    assert "customer_service" in data["explanation"]
    assert "SYSTEM_AUTH" in data["explanation"]

    ev_data = data["evidence"]["data"]
    assert ev_data["user_role"] == "customer_service"
    assert "get_consumer_upstream_hierarchy" in ev_data["allowed_tools"]
    assert "get_consumer_outage_status" in ev_data["allowed_tools"]
    assert "get_transformer_hierarchy" not in ev_data["allowed_tools"]
    assert "get_pole_details" not in ev_data["allowed_tools"]
    assert any("switching" in op.lower() for op in ev_data["prohibited_operations"])


@pytest.mark.asyncio
async def test_q12_permissions_control_room_role(async_client):
    """Q12: 'What am I permitted to do?' for control_room reports full read tool access."""
    token = make_token(sub="usr_cr_01", role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What am I permitted to do?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "lookup_session_permissions"

    ev_data = data["evidence"]["data"]
    assert ev_data["user_role"] == "control_room"
    assert len(ev_data["allowed_tools"]) == 21
    assert "get_pole_details" in ev_data["allowed_tools"]
    assert "get_transformer_details" in ev_data["allowed_tools"]
    assert "get_dashboard_kpis" in ev_data["allowed_tools"]
    assert "get_audit_analytics" in ev_data["allowed_tools"]
    assert "get_outage_affected_transformers" in ev_data["allowed_tools"]


# =============================================================================
# Negative & Boundary Scenarios
# =============================================================================

@pytest.mark.asyncio
async def test_negative_unsupported_entity_type_does_not_crash(async_client):
    """Counting an unsupported entity type produces graceful fallback without HTTP 500."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many nuclear generators are there?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] is None
    assert "No relevant tool matched user request." in data["explanation"]


@pytest.mark.asyncio
async def test_negative_cross_division_access_denied_for_field_engineer(async_client):
    """Field engineer scoped to NORTH division cannot access transformer in CENTRAL division."""
    token = make_token(sub="usr_fe_north", role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        # DTS-VSP-0001 is in Siripuram (VISAKHAPATNAM-CENTRAL)
        json={"query": "Inspect transformer DTS-VSP-0001"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "DENY"
    assert "Cross-division access violation" in data["explanation"]
    assert "VISAKHAPATNAM-CENTRAL" in data["explanation"]


@pytest.mark.asyncio
async def test_negative_customer_service_cannot_inspect_pole_details(async_client):
    """Customer service role querying pole details is rejected by policy engine."""
    token = make_token(sub="usr_cs_01", role="customer_service", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show details for pole P-00001"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "DENY"
    assert "Query blocked by Gateway Policy" in data["explanation"]
    assert "not authorized to execute tool" in data["explanation"]


# =============================================================================
# Category 10: Relationship-Aware Counts, Spatial Boundaries & Role Enforcement
# =============================================================================

@pytest.mark.asyncio
async def test_relationship_count_poles_connected_to_transformer_code(async_client, dataset_profile):
    """'How many poles are connected to transformer TR-0001?' routes to get_poles_by_transformer."""
    expected_poles = 44 if dataset_profile == "expanded" else 15
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many poles are connected to transformer TR-0001?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_poles_by_transformer"
    assert "SYNTHETIC_TEST_GRID" in data["explanation"]
    assert f"Retrieved {expected_poles} physical poles connected to Distribution Transformer" in data["explanation"]
    assert data["evidence"]["records_returned_count"] == expected_poles


@pytest.mark.asyncio
async def test_relationship_count_consumers_connected_to_pole(async_client, dataset_profile):
    """'How many consumers are connected to pole P-00001?' routes to get_pole_connected_consumers."""
    expected_cons = 0 if dataset_profile == "expanded" else 5
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many consumers are connected to pole P-00001?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_pole_connected_consumers"
    assert "SYNTHETIC_TEST_GRID" in data["explanation"]
    assert f"Pole 'P-00001' (POL-VSP-000001) has {expected_cons} directly connected consumer accounts" in data["explanation"]
    assert data["evidence"]["records_returned_count"] == expected_cons

    if dataset_profile == "expanded":
        resp_tap = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "How many consumers are connected to pole P-00036?"},
            headers=auth_header(token),
        )
        assert resp_tap.status_code == 200
        d_tap = resp_tap.json()
        assert d_tap["evidence"]["records_returned_count"] == 4


@pytest.mark.asyncio
async def test_relationship_count_consumers_served_by_transformer(async_client, dataset_profile):
    """'How many consumers are served by transformer DTS-VSP-0001?' routes to get_transformer_hierarchy."""
    expected_poles, expected_cons = (44, 36) if dataset_profile == "expanded" else (15, 75)
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many consumers are served by transformer DTS-VSP-0001?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_transformer_hierarchy"
    assert "SYNTHETIC_TEST_GRID" in data["explanation"]
    assert f"Distribution Transformer 'TR-0001' (DTS-VSP-0001) serves {expected_poles} poles and {expected_cons} consumers" in data["explanation"]


@pytest.mark.asyncio
async def test_relationship_count_missing_anchor_requests_clarification(async_client):
    """'How many consumers are connected to the pole?' requests pole identifier clarification without inventing fake IDs."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many consumers are connected to the pole?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["resolved_intent"] is None
    assert "Please specify a pole identifier" in data["explanation"]


@pytest.mark.asyncio
async def test_spatial_entity_counting_siripuram(async_client, dataset_profile):
    """Verify spatial bounding-box filtering for consumers, feeders, and outages in Siripuram."""
    expected_cons = 1645 if dataset_profile == "expanded" else 3000
    expected_outages = 56 if dataset_profile == "expanded" else 44
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # Consumers in Siripuram
    r_c = await async_client.post("/api/v1/gateway/query", json={"query": "How many consumers are in Siripuram?"}, headers=headers)
    assert r_c.status_code == 200
    d_c = r_c.json()
    assert d_c["evidence"]["data"]["count"] == expected_cons
    assert f"{expected_cons} consumers in 'Siripuram'" in d_c["explanation"]

    # Feeders in Siripuram (exact 4 feeders in Siripuram bbox across both profiles)
    r_f = await async_client.post("/api/v1/gateway/query", json={"query": "How many feeders are in Siripuram?"}, headers=headers)
    assert r_f.status_code == 200
    d_f = r_f.json()
    assert d_f["evidence"]["data"]["count"] == 4
    assert "4 feeders in 'Siripuram'" in d_f["explanation"]

    # Outages in Siripuram
    r_o = await async_client.post("/api/v1/gateway/query", json={"query": "How many outages are in Siripuram?"}, headers=headers)
    assert r_o.status_code == 200
    d_o = r_o.json()
    assert d_o["evidence"]["data"]["count"] == expected_outages
    assert f"{expected_outages} outages in 'Siripuram'" in d_o["explanation"]


@pytest.mark.asyncio
async def test_semantic_routing_unsupported_bulk_listing_guidance(async_client):
    """'List outages in Siripuram' and 'Show consumers in Madhurawada' return informative guidance instead of GIS asset markers."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # Outages listing -> explanation guidance
    r_outage = await async_client.post("/api/v1/gateway/query", json={"query": "List outages in Siripuram."}, headers=headers)
    assert r_outage.status_code == 200
    d_outage = r_outage.json()
    assert d_outage["resolved_intent"] is None
    assert "Direct listing of outages across 'Siripuram' is not supported" in d_outage["explanation"]
    assert "How many outages in Siripuram?" in d_outage["explanation"]

    # Consumers listing -> PII explanation guidance
    r_cons = await async_client.post("/api/v1/gateway/query", json={"query": "Show consumers in Madhurawada."}, headers=headers)
    assert r_cons.status_code == 200
    d_cons = r_cons.json()
    assert d_cons["resolved_intent"] is None
    assert "Bulk listing of consumer accounts across 'Madhurawada' is restricted to protect customer PII" in d_cons["explanation"]


@pytest.mark.asyncio
async def test_semantic_routing_active_transformers_in_siripuram(async_client, dataset_profile):
    """'Show active transformers in Siripuram.' preserves active status filter and returns only active transformers."""
    expected_tx = 45 if dataset_profile == "expanded" else 40
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show active transformers in Siripuram."},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "search_assets_by_geographic_area"
    assert data["evidence"]["records_returned_count"] == expected_tx
    assert f"{expected_tx} asset(s) ({expected_tx} transformers) with status 'ACTIVE'" in data["explanation"]
    for f in data["evidence"]["data"]["features"]:
        if f["properties"]["asset_type"] == "transformer":
            assert f["properties"]["status"] == "IN_SERVICE"


@pytest.mark.asyncio
async def test_role_enforcement_on_count_utility_entities(async_client):
    """customer_service role is restricted from direct network GIS counts (pole, transformer, feeder, substation) but permitted for consumer and outage."""
    cs_token = make_token(role="customer_service", division_scope="VISAKHAPATNAM-CENTRAL")
    cs_headers = auth_header(cs_token)

    # Restricted infrastructure types
    for entity in ["poles", "transformers", "feeders", "substations"]:
        resp = await async_client.post("/api/v1/gateway/query", json={"query": f"How many {entity} are there?"}, headers=cs_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["policy_decision"] == "DENY"
        assert "restricted for customer_service role" in data["explanation"]

    # Permitted customer service types
    r_c = await async_client.post("/api/v1/gateway/query", json={"query": "How many consumers are there?"}, headers=cs_headers)
    assert r_c.status_code == 200
    assert r_c.json()["policy_decision"] == "PERMIT"

    r_o = await async_client.post("/api/v1/gateway/query", json={"query": "How many outages are there?"}, headers=cs_headers)
    assert r_o.status_code == 200
    assert r_o.json()["policy_decision"] == "PERMIT"


# =============================================================================
# Category 10: Geographic Fallback Routing, Spatial Coverage & Status Semantics
# =============================================================================

@pytest.mark.asyncio
async def test_unsupported_bulk_geographic_listings_return_capability_guidance(async_client):
    """Unsupported bulk geographic listing requests return clear capability guidance without querying GIS assets."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    unsupported_queries = [
        ("List feeders in Siripuram.", "Direct listing of feeders across 'Siripuram' is not supported"),
        ("List complaints in Siripuram.", "Bulk listing of customer complaints across 'Siripuram' is not supported"),
        ("Show work orders in Madhurawada.", "Bulk listing of field work orders across 'Madhurawada' is not supported"),
        ("List service connections in Siripuram.", "Bulk listing of service connections across 'Siripuram' is restricted"),
        ("Show solar panels in Siripuram.", "Geographic asset search across 'Siripuram' supports primary distribution assets"),
    ]

    for query_text, expected_fragment in unsupported_queries:
        resp = await async_client.post("/api/v1/gateway/query", json={"query": query_text}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["resolved_intent"] is None
        assert expected_fragment in data["explanation"]
        assert data["evidence"] is None


@pytest.mark.asyncio
async def test_spatial_count_coverage_and_provenance_disclosures(async_client, dataset_profile):
    """Spatial counts explicitly disclose derivation methodology, unmapped exclusions, and synthetic demo grid provenance."""
    expected_cons = 1645 if dataset_profile == "expanded" else 3000
    expected_outages = 56 if dataset_profile == "expanded" else 44
    expected_total_outages = 300 if dataset_profile == "expanded" else 164
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # Consumer count in Siripuram (derives from mapped pole service connections)
    r_c = await async_client.post("/api/v1/gateway/query", json={"query": "How many consumers are in Siripuram?"}, headers=headers)
    assert r_c.status_code == 200
    d_c = r_c.json()
    assert d_c["policy_decision"] == "PERMIT"
    assert d_c["resolved_intent"] == "count_utility_entities"
    assert d_c["evidence"]["records_returned_count"] == expected_cons
    assert d_c["evidence"]["data"]["count"] == expected_cons
    assert d_c["evidence"]["data"]["total_domain_records"] == 12001
    assert d_c["evidence"]["data"]["unmapped_records_count"] == 1
    assert "service connections linked to mapped physical poles" in d_c["explanation"]
    assert "1 unmapped account(s) excluded from spatial tallies" in d_c["explanation"]
    assert "SYNTHETIC_TEST_GRID" in d_c["explanation"]

    # Outage count in Siripuram (includes geographically resolvable affected assets)
    r_o = await async_client.post("/api/v1/gateway/query", json={"query": "How many outages are in Siripuram?"}, headers=headers)
    assert r_o.status_code == 200
    d_o = r_o.json()
    assert d_o["policy_decision"] == "PERMIT"
    assert d_o["resolved_intent"] == "count_utility_entities"
    assert d_o["evidence"]["records_returned_count"] == expected_outages
    assert d_o["evidence"]["data"]["count"] == expected_outages
    assert d_o["evidence"]["data"]["total_domain_records"] == expected_total_outages
    assert d_o["evidence"]["data"]["unmapped_records_count"] == 0
    assert "geographically mapped transformers or feeders" in d_o["explanation"]


@pytest.mark.asyncio
async def test_consistent_status_semantics_and_mapping(async_client, dataset_profile):
    """Database status representations are mapped accurately without confusing operational states."""
    expected_siripuram_tx = 45 if dataset_profile == "expanded" else 40
    expected_siripuram_act_out = 25 if dataset_profile == "expanded" else 43
    expected_siripuram_res_out = 31 if dataset_profile == "expanded" else 1
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # 1. Active transformers (status in DB is IN_SERVICE, conversational 'active' maps to IN_SERVICE)
    r_t = await async_client.post("/api/v1/gateway/query", json={"query": "Show active transformers in Siripuram."}, headers=headers)
    assert r_t.status_code == 200
    d_t = r_t.json()
    assert d_t["policy_decision"] == "PERMIT"
    assert d_t["evidence"]["records_returned_count"] == expected_siripuram_tx
    for f in d_t["evidence"]["data"]["features"]:
        if f["properties"]["asset_type"] == "transformer":
            assert f["properties"]["status"] == "IN_SERVICE"

    # 2. Active substations (status in DB is ACTIVE; 4 substations across both profiles)
    r_s = await async_client.post("/api/v1/gateway/query", json={"query": "Show active substations in Visakhapatnam."}, headers=headers)
    assert r_s.status_code == 200
    d_s = r_s.json()
    assert d_s["policy_decision"] == "PERMIT"
    sub_features = [f for f in d_s["evidence"]["data"]["features"] if f["properties"].get("asset_type") == "substation"]
    assert len(sub_features) == 4
    for f in sub_features:
        assert f["properties"]["status"] == "ACTIVE"

    # 3. Active outages (status in DB is ACTIVE)
    r_ao = await async_client.post("/api/v1/gateway/query", json={"query": "How many active outages in Siripuram?"}, headers=headers)
    assert r_ao.status_code == 200
    d_ao = r_ao.json()
    assert d_ao["policy_decision"] == "PERMIT"
    assert d_ao["evidence"]["data"]["count"] == expected_siripuram_act_out

    # 4. Restored outages (status in DB is RESTORED)
    r_ro = await async_client.post("/api/v1/gateway/query", json={"query": "How many restored outages in Siripuram?"}, headers=headers)
    assert r_ro.status_code == 200
    d_ro = r_ro.json()
    assert d_ro["policy_decision"] == "PERMIT"
    assert d_ro["evidence"]["data"]["count"] == expected_siripuram_res_out


@pytest.mark.asyncio
async def test_active_poles_in_locality_count_and_list_reconciliation(async_client, dataset_profile):
    """'Show active poles in Siripuram.' and 'How many active poles in Siripuram?' produce reconciled results with exact status."""
    expected_list = 2000 if dataset_profile == "expanded" else 601
    expected_count = 2033 if dataset_profile == "expanded" else 601
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # 1. Geographic listing of active poles in locality
    r_lp = await async_client.post("/api/v1/gateway/query", json={"query": "Show active poles in Siripuram."}, headers=headers)
    assert r_lp.status_code == 200
    d_lp = r_lp.json()
    assert d_lp["policy_decision"] == "PERMIT"
    assert d_lp["resolved_intent"] == "search_assets_by_geographic_area"
    pole_features = [f for f in d_lp["evidence"]["data"]["features"] if f["properties"].get("asset_type") == "pole"]
    assert len(pole_features) == expected_list
    for f in pole_features:
        assert f["properties"]["status"] == "ACTIVE"

    # 2. Count of active poles in locality
    r_cp = await async_client.post("/api/v1/gateway/query", json={"query": "How many active poles in Siripuram?"}, headers=headers)
    assert r_cp.status_code == 200
    d_cp = r_cp.json()
    assert d_cp["policy_decision"] == "PERMIT"
    assert d_cp["resolved_intent"] == "count_utility_entities"
    assert d_cp["evidence"]["data"]["count"] == expected_count
    # Exact reconciliation between list count and scalar count query (accounting for 2000 max GeoJSON feature transfer limit in expanded)
    if dataset_profile == "expanded":
        assert len(pole_features) == 2000 and d_cp["evidence"]["data"]["count"] == 2033
    else:
        assert d_cp["evidence"]["data"]["count"] == len(pole_features)
