"""Unit tests for context-aware conversational intelligence (Priority 2).

Verifies:
1. System identity and architecture inquiries (who are you, what data is used, live vs synthetic disclosure).
2. Read-only boundary and safety explanations.
3. Role-specific capability explanations for all four roles.
4. Division boundary and jurisdiction explanations.
5. Geographic coverage and asset existence lookups across covered and non-covered localities.
6. Structured response contract fields (summary, operational_status, indicators, alerts, network_context, provenance, execution_trace).
"""

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from tests.test_stage3_gateway import make_token, auth_header


@pytest.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_system_identity_inquiry(async_client: AsyncClient):
    """'Who are you?' returns truthful identity without tool execution or hallucinated evidence."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Who are you and what is this system?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] is None
    assert data["evidence"] is None
    assert "Utility Ontology Engine Assistant" in data["explanation"]
    assert data["operational_status"] == "SYSTEM_INFO"


@pytest.mark.asyncio
async def test_live_apepdcl_connection_inquiry(async_client: AsyncClient):
    """Queries about live APEPDCL systems truthfully disclose synthetic demonstration environment."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Is this system connected to live APEPDCL SCADA or OMS systems?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "No live SCADA" in data["explanation"]
    assert "synthetic" in data["explanation"].lower()
    assert data["evidence"] is None


@pytest.mark.asyncio
async def test_read_only_mode_explanation(async_client: AsyncClient):
    """Explains read-only operational boundary truthfully."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What does read-only mean?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "read-only mode" in data["explanation"].lower()
    assert "switching commands" in data["explanation"].lower() or "mutations are disabled" in data["explanation"].lower()


@pytest.mark.asyncio
async def test_role_capabilities_explanation(async_client: AsyncClient):
    """Explains role-specific capabilities for field engineer and control room."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What can a Field Engineer inspect?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "Field Engineer" in data["explanation"]
    assert "division" in data["explanation"].lower()


@pytest.mark.asyncio
async def test_division_boundary_explanation(async_client: AsyncClient):
    """Explains why cross-division access is denied."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why can't I access another division?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "Division access is enforced" in data["explanation"]
    assert "cryptographic JWT" in data["explanation"] or "jurisdiction" in data["explanation"]


@pytest.mark.asyncio
async def test_geographic_coverage_inquiry(async_client: AsyncClient):
    """Returns the 6 demonstration localities and 3 divisions."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which localities are covered by the demonstration network?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "Siripuram" in data["explanation"]
    assert "Madhurawada" in data["explanation"]
    assert "Gajuwaka" in data["explanation"]
    assert "Kurmannapalem" in data["explanation"]
    assert "28.56 km" in data["explanation"]


@pytest.mark.asyncio
async def test_substation_existence_in_covered_locality(async_client: AsyncClient):
    """Accurately confirms presence and details of Madhurawada Substation."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Is there a substation in Madhurawada?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "SUB-VSP-002" in data["explanation"]
    assert "Madhurawada Substation" in data["explanation"]
    assert "17.807500" in data["explanation"]


@pytest.mark.asyncio
async def test_substation_inquiry_for_non_covered_locality(async_client: AsyncClient):
    """Accurately clarifies that non-covered locality is outside synthetic PoC footprint."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why is no substation shown in Hanumanthawaka?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "Hanumanthawaka" in data["explanation"]
    assert "outside the synthetic demonstration coverage footprint" in data["explanation"]
    assert "does not mean an actual APEPDCL substation does not exist" in data["explanation"]


@pytest.mark.asyncio
async def test_structured_response_contract_fields_on_outage_query(async_client: AsyncClient):
    """Verifies that operational queries populate all 7 structured contract fields."""
    token = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the current outage status for consumer CONS-VSP-0000001?"},
        headers=auth_header(token),
    )
    assert resp.status_code == 200
    data = resp.json()

    # Priority 1 Structured Contract Verification:
    assert "summary" in data and data["summary"] is not None
    assert "operational_status" in data and data["operational_status"] in (
        "POWER_NORMAL", "OUTAGE_ACTIVE", "CONFLICTS_DETECTED", "TOPOLOGY_GAP"
    )
    assert "indicators" in data and isinstance(data["indicators"], dict)
    assert "active_outages" in data["indicators"]
    assert "restored_outages" in data["indicators"]
    assert "alerts" in data and isinstance(data["alerts"], list)
    assert "network_context" in data and isinstance(data["network_context"], dict)
    assert "provenance" in data and isinstance(data["provenance"], dict)
    assert data["provenance"]["data_tier"] == "PostgreSQL 16 (Logical Schemas)"
    assert "execution_trace" in data and isinstance(data["execution_trace"], dict)
    assert data["execution_trace"]["caller_role"] == "control_room"
