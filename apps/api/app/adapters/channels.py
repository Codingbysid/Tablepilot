from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class AggregatorSource(str, Enum):
    SWIGGY_DINEOUT = "swiggy_dineout"
    ZOMATO = "zomato"
    DISTRICT = "district"


class ExternalBookingPayload(BaseModel):
    """Normalized inbound reservation from Swiggy Dineout, Zomato, or District."""

    source: AggregatorSource
    external_booking_id: str = Field(..., min_length=1, max_length=128)
    outlet_code: str
    event_type: Literal["CREATED", "MODIFIED", "CANCELLED"]
    guest_name: str
    guest_phone_e164: str | None = None
    party_size: int = Field(..., ge=1, le=30)
    scheduled_at: datetime  # ISO 8601 with offset
    seating_preference: str | None = None
    required_features: list[str] = Field(default_factory=list)
    service_notes: str | None = None
    is_discount_voucher_only: bool = False  # PRD Sec 1: distinguish vouchers from confirmed tables
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class WhatsAppInboundMessage(BaseModel):
    """Normalized inbound WhatsApp Cloud API webhook message."""

    provider_message_id: str
    from_phone_e164: str
    outlet_slug: str
    text: str
    received_at: datetime
