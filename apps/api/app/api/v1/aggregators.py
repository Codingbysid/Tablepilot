from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.channels import AggregatorSource, ExternalBookingPayload
from app.adapters.db import get_db, set_tenant_context
from app.api.v1.auth import require_staff_actor
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import rate_limit_dependency
from app.services.aggregator_service import (
    get_aggregator_secret,
    ingest_external_booking,
    list_external_commitments,
    parse_aggregator_text_deterministic,
    resolve_external_commitment,
    verify_aggregator_signature,
)
from app.services.booking_service import verify_staff_membership
from app.services.tx import Actor

router = APIRouter(tags=["aggregators"])
_webhook_rl = rate_limit_dependency("webhook", lambda: get_settings().RATE_LIMIT_WEBHOOK_PER_MINUTE)


class ParseImportRequest(BaseModel):
    raw_text: str = Field(..., min_length=3, max_length=4000)
    mode: Literal["PREVIEW", "COMMIT"] = "PREVIEW"
    default_source: AggregatorSource = AggregatorSource.SWIGGY_DINEOUT


class ResolveCommitmentRequest(BaseModel):
    resolution_action: str = Field(default="mark_contacted_resolved")
    resolution_note: str = Field(..., min_length=1, max_length=400)


class SimulateAggregatorRequest(BaseModel):
    source: AggregatorSource = AggregatorSource.DISTRICT
    guest_name: str = "District Conflict Guest"
    party_size: int = 4
    scheduled_at: datetime = Field(
        default_factory=lambda: datetime.fromisoformat("2027-01-09T20:00:00+05:30")
    )
    required_features: list[str] = Field(default_factory=lambda: ["step_free"])
    is_discount_voucher_only: bool = False
    external_booking_id: str | None = None


@router.post("/webhooks/aggregators/{source}", dependencies=[Depends(_webhook_rl)])
async def aggregator_webhook(
    source: AggregatorSource,
    request: Request,
    x_aggregator_signature: str | None = Header(default=None, alias="X-Aggregator-Signature"),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    raw_body = await request.body()
    secret = get_aggregator_secret(source)
    if not verify_aggregator_signature(raw_body, x_aggregator_signature, secret):
        raise AppError(401, "INVALID_SIGNATURE", f"Invalid X-Aggregator-Signature for {source.value}.")

    try:
        body = await request.json()
    except (ValueError, TypeError) as exc:
        raise AppError(422, "INVALID_WEBHOOK_PAYLOAD", "Malformed JSON body.") from exc
    if not isinstance(body, dict):
        raise AppError(422, "INVALID_WEBHOOK_PAYLOAD", "Webhook payload must be a JSON object.")

    body["source"] = source.value
    try:
        payload = ExternalBookingPayload(**body)
    except ValidationError as exc:
        raise AppError(
            422, "INVALID_WEBHOOK_PAYLOAD", f"Invalid aggregator payload: {exc.errors()}"
        ) from exc
    outcome = await ingest_external_booking(db, payload=payload)
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.get("/outlets/{outlet_id}/aggregators/commitments")
async def get_commitments(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await list_external_commitments(db, outlet_id=outlet_id, actor=actor)
    return {
        "commitments": items,
        "needs_review_count": sum(1 for i in items if i["status"] == "NEEDS_REVIEW"),
    }


@router.post("/outlets/{outlet_id}/aggregators/parse-import")
async def parse_and_import_aggregator_text(
    outlet_id: UUID,
    body: ParseImportRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="host")
        outlet_code = await db.scalar(
            text("SELECT code FROM outlets WHERE id = :oid"),
            {"oid": outlet_id},
        )
    if not outlet_code:
        raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")

    parsed = parse_aggregator_text_deterministic(
        body.raw_text,
        outlet_code=str(outlet_code),
        default_source=body.default_source,
    )
    if body.mode == "PREVIEW":
        return JSONResponse(
            status_code=200,
            content={"mode": "PREVIEW", "parsed": parsed.model_dump(mode="json")},
        )

    outcome = await ingest_external_booking(
        db,
        payload=parsed,
        actor=actor,
        idempotency_key=idempotency_key or f"paste-{parsed.source.value}-{parsed.external_booking_id}",
    )
    return JSONResponse(
        status_code=outcome.status_code,
        content={"mode": "COMMIT", "parsed": parsed.model_dump(mode="json"), "result": outcome.body},
    )


@router.post("/outlets/{outlet_id}/aggregators/commitments/{commitment_id}/resolve")
async def resolve_commitment_endpoint(
    outlet_id: UUID,
    commitment_id: UUID,
    body: ResolveCommitmentRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    key = idempotency_key or f"resolve-{commitment_id}-{uuid4()}"
    outcome = await resolve_external_commitment(
        db,
        outlet_id=outlet_id,
        commitment_id=commitment_id,
        actor=actor,
        resolution_action=body.resolution_action,
        resolution_note=body.resolution_note,
        idempotency_key=key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.post("/outlets/{outlet_id}/aggregators/simulate")
async def simulate_aggregator_webhook(
    outlet_id: UUID,
    body: SimulateAggregatorRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    settings = get_settings()
    if settings.is_production or not settings.demo_features_enabled:
        raise AppError(404, "NOT_FOUND", "Aggregator simulator is disabled in production.")

    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="host")
        outlet_code = await db.scalar(
            text("SELECT code FROM outlets WHERE id = :oid"),
            {"oid": outlet_id},
        )
    if not outlet_code:
        raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")

    ext_id = body.external_booking_id or f"SIM-{body.source.value[:3].upper()}-{uuid4().hex[:6].upper()}"
    payload = ExternalBookingPayload(
        source=body.source,
        external_booking_id=ext_id,
        outlet_code=str(outlet_code),
        event_type="CREATED",
        guest_name=body.guest_name,
        party_size=body.party_size,
        scheduled_at=body.scheduled_at.astimezone(UTC),
        required_features=body.required_features,
        is_discount_voucher_only=body.is_discount_voucher_only,
        raw_payload={"simulated": True},
    )
    outcome = await ingest_external_booking(db, payload=payload, actor=actor)
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)
