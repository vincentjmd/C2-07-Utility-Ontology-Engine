"""Shared pytest fixtures for C2-07 Utility Ontology Engine test isolation."""

import os
import pytest

from backend.app.config import settings


def _extract_db_name(db_url: str) -> str:
    return db_url.rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0]


@pytest.fixture(scope="session", autouse=True)
def verify_isolated_test_database_configuration():
    """Prevent split-brain DB runs where DATABASE_URL and ADMIN_DATABASE_URL target different databases."""
    app_db = _extract_db_name(settings.DATABASE_URL)
    admin_db = _extract_db_name(settings.ADMIN_DATABASE_URL)
    if app_db != admin_db:
        raise RuntimeError(
            f"Test database configuration mismatch: DATABASE_URL targets '{app_db}' while "
            f"ADMIN_DATABASE_URL targets '{admin_db}'. Set both env vars to the isolated disposable "
            f"test database (e.g. 'utility_ontology_expanded_test')."
        )
    if app_db in {"utility_ontology_expanded", "utility_ontology_staging"} and os.getenv("ALLOW_PERSISTENT_DB_TESTS") != "1":
        raise RuntimeError(
            f"Refusing to run automated pytest against persistent database '{app_db}'. "
            f"Target an isolated disposable test database such as 'utility_ontology_expanded_test'."
        )


@pytest.fixture(autouse=True)
def isolate_llm_provider_for_tests(request, monkeypatch):
    """Default regression suites to deterministic 'mock' unless marked @pytest.mark.ollama_live.

    This allows local development '.env' to remain configured with APP_LLM_PROVIDER=ollama
    and OLLAMA_MODEL=qwen3:4b-instruct without breaking offline/mock unit and regression suites.
    """
    if request.node.get_closest_marker("ollama_live"):
        monkeypatch.setattr(settings, "APP_LLM_PROVIDER", "ollama")
        monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://localhost:11434")
        monkeypatch.setattr(settings, "OLLAMA_MODEL", "qwen3:4b-instruct")
        monkeypatch.setattr(settings, "OLLAMA_THINK", False)
    elif request.node.get_closest_marker("gemini_live"):
        monkeypatch.setattr(settings, "APP_LLM_PROVIDER", "gemini")
        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite")
        monkeypatch.setattr(settings, "GEMINI_THINKING_LEVEL", "LOW")
    else:
        monkeypatch.setattr(settings, "APP_LLM_PROVIDER", "mock")
