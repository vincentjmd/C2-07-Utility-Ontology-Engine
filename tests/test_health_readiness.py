"""Readiness endpoint tests: application health must include database availability."""

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from backend.app.database import get_async_session
from backend.app.main import app, health_check


class HealthySession:
    async def execute(self, statement):
        assert str(statement).strip() == "SELECT 1"


class UnavailableSession:
    async def execute(self, statement):
        raise RuntimeError("private database connection details")


@pytest.fixture(autouse=True)
def restore_dependency_overrides():
    """Preserve and restore any pre-existing dependency overrides after each test."""
    original_overrides = dict(app.dependency_overrides)
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


@pytest.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_health_reports_database_connected_when_readiness_query_succeeds():
    result = await health_check(HealthySession())

    assert result["status"] == "healthy"
    assert result["service"] == "utility-ontology-engine"
    assert result["database"] == "connected"


@pytest.mark.asyncio
async def test_health_returns_503_without_leaking_database_error_details():
    with pytest.raises(HTTPException) as exc_info:
        await health_check(UnavailableSession())

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "Database is unavailable; service is not ready."
    assert "private database connection details" not in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_http_health_endpoint_healthy_via_dependency_override(async_client: AsyncClient):
    """Verify HTTP 200 through the FastAPI application stack using dependency injection."""
    async def override_session():
        yield HealthySession()

    app.dependency_overrides[get_async_session] = override_session
    try:
        resp = await async_client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert data["service"] == "utility-ontology-engine"
        assert data["database"] == "connected"
    finally:
        app.dependency_overrides.pop(get_async_session, None)


@pytest.mark.asyncio
async def test_http_health_endpoint_503_via_dependency_override(async_client: AsyncClient):
    """Verify HTTP 503 through FastAPI without leaking internal database error details."""
    async def override_session():
        yield UnavailableSession()

    app.dependency_overrides[get_async_session] = override_session
    try:
        resp = await async_client.get("/health")
        assert resp.status_code == 503
        data = resp.json()
        assert data["detail"] == "Database is unavailable; service is not ready."
        assert "private database connection details" not in resp.text
    finally:
        app.dependency_overrides.pop(get_async_session, None)


@pytest.mark.asyncio
async def test_http_health_endpoint_live_staging_database(async_client: AsyncClient):
    """Verify HTTP 200 against actual staging PostgreSQL database through default dependency."""
    resp = await async_client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["service"] == "utility-ontology-engine"
    assert data["database"] == "connected"


@pytest.mark.asyncio
async def test_dependency_overrides_restoration_preserves_preexisting_state(async_client: AsyncClient):
    """Demonstrate that pre-existing dependency overrides are preserved across tests."""
    class PreExistingDependency:
        pass

    # Register a pre-existing override
    app.dependency_overrides[PreExistingDependency] = lambda: "pre_existing_value"

    # Execute health check with temporary override
    async def temp_healthy_session():
        yield HealthySession()

    app.dependency_overrides[get_async_session] = temp_healthy_session
    try:
        resp = await async_client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["database"] == "connected"
    finally:
        app.dependency_overrides.pop(get_async_session, None)

    # Verify the pre-existing override was NOT destroyed by clear()
    assert PreExistingDependency in app.dependency_overrides
    assert app.dependency_overrides[PreExistingDependency]() == "pre_existing_value"

    # Clean up marker
    app.dependency_overrides.pop(PreExistingDependency, None)
