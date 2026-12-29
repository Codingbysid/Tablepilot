"""R9 Pilot Readiness, Pilot Mode, Shadow Observations, Metrics Comparison & Reservation CSV Import API."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.api.v1.auth import require_staff_actor
from app.services.intelligence_service import get_pilot_metrics_comparison
from app.services.pilot_mode_service import (
    create_pilot_period,
    get_pilot_status,
    record_shadow_observation,
    set_outlet_pilot_mode,
)
from app.services.reservation_import_service import (
    commit_reservation_import,
    list_reservation_imports,
    preview_reservation_import,
)
from app.services.tx import Actor

router = APIRouter(tags=["pilot"])


class SetPilotModeRequest(BaseModel):
    mode: str = Field(..., min_length=3, max_length=16)
    reason: str | None = Field(default=None, max_length=300)


class CreatePilotPeriodRequest(BaseModel):
    phase: str = Field(..., min_length=3, max_length=16)
    start_date: date
    end_date: date
    notes: str | None = Field(default=None, max_length=500)


class ShadowObservationRequest(BaseModel):
    decision_type: str = Field(..., min_length=2, max_length=64)
    recommended: dict[str, Any] = Field(default_factory=dict)
    actual: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=500)


class ReservationImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=1, max_length=500_000)
    column_mapping: dict[str, str] = Field(default_factory=dict)
    source_filename: str | None = Field(default=None, max_length=200)
    allow_historical_status: bool = True


@router.get("/outlets/{outlet_id}/pilot/status")
async def pilot_status(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_pilot_status(db, outlet_id=outlet_id, actor=actor)


@router.put("/outlets/{outlet_id}/pilot/mode")
async def update_pilot_mode(
    outlet_id: UUID,
    body: SetPilotModeRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await set_outlet_pilot_mode(
        db,
        outlet_id=outlet_id,
        actor=actor,
        mode=body.mode,
        reason=body.reason,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.post("/outlets/{outlet_id}/pilot/periods", status_code=201)
async def add_pilot_period(
    outlet_id: UUID,
    body: CreatePilotPeriodRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await create_pilot_period(
        db,
        outlet_id=outlet_id,
        actor=actor,
        phase=body.phase,
        start_date=body.start_date,
        end_date=body.end_date,
        notes=body.notes,
    )


@router.post("/outlets/{outlet_id}/pilot/shadow-observations", status_code=201)
async def log_shadow_observation(
    outlet_id: UUID,
    body: ShadowObservationRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await record_shadow_observation(
        db,
        outlet_id=outlet_id,
        actor=actor,
        decision_type=body.decision_type,
        recommended=body.recommended,
        actual=body.actual,
        notes=body.notes,
    )


@router.get("/outlets/{outlet_id}/pilot/metrics")
async def pilot_metrics(
    outlet_id: UUID,
    baseline_start: date | None = Query(default=None),
    baseline_end: date | None = Query(default=None),
    assisted_start: date | None = Query(default=None),
    assisted_end: date | None = Query(default=None),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_pilot_metrics_comparison(
        db,
        outlet_id=outlet_id,
        actor=actor,
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        assisted_start=assisted_start,
        assisted_end=assisted_end,
    )


@router.post("/outlets/{outlet_id}/reservations/imports/preview")
async def preview_import(
    outlet_id: UUID,
    body: ReservationImportRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await preview_reservation_import(
        db,
        outlet_id=outlet_id,
        actor=actor,
        csv_text=body.csv_text,
        column_mapping=body.column_mapping,
        source_filename=body.source_filename,
        allow_historical_status=body.allow_historical_status,
    )


@router.post("/outlets/{outlet_id}/reservations/imports/commit")
async def commit_import(
    outlet_id: UUID,
    body: ReservationImportRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await commit_reservation_import(
        db,
        outlet_id=outlet_id,
        actor=actor,
        csv_text=body.csv_text,
        idempotency_key=idempotency_key,
        column_mapping=body.column_mapping,
        source_filename=body.source_filename,
        allow_historical_status=body.allow_historical_status,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.get("/outlets/{outlet_id}/reservations/imports")
async def get_imports(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await list_reservation_imports(db, outlet_id=outlet_id, actor=actor)
