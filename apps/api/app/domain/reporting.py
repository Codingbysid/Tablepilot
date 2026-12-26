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
) -> dict[str, Any]:
    return {
        "value": value,
        "numerator": numerator,
        "denominator": denominator,
        "count": count,
        "status": status,  # "COMPLETE" | "PARTIAL" | "UNAVAILABLE"
        "unit": unit,
        "period_local": period_local,
        "as_of_utc": as_of_utc,
    }
