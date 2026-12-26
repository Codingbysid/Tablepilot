from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass, set_tenant_context
from app.main import create_app
from app.scripts.seed_demo import (
    BLR01_BOOKING_T2_ID,
    BLR01_ID,
    BLR01_TABLES,
    BLR02_BOOKING_T2_ID,
    BLR02_ID,
)

IST = ZoneInfo("Asia/Kolkata")


def _ist_iso(hour: int, minute: int) -> str:
    return datetime(2027, 1, 9, hour, minute, 0, tzinfo=IST).astimezone(UTC).isoformat()


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_blocker_mandatory_step_free_cannot_be_bypassed_by_manager_override(
    client: AsyncClient,
) -> None:
    mgr_hdr = await _login(client, "BLR-01", "manager")
    # Attempt to reassign BLR01-STEP4 (requires step_free) onto T4 (6 seats, NOT step-free)
    bad = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**mgr_hdr, "Idempotency-Key": f"audit-ovr-{uuid4()}"},
        json={
            "action": "resolve_exception",
            "payload": {
                "booking_id": str(BLR01_BOOKING_T2_ID),
                "table_id": str(BLR01_TABLES["T4"]),
                "reason": "VIP manager override attempt",
            },
        },
    )
    assert bad.status_code == 409
    assert bad.json()["error"]["code"] == "OVERRIDE_BLOCKED_BY_INVARIANT"


@pytest.mark.asyncio
async def test_blocker_db_gist_and_one_live_session_constraints(
    test_engine: AsyncEngine, reset_db: AsyncEngine
) -> None:
    """Even raw SQL bypassing the API cannot insert overlapping claims or 2 live sessions per table."""
    async with AsyncSession(test_engine) as s:
        with pytest.raises(Exception):
            async with s.begin():
                await set_system_bypass(s)
                await s.execute(
                    text(
                        """
                        INSERT INTO claims (outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active)
                        VALUES (:oid, :aid, :tid, 'BOOKING', :bid, tstzrange(:s, :e, '[)'), true)
                        """
                    ),
                    {
                        "oid": BLR01_ID,
                        "aid": uuid4(),
                        "tid": BLR01_TABLES["T2"],
                        "bid": uuid4(),
                        "s": datetime.fromisoformat(_ist_iso(20, 30)),
                        "e": datetime.fromisoformat(_ist_iso(21, 30)),
                    },
                )

    async with AsyncSession(test_engine) as s:
        with pytest.raises(Exception):
            async with s.begin():
                await set_system_bypass(s)
                await s.execute(
                    text(
                        """
                        INSERT INTO table_sessions (
                            id, outlet_id, table_id, party_size, section_code, meal_stage, seated_at
                        ) VALUES (:id, :oid, :tid, 2, 'MAIN', 'DINING', now())
                        """
                    ),
                    {"id": uuid4(), "oid": BLR01_ID, "tid": BLR01_TABLES["T3"]},
                )


@pytest.mark.asyncio
async def test_blocker_cross_outlet_all_routes_and_rls_isolation(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    b2_owner = await _login(client, "BLR-02", "owner")
    # BLR-02 owner cannot read BLR-01 floor, recs, report, forecast, events, or booking
    for method, path in [
        ("GET", f"/v1/outlets/{BLR01_ID}/floor"),
        ("GET", f"/v1/outlets/{BLR01_ID}/recommendations"),
        ("GET", f"/v1/outlets/{BLR01_ID}/reports?date=2027-01-09"),
        ("GET", f"/v1/outlets/{BLR01_ID}/forecast?date=2027-01-09"),
        ("GET", f"/v1/outlets/{BLR01_ID}/events"),
    ]:
        resp = await client.request(method, path, headers=b2_owner)
        assert resp.status_code == 403, f"Expected 403 for {method} {path}, got {resp.status_code}"

    # Verify RLS blocks direct cross-outlet query under tablepilot_runtime
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_tenant_context(s, BLR02_ID)
            found = await s.scalar(
                text("SELECT count(*) FROM bookings WHERE id = :bid"),
                {"bid": BLR01_BOOKING_T2_ID},
            )
            assert found == 0
            found_own = await s.scalar(
                text("SELECT count(*) FROM bookings WHERE id = :bid"),
                {"bid": BLR02_BOOKING_T2_ID},
            )
            assert found_own == 1


@pytest.mark.asyncio
async def test_blocker_concurrent_physical_seating_race(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    """Two concurrent seat_walkin commands on READY T1 -> exactly 1x201 and 1x409, 1 live session."""
    host_hdr = await _login(client, "BLR-01", "host")
    app = create_app()
    transport = ASGITransport(app=app)

    async def seat_t1() -> int:
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            r = await ac.post(
                f"/v1/outlets/{BLR01_ID}/actions",
                headers={**host_hdr, "Idempotency-Key": f"seat-race-{uuid4()}"},
                json={
                    "action": "seat_walkin",
                    "payload": {"table_id": str(BLR01_TABLES["T1"]), "party_size": 2},
                },
            )
            return r.status_code

    statuses = await asyncio.gather(seat_t1(), seat_t1())
    assert sorted(statuses) == [201, 409]

    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            live = await s.scalar(
                text(
                    "SELECT count(*) FROM table_sessions WHERE outlet_id = :oid AND table_id = :tid AND reset_at IS NULL"
                ),
                {"oid": BLR01_ID, "tid": BLR01_TABLES["T1"]},
            )
            assert live == 1


def test_blocker_production_disables_demo_auth_and_clock() -> None:
    api_dir = Path(__file__).resolve().parents[1] / "apps" / "api"
    env = dict(os.environ)
    env["APP_ENV"] = "production"
    env["DEMO_CLOCK_ENABLED"] = "true"
    code = """
import asyncio
from httpx import ASGITransport, AsyncClient
from app.core.security import sign_session
from app.main import create_app
from app.scripts.seed_demo import BLR01_ID

async def main():
    app = create_app()
    staff_tok = sign_session({
        "kind": "staff",
        "user_id": "blr01-owner",
        "role": "owner",
        "outlet_id": str(BLR01_ID),
    })
    hdr = {"Authorization": f"Bearer staff.{staff_tok}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://prod") as ac:
        r1 = await ac.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "owner"})
        assert r1.status_code == 404, f"demo-login must be 404 in prod, got {r1.status_code}"
        r2 = await ac.post(f"/v1/outlets/{BLR01_ID}/demo-clock", headers=hdr, json={"advance_minutes": 5})
        assert r2.status_code == 404, f"demo-clock must be 404 in prod, got {r2.status_code}"
        r3 = await ac.post(f"/v1/outlets/{BLR01_ID}/demo-reset", headers=hdr)
        assert r3.status_code == 404, f"demo-reset must be 404 in prod, got {r3.status_code}"
        from app.core.config import get_settings
        assert get_settings().demo_features_enabled is False
        print("PROD_GUARDS_OK")

asyncio.run(main())
"""
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(api_dir), env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "PROD_GUARDS_OK" in proc.stdout
