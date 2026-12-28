"""R7.5 Reservation lifecycle, conflict resolution & time-validation tests."""
from __future__ import annotations

from uuid import uuid4

import pytest

from app.scripts.seed_demo import BLR01_BOOKING_T2_ID, BLR01_ID

pytestmark = pytest.mark.asyncio
ROOT = f"/v1/outlets/{BLR01_ID}"
BID = str(BLR01_BOOKING_T2_ID)


async def _login(c, role="host"):
    c.cookies.clear()
    r = await c.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": role})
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


async def _cmd(c, action, version=None, **payload):
    headers = {"Idempotency-Key": str(uuid4())}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    return await c.post(ROOT + "/actions", headers=headers, json={"action": action, "payload": payload})


async def test_r7_5_no_show_cannot_be_overwritten_by_cancel(client):
    await _login(client)
    await _clock(client, "14:41")
    ns = await _cmd(client, "mark_no_show", 1, booking_id=BID)
    assert ns.is_success, ns.text
    r = await _row(client)
    assert r["status"] == "NO_SHOW"

    cancel = await _cmd(client, "cancel_staff_booking", r["version"], booking_id=BID)
    assert cancel.status_code == 409, cancel.text
    assert cancel.json()["error"]["code"] == "INVALID_STATE"
    assert (await _row(client))["status"] == "NO_SHOW"


async def test_r7_5_elapsed_creation_and_reschedule_rejected(client):
    await _login(client)
    # Demo clock is 19:30 IST (14:00Z). 18:00 IST (12:30Z) ended at 19:25 IST (13:55Z).
    create_past = await _cmd(
        client,
        "staff_booking",
        guest_display_name="Past Guest",
        start_utc="2027-01-09T12:30:00Z",
        party_size=2,
    )
    assert create_past.status_code == 422, create_past.text
    assert create_past.json()["error"]["code"] == "ELAPSED_BOOKING_WINDOW"

    original = await _row(client)
    move_past = await _cmd(
        client,
        "modify_staff_booking",
        original["version"],
        booking_id=BID,
        start_utc="2027-01-09T12:30:00Z",
    )
    assert move_past.status_code == 422, move_past.text
    assert move_past.json()["error"]["code"] == "ELAPSED_BOOKING_WINDOW"
    after = await _row(client)
    assert after["scheduled_start_utc"] == original["scheduled_start_utc"]
    assert after["version"] == original["version"]


async def test_r7_5_needs_review_edit_resolves_to_confirmed_and_allows_checkin(client):
    await _login(client)
    r = await _cmd(
        client,
        "staff_booking",
        guest_display_name="Audit Conflict",
        start_utc="2027-01-09T14:30:00Z",
        party_size=4,
        source="EXTERNAL",
        external_provider="phone",
        external_ref="Audit-R75",
        already_promised=True,
        required_features=["step_free"],
    )
    assert r.status_code == 202 and r.json()["status"] == "NEEDS_REVIEW"
    rid = r.json()["id"]
    before = await _row(client, rid)

    edit = await _cmd(
        client,
        "modify_staff_booking",
        before["version"],
        booking_id=rid,
        start_utc="2027-01-09T16:00:00Z",
    )
    assert edit.status_code == 200, edit.text
    changed = await _row(client, rid)
    assert changed["status"] == "CONFIRMED"
    assert changed["assigned_table_labels"] == ["T2"]

    await _clock(client, "15:55")
    ci = await _cmd(client, "check_in", changed["version"], booking_id=rid)
    assert ci.status_code == 200, ci.text
    assert (await _row(client, rid))["status"] == "CHECKED_IN"


async def test_r7_5_checked_in_rescheduled_to_future_resets_to_confirmed(client):
    await _login(client)
    await _clock(client, "14:25")
    ci = await _cmd(client, "check_in", 1, booking_id=BID)
    assert ci.status_code == 200, ci.text
    checked = await _row(client)
    assert checked["status"] == "CHECKED_IN"

    # Move 20:00 IST booking to 21:30 IST (16:00Z) while clock is 19:55 IST (14:25Z)
    moved = await _cmd(
        client,
        "modify_staff_booking",
        checked["version"],
        booking_id=BID,
        start_utc="2027-01-09T16:00:00Z",
    )
    assert moved.status_code == 200, moved.text
    after = await _row(client)
    assert after["status"] == "CONFIRMED"
