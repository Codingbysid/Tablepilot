from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil
from uuid import UUID

from app.domain.planner import (
    OutletSnapshot,
    TimeInterval,
    build_planning_window,
    classify_requirements,
    evaluate_candidates,
    find_enclosing_service,
)


@dataclass(frozen=True)
class WaitEstimate:
    action: str  # "SEAT_NOW" | "WAIT" | "HOST_CHECKING" | "NEEDS_STAFF_REVIEW"
    range_low_minutes: int | None
    range_high_minutes: int | None
    estimate_status: str  # "ESTIMATED" | "HOST_CHECKING"
    reason_codes: tuple[str, ...]
    explanation: str
    candidate_table_ids: tuple[UUID, ...]
    candidate_labels: tuple[str, ...]
    next_review_at_utc: datetime


def _minutes_between(later: datetime, earlier: datetime) -> int:
    diff = (later - earlier).total_seconds() / 60.0
    if diff <= 0:
        return 0
    return int(ceil(diff))


def _round_down_5(m: int) -> int:
    return max(0, (m // 5) * 5)


def _round_up_5(m: int) -> int:
    return max(0, int(ceil(m / 5.0)) * 5)


def estimate_wait_for_party(
    snapshot: OutletSnapshot,
    *,
    party_size: int,
    required_features: Iterable[str] = (),
    optional_preferences: Iterable[str] = (),
    prior_queue_count: int = 0,
) -> WaitEstimate:
    """Two-timeline wait-range estimator (ARCHITECTURE.md Section 5).

    - Checks immediate feasible seating first via the deterministic P0 planner.
    - If unavailable right now, simulates earliest and latest plausible table ready times
      from active sessions (never treating payment as ready/reset).
    - Protects upcoming booking claims when checking future availability.
    - If a stage upper bound has already elapsed without reset, flags HOST_CHECKING.
    """
    now = snapshot.as_of_utc.astimezone(UTC)
    next_review = now + timedelta(minutes=1)
    known_req, unknown_req = classify_requirements(required_features, snapshot.policy)
    if unknown_req:
        return WaitEstimate(
            action="NEEDS_STAFF_REVIEW",
            range_low_minutes=None,
            range_high_minutes=None,
            estimate_status="HOST_CHECKING",
            reason_codes=("UNKNOWN_REQUIREMENT_NEEDS_STAFF",),
            explanation=f"Staff must verify requirement: {', '.join(unknown_req)}.",
            candidate_table_ids=(),
            candidate_labels=(),
            next_review_at_utc=next_review,
        )

    immediate_window = build_planning_window(now, snapshot.policy)
    immediate_plan = evaluate_candidates(
        snapshot,
        party_size=party_size,
        window=immediate_window,
        required_features=required_features,
        optional_preferences=optional_preferences,
        immediate=True,
        check_service_hours=True,
    )
    if immediate_plan.review_reason == "OUTSIDE_SERVICE_HOURS":
        return WaitEstimate(
            action="HOST_CHECKING",
            range_low_minutes=None,
            range_high_minutes=None,
            estimate_status="HOST_CHECKING",
            reason_codes=("OUTSIDE_SERVICE_HOURS",),
            explanation="Service is closed, so a new party cannot be seated now.",
            candidate_table_ids=(),
            candidate_labels=(),
            next_review_at_utc=next_review,
        )
    if immediate_plan.feasible and prior_queue_count == 0:
        best = immediate_plan.feasible[0]
        return WaitEstimate(
            action="SEAT_NOW",
            range_low_minutes=0,
            range_high_minutes=0,
            estimate_status="ESTIMATED",
            reason_codes=("READY_COMPATIBLE",),
            explanation=f"Ready now: {', '.join(best.labels)} is compatible and clear of upcoming commitments.",
            candidate_table_ids=best.table_ids,
            candidate_labels=best.labels,
            next_review_at_utc=next_review,
        )

    # Sort rejection reasons stably by table label
    reasons = tuple(r.reason_code for r in immediate_plan.rejections)
    session_by_table = {s.table_id: s for s in snapshot.live_sessions}

    # Check compatible tables that are currently occupied/cleaning
    low_candidates: list[tuple[int, str, datetime]] = []
    high_candidates: list[tuple[int, str, datetime]] = []
    uncertain_tables: list[str] = []
    protected_notes: list[str] = []

    for tbl in sorted(snapshot.tables, key=lambda t: t.label):
        if not tbl.active or tbl.seats < party_size:
            continue
        if not known_req.issubset(tbl.verified_features):
            continue
        sess = session_by_table.get(tbl.physical_table_id)
        if sess is None:
            # Ready table blocked by an upcoming protected booking/closure
            for cl in snapshot.claims:
                if cl.table_id == tbl.physical_table_id and cl.window.overlaps(immediate_window):
                    ist_time = cl.window.start_utc.astimezone(
                        __import__("zoneinfo").ZoneInfo(snapshot.timezone)
                    ).strftime("%H:%M")
                    protected_notes.append(f"{tbl.label} is needed at {ist_time}")
                    break
            continue

        # Occupied or cleaning session: inspect low/high ready estimates
        high_dt = sess.expected_ready_high_utc
        low_dt = sess.expected_ready_low_utc
        if high_dt is None or low_dt is None or now >= high_dt or sess.overrun_flagged:
            uncertain_tables.append(tbl.label)
            continue

        # Ensure the table stays free of bookings for the full dining+reset window after ready
        cand_low_start = max(now, low_dt)
        cand_low_win = TimeInterval(
            start_utc=cand_low_start,
            end_utc=cand_low_start + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
        )
        cand_high_start = max(now, high_dt)
        cand_high_win = TimeInterval(
            start_utc=cand_high_start,
            end_utc=cand_high_start + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
        )

        # Exclude this occupied session's own VISIT claim when checking future booking protection
        other_claims = [
            c for c in snapshot.claims if c.table_id == tbl.physical_table_id and c.owner_type != "VISIT"
        ]
        table_closures = [c for c in snapshot.closures if c.table_id == tbl.physical_table_id]
        low_blocked = any(c.window.overlaps(cand_low_win) for c in other_claims) or any(
            c.window.overlaps(cand_low_win) for c in table_closures
        ) or find_enclosing_service(snapshot, cand_low_win) is None
        high_blocked = any(c.window.overlaps(cand_high_win) for c in other_claims) or any(
            c.window.overlaps(cand_high_win) for c in table_closures
        ) or find_enclosing_service(snapshot, cand_high_win) is None
        if not low_blocked:
            low_candidates.append((_minutes_between(cand_low_start, now), tbl.label, cand_low_start))
        if not high_blocked:
            high_candidates.append((_minutes_between(cand_high_start, now), tbl.label, cand_high_start))

    if low_candidates and high_candidates and not uncertain_tables:
        low_candidates.sort(key=lambda x: (x[0], x[1]))
        high_candidates.sort(key=lambda x: (x[0], x[1]))
        raw_low = low_candidates[0][0]
        raw_high = max(raw_low, high_candidates[0][0])
        # Account for earlier waiting parties of comparable size using sequential turn approximation
        if prior_queue_count > 0:
            raw_low += prior_queue_count * 15
            raw_high += prior_queue_count * 20
        est_low = _round_down_5(raw_low)
        est_high = max(est_low + 5, _round_up_5(raw_high))
        parts = [f"Wait {est_low}–{est_high} min."]
        if protected_notes:
            parts.append(", ".join(protected_notes) + ".")
        parts.append(f"{low_candidates[0][1]} is finishing.")
        return WaitEstimate(
            action="WAIT",
            range_low_minutes=est_low,
            range_high_minutes=est_high,
            estimate_status="ESTIMATED",
            reason_codes=reasons,
            explanation=" ".join(parts),
            candidate_table_ids=(),
            candidate_labels=(),
            next_review_at_utc=next_review,
        )

    if uncertain_tables:
        parts = [
            f"Host checking — {', '.join(uncertain_tables)} has passed its expected ready time."
        ]
        if protected_notes:
            parts.append(", ".join(protected_notes) + " (protected).")
        extra_reasons = list(reasons) + [f"{lbl}_OVERRUN_UNCERTAIN" for lbl in uncertain_tables]
        return WaitEstimate(
            action="HOST_CHECKING",
            range_low_minutes=None,
            range_high_minutes=None,
            estimate_status="HOST_CHECKING",
            reason_codes=tuple(extra_reasons),
            explanation=" ".join(parts),
            candidate_table_ids=(),
            candidate_labels=(),
            next_review_at_utc=next_review,
        )

    parts = ["Host checking — no compatible turnover window available."]
    if protected_notes:
        parts.append(", ".join(protected_notes) + ".")
    return WaitEstimate(
        action="HOST_CHECKING",
        range_low_minutes=None,
        range_high_minutes=None,
        estimate_status="HOST_CHECKING",
        reason_codes=reasons or ("NO_COMPATIBLE_TABLE",),
        explanation=" ".join(parts),
        candidate_table_ids=(),
        candidate_labels=(),
        next_review_at_utc=next_review,
    )
