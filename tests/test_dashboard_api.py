"""Tests for Authoritative Dashboard Metrics and Provenance Sources APIs."""

import pytest
from httpx import AsyncClient, ASGITransport
from backend.app.main import app
import jwt
from backend.app.config import settings


def make_token(role: str = "control_room", division_scope: str = "ALL", user_id: str = "test-usr-01") -> str:
    payload = {
        "sub": user_id,
        "role": role,
        "division_scope": division_scope,
        "iat": 1700000000,
        "exp": 1900000000,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.asyncio
async def test_dashboard_metrics_unauthenticated_rejected():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics")
        assert resp.status_code in (401, 403)


@pytest.mark.asyncio
async def test_dashboard_metrics_control_room_circle_wide():
    token = make_token(role="control_room", division_scope="ALL")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token))
        assert resp.status_code == 200
        data = resp.json()

        # Check structure
        assert data["division_scope"] == "ALL"
        inv = data["grid_inventory"]
        assert inv["substations_count"] >= 4
        assert inv["feeders_count"] >= 16
        assert inv["transformers_count"] >= 160
        assert inv["poles_count"] >= 2401
        assert inv["consumers_count"] == 12001

        ops = data["operational_status"]
        assert ops["total_outages"] >= 160
        assert ops["total_work_orders"] >= 160
        assert ops["total_complaints"] >= 300

        # Check reliability indices disclosure
        rel = data["reliability_indices"]
        assert rel["is_synthetic_demonstration"] is True
        assert "synthetic test database" in rel["demonstration_disclosure"].lower()
        assert rel["saifi"] >= 0.0
        assert rel["saidi"] >= 0.0
        assert rel["caidi"] >= 0.0

        # Check provenance disclosure
        prov = data["provenance"]
        assert prov["data_origin"] == "SYNTHETIC_TEST_GRID"
        assert prov["is_live_telemetry"] is False
        assert prov["database_connected"] is True


@pytest.mark.asyncio
async def test_dashboard_metrics_field_engineer_division_isolated():
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token))
        assert resp.status_code == 200
        data = resp.json()

        assert data["division_scope"] == "VISAKHAPATNAM-NORTH"
        inv = data["grid_inventory"]
        # Division isolated: only 1 substation in North
        assert inv["substations_count"] == 1
        assert inv["consumers_count"] < 12001


@pytest.mark.asyncio
async def test_dashboard_metrics_customer_service_permitted():
    token = make_token(role="customer_service", division_scope="ALL")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token))
        assert resp.status_code == 200


@pytest.mark.asyncio
async def test_provenance_sources_unauthenticated_rejected():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/provenance/sources")
        assert resp.status_code in (401, 403)


@pytest.mark.asyncio
async def test_provenance_sources_healthy_and_truthful_disclosure():
    token = make_token(role="auditor", division_scope="ALL")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/provenance/sources", headers=auth_header(token))
        assert resp.status_code == 200
        data = resp.json()

        assert data["overall_status"] == "HEALTHY"
        assert data["database_connected"] is True
        assert "logical postgresql schemas" in data["system_architecture_disclosure"].lower()

        schemas = {s["schema_name"]: s for s in data["schemas"]}
        assert "network_gis" in schemas
        assert "cis" in schemas
        assert "oms" in schemas
        assert "wfm" in schemas
        assert "audit" in schemas

        # Operational schemas report positive record counts, audit starts at >= 0
        for sname, sinfo in schemas.items():
            assert sinfo["status"] == "ONLINE"
            if sname != "audit":
                assert sinfo["total_records"] > 0
            else:
                assert sinfo["total_records"] >= 0


@pytest.mark.asyncio
async def test_dashboard_metrics_auditor_permitted():
    token = make_token(role="auditor", division_scope="ALL")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["division_scope"] == "ALL"


@pytest.mark.asyncio
async def test_dashboard_metrics_unsupported_role_rejected():
    token = make_token(role="unauthorized_admin", division_scope="ALL")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token))
        assert resp.status_code == 403
        assert "not authorized" in resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_dashboard_metrics_headers_cannot_override_jwt_claims():
    # Token is field_engineer for VISAKHAPATNAM-NORTH
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    spoofed_headers = {
        **auth_header(token),
        "X-User-Role": "control_room",
        "X-Division-Scope": "ALL",
        "Role": "control_room",
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=spoofed_headers)
        assert resp.status_code == 200
        data = resp.json()
        # JWT claims must remain authoritative
        assert data["division_scope"] == "VISAKHAPATNAM-NORTH"
        assert data["grid_inventory"]["substations_count"] == 1


@pytest.mark.asyncio
async def test_dashboard_metrics_zero_pii_leakage():
    token = make_token(role="customer_service", division_scope="ALL")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token))
        assert resp.status_code == 200
        raw_text = resp.text.lower()
        # Ensure zero raw customer identity fields leak into aggregated metrics
        forbidden_pii_indicators = [
            "customer_name",
            "billing_address",
            "contact_phone_mask",
            "meter_number",
            "phone_number",
            "aadhaar",
        ]
        for pii in forbidden_pii_indicators:
            assert f'"{pii}"' not in raw_text


@pytest.mark.asyncio
async def test_dashboard_metrics_exact_division_quotas():
    # Test Central Division
    token_central = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-CENTRAL")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token_central))
        assert resp.status_code == 200
        data = resp.json()
        inv = data["grid_inventory"]
        assert inv["substations_count"] == 1
        if inv["feeders_count"] == 6:
            # Expanded Option A database
            assert inv["transformers_count"] == 90
            assert inv["poles_count"] == 4001
            assert inv["consumers_count"] == 3601
        else:
            # Staging baseline database
            assert inv["feeders_count"] == 4
            assert inv["transformers_count"] == 40
            assert inv["poles_count"] == 601
            assert inv["consumers_count"] == 3001

    # Test South Division
    token_south = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-SOUTH")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token_south))
        assert resp.status_code == 200
        data = resp.json()
        inv = data["grid_inventory"]
        assert inv["substations_count"] == 2
        assert inv["feeders_count"] == 8
        if inv["transformers_count"] == 120:
            # Expanded Option A database
            assert inv["poles_count"] == 5500
            assert inv["consumers_count"] == 4800
        else:
            # Staging baseline database
            assert inv["transformers_count"] == 80
            assert inv["poles_count"] == 1200
            assert inv["consumers_count"] == 6000


@pytest.mark.asyncio
async def test_dashboard_ieee_1366_metrics_mathematical_reconciliation():
    """Verify IEEE Std 1366 reliability indices reconcile mathematically: CAIDI == SAIDI / SAIFI."""
    scopes = ["ALL", "VISAKHAPATNAM-NORTH", "VISAKHAPATNAM-SOUTH", "VISAKHAPATNAM-CENTRAL"]
    for scope in scopes:
        token = make_token(role="control_room" if scope == "ALL" else "field_engineer", division_scope=scope)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/v1/dashboard/metrics", headers=auth_header(token))
            assert resp.status_code == 200
            data = resp.json()
            rel = data["reliability_indices"]

            saifi = rel["saifi"]
            saidi = rel["saidi"]
            caidi = rel["caidi"]

            assert saifi > 0.0, f"SAIFI must be positive for scope {scope}"
            assert saidi > 0.0, f"SAIDI must be positive for scope {scope}"
            assert caidi > 0.0, f"CAIDI must be positive for scope {scope}"

            # Mathematical relationship: CAIDI = SAIDI / SAIFI within rounding precision
            computed_caidi = round(saidi / saifi, 2)
            difference = abs(caidi - computed_caidi)
            assert difference <= 0.25, (
                f"Scope {scope}: CAIDI ({caidi}) must reconcile with SAIDI / SAIFI "
                f"({saidi} / {saifi} = {computed_caidi}). Diff: {difference}"
            )
            assert "CAIDI = SAIDI / SAIFI" in rel["demonstration_disclosure"]

