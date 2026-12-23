import os
from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool, text
from alembic import context

# Import project settings and models
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from backend.app.config import Settings, settings
from backend.app.models.base import Base
import backend.app.models  # Ensures all models are registered

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

SCHEMAS = ["network_gis", "cis", "oms", "wfm", "audit"]


def get_url() -> str:
    env_override = os.getenv("ADMIN_DATABASE_URL")
    raw = env_override if env_override is not None else settings.ADMIN_DATABASE_URL
    url = (raw or "").strip()
    if not url:
        raise RuntimeError(
            "ADMIN_DATABASE_URL is required to execute Alembic database migrations. "
            "Set ADMIN_DATABASE_URL explicitly; runtime DATABASE_URL cannot be used for DDL migrations."
        )
    if settings.APP_ENV.lower() == "production":
        Settings._validate_production_database_url("ADMIN_DATABASE_URL", url)
    return url


def run_migrations_offline() -> None:
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
    )

    with context.begin_transaction():
        for schema in SCHEMAS:
            context.execute(f"CREATE SCHEMA IF NOT EXISTS {schema};")
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        for schema in SCHEMAS:
            connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema};"))
        connection.commit()

        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
