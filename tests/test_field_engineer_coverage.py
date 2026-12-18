"""Tests for Field Engineer assigned consumer coverage endpoint and non-contiguous range summarization."""

from datetime import datetime, timedelta, timezone
import json
import jwt
import psycopg2
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from backend.app.config import settings
from backend.app.database import get_async_session
from backend.app.main import app
from backend.app.routers.dashboard import _summarize_consumer_id_ranges


def _make_token(sub: str, role: str, division_scope: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "iss": "c2-07-utility-ontology-engine",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=60)).timestamp()),
            "role": role,
            "division_scope": division_scope,
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def _auth(role: str, div: str, sub: str = "usr_fe_cov_test") -> dict:
    return {"Authorization": f"Bearer {_make_token(sub, role, div)}"}


@pytest_asyncio.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def test_summarize_consumer_id_ranges_handles_contiguous_gaps_empty_and_nonuniform():
    """Contiguous spans collapse accurately; gaps produce multiple spans without inventing continuity."""
    ranges, extra, is_contig, has_range, desc = _summarize_consumer_id_ranges(
        ["CONS-VSP-0003601", "CONS-VSP-0003602", "CONS-VSP-0003603"]
    )
    assert is_contig is True
    assert has_range is True
    assert extra == 0
    assert len(ranges) == 1
    assert (ranges[0].start_id, ranges[0].end_id, ranges[0].count) == ("CONS-VSP-0003601", "CONS-VSP-0003603", 3)
    assert "contiguous" in desc.lower()

    # Non-contiguous gap: 3601-3602 and 3610-3611
    ranges_gap, extra_gap, contig_gap, has_gap, desc_gap = _summarize_consumer_id_ranges(
        ["CONS-VSP-0003601", "CONS-VSP-0003602", "CONS-VSP-0003610", "CONS-VSP-0003611"]
    )
    assert contig_gap is False
    assert has_gap is True
    assert extra_gap == 0
    assert len(ranges_gap) == 2
    assert (ranges_gap[0].start_id, ranges_gap[0].end_id, ranges_gap[0].count) == ("CONS-VSP-0003601", "CONS-VSP-0003602", 2)
    assert (ranges_gap[1].start_id, ranges_gap[1].end_id, ranges_gap[1].count) == ("CONS-VSP-0003610", "CONS-VSP-0003611", 2)
    assert "non-contiguous" in desc_gap.lower()

    # Non-uniform IDs do not invent sequential numeric ranges
    r_nu, _, contig_nu, has_nu, desc_nu = _summarize_consumer_id_ranges(["LEGACY-ACC-A", "CONS-VSP-0000001"])
    assert r_nu == []
    assert contig_nu is False
    assert has_nu is False
    assert "2 consumer" in desc_nu.lower()

    # Empty coverage
    r_empty, _, _, has_empty, _ = _summarize_consumer_id_ranges([])
    assert r_empty == []
    assert has_empty is False


class _ScalarResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


class _FakeDivisionSession:
    """Offline AsyncSession double verifying parameterized division SQL isolation without a live DB."""

    def __init__(self):
        self.calls = []

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        div = (params or {}).get("div")
        self.calls.append((sql, dict(params or {})))
        if "network_gis.area_boundary" in sql:
            if div == "VISAKHAPATNAM-NORTH":
                return _ScalarResult(["Madhurawada", "MVP Colony"])
            if div == "VISAKHAPATNAM-SOUTH":
                return _ScalarResult(["Gajuwaka", "Kurmannapalem"])
            return _ScalarResult([])
        if "cis.consumer" in sql:
            if div == "VISAKHAPATNAM-NORTH":
                return _ScalarResult(["CONS-VSP-0003601", "CONS-VSP-0003602", "CONS-VSP-0003603"])
            if div == "VISAKHAPATNAM-SOUTH":
                return _ScalarResult(["CONS-VSP-0007201", "CONS-VSP-0007202", "CONS-VSP-0007210"])
            return _ScalarResult([])
        return _ScalarResult([])


@pytest.mark.asyncio
async def test_assigned_coverage_endpoint_isolation_and_rbac_mocked_db(async_client: AsyncClient):
    """Endpoint enforces JWT auth, rejects non-FE roles, ignores ?division=, and exposes zero PII."""
    fake_db = _FakeDivisionSession()

    async def _override_session():
        yield fake_db

    app.dependency_overrides[get_async_session] = _override_session
    try:
        # 1. Unauthenticated -> 401
        r_unauth = await async_client.get("/api/v1/dashboard/assigned-coverage")
        assert r_unauth.status_code == 401

        # 2. Non-Field-Engineer roles and non-single-division FE -> 403
        for blocked_role, blocked_div in [
            ("customer_service", "ALL"),
            ("control_room", "ALL"),
            ("auditor", "ALL"),
            ("field_engineer", "ALL"),
        ]:
            r_denied = await async_client.get(
                "/api/v1/dashboard/assigned-coverage",
                headers=_auth(blocked_role, blocked_div),
            )
            assert r_denied.status_code == 403
        assert fake_db.calls == []

        # 3. North FE with untrusted ?division=VISAKHAPATNAM-SOUTH still queries only NORTH
        r_north = await async_client.get(
            "/api/v1/dashboard/assigned-coverage?division=VISAKHAPATNAM-SOUTH",
            headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH"),
        )
        assert r_north.status_code == 200
        nb = r_north.json()
        assert nb["division_id"] == "VISAKHAPATNAM-NORTH"
        assert nb["accessible_consumers_count"] == 3
        assert nb["localities"] == ["Madhurawada", "MVP Colony"]
        assert nb["is_contiguous"] is True
        assert nb["consumer_id_ranges"] == [
            {"start_id": "CONS-VSP-0003601", "end_id": "CONS-VSP-0003603", "count": 3}
        ]
        assert all(p.get("div") == "VISAKHAPATNAM-NORTH" for _, p in fake_db.calls)

        # 4. South FE gets non-contiguous South ranges without invented continuity, zero PII
        fake_db.calls.clear()
        r_south = await async_client.get(
            "/api/v1/dashboard/assigned-coverage",
            headers=_auth("field_engineer", "VISAKHAPATNAM-SOUTH"),
        )
        assert r_south.status_code == 200
        sb = r_south.json()
        assert sb["division_id"] == "VISAKHAPATNAM-SOUTH"
        assert sb["accessible_consumers_count"] == 3
        assert sb["is_contiguous"] is False
        assert sb["consumer_id_ranges"] == [
            {"start_id": "CONS-VSP-0007201", "end_id": "CONS-VSP-0007202", "count": 2},
            {"start_id": "CONS-VSP-0007210", "end_id": "CONS-VSP-0007210", "count": 1},
        ]
        assert all(p.get("div") == "VISAKHAPATNAM-SOUTH" for _, p in fake_db.calls)
        sb_json = json.dumps(sb).lower()
        for pii in ("customer_name", "billing_address", "contact_phone", "meter_number", "+91-"):
            assert pii not in sb_json
    finally:
        app.dependency_overrides.pop(get_async_session, None)


@pytest.mark.asyncio
async def test_assigned_coverage_enforces_roles_division_and_matches_db(async_client: AsyncClient):
    """North/South FE get exact DB division counts/ranges with zero PII; other roles and cross-division fail closed."""
    # Unauthenticated rejected
    r_unauth = await async_client.get("/api/v1/dashboard/assigned-coverage")
    assert r_unauth.status_code == 401

    # Non-Field-Engineer roles strictly denied (403)
    for blocked_role, blocked_div in [
        ("customer_service", "ALL"),
        ("control_room", "ALL"),
        ("auditor", "ALL"),
        ("field_engineer", "ALL"),
    ]:
        r_denied = await async_client.get(
            "/api/v1/dashboard/assigned-coverage",
            headers=_auth(blocked_role, blocked_div),
        )
        assert r_denied.status_code == 403

    # Query authoritative DB directly to compare North & South actual records
    db_url = settings.ADMIN_DATABASE_URL.replace("postgresql+psycopg2://", "postgresql://")
    with psycopg2.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT customer_id FROM cis.consumer WHERE division_id = 'VISAKHAPATNAM-NORTH' ORDER BY customer_id ASC;")
            north_ids = [r[0] for r in cur.fetchall()]
            cur.execute("SELECT customer_id FROM cis.consumer WHERE division_id = 'VISAKHAPATNAM-SOUTH' ORDER BY customer_id ASC;")
            south_ids = [r[0] for r in cur.fetchall()]

    # 1. North FE (even if untrusted ?division=VISAKHAPATNAM-SOUTH is supplied, server ignores it)
    r_north = await async_client.get(
        "/api/v1/dashboard/assigned-coverage?division=VISAKHAPATNAM-SOUTH",
        headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH"),
    )
    assert r_north.status_code == 200
    north_body = r_north.json()
    assert north_body["division_id"] == "VISAKHAPATNAM-NORTH"
    assert north_body["division_label"] == "Visakhapatnam North"
    assert north_body["accessible_consumers_count"] == len(north_ids)
    assert set(north_body["localities"]) >= {"Madhurawada", "MVP Colony"}
    assert sum(rng["count"] for rng in north_body["consumer_id_ranges"]) <= len(north_ids)
    if north_ids:
        assert north_body["consumer_id_ranges"][0]["start_id"] == north_ids[0]
        assert north_body["consumer_id_ranges"][-1]["end_id"] == north_ids[-1]

    # Zero PII check
    north_json = json.dumps(north_body).lower()
    for pii_field in ("customer_name", "billing_address", "contact_phone", "meter_number", "+91-"):
        assert pii_field not in north_json

    # 2. South FE
    r_south = await async_client.get(
        "/api/v1/dashboard/assigned-coverage",
        headers=_auth("field_engineer", "VISAKHAPATNAM-SOUTH"),
    )
    assert r_south.status_code == 200
    south_body = r_south.json()
    assert south_body["division_id"] == "VISAKHAPATNAM-SOUTH"
    assert south_body["division_label"] == "Visakhapatnam South"
    assert south_body["accessible_consumers_count"] == len(south_ids)
    assert set(south_body["localities"]) >= {"Gajuwaka", "Kurmannapalem"}
    if south_ids:
        assert south_body["consumer_id_ranges"][0]["start_id"] == south_ids[0]
        assert south_body["consumer_id_ranges"][-1]["end_id"] == south_ids[-1]

    # 3. Cross-division topology lookup remains denied while in-division lookup works
    if north_ids and south_ids:
        r_ok_topo = await async_client.get(
            f"/api/v1/network/consumer/{north_ids[0]}/hierarchy",
            headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH"),
        )
        assert r_ok_topo.status_code == 200

        r_cross = await async_client.get(
            f"/api/v1/network/consumer/{south_ids[0]}/hierarchy",
            headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH"),
        )
        assert r_cross.status_code == 403
