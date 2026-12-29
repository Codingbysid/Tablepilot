"""R7.6 Authoritative Compatible-FIFO queue enforcement & priority override tests."""
from __future__ import annotations

from uuid import uuid4

import pytest

from app.scripts.seed_demo import BLR01_ID, BLR01_TABLES

pytestmark = pytest.mark.asyncio
ROOT = f"/v1/outlets/{BLR01_ID}"


async def _login(c, role="host"):
    c.cookies.clear()
    r = await c.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": role})
    assert r.status_code == 200, r.text
    c.cookies.clear()
    c.headers.update({"Authorization": "Bearer " + r.json()["session_token"]})


async def _clock(c, utc):
    r = await c.post(ROOT + "/demo-clock", json={"set_time_utc": f"2027-01-09T{utc}:00Z"})
    assert r.is_success, r.text


async def _cmd(c, action, **payload):
    return await c.post(
        ROOT + "/actions",
        headers={"Idempotency-Key": str(uuid4())},
        json={"action": action, "payload": payload},
    )


async def test_r7_6_equal_party_cannot_jump_queue_on_seat_or_offer(client):
    await _login(client, "host")
    older = await _cmd(client, "staff_join_queue", party_size=2, guest_display_name="Older Two")
    assert older.status_code == 201
    await _clock(client, "14:01")
    newer = await _cmd(client, "staff_join_queue", party_size=2, guest_display_name="Newer Two")
    assert newer.status_code == 201

    # Direct seat_queue blocked
    seat_res = await _cmd(
        client,
        "seat_queue",
        queue_entry_id=newer.json()["id"],
        table_id=str(BLR01_TABLES["T1"]),
    )
    assert seat_res.status_code == 409, seat_res.text
    err = seat_res.json()["error"]
    assert err["code"] == "QUEUE_PRIORITY_VIOLATION"
    assert err["details"]["override_required"] is True
    assert err["details"]["displaced_parties"][0]["queue_entry_id"] == older.json()["id"]

    # issue_offer also blocked
    offer_res = await _cmd(
        client,
        "issue_offer",
        queue_entry_id=newer.json()["id"],
        table_id=str(BLR01_TABLES["T1"]),
    )
    assert offer_res.status_code == 409
    assert offer_res.json()["error"]["code"] == "QUEUE_PRIORITY_VIOLATION"

    # Walk-in also blocked while Older Two is waiting for T1
    walkin_res = await _cmd(
        client,
        "seat_walkin",
        party_size=2,
        table_id=str(BLR01_TABLES["T1"]),
    )
    assert walkin_res.status_code == 409
    assert walkin_res.json()["error"]["code"] == "QUEUE_PRIORITY_VIOLATION"


async def test_r7_6_compatible_fifo_allows_smaller_party_when_larger_cannot_use_table(client):
    await _login(client, "host")
    big = await _cmd(client, "staff_join_queue", party_size=6, guest_display_name="Earlier Six")
    assert big.status_code == 201
    await _clock(client, "14:01")
    small = await _cmd(client, "staff_join_queue", party_size=2, guest_display_name="Later Two")
    assert small.status_code == 201

    # T1 has 2 seats -> Earlier Six cannot use it -> Later Two seats cleanly
    res = await _cmd(
        client,
        "seat_queue",
        queue_entry_id=small.json()["id"],
        table_id=str(BLR01_TABLES["T1"]),
    )
    assert res.status_code == 200, res.text
    assert res.json()["table_label"] == "T1"


async def test_r7_6_priority_override_requires_manager_and_reason_and_respects_hard_constraints(client):
    await _login(client, "host")
    older = await _cmd(client, "staff_join_queue", party_size=2, guest_display_name="Older Two")
    assert older.status_code == 201
    await _clock(client, "14:01")
    newer = await _cmd(client, "staff_join_queue", party_size=2, guest_display_name="Newer Two")
    assert newer.status_code == 201

    # Host cannot self-override
    host_ov = await _cmd(
        client,
        "seat_queue",
        queue_entry_id=newer.json()["id"],
        table_id=str(BLR01_TABLES["T1"]),
        override_priority=True,
        override_reason="VIP guest",
    )
    assert host_ov.status_code == 403
    assert host_ov.json()["error"]["code"] == "OVERRIDE_FORBIDDEN"

    # Manager without reason rejected
    await _login(client, "manager")
    no_reason = await _cmd(
        client,
        "seat_queue",
        queue_entry_id=newer.json()["id"],
        table_id=str(BLR01_TABLES["T1"]),
        override_priority=True,
    )
    assert no_reason.status_code == 422
    assert no_reason.json()["error"]["code"] == "REASON_REQUIRED"

    # Manager override still CANNOT bypass protected T2
    protected = await _cmd(
        client,
        "seat_walkin",
        party_size=4,
        table_id=str(BLR01_TABLES["T2"]),
        override_priority=True,
        override_reason="Trying to bypass protected reservation",
    )
    assert protected.status_code == 409
    assert protected.json()["error"]["code"] == "TABLE_NOT_SAFE_TO_SEAT"

    # Manager with valid reason succeeds on T1
    ok = await _cmd(
        client,
        "seat_queue",
        queue_entry_id=newer.json()["id"],
        table_id=str(BLR01_TABLES["T1"]),
        override_priority=True,
        override_reason="Older party stepped away for 10 min",
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["table_label"] == "T1"
