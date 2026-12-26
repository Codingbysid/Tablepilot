from __future__ import annotations

import hashlib
import hmac
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.adapters.whatsapp import verify_meta_signature
from app.domain.evaluation import evaluate_predictor_vs_baseline
from app.scripts.seed_demo import BLR01_ID, BLR02_ID


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_m4_meta_webhook_verify_and_signature(client: AsyncClient) -> None:
    ok = await client.get(
        "/v1/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "tablepilot-wa-verify",
            "hub.challenge": "CHALLENGE_123",
        },
    )
    assert ok.status_code == 200
    assert ok.text == "CHALLENGE_123"

    bad = await client.get(
        "/v1/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "X"},
    )
    assert bad.status_code == 403

    raw = b'{"hello":"world"}'
    sig = "sha256=" + hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
    assert verify_meta_signature(raw, sig, "secret") is True
    assert verify_meta_signature(raw, "sha256=bad", "secret") is False


@pytest.mark.asyncio
async def test_m4_conversational_readback_dedup_optout_cap_and_escalation(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    phone = "+919000088888"

    # 1. Multi-turn booking: Turn 1 -> availability check + hold + EXPLICIT READ-BACK
    msg1_id = f"wamid-{uuid4()}"
    t1 = await client.post(
        "/v1/webhooks/whatsapp",
        json={
            "provider_message_id": msg1_id,
            "from_phone_e164": phone,
            "outlet_slug": "blr-01",
            "text": "Book for 4 on 2027-01-09 at 21:30 step-free",
            "received_at": "2027-01-09T14:00:00Z",
        },
    )
    assert t1.status_code == 200
    assert t1.json()["status"] == "AWAITING_CONFIRMATION"
    reply1 = t1.json()["reply"]
    assert "BLR-01" in reply1
    assert "2027-01-09" in reply1
    assert "9:30 pm" in reply1.lower()
    assert "step_free" in reply1

    # Duplicate webhook replay -> ignored, no duplicate hold/booking
    dup = await client.post(
        "/v1/webhooks/whatsapp",
        json={
            "provider_message_id": msg1_id,
            "from_phone_e164": phone,
            "outlet_slug": "blr-01",
            "text": "Book for 4 on 2027-01-09 at 21:30 step-free",
            "received_at": "2027-01-09T14:00:00Z",
        },
    )
    assert dup.status_code == 200
    assert dup.json()["status"] == "DUPLICATE_IGNORED"

    # Turn 2 -> Explicit YES confirms hold and returns reference visible on Host Floor
    t2 = await client.post(
        "/v1/webhooks/whatsapp",
        json={
            "provider_message_id": f"wamid-{uuid4()}",
            "from_phone_e164": phone,
            "outlet_slug": "blr-01",
            "text": "YES",
            "received_at": "2027-01-09T14:01:00Z",
        },
    )
    assert t2.status_code == 200
    assert t2.json()["status"] == "BOOKING_CONFIRMED"
    ref_code = t2.json()["reference_code"]
    assert ref_code

    floor = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_hdr)
    assert any(b["reference_code"] == ref_code and b["source"] == "WHATSAPP" for b in floor.json()["bookings"])

    # 2. STOP opt-out blocks future outbound delivery
    stop_res = await client.post(
        "/v1/webhooks/whatsapp",
        json={
            "provider_message_id": f"wamid-{uuid4()}",
            "from_phone_e164": phone,
            "outlet_slug": "blr-01",
            "text": "STOP",
            "received_at": "2027-01-09T14:02:00Z",
        },
    )
    assert stop_res.status_code == 200
    assert stop_res.json()["status"] == "OPTED_OUT"

    after_stop = await client.post(
        "/v1/webhooks/whatsapp",
        json={
            "provider_message_id": f"wamid-{uuid4()}",
            "from_phone_e164": phone,
            "outlet_slug": "blr-01",
            "text": "Need help with my table",
            "received_at": "2027-01-09T14:03:00Z",
        },
    )
    assert after_stop.status_code == 200
    assert after_stop.json()["status"] == "ESCALATED"
    assert after_stop.json()["delivery_status"] == "BLOCKED_OPT_OUT"

    # Floor shows WHATSAPP_ESCALATION alert
    floor_esc = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host_hdr)
    assert any(a["type"] == "WHATSAPP_ESCALATION" for a in floor_esc.json()["alerts"])

    # 3. Exhaust usage cap -> outbound blocked while web booking STILL succeeds
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            await s.execute(
                text(
                    "UPDATE channel_usage_caps SET used_count = limit_count WHERE outlet_id = :oid AND channel = 'whatsapp'"
                ),
                {"oid": BLR01_ID},
            )
    capped = await client.post(
        "/v1/webhooks/whatsapp",
        json={
            "provider_message_id": f"wamid-{uuid4()}",
            "from_phone_e164": "+919000077777",
            "outlet_slug": "blr-01",
            "text": "Hello??",
            "received_at": "2027-01-09T14:04:00Z",
        },
    )
    assert capped.status_code == 200
    assert capped.json()["delivery_status"] == "BLOCKED_CAP_EXHAUSTED"

    # Web booking still succeeds when WhatsApp cap is exhausted
    web_hold = await client.post(
        "/v1/public/blr-01/holds",
        headers={"Idempotency-Key": f"web-ok-{uuid4()}"},
        json={"start_utc": "2027-01-09T15:00:00Z", "party_size": 2},
    )
    assert web_hold.status_code == 201

    # 4. Cross-outlet isolation: BLR-02 sees zero BLR-01 WhatsApp threads/messages
    b2_hdr = await _login(client, "BLR-02", "host")
    b2_wa = await client.get(f"/v1/outlets/{BLR02_ID}/whatsapp", headers=b2_hdr)
    assert b2_wa.status_code == 200
    assert b2_wa.json()["threads"] == []
    assert b2_wa.json()["usage_cap"]["used_count"] == 0


def test_i03_model_evaluation_gate_and_stale_fallback() -> None:
    good_obs = [
        {"actual": 20, "predicted": 21, "baseline": 25, "low": 15, "high": 25, "section_code": "MAIN"}
        for _ in range(12)
    ]
    promoted = evaluate_predictor_vs_baseline(model_version="learned-v1", observations=good_obs, stale_inputs=False)
    assert promoted.promoted is True
    assert promoted.active_model == "learned-v1"

    stale = evaluate_predictor_vs_baseline(model_version="learned-v1", observations=good_obs, stale_inputs=True)
    assert stale.promoted is False
    assert stale.active_model == "baseline-v1"
    assert stale.decision_reason == "STALE_INPUTS_REVERTED_TO_BASELINE"

    worse_obs = [
        {"actual": 20, "predicted": 30, "baseline": 22, "low": 15, "high": 25, "section_code": "ROOFTOP"}
        for _ in range(12)
    ]
    rejected = evaluate_predictor_vs_baseline(model_version="learned-v2", observations=worse_obs, stale_inputs=False)
    assert rejected.promoted is False
    assert rejected.active_model == "baseline-v1"
