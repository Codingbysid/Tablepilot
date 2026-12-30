"""Pydantic request payload validation for /v1/outlets/{id}/actions (R9.1 M-02)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from app.core.errors import AppError


class _BasePayload(BaseModel):
    model_config = ConfigDict(extra="allow")


class _BookingIdPayload(_BasePayload):
    booking_id: UUID


class _SessionIdPayload(_BasePayload):
    session_id: UUID


class _QueueIdPayload(_BasePayload):
    queue_entry_id: UUID


class _UpdateMealStagePayload(_SessionIdPayload):
    meal_stage: str


class _MovePartyPayload(_SessionIdPayload):
    destination_table_id: str | None = None
    table_id: str | None = None

    @model_validator(mode="after")
    def _require_dest(self) -> _MovePartyPayload:
        if not (self.destination_table_id or self.table_id):
            raise ValueError("destination_table_id or table_id is required")
        return self


class _TableRefPayload(_BasePayload):
    table_id: str | None = None
    table_label: str | None = None

    @model_validator(mode="after")
    def _require_table(self) -> _TableRefPayload:
        if not (self.table_id or self.table_label):
            raise ValueError("table_id or table_label is required")
        return self


class _IssueOfferPayload(_QueueIdPayload, _TableRefPayload):
    pass


class _SeatWalkinPayload(_TableRefPayload):
    party_size: int


class _StaffBookingPayload(_BasePayload):
    start_utc: datetime
    party_size: int
    guest_display_name: str


class _StaffJoinQueuePayload(_BasePayload):
    party_size: int


class _SeatCombinationPayload(_BasePayload):
    combination_id: UUID
    party_size: int


_VALIDATORS: dict[str, type[BaseModel]] = {
    "staff_booking": _StaffBookingPayload,
    "check_in": _BookingIdPayload,
    "mark_no_show": _BookingIdPayload,
    "seat_booking": _BookingIdPayload,
    "modify_staff_booking": _BookingIdPayload,
    "cancel_staff_booking": _BookingIdPayload,
    "mark_arrived_left": _BookingIdPayload,
    "issue_offer": _IssueOfferPayload,
    "seat_queue": _QueueIdPayload,
    "seat_walkin": _SeatWalkinPayload,
    "seat_combination": _SeatCombinationPayload,
    "update_meal_stage": _UpdateMealStagePayload,
    "acknowledge_notes": _SessionIdPayload,
    "mark_departed": _SessionIdPayload,
    "reset_table": _SessionIdPayload,
    "move_party": _MovePartyPayload,
    "queue_skip": _QueueIdPayload,
    "queue_requeue": _QueueIdPayload,
    "queue_close_left": _QueueIdPayload,
    "queue_update": _QueueIdPayload,
    "queue_acknowledge": _QueueIdPayload,
    "queue_escalate": _QueueIdPayload,
    "staff_join_queue": _StaffJoinQueuePayload,
    "emergency_closure": _TableRefPayload,
    "reopen_closure": _TableRefPayload,
    "resolve_exception": _BasePayload,
}


def validate_team_action_payload(action: str, payload: dict[str, Any]) -> None:
    """Validate structural payload requirements before locking outlet_state."""
    model = _VALIDATORS.get(action)
    if model is None:
        return  # Unknown action handled as 422 UNKNOWN_ACTION in actions_service
    try:
        model.model_validate(payload)
    except ValidationError as exc:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"Invalid payload for action '{action}'.",
            {
                "errors": exc.errors(
                    include_url=False,
                    include_context=False,
                    include_input=False,
                )
            },
        ) from exc
