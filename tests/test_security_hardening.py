from __future__ import annotations

import hashlib
import hmac
import json

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_tenant_context
from app.core.config import get_settings
from app.core.rate_limit import reset_rate_limiter
from app.main import create_app
from app.scripts.seed_demo import BLR01_ID
from app.worker.runner import run_worker_once


def _sign_aggregator(raw_body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_rate_limit_enforced_with_retry_after(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_AUTH_PER_MINUTE", "2")
    reset_rate_limiter()
    try:
        r1 = await client.post(
            "/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"}
        )
        r2 = await client.post(
            "/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"}
        )
        r3 = await client.post(
            "/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"}
        )
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429
        assert r3.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r3.headers["Retry-After"]) >= 1
    finally:
        reset_rate_limiter()


@pytest.mark.asyncio
async def test_cors_allowlist_and_security_headers(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Security headers present on standard API responses
    health = await client.get("/v1/health")
    assert health.status_code == 200
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert health.headers["Referrer-Policy"] == "no-referrer"
    assert "X-Correlation-ID" in health.headers

    # Allowed origin preflight returns explicit method list (no wildcard *)
    allowed = await client.options(
        "/v1/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Idempotency-Key, Content-Type",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("Access-Control-Allow-Origin") == "http://localhost:3000"
    allow_methods = allowed.headers.get("Access-Control-Allow-Methods", "")
    assert "*" not in allow_methods
    assert "POST" in allow_methods

    # Disallowed origin is rejected by CORS
    disallowed = await client.options(
        "/v1/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in {
        k.lower() for k in disallowed.headers.keys()
    }

    # In production mode, localhost is NOT implicitly allowed when PUBLIC_APP_URL is a prod host
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("PUBLIC_APP_URL", "https://app.tablepilot.example")
    prod_app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=prod_app), base_url="http://testserver"
    ) as prod_client:
        prod_local = await prod_client.options(
            "/v1/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in {
            k.lower() for k in prod_local.headers.keys()
        }


@pytest.mark.asyncio
async def test_production_disables_demo_and_simulator_routes(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    login = await client.post(
        "/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "manager"}
    )
    assert login.status_code == 200
    token = login.json()["session_token"]
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}

    monkeypatch.setenv("APP_ENV", "production")
    assert (
        await client.post(
            "/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"}
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/v1/outlets/{BLR01_ID}/demo-clock",
            json={"advance_minutes": 10},
            headers=headers,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/v1/outlets/{BLR01_ID}/whatsapp/simulate",
            json={"text": "Hi"},
            headers=headers,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/v1/outlets/{BLR01_ID}/aggregators/simulate",
            json={"source": "district"},
            headers=headers,
        )
    ).status_code == 404


@pytest.mark.asyncio
async def test_all_tenant_tables_have_forced_rls(reset_db: AsyncEngine) -> None:
    non_tenant_tables = {"alembic_version", "organizations", "outlets"}
    async with AsyncSession(reset_db) as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relkind = 'r'
                    ORDER BY c.relname
                    """
                )
            )
        ).mappings().all()

    checked = 0
    missing: list[str] = []
    for row in rows:
        name = str(row["relname"])
        if name in non_tenant_tables:
            continue
        checked += 1
        if not (row["relrowsecurity"] and row["relforcerowsecurity"]):
            missing.append(name)

    assert checked >= 20
    assert missing == [], f"Tenant tables missing enabled+forced RLS: {missing}"


@pytest.mark.asyncio
async def test_webhook_malformed_payloads_return_422_not_500(
    client: AsyncClient,
) -> None:
    # 1. WhatsApp malformed JSON
    wa_bad_json = await client.post(
        "/v1/webhooks/whatsapp",
        content=b"{not-valid-json",
        headers={"Content-Type": "application/json"},
    )
    assert wa_bad_json.status_code == 422
    assert wa_bad_json.json()["error"]["code"] == "INVALID_WEBHOOK_PAYLOAD"

    # 2. WhatsApp non-object JSON
    wa_list = await client.post("/v1/webhooks/whatsapp", json=["unexpected"])
    assert wa_list.status_code == 422
    assert wa_list.json()["error"]["code"] == "INVALID_WEBHOOK_PAYLOAD"

    # 3. WhatsApp Meta payload missing outlet_slug (must not default to blr-01)
    wa_missing_slug = await client.post(
        "/v1/webhooks/whatsapp",
        json={
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {},
                                "messages": [
                                    {
                                        "id": "wamid.missing-slug",
                                        "from": "919000011111",
                                        "text": {"body": "Table for 2"},
                                    }
                                ],
                            }
                        }
                    ]
                }
            ]
        },
    )
    assert wa_missing_slug.status_code == 422
    assert wa_missing_slug.json()["error"]["code"] == "INVALID_WEBHOOK_PAYLOAD"

    # 4. Signed aggregator webhook with malformed JSON
    secret = get_settings().AGGREGATOR_WEBHOOK_SECRET_ZOMATO
    raw_bad = b"{bad-json"
    agg_bad_json = await client.post(
        "/v1/webhooks/aggregators/zomato",
        content=raw_bad,
        headers={
            "Content-Type": "application/json",
            "X-Aggregator-Signature": _sign_aggregator(raw_bad, secret),
        },
    )
    assert agg_bad_json.status_code == 422
    assert agg_bad_json.json()["error"]["code"] == "INVALID_WEBHOOK_PAYLOAD"

    # 5. Signed aggregator webhook with missing required fields
    raw_incomplete = json.dumps({"external_booking_id": "Z-BAD-1"}).encode("utf-8")
    agg_incomplete = await client.post(
        "/v1/webhooks/aggregators/zomato",
        content=raw_incomplete,
        headers={
            "Content-Type": "application/json",
            "X-Aggregator-Signature": _sign_aggregator(raw_incomplete, secret),
        },
    )
    assert agg_incomplete.status_code == 422
    assert agg_incomplete.json()["error"]["code"] == "INVALID_WEBHOOK_PAYLOAD"


@pytest.mark.asyncio
async def test_worker_once_sweeps_expired_hold_and_processes_outbox(
    client: AsyncClient,
    reset_db: AsyncEngine,
) -> None:
    # Seed a pending fake outbox row and create a hold that we immediately expire.
    hold_res = await client.post(
        "/v1/public/blr-01/holds",
        json={
            "start_utc": "2027-01-09T15:30:00Z",
            "party_size": 2,
            "required_features": [],
            "optional_preferences": [],
        },
        headers={"Idempotency-Key": f"worker-hold-{uuid4()}"},
    )
    assert hold_res.status_code == 201
    hold_id = hold_res.json()["booking_id"]

    outbox_id = uuid4()
    delivery_key = f"worker-outbox-{outbox_id}"
    async with AsyncSession(reset_db) as session:
        async with session.begin():
            await set_tenant_context(session, BLR01_ID)
            # Backdate hold expiry before the BLR-01 demo clock (2027-01-09 14:00Z).
            await session.execute(
                text(
                    """
                    UPDATE bookings
                    SET hold_expires_at = :expired_at
                    WHERE outlet_id = :oid AND id = :bid
                    """
                ),
                {
                    "oid": BLR01_ID,
                    "bid": hold_id,
                    "expired_at": datetime(2027, 1, 9, 13, 55, tzinfo=UTC) - timedelta(minutes=1),
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO outbox (
                        id, outlet_id, delivery_key, channel, event_type,
                        entity_type, entity_id, payload, status, attempts, next_run_at
                    ) VALUES (
                        :id, :oid, :dkey, 'email', 'HOLD_REMINDER_TEST',
                        'BOOKING', :bid, '{}'::jsonb, 'PENDING', 0, :due
                    )
                    """
                ),
                {
                    "id": outbox_id,
                    "oid": BLR01_ID,
                    "dkey": delivery_key,
                    "bid": hold_id,
                    "due": datetime(2027, 1, 9, 13, 50, tzinfo=UTC),
                },
            )

    async with AsyncSession(reset_db) as session:
        summary = await run_worker_once(session)

    assert summary["outlets"] >= 2
    assert summary["expired"] >= 1
    assert summary["outbox_processed"] >= 1

    async with AsyncSession(reset_db) as session:
        async with session.begin():
            await set_tenant_context(session, BLR01_ID)
            booking_status = await session.scalar(
                text("SELECT status FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": BLR01_ID, "bid": hold_id},
            )
            outbox_status = await session.scalar(
                text("SELECT status FROM outbox WHERE outlet_id = :oid AND id = :id"),
                {"oid": BLR01_ID, "id": outbox_id},
            )

    assert booking_status == "EXPIRED"
    assert outbox_status == "DELIVERED"
