from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

FORECAST_MODES = (
    "BOOKED_ONLY",
    "POLICY_BASELINE",
    "HISTORICAL_BASELINE",
    "STATISTICAL_FORECAST",
    "VALIDATED_MODEL",
)


@dataclass(frozen=True)
class OccupancyState:
    occupied_covers: int
    occupied_tables: int
    cleaning_tables: int
    closed_tables: int
    available_tables: int
    available_seats: int
    total_tables: int
    total_seats: int


def choose_forecast_mode(*, historical_observations: int, has_intraday_history: bool) -> str:
    if historical_observations >= 8 and has_intraday_history:
        return "STATISTICAL_FORECAST"
    if historical_observations >= 4:
        return "HISTORICAL_BASELINE"
    if historical_observations >= 1:
        return "POLICY_BASELINE"
    return "BOOKED_ONLY"


def duration_estimates(samples_minutes: list[int], *, policy_dining: int) -> dict[str, Any]:
    clean = [int(v) for v in samples_minutes if v and v > 0]
    if len(clean) < 4:
        return {
            "mode": "POLICY_BASELINE",
            "median_minutes": policy_dining,
            "conservative_minutes": policy_dining + 15,
            "observations": len(clean),
        }
    ordered = sorted(clean)
    p90_idx = min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))
    return {
        "mode": "HISTORICAL_BASELINE",
        "median_minutes": int(median(ordered)),
        "conservative_minutes": int(ordered[p90_idx]),
        "observations": len(ordered),
    }


def remaining_dining_minutes(*, elapsed_minutes: int, expected_total: int) -> int:
    return max(0, expected_total - max(0, elapsed_minutes))


def carry_occupancy(
    *,
    occupied_current: int,
    newly_seated: int,
    completed_departures: int,
    capacity: int,
) -> int:
    nxt = occupied_current + newly_seated - completed_departures
    return max(0, min(capacity, nxt))


def build_horizon_buckets(
    *,
    now_utc: datetime,
    horizon_minutes: int,
    interval_minutes: int,
    booked_by_bucket: list[int],
    walkin_by_bucket: list[float],
    occupancy: OccupancyState,
    expected_departures_by_bucket: list[int],
    dining_minutes: int,
    reset_minutes: int,
) -> list[dict[str, Any]]:
    buckets: list[dict[str, Any]] = []
    occupied = occupancy.occupied_covers
    occ_tables = occupancy.occupied_tables
    closed_tables = occupancy.closed_tables
    total_tables = occupancy.total_tables
    total_seats = occupancy.total_seats
    avg_seats_per_table = max(1, round(total_seats / max(1, total_tables)))
    reset_buckets = max(1, math.ceil(max(0, reset_minutes) / max(1, interval_minutes)))

    # Ring buffer tracking how many tables finish cleaning at each future bucket boundary.
    cleaning_queue: deque[int] = deque([0] * reset_buckets, maxlen=reset_buckets)
    if occupancy.cleaning_tables > 0:
        cleaning_queue[0] = occupancy.cleaning_tables

    steps = max(1, horizon_minutes // interval_minutes)
    for i in range(steps):
        start = now_utc + timedelta(minutes=i * interval_minutes)
        booked = booked_by_bucket[i] if i < len(booked_by_bucket) else 0
        walkins = walkin_by_bucket[i] if i < len(walkin_by_bucket) else 0.0
        arrivals = booked + walkins
        departures = expected_departures_by_bucket[i] if i < len(expected_departures_by_bucket) else 0
        effective_departures = min(departures, occupied)

        cleaning_tables = sum(cleaning_queue)
        reset_hold_seats = cleaning_tables * avg_seats_per_table
        free_seats = max(0, total_seats - occupied - reset_hold_seats)

        # Compute unmet demand BEFORE mutating occupied occupancy for this bucket.
        unmet = round(max(0.0, arrivals - free_seats), 2)
        newly_seated = int(min(arrivals, free_seats))

        next_occupied = carry_occupancy(
            occupied_current=occupied,
            newly_seated=newly_seated,
            completed_departures=effective_departures,
            capacity=total_seats,
        )
        available_tables = max(0, total_tables - occ_tables - cleaning_tables - closed_tables)
        buckets.append(
            {
                "bucket_start_utc": start.astimezone(UTC).isoformat(),
                "booked_covers": booked,
                "expected_walkin_covers": round(walkins, 2),
                "expected_arrivals": round(arrivals, 2),
                "predicted_demand": round(arrivals, 2),
                "projected_seated_covers": next_occupied,
                "occupied_covers": next_occupied,
                "guests_expected_to_leave": effective_departures,
                "newly_seated": newly_seated,
                "tables_undergoing_reset": cleaning_tables,
                "available_physical_tables": available_tables,
                "available_operational_capacity": max(0, total_seats - next_occupied - reset_hold_seats),
                "unmet_demand": unmet,
                "capacity": total_seats,
                "dining_minutes": dining_minutes,
                "reset_minutes": reset_minutes,
            }
        )

        # Advance cleaning decay: oldest cleaning batch finishes reset, newly departing tables enter.
        _finished_cleaning = cleaning_queue.popleft()
        departing_tables = min(occ_tables, math.ceil(effective_departures / avg_seats_per_table)) if effective_departures > 0 else 0
        seated_tables = math.ceil(newly_seated / avg_seats_per_table) if newly_seated > 0 else 0
        occ_tables = max(0, min(total_tables - closed_tables, occ_tables - departing_tables + seated_tables))
        cleaning_queue.append(departing_tables)
        occupied = next_occupied
    return buckets
