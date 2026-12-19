"""Tests for Cloud Run production security: reviewer access gate, rate limiting, and SPA/PORT safety."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from backend.app.config import Settings, settings
from backend.app.core.rate_limit import rate_limiter
from backend.app.main import app


@pytest_asyncio.fixture
async def async_client():
    """Yields an HTTP client connected to the FastAPI app."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def test_production_settings_validates_reviewer_access_code_and_enables_rate_limit():
    """Production mode auto-enables rate limiting and rejects weak DEMO_ACCESS_CODE placeholders."""
    prod_cfg = Settings(
        APP_ENV="production",
        # Intentional test-only synthetic signing key & gate values (never used in production)
        JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
        DEMO_ACCESS_CODE="C207-Eval-2026-StrongGate!",
    )
    assert prod_cfg.ENABLE_DEMO_AUTH is False
    assert prod_cfg.RATE_LIMIT_ENABLED is True
    assert prod_cfg.PORT == 8000

    with pytest.raises(ValueError, match="DEMO_ACCESS_CODE"):
        Settings(
            APP_ENV="production",
            JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
            DEMO_ACCESS_CODE="short",
        )


def test_settings_accepts_cloud_run_port_8080(monkeypatch):
    monkeypatch.setenv("PORT", "8080")
    cfg = Settings()
    assert cfg.PORT == 8080


@pytest.mark.asyncio
async def test_reviewer_session_gate_and_profile_switching_in_production(async_client, monkeypatch):
    """In production: /demo-session stays 404, /reviewer-session enforces DEMO_ACCESS_CODE & supports JWT persona switch."""
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "ENABLE_DEMO_AUTH", False)
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654")

    # 1. Without DEMO_ACCESS_CODE, both /session-mode and /reviewer-session remain locked
    monkeypatch.setattr(settings, "DEMO_ACCESS_CODE", "")
    r_mode_off = await async_client.get("/api/v1/auth/session-mode")
    assert r_mode_off.status_code == 200
    assert r_mode_off.json()["requires_access_code"] is False
    assert r_mode_off.json()["reviewer_gate_enabled"] is False

    r_rev_off = await async_client.post(
        "/api/v1/auth/reviewer-session",
        json={"profile_id": "control_room_operator", "access_code": "anything-at-all"},
    )
    assert r_rev_off.status_code == 404

    # 2. With strong DEMO_ACCESS_CODE configured in production:
    gate_code = "TechBharat-C207-Review-2026!"
    monkeypatch.setattr(settings, "DEMO_ACCESS_CODE", gate_code)

    r_mode_on = await async_client.get("/api/v1/auth/session-mode")
    assert r_mode_on.status_code == 200
    assert r_mode_on.json() == {
        "app_env": "production",
        "demo_auth_enabled": False,
        "reviewer_gate_enabled": True,
        "requires_access_code": True,
    }

    # Legacy un-gated /demo-session remains unconditionally 404
    r_legacy = await async_client.post(
        "/api/v1/auth/demo-session",
        json={"profile_id": "control_room_operator"},
    )
    assert r_legacy.status_code == 404

    # Missing or wrong access code is rejected with 401
    r_bad = await async_client.post(
        "/api/v1/auth/reviewer-session",
        json={"profile_id": "control_room_operator", "access_code": "wrong-passcode"},
    )
    assert r_bad.status_code == 401

    # Valid access code issues signed JWT
    r_ok = await async_client.post(
        "/api/v1/auth/reviewer-session",
        json={"profile_id": "control_room_operator", "access_code": gate_code},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["profile"]["role"] == "control_room"
    token = body["access_token"]

    # Active authenticated reviewer can switch persona without re-entering access_code
    r_switch = await async_client.post(
        "/api/v1/auth/reviewer-session",
        json={"profile_id": "field_engineer_north"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_switch.status_code == 200
    assert r_switch.json()["profile"]["role"] == "field_engineer"
    assert r_switch.json()["profile"]["division_scope"] == "VISAKHAPATNAM-NORTH"


@pytest.mark.asyncio
async def test_rate_limit_middleware_protects_auth_and_exempts_health(async_client, monkeypatch):
    """Rate limiter throttles excessive auth attempts per X-Forwarded-For while sparing /health."""
    rate_limiter.clear()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_PER_MINUTE", 2)
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "DEMO_ACCESS_CODE", "TechBharat-C207-Review-2026!")

    try:
        headers_ip1 = {"X-Forwarded-For": "203.0.113.10"}
        r1 = await async_client.post("/api/v1/auth/reviewer-session", json={"profile_id": "control_room_operator", "access_code": "bad"}, headers=headers_ip1)
        r2 = await async_client.post("/api/v1/auth/reviewer-session", json={"profile_id": "control_room_operator", "access_code": "bad"}, headers=headers_ip1)
        r3 = await async_client.post("/api/v1/auth/reviewer-session", json={"profile_id": "control_room_operator", "access_code": "bad"}, headers=headers_ip1)

        assert r1.status_code == 401
        assert r2.status_code == 401
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers

        # Different client IP still permitted
        r_other = await async_client.post(
            "/api/v1/auth/reviewer-session",
            json={"profile_id": "control_room_operator", "access_code": "bad"},
            headers={"X-Forwarded-For": "203.0.113.99"},
        )
        assert r_other.status_code == 401

        # /health stays exempt even after throttling
        for _ in range(5):
            rh = await async_client.get("/health", headers=headers_ip1)
            assert rh.status_code == 200
    finally:
        rate_limiter.clear()


@pytest.mark.asyncio
async def test_single_container_spa_and_api_404_separation(async_client):
    """Built frontend/dist is served at / and /app/* while /api/* unknown routes still return JSON 404."""
    r_root = await async_client.get("/")
    assert r_root.status_code == 200
    assert "text/html" in r_root.headers.get("content-type", "")

    r_spa = await async_client.get("/app/control-room")
    assert r_spa.status_code == 200
    assert "text/html" in r_spa.headers.get("content-type", "")

    r_api_404 = await async_client.get("/api/v1/nonexistent-endpoint")
    assert r_api_404.status_code == 404
    assert r_api_404.json()["detail"] == "Not Found"
