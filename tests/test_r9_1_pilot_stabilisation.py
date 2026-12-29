"""R9.1 Restaurant Pilot Stabilisation regression suite (H-01, H-02, H-03, M-01, M-02, M-03)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.adapters.db import set_system_bypass, set_tenant_context
from app.adapters.sse import broker, notify_staff_revocation
from app.scripts.seed_demo import BLR01_BOOKING_T2_ID, BLR01_BOOKING_T4_ID, BLR01_ID, BLR01_TABLES

pytestmark = pytest.mark.asyncio
ROOT = f"/v1/outlets/{BLR01_ID}"


async def _login(c, outlet_code="BLR-01", role="manager"):
    c.cookies.clear()
    r = await c.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    c.cookies.clear()
    return {"Authorization": "Bearer " + r.json()["session_token"]}


async def test_r9_1_h01_csv_import_blocks_closed_service_confirmation(client, session_factory):
    """H-01: CSV imports must NOT confirm operational reservations when all services are closed."""
    mgr = await _login(client, "BLR-01", "manager")
    async with session_factory() as s:
        async with s.begin():
            await set_tenant_context(s, BLR01_ID)
            await s.execute(
                text("UPDATE services SET is_closed = true WHERE outlet_id = :oid"),
                {"oid": BLR01_ID},
            )
    try:
        csv_body = (
            "external_ref,source,guest_display_name,contact_value,date,time,party_size,status,section_preference,required_features,service_notes,table_label\n"
            "CLOSED-01,ZOMATO,Closed Day Guest,+919900000001,2027-01-09,21:30,2,CONFIRMED,,,,\n"
        )
        prev = await client.post(
            f"{ROOT}/reservations/imports/preview",
            headers=mgr,
            json={"csv_text": csv_body, "source_filename": "closed.csv"},
        )
        assert prev.status_code == 200, prev.text
        pdata = prev.json()
        assert pdata["counts"]["valid"] == 0, pdata
        assert pdata["counts"]["conflict"] == 1, pdata

        commit = await client.post(
            f"{ROOT}/reservations/imports/commit",
            headers={**mgr, "Idempotency-Key": f"r91-closed-{uuid4()}"},
            json={
                "csv_text": csv_body,
                "source_filename": "closed.csv",
            },
        )
        assert commit.status_code in (200, 201), commit.text
        cdata = commit.json()
        assert cdata["counts"]["confirmed"] == 0, cdata
        assert cdata["counts"]["needs_review"] == 1, cdata

        async with session_factory() as s:
            async with s.begin():
                await set_tenant_context(s, BLR01_ID)
                row = (
                    await s.execute(
                        text(
                            """
                            SELECT id, status, active_allocation_id
                            FROM bookings
                            WHERE outlet_id = :oid AND external_ref = 'CLOSED-01'
                            """
                        ),
                        {"oid": BLR01_ID},
                    )
                ).mappings().one()
                assert row["status"] == "NEEDS_REVIEW"
                assert row["active_allocation_id"] is None
                active_claims = await s.scalar(
                    text("SELECT count(*) FROM claims WHERE outlet_id = :oid AND owner_id = :bid AND active = true"),
                    {"oid": BLR01_ID, "bid": row["id"]},
                )
                assert int(active_claims or 0) == 0
    finally:
        async with session_factory() as s:
            async with s.begin():
                await set_tenant_context(s, BLR01_ID)
                await s.execute(
                    text("UPDATE services SET is_closed = false WHERE outlet_id = :oid"),
                    {"oid": BLR01_ID},
                )


async def test_r9_1_h02_stale_reassignment_persists_superseded(client, session_factory):
    """H-02: Rejected stale reassignment must durably persist status='SUPERSEDED'."""
    mgr = await _login(client, "BLR-01", "manager")
    rec_id = uuid4()
    moves = json.dumps(
        [
            {
                "booking_id": str(BLR01_BOOKING_T2_ID),
                "from_table_ids": [str(BLR01_TABLES["T2"])],
                "from_labels": ["T2"],
                "to_table_ids": [str(BLR01_TABLES["T1"])],
                "to_labels": ["T1"],
            }
        ]
    )
    async with session_factory() as s:
        async with s.begin():
            await set_tenant_context(s, BLR01_ID)
            await s.execute(
                text(
                    """
                    INSERT INTO reassignment_recommendations (
                        id, outlet_id, input_revision, trigger_booking_id,
                        booking_versions, proposed_moves,
                        delay_before_minutes, delay_after_minutes, estimated_delay_reduction_minutes,
                        evidence_mode, risk_level, explanation, required_role, status, expires_at
                    ) VALUES (
                        :rid, :oid, 1, :bid,
                        CAST(:bvers AS jsonb), CAST(:moves AS jsonb),
                        20, 0, 20,
                        'DETERMINISTIC_RULES', 'AT_RISK', 'Test stale swap', 'manager', 'PENDING',
                        now() + interval '100 years'
                    )
                    """
                ),
                {
                    "rid": rec_id,
                    "oid": BLR01_ID,
                    "bid": BLR01_BOOKING_T2_ID,
                    "bvers": f'{{"{BLR01_BOOKING_T2_ID}": 1, "{BLR01_BOOKING_T4_ID}": 1}}',
                    "moves": moves,
                },
            )

    # Bump BLR01_BOOKING_T2_ID from v1 -> v2
    edit = await client.post(
        f"{ROOT}/actions",
        headers={**mgr, "Idempotency-Key": f"r91-edit-{uuid4()}", "If-Match": '"1"'},
        json={"action": "modify_staff_booking", "payload": {"booking_id": str(BLR01_BOOKING_T2_ID), "party_size": 3}},
    )
    assert edit.status_code == 200, edit.text

    # Applying stale recommendation must fail 409 AND persist SUPERSEDED
    apply_res = await client.post(
        f"{ROOT}/reassignments/{rec_id}/apply",
        headers={**mgr, "Idempotency-Key": f"r91-apply-{uuid4()}"},
    )
    assert apply_res.status_code == 409, apply_res.text
    assert apply_res.json()["error"]["code"] == "RESERVATION_VERSION_CONFLICT"

    async with session_factory() as s:
        async with s.begin():
            await set_tenant_context(s, BLR01_ID)
            status = await s.scalar(
                text("SELECT status FROM reassignment_recommendations WHERE outlet_id = :oid AND id = :rid"),
                {"oid": BLR01_ID, "rid": rec_id},
            )
            assert status == "SUPERSEDED", f"Expected SUPERSEDED after 409, got {status}"


async def test_r9_1_h03_combined_visits_do_not_double_count_empirical_samples(client, session_factory):
    """H-03: 10 completed 2-table combined visits (20 table_sessions) must yield 10 samples (DETERMINISTIC_RULES)."""
    mgr = await _login(client, "BLR-01", "manager")
    base = datetime(2027, 1, 8, 12, 0, tzinfo=UTC)
    async with session_factory() as s:
        async with s.begin():
            await set_tenant_context(s, BLR01_ID)
            for i in range(10):
                vid = uuid4()
                seated = base + timedelta(minutes=i * 5)
                departed = seated + timedelta(minutes=60 + i * 3)
                reset = departed + timedelta(minutes=10)
                await s.execute(
                    text(
                        """
                        INSERT INTO visits (
                            id, outlet_id, visit_ref, source, party_size, service_date,
                            section_code, arrived_at, seated_at, departed_at, completed_at, status
                        ) VALUES (
                            :vid, :oid, :vref, 'WALK_IN', 6, '2027-01-08',
                            'MAIN', :s, :s, :d, :r, 'COMPLETED'
                        )
                        """
                    ),
                    {"vid": vid, "oid": BLR01_ID, "vref": f"CMB-{i}-{uuid4().hex[:6]}", "s": seated, "d": departed, "r": reset},
                )
                for tid in (BLR01_TABLES["T1"], BLR01_TABLES["T2"]):
                    await s.execute(
                        text(
                            """
                            INSERT INTO table_sessions (
                                id, outlet_id, table_id, visit_id, party_size, section_code,
                                meal_stage, seated_at, departed_at, reset_at, version
                            ) VALUES (
                                :sid, :oid, :tid, :vid, 6, 'MAIN',
                                'CLEANING', :s, :d, :r, 1
                            )
                            """
                        ),
                        {"sid": uuid4(), "oid": BLR01_ID, "tid": tid, "vid": vid, "s": seated, "d": departed, "r": reset},
                    )

    resp = await client.get(f"{ROOT}/command-centre", headers=mgr)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    for risk in body.get("risk_assessments", []):
        assert risk["evidence_mode"] == "DETERMINISTIC_RULES", risk


async def test_r9_1_m01_new_onboarding_defaults_to_shadow_mode(client, session_factory):
    """M-01: Newly onboarded restaurants must default to SHADOW pilot mode."""
    start = await client.post(
        "/v1/onboarding/start",
        json={
            "restaurant_name": "Shadow Test Group",
            "outlet_name": "Shadow Bistro",
            "address": "100 Feet Road, Indiranagar",
            "timezone": "Asia/Kolkata",
            "owner_user_id": f"owner_{uuid4().hex[:6]}",
            "owner_display_name": "Shadow Owner",
            "password": "StrongPassword123!",
        },
    )
    assert start.status_code in (200, 201), start.text
    assert start.json()["pilot_mode"] == "SHADOW"
    oid = start.json()["outlet_id"]
    async with session_factory() as s:
        async with s.begin():
            await set_system_bypass(s)
            row = (
                await s.execute(
                    text("SELECT pilot_mode, is_synthetic FROM outlets WHERE id = :oid"),
                    {"oid": oid},
                )
            ).mappings().one()
            assert row["pilot_mode"] == "SHADOW"
            assert row["is_synthetic"] is False


async def test_r9_1_m03_immediate_sse_revocation_signal():
    """M-03: notify_staff_revocation publishes revocation_check immediately to local SSE subscribers."""
    q = broker.subscribe(BLR01_ID)
    try:
        await notify_staff_revocation(BLR01_ID, "blr01-host")
        raw = await asyncio.wait_for(q.get(), timeout=1.0)
        msg = json.loads(raw)
        assert msg == {"type": "revocation_check", "user_id": "blr01-host"}
    finally:
        broker.unsubscribe(BLR01_ID, q)


@pytest.mark.parametrize(
    ("action", "payload"),
    [
        ("mark_departed", {}),
        ("reset_table", {"session_id": "not-a-uuid"}),
        ("check_in", {}),
        ("seat_booking", {"booking_id": "bad"}),
        ("seat_queue", {}),
        ("update_meal_stage", {"session_id": str(uuid4())}),
    ],
)
async def test_r9_1_m02_malformed_team_action_payload_returns_422_not_500(client, action, payload):
    """M-02: Missing/malformed action payloads must return 422 VALIDATION_ERROR, never 500."""
    mgr = await _login(client, "BLR-01", "manager")
    res = await client.post(
        f"{ROOT}/actions",
        headers={**mgr, "Idempotency-Key": f"r91-val-{uuid4()}"},
        json={"action": action, "payload": payload},
    )
    assert res.status_code == 422, (action, res.status_code, res.text)
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"
