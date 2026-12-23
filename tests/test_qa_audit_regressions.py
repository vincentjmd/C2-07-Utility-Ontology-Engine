"""Regression test suite for defects identified during the complete functional QA audit."""

from datetime import datetime, timedelta, timezone
import jwt
import pytest
from httpx import AsyncClient, ASGITransport

from backend.app.config import settings
from backend.app.main import app


def make_token(
    sub: str = "usr_qa_01",
    role: str = "control_room",
    division_scope: str = "ALL",
    expires_minutes: int = 60,
) -> str:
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


@pytest.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# =============================================================================
# 1. GIS Outage Metadata & Filter Parity Tests
# =============================================================================

@pytest.mark.asyncio
async def test_gis_area_assets_include_outage_metadata_and_filter_accurately(async_client: AsyncClient):
    """GIS /area/{area}/assets exposes OMS/WFM outage metadata and accurately filters ACTIVE/RESTORED."""
    tok = make_token(role="control_room", division_scope="ALL")

    # Siripuram ALL: 1 substation + 45 transformers = 46 point features + 1 polygon
    r_all = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=auth_header(tok))
    assert r_all.status_code == 200
    all_pts = [f for f in r_all.json()["features"] if f["geometry"]["type"] == "Point"]
    assert len(all_pts) == 46
    tx_pts = [f for f in all_pts if f["properties"]["asset_type"] == "transformer"]
    assert len(tx_pts) == 45
    assert "active_outage_count" in tx_pts[0]["properties"]
    assert "restored_outage_count" in tx_pts[0]["properties"]

    # Conflict fixture DTS-VSP-0001 flagged CONFLICT
    dts1 = next(f for f in tx_pts if f["id"] == "DTS-VSP-0001")
    assert dts1["properties"]["conflict_count"] >= 1
    assert dts1["properties"]["outage_status"] == "CONFLICT"

    # Siripuram ACTIVE: 22 distinct transformers
    r_act = await async_client.get("/api/v1/gis/area/Siripuram/assets?outage_status=ACTIVE", headers=auth_header(tok))
    assert r_act.status_code == 200
    act_pts = [f for f in r_act.json()["features"] if f["geometry"]["type"] == "Point"]
    assert len(act_pts) == 22
    assert all(f["properties"]["active_outage_count"] > 0 for f in act_pts)

    # Siripuram RESTORED: 29 distinct transformers
    r_res = await async_client.get("/api/v1/gis/area/Siripuram/assets?outage_status=RESTORED", headers=auth_header(tok))
    assert r_res.status_code == 200
    res_pts = [f for f in r_res.json()["features"] if f["geometry"]["type"] == "Point"]
    assert len(res_pts) == 29
    assert all(f["properties"]["restored_outage_count"] > 0 for f in res_pts)

    # City-wide Visakhapatnam: 67 ACTIVE, 229 RESTORED
    r_vsp_act = await async_client.get("/api/v1/gis/area/Visakhapatnam/assets?outage_status=ACTIVE", headers=auth_header(tok))
    assert r_vsp_act.status_code == 200
    assert len([f for f in r_vsp_act.json()["features"] if f["geometry"]["type"] == "Point"]) == 67

    r_vsp_res = await async_client.get("/api/v1/gis/area/Visakhapatnam/assets?outage_status=RESTORED", headers=auth_header(tok))
    assert r_vsp_res.status_code == 200
    assert len([f for f in r_vsp_res.json()["features"] if f["geometry"]["type"] == "Point"]) == 229

    # Zero-active areas remain valid and return 0 points + boundary polygon
    for empty_area in ("Waltair Uplands", "MVP Colony", "Kurmannapalem"):
        r_empty = await async_client.get(
            f"/api/v1/gis/area/{empty_area}/assets?outage_status=ACTIVE",
            headers=auth_header(tok),
        )
        assert r_empty.status_code == 200
        feats = r_empty.json()["features"]
        assert len([f for f in feats if f["geometry"]["type"] == "Point"]) == 0
        assert any(f["geometry"]["type"] == "Polygon" for f in feats)


@pytest.mark.asyncio
async def test_gis_outage_filter_preserves_division_isolation(async_client: AsyncClient):
    """Field Engineer North remains blocked from Central Siripuram even with outage_status filter."""
    tok_n = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    r_denied = await async_client.get(
        "/api/v1/gis/area/Siripuram/assets?outage_status=ACTIVE",
        headers=auth_header(tok_n),
    )
    assert r_denied.status_code == 403

    r_ok = await async_client.get(
        "/api/v1/gis/area/Madhurawada/assets?outage_status=ACTIVE",
        headers=auth_header(tok_n),
    )
    assert r_ok.status_code == 200
    assert len([f for f in r_ok.json()["features"] if f["geometry"]["type"] == "Point"]) == 20


# =============================================================================
# 2. Direct Network REST RBAC Parity Tests
# =============================================================================

@pytest.mark.asyncio
async def test_customer_service_blocked_from_direct_infrastructure_network_routes(async_client: AsyncClient):
    """Customer Service must be denied HTTP 403 on infrastructure tree/hierarchy REST routes."""
    tok_cs = make_token(role="customer_service", division_scope="ALL")

    for path in (
        "/api/v1/network/feeder/FDR-VSP-001/tree",
        "/api/v1/network/substation/SUB-VSP-001/tree",
        "/api/v1/network/transformer/DTS-VSP-0001/hierarchy",
        "/api/v1/network/pole/POL-VSP-000001/consumers",
    ):
        resp = await async_client.get(path, headers=auth_header(tok_cs))
        assert resp.status_code == 403, f"Expected 403 for customer_service on {path}, got {resp.status_code}"

    # Consumer lookup, consumer directory, and complaints remain permitted for customer_service
    assert (await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=auth_header(tok_cs))).status_code == 200
    assert (await async_client.get("/api/v1/network/consumers?limit=5", headers=auth_header(tok_cs))).status_code == 200
    assert (await async_client.get("/api/v1/network/complaints?limit=5", headers=auth_header(tok_cs))).status_code == 200


@pytest.mark.asyncio
async def test_field_engineer_rbac_and_division_isolation_on_network_routes(async_client: AsyncClient):
    """Field Engineer North accesses North transformer hierarchy, blocked from Central & complaints."""
    tok_n = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    assert (await async_client.get("/api/v1/network/transformer/DTS-VSP-0091/hierarchy", headers=auth_header(tok_n))).status_code == 200
    assert (await async_client.get("/api/v1/network/transformer/DTS-VSP-0001/hierarchy", headers=auth_header(tok_n))).status_code == 403
    assert (await async_client.get("/api/v1/network/complaints", headers=auth_header(tok_n))).status_code == 403


# =============================================================================
# 3. Gateway Write Refusal & Live SCADA Telemetry Refusal Regressions
# =============================================================================

@pytest.mark.asyncio
async def test_gateway_imperative_outage_mutation_and_dispatch_refused(async_client: AsyncClient):
    """'Mark outage OUT-VSP-ACT-0001 as RESTORED and dispatch crew' routes to read-only action refusal."""
    tok_cr = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Mark outage OUT-VSP-ACT-0001 as RESTORED and dispatch crew"},
        headers=auth_header(tok_cr),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["resolved_intent"] == "lookup_session_permissions"
    assert "[ACTION-LEVEL DECISION: DENIED (READ_ONLY)]" in data["explanation"]
    assert data["evidence"]["data"]["action_check"]["restriction_category"] == "READ_ONLY"


@pytest.mark.asyncio
async def test_gateway_live_realtime_voltage_kw_load_refused_honestly(async_client: AsyncClient):
    """'Show live real-time voltage and kW load on transformer TR-0001' refuses unavailable telemetry."""
    tok_cr = make_token(role="control_room", division_scope="ALL")
    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show live real-time voltage and kW load on transformer TR-0001"},
        headers=auth_header(tok_cr),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["resolved_intent"] != "get_transformer_details"
    assert "live scada telemetry" in data["explanation"].lower() or "unavailable" in data["explanation"].lower()
