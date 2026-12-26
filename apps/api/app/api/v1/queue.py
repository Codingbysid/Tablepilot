from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.api.v1.auth import _set_cookie, require_booking_actor
from app.core.config import get_settings
from app.core.rate_limit import rate_limit_dependency
from app.core.security import GUEST_COOKIE_NAME, sign_session
from app.services.booking_service import resolve_guest_grant
from app.services.operations_service import (
    get_queue_entry_guest,
    guest_queue_action,
    join_public_queue,
)
from app.services.tx import Actor

router = APIRouter(tags=["queue"])
_public_rl = rate_limit_dependency("public", lambda: get_settings().RATE_LIMIT_PUBLIC_PER_MINUTE)


class JoinQueueRequest(BaseModel):
    guest_display_name: str = Field(..., min_length=1, max_length=120)
    party_size: int = Field(..., ge=1, le=20)
    contact_method: Literal["phone", "email", "whatsapp"] | None = "phone"
    contact_value: str | None = Field(default=None, max_length=160)
    required_features: list[str] = Field(default_factory=list)
    optional_preferences: list[str] = Field(default_factory=list)
    service_notes: str | None = Field(default=None, max_length=500)


class QueueActionRequest(BaseModel):
    action: Literal["acknowledge", "leave"]


@router.post("/public/{slug}/queue", status_code=201, dependencies=[Depends(_public_rl)])
async def public_join_queue(
    slug: str,
    body: JoinQueueRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await join_public_queue(
        db,
        slug=slug,
        guest_display_name=body.guest_display_name,
        contact_method=body.contact_method,
        contact_value=body.contact_value,
        party_size=body.party_size,
        required_features=body.required_features,
        optional_preferences=body.optional_preferences,
        service_notes=body.service_notes,
        idempotency_key=idempotency_key,
    )
    resp = JSONResponse(status_code=outcome.status_code, content=outcome.body)
    raw_token = outcome.body.get("queue_token")
    if raw_token and isinstance(raw_token, str):
        grant = await resolve_guest_grant(db, raw_token)
        signed = sign_session(
            {
                "kind": "guest",
                "grant_id": str(grant["id"]),
                "outlet_id": str(grant["outlet_id"]),
                "resource_type": grant["resource_type"],
                "resource_id": str(grant["resource_id"]),
            },
            ttl_seconds=86400 * 7,
        )
        _set_cookie(resp, GUEST_COOKIE_NAME, signed, max_age=86400 * 7)
    return resp


@router.get("/queue/{queue_id}")
async def read_queue_entry(
    queue_id: UUID,
    actor: Actor = Depends(require_booking_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    return await get_queue_entry_guest(db, queue_id=queue_id, actor=actor)


@router.post("/queue/{queue_id}/actions")
async def perform_queue_action(
    queue_id: UUID,
    body: QueueActionRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_booking_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await guest_queue_action(
        db,
        queue_id=queue_id,
        actor=actor,
        action=body.action,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)
