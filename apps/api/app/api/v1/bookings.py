from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.api.v1.auth import (
    _set_cookie,
    get_optional_guest_actor,
    require_booking_actor,
)
from app.api.v1.schemas import (
    CancelBookingRequest,
    ConfirmHoldRequest,
    CreateHoldRequest,
    ModifyBookingRequest,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import rate_limit_dependency
from app.core.security import GUEST_COOKIE_NAME, parse_if_match, sign_session
from app.services.booking_service import (
    cancel_booking,
    confirm_guest_hold,
    create_guest_hold,
    get_booking,
    get_public_availability,
    modify_booking_atomic,
    resolve_guest_grant,
)
from app.services.tx import Actor

router = APIRouter(tags=["bookings"])
_public_rl = rate_limit_dependency("public", lambda: get_settings().RATE_LIMIT_PUBLIC_PER_MINUTE)


@router.get("/public/{slug}/availability", dependencies=[Depends(_public_rl)])
async def public_availability(
    slug: str,
    service_date: date | None = Query(default=None, alias="date"),
    party_size: int = Query(..., ge=1, le=20),
    required_features: list[str] = Query(default=[]),
    optional_preferences: list[str] = Query(default=[]),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    return await get_public_availability(
        db,
        slug=slug,
        service_date=service_date,
        party_size=party_size,
        required_features=required_features,
        optional_preferences=optional_preferences,
    )


@router.post("/public/{slug}/holds", status_code=201, dependencies=[Depends(_public_rl)])
async def public_create_hold(
    slug: str,
    body: CreateHoldRequest,
    request: Request,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    client_host = request.client.host if request.client else "unknown"
    outcome = await create_guest_hold(
        db,
        slug=slug,
        start_utc=body.start_utc,
        party_size=body.party_size,
        required_features=body.required_features,
        optional_preferences=body.optional_preferences,
        service_notes=body.service_notes,
        idempotency_key=idempotency_key,
        actor_key=client_host,
    )
    resp = JSONResponse(status_code=outcome.status_code, content=outcome.body)
    raw_token = outcome.body.get("management_token")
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
    resp.headers["ETag"] = f'"{outcome.body.get("version", 1)}"'
    if outcome.replayed:
        resp.headers["X-Idempotent-Replay"] = "true"
    return resp


@router.post("/holds/{hold_id}/confirm", dependencies=[Depends(_public_rl)])
async def confirm_hold_endpoint(
    hold_id: UUID,
    body: ConfirmHoldRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_booking_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await confirm_guest_hold(
        db,
        booking_id=hold_id,
        actor=actor,
        guest_display_name=body.guest_display_name,
        contact_method=body.contact_method,
        contact_value=body.contact_value,
        service_notes=body.service_notes,
        idempotency_key=idempotency_key,
    )
    resp = JSONResponse(status_code=outcome.status_code, content=outcome.body)
    resp.headers["ETag"] = f'"{outcome.body.get("version", 1)}"'
    if outcome.replayed:
        resp.headers["X-Idempotent-Replay"] = "true"
    return resp


@router.get("/bookings/{booking_id}")
async def read_booking(
    booking_id: UUID,
    response: Response,
    actor: Actor = Depends(require_booking_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    data = await get_booking(db, booking_id=booking_id, actor=actor)
    response.headers["ETag"] = f'"{data["version"]}"'
    return data


@router.patch("/bookings/{booking_id}")
async def update_booking(
    booking_id: UUID,
    body: ModifyBookingRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    if_match: str | None = Header(default=None, alias="If-Match"),
    actor: Actor = Depends(require_booking_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    expected_version = parse_if_match(if_match)
    if expected_version is None:
        raise AppError(428, "PRECONDITION_REQUIRED", "If-Match header with booking version is required.")
    outcome = await modify_booking_atomic(
        db,
        booking_id=booking_id,
        actor=actor,
        party_size=body.party_size,
        start_utc=body.start_utc,
        required_features=body.required_features,
        optional_preferences=body.optional_preferences,
        service_notes=body.service_notes,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
    )
    resp = JSONResponse(status_code=outcome.status_code, content=outcome.body)
    resp.headers["ETag"] = f'"{outcome.body.get("version", 1)}"'
    return resp


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking_endpoint(
    booking_id: UUID,
    body: CancelBookingRequest,
    request: Request,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    actor = get_optional_guest_actor(request) or await require_booking_actor(request)
    outcome = await cancel_booking(
        db,
        booking_id=booking_id,
        actor=actor,
        reason=body.reason,
        idempotency_key=idempotency_key,
    )
    resp = JSONResponse(status_code=outcome.status_code, content=outcome.body)
    resp.headers["ETag"] = f'"{outcome.body.get("version", 1)}"'
    return resp
