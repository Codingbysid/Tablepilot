"""R8 Command Centre, Atomic Reassignment Swap, Alert States, End-of-Service & RLS Tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.scripts.seed_demo import BLR01_ID, BLR01_TABLES, BLR02_ID

pytestmark = pytest.mark.asyncio


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


async def test_r8_command_centre_alert_states_and_eos_no_auto_cancel(client: AsyncClient) -> None:
    mgr = await _login(client, "BLR-01", "manager")
    cc = await client.get(f"/v1/outlets/{BLR01_ID}/command-centre", headers=mgr)
    assert cc.status_code == 200, cc.text
    data = cc.json()
    assert "risk_assessments" in data
    assert "priority_buckets" in data
    assert "end_of_service" in data
    assert data["pilot_mode"] == "DEMO"
    assert data["is_synthetic"] is True

    # Alert acknowledge & snooze persist WITHOUT hiding active condition
    ak = await client.post(
        f"/v1/outlets/{BLR01_ID}/alerts/overrun:test-1/state",
        headers=mgr,
        json={"action": "acknowledge", "note": "Server notified"},
    )
    assert ak.status_code == 200, ak.text
    assert ak.json()["status"] == "ACKNOWLEDGED"

    sn = await client.post(
        f"/v1/outlets/{BLR01_ID}/alerts/overrun:test-1/state",
        headers=mgr,
        json={"action": "snooze", "snooze_minutes": 10},
    )
    assert sn.status_code == 200, sn.text
    assert sn.json()["status"] == "SNOOZED"

    # End-of-service review + closeout NEVER auto-cancels open bookings
    eos_before = await client.get(f"/v1/outlets/{BLR01_ID}/end-of-service", headers=mgr)
    assert eos_before.status_code == 200, eos_before.text
    open_before = eos_before.json()["counts"]["unresolved_reservations"]
    assert open_before > 0

    closed = await client.post(
        f"/v1/outlets/{BLR01_ID}/end-of-service/close",
        headers=mgr,
        json={"notes": "Shift handover recorded"},
    )
    assert closed.status_code == 200, closed.text
    eos_after = await client.get(f"/v1/outlets/{BLR01_ID}/end-of-service", headers=mgr)
    assert eos_after.json()["counts"]["unresolved_reservations"] == open_before
    assert len(eos_after.json()["recent_reconciliations"]) >= 1

    # Cross-outlet RLS isolation: BLR-01 manager cannot read BLR-02 command centre
    cross = await client.get(f"/v1/outlets/{BLR02_ID}/command-centre", headers=mgr)
    assert cross.status_code == 403


async def test_r8_atomic_reassignment_swap_role_and_version_conflict(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host = await _login(client, "BLR-01", "host")
    mgr = await _login(client, "BLR-01", "manager")

    # Fetch two upcoming BLR-01 bookings or insert clean test bookings inside BLR-01
    async with test_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        now = datetime(2027, 1, 9, 14, 0, tzinfo=UTC)
        t1, t3 = BLR01_TABLES["T1"], BLR01_TABLES["T3"]
        b1_id, b2_id = uuid4(), uuid4()
        a1_id, a2_id = uuid4(), uuid4()
        st1, en1 = now + timedelta(hours=3), now + timedelta(hours=4, minutes=25)
        st2, en2 = now + timedelta(hours=3, minutes=15), now + timedelta(hours=4, minutes=40)
        for bid, aid, ref, tid, st, en in (
            (b1_id, a1_id, "SWP-1", t1, st1, en1),
            (b2_id, a2_id, "SWP-2", t3, st2, en2),
        ):
            await conn.execute(
                text(
                    """
                    INSERT INTO bookings (
                        id, outlet_id, reference_code, guest_display_name, party_size,
                        source, service_date, status, scheduled_start_utc, scheduled_end_utc,
                        required_features, optional_preferences, policy_snapshot,
                        active_allocation_id, needs_staff_review, version, created_at, updated_at
                    ) VALUES (
                        :bid, :oid, :ref, :gname, 2,
                        'WEB', '2027-01-09', 'CONFIRMED', :st, :en,
                        '[]'::jsonb, '[]'::jsonb, '{"version": 1, "dining_minutes": 75, "reset_minutes": 10}'::jsonb,
                        :aid, false, 1, :now, :now
                    )
                    """
                ),
                {"bid": bid, "oid": BLR01_ID, "ref": ref, "gname": f"Guest {ref}", "st": st, "en": en, "aid": aid, "now": now},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO claims (outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active, created_at)
                    VALUES (:oid, :aid, :tid, 'BOOKING', :bid, tstzrange(:st, :en, '[)'), true, :now)
                    """
                ),
                {"oid": BLR01_ID, "aid": aid, "tid": tid, "bid": bid, "st": st, "en": en, "now": now},
            )
        rec_id = uuid4()
        moves = [
            {
                "booking_id": str(b1_id), "reference_code": "SWP-1", "guest_display_name": "Guest SWP-1",
                "party_size": 2, "from_table_ids": [str(t1)], "from_labels": ["T1"],
                "to_table_ids": [str(t3)], "to_labels": ["T3"], "combination_id": None,
            },
            {
                "booking_id": str(b2_id), "reference_code": "SWP-2", "guest_display_name": "Guest SWP-2",
                "party_size": 2, "from_table_ids": [str(t3)], "from_labels": ["T3"],
                "to_table_ids": [str(t1)], "to_labels": ["T1"], "combination_id": None,
            },
        ]
        await conn.execute(
            text(
                """
                INSERT INTO reassignment_recommendations (
                    id, outlet_id, input_revision, trigger_booking_id, booking_versions,
                    proposed_moves, affected_queue_ids, delay_before_minutes, delay_after_minutes,
                    estimated_delay_reduction_minutes, evidence_mode, risk_level, explanation,
                    required_role, status, expires_at, created_at, updated_at
                ) VALUES (
                    :rid, :oid, 1, :tbid, CAST(:bvers AS jsonb),
                    CAST(:moves AS jsonb), '[]'::jsonb, 20, 0,
                    20, 'DETERMINISTIC_RULES', 'CRITICAL', 'Atomic 2-booking swap',
                    'manager', 'PENDING', :exp, :now, :now
                )
                """
            ),
            {
                "rid": rec_id, "oid": BLR01_ID, "tbid": b1_id,
                "bvers": json.dumps({str(b1_id): 1, str(b2_id): 1}),
                "moves": json.dumps(moves),
                "exp": now + timedelta(minutes=30), "now": now,
            },
        )

    # Host CANNOT apply a 2-booking swap
    denied = await client.post(
        f"/v1/outlets/{BLR01_ID}/reassignments/{rec_id}/apply",
        headers={**host, "Idempotency-Key": str(uuid4())},
        json={"note": "host attempt"},
    )
    assert denied.status_code == 403, denied.text

    # Manager applies swap atomically
    ok = await client.post(
        f"/v1/outlets/{BLR01_ID}/reassignments/{rec_id}/apply",
        headers={**mgr, "Idempotency-Key": str(uuid4())},
        json={"note": "Manager approved swap"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "ACCEPTED"
    assert len(ok.json()["updated_bookings"]) == 2

    # Verify both bookings bumped to version 2 and swapped tables cleanly
    async with test_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT b.reference_code, b.version, c.table_id
                    FROM bookings b
                    JOIN claims c ON c.outlet_id = b.outlet_id AND c.allocation_id = b.active_allocation_id AND c.active = true
                    WHERE b.outlet_id = :oid AND b.id IN (:b1, :b2)
                    ORDER BY b.reference_code
                    """
                ),
                {"oid": BLR01_ID, "b1": b1_id, "b2": b2_id},
            )
        ).mappings().all()
        assert len(rows) == 2
        assert rows[0]["reference_code"] == "SWP-1" and rows[0]["version"] == 2 and rows[0]["table_id"] == BLR01_TABLES["T3"]
        assert rows[1]["reference_code"] == "SWP-2" and rows[1]["version"] == 2 and rows[1]["table_id"] == BLR01_TABLES["T1"]

    # Now create a second stale swap recommendation where one booking has outdated version -> MUST rollback cleanly
    async with test_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        stale_rec_id = uuid4()
        await conn.execute(
            text(
                """
                INSERT INTO reassignment_recommendations (
                    id, outlet_id, input_revision, trigger_booking_id, booking_versions,
                    proposed_moves, affected_queue_ids, delay_before_minutes, delay_after_minutes,
                    estimated_delay_reduction_minutes, evidence_mode, risk_level, explanation,
                    required_role, status, expires_at, created_at, updated_at
                ) VALUES (
                    :rid, :oid, 1, :tbid, CAST(:bvers AS jsonb),
                    CAST(:moves AS jsonb), '[]'::jsonb, 15, 0,
                    15, 'DETERMINISTIC_RULES', 'AT_RISK', 'Stale swap',
                    'manager', 'PENDING', :exp, :now, :now
                )
                """
            ),
            {
                "rid": stale_rec_id, "oid": BLR01_ID, "tbid": b1_id,
                "bvers": json.dumps({str(b1_id): 2, str(b2_id): 1}),  # b2 is stale!
                "moves": json.dumps(moves),
                "exp": now + timedelta(minutes=30), "now": now,
            },
        )
    conflict = await client.post(
        f"/v1/outlets/{BLR01_ID}/reassignments/{stale_rec_id}/apply",
        headers={**mgr, "Idempotency-Key": str(uuid4())},
        json={},
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "RESERVATION_VERSION_CONFLICT"
    # Verify neither booking changed version
    async with test_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        vers = (
            await conn.execute(
                text("SELECT version FROM bookings WHERE outlet_id = :oid AND id IN (:b1, :b2)"),
                {"oid": BLR01_ID, "b1": b1_id, "b2": b2_id},
            )
        ).scalars().all()
        assert all(v == 2 for v in vers)
