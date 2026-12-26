from __future__ import annotations

import hashlib
import hmac
import json
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.scripts.seed_demo import BLR01_ID, BLR02_ID


def _sign(body_bytes: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_m5_clean_webhook_hmac_replay_and_cancel(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    payload = {
        "external_booking_id": f"SWG-{uuid4().hex[:6].upper()}",
        "outlet_code": "BLR-01",
        "event_type": "CREATED",
        "guest_name": "Swiggy Guest",
        "party_size": 2,
        "scheduled_at": "2027-01-09T20:00:00+05:30",
    }
    raw = json.dumps(payload).encode("utf-8")

    # Bad signature rejected
    bad = await client.post(
        "/v1/webhooks/aggregators/swiggy_dineout",
        content=raw,
        headers={"Content-Type": "application/json", "X-Aggregator-Signature": "sha256=bad"},
    )
    assert bad.status_code == 401

    # Valid signature auto-matches into claims
    good_sig = _sign(raw, "local-swiggy-secret")
    ok = await client.post(
        "/v1/webhooks/aggregators/swiggy_dineout",
        content=raw,
        headers={"Content-Type": "application/json", "X-Aggregator-Signature": good_sig},
    )
    assert ok.status_code == 201
    assert ok.json()["status"] == "MATCHED"
    booking_id = ok.json()["booking_id"]
    ref = ok.json()["reference_code"]

    # Replay identical webhook -> idempotent
    replay = await client.post(
        "/v1/webhooks/aggregators/swiggy_dineout",
        content=raw,
        headers={"Content-Type": "application/json", "X-Aggregator-Signature": good_sig},
    )
    assert replay.status_code == 201
    assert replay.json()["reference_code"] == ref

    # Visible on BLR-01 floor with SWIGGY_DINEOUT source
    floor = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_hdr)
    assert any(b["reference_code"] == ref and b["source"] == "SWIGGY_DINEOUT" for b in floor.json()["bookings"])

    # Cancel webhook releases claims atomically
    cancel_payload = {**payload, "event_type": "CANCELLED"}
    cancel_raw = json.dumps(cancel_payload).encode("utf-8")
    cancel_res = await client.post(
        "/v1/webhooks/aggregators/swiggy_dineout",
        content=cancel_raw,
        headers={
            "Content-Type": "application/json",
            "X-Aggregator-Signature": _sign(cancel_raw, "local-swiggy-secret"),
        },
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "CANCELLED"

    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            active = await s.scalar(
                text("SELECT count(*) FROM claims WHERE outlet_id = :oid AND owner_id = :bid AND active = true"),
                {"oid": BLR01_ID, "bid": booking_id},
            )
            assert active == 0


@pytest.mark.asyncio
async def test_m5_conflict_pauses_interval_resolve_lifts_pause_and_isolation(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host_b1 = await _login(client, "BLR-01", "host")
    host_b2 = await _login(client, "BLR-02", "host")
    client.cookies.clear()

    # Conflicting Zomato booking overlapping BLR-01 protected T2 (step_free at 20:00 IST)
    conflict_payload = {
        "external_booking_id": f"ZOM-{uuid4().hex[:6].upper()}",
        "outlet_code": "BLR-01",
        "event_type": "CREATED",
        "guest_name": "Zomato Conflict",
        "party_size": 4,
        "scheduled_at": "2027-01-09T20:00:00+05:30",
        "required_features": ["step_free"],
    }
    raw = json.dumps(conflict_payload).encode("utf-8")
    res = await client.post(
        "/v1/webhooks/aggregators/zomato",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Aggregator-Signature": _sign(raw, "local-zomato-secret"),
        },
    )
    assert res.status_code == 202
    assert res.json()["status"] == "NEEDS_REVIEW"
    commitment_id = res.json()["commitment_id"]

    # T2 remains protected; BLR-01 floor shows EXTERNAL_CONFLICT alert
    f1 = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_b1)
    assert any(a["type"] == "EXTERNAL_CONFLICT" for a in f1.json()["alerts"])
    t2 = next(t for t in f1.json()["tables"] if t["label"] == "T2")
    assert t2["next_commitment"]["reference_code"] == "BLR01-STEP4"

    # New web hold in overlapping window on BLR-01 is PAUSED!
    paused = await client.post(
        "/v1/public/blr-01/holds",
        headers={"Idempotency-Key": f"paused-{uuid4()}"},
        json={"start_utc": "2027-01-09T14:30:00Z", "party_size": 2},
    )
    assert paused.status_code == 409
    assert paused.json()["error"]["code"] == "INTERVAL_PAUSED_CONFLICT_REVIEW"

    # BLR-02 is completely unaffected & isolated!
    b2_comm = await client.get(f"/v1/outlets/{BLR02_ID}/aggregators/commitments", headers=host_b2)
    assert b2_comm.status_code == 200
    assert b2_comm.json()["commitments"] == []
    b2_hold = await client.post(
        "/v1/public/blr-02/holds",
        headers={"Idempotency-Key": f"b2-ok-{uuid4()}"},
        json={"start_utc": "2027-01-09T14:30:00Z", "party_size": 2},
    )
    assert b2_hold.status_code == 201

    # Discount-voucher-only payload logs without claiming capacity
    voucher_payload = {
        "external_booking_id": f"DST-V-{uuid4().hex[:6].upper()}",
        "outlet_code": "BLR-01",
        "event_type": "CREATED",
        "guest_name": "Voucher Diner",
        "party_size": 4,
        "scheduled_at": "2027-01-09T20:00:00+05:30",
        "is_discount_voucher_only": True,
    }
    v_raw = json.dumps(voucher_payload).encode("utf-8")
    v_res = await client.post(
        "/v1/webhooks/aggregators/district",
        content=v_raw,
        headers={
            "Content-Type": "application/json",
            "X-Aggregator-Signature": _sign(v_raw, "local-district-secret"),
        },
    )
    assert v_res.status_code == 200
    assert v_res.json()["table_claimed"] is False

    # Resolve conflict -> lifts interval pause so web holds succeed again
    rel = await client.post(
        f"/v1/outlets/{BLR01_ID}/aggregators/commitments/{commitment_id}/resolve",
        headers={**host_b1, "Idempotency-Key": f"res-{uuid4()}"},
        json={"resolution_action": "mark_contacted_resolved", "resolution_note": "Moved to 21:30"},
    )
    assert rel.status_code == 200
    assert rel.json()["interval_pause_lifted"] is True

    resumed = await client.post(
        "/v1/public/blr-01/holds",
        headers={"Idempotency-Key": f"resumed-{uuid4()}"},
        json={"start_utc": "2027-01-09T14:30:00Z", "party_size": 2},
    )
    assert resumed.status_code == 201

    # Quick-paste preview & commit
    paste_prev = await client.post(
        f"/v1/outlets/{BLR01_ID}/aggregators/parse-import",
        headers=host_b1,
        json={
            "mode": "PREVIEW",
            "raw_text": "Zomato booking #ZOM-4411\nGuest: Rohan\nParty: 2\nDate: 2027-01-09 21:45",
        },
    )
    assert paste_prev.status_code == 200
    assert paste_prev.json()["parsed"]["source"] == "zomato"
    assert paste_prev.json()["parsed"]["party_size"] == 2
