"""Regression tests for Alembic 002_role_permissions hardening."""

import importlib.util
import os
import re
from pathlib import Path
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import DBAPIError

from backend.app.config import settings

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_002_PATH = REPO_ROOT / "backend" / "alembic" / "versions" / "002_role_permissions.py"


def _load_migration_002():
    spec = importlib.util.spec_from_file_location("mig_002_role_permissions", MIGRATION_002_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_migration_002_contains_no_hardcoded_role_credentials():
    """Ensure 002_role_permissions.py never executes CREATE ROLE or embeds passwords."""
    source = MIGRATION_002_PATH.read_text(encoding="utf-8")
    assert re.search(r"\bCREATE\s+ROLE\b", source, re.IGNORECASE) is None
    assert "WITH LOGIN PASSWORD" not in source.upper()
    assert "gateway_secret_pass" not in source
    assert "admin_secret_pass" not in source
    assert "Required PostgreSQL runtime role" in source


def test_migration_002_fails_safely_when_runtime_role_missing(monkeypatch):
    """Running 002_role_permissions guard against a missing role raises an actionable error."""
    mig = _load_migration_002()
    captured_sql = []

    class FakeOp:
        @staticmethod
        def execute(sql_stmt: str):
            captured_sql.append(sql_stmt)

    monkeypatch.setattr(mig, "op", FakeOp)
    mig.upgrade()
    assert captured_sql, "Expected op.execute calls from 002_role_permissions.upgrade()"

    # Verify the first DO $$ guard raises cleanly against live PostgreSQL for a non-existent role
    admin_url = os.getenv("ADMIN_DATABASE_URL") or settings.ADMIN_DATABASE_URL
    sync_url = admin_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)
    engine = create_engine(sync_url, pool_pre_ping=True)
    missing_role_guard = captured_sql[0].replace("gateway_app_role", "nonexistent_gateway_role_check")
    with engine.connect() as conn:
        with pytest.raises(DBAPIError) as exc_info:
            conn.execute(text(missing_role_guard))
        msg = str(exc_info.value)
        assert "does not exist" in msg
        assert "scripts/init_database.sql" in msg
    engine.dispose()


def test_migration_002_succeeds_and_applies_least_privilege_grants(monkeypatch):
    """Running alembic upgrade head on a clean DB with pre-provisioned role applies exact grants."""
    admin_url = os.getenv("ADMIN_DATABASE_URL") or settings.ADMIN_DATABASE_URL
    sync_url = admin_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)
    parsed = make_url(sync_url)
    tmp_db = "c207_alembic_002_verify_tmp"
    maintenance_url = parsed.set(database="postgres")
    tmp_db_url = parsed.set(database=tmp_db)

    maint_engine = create_engine(maintenance_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    with maint_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {tmp_db};"))
        conn.execute(text(f"CREATE DATABASE {tmp_db};"))

    try:
        monkeypatch.setenv("ADMIN_DATABASE_URL", tmp_db_url.render_as_string(hide_password=False))
        alembic_cfg = Config(str(REPO_ROOT / "alembic.ini"))
        command.upgrade(alembic_cfg, "head")

        verify_engine = create_engine(tmp_db_url, pool_pre_ping=True)
        with verify_engine.connect() as conn:
            grants = conn.execute(
                text(
                    """
                    SELECT table_schema, table_name, privilege_type
                    FROM information_schema.role_table_grants
                    WHERE grantee = 'gateway_app_role'
                      AND table_schema IN ('network_gis', 'cis', 'oms', 'wfm', 'audit')
                    ORDER BY table_schema, table_name, privilege_type;
                    """
                )
            ).fetchall()

        domain_privs = {(s, priv) for s, _, priv in grants if s in {"network_gis", "cis", "oms", "wfm"}}
        audit_privs = {priv for s, _, priv in grants if s == "audit"}

        assert domain_privs, "Expected SELECT grants on domain schemas"
        assert all(priv == "SELECT" for _, priv in domain_privs)
        assert audit_privs == {"SELECT", "INSERT"}
        verify_engine.dispose()
    finally:
        with maint_engine.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    f"WHERE datname = '{tmp_db}' AND pid <> pg_backend_pid();"
                )
            )
            conn.execute(text(f"DROP DATABASE IF EXISTS {tmp_db};"))
        maint_engine.dispose()


def test_alembic_get_url_fails_safely_when_admin_database_url_missing(monkeypatch):
    """Alembic migrations must refuse execution when ADMIN_DATABASE_URL is unset or weak in production."""
    from backend.app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "APP_ENV", "production")
    monkeypatch.setattr(app_settings, "ADMIN_DATABASE_URL", "")
    monkeypatch.delenv("ADMIN_DATABASE_URL", raising=False)

    alembic_cfg = Config(str(REPO_ROOT / "alembic.ini"))
    with pytest.raises(RuntimeError, match="ADMIN_DATABASE_URL is required"):
        command.upgrade(alembic_cfg, "head")

    monkeypatch.setenv(
        "ADMIN_DATABASE_URL",
        "postgresql+psycopg2://utility_admin_role:admin_secret_pass@127.0.0.1:5432/utility_ontology_db",
    )
    with pytest.raises(ValueError, match="ADMIN_DATABASE_URL"):
        command.upgrade(alembic_cfg, "head")
