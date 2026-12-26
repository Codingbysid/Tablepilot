from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.main import create_app
from app.scripts.seed_demo import (
    BLR01_BOOKING_T2_ID,
    BLR01_BOOKING_T4_ID,
    BLR01_ID,
    BLR01_SESSION_T3_ID,
    BLR01_TABLES,
    BLR02_ID,
    DEMO_CLOCK_UTC,
)
from app.worker.runner import run_worker_once

IST = ZoneInfo("Asia/Kolkata")


def _ist_iso(hour: int, minute: int) -> str:
    return datetime(2027, 1, 9, hour, minute, 0, tzinfo=IST).astimezone(UTC).isoformat()


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_reference_demo_branch1_and_branch2(client: AsyncClient, test_engine: AsyncEngine) -> None:
    host_hdr = await _login(client, "BLR-01", "host")

    # 19:30: Walk-in of 4 joins QR queue -> 15–25 min wait, blocked from T2
    q_res = await client.post(
        "/v1/public/blr-01/queue",
        headers={"Idempotency-Key": f"ref-q-{uuid4()}"},
        json={"guest_display_name": "Priya Walkin", "party_size": 4},
    )
    assert q_res.status_code == 201
    q_data = q_res.json()
    qid = q_data["id"]
    q_tok = q_data["queue_token"]
    assert q_data["wait_low_minutes"] == 15
    assert q_data["wait_high_minutes"] == 25
    assert q_data["offer"] is None

    # Exchange guest queue token
    ex = await client.post("/v1/guest/sessions/exchange", json={"token": q_tok})
    g_hdr = {"Authorization": f"Bearer {ex.json()['guest_session_token']}"}

    # Recommendation explains T1_TOO_SMALL, T2_PROTECTED, T3_OCCUPIED, T4_PROTECTED
    rec = await client.get(f"/v1/outlets/{BLR01_ID}/recommendations", headers=host_hdr)
    assert rec.status_code == 200
    rec_body = rec.json()
    assert rec_body["action"] == "WAIT"
    assert rec_body["range_minutes"] == [15, 25]
    for code in ["T1_TOO_SMALL", "T2_PROTECTED", "T3_OCCUPIED", "T4_PROTECTED"]:
        assert code in rec_body["reasons"]

    # Attempt to seat walk-in at protected T2 -> REJECTED
    bad_seat = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"bad-t2-{uuid4()}"},
        json={"action": "seat_queue", "payload": {"queue_entry_id": qid, "table_id": str(BLR01_TABLES["T2"])}},
    )
    assert bad_seat.status_code == 409

    # 19:40: T3 departs (remains CLEANING, unavailable!)
    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"set_time_utc": _ist_iso(19, 40)},
    )
    dep = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"dep-t3-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    assert dep.status_code == 200
    assert dep.json()["physical_state"] == "CLEANING"

    # Attempt offer during cleaning -> REJECTED
    bad_offer = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"off-clean-{uuid4()}"},
        json={"action": "issue_offer", "payload": {"queue_entry_id": qid, "table_id": str(BLR01_TABLES["T3"])}},
    )
    assert bad_offer.status_code == 409

    # 19:45: Check in and seat T4 booking
    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"set_time_utc": _ist_iso(19, 45)},
    )
    ci4 = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"ci4-{uuid4()}"},
        json={"action": "check_in", "payload": {"booking_id": str(BLR01_BOOKING_T4_ID)}},
    )
    assert ci4.status_code == 200
    seat4 = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"seat4-{uuid4()}"},
        json={"action": "seat_booking", "payload": {"booking_id": str(BLR01_BOOKING_T4_ID)}},
    )
    assert seat4.status_code == 200

    # 19:50: Reset T3 and issue 5-minute offer
    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"set_time_utc": _ist_iso(19, 50)},
    )
    rst = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"rst-t3-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    assert rst.status_code == 200
    off = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"off-t3-{uuid4()}"},
        json={"action": "issue_offer", "payload": {"queue_entry_id": qid, "table_id": str(BLR01_TABLES["T3"])}},
    )
    assert off.status_code == 201

    # Guest acknowledges (does NOT mark seated, keeps same expiry)
    ack = await client.post(
        f"/v1/queue/{qid}/actions",
        headers={**g_hdr, "Idempotency-Key": f"ack-{uuid4()}"},
        json={"action": "acknowledge"},
    )
    assert ack.status_code == 200
    assert ack.json()["state"] == "OFFERED"
    assert ack.json()["offer"]["status"] == "ACKNOWLEDGED"

    # 19:52: Seat walk-in -> 22m wait, offer cannot be reused
    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"set_time_utc": _ist_iso(19, 52)},
    )
    seat_q = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"seat-q-{uuid4()}"},
        json={"action": "seat_queue", "payload": {"queue_entry_id": qid}},
    )
    assert seat_q.status_code == 200
    assert seat_q.json()["wait_minutes"] == 22

    # Reuse offer -> REJECTED
    reuse = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"reuse-{uuid4()}"},
        json={"action": "seat_queue", "payload": {"queue_entry_id": qid}},
    )
    assert reuse.status_code == 409

    # 20:00: Check in & seat step-free T2 booking -> 0 min delay
    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"set_time_utc": _ist_iso(20, 0)},
    )
    ci2 = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"ci2-{uuid4()}"},
        json={"action": "check_in", "payload": {"booking_id": str(BLR01_BOOKING_T2_ID)}},
    )
    assert ci2.status_code == 200
    seat2 = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"seat2-{uuid4()}"},
        json={"action": "seat_booking", "payload": {"booking_id": str(BLR01_BOOKING_T2_ID)}},
    )
    assert seat2.status_code == 200
    assert seat2.json()["reservation_delay_minutes"] == 0
    assert seat2.json()["table_label"] == "T2"

    # --- BRANCH 2: Reset & replay with T3 still occupied at 19:55 ---
    rst_fix = await client.post(f"/v1/outlets/{BLR01_ID}/demo-reset", headers=host_hdr)
    assert rst_fix.status_code == 200
    q2_res = await client.post(
        "/v1/public/blr-01/queue",
        headers={"Idempotency-Key": f"b2-q-{uuid4()}"},
        json={"guest_display_name": "Branch2 Party", "party_size": 4},
    )
    assert q2_res.status_code == 201
    q2_id = q2_res.json()["id"]
    ex2 = await client.post("/v1/guest/sessions/exchange", json={"token": q2_res.json()["queue_token"]})
    g2_hdr = {"Authorization": f"Bearer {ex2.json()['guest_session_token']}"}

    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"set_time_utc": _ist_iso(19, 55)},
    )
    g2_view = await client.get(f"/v1/queue/{q2_id}", headers=g2_hdr)
    assert g2_view.status_code == 200
    assert g2_view.json()["estimate_status"] == "HOST_CHECKING"
    assert g2_view.json()["offer"] is None

    floor_b2 = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_hdr)
    assert floor_b2.status_code == 200
    alert_types = {a["type"] for a in floor_b2.json()["alerts"]}
    assert "OVERRUN" in alert_types
    t2 = next(t for t in floor_b2.json()["tables"] if t["label"] == "T2")
    assert t2["physical_state"] == "READY"
    assert t2["next_commitment"]["reference_code"] == "BLR01-STEP4"


@pytest.mark.asyncio
async def test_a03_concurrent_offers_ack_and_expiry_to_review(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    # Reset T3 so it is READY and compatible for a party of 4
    await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"dep-a03-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"rst-a03-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}},
    )
    # Two walk-in parties of 4 join queue
    q1 = (
        await client.post(
            "/v1/public/blr-01/queue",
            headers={"Idempotency-Key": f"a03-q1-{uuid4()}"},
            json={"guest_display_name": "Guest A", "party_size": 4},
        )
    ).json()
    q2 = (
        await client.post(
            "/v1/public/blr-01/queue",
            headers={"Idempotency-Key": f"a03-q2-{uuid4()}"},
            json={"guest_display_name": "Guest B", "party_size": 4},
        )
    ).json()

    app = create_app()
    transport = ASGITransport(app=app)

    async def offer_for(qid: str) -> int:
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            r = await ac.post(
                f"/v1/outlets/{BLR01_ID}/actions",
                headers={**host_hdr, "Idempotency-Key": f"off-{uuid4()}"},
                json={"action": "issue_offer", "payload": {"queue_entry_id": qid, "table_id": str(BLR01_TABLES["T3"])}},
            )
            return r.status_code

    statuses = await asyncio.gather(offer_for(q1["id"]), offer_for(q2["id"]))
    assert sorted(statuses) == [201, 409]

    winner = q1 if statuses[0] == 201 else q2
    ex = await client.post("/v1/guest/sessions/exchange", json={"token": winner["queue_token"]})
    g_hdr = {"Authorization": f"Bearer {ex.json()['guest_session_token']}"}
    ack = await client.post(
        f"/v1/queue/{winner['id']}/actions",
        headers={**g_hdr, "Idempotency-Key": f"ack-a03-{uuid4()}"},
        json={"action": "acknowledge"},
    )
    assert ack.status_code == 200
    assert ack.json()["offer"]["status"] == "ACKNOWLEDGED"

    # Advance 5 minutes without seating -> worker sweeps ACKNOWLEDGED offer to EXPIRED, queue -> REVIEW
    await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host_hdr,
        json={"set_time_utc": (DEMO_CLOCK_UTC + timedelta(minutes=5)).isoformat()},
    )
    async with AsyncSession(test_engine) as s:
        await run_worker_once(s)

    after = await client.get(f"/v1/queue/{winner['id']}", headers=g_hdr)
    assert after.status_code == 200
    assert after.json()["state"] == "REVIEW"
    assert after.json()["review_reason"] == "OFFER_EXPIRED"

    # Verify claims released
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            active_off_claims = await s.scalar(
                text("SELECT count(*) FROM claims WHERE outlet_id = :oid AND owner_type = 'OFFER' AND active = true"),
                {"oid": BLR01_ID},
            )
            assert active_off_claims == 0


@pytest.mark.asyncio
async def test_a04_floor_editor_validation_and_server_section_scope(client: AsyncClient) -> None:
    mgr_hdr = await _login(client, "BLR-01", "manager")

    # Reject duplicate table labels
    dup = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr_hdr, "Idempotency-Key": f"dup-{uuid4()}"},
        json={
            "sections": [{"code": "MAIN", "name": "Main"}],
            "tables": [
                {"label": "T1", "section_code": "MAIN", "seats": 4},
                {"label": "T1", "section_code": "MAIN", "seats": 4},
            ],
            "combinations": [],
        },
    )
    assert dup.status_code == 422
    assert dup.json()["error"]["code"] == "DUPLICATE_TABLE_LABEL"

    # Reject draft removing protected T2 table on publish
    rem = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr_hdr, "Idempotency-Key": f"rem-{uuid4()}"},
        json={
            "sections": [{"code": "MAIN", "name": "Main"}],
            "tables": [
                {"physical_table_id": str(BLR01_TABLES["T1"]), "label": "T1", "section_code": "MAIN", "seats": 2}
            ],
            "combinations": [],
        },
    )
    assert rem.status_code == 200
    pub = await client.post(
        f"/v1/outlets/{BLR01_ID}/publish",
        headers={**mgr_hdr, "Idempotency-Key": f"pub-{uuid4()}"},
    )
    assert pub.status_code == 409
    assert pub.json()["error"]["code"] == "FLOOR_PUBLISH_STRANDS_CLAIMS"

    # Server sees ONLY MAIN section and NO guest directory / bookings
    srv_hdr = await _login(client, "BLR-01", "server")
    srv_floor = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=srv_hdr)
    assert srv_floor.status_code == 200
    labels = {t["label"] for t in srv_floor.json()["tables"]}
    assert "T1" in labels and "T4" not in labels
    assert srv_floor.json()["bookings"] == []


@pytest.mark.asyncio
async def test_a05_a06_payment_move_overrun_noshow_revocation_and_blr02_isolation(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    srv_hdr = await _login(client, "BLR-01", "server")
    mgr_hdr = await _login(client, "BLR-01", "manager")

    # Payment stage NEVER marks T3 ready
    pay = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**srv_hdr, "Idempotency-Key": f"pay-{uuid4()}"},
        json={"action": "update_meal_stage", "payload": {"session_id": str(BLR01_SESSION_T3_ID), "meal_stage": "PAYMENT"}},
    )
    assert pay.status_code == 200
    assert pay.json()["table_ready"] is False

    # Stale If-Match move fails
    stale_move = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"stale-mv-{uuid4()}", "If-Match": '"999"'},
        json={
            "action": "move_party",
            "payload": {"session_id": str(BLR01_SESSION_T3_ID), "destination_table_id": str(BLR01_TABLES["T1"])},
        },
    )
    assert stale_move.status_code == 409

    # No-show before 10m grace fails
    early_ns = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_hdr, "Idempotency-Key": f"early-ns-{uuid4()}"},
        json={"action": "mark_no_show", "payload": {"booking_id": str(BLR01_BOOKING_T4_ID)}},
    )
    assert early_ns.status_code == 409
    assert early_ns.json()["error"]["code"] == "GRACE_PERIOD_ACTIVE"

    # Emergency closure flags booking but NEVER erases it
    em = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**mgr_hdr, "Idempotency-Key": f"em-{uuid4()}"},
        json={"action": "emergency_closure", "payload": {"table_id": str(BLR01_TABLES["T2"]), "reason": "Pipe leak"}},
    )
    assert em.status_code == 201
    assert em.json()["bookings_preserved"] is True
    assert "BLR01-STEP4" in em.json()["impacted_bookings"]

    # Revoke server membership -> immediate 403 (clear cookie jar so Authorization header is tested)
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            await s.execute(
                text("UPDATE memberships SET active = false WHERE outlet_id = :oid AND role = 'server'"),
                {"oid": BLR01_ID},
            )
    client.cookies.clear()
    revoked_call = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=srv_hdr)
    assert revoked_call.status_code == 403

    # BLR-02 isolation: sees ZERO BLR-01 names/bookings/queue/floor
    b2_hdr = await _login(client, "BLR-02", "host")
    b2_floor = await client.get(f"/v1/outlets/{BLR02_ID}/floor", headers=b2_hdr)
    assert b2_floor.status_code == 200
    assert "Ananya Rao" not in str(b2_floor.json())
    assert "BLR01-STEP4" not in str(b2_floor.json())
    cross_floor = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=b2_hdr)
    assert cross_floor.status_code == 403
