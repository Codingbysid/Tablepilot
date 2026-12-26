from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.scripts.seed_demo import BLR01_ID, BLR01_SESSION_T3_ID, BLR01_TABLES


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_reset_rejected_while_table_occupied(client: AsyncClient) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    rst = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"rst-occ-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    assert rst.status_code == 409
    assert rst.json()["error"]["code"] == "TABLE_STILL_OCCUPIED"
    floor = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_hdr)
    t3 = next(t for t in floor.json()["tables"] if t["label"] == "T3")
    assert t3["physical_state"] == "OCCUPIED"
    assert t3["session"] is not None


@pytest.mark.asyncio
async def test_reset_succeeds_only_after_departure(client: AsyncClient) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    dep = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"dep-ok-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    assert dep.status_code == 200
    rst = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"rst-ok-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    assert rst.status_code == 200
    replay = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"rst-ok-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    # Different idempotency key: session already reset.
    assert replay.status_code == 404


@pytest.mark.asyncio
async def test_reset_source_after_move_keeps_visit_open(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"dep-mv-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"rst-mv-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    seated = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"walk-mv-{uuid4()}"},
        json={
            "action": "seat_walkin",
            "payload": {"table_id": str(BLR01_TABLES["T3"]), "party_size": 4, "guest_display_name": "Move Party"},
        },
    )
    assert seated.status_code in (200, 201), seated.text
    floor = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_hdr)
    t3 = next(t for t in floor.json()["tables"] if t["label"] == "T3")
    sid = t3["session"]["id"]

    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"advance_minutes": 130},
    )
    moved = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"mv-{uuid4()}"},
        json={"action": "move_party", "payload": {"session_id": sid, "destination_table_id": str(BLR01_TABLES["T2"])}},
    )
    assert moved.status_code == 200, moved.text
    dest_sid = moved.json()["destination_session_id"]

    rst = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"rst-src-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": sid}},
    )
    assert rst.status_code == 200, rst.text

    floor_after = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_hdr)
    t2 = next(t for t in floor_after.json()["tables"] if t["label"] == "T2")
    t3_after = next(t for t in floor_after.json()["tables"] if t["label"] == "T3")
    assert t3_after["physical_state"] == "READY"
    assert t2["physical_state"] == "OCCUPIED"
    assert t2["session"]["id"] == dest_sid

    async with AsyncSession(test_engine) as session:
        async with session.begin():
            await set_system_bypass(session)
            visit = (
                await session.execute(
                    text(
                        """
                        SELECT v.status, v.completed_at
                        FROM visits v
                        JOIN table_sessions s ON s.outlet_id = v.outlet_id AND s.visit_id = v.id
                        WHERE s.outlet_id = :oid AND s.id = :sid
                        """
                    ),
                    {"oid": BLR01_ID, "sid": dest_sid},
                )
            ).mappings().first()
    assert visit is not None
    assert visit["status"] == "SEATED"
    assert visit["completed_at"] is None
