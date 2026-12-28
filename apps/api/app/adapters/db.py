from __future__ import annotations

from collections.abc import AsyncGenerator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine(database_url: str | None = None) -> AsyncEngine:
    global _engine, _session_factory
    if database_url is not None:
        return create_async_engine(database_url, pool_size=20, max_overflow=40, pool_pre_ping=True)
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.DATABASE_URL, pool_size=20, max_overflow=40, pool_pre_ping=True
        )
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False, class_=AsyncSession)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    from app.adapters.sse import close_notify_pool
    from app.worker.runner import cancel_pending_recomputes

    await cancel_pending_recomputes()
    await close_notify_pool()
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def set_tenant_context(session: AsyncSession, outlet_id: UUID | str) -> None:
    """Apply transaction-local non-superuser role and RLS outlet_id context in one round trip."""
    oid = str(UUID(str(outlet_id)))
    await session.execute(
        text(
            "SELECT set_config('role', 'tablepilot_runtime', true), "
            "set_config('app.bypass_rls', 'off', true), "
            "set_config('app.current_outlet_id', :oid, true)"
        ),
        {"oid": oid},
    )


async def set_system_bypass(session: AsyncSession) -> None:
    """Enable transaction-local RLS bypass for system lookups (slug, auth, seed) in one round trip."""
    await session.execute(
        text(
            "SELECT set_config('app.bypass_rls', 'on', true), "
            "set_config('app.current_outlet_id', '', true)"
        )
    )
