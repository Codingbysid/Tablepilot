"""R9 Pilot Readiness: Pilot Modes, Shadow Mode Guards, CSV Import, Metrics Comparison & RLS."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.adapters.whatsapp import send_whatsapp_message
from app.scripts.seed_demo import BLR01_ID, BLR01_TABLES, BLR02_ID

pytestmark = pytest.mark.asyncio


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


async def test_r9_pilot_mode_owner_only_and_shadow_guards(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host = await _login(client, "BLR-01", "host")
    owner = await _login(client, "BLR-01", "owner")

    # Status shows synthetic DEMO baseline
    st = await client.get(f"/v1/outlets/{BLR01_ID}/pilot/status", headers=owner)
    assert st.status_code == 200, st.text
    assert st.json()["is_synthetic"] is True
    assert st.json()["pilot_mode"] == "DEMO"

    # Host cannot change pilot mode
    denied = await client.put(
        f"/v1/outlets/{BLR01_ID}/pilot/mode",
        headers={**host, "Idempotency-Key": str(uuid4())},
        json={"mode": "SHADOW", "reason": "host attempt"},
    )
    assert denied.status_code == 403

    # Owner switches BLR-01 to SHADOW mode
    sw = await client.put(
        f"/v1/outlets/{BLR01_ID}/pilot/mode",
        headers={**owner, "Idempotency-Key": str(uuid4())},
        json={"mode": "SHADOW", "reason": "Begin shadow pilot"},
    )
    assert sw.status_code == 200, sw.text
    assert sw.json()["pilot_mode"] == "SHADOW"

    # Shadow observation records cleanly
    obs = await client.post(
        f"/v1/outlets/{BLR01_ID}/pilot/shadow-observations",
        headers=host,
        json={
            "decision_type": "SEAT_RECOMMENDATION",
            "recommended": {"table": "T1"},
            "actual": {"table": "T3"},
            "notes": "Guest preferred quieter booth",
        },
    )
    assert obs.status_code == 201, obs.text

    # Outbound WhatsApp is SUPPRESSED in SHADOW mode
    async with test_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        from sqlalchemy.ext.asyncio import AsyncSession

        wa_res = await send_whatsapp_message(
            AsyncSession(bind=conn),
            outlet_id=BLR01_ID,
            thread_id="shadow-test",
            to_phone_e164="+919845000001",
            body="Your table is ready",
            delivery_key=f"shadow-{uuid4()}",
        )
        assert wa_res.delivered is False
        assert wa_res.status == "SUPPRESSED_SHADOW_MODE"

        # Seed a pending reassignment recommendation and verify apply is blocked in SHADOW mode
        now = datetime(2027, 1, 9, 14, 0, tzinfo=UTC)
        bk_id = await conn.scalar(
            text("SELECT id FROM bookings WHERE outlet_id = :oid AND status = 'CONFIRMED' LIMIT 1"),
            {"oid": BLR01_ID},
        )
        rec_id = uuid4()
        await conn.execute(
            text(
                """
                INSERT INTO reassignment_recommendations (
                    id, outlet_id, input_revision, trigger_booking_id, booking_versions,
                    proposed_moves, affected_queue_ids, delay_before_minutes, delay_after_minutes,
                    estimated_delay_reduction_minutes, evidence_mode, risk_level, explanation,
                    required_role, status, expires_at, created_at, updated_at
                ) VALUES (
                    :rid, :oid, 1, :bid, '{}'::jsonb,
                    CAST(:moves AS jsonb), '[]'::jsonb, 15, 0, 15,
                    'DETERMINISTIC_RULES', 'AT_RISK', 'Shadow test',
                    'host', 'PENDING', :exp, :now, :now
                )
                """
            ),
            {
                "rid": rec_id, "oid": BLR01_ID, "bid": bk_id,
                "moves": json.dumps([{"booking_id": str(bk_id), "from_table_ids": [], "from_labels": [], "to_table_ids": [str(BLR01_TABLES["T1"])], "to_labels": ["T1"]}]),
                "exp": now + timedelta(minutes=30), "now": now,
            },
        )

    blocked = await client.post(
        f"/v1/outlets/{BLR01_ID}/reassignments/{rec_id}/apply",
        headers={**owner, "Idempotency-Key": str(uuid4())},
        json={},
    )
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["error"]["code"] == "SHADOW_MODE_BLOCKED"


async def test_r9_csv_import_preview_commit_idempotency_needs_review_and_rls(
    client: AsyncClient,
) -> None:
    mgr = await _login(client, "BLR-01", "manager")
    csv_text = "\n".join(
        [
            "external_ref,source,guest_display_name,contact_value,date,time,party_size,status,section_preference,required_features,service_notes,table_label",
            "CSV-OK-1,PHONE,Ananya Rao,+919845011122,2027-01-09,21:30,2,CONFIRMED,,,Window,",
            "CSV-OK-1,PHONE,Ananya Rao Dup,+919845011122,2027-01-09,21:30,2,CONFIRMED,,,,",
            "CSV-REV-1,ZOMATO,Needs Review Party,,2027-01-09,21:30,4,CONFIRMED,,unsupported_feature,,",
            "CSV-BAD-1,WEB,,+919845000000,2027-01-09,21:30,2,CONFIRMED,,,,",
        ]
    )

    prev = await client.post(
        f"/v1/outlets/{BLR01_ID}/reservations/imports/preview",
        headers=mgr,
        json={"csv_text": csv_text, "source_filename": "blr01-test.csv"},
    )
    assert prev.status_code == 200, prev.text
    pc = prev.json()["counts"]
    assert pc["valid"] == 1
    assert pc["duplicate"] == 1
    assert pc["conflict"] == 1
    assert pc["invalid"] == 1

    # Commit with idempotency key
    ikey = f"r9-imp-{uuid4()}"
    c1 = await client.post(
        f"/v1/outlets/{BLR01_ID}/reservations/imports/commit",
        headers={**mgr, "Idempotency-Key": ikey},
        json={"csv_text": csv_text, "source_filename": "blr01-test.csv"},
    )
    assert c1.status_code == 200, c1.text
    assert c1.json()["status"] == "PARTIAL"
    assert c1.json()["counts"] == {"confirmed": 1, "needs_review": 1, "duplicate": 1, "invalid": 1}

    # Re-committing with same idempotency key replays safely (zero duplicates)
    c2 = await client.post(
        f"/v1/outlets/{BLR01_ID}/reservations/imports/commit",
        headers={**mgr, "Idempotency-Key": ikey},
        json={"csv_text": csv_text, "source_filename": "blr01-test.csv"},
    )
    assert c2.status_code == 200
    assert c2.json()["import_id"] == c1.json()["import_id"]

    # Confirm NEEDS_REVIEW booking landed cleanly in reservations list
    res_list = await client.get(
        f"/v1/outlets/{BLR01_ID}/reservations?date=2027-01-09&status=NEEDS_REVIEW",
        headers=mgr,
    )
    assert res_list.status_code == 200
    names = [r["guest_display_name"] for r in res_list.json()["reservations"]]
    assert "Needs Review Party" in names

    # Tenant isolation: BLR-01 manager cannot list BLR-02 imports
    cross = await client.get(f"/v1/outlets/{BLR02_ID}/reservations/imports", headers=mgr)
    assert cross.status_code == 403


async def test_r9_pilot_metrics_comparison_denominators_and_synthetic_exclusion(
    client: AsyncClient,
) -> None:
    mgr = await _login(client, "BLR-01", "manager")
    p1 = await client.post(
        f"/v1/outlets/{BLR01_ID}/pilot/periods",
        headers=mgr,
        json={"phase": "BASELINE", "start_date": "2027-01-08", "end_date": "2027-01-08"},
    )
    assert p1.status_code == 201, p1.text
    p2 = await client.post(
        f"/v1/outlets/{BLR01_ID}/pilot/periods",
        headers=mgr,
        json={"phase": "ASSISTED", "start_date": "2027-01-09", "end_date": "2027-01-09"},
    )
    assert p2.status_code == 201, p2.text

    comp = await client.get(f"/v1/outlets/{BLR01_ID}/pilot/metrics", headers=mgr)
    assert comp.status_code == 200, comp.text
    d = comp.json()
    assert d["is_synthetic"] is True
    assert d["excluded_from_real_rollups"] is True
    assert d["baseline"]["metrics"]["on_time_seating_pct"]["completeness"] == "UNAVAILABLE"
    assert d["baseline"]["metrics"]["on_time_seating_pct"]["value"] is None
    assert d["assisted"]["metrics"]["double_allocation_incidents"]["value"] == 0


async def test_r9_live_activation_gate_blocks_incomplete_outlet(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    owner = await _login(client, "BLR-01", "owner")
    # Remove open services for BLR-01 so the pre-activation gate fails, then restore cleanly
    async with test_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
        await conn.execute(text("UPDATE services SET is_closed = true WHERE outlet_id = :oid"), {"oid": BLR01_ID})

    try:
        res = await client.put(
            f"/v1/outlets/{BLR01_ID}/pilot/mode",
            headers={**owner, "Idempotency-Key": str(uuid4())},
            json={"mode": "LIVE", "reason": "Premature live attempt"},
        )
        assert res.status_code == 409, res.text
        err = res.json()["error"]
        assert err["code"] == "ACTIVATION_GATE_FAILED"
        assert "configured_services" in err["details"]["missing_items"]
    finally:
        async with test_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
            await conn.execute(text("UPDATE services SET is_closed = false WHERE outlet_id = :oid"), {"oid": BLR01_ID})
