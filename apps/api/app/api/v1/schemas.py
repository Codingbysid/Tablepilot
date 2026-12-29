from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class DemoLoginRequest(BaseModel):
    outlet_code: str = Field(..., examples=["BLR-01"])
    role: Literal["owner", "manager", "host", "captain", "server", "cleaner"]
    user_id: str | None = Field(default=None, max_length=120)


class GuestExchangeRequest(BaseModel):
    token: str = Field(..., min_length=10)


class StaffPasswordLoginRequest(BaseModel):
    outlet_code: str = Field(..., examples=["BLR-01"])
    user_id: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)


class SwitchOutletRequest(BaseModel):
    outlet_id: UUID


class CreateHoldRequest(BaseModel):
    start_utc: datetime
    party_size: int = Field(..., ge=1, le=20)
    required_features: list[str] = Field(default_factory=list)
    optional_preferences: list[str] = Field(default_factory=list)
    service_notes: str | None = Field(default=None, max_length=500)


class ConfirmHoldRequest(BaseModel):
    guest_display_name: str = Field(..., min_length=1, max_length=120)
    contact_method: Literal["phone", "email", "whatsapp"] = "phone"
    contact_value: str = Field(..., min_length=3, max_length=160)
    service_notes: str | None = Field(default=None, max_length=500)


class ModifyBookingRequest(BaseModel):
    party_size: int | None = Field(default=None, ge=1, le=20)
    start_utc: datetime | None = None
    required_features: list[str] | None = None
    optional_preferences: list[str] | None = None
    service_notes: str | None = Field(default=None, max_length=500)


class CancelBookingRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=300)
