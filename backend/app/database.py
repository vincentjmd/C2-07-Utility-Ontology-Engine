import os
from typing import AsyncGenerator, Optional
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import sessionmaker, Session
from backend.app.config import settings

# Async runtime engine (gateway_app_role)
async_engine = create_async_engine(
    settings.DATABASE_URL,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_pre_ping=True,
    echo=False,
)

async_session_factory = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    """Yields an async session bound to the runtime gateway role."""
    async with async_session_factory() as session:
        yield session


def require_admin_database_url(operation: str = "administrative database operation") -> str:
    """Return configured ADMIN_DATABASE_URL or fail closed if absent."""
    env_url = os.getenv("ADMIN_DATABASE_URL")
    raw = env_url if env_url is not None else settings.ADMIN_DATABASE_URL
    url = (raw or "").strip()
    if not url:
        raise RuntimeError(
            f"ADMIN_DATABASE_URL is required for {operation}. "
            "Runtime startup operates strictly under least-privilege DATABASE_URL and omits admin credentials."
        )
    return url


def create_admin_engine_and_factory(admin_url: Optional[str]):
    """Construct sync admin engine and sessionmaker when an admin URL is configured."""
    cleaned = (admin_url or "").strip()
    if not cleaned:
        return None, None
    engine = create_engine(
        cleaned,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,
        echo=False,
    )
    factory = sessionmaker(
        bind=engine,
        class_=Session,
        expire_on_commit=False,
    )
    return engine, factory


# Sync administrative engine (utility_admin_role for migrations, fixtures, tests).
# Left as None during production runtime startup when ADMIN_DATABASE_URL is intentionally omitted.
sync_admin_engine, sync_admin_session_factory = create_admin_engine_and_factory(
    settings.ADMIN_DATABASE_URL
)


def get_sync_admin_session() -> Session:
    """Returns a sync session bound to the admin owner role, failing closed if unconfigured."""
    if sync_admin_session_factory is None:
        require_admin_database_url("get_sync_admin_session")
    return sync_admin_session_factory()
