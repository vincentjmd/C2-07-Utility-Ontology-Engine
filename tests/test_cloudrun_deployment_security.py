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


VALID_PROD_RUNTIME_DB = "postgresql+asyncpg://gateway_app_role:StrongCloudSqlPass_2026!@/utility_ontology_expanded?host=/cloudsql/project:region:instance"
VALID_PROD_ADMIN_DB = "postgresql+psycopg2://utility_admin_role:StrongAdminPass_2026!@/utility_ontology_expanded?host=/cloudsql/project:region:instance"


def test_production_settings_validates_reviewer_access_code_and_enables_rate_limit():
    """Production mode auto-enables rate limiting and rejects weak DEMO_ACCESS_CODE placeholders."""
    prod_cfg = Settings(
        _env_file=None,
        APP_ENV="production",
        DATABASE_URL=VALID_PROD_RUNTIME_DB,
        ADMIN_DATABASE_URL=VALID_PROD_ADMIN_DB,
        # Intentional test-only synthetic signing key & gate values (never used in production)
        JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
        DEMO_ACCESS_CODE="C207-Eval-2026-StrongGate!",
    )
    assert prod_cfg.ENABLE_DEMO_AUTH is False
    assert prod_cfg.RATE_LIMIT_ENABLED is True
    assert prod_cfg.PORT == 8000

    with pytest.raises(ValueError, match="DEMO_ACCESS_CODE"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            DATABASE_URL=VALID_PROD_RUNTIME_DB,
            ADMIN_DATABASE_URL=VALID_PROD_ADMIN_DB,
            JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
            DEMO_ACCESS_CODE="short",
        )


def test_production_settings_rejects_dev_database_credentials_and_placeholders():
    """Production mode rejects gateway_secret_pass, admin_secret_pass, weak passwords, and placeholders."""
    bad_runtime_urls = [
        "postgresql+asyncpg://gateway_app_role:gateway_secret_pass@127.0.0.1:5432/utility_ontology_db",
        "postgresql+asyncpg://gateway_app_role:<LOCAL_DATABASE_PASSWORD>@127.0.0.1:5432/utility_ontology_db",
        "postgresql+asyncpg://postgres:postgres@db:5432/utility_ontology_expanded",
        "postgresql+asyncpg://gateway_app_role:REPLACE_WITH_PASSWORD@10.0.0.5:5432/utility_ontology_expanded",
    ]
    for bad_url in bad_runtime_urls:
        with pytest.raises(ValueError, match="DATABASE_URL"):
            Settings(
                _env_file=None,
                APP_ENV="production",
                DATABASE_URL=bad_url,
                ADMIN_DATABASE_URL=VALID_PROD_ADMIN_DB,
                JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
            )

    bad_admin_urls = [
        "postgresql+psycopg2://utility_admin_role:admin_secret_pass@127.0.0.1:5432/utility_ontology_db",
        "postgresql+psycopg2://utility_admin_role:<LOCAL_ADMIN_PASSWORD>@127.0.0.1:5432/utility_ontology_db",
    ]
    for bad_admin in bad_admin_urls:
        with pytest.raises(ValueError, match="ADMIN_DATABASE_URL"):
            Settings(
                _env_file=None,
                APP_ENV="production",
                DATABASE_URL=VALID_PROD_RUNTIME_DB,
                ADMIN_DATABASE_URL=bad_admin,
                JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
            )


def test_production_accepts_managed_tcp_and_dev_mode_allows_local_defaults(monkeypatch):
    """Production accepts Cloud SQL/managed TCP URLs; development keeps offline defaults usable."""
    tcp_cfg = Settings(
        _env_file=None,
        APP_ENV="production",
        DATABASE_URL="postgresql+asyncpg://gateway_app_role:ManagedRuntimePass_987!@10.24.1.8:5432/utility_ontology_expanded",
        ADMIN_DATABASE_URL="postgresql+psycopg2://utility_admin_role:ManagedAdminPass_987!@10.24.1.8:5432/utility_ontology_expanded",
        JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
    )
    assert tcp_cfg.ENABLE_DEMO_AUTH is False

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ADMIN_DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    dev_cfg = Settings(_env_file=None, APP_ENV="development")
    assert dev_cfg.ENABLE_DEMO_AUTH is True
    assert "gateway_app_role" in dev_cfg.DATABASE_URL


def test_production_runtime_startup_succeeds_without_admin_database_url(monkeypatch):
    """Cloud Run / production runtime must boot with only least-privilege DATABASE_URL."""
    import backend.app.database as db_mod

    monkeypatch.delenv("ADMIN_DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", VALID_PROD_RUNTIME_DB)
    monkeypatch.setenv("JWT_SECRET_KEY", "c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654")

    prod_cfg = Settings(_env_file=None)
    assert prod_cfg.ADMIN_DATABASE_URL == ""
    assert prod_cfg.DATABASE_URL == VALID_PROD_RUNTIME_DB
    assert prod_cfg.ENABLE_DEMO_AUTH is False

    empty_explicit_cfg = Settings(
        _env_file=None,
        APP_ENV="production",
        DATABASE_URL=VALID_PROD_RUNTIME_DB,
        ADMIN_DATABASE_URL="",
        JWT_SECRET_KEY="c207_prod_signing_key_9f8e7d6c5b4a3210fedcba987654",
    )
    assert empty_explicit_cfg.ADMIN_DATABASE_URL == ""

    engine, factory = db_mod.create_admin_engine_and_factory(prod_cfg.ADMIN_DATABASE_URL)
    assert engine is None
    assert factory is None

    monkeypatch.setattr(db_mod, "sync_admin_session_factory", None)
    monkeypatch.setattr(db_mod.settings, "ADMIN_DATABASE_URL", "")
    with pytest.raises(RuntimeError, match="ADMIN_DATABASE_URL is required"):
        db_mod.get_sync_admin_session()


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
