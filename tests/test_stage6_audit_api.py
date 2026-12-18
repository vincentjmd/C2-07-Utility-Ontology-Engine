"""Test Suite for Stage 6 Governance & Audit Trail API."""

from datetime import datetime, timezone, timedelta
import uuid
import pytest
import jwt
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.database import async_session_factory
from backend.app.main import app
from backend.app.repositories.audit_repository import AuditRepository


def make_token(
    sub: str = "usr_stage6_test",
    role: str = "auditor",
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


@pytest.fixture
async def db_session():
    async with async_session_factory() as session:
        yield session


@pytest.mark.asyncio
async def test_audit_api_unauthenticated_rejected(async_client: AsyncClient):
    """Audit logs API strictly requires Bearer authentication."""
    res = await async_client.get("/api/v1/audit/logs")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_audit_api_unauthorized_role_rejected(async_client: AsyncClient):
    """Unauthorized roles (customer_service, field_engineer) receive HTTP 403."""
    for role in ["customer_service", "field_engineer", "billing_agent"]:
        token = make_token(role=role, division_scope="ALL")
        res = await async_client.get("/api/v1/audit/logs", headers=auth_header(token))
        assert res.status_code == 403
        assert "Access denied" in res.json()["detail"]


@pytest.mark.asyncio
async def test_audit_api_authorized_roles_permitted(async_client: AsyncClient):
    """Authorized roles (auditor, control_room) can access audit logs."""
    for role in ["auditor", "control_room"]:
        token = make_token(role=role, division_scope="ALL")
        res = await async_client.get("/api/v1/audit/logs?limit=5", headers=auth_header(token))
        assert res.status_code == 200
        data = res.json()
        assert "total" in data
        assert "items" in data
        assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_audit_api_parent_child_correlation(async_client: AsyncClient, db_session: AsyncSession):
    """Retrieve single audit record with correlated child traces."""
    # Insert known parent and child trace
    req_id = uuid.uuid4()
    audit_repo = AuditRepository(db_session)
    await audit_repo.log_gateway_query(
        request_id=req_id,
        user_id="usr_audit_test",
        user_role="auditor",
        division_scope="VISAKHAPATNAM-CENTRAL",
        raw_user_query="Audit trace integration test query",
        resolved_intent="get_consumer_outage_status",
        overall_policy_decision="PERMIT",
        overall_status="SUCCESS",
        total_execution_time_ms=45,
    )
    await audit_repo.log_tool_trace(
        request_id=req_id,
        step_index=1,
        tool_name="get_consumer_outage_status",
        tool_parameters={"customer_id": "CONS-VSP-0000001"},
        tool_policy_decision="PERMIT",
        execution_status="SUCCESS",
        records_returned_count=5,
        source_record_ids=["CONS-VSP-0000001", "DTS-VSP-0001"],
        execution_time_ms=30,
    )

    token = make_token(role="auditor", division_scope="ALL")
    res = await async_client.get(f"/api/v1/audit/logs/{req_id}", headers=auth_header(token))
    assert res.status_code == 200
    data = res.json()
    assert data["parent"]["request_id"] == str(req_id)
    assert data["parent"]["overall_status"] == "SUCCESS"
    assert len(data["traces"]) == 1
    assert data["traces"][0]["tool_name"] == "get_consumer_outage_status"
    assert "CONS-VSP-0000001" in data["traces"][0]["source_record_ids"]


@pytest.mark.asyncio
async def test_audit_api_cross_division_isolation(async_client: AsyncClient, db_session: AsyncSession):
    """Regional auditor cannot view audit records from outside their division scope."""
    req_id = uuid.uuid4()
    audit_repo = AuditRepository(db_session)
    await audit_repo.log_gateway_query(
        request_id=req_id,
        user_id="usr_north",
        user_role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        raw_user_query="North division query",
        overall_policy_decision="PERMIT",
        overall_status="SUCCESS",
        total_execution_time_ms=20,
    )

    # South auditor attempts to view North record
    token_south = make_token(role="auditor", division_scope="VISAKHAPATNAM-SOUTH")
    res = await async_client.get(f"/api/v1/audit/logs/{req_id}", headers=auth_header(token_south))
    assert res.status_code == 403
    assert "outside caller authorized scope" in res.json()["detail"]
