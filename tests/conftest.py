from __future__ import annotations

import os
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

# Ensure apps/api is importable
API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://tablepilot:tablepilot@localhost:5433/tablepilot_test",
)
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["APP_ENV"] = "test"
os.environ["DEMO_CLOCK_ENABLED"] = "true"
os.environ["PROVIDER_MODE"] = "fake"

from app.adapters.db import dispose_engine  # noqa: E402
from app.core.rate_limit import reset_rate_limiter  # noqa: E402
from app.main import create_app  # noqa: E402
from app.scripts.seed_demo import seed_demo_data  # noqa: E402


@pytest_asyncio.fixture()
async def test_engine() -> AsyncGenerator[AsyncEngine, None]:
    engine = create_async_engine(TEST_DB_URL, pool_size=60, max_overflow=20, pool_pre_ping=True)
    yield engine
    await engine.dispose()
    await dispose_engine()


@pytest_asyncio.fixture()
async def reset_db(test_engine: AsyncEngine) -> AsyncGenerator[AsyncEngine, None]:
    """Reset BLR-01 and BLR-02 to clean 2027-01-09 19:30 IST state before each test."""
    async with AsyncSession(test_engine) as session:
        await seed_demo_data(session, reset=True)
    yield test_engine


@pytest_asyncio.fixture()
async def session_factory(
    reset_db: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(reset_db, expire_on_commit=False, class_=AsyncSession)


@pytest_asyncio.fixture()
async def client(reset_db: AsyncEngine) -> AsyncGenerator[AsyncClient, None]:
    reset_rate_limiter()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    reset_rate_limiter()
    await dispose_engine()


@pytest.fixture()
def set_outlet_clock(test_engine: AsyncEngine):
    async def _set(outlet_id, dt_utc):
        async with AsyncSession(test_engine) as s:
            async with s.begin():
                await s.execute(
                    text("UPDATE outlet_state SET demo_clock_utc = :dt WHERE outlet_id = :oid"),
                    {"dt": dt_utc, "oid": outlet_id},
                )

    return _set
