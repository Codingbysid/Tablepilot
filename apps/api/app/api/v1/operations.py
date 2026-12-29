from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.api.v1.action_payloads import validate_team_action_payload
from app.api.v1.auth import require_staff_actor
from app.core.security import parse_if_match
from app.services.actions_service import execute_team_action
from app.services.floor_editor_service import (
    get_floor_draft,
    list_floor_versions,
    preview_floor_publish,
    publish_floor_draft,
    restore_floor_version,
    save_floor_draft,
)
from app.services.operations_service import (
    get_floor_snapshot,
    get_outlet_context,
    get_recommendations,
)
from app.services.r4_queries import get_reservations_and_timeline, get_walkin_preview
from app.services.r6_coordination import (
    act_on_service_task,
    create_service_task,
    execute_staff_coordination_action,
    get_staff_coordination_snapshot,
    list_service_tasks,
)
from app.services.reassignment_service import (
    apply_reassignment,
    close_end_of_service,
    dismiss_reassignment,
    evaluate_reassignments,
    get_command_centre,
    get_end_of_service,
    update_alert_state,
)
from app.services.tx import Actor

router = APIRouter(tags=["operations"])


class TeamActionRequest(BaseModel):
    action: str
    payload: dict[str, Any] = Field(default_factory=dict)


class FloorDraftRequest(BaseModel):
    sections: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    combinations: list[dict[str, Any]] = Field(default_factory=list)
    layout_metadata: dict[str, Any] | None = None
    expected_draft_revision: int | None = None
    notes: str | None = None


class PublishFloorRequest(BaseModel):
    draft_id: UUID | None = None
    expected_draft_revision: int | None = None


class CreateTaskRequest(BaseModel):
    section_code: str = Field(..., min_length=1, max_length=32)
    task_type: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=160)
    table_id: UUID | None = None
    session_id: UUID | None = None
    visit_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)
    priority: str = "NORMAL"
    assigned_to_user_id: str | None = None
    assigned_to_name: str | None = None
    dedup_key: str | None = None
    due_in_minutes: int | None = Field(default=None, ge=1, le=240)


class TaskActionRequest(BaseModel):
    action: str
    payload: dict[str, Any] = Field(default_factory=dict)


class StaffCoordinationActionRequest(BaseModel):
    action: str
    payload: dict[str, Any] = Field(default_factory=dict)


@router.get("/outlets/{outlet_id}/context")
async def outlet_context(
    outlet_id: UUID,
    include_queue: bool = Query(default=False),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_outlet_context(
        db,
        outlet_id=outlet_id,
        actor=actor,
        include_queue=include_queue,
    )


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


@router.get("/outlets/{outlet_id}/walkin-preview")
async def outlet_walkin_preview(
    outlet_id: UUID,
    party_size: int = Query(..., ge=1, le=30),
    required_features: list[str] = Query(default=[]),
    optional_preferences: list[str] = Query(default=[]),
    preferred_section: str | None = Query(default=None),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_walkin_preview(
        db,
        outlet_id=outlet_id,
        actor=actor,
        party_size=party_size,
        required_features=required_features,
        optional_preferences=optional_preferences,
        preferred_section=preferred_section,
    )


@router.get("/outlets/{outlet_id}/reservations")
async def outlet_reservations(
    outlet_id: UUID,
    service_date: date | None = Query(default=None, alias="date"),
    status: str | None = Query(default=None),
    source: str | None = Query(default=None),
    section: str | None = Query(default=None),
    min_party_size: int | None = Query(default=None, ge=1, le=30),
    required_feature: str | None = Query(default=None),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_reservations_and_timeline(
        db,
        outlet_id=outlet_id,
        actor=actor,
        service_date=service_date,
        status_filter=status,
        source_filter=source,
        section_filter=section,
        min_party_size=min_party_size,
        required_feature=required_feature,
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
    validate_team_action_payload(body.action, body.payload)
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


@router.get("/outlets/{outlet_id}/floor-draft")
async def fetch_floor_draft(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_floor_draft(db, outlet_id=outlet_id, actor=actor)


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
        layout_metadata=body.layout_metadata,
        expected_draft_revision=body.expected_draft_revision,
        notes=body.notes,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.post("/outlets/{outlet_id}/floor-draft/preview")
async def preview_floor_draft(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await preview_floor_publish(db, outlet_id=outlet_id, actor=actor)


@router.get("/outlets/{outlet_id}/floor-versions")
async def get_floor_versions(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await list_floor_versions(db, outlet_id=outlet_id, actor=actor)


@router.post("/outlets/{outlet_id}/floor-versions/{version_id}/restore")
async def restore_version_to_draft(
    outlet_id: UUID,
    version_id: UUID,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await restore_floor_version(
        db,
        outlet_id=outlet_id,
        actor=actor,
        version_id=version_id,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.post("/outlets/{outlet_id}/publish")
async def publish_floor(
    outlet_id: UUID,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    body: PublishFloorRequest | None = Body(default=None),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await publish_floor_draft(
        db,
        outlet_id=outlet_id,
        actor=actor,
        idempotency_key=idempotency_key,
        draft_id=body.draft_id if body else None,
        expected_draft_revision=body.expected_draft_revision if body else None,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


# --- R6: Service Tasks & Live Staff Coordination ---


@router.get("/outlets/{outlet_id}/tasks")
async def get_tasks(
    outlet_id: UUID,
    status: str | None = Query(default=None),
    section: str | None = Query(default=None),
    include_completed: bool = Query(default=False),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await list_service_tasks(
        db,
        outlet_id=outlet_id,
        actor=actor,
        status_filter=status,
        section_filter=section,
        include_completed=include_completed,
    )


@router.post("/outlets/{outlet_id}/tasks")
async def post_task(
    outlet_id: UUID,
    body: CreateTaskRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await create_service_task(
        db,
        outlet_id=outlet_id,
        actor=actor,
        section_code=body.section_code,
        task_type=body.task_type,
        title=body.title,
        table_id=body.table_id,
        session_id=body.session_id,
        visit_id=body.visit_id,
        notes=body.notes,
        priority=body.priority,
        assigned_to_user_id=body.assigned_to_user_id,
        assigned_to_name=body.assigned_to_name,
        dedup_key=body.dedup_key,
        due_in_minutes=body.due_in_minutes,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.post("/outlets/{outlet_id}/tasks/{task_id}/actions")
async def post_task_action(
    outlet_id: UUID,
    task_id: UUID,
    body: TaskActionRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    if_match: str | None = Header(default=None, alias="If-Match"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await act_on_service_task(
        db,
        outlet_id=outlet_id,
        task_id=task_id,
        actor=actor,
        action=body.action,
        payload=body.payload,
        idempotency_key=idempotency_key,
        expected_version=parse_if_match(if_match),
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)


@router.get("/outlets/{outlet_id}/staff-coordination")
async def get_staff_coordination(
    outlet_id: UUID,
    service_date: date | None = Query(default=None, alias="date"),
    shift: str = Query(default="Dinner"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_staff_coordination_snapshot(
        db,
        outlet_id=outlet_id,
        actor=actor,
        service_date=service_date,
        shift_name=shift,
    )


@router.post("/outlets/{outlet_id}/staff-coordination/actions")
async def post_staff_coordination_action(
    outlet_id: UUID,
    body: StaffCoordinationActionRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    if_match: str | None = Header(default=None, alias="If-Match"),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await execute_staff_coordination_action(
        db,
        outlet_id=outlet_id,
        actor=actor,
        action=body.action,
        payload=body.payload,
        idempotency_key=idempotency_key,
        expected_version=parse_if_match(if_match),
    )
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)

class ReassignmentDecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=300)
    reason: str | None = Field(default=None, max_length=300)


class AlertStateRequest(BaseModel):
    action: str = Field(..., min_length=3, max_length=24)
    snooze_minutes: int | None = Field(default=None, ge=1, le=120)
    assigned_to_user_id: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=300)


class EndOfServiceCloseRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=500)


@router.get("/outlets/{outlet_id}/command-centre")
async def outlet_command_centre(
    outlet_id: UUID,
    horizon_minutes: int = Query(default=120, ge=30, le=360),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_command_centre(
        db,
        outlet_id=outlet_id,
        actor=actor,
        horizon_minutes=horizon_minutes,
    )


@router.post("/outlets/{outlet_id}/reassignments/evaluate")
async def post_evaluate_reassignments(
    outlet_id: UUID,
    horizon_minutes: int = Query(default=120, ge=30, le=360),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await evaluate_reassignments(
        db,
        outlet_id=outlet_id,
        actor=actor,
        horizon_minutes=horizon_minutes,
    )


@router.post("/outlets/{outlet_id}/reassignments/{rec_id}/apply")
async def post_apply_reassignment(
    outlet_id: UUID,
    rec_id: UUID,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    body: ReassignmentDecisionRequest = Body(default_factory=ReassignmentDecisionRequest),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    outcome = await apply_reassignment(
        db,
        outlet_id=outlet_id,
        rec_id=rec_id,
        actor=actor,
        idempotency_key=idempotency_key,
        note=body.note,
    )
    resp = JSONResponse(status_code=outcome.status_code, content=outcome.body)
    if outcome.replayed:
        resp.headers["X-Idempotent-Replay"] = "true"
    return resp


@router.post("/outlets/{outlet_id}/reassignments/{rec_id}/dismiss")
async def post_dismiss_reassignment(
    outlet_id: UUID,
    rec_id: UUID,
    body: ReassignmentDecisionRequest = Body(default_factory=ReassignmentDecisionRequest),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await dismiss_reassignment(
        db,
        outlet_id=outlet_id,
        rec_id=rec_id,
        actor=actor,
        reason=body.reason or body.note,
    )


@router.post("/outlets/{outlet_id}/alerts/{alert_key:path}/state")
async def post_alert_state(
    outlet_id: UUID,
    alert_key: str,
    body: AlertStateRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await update_alert_state(
        db,
        outlet_id=outlet_id,
        alert_key=alert_key,
        actor=actor,
        action=body.action,
        snooze_minutes=body.snooze_minutes,
        assigned_to_user_id=body.assigned_to_user_id,
        note=body.note,
    )


@router.get("/outlets/{outlet_id}/end-of-service")
async def get_eos(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_end_of_service(db, outlet_id=outlet_id, actor=actor)


@router.post("/outlets/{outlet_id}/end-of-service/close")
async def post_eos_close(
    outlet_id: UUID,
    body: EndOfServiceCloseRequest = Body(default_factory=EndOfServiceCloseRequest),
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await close_end_of_service(db, outlet_id=outlet_id, actor=actor, notes=body.notes)
