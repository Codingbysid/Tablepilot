from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services.tx import Actor, record_event

logger = logging.getLogger("tablepilot.whatsapp")


def hash_phone(phone_e164: str) -> str:
    cleaned = "".join(ch for ch in phone_e164 if ch.isdigit() or ch == "+")
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def mask_phone_ref(phone_e164: str) -> str:
    digits = "".join(ch for ch in phone_e164 if ch.isdigit())
    if len(digits) <= 4:
        return f"***{digits}"
    return f"***{digits[-4:]}"


def verify_meta_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> bool:
    if not app_secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    actual = signature_header.removeprefix("sha256=").strip()
    return hmac.compare_digest(expected, actual)


@dataclass(frozen=True)
class WhatsAppSendResult:
    delivered: bool
    provider: str
    status: str  # "SENT" | "SIMULATED" | "BLOCKED_OPT_OUT" | "BLOCKED_CAP_EXHAUSTED" | "FAILED"
    external_id: str | None = None
    reason: str | None = None


class WhatsAppProvider(Protocol):
    async def send_text(self, *, to_phone_e164: str, body: str, delivery_key: str) -> WhatsAppSendResult: ...


class FakeWhatsAppProvider:
    """In-memory fake WhatsApp provider for local dev and automated tests."""

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_text(
        self, *, to_phone_e164: str, body: str, delivery_key: str
    ) -> WhatsAppSendResult:
        ext_id = f"wamid.fake.{delivery_key[:16]}"
        self.sent.append(
            {
                "delivery_key": delivery_key,
                "to": mask_phone_ref(to_phone_e164),
                "body": body,
                "external_id": ext_id,
            }
        )
        return WhatsAppSendResult(
            delivered=True,
            provider="fake",
            status="SIMULATED",
            external_id=ext_id,
            reason="SIMULATED_LOCAL_ONLY",
        )


class MetaWhatsAppCloudProvider:
    """Meta WhatsApp Cloud API provider (active only when WHATSAPP_MODE=live)."""

    def __init__(self, access_token: str, phone_number_id: str) -> None:
        self._access_token = access_token
        self._phone_number_id = phone_number_id

    async def send_text(
        self, *, to_phone_e164: str, body: str, delivery_key: str
    ) -> WhatsAppSendResult:
        url = f"https://graph.facebook.com/v21.0/{self._phone_number_id}/messages"
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        payload = {
            "messaging_product": "whatsapp",
            "to": "".join(ch for ch in to_phone_e164 if ch.isdigit()),
            "type": "text",
            "text": {"body": body[:4000]},
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                return WhatsAppSendResult(
                    delivered=False,
                    provider="meta_cloud",
                    status="FAILED",
                    reason=f"HTTP_{resp.status_code}",
                )
            data = resp.json()
            msg_id = (data.get("messages") or [{}])[0].get("id")
            return WhatsAppSendResult(
                delivered=True,
                provider="meta_cloud",
                status="SENT",
                external_id=msg_id,
            )
        except Exception as exc:
            return WhatsAppSendResult(
                delivered=False,
                provider="meta_cloud",
                status="FAILED",
                reason=str(exc)[:200],
            )


_fake_wa_provider = FakeWhatsAppProvider()


def get_whatsapp_provider() -> WhatsAppProvider:
    settings = get_settings()
    if settings.WHATSAPP_MODE.lower() == "live":
        if not settings.WHATSAPP_ACCESS_TOKEN or not settings.WHATSAPP_PHONE_NUMBER_ID:
            raise RuntimeError("WHATSAPP_MODE=live requires WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID")
        return MetaWhatsAppCloudProvider(
            access_token=settings.WHATSAPP_ACCESS_TOKEN,
            phone_number_id=settings.WHATSAPP_PHONE_NUMBER_ID,
        )
    return _fake_wa_provider


async def send_whatsapp_message(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    thread_id: str,
    to_phone_e164: str,
    body: str,
    delivery_key: str,
    now_utc: datetime | None = None,
    bypass_opt_out: bool = False,
    current_revision: int | None = None,
) -> WhatsAppSendResult:
    """Consent-aware, usage-cap-enforced outbound WhatsApp sender.

    Caller must already have active tenant context set on `session`.
    """
    ts = (now_utc or datetime.now(UTC)).astimezone(UTC)
    ph = hash_phone(to_phone_e164)
    period_month = ts.strftime("%Y-%m")

    # 0. R9 SHADOW mode suppression: never send outbound guest messages in SHADOW mode
    outlet_mode = await session.scalar(
        text("SELECT pilot_mode FROM outlets WHERE id = :oid"),
        {"oid": outlet_id},
    )
    if str(outlet_mode or "").upper() == "SHADOW":
        await session.execute(
            text(
                """
                INSERT INTO whatsapp_messages (
                    id, outlet_id, thread_id, direction, provider_message_id, body, delivery_status, created_at
                ) VALUES (:id, :oid, :tid, 'OUTBOUND', NULL, :body, 'SUPPRESSED_SHADOW_MODE', :ts)
                """
            ),
            {
                "id": uuid4(),
                "oid": outlet_id,
                "tid": thread_id,
                "body": "[SUPPRESSED: SHADOW MODE]",
                "ts": ts,
            },
        )
        return WhatsAppSendResult(
            delivered=False,
            provider="policy",
            status="SUPPRESSED_SHADOW_MODE",
            reason="SUPPRESSED_SHADOW_MODE",
        )

    # 1. Opt-out / consent check
    if not bypass_opt_out:
        consent = (
            await session.execute(
                text(
                    """
                    SELECT opted_in FROM channel_consents
                    WHERE outlet_id = :oid AND phone_hash = :ph AND channel = 'whatsapp'
                    """
                ),
                {"oid": outlet_id, "ph": ph},
            )
        ).mappings().first()
        if consent is not None and not consent["opted_in"]:
            await session.execute(
                text(
                    """
                    INSERT INTO whatsapp_messages (
                        id, outlet_id, thread_id, direction, provider_message_id, body, delivery_status, created_at
                    ) VALUES (:id, :oid, :tid, 'OUTBOUND', NULL, :body, 'BLOCKED_OPT_OUT', :ts)
                    """
                ),
                {"id": uuid4(), "oid": outlet_id, "tid": thread_id, "body": "[SUPPRESSED: OPTED OUT]", "ts": ts},
            )
            return WhatsAppSendResult(
                delivered=False,
                provider="policy",
                status="BLOCKED_OPT_OUT",
                reason="RECIPIENT_OPTED_OUT",
            )

    # 2. Per-outlet monthly usage cap check
    cap = (
        await session.execute(
            text(
                """
                SELECT id, limit_count, used_count
                FROM channel_usage_caps
                WHERE outlet_id = :oid AND channel = 'whatsapp' AND period_month = :pm
                FOR UPDATE
                """
            ),
            {"oid": outlet_id, "pm": period_month},
        )
    ).mappings().first()
    if cap is not None and int(cap["used_count"]) >= int(cap["limit_count"]):
        if current_revision is not None:
            await record_event(
                session,
                outlet_id=outlet_id,
                revision=current_revision,
                actor=Actor(user_id="system:whatsapp", role="system", outlet_id=outlet_id),
                source="whatsapp",
                action="CHANNEL_CAP_EXHAUSTED",
                entity_type="OUTLET",
                entity_id=outlet_id,
                reason=f"WhatsApp cap reached ({cap['used_count']}/{cap['limit_count']}) for {period_month}",
                occurred_at=ts,
            )
        await session.execute(
            text(
                """
                INSERT INTO whatsapp_messages (
                    id, outlet_id, thread_id, direction, provider_message_id, body, delivery_status, created_at
                ) VALUES (:id, :oid, :tid, 'OUTBOUND', NULL, :body, 'BLOCKED_CAP_EXHAUSTED', :ts)
                """
            ),
            {"id": uuid4(), "oid": outlet_id, "tid": thread_id, "body": "[SUPPRESSED: USAGE CAP EXHAUSTED]", "ts": ts},
        )
        return WhatsAppSendResult(
            delivered=False,
            provider="policy",
            status="BLOCKED_CAP_EXHAUSTED",
            reason="USAGE_CAP_EXHAUSTED",
        )

    provider = get_whatsapp_provider()
    res = await provider.send_text(
        to_phone_e164=to_phone_e164,
        body=body,
        delivery_key=delivery_key,
    )

    if res.delivered and cap is not None:
        await session.execute(
            text(
                """
                UPDATE channel_usage_caps
                SET used_count = used_count + 1, updated_at = :ts
                WHERE outlet_id = :oid AND id = :cid
                """
            ),
            {"oid": outlet_id, "cid": cap["id"], "ts": ts},
        )

    await session.execute(
        text(
            """
            INSERT INTO whatsapp_messages (
                id, outlet_id, thread_id, direction, provider_message_id, body, delivery_status, created_at
            ) VALUES (:id, :oid, :tid, 'OUTBOUND', :pmid, :body, :st, :ts)
            """
        ),
        {
            "id": uuid4(),
            "oid": outlet_id,
            "tid": thread_id,
            "pmid": res.external_id,
            "body": body,
            "st": res.status,
            "ts": ts,
        },
    )
    return res
