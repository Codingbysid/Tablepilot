from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.api.v1.auth import require_staff_actor
from app.core.security import parse_if_match
from app.services.actions_service import execute_team_action
from app.services.floor_editor_service import publish_floor_draft, save_floor_draft
from app.services.operations_service import get_floor_snapshot, get_recommendations
from app.services.tx import Actor

router = APIRouter(tags=["operations"])


class TeamActionRequest(BaseModel):
    action: str
    payload: dict[str, Any] = Field(default_factory=dict)


class FloorDraftRequest(BaseModel):
    sections: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    combinations: list[dict[str, Any]] = Field(default_factory=list)


@router.get("/outlets/{outlet_id}/floor")
async def outlet_floor(
    outlet_id: UUID,
    at_offset_minutes: int = Query(default=0, ge=0, le=90),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_floor_snapshot(
        db,
        outlet_id=outlet_id,
        actor=actor,
        at_offset_minutes=at_offset_minutes,
    )


@router.get("/outlets/{outlet_id}/recommendations")
async def outlet_recommendations(
    outlet_id: UUID,
    party_size: int | None = Query(default=None, ge=1, le=20),
    required_features: list[str] = Query(default=[]),
    queue_entry_id: UUID | None = Query(default=None),
    booking_id: UUID | None = Query(default=None),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_recommendations(
        db,
        outlet_id=outlet_id,
        actor=actor,
        party_size=party_size,
        required_features=required_features,
        queue_entry_id=queue_entry_id,
        booking_id=booking_id,
    )


@router.post("/outlets/{outlet_id}/actions")
async def outlet_actions(
    outlet_id: UUID,
    body: TeamActionRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    if_match: str | None = Header(default=None, alias="If-Match"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    expected_version = parse_if_match(if_match)
    outcome = await execute_team_action(
        db,
        outlet_id=outlet_id,
        actor=actor,
        action=body.action,
        payload=body.payload,
        idempotency_key=idempotency_key,
        expected_version=expected_version,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.put("/outlets/{outlet_id}/floor-draft")
async def update_floor_draft(
    outlet_id: UUID,
    body: FloorDraftRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await save_floor_draft(
        db,
        outlet_id=outlet_id,
        actor=actor,
        sections=body.sections,
        tables=body.tables,
        combinations=body.combinations,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.post("/outlets/{outlet_id}/publish")
async def publish_floor(
    outlet_id: UUID,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await publish_floor_draft(
        db,
        outlet_id=outlet_id,
        actor=actor,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)
