from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil
from uuid import UUID
from zoneinfo import ZoneInfo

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


def _build_release_timeline(
    snapshot: OutletSnapshot,
    now: datetime,
    *,
    conservative: bool,
) -> tuple[dict[UUID, datetime], list[str]]:
    """Build per-table earliest plausible ready timestamp for optimistic or conservative timeline.

    Returns (available_at_by_table_id, uncertain_table_labels).
    Overrunning sessions without a valid future bound are omitted from available_at and
    flagged uncertain rather than silently assuming a reset time.
    """
    session_by_table = {s.table_id: s for s in snapshot.live_sessions}
    available_at: dict[UUID, datetime] = {}
    uncertain: list[str] = []

    for tbl in sorted(snapshot.tables, key=lambda t: t.label):
        if not tbl.active:
            continue
        sess = session_by_table.get(tbl.physical_table_id)
        if sess is None:
            available_at[tbl.physical_table_id] = now
            continue
        bound = sess.expected_ready_high_utc if conservative else sess.expected_ready_low_utc
        if (
            sess.expected_ready_high_utc is None
            or sess.expected_ready_low_utc is None
            or bound is None
            or now >= sess.expected_ready_high_utc.astimezone(UTC)
            or sess.overrun_flagged
        ):
            uncertain.append(tbl.label)
            continue
        available_at[tbl.physical_table_id] = max(now, bound.astimezone(UTC))

    return available_at, uncertain


def _window_blocked(
    snapshot: OutletSnapshot,
    table_ids: tuple[UUID, ...],
    window: TimeInterval,
) -> bool:
    if find_enclosing_service(snapshot, window) is None:
        return True
    for tid in table_ids:
        for cl in snapshot.closures:
            if cl.table_id == tid and cl.window.overlaps(window):
                return True
        for claim in snapshot.claims:
            if claim.table_id == tid and claim.owner_type != "VISIT" and claim.window.overlaps(window):
                return True
    return False


def _earliest_compatible_slot(
    snapshot: OutletSnapshot,
    available_at: dict[UUID, datetime],
    *,
    party_size: int,
    required_features: frozenset[str],
    now: datetime,
) -> tuple[datetime, tuple[UUID, ...], tuple[str, ...]] | None:
    """Find earliest feasible single table or approved combination on the simulated timeline."""
    duration = timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes)
    candidates: list[tuple[datetime, int, int, tuple[UUID, ...], tuple[str, ...]]] = []

    # Single physical tables
    for tbl in snapshot.tables:
        if not tbl.active or tbl.seats < party_size:
            continue
        if not required_features.issubset(tbl.verified_features):
            continue
        rel = available_at.get(tbl.physical_table_id)
        if rel is None:
            continue
        start = max(now, rel)
        win = TimeInterval(start_utc=start, end_utc=start + duration)
        if not _window_blocked(snapshot, (tbl.physical_table_id,), win):
            candidates.append(
                (start, 0, tbl.seats - party_size, (tbl.physical_table_id,), (tbl.label,))
            )

    # Approved table combinations
    for combo in snapshot.combinations:
        if not combo.approved or combo.effective_seats < party_size:
            continue
        if not required_features.issubset(combo.verified_features):
            continue
        rels = [available_at.get(tid) for tid in combo.member_table_ids]
        if any(r is None for r in rels):
            continue
        start = max(now, *(r for r in rels if r is not None))
        win = TimeInterval(start_utc=start, end_utc=start + duration)
        if not _window_blocked(snapshot, combo.member_table_ids, win):
            candidates.append(
                (
                    start,
                    1,
                    combo.effective_seats - party_size,
                    combo.member_table_ids,
                    (combo.label,),
                )
            )

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[4]))
    best = candidates[0]
    return best[0], best[3], best[4]


def _simulate_queue_timeline(
    snapshot: OutletSnapshot,
    *,
    now: datetime,
    conservative: bool,
    prior_parties: Sequence[tuple[int, Iterable[str], Iterable[str]]],
    target_party_size: int,
    target_req: frozenset[str],
) -> tuple[datetime | None, tuple[UUID, ...], tuple[str, ...], list[str]]:
    available_at, uncertain = _build_release_timeline(snapshot, now, conservative=conservative)
    duration = timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes)

    # Earlier waiting parties consume only compatible tables/combinations they can physically use.
    for p_size, p_req, _p_prefs in prior_parties:
        known_p, unknown_p = classify_requirements(p_req, snapshot.policy)
        if unknown_p:
            continue
        slot = _earliest_compatible_slot(
            snapshot,
            available_at,
            party_size=p_size,
            required_features=known_p,
            now=now,
        )
        if slot is not None:
            start, table_ids, _labels = slot
            next_free = start + duration
            for tid in table_ids:
                available_at[tid] = next_free

    target_slot = _earliest_compatible_slot(
        snapshot,
        available_at,
        party_size=target_party_size,
        required_features=target_req,
        now=now,
    )
    if target_slot is None:
        return None, (), (), uncertain
    return target_slot[0], target_slot[1], target_slot[2], uncertain


def estimate_wait_for_party(
    snapshot: OutletSnapshot,
    *,
    party_size: int,
    required_features: Iterable[str] = (),
    optional_preferences: Iterable[str] = (),
    prior_queue_count: int = 0,
    prior_parties: Sequence[tuple[int, Iterable[str], Iterable[str]]] | None = None,
) -> WaitEstimate:
    """Two-timeline compatibility-aware wait-range estimator (ARCHITECTURE.md Section 5 + R4).

    - Checks immediate feasible seating first via the deterministic P0 planner.
    - When `prior_parties` is provided, simulates optimistic and conservative table/combination
      release timelines so earlier incompatible parties (e.g. 6-top ahead of a 2-top) do NOT
      inflate wait times for compatible open tables.
    - Protects upcoming booking claims, closures, and service hours on every candidate window.
    - Flags HOST_CHECKING when an occupied table is overrunning or no bounded window exists.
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

    reasons = tuple(r.reason_code for r in immediate_plan.rejections)

    # Compatibility-aware multi-party timeline simulation when caller supplies prior_parties
    if prior_parties is not None:
        opt_start, opt_tids, opt_labels, opt_uncertain = _simulate_queue_timeline(
            snapshot,
            now=now,
            conservative=False,
            prior_parties=prior_parties,
            target_party_size=party_size,
            target_req=known_req,
        )
        cons_start, _cons_tids, _cons_labels, _cons_uncertain = _simulate_queue_timeline(
            snapshot,
            now=now,
            conservative=True,
            prior_parties=prior_parties,
            target_party_size=party_size,
            target_req=known_req,
        )
        if opt_start is not None and cons_start is not None:
            low_min = _minutes_between(opt_start, now)
            high_min = max(low_min, _minutes_between(cons_start, now))
            if low_min == 0 and high_min == 0 and immediate_plan.feasible:
                return WaitEstimate(
                    action="SEAT_NOW",
                    range_low_minutes=0,
                    range_high_minutes=0,
                    estimate_status="ESTIMATED",
                    reason_codes=("READY_COMPATIBLE",),
                    explanation=(
                        f"Ready now: {', '.join(opt_labels)} is compatible and clear of upcoming commitments."
                    ),
                    candidate_table_ids=opt_tids,
                    candidate_labels=opt_labels,
                    next_review_at_utc=next_review,
                )
            est_low = _round_down_5(low_min)
            est_high = max(est_low + 5, _round_up_5(high_min))
            return WaitEstimate(
                action="WAIT",
                range_low_minutes=est_low,
                range_high_minutes=est_high,
                estimate_status="ESTIMATED",
                reason_codes=reasons,
                explanation=(
                    f"Wait {est_low}–{est_high} min. Next projected compatible opening is {', '.join(opt_labels)}."
                ),
                candidate_table_ids=opt_tids,
                candidate_labels=opt_labels,
                next_review_at_utc=next_review,
            )
        if opt_uncertain:
            extra = list(reasons) + [f"{lbl}_OVERRUN_UNCERTAIN" for lbl in opt_uncertain]
            return WaitEstimate(
                action="HOST_CHECKING",
                range_low_minutes=None,
                range_high_minutes=None,
                estimate_status="HOST_CHECKING",
                reason_codes=tuple(extra),
                explanation="Checking with the host — a compatible table has passed its expected ready time.",
                candidate_table_ids=(),
                candidate_labels=(),
                next_review_at_utc=next_review,
            )
        return WaitEstimate(
            action="HOST_CHECKING",
            range_low_minutes=None,
            range_high_minutes=None,
            estimate_status="HOST_CHECKING",
            reason_codes=reasons or ("NO_COMPATIBLE_TABLE",),
            explanation="Checking with the host — no compatible turnover window is available.",
            candidate_table_ids=(),
            candidate_labels=(),
            next_review_at_utc=next_review,
        )

    # Legacy single-party fast path (backward compatible with existing unit tests)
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

    session_by_table = {s.table_id: s for s in snapshot.live_sessions}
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
            for cl in snapshot.claims:
                if cl.table_id == tbl.physical_table_id and cl.window.overlaps(immediate_window):
                    ist_time = cl.window.start_utc.astimezone(
                        ZoneInfo(snapshot.timezone)
                    ).strftime("%H:%M")
                    protected_notes.append(f"{tbl.label} is needed at {ist_time}")
                    break
            continue

        high_dt = sess.expected_ready_high_utc
        low_dt = sess.expected_ready_low_utc
        if high_dt is None or low_dt is None or now >= high_dt or sess.overrun_flagged:
            uncertain_tables.append(tbl.label)
            continue

        cand_low_start = max(now, low_dt)
        cand_low_win = TimeInterval(
            start_utc=cand_low_start,
            end_utc=cand_low_start
            + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
        )
        cand_high_start = max(now, high_dt)
        cand_high_win = TimeInterval(
            start_utc=cand_high_start,
            end_utc=cand_high_start
            + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
        )

        other_claims = [
            c for c in snapshot.claims if c.table_id == tbl.physical_table_id and c.owner_type != "VISIT"
        ]
        table_closures = [c for c in snapshot.closures if c.table_id == tbl.physical_table_id]
        low_blocked = (
            any(c.window.overlaps(cand_low_win) for c in other_claims)
            or any(c.window.overlaps(cand_low_win) for c in table_closures)
            or find_enclosing_service(snapshot, cand_low_win) is None
        )
        high_blocked = (
            any(c.window.overlaps(cand_high_win) for c in other_claims)
            or any(c.window.overlaps(cand_high_win) for c in table_closures)
            or find_enclosing_service(snapshot, cand_high_win) is None
        )
        if not low_blocked:
            low_candidates.append((_minutes_between(cand_low_start, now), tbl.label, cand_low_start))
        if not high_blocked:
            high_candidates.append((_minutes_between(cand_high_start, now), tbl.label, cand_high_start))

    if low_candidates and high_candidates and not uncertain_tables:
        low_candidates.sort(key=lambda x: (x[0], x[1]))
        high_candidates.sort(key=lambda x: (x[0], x[1]))
        raw_low = low_candidates[0][0]
        raw_high = max(raw_low, high_candidates[0][0])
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
