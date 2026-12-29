"""R7.7 Reservation analytics attribution & full reservation audit contract tests."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.scripts.seed_demo import (
    BLR01_BOOKING_T2_ID,
    BLR01_ID,
    BLR01_TABLES,
    SERVICE_DATE,
)

pytestmark = pytest.mark.asyncio
IST = ZoneInfo("Asia/Kolkata")
ROOT = f"/v1/outlets/{BLR01_ID}"
BID = str(BLR01_BOOKING_T2_ID)


def _ist(hour: int, minute: int) -> str:
    return datetime(SERVICE_DATE.year, SERVICE_DATE.month, SERVICE_DATE.day, hour, minute, 0, tzinfo=IST).astimezone(UTC).isoformat()


async def _login(client: AsyncClient, role: str = "host") -> dict[str, str]:
    client.cookies.clear()
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": role})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


async def _clock(client: AsyncClient, hdr: dict[str, str], hour: int, minute: int) -> None:
    r = await client.post(
        f"{ROOT}/demo-clock",
        headers=hdr,
        json={"set_time_utc": _ist(hour, minute)},
    )
    assert r.is_success, r.text


async def _cmd(
    client: AsyncClient,
    hdr: dict[str, str],
    action: str,
    version: int | None = None,
    **payload: object,
):
    headers = {**hdr, "Idempotency-Key": f"r77-{uuid4()}"}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    return await client.post(f"{ROOT}/actions", headers=headers, json={"action": action, "payload": payload})


async def _report(client: AsyncClient, owner_hdr: dict[str, str]) -> dict:
    r = await client.get(f"{ROOT}/reports", params={"date": SERVICE_DATE.isoformat()}, headers=owner_hdr)
    assert r.status_code == 200, r.text
    return r.json()


async def _visit_for_booking(engine: AsyncEngine, booking_id: str) -> dict:
    async with AsyncSession(engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            row = (
                await s.execute(
                    text("SELECT * FROM visits WHERE outlet_id = :oid AND booking_id = :bid"),
                    {"oid": BLR01_ID, "bid": booking_id},
                )
            ).mappings().one()
            return dict(row)


async def test_r7_7_no_show_only_unavailable_on_time_and_null_arrived_at(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    await _clock(client, host, 20, 15)
    ns = await _cmd(client, host, "mark_no_show", 1, booking_id=BID, reason="Guest did not arrive")
    assert ns.status_code == 200, ns.text

    visit = await _visit_for_booking(test_engine, BID)
    assert visit["arrived_at"] is None
    assert visit["checked_in_at"] is None
    assert visit["seated_at"] is None
    assert visit["arrival_observed"] is False
    assert visit["status"] == "NO_SHOW"
    assert visit["disposition"] == "NO_SHOW"
    assert visit["on_time_eligible"] is False
    assert visit["on_time_seated"] is None

    rep = await _report(client, owner)
    m = rep["metrics"]
    assert m["on_time_seating_pct"]["denominator"] == 0
    assert m["on_time_seating_pct"]["value"] is None
    assert m["on_time_seating_pct"]["completeness"] == "UNAVAILABLE"
    assert m["no_shows"]["value"] == 1
    assert rep["reservation_outcomes"]["no_shows"] == 1
    assert rep["reservation_outcomes"]["actual_arrivals"] == 0


async def test_r7_7_ontime_arrival_ontime_seating(client: AsyncClient) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    await _clock(client, host, 20, 0)
    ci = await _cmd(client, host, "check_in", 1, booking_id=BID)
    assert ci.status_code == 200, ci.text
    seat = await _cmd(client, host, "seat_booking", 2, booking_id=BID)
    assert seat.status_code == 200, seat.text
    assert seat.json()["reservation_delay_minutes"] == 0
    assert seat.json()["arrival_observed"] is True

    rep = await _report(client, owner)
    m = rep["metrics"]
    assert m["on_time_seating_pct"]["denominator"] == 1
    assert m["on_time_seating_pct"]["value"] == 100.0
    assert m["reservation_delay_median_min"]["value"] == 0.0
    assert rep["reservation_outcomes"]["actual_arrivals"] == 1
    assert rep["reservation_outcomes"]["on_time_arrivals"] == 1


async def test_r7_7_ontime_arrival_seated_20m_late(client: AsyncClient) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    await _clock(client, host, 20, 0)
    assert (await _cmd(client, host, "check_in", 1, booking_id=BID)).status_code == 200
    await _clock(client, host, 20, 20)
    seat = await _cmd(client, host, "seat_booking", 2, booking_id=BID)
    assert seat.status_code == 200, seat.text
    assert seat.json()["reservation_delay_minutes"] == 20

    rep = await _report(client, owner)
    m = rep["metrics"]
    assert m["on_time_seating_pct"]["denominator"] == 1
    assert m["on_time_seating_pct"]["value"] == 0.0
    assert m["reservation_delay_median_min"]["value"] == 20.0
    assert m["reservation_delay_p90_min"]["value"] == 20.0
    assert m["reservation_delay_p95_min"]["value"] == 20.0


async def test_r7_7_early_arrival_seated_on_time(client: AsyncClient, test_engine: AsyncEngine) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    # 15m early for 20:00 booking
    await _clock(client, host, 19, 45)
    assert (await _cmd(client, host, "check_in", 1, booking_id=BID)).status_code == 200
    await _clock(client, host, 20, 0)
    seat = await _cmd(client, host, "seat_booking", 2, booking_id=BID)
    assert seat.status_code == 200, seat.text
    assert seat.json()["reservation_delay_minutes"] == 0

    visit = await _visit_for_booking(test_engine, BID)
    assert visit["guest_lateness_minutes"] == 0
    assert visit["post_arrival_wait_minutes"] == 15
    assert visit["reservation_delay_minutes"] == 0
    assert visit["on_time_seated"] is True

    rep = await _report(client, owner)
    assert rep["metrics"]["on_time_seating_pct"]["value"] == 100.0


async def test_r7_7_late_arrival_excluded_from_on_time_denominator(client: AsyncClient) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    # 15m late (past 10m grace)
    await _clock(client, host, 20, 15)
    assert (await _cmd(client, host, "check_in", 1, booking_id=BID)).status_code == 200
    seat = await _cmd(client, host, "seat_booking", 2, booking_id=BID)
    assert seat.status_code == 200, seat.text

    rep = await _report(client, owner)
    m = rep["metrics"]
    assert m["on_time_seating_pct"]["denominator"] == 0
    assert m["on_time_seating_pct"]["value"] is None
    assert m["on_time_seating_pct"]["completeness"] == "UNAVAILABLE"
    assert m["late_arrivals"]["value"] == 1
    assert rep["reservation_outcomes"]["late_arrivals"] == 1


async def test_r7_7_arrived_on_time_then_cancelled_counts_as_arrived_left_failure(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    await _clock(client, host, 20, 0)
    assert (await _cmd(client, host, "check_in", 1, booking_id=BID)).status_code == 200
    await _clock(client, host, 20, 20)
    cancel = await _cmd(client, host, "cancel_staff_booking", 2, booking_id=BID, reason="Guest left unseated")
    assert cancel.status_code == 200, cancel.text
    assert cancel.json()["arrived_left"] is True

    visit = await _visit_for_booking(test_engine, BID)
    assert visit["status"] == "ARRIVED_LEFT"
    assert visit["disposition"] == "ARRIVED_LEFT"
    assert visit["arrival_observed"] is True
    assert visit["seated_at"] is None
    assert visit["on_time_eligible"] is True
    assert visit["on_time_seated"] is False

    rep = await _report(client, owner)
    m = rep["metrics"]
    assert m["on_time_seating_pct"]["denominator"] == 1
    assert m["on_time_seating_pct"]["value"] == 0.0
    assert m["arrived_but_left"]["value"] == 1
    assert m["guest_cancellations"]["value"] == 0


async def test_r7_7_explicit_mark_arrived_left_releases_claims_and_records_failure(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    await _clock(client, host, 20, 0)
    assert (await _cmd(client, host, "check_in", 1, booking_id=BID)).status_code == 200
    await _clock(client, host, 20, 20)
    al = await _cmd(client, host, "mark_arrived_left", 2, booking_id=BID, reason="Long wait")
    assert al.status_code == 200, al.text
    assert al.json()["status"] == "LEFT_UNSEATED"
    assert al.json()["disposition"] == "ARRIVED_LEFT"

    # Claims released
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            active_claims = await s.scalar(
                text("SELECT count(*) FROM claims WHERE outlet_id = :oid AND owner_id = :bid AND active = true"),
                {"oid": BLR01_ID, "bid": BID},
            )
            assert int(active_claims or 0) == 0

    rep = await _report(client, owner)
    assert rep["metrics"]["on_time_seating_pct"]["denominator"] == 1
    assert rep["metrics"]["on_time_seating_pct"]["value"] == 0.0
    assert rep["metrics"]["arrived_but_left"]["value"] == 1


async def test_r7_7_direct_seat_without_checkin_keeps_arrived_at_null(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host = await _login(client, "host")
    owner = await _login(client, "owner")

    await _clock(client, host, 20, 20)
    seat = await _cmd(client, host, "seat_booking", 1, booking_id=BID)
    assert seat.status_code == 200, seat.text
    assert seat.json()["arrival_observed"] is False
    assert seat.json()["reservation_delay_minutes"] is None
    assert seat.json()["schedule_lateness_minutes"] == 20

    visit = await _visit_for_booking(test_engine, BID)
    assert visit["arrived_at"] is None
    assert visit["checked_in_at"] is None
    assert visit["arrival_observed"] is False
    assert visit["reservation_delay_minutes"] is None
    assert visit["schedule_lateness_minutes"] == 20
    assert visit["on_time_eligible"] is False
    assert visit["on_time_seated"] is None

    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            b_ci = await s.scalar(
                text("SELECT checked_in_at FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": BLR01_ID, "bid": BID},
            )
            assert b_ci is None

    rep = await _report(client, owner)
    m = rep["metrics"]
    assert m["on_time_seating_pct"]["denominator"] == 0
    assert m["on_time_seating_pct"]["value"] is None
    assert m["reservation_delay_median_min"]["value"] is None
    assert m["reservation_delay_median_min"]["excluded_count"] == 1
    assert m["schedule_lateness_median_min"]["value"] == 20.0
    assert m["unknown_arrival_seats"]["value"] == 1
    assert rep["reservation_outcomes"]["unknown_arrival_seats"] == 1


async def test_r7_7_full_reservation_audit_contract(client: AsyncClient) -> None:
    host = await _login(client, "host")
    mgr = await _login(client, "manager")

    # 1. Protected T2 stays protected against walk-ins even with manager priority override
    prot = await _cmd(
        client,
        mgr,
        "seat_walkin",
        table_id=str(BLR01_TABLES["T2"]),
        party_size=4,
        override_priority=True,
        override_reason="Attempted bypass",
    )
    assert prot.status_code == 409
    assert prot.json()["error"]["code"] == "TABLE_NOT_SAFE_TO_SEAT"

    # 2. Elapsed booking creation rejected
    past = await _cmd(
        client,
        host,
        "staff_booking",
        guest_display_name="Elapsed Guest",
        start_utc="2027-01-09T12:30:00Z",
        party_size=2,
    )
    assert past.status_code == 422
    assert past.json()["error"]["code"] == "ELAPSED_BOOKING_WINDOW"

    # 3. NEEDS_REVIEW edit resolves to CONFIRMED
    conflict = await _cmd(
        client,
        host,
        "staff_booking",
        guest_display_name="Conflict Review",
        start_utc="2027-01-09T14:30:00Z",
        party_size=4,
        source="EXTERNAL",
        external_provider="phone",
        external_ref="R77-EXT",
        already_promised=True,
        required_features=["step_free"],
    )
    assert conflict.status_code == 202 and conflict.json()["status"] == "NEEDS_REVIEW"
    edited = await _cmd(
        client,
        host,
        "modify_staff_booking",
        1,
        booking_id=conflict.json()["id"],
        start_utc="2027-01-09T16:00:00Z",
    )
    assert edited.status_code == 200 and edited.json()["status"] == "CONFIRMED"

    # 4. Equal-party queue jump blocked for host
    older = await _cmd(client, host, "staff_join_queue", party_size=2, guest_display_name="First Two")
    assert older.status_code == 201
    await _clock(client, host, 19, 31)
    newer = await _cmd(client, host, "staff_join_queue", party_size=2, guest_display_name="Second Two")
    assert newer.status_code == 201
    jump = await _cmd(
        client,
        host,
        "seat_queue",
        queue_entry_id=newer.json()["id"],
        table_id=str(BLR01_TABLES["T1"]),
    )
    assert jump.status_code == 409
    assert jump.json()["error"]["code"] == "QUEUE_PRIORITY_VIOLATION"

    # 5. Stale cancel/seat/check-in/no-show rejected
    await _clock(client, host, 20, 15)
    assert (await _cmd(client, host, "modify_staff_booking", 1, booking_id=BID, party_size=3)).status_code == 200
    for op in ("cancel_staff_booking", "seat_booking", "check_in", "mark_no_show"):
        stale = await _cmd(client, host, op, 1, booking_id=BID)
        assert stale.status_code == 409, (op, stale.text)
        assert stale.json()["error"]["code"] == "RESERVATION_VERSION_CONFLICT"

    # 6. No-show cannot be overwritten by cancel
    assert (await _cmd(client, host, "mark_no_show", 2, booking_id=BID)).status_code == 200
    over = await _cmd(client, host, "cancel_staff_booking", 3, booking_id=BID)
    assert over.status_code == 409
    assert over.json()["error"]["code"] == "INVALID_STATE"
