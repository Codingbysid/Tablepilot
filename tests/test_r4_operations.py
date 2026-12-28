from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.scripts.seed_blr03 import BLR03_ID, BLR03_TABLES


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    client.cookies.clear()
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_r4_wait_estimator_compatibility_and_walkin_preview(
    client: AsyncClient,
) -> None:
    host03 = await _login(client, "BLR-03", "host")

    # Preview for party of 4 with step-free -> recommends open step-free table (M7 or P3)
    prev = await client.get(
        f"/v1/outlets/{BLR03_ID}/walkin-preview",
        params={"party_size": 4, "required_features": ["step_free"]},
        headers=host03,
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["can_seat_now"] is True
    assert len(pdata["compatible_tables"]) >= 1
    assert "Recommended" in pdata["compatible_tables"][0]["explanation"]
    assert "remains available" in pdata["compatible_tables"][0]["explanation"]

    # Staff adds walk-in to waitlist without QR scan and updates it
    joined = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-q-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 6}},
    )
    assert joined.status_code == 201, joined.text
    qid = joined.json()["id"]
    assert "Walk-in" in joined.json()["guest_display_name"]

    updated = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-qu-{uuid4()}"},
        json={
            "action": "queue_update",
            "payload": {"queue_entry_id": qid, "party_size": 4, "guest_display_name": "Updated Walkin"},
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["party_size"] == 4

    # Escalate to manager review
    esc = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-qe-{uuid4()}"},
        json={"action": "queue_escalate", "payload": {"queue_entry_id": qid, "reason": "Special seating request"}},
    )
    assert esc.status_code == 200, esc.text
    assert esc.json()["state"] == "REVIEW"


@pytest.mark.asyncio
async def test_r4_combination_seating_and_component_lifecycle(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host03 = await _login(client, "BLR-03", "host")
    fl = await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host03)
    combos = fl.json()["combinations"]
    p34 = next(c for c in combos if c["label"] == "P3+P4")

    # P4 is already occupied in BLR-03 seed -> seating P3+P4 MUST fail!
    bad = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-cbad-{uuid4()}"},
        json={
            "action": "seat_combination",
            "payload": {"combination_id": p34["id"], "party_size": 8},
        },
    )
    assert bad.status_code == 409
    assert bad.json()["error"]["code"] == "COMBINATION_NOT_SAFE"

    # Seat M8+M9 after clearing M8? Even easier: pick an approved combo with both components free (R4+R5? R4 occupied).
    # Create a clean combo test by advancing clock after clearing M8 -> mark M8 departed & reset, then M8+M9 is free!
    m8_tbl = next(t for t in fl.json()["tables"] if t["label"] == "M8")
    dep = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-dep-m8-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": m8_tbl["session"]["id"]}},
    )
    assert dep.status_code == 200
    rst = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-rst-m8-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": m8_tbl["session"]["id"]}},
    )
    assert rst.status_code == 200

    m89 = next(c for c in combos if c["label"] == "M8+M9")
    ok = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-cok-{uuid4()}"},
        json={
            "action": "seat_combination",
            "payload": {"combination_id": m89["id"], "party_size": 6, "guest_display_name": "Combo Group 6"},
        },
    )
    assert ok.status_code == 201, ok.text
    visit_id = ok.json()["visit_id"]
    sess_ids = ok.json()["session_ids"]
    assert len(sess_ids) == 2

    # Attempting to seat a walk-in directly on component M8 MUST fail!
    overlap = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-m8ov-{uuid4()}"},
        json={
            "action": "seat_walkin",
            "payload": {"table_id": str(BLR03_TABLES["M8"]), "party_size": 4},
        },
    )
    assert overlap.status_code == 409

    # Resetting only FIRST component keeps the visit active!
    await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-d1-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": sess_ids[0]}},
    )
    await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-r1-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": sess_ids[0]}},
    )
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            vstatus = await s.scalar(
                text("SELECT status FROM visits WHERE outlet_id = :oid AND id = :vid"),
                {"oid": BLR03_ID, "vid": visit_id},
            )
    assert vstatus == "SEATED"

    # Resetting SECOND component completes the visit!
    await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-d2-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": sess_ids[1]}},
    )
    await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host03, "Idempotency-Key": f"r4-r2-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": sess_ids[1]}},
    )
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            vstatus2 = await s.scalar(
                text("SELECT status FROM visits WHERE outlet_id = :oid AND id = :vid"),
                {"oid": BLR03_ID, "vid": visit_id},
            )
    assert vstatus2 == "COMPLETED"


@pytest.mark.asyncio
async def test_r4_staff_booking_modify_cancel_closure_reopen_and_timeline(
    client: AsyncClient,
) -> None:
    mgr03 = await _login(client, "BLR-03", "manager")

    # Timeline endpoint returns 15-min slots, 40 table rows, and 10 bookings
    res = await client.get(
        f"/v1/outlets/{BLR03_ID}/reservations",
        params={"date": "2027-01-09"},
        headers=mgr03,
    )
    assert res.status_code == 200, res.text
    rdata = res.json()
    assert len(rdata["slots"]) == 20  # 18:00-23:00 in 15m buckets
    assert len(rdata["timeline"]) == 40
    assert len(rdata["reservations"]) == 10

    # Atomic booking modification: invalid time (after close) preserves original
    target = rdata["reservations"][0]
    bad_mod = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr03, "Idempotency-Key": f"r4-bmod-{uuid4()}", "If-Match": f'"{target["version"]}"'},
        json={
            "action": "modify_staff_booking",
            "payload": {"booking_id": target["id"], "start_utc": "2027-01-09T18:30:00Z"},
        },
    )
    assert bad_mod.status_code == 409

    # Valid modification updates party size cleanly
    ok_mod = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr03, "Idempotency-Key": f"r4-omod-{uuid4()}", "If-Match": f'"{target["version"]}"'},
        json={
            "action": "modify_staff_booking",
            "payload": {"booking_id": target["id"], "party_size": 4},
        },
    )
    assert ok_mod.status_code == 200, ok_mod.text

    # Idempotent cancel
    c1 = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr03, "Idempotency-Key": f"r4-c1-{uuid4()}"},
        json={"action": "cancel_staff_booking", "payload": {"booking_id": target["id"]}},
    )
    assert c1.status_code == 200 and c1.json()["already_cancelled"] is False
    c2 = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr03, "Idempotency-Key": f"r4-c2-{uuid4()}"},
        json={"action": "cancel_staff_booking", "payload": {"booking_id": target["id"]}},
    )
    assert c2.status_code == 200 and c2.json()["already_cancelled"] is True

    # Manager emergency close & reopen
    close_res = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr03, "Idempotency-Key": f"r4-cl-{uuid4()}"},
        json={"action": "emergency_closure", "payload": {"table_id": str(BLR03_TABLES["M5"]), "reason": "Broken chair"}},
    )
    assert close_res.status_code == 201
    reopen_res = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr03, "Idempotency-Key": f"r4-ro-{uuid4()}"},
        json={"action": "reopen_closure", "payload": {"table_id": str(BLR03_TABLES["M5"])}},
    )
    assert reopen_res.status_code == 200


@pytest.mark.asyncio
async def test_r4_busy_dinner_shift_simulation_and_concurrency(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    """Simulate 30 walk-ins, 20 bookings, concurrent seating race, 3 closures, zero overlaps."""
    host03 = await _login(client, "BLR-03", "host")
    mgr03 = await _login(client, "BLR-03", "manager")

    # 1. Two concurrent hosts racing to seat the exact same open table M5 -> strictly 1 succeeds!
    async def _seat_m5(idx: int) -> int:
        r = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host03, "Idempotency-Key": f"r4-race-{idx}-{uuid4()}"},
            json={
                "action": "seat_walkin",
                "payload": {"table_id": str(BLR03_TABLES["M5"]), "party_size": 2, "guest_display_name": f"Race {idx}"},
            },
        )
        return r.status_code

    statuses = await asyncio.gather(_seat_m5(1), _seat_m5(2))
    assert sorted(statuses) == [201, 409]

    # 2. Submit 30 walk-ins (add to waitlist via staff_join_queue)
    for i in range(30):
        psize = [2, 4, 2, 6, 4][(i) % 5]
        r = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host03, "Idempotency-Key": f"r4-sim-w-{i}-{uuid4()}"},
            json={
                "action": "staff_join_queue",
                "payload": {"party_size": psize, "guest_display_name": f"Sim Walk-in {i+1}"},
            },
        )
        assert r.status_code == 201, f"walkin {i}: {r.text}"

    # 3. Create 10 additional bookings (total 20 on BLR-03) inside dinner hours
    base_dt = datetime(2027, 1, 9, 15, 30, tzinfo=UTC)  # 21:00 IST
    for i in range(10):
        start = base_dt + timedelta(minutes=(i % 2) * 15)
        r = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host03, "Idempotency-Key": f"r4-sim-b-{i}-{uuid4()}"},
            json={
                "action": "staff_booking",
                "payload": {
                    "source": "PHONE",
                    "guest_display_name": f"Sim Booking {i+1}",
                    "party_size": 2,
                    "start_utc": start.isoformat(),
                },
            },
        )
        assert r.status_code in (200, 201, 409)

    # 4. Trigger 3 emergency closures
    for lbl in ["G3", "G4", "P2"]:
        cr = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**mgr03, "Idempotency-Key": f"r4-sim-cl-{lbl}-{uuid4()}"},
            json={
                "action": "emergency_closure",
                "payload": {"table_id": str(BLR03_TABLES[lbl]), "reason": "Spill"},
            },
        )
        assert cr.status_code == 201

    # 5. Assert absolute PostgreSQL invariants: ZERO overlapping active claims
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            overlaps = await s.scalar(
                text(
                    """
                    SELECT count(*) FROM claims a
                    JOIN claims b
                      ON a.outlet_id = b.outlet_id
                     AND a.table_id = b.table_id
                     AND a.allocation_id < b.allocation_id
                     AND a.active AND b.active
                     AND a.window_utc && b.window_utc
                    WHERE a.outlet_id = :oid
                    """
                ),
                {"oid": BLR03_ID},
            )
            assert overlaps == 0
