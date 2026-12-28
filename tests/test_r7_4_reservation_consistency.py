"""R7.4 Multi-host reservation consistency & stale command protection tests."""
from __future__ import annotations

from uuid import uuid4

import pytest

from app.scripts.seed_demo import BLR01_BOOKING_T2_ID, BLR01_ID, BLR02_ID

pytestmark = pytest.mark.asyncio
ROOT = f"/v1/outlets/{BLR01_ID}"
BID = str(BLR01_BOOKING_T2_ID)


async def _login(c, outlet_code="BLR-01", role="host"):
    c.cookies.clear()
    r = await c.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    c.cookies.clear()
    c.headers.update({"Authorization": "Bearer " + r.json()["session_token"]})


async def _clock(c, utc):
    r = await c.post(ROOT + "/demo-clock", json={"set_time_utc": f"2027-01-09T{utc}:00Z"})
    assert r.is_success, r.text


async def _row(c, bid=BID):
    r = await c.get(ROOT + "/reservations?date=2027-01-09")
    assert r.is_success, r.text
    return next(x for x in r.json()["reservations"] if x["id"] == bid)


async def _cmd(c, action, version=None, key=None, **payload):
    headers = {"Idempotency-Key": key or str(uuid4())}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    return await c.post(ROOT + "/actions", headers=headers, json={"action": action, "payload": payload})


@pytest.mark.parametrize(
    "operation",
    ["cancel_staff_booking", "seat_booking", "check_in", "mark_no_show", "modify_staff_booking"],
)
async def test_r7_4_stale_version_rejected_without_mutation(client, operation):
    await _login(client)
    old = await _row(client)
    edit = await _cmd(client, "modify_staff_booking", old["version"], booking_id=BID, party_size=3)
    assert edit.is_success, edit.text

    await _clock(client, "14:45" if operation == "mark_no_show" else "14:28")
    before = await _row(client)
    assert before["version"] > old["version"]

    extra = {"party_size": 2} if operation == "modify_staff_booking" else {}
    res = await _cmd(client, operation, old["version"], booking_id=BID, **extra)
    assert res.status_code == 409, (operation, res.status_code, res.text)
    err = res.json()["error"]
    assert err["code"] == "RESERVATION_VERSION_CONFLICT"
    assert err["details"]["expected_version"] == old["version"]
    assert err["details"]["current_version"] == before["version"]
    assert err["details"]["refresh_required"] is True

    after = await _row(client)
    for k in ("version", "party_size", "status", "assigned_table_labels"):
        assert after[k] == before[k]


async def test_r7_4_checkin_then_stale_cancel_and_noshow_rejected(client):
    await _login(client)
    old = await _row(client)
    await _clock(client, "14:28")
    ci = await _cmd(client, "check_in", old["version"], booking_id=BID)
    assert ci.is_success, ci.text

    stale_cancel = await _cmd(client, "cancel_staff_booking", old["version"], booking_id=BID)
    assert stale_cancel.status_code == 409
    assert stale_cancel.json()["error"]["code"] == "RESERVATION_VERSION_CONFLICT"

    stale_ns = await _cmd(client, "mark_no_show", old["version"], booking_id=BID)
    assert stale_ns.status_code == 409
    assert (await _row(client))["status"] == "CHECKED_IN"


async def test_r7_4_idempotent_replay_and_key_reuse(client):
    await _login(client)
    old = await _row(client)
    key = str(uuid4())
    r1 = await _cmd(client, "modify_staff_booking", old["version"], key=key, booking_id=BID, party_size=3)
    assert r1.status_code == 200
    # Identical replay returns original committed result
    r2 = await _cmd(client, "modify_staff_booking", old["version"], key=key, booking_id=BID, party_size=3)
    assert r2.status_code == 200
    assert r2.json() == r1.json()
    # Same key with different payload fails 409 KEY_REUSED
    r3 = await _cmd(client, "modify_staff_booking", old["version"], key=key, booking_id=BID, party_size=2)
    assert r3.status_code == 409
    assert r3.json()["error"]["code"] == "KEY_REUSED"


async def test_r7_4_cross_outlet_isolation_on_stale_command(client):
    await _login(client, outlet_code="BLR-02", role="host")
    res = await client.post(
        f"/v1/outlets/{BLR02_ID}/actions",
        headers={"Idempotency-Key": str(uuid4()), "If-Match": '"1"'},
        json={"action": "cancel_staff_booking", "payload": {"booking_id": BID}},
    )
    assert res.status_code == 404
