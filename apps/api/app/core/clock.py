from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from app.core.config import get_settings


class Clock(Protocol):
    def now_utc(self) -> datetime: ...


class RealClock:
    def now_utc(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    def __init__(self, instant: datetime) -> None:
        if instant.tzinfo is None:
            raise ValueError("FixedClock requires timezone-aware datetime")
        self._instant = instant.astimezone(UTC)

    def now_utc(self) -> datetime:
        return self._instant

    def advance_seconds(self, seconds: int) -> datetime:
        from datetime import timedelta

        self._instant = self._instant + timedelta(seconds=seconds)
        return self._instant


def effective_now_utc(demo_clock_utc: datetime | None, override: Clock | None = None) -> datetime:
    """Resolve current UTC time. Strictly ignores demo clocks in production."""
    if override is not None:
        return override.now_utc().astimezone(UTC)
    settings = get_settings()
    if settings.demo_features_enabled and demo_clock_utc is not None:
        return demo_clock_utc.astimezone(UTC)
    return datetime.now(UTC)


def format_local_iso(dt_utc: datetime, tz_name: str = "Asia/Kolkata") -> str:
    return dt_utc.astimezone(ZoneInfo(tz_name)).isoformat()


def format_local_time_label(dt_utc: datetime, tz_name: str = "Asia/Kolkata") -> str:
    local = dt_utc.astimezone(ZoneInfo(tz_name))
    return local.strftime("%H:%M")


def format_local_12h(dt_utc: datetime, tz_name: str = "Asia/Kolkata") -> str:
    local = dt_utc.astimezone(ZoneInfo(tz_name))
    hour = local.hour % 12 or 12
    suffix = "am" if local.hour < 12 else "pm"
    if local.minute == 0:
        return f"{hour} {suffix}"
    return f"{hour}:{local.minute:02d} {suffix}"


def to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()
