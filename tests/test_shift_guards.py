"""Integration checks for the restaurant audit against disposable PostgreSQL."""
from uuid import uuid4

import pytest

from app.scripts.seed_blr03 import BLR03_ID
from app.scripts.seed_demo import BLR01_BOOKING_T2_ID, BLR01_ID, BLR01_TABLES

pytestmark = pytest.mark.asyncio
ROOT = f"/v1/outlets/{BLR01_ID}"
STAFF = f"/v1/outlets/{BLR03_ID}/staff-coordination"
T1 = str(BLR01_TABLES["T1"])


async def login(client, outlet="BLR-01", role="host"):
    client.headers["Origin"] = "http://localhost:3000"
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet, "role": role})
    assert r.status_code == 200, r.text


async def act(client, action, root=ROOT, **payload):
    return await client.post(
        root + "/actions",
        headers={"Idempotency-Key": str(uuid4())},
        json={"action": action, "payload": payload},
    )


async def join(client, offer=False):
    await login(client)
    r = await act(client, "staff_join_queue", party_size=2)
    assert r.status_code == 201, r.text
    q = r.json()["id"]
    if offer:
        r = await act(client, "issue_offer", queue_entry_id=q, table_id=T1)
        assert r.status_code == 201, r.text
    return q


@pytest.mark.parametrize("action", ["queue_close_left", "queue_escalate"])
async def test_return_inventory(client, action):
    q = await join(client, offer=True)
    result = await act(client, action, queue_entry_id=q, reason="Party left the entrance")
    assert result.is_success, result.text
    next_party = await act(client, "staff_join_queue", party_size=2)
    result = await act(client, "issue_offer", queue_entry_id=next_party.json()["id"], table_id=T1)
    assert result.status_code == 201, result.text


@pytest.mark.parametrize("action", ["queue_close_left", "queue_escalate"])
async def test_stale_seat_cannot_revive_party(client, action):
    q = await join(client)
    result = await act(client, action, queue_entry_id=q, reason="Host review")
    assert result.is_success, result.text
    result = await act(client, "seat_queue", queue_entry_id=q, table_id=T1)
    assert result.status_code == 409, result.text


async def test_requeue_must_require_review(client):
    q = await join(client)
    result = await act(client, "queue_requeue", queue_entry_id=q)
    assert result.status_code == 409, result.text


async def test_offer_cannot_silently_change_size(client):
    q = await join(client, offer=True)
    result = await act(client, "queue_update", queue_entry_id=q, party_size=6)
    assert result.status_code == 409, result.text


async def test_early_direct_seating(client):
    await login(client)
    # 19:30 clock, booking at 20:00, check-in opens at 19:45
    for action in ("check_in", "seat_booking"):
        r = await act(client, action, booking_id=str(BLR01_BOOKING_T2_ID))
        assert r.status_code == 409, r.text


async def test_transfer_must_still_be_recommended(client):
    await login(client, "BLR-03", "manager")
    current = (await client.get(STAFF)).json()
    donor = next(r for r in current["roster"] if r["staff_user_id"] == "blr03-server-garden")
    proposed = {m["to_section"] for m in current["proposed_moves"] if m["from_section"] == "GARDEN"}
    target = next(s["section_code"] for s in current["sections"]
                  if s["section_code"] != "GARDEN" and s["section_code"] not in proposed)
    r = await act(client, "approve_transfer", STAFF, from_section="GARDEN",
                  to_section=target, staff_user_id=donor["staff_user_id"])
    assert r.status_code == 409, r.text
    after = (await client.get(STAFF)).json()
    assert after["roster"] == current["roster"]


async def test_table_labels_match_action_ids(client):
    await login(client, "BLR-03")
    root = f"/v1/outlets/{BLR03_ID}"
    rows = (await client.get(root + "/floor")).json()["tables"]
    actual = {r["id"]: r["label"] for r in rows}
    rec = (await client.get(root + "/recommendations?party_size=4")).json()
    assert len(rec["compatible_table_ids"]) > 1
    assert [actual[k] for k in rec["compatible_table_ids"]] == rec["compatible_table_labels"]


async def test_acknowledged_offer_is_released(client):
    q = await join(client, offer=True)
    for action in ("queue_acknowledge", "queue_close_left"):
        result = await act(client, action, queue_entry_id=q)
        assert result.is_success, result.text
    result = await act(client, "seat_walkin", party_size=2, table_id=T1)
    assert result.is_success, result.text


async def test_early_seat_at_boundary(client):
    await login(client)
    r = await client.post(ROOT + "/demo-clock", json={"set_time_utc": "2027-01-09T14:15:00+00:00"})
    assert r.is_success, r.text
    r = await act(client, "seat_booking", booking_id=str(BLR01_BOOKING_T2_ID))
    assert r.status_code == 200, r.text


async def test_approve_live_transfer_once(client, test_engine):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.adapters.db import set_system_bypass

    await login(client, "BLR-03", "manager")
    async with AsyncSession(test_engine) as db, db.begin():
        await set_system_bypass(db)
        await db.execute(text("UPDATE policies SET points_per_server=100 WHERE outlet_id=:id"),
                         {"id": BLR03_ID})
        await db.execute(text("""
            UPDATE sections SET min_coverage = CASE WHEN code='MAIN' THEN 3 ELSE 1 END
            WHERE outlet_id=:id
        """), {"id": BLR03_ID})
    snapshot = (await client.get(STAFF)).json()
    move = snapshot["proposed_moves"][0]
    assert move["to_section"] == "MAIN"
    payload = {k: move[k] for k in ("from_section", "to_section")}
    result = await act(client, "approve_transfer", STAFF, **payload)
    assert result.status_code == 200, result.text
    assert result.json()["to_section"] == "MAIN"
    repeat = await act(client, "approve_transfer", STAFF, **payload)
    assert repeat.status_code == 409, repeat.text


async def test_stale_queue_editor_cannot_overwrite_later_changes(client):
    q = await join(client)
    first = await act(client, "queue_update", queue_entry_id=q, party_size=3)
    assert first.status_code == 200, first.text
    stale = await client.post(
        ROOT + "/actions",
        headers={"Idempotency-Key": str(uuid4()), "If-Match": '"1"'},
        json={"action": "queue_update", "payload": {"queue_entry_id": q, "party_size": 5}},
    )
    assert stale.status_code == 409, stale.text
    rows = (await client.get(ROOT + "/floor")).json()["queue"]
    assert next(r for r in rows if r["id"] == q)["party_size"] == 3
