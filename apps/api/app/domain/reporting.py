from __future__ import annotations

import math
from typing import Any


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = (len(s) - 1) * p
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(s[lo], 2)
    return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 2)


def metric_box(
    *,
    value: float | int | None,
    numerator: float | int | None,
    denominator: float | int | None,
    count: int,
    status: str,
    period_local: str,
    as_of_utc: str,
    unit: str = "",
    included_count: int | None = None,
    excluded_count: int = 0,
    service_period: str | None = None,
    timezone: str | None = None,
) -> dict[str, Any]:
    return {
        "value": value,
        "numerator": numerator,
        "denominator": denominator,
        "count": count,
        "included_count": count if included_count is None else included_count,
        "excluded_count": excluded_count,
        "status": status,  # "COMPLETE" | "PARTIAL" | "UNAVAILABLE"
        "completeness": status,
        "unit": unit,
        "period_local": period_local,
        "service_period": period_local if service_period is None else service_period,
        "timezone": timezone,
        "as_of_utc": as_of_utc,
    }
