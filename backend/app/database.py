from typing import AsyncGenerator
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


# Sync administrative engine (utility_admin_role for migrations, fixtures, tests)
sync_admin_engine = create_engine(
    settings.ADMIN_DATABASE_URL,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
    echo=False,
)

sync_admin_session_factory = sessionmaker(
    bind=sync_admin_engine,
    class_=Session,
    expire_on_commit=False,
)


def get_sync_admin_session() -> Session:
    """Returns a sync session bound to the admin owner role."""
    return sync_admin_session_factory()
