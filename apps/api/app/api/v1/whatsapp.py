from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.channels import WhatsAppInboundMessage
from app.adapters.db import get_db, set_tenant_context
from app.adapters.whatsapp import verify_meta_signature
from app.api.v1.auth import require_staff_actor
from app.core.config import get_settings
from app.core.errors import AppError
from app.services.booking_service import verify_staff_membership
from app.services.tx import Actor
from app.services.whatsapp_agent import get_whatsapp_dashboard, handle_inbound_whatsapp

router = APIRouter(tags=["whatsapp"])


class SimulateWhatsAppRequest(BaseModel):
    from_phone_e164: str = Field(default="+919000012345")
    text: str = Field(..., min_length=1, max_length=1000)
    provider_message_id: str | None = None


@router.get("/webhooks/whatsapp")
async def verify_whatsapp_webhook(
    hub_mode: str = Query(default="", alias="hub.mode"),
    hub_verify_token: str = Query(default="", alias="hub.verify_token"),
    hub_challenge: str = Query(default="", alias="hub.challenge"),
) -> PlainTextResponse:
    settings = get_settings()
    if hub_mode == "subscribe" and hub_verify_token == settings.WHATSAPP_VERIFY_TOKEN:
        return PlainTextResponse(content=hub_challenge, status_code=200)
    raise AppError(403, "INVALID_VERIFY_TOKEN", "WhatsApp webhook verification failed.")


@router.post("/webhooks/whatsapp")
async def inbound_whatsapp_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_body = await request.body()
    settings = get_settings()
    if settings.WHATSAPP_MODE.lower() == "live":
        if not verify_meta_signature(raw_body, x_hub_signature_256, settings.WHATSAPP_APP_SECRET or ""):
            raise AppError(401, "INVALID_SIGNATURE", "Invalid X-Hub-Signature-256 header.")

    body = await request.json()
    # Support normalized WhatsAppInboundMessage OR Meta Cloud API webhook payload
    if "provider_message_id" in body and "outlet_slug" in body:
        msg = WhatsAppInboundMessage(**body)
    else:
        try:
            entry = body["entry"][0]["changes"][0]["value"]
            raw_msg = entry["messages"][0]
            outlet_slug = str(entry.get("metadata", {}).get("outlet_slug") or "blr-01")
            msg = WhatsAppInboundMessage(
                provider_message_id=str(raw_msg["id"]),
                from_phone_e164=f"+{str(raw_msg['from']).lstrip('+')}",
                outlet_slug=outlet_slug,
                text=str(raw_msg["text"]["body"]),
                received_at=datetime.now(UTC),
            )
        except Exception as exc:
            raise AppError(422, "INVALID_WEBHOOK_PAYLOAD", f"Could not parse WhatsApp webhook: {exc}") from exc

    return await handle_inbound_whatsapp(db, msg=msg)


@router.get("/outlets/{outlet_id}/whatsapp")
async def outlet_whatsapp_status(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_whatsapp_dashboard(db, outlet_id=outlet_id, actor=actor)


@router.post("/outlets/{outlet_id}/whatsapp/simulate")
async def simulate_whatsapp_message(
    outlet_id: UUID,
    body: SimulateWhatsAppRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    if settings.is_production or not settings.demo_features_enabled:
        raise AppError(404, "NOT_FOUND", "WhatsApp simulator is disabled in production.")

    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="host")
        slug = await db.scalar(
            text("SELECT slug FROM outlets WHERE id = :oid"),
            {"oid": outlet_id},
        )
    if not slug:
        raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")

    msg = WhatsAppInboundMessage(
        provider_message_id=body.provider_message_id or f"sim-{uuid4()}",
        from_phone_e164=body.from_phone_e164,
        outlet_slug=str(slug),
        text=body.text,
        received_at=datetime.now(UTC),
    )
    return await handle_inbound_whatsapp(db, msg=msg)
