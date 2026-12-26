from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass, set_tenant_context
from app.main import create_app
from app.scripts.seed_demo import (
    BLR01_BOOKING_T2_ID,
    BLR01_ID,
    BLR02_BOOKING_T2_ID,
    BLR02_ID,
    DEMO_CLOCK_UTC,
)

IST = ZoneInfo("Asia/Kolkata")


def _ist_iso(hour: int, minute: int, day: int = 9) -> str:
    return datetime(2027, 1, day, hour, minute, 0, tzinfo=IST).astimezone(UTC).isoformat()


@pytest.mark.asyncio
async def test_c01_c05_availability_requirements_vs_preferences(client: AsyncClient) -> None:
    # Closed date returns no slots
    r_closed = await client.get(
        "/v1/public/blr-01/availability",
        params={"date": "2027-01-20", "party_size": 2},
    )
    assert r_closed.status_code == 200
    assert r_closed.json()["slots"] == []
    assert r_closed.json()["review_reason"] == "CLOSED_FOR_DATE"

    # Unknown required feature routes to staff review (never silently ignored)
    r_unk = await client.get(
        "/v1/public/blr-01/availability",
        params=[
            ("date", "2027-01-09"),
            ("party_size", "4"),
            ("required_features", "oxygen_hookup"),
        ],
    )
    assert r_unk.status_code == 200
    data_unk = r_unk.json()
    assert data_unk["needs_staff_review"] is True
    assert data_unk["review_reason"] == "UNKNOWN_REQUIREMENT_NEEDS_STAFF"
    assert data_unk["slots"] == []

    # Step-free required + conflicting rooftop preference: step_free wins, rooftop relaxed with disclosure
    r_sf = await client.get(
        "/v1/public/blr-01/availability",
        params=[
            ("date", "2027-01-09"),
            ("party_size", "4"),
            ("required_features", "step_free"),
            ("optional_preferences", "rooftop"),
        ],
    )
    assert r_sf.status_code == 200
    sf_data = r_sf.json()
    assert sf_data["slots"], "Expected at least one step-free slot after 21:25"
    # Verify NO internal table IDs leak into guest availability response
    raw = str(sf_data)
    assert "23000000-" not in raw
    assert "T2" not in raw
    # 20:00 must NOT be available for step-free because T2 is already protected at 20:00
    slot_times = {s["local_time"] for s in sf_data["slots"]}
    assert "20:00" not in slot_times
    assert "21:30" in slot_times
    slot_2130 = next(s for s in sf_data["slots"] if s["local_time"] == "21:30")
    assert "step_free" in slot_2130["guaranteed_features"]
    assert "rooftop" in slot_2130["relaxed_preferences"]
    assert slot_2130["disclosure"] is not None


@pytest.mark.asyncio
async def test_a01_race_50_concurrent_holds_idempotency_and_expiry(
    test_engine: AsyncEngine,
    reset_db: AsyncEngine,
    set_outlet_clock,
) -> None:
    """Race 50 concurrent DB connections for the final compatible table (T2 step-free at 21:30 IST).

    Invariants:
    - Exactly 1 hold succeeds (201), 49 fail (409).
    - Replaying winner key with identical payload returns the exact same hold.
    - Mutating payload with winner key returns 409 KEY_REUSED.
    - Advancing clock to expiry deadline causes confirm to fail (410 HOLD_EXPIRED) and frees slot.
    """
    app = create_app()
    transport = ASGITransport(app=app)
    slot_utc = _ist_iso(21, 30)

    # First ensure only 1 table (T2) is compatible by requiring step_free for party of 4
    async def attempt_hold(idx: int) -> tuple[int, dict, str]:
        key = f"race-key-{idx}-{uuid4()}"
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            r = await ac.post(
                "/v1/public/blr-01/holds",
                headers={"Idempotency-Key": key},
                json={
                    "start_utc": slot_utc,
                    "party_size": 4,
                    "required_features": ["step_free"],
                    "optional_preferences": ["rooftop"],
                    "service_notes": "Nut allergy test",
                },
            )
            return r.status_code, r.json(), key

    # Launch 50 concurrent requests targeting the same final step-free slot
    results = await asyncio.gather(*(attempt_hold(i) for i in range(50)))
    winners = [res for res in results if res[0] == 201]
    conflicts = [res for res in results if res[0] == 409]
    others = [res for res in results if res[0] not in (201, 409)]

    assert len(others) == 0, f"Unexpected statuses: {others}"
    assert len(winners) == 1, f"Expected exactly 1 winner, got {len(winners)}"
    assert len(conflicts) == 49, f"Expected 49 conflicts, got {len(conflicts)}"

    _, winner_body, winner_key = winners[0]
    hold_id = winner_body["id"]
    token = winner_body["management_token"]

    # Confirm DB has exactly 1 active claim for this booking
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            cnt = await s.scalar(
                text(
                    "SELECT count(*) FROM claims WHERE outlet_id = :oid AND owner_id = :bid AND active = true"
                ),
                {"oid": BLR01_ID, "bid": hold_id},
            )
            assert cnt == 1

    # Replay winner key with identical payload -> same result (201 + X-Idempotent-Replay)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        replay = await ac.post(
            "/v1/public/blr-01/holds",
            headers={"Idempotency-Key": winner_key},
            json={
                "start_utc": slot_utc,
                "party_size": 4,
                "required_features": ["step_free"],
                "optional_preferences": ["rooftop"],
                "service_notes": "Nut allergy test",
            },
        )
        assert replay.status_code == 201
        assert replay.headers.get("X-Idempotent-Replay") == "true"
        assert replay.json()["id"] == hold_id
        # Management bearer token is NOT cached in commands table
        assert "management_token" not in replay.json()

        # Mutate payload with winner key -> 409 KEY_REUSED
        mutated = await ac.post(
            "/v1/public/blr-01/holds",
            headers={"Idempotency-Key": winner_key},
            json={
                "start_utc": slot_utc,
                "party_size": 2,
                "required_features": ["step_free"],
                "optional_preferences": [],
            },
        )
        assert mutated.status_code == 409
        assert mutated.json()["error"]["code"] == "KEY_REUSED"

        # Advance outlet demo clock exactly to expiry deadline (equality = expired)
        await set_outlet_clock(BLR01_ID, DEMO_CLOCK_UTC + timedelta(seconds=180))

        ex = await ac.post("/v1/guest/sessions/exchange", json={"token": token})
        assert ex.status_code == 200
        guest_auth = {"Authorization": f"Bearer {ex.json()['guest_session_token']}"}

        confirm_exp = await ac.post(
            f"/v1/holds/{hold_id}/confirm",
            headers={**guest_auth, "Idempotency-Key": f"confirm-exp-{uuid4()}"},
            json={
                "guest_display_name": "Late Guest",
                "contact_method": "phone",
                "contact_value": "+91 90000 11111",
            },
        )
        assert confirm_exp.status_code == 410
        assert confirm_exp.json()["error"]["code"] == "HOLD_EXPIRED"

        # Even though confirm failed, sweep MUST have committed expiry and freed the slot!
        reclaim = await ac.post(
            "/v1/public/blr-01/holds",
            headers={"Idempotency-Key": f"reclaim-{uuid4()}"},
            json={
                "start_utc": slot_utc,
                "party_size": 4,
                "required_features": ["step_free"],
                "optional_preferences": [],
            },
        )
        assert reclaim.status_code == 201
        reclaim_token = reclaim.json()["management_token"]
        reclaim_id = reclaim.json()["id"]

        ex2 = await ac.post("/v1/guest/sessions/exchange", json={"token": reclaim_token})
        guest_auth2 = {"Authorization": f"Bearer {ex2.json()['guest_session_token']}"}
        confirm_ok = await ac.post(
            f"/v1/holds/{reclaim_id}/confirm",
            headers={**guest_auth2, "Idempotency-Key": f"confirm-ok-{uuid4()}"},
            json={
                "guest_display_name": "Meera Iyer",
                "contact_method": "phone",
                "contact_value": "+91 90000 22222",
            },
        )
        assert confirm_ok.status_code == 200
        assert confirm_ok.json()["status"] == "CONFIRMED"


@pytest.mark.asyncio
async def test_a02_atomic_booking_edit_and_idempotent_cancel(
    client: AsyncClient,
    test_engine: AsyncEngine,
) -> None:
    # Create & confirm a booking on BLR-01 for T1 (party of 2) at 20:00 IST
    hold_res = await client.post(
        "/v1/public/blr-01/holds",
        headers={"Idempotency-Key": f"a02-hold-{uuid4()}"},
        json={
            "start_utc": _ist_iso(20, 0),
            "party_size": 2,
            "required_features": [],
            "optional_preferences": ["window"],
            "service_notes": "Vegan",
        },
    )
    assert hold_res.status_code == 201
    bid = hold_res.json()["id"]
    token = hold_res.json()["management_token"]

    ex = await client.post("/v1/guest/sessions/exchange", json={"token": token})
    guest_hdr = {"Authorization": f"Bearer {ex.json()['guest_session_token']}"}

    conf = await client.post(
        f"/v1/holds/{bid}/confirm",
        headers={**guest_hdr, "Idempotency-Key": f"a02-conf-{uuid4()}"},
        json={
            "guest_display_name": "Rohan Das",
            "contact_method": "email",
            "contact_value": "rohan@example.com",
        },
    )
    assert conf.status_code == 200
    orig_version = conf.json()["version"]

    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            orig_alloc = await s.scalar(
                text("SELECT active_allocation_id FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": BLR01_ID, "bid": bid},
            )
            assert orig_alloc is not None

    # Failed edit: move to party of 6 at 19:45 (T4 is already booked!)
    bad_edit = await client.patch(
        f"/v1/bookings/{bid}",
        headers={
            **guest_hdr,
            "Idempotency-Key": f"a02-bad-edit-{uuid4()}",
            "If-Match": f'"{orig_version}"',
        },
        json={"party_size": 6, "start_utc": _ist_iso(19, 45)},
    )
    assert bad_edit.status_code == 409
    assert bad_edit.json()["error"]["code"] == "EDIT_UNAVAILABLE_ORIGINAL_KEPT"

    # Original booking and claims must survive intact
    after_bad = await client.get(f"/v1/bookings/{bid}", headers=guest_hdr)
    assert after_bad.status_code == 200
    assert after_bad.json()["status"] == "CONFIRMED"
    assert after_bad.json()["party_size"] == 2
    assert after_bad.json()["version"] == orig_version

    # Valid edit: change party size to 2 at 20:15 IST -> atomically replaces allocation_id
    good_edit = await client.patch(
        f"/v1/bookings/{bid}",
        headers={
            **guest_hdr,
            "Idempotency-Key": f"a02-good-edit-{uuid4()}",
            "If-Match": f'"{orig_version}"',
        },
        json={"party_size": 2, "start_utc": _ist_iso(20, 15)},
    )
    assert good_edit.status_code == 200
    assert good_edit.json()["version"] == orig_version + 1

    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            new_alloc = await s.scalar(
                text("SELECT active_allocation_id FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": BLR01_ID, "bid": bid},
            )
            assert new_alloc != orig_alloc
            active_claims = await s.scalar(
                text("SELECT count(*) FROM claims WHERE outlet_id = :oid AND owner_id = :bid AND active = true"),
                {"oid": BLR01_ID, "bid": bid},
            )
            assert active_claims == 1

    # Repeated cancel is harmless and idempotent
    c1 = await client.post(
        f"/v1/bookings/{bid}/cancel",
        headers={**guest_hdr, "Idempotency-Key": f"a02-c1-{uuid4()}"},
        json={"reason": "Plans changed"},
    )
    assert c1.status_code == 200
    assert c1.json()["status"] == "CANCELLED"

    c2 = await client.post(
        f"/v1/bookings/{bid}/cancel",
        headers={**guest_hdr, "Idempotency-Key": f"a02-c2-{uuid4()}"},
        json={"reason": "Retry cancel"},
    )
    assert c2.status_code == 200
    assert c2.json()["status"] == "CANCELLED"
    assert c2.json().get("already_cancelled") is True


@pytest.mark.asyncio
async def test_a09_partial_cross_outlet_isolation_and_pooled_rls(
    client: AsyncClient,
    test_engine: AsyncEngine,
) -> None:
    # Login as BLR-02 host and try to access BLR-01 booking directly by ID
    login_b2 = await client.post(
        "/v1/auth/demo-login",
        json={"outlet_code": "BLR-02", "role": "host"},
    )
    assert login_b2.status_code == 200
    b2_hdr = {"Authorization": f"Bearer {login_b2.json()['session_token']}"}

    cross_read = await client.get(f"/v1/bookings/{BLR01_BOOKING_T2_ID}", headers=b2_hdr)
    assert cross_read.status_code == 404

    cross_cancel = await client.post(
        f"/v1/bookings/{BLR01_BOOKING_T2_ID}/cancel",
        headers={**b2_hdr, "Idempotency-Key": f"cross-cancel-{uuid4()}"},
        json={"reason": "Attack"},
    )
    assert cross_cancel.status_code == 404

    # Guest grant for BLR-01 cannot read BLR-02 booking
    hold_b1 = await client.post(
        "/v1/public/blr-01/holds",
        headers={"Idempotency-Key": f"iso-b1-{uuid4()}"},
        json={"start_utc": _ist_iso(19, 30), "party_size": 2},
    )
    assert hold_b1.status_code == 201
    ex = await client.post("/v1/guest/sessions/exchange", json={"token": hold_b1.json()["management_token"]})
    g_hdr = {"Authorization": f"Bearer {ex.json()['guest_session_token']}"}

    g_cross = await client.get(f"/v1/bookings/{BLR02_BOOKING_T2_ID}", headers=g_hdr)
    assert g_cross.status_code == 404

    # Pooled single-connection RLS alternation test
    async with test_engine.connect() as conn:
        async with AsyncSession(bind=conn) as s:
            async with s.begin():
                await set_tenant_context(s, BLR01_ID)
                refs_b1 = set(
                    (await s.execute(text("SELECT reference_code FROM bookings"))).scalars().all()
                )
                assert "BLR01-STEP4" in refs_b1
                assert "BLR02-ISO4" not in refs_b1

            async with s.begin():
                await set_tenant_context(s, BLR02_ID)
                refs_b2 = set(
                    (await s.execute(text("SELECT reference_code FROM bookings"))).scalars().all()
                )
                assert "BLR02-ISO4" in refs_b2
                assert "BLR01-STEP4" not in refs_b2


def test_seed_demo_refuses_production() -> None:
    env = dict(os.environ)
    env["APP_ENV"] = "production"
    api_dir = Path(__file__).resolve().parents[1] / "apps" / "api"
    proc = subprocess.run(
        [sys.executable, "-m", "app.scripts.seed_demo"],
        cwd=str(api_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "production" in (proc.stderr + proc.stdout).lower()
