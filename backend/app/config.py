import os
from typing import List
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine.url import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # Database (offline/local development defaults; override via .env or Secret Manager)
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://gateway_app_role:gateway_secret_pass@localhost:5432/utility_ontology_db",
        description="Async connection URL for runtime gateway app role"
    )
    ADMIN_DATABASE_URL: str = Field(
        default="postgresql+psycopg2://utility_admin_role:admin_secret_pass@localhost:5432/utility_ontology_db",
        description="Admin connection URL for migrations and seeding"
    )
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10

    # Application
    APP_ENV: str = "development"
    PORT: int = 8000
    HOST: str = "0.0.0.0"
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
    ]

    # Authentication & Reviewer Access Gate (dev-only JWT fallback rejected in APP_ENV=production)
    ENABLE_DEMO_AUTH: bool = True
    DEMO_ACCESS_CODE: str = ""
    JWT_SECRET_KEY: str = "dev_insecure_jwt_secret_utility_gateway_2026_demo_only"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # Rate Limiting & GPU Concurrency Protection
    RATE_LIMIT_ENABLED: bool = False
    RATE_LIMIT_GATEWAY_PER_MINUTE: int = 12
    RATE_LIMIT_AUTH_PER_MINUTE: int = 15
    RATE_LIMIT_API_PER_MINUTE: int = 120
    OLLAMA_MAX_CONCURRENT_REQUESTS: int = 2

    # LLM Provider
    APP_LLM_PROVIDER: str = "ollama"
    LLM_PROVIDER: str = ""
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3:4b-instruct"
    OLLAMA_TIMEOUT: float = 45.0
    OLLAMA_NUM_CTX: int = 4096
    OLLAMA_THINK: bool = False
    MISTRAL_API_KEY: str = ""
    MISTRAL_MODEL: str = "mistral-small-2603"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_TIMEOUT: float = 30.0
    GEMINI_MAX_RETRIES: int = 2
    GEMINI_THINKING_LEVEL: str = "LOW"
    GEMINI_OLLAMA_FALLBACK: bool = False

    # Optional built SPA directory for single-service Cloud Run serving
    FRONTEND_DIST_DIR: str = ""

    # GIS / Leaflet
    OSM_TILE_URL: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    OSM_ATTRIBUTION: str = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    OSM_MAX_ZOOM: int = 19

    # Operational Freshness / Staleness (Demonstration threshold, not an official utility SLA)
    DEMO_STALENESS_THRESHOLD_HOURS: int = 24

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        """Reconcile provider alias and enforce production security rules."""
        env_llm_provider = os.environ.get("LLM_PROVIDER", "").strip()
        env_app_llm_provider = os.environ.get("APP_LLM_PROVIDER", "").strip()
        if env_llm_provider and not env_app_llm_provider:
            self.APP_LLM_PROVIDER = env_llm_provider
        elif self.LLM_PROVIDER.strip() and "APP_LLM_PROVIDER" not in self.model_fields_set:
            self.APP_LLM_PROVIDER = self.LLM_PROVIDER.strip()

        if self.APP_ENV.lower() == "production":
            # 1. Unconditionally disable un-gated demo authentication in production
            self.ENABLE_DEMO_AUTH = False

            # 2. Default API rate limiting to enabled in production unless explicitly overridden
            if "RATE_LIMIT_ENABLED" not in self.model_fields_set:
                self.RATE_LIMIT_ENABLED = True

            # 3. Assert JWT secret key is strong and not a development default
            insecure_markers = [
                "insecure",
                "demo",
                "dev",
                "secret",
                "change_me",
                "test",
                "placeholder",
                "<",
                ">",
            ]
            if len(self.JWT_SECRET_KEY) < 32 or any(m in self.JWT_SECRET_KEY.lower() for m in insecure_markers):
                raise ValueError(
                    "Production security violation: JWT_SECRET_KEY must be a cryptographically strong secret "
                    "(at least 32 characters) and cannot contain default/development placeholders."
                )

            # 4. Reject default development database passwords and unresolved placeholders on runtime DATABASE_URL
            self._validate_production_database_url("DATABASE_URL", self.DATABASE_URL)

            # ADMIN_DATABASE_URL is optional for normal runtime startup (least-privilege DATABASE_URL only).
            # When omitted or empty in production, clear any dev default instead of retaining admin_secret_pass.
            admin_url = (self.ADMIN_DATABASE_URL or "").strip()
            if "ADMIN_DATABASE_URL" in self.model_fields_set and admin_url:
                self._validate_production_database_url("ADMIN_DATABASE_URL", admin_url)
                self.ADMIN_DATABASE_URL = admin_url
            else:
                self.ADMIN_DATABASE_URL = ""

            # 5. If a reviewer demo access gate is configured in production, validate its strength
            if self.DEMO_ACCESS_CODE:
                code = self.DEMO_ACCESS_CODE.strip()
                if len(code) < 12 or any(
                    m in code.lower()
                    for m in ("demo", "test", "change_me", "password", "123456", "placeholder", "replace_with", "<", ">")
                ):
                    raise ValueError(
                        "Production security violation: DEMO_ACCESS_CODE must be at least 12 characters "
                        "and cannot use weak placeholder values."
                    )
        return self

    @staticmethod
    def _validate_production_database_url(var_name: str, raw_url: str) -> None:
        """Reject dev-default DB passwords and unresolved placeholders in APP_ENV=production."""
        url_text = (raw_url or "").strip()
        if not url_text:
            raise ValueError(f"Production security violation: {var_name} cannot be empty.")

        lowered_url = url_text.lower()
        unresolved_url_markers = (
            "<local_database_password>",
            "<local_admin_password>",
            "replace_with",
            "change_in_production",
            "change_me",
        )
        if any(m in lowered_url for m in unresolved_url_markers):
            raise ValueError(
                f"Production security violation: {var_name} contains an unresolved placeholder. "
                "Inject strong managed PostgreSQL credentials via environment/Secret Manager."
            )

        try:
            parsed = make_url(url_text)
        except Exception as exc:
            raise ValueError(f"Production security violation: {var_name} is not a valid database URL.") from exc

        pw = (parsed.password or "").strip()
        if not pw:
            raise ValueError(
                f"Production security violation: {var_name} must include a non-empty database password."
            )

        pw_lower = pw.lower()
        weak_exact = {
            "gateway_secret_pass",
            "admin_secret_pass",
            "postgres",
            "password",
            "admin",
            "root",
            "secret",
            "demo",
            "test",
            "dev",
            "changeme",
            "change_me",
        }
        weak_substrings = (
            "secret_pass",
            "demo_pass",
            "test_pass",
            "replace_with",
            "change_me",
            "placeholder",
        )
        if (
            "<" in pw
            or ">" in pw
            or pw_lower in weak_exact
            or any(sub in pw_lower for sub in weak_substrings)
        ):
            raise ValueError(
                f"Production security violation: {var_name} uses a weak or development-default password. "
                "Provide strong managed database credentials."
            )


settings = Settings()
