"""R9.1.1 stabilisation: calendar reconciliation, JSON-safe 422s, unique shifts, DB revocation trigger."""
from __future__ import annotations

import asyncio
import time as _time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import asyncpg
import pytest
from sqlalchemy import text

from app.adapters.db import set_system_bypass, set_tenant_context
from app.adapters.sse import NOTIFY_CHANNEL, _asyncpg_dsn
from app.scripts.seed_demo import BLR01_ID

pytestmark = pytest.mark.asyncio
ROOT = f"/v1/outlets/{BLR01_ID}"


async def _login(c, outlet_code="BLR-01", role="manager"):
    c.cookies.clear()
    r = await c.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    c.cookies.clear()
    return {"Authorization": "Bearer " + r.json()["session_token"]}


@pytest.mark.parametrize(
    ("action", "payload"),
    [
        ("mark_departed", {}),
        ("check_in", {}),
        ("reset_table", {"session_id": "bad"}),
        ("seat_queue", {}),
        ("seat_walkin", {"party_size": 2}),
        ("issue_offer", {"queue_entry_id": str(uuid4())}),
        ("move_party", {"session_id": str(uuid4())}),
    ],
)
async def test_r9_1_1_malformed_actions_return_json_safe_422(client, action, payload):
    """R91-M01: model-level validator errors must serialize as 422, never 500."""
    mgr = await _login(client)
    res = await client.post(
        f"{ROOT}/actions",
        headers={**mgr, "Idempotency-Key": f"r911-val-{uuid4()}"},
        json={"action": action, "payload": payload},
    )
    assert res.status_code == 422, (action, res.status_code, res.text)
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


async def _onboard(client) -> tuple[UUID, dict[str, str]]:
    client.cookies.clear()
    start = await client.post(
        "/v1/onboarding/start",
        json={
            "restaurant_name": "Calendar Fix Group",
            "outlet_name": f"Cal Bistro {uuid4().hex[:4]}",
            "address": "100 Feet Road, Indiranagar",
            "timezone": "Asia/Kolkata",
            "owner_user_id": f"owner_{uuid4().hex[:6]}",
            "owner_display_name": "Cal Owner",
            "password": "StrongPassword123!",
        },
    )
    assert start.status_code in (200, 201), start.text
    client.cookies.clear()
    return UUID(start.json()["outlet_id"]), {"Authorization": "Bearer " + start.json()["session_token"]}


async def _save_hours(client, oid: UUID, hdr: dict[str, str], weekly: list[dict[str, Any]]):
    return await client.post(
        f"/v1/outlets/{oid}/onboarding/step",
        headers=hdr,
        json={"step": 2, "data": {"weekly_schedule": weekly}},
    )


def _open_week() -> list[dict[str, Any]]:
    return [
        {
            "weekday": wd,
            "is_closed": False,
            "shifts": [
                {"name": "Lunch", "open_time": "12:00", "close_time": "15:00"},
                {"name": "Dinner", "open_time": "18:00", "close_time": "22:00"},
            ],
        }
        for wd in range(7)
    ]


async def _services(session_factory, oid: UUID) -> list[dict[str, Any]]:
    async with session_factory() as s:
        async with s.begin():
            await set_tenant_context(s, oid)
            rows = (
                await s.execute(
                    text("SELECT service_date, name, is_closed FROM services WHERE outlet_id = :oid"),
                    {"oid": oid},
                )
            ).mappings().all()
    return [dict(r) for r in rows]


async def test_r9_1_1_duplicate_and_empty_shift_names_rejected(client, session_factory):
    """R91-M02."""
    oid, hdr = await _onboard(client)
    dup = await _save_hours(
        client,
        oid,
        hdr,
        [
            {
                "weekday": 0,
                "is_closed": False,
                "shifts": [
                    {"name": "Service", "open_time": "12:00", "close_time": "15:00"},
                    {"name": "service", "open_time": "18:00", "close_time": "22:00"},
                ],
            }
        ],
    )
    assert dup.status_code == 422, dup.text
    assert dup.json()["error"]["code"] == "DUPLICATE_SHIFT_NAME"
    empty = await _save_hours(
        client,
        oid,
        hdr,
        [{"weekday": 1, "is_closed": False, "shifts": [{"name": " ", "open_time": "12:00", "close_time": "15:00"}]}],
    )
    assert empty.status_code == 422, empty.text
    assert empty.json()["error"]["code"] == "INVALID_SHIFT_NAME"


async def test_r9_1_1_calendar_reconciliation_open_closed_renamed(client, session_factory):
    """R91-H01: open->closed leaves zero open rows; closed->open + rename leaves no zombies."""
    oid, hdr = await _onboard(client)
    assert (await _save_hours(client, oid, hdr, _open_week())).status_code == 200

    closed_mon = [{**d, "is_closed": True, "shifts": []} if d["weekday"] == 0 else d for d in _open_week()]
    r2 = await _save_hours(client, oid, hdr, closed_mon)
    assert r2.status_code == 200, r2.text
    mon = [r for r in await _services(session_factory, oid) if r["service_date"].weekday() == 0]
    assert mon, "Expected Monday service dates"
    assert all(r["is_closed"] is True for r in mon), mon

    # CSV import on that closed Monday must route to NEEDS_REVIEW with zero claims
    monday = sorted(r["service_date"] for r in mon)[0]
    csv_body = (
        "external_ref,source,guest_display_name,contact_value,date,time,party_size,status,"
        "section_preference,required_features,service_notes,table_label\n"
        f"MONCLOSED-1,PHONE,Closed Monday Guest,+919900000009,{monday.isoformat()},19:00,2,CONFIRMED,,,,\n"
    )
    prev = await client.post(
        f"/v1/outlets/{oid}/reservations/imports/preview",
        headers=hdr,
        json={"csv_text": csv_body, "source_filename": "mon.csv"},
    )
    assert prev.status_code == 200, prev.text
    assert prev.json()["counts"]["valid"] == 0, prev.json()

    reopen = [
        {"weekday": 0, "is_closed": False, "shifts": [{"name": "Evening", "open_time": "18:00", "close_time": "22:00"}]}
        if d["weekday"] == 0
        else d
        for d in _open_week()
    ]
    assert (await _save_hours(client, oid, hdr, reopen)).status_code == 200
    mon_after = [r for r in await _services(session_factory, oid) if r["service_date"].weekday() == 0]
    assert mon_after and all(r["name"] == "Evening" and r["is_closed"] is False for r in mon_after), mon_after


async def test_r9_1_1_closing_day_flags_existing_booking_without_cancelling(client, session_factory):
    """R91-H01: active bookings on a newly closed day are flagged for staff review, never cancelled."""
    oid, hdr = await _onboard(client)
    assert (await _save_hours(client, oid, hdr, _open_week())).status_code == 200
    tz = ZoneInfo("Asia/Kolkata")
    target = datetime.now(tz).date() + timedelta(days=3)
    start = datetime.combine(target, datetime.min.time().replace(hour=19), tzinfo=tz).astimezone(UTC)
    bid = uuid4()
    async with session_factory() as s:
        async with s.begin():
            await set_system_bypass(s)
            await s.execute(
                text(
                    """
                    INSERT INTO bookings
                    SELECT (jsonb_populate_record(NULL::bookings, to_jsonb(b) || jsonb_build_object(
                        'id', CAST(:bid AS text), 'outlet_id', CAST(:oid AS text),
                        'contact_id', NULL, 'active_allocation_id', NULL,
                        'external_ref', NULL, 'external_provider', NULL,
                        'reference_code', 'R911-FLAG', 'status', 'CONFIRMED',
                        'needs_staff_review', false, 'review_reason', NULL, 'version', 1,
                        'service_date', CAST(:d AS text),
                        'scheduled_start_utc', CAST(:s AS text), 'scheduled_end_utc', CAST(:e AS text)
                    ))).*
                    FROM bookings b WHERE b.outlet_id = :src LIMIT 1
                    """
                ),
                {
                    "bid": str(bid),
                    "oid": str(oid),
                    "src": BLR01_ID,
                    "d": target.isoformat(),
                    "s": start.isoformat(),
                    "e": (start + timedelta(minutes=90)).isoformat(),
                },
            )
    closed = [
        {**d, "is_closed": True, "shifts": []} if d["weekday"] == target.weekday() else d for d in _open_week()
    ]
    assert (await _save_hours(client, oid, hdr, closed)).status_code == 200
    async with session_factory() as s:
        async with s.begin():
            await set_tenant_context(s, oid)
            row = (
                await s.execute(
                    text("SELECT status, needs_staff_review, review_reason, version FROM bookings WHERE id = :bid"),
                    {"bid": bid},
                )
            ).mappings().one()
    assert row["status"] == "CONFIRMED"
    assert row["needs_staff_review"] is True
    assert row["review_reason"] == "SCHEDULE_CHANGE_CONFLICT"
    assert row["version"] == 2


async def test_r9_1_1_direct_db_session_version_bump_emits_revocation(client, session_factory):
    """R91-M03: direct SQL session_version bump fires pg_notify revoke payload in < 2s."""
    received: asyncio.Queue[str] = asyncio.Queue()
    conn = await asyncpg.connect(_asyncpg_dsn())
    try:
        await conn.add_listener(NOTIFY_CHANNEL, lambda *_a: received.put_nowait(_a[3]))
        t0 = _time.perf_counter()
        async with session_factory() as s:
            async with s.begin():
                await set_tenant_context(s, BLR01_ID)
                await s.execute(
                    text(
                        "UPDATE memberships SET session_version = session_version + 1 "
                        "WHERE outlet_id = :oid AND user_id = 'blr01-host' AND active"
                    ),
                    {"oid": BLR01_ID},
                )
        payload = await asyncio.wait_for(received.get(), timeout=2.0)
        latency_ms = (_time.perf_counter() - t0) * 1000
        assert payload == f"revoke:{BLR01_ID}:blr01-host"
        assert latency_ms < 2000
        print(f"[R9.1.1 direct-DB revocation notify latency] {latency_ms:.1f}ms")
    finally:
        await conn.close()
