from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.api.v1.auth import require_staff_actor
from app.services.intelligence_service import (
    get_demand_and_staffing_forecast,
    get_shift_report,
    log_staffing_decision,
    process_bill_import,
    upsert_roster,
)
from app.services.tx import Actor

router = APIRouter(tags=["intelligence"])


class ImportBillsRequest(BaseModel):
    mode: str = Field(..., examples=["PREVIEW", "COMMIT", "MANUAL"])
    csv_text: str | None = None
    manual_rows: list[dict[str, Any]] | None = None


class RosterRequest(BaseModel):
    service_date: date
    shift_name: str = "Dinner"
    assignments: list[dict[str, Any]] = Field(default_factory=list)


class StaffingDecisionRequest(BaseModel):
    service_date: date
    decision: str = Field(..., examples=["ACCEPTED", "DISMISSED"])
    reason: str = Field(..., min_length=1, max_length=300)
    recommendation_summary: dict[str, Any] = Field(default_factory=dict)


@router.get("/outlets/{outlet_id}/reports")
async def outlet_reports(
    outlet_id: UUID,
    service_date: date = Query(..., alias="date"),
    shift: str = Query(default="Dinner"),
    section: str | None = Query(default=None),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_shift_report(
        db,
        outlet_id=outlet_id,
        actor=actor,
        service_date=service_date,
        shift_name=shift,
        section_code=section,
    )


@router.post("/outlets/{outlet_id}/imports")
async def outlet_imports(
    outlet_id: UUID,
    body: ImportBillsRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await process_bill_import(
        db,
        outlet_id=outlet_id,
        actor=actor,
        mode=body.mode,
        csv_text=body.csv_text,
        manual_rows=body.manual_rows,
    )


@router.get("/outlets/{outlet_id}/forecast")
async def outlet_forecast(
    outlet_id: UUID,
    service_date: date | None = Query(default=None, alias="date"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_demand_and_staffing_forecast(
        db,
        outlet_id=outlet_id,
        actor=actor,
        service_date=service_date,
    )


@router.post("/outlets/{outlet_id}/roster")
async def outlet_roster(
    outlet_id: UUID,
    body: RosterRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await upsert_roster(
        db,
        outlet_id=outlet_id,
        actor=actor,
        service_date=body.service_date,
        shift_name=body.shift_name,
        assignments=body.assignments,
    )


@router.post("/outlets/{outlet_id}/staffing-decisions")
async def outlet_staffing_decision(
    outlet_id: UUID,
    body: StaffingDecisionRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await log_staffing_decision(
        db,
        outlet_id=outlet_id,
        actor=actor,
        service_date=body.service_date,
        decision=body.decision,
        reason=body.reason,
        recommendation_summary=body.recommendation_summary,
    )
