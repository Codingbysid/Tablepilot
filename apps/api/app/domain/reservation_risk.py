"""R8.1 Predictive Reservation Risk Detection & Table Readiness Bands.

Pure, side-effect-free domain module. Never mutates inventory or releases physical tables.
Supports two honest evidence modes:
  1. EMPIRICAL_SURVIVAL: Kaplan-Meier survival curve S(t) with right-censoring awareness
     and conditional remaining duration P(T > t+x | T > t) = S(t+x) / S(t). Activated ONLY
     when >= 20 completed visits exist for the outlet / party-size bucket.
  2. DETERMINISTIC_RULES: Stage-aware remaining duration bands derived from
     PolicySpec.dining_minutes, current meal_stage, elapsed dining time, and staleness.
     Never displays uncalibrated probabilities as percentages.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from app.domain.planner import (
    ActiveClaimSpec,
    ClosureSpec,
    CombinationSpec,
    LiveSessionSpec,
    OutletSnapshot,
    PolicySpec,
    TableSpec,
    TimeInterval,
)

EvidenceMode = Literal["EMPIRICAL_SURVIVAL", "DETERMINISTIC_RULES"]
RiskLevel = Literal[
    "SAFE",
    "WATCH",
    "AT_RISK",
    "CRITICAL",
    "BLOCKED",
    "INSUFFICIENT_DATA",
]

MIN_EMPIRICAL_SAMPLES = 20

# Stage-aware remaining dining fractions of PolicySpec.dining_minutes (default fallback)
# Format: (earliest_frac, median_frac, conservative_frac)
STAGE_REMAINING_FRACTIONS: dict[str, tuple[float, float, float]] = {
    "NEWLY_SEATED": (0.70, 0.90, 1.15),
    "SEATED": (0.65, 0.85, 1.10),
    "ORDERING": (0.60, 0.80, 1.05),
    "ORDERED": (0.50, 0.72, 0.98),
    "STARTERS": (0.45, 0.65, 0.90),
    "DINING": (0.35, 0.55, 0.80),
    "MAIN_COURSE": (0.35, 0.55, 0.80),
    "DESSERT": (0.18, 0.30, 0.45),
    "BILL_REQUESTED": (0.10, 0.18, 0.30),
    "BILLING": (0.10, 0.18, 0.30),
    "PAYMENT": (0.06, 0.12, 0.22),
    "PAYING": (0.06, 0.12, 0.22),
    "FINISHING": (0.04, 0.08, 0.15),
    "CHECK_DROPPED": (0.08, 0.14, 0.25),
    "CLEANING": (0.0, 0.0, 0.0),
    "DIRTY": (0.0, 0.0, 0.0),
    "DEPARTED": (0.0, 0.0, 0.0),
}


@dataclass(frozen=True)
class HistoricalDurationSample:
    """Historical dining duration observation. censored=True means still dining at cutoff."""

    duration_minutes: float
    party_size: int
    censored: bool = False
    completed_at: datetime | None = None


@dataclass(frozen=True)
class RemainingDurationEstimate:
    evidence_mode: EvidenceMode
    earliest_minutes: int
    median_minutes: int
    conservative_minutes: int
    sample_size: int
    reason: str


@dataclass(frozen=True)
class TableReadiness:
    table_id: UUID
    label: str
    state: str  # "READY" | "OCCUPIED" | "CLEANING" | "CLOSED" | "OVERRUNNING"
    earliest_ready_utc: datetime | None
    median_ready_utc: datetime | None
    conservative_ready_utc: datetime | None
    evidence_mode: EvidenceMode
    sample_size: int
    meal_stage: str | None = None
    overrun_flagged: bool = False


@dataclass(frozen=True)
class UpcomingBookingSpec:
    booking_id: UUID
    reference_code: str
    guest_display_name: str
    party_size: int
    status: str  # "CONFIRMED" | "CHECKED_IN"
    scheduled_start_utc: datetime
    scheduled_end_utc: datetime
    assigned_table_ids: tuple[UUID, ...]
    assigned_labels: tuple[str, ...]
    active_allocation_id: UUID | None
    required_features: frozenset[str] = frozenset()
    optional_preferences: frozenset[str] = frozenset()
    checked_in_at: datetime | None = None
    version: int = 1
    combination_id: UUID | None = None


@dataclass(frozen=True)
class BookingRiskAssessment:
    booking_id: UUID
    reference_code: str
    guest_display_name: str
    party_size: int
    status: str
    scheduled_start_utc: datetime
    assigned_table_ids: tuple[UUID, ...]
    assigned_labels: tuple[str, ...]
    assigned_table_risk: RiskLevel
    fulfilment_risk: RiskLevel
    risk_level: RiskLevel
    expected_delay_minutes: int
    worst_case_delay_minutes: int
    assigned_earliest_ready_utc: datetime | None
    assigned_median_ready_utc: datetime | None
    assigned_conservative_ready_utc: datetime | None
    has_feasible_alternative: bool
    evidence_mode: EvidenceMode
    sample_size: int
    explanation: str
    version: int = 1


def _party_bucket(party_size: int) -> str:
    if party_size <= 2:
        return "small"
    if party_size <= 4:
        return "medium"
    if party_size <= 6:
        return "large"
    return "group"


def _kaplan_meier_curve(
    samples: Sequence[HistoricalDurationSample],
) -> list[tuple[float, float]]:
    """Return sorted (time_minutes, survival_prob) step curve using Kaplan-Meier estimator."""
    if not samples:
        return []
    # Collect unique event times (non-censored durations)
    durations = sorted(s.duration_minutes for s in samples if s.duration_minutes >= 0)
    if not durations:
        return []
    events_by_t: dict[float, int] = {}
    censored_by_t: dict[float, int] = {}
    for s in samples:
        if s.duration_minutes < 0:
            continue
        t = round(float(s.duration_minutes), 1)
        if s.censored:
            censored_by_t[t] = censored_by_t.get(t, 0) + 1
        else:
            events_by_t[t] = events_by_t.get(t, 0) + 1

    all_times = sorted(set(events_by_t.keys()) | set(censored_by_t.keys()))
    at_risk = sum(events_by_t.values()) + sum(censored_by_t.values())
    survival = 1.0
    curve: list[tuple[float, float]] = [(0.0, 1.0)]
    for t in all_times:
        d = events_by_t.get(t, 0)
        c = censored_by_t.get(t, 0)
        if at_risk > 0 and d > 0:
            survival *= (at_risk - d) / at_risk
            curve.append((t, max(0.0, survival)))
        at_risk -= d + c
    return curve


def _survival_at(curve: Sequence[tuple[float, float]], t: float) -> float:
    prob = 1.0
    for ct, cp in curve:
        if ct <= t:
            prob = cp
        else:
            break
    return prob


def _conditional_quantile_remaining(
    curve: Sequence[tuple[float, float]],
    elapsed: float,
    exceedance_target: float,
    fallback_remaining: float,
) -> float:
    """Compute smallest x >= 0 such that P(T > elapsed + x | T > elapsed) <= exceedance_target.

    exceedance_target = 0.75 for p25 (earliest), 0.50 for p50 (median), 0.20 for p80 (conservative).
    """
    base_s = _survival_at(curve, elapsed)
    if base_s <= 1e-6:
        return fallback_remaining
    threshold = base_s * exceedance_target
    for ct, cp in curve:
        if ct <= elapsed:
            continue
        if cp <= threshold:
            return max(1.0, ct - elapsed)
    # Curve tail did not drop below threshold (e.g. heavy right-censoring)
    last_t = curve[-1][0] if curve else elapsed
    return max(fallback_remaining, (last_t - elapsed) + 5.0)


def estimate_remaining_dining_minutes(
    *,
    policy: PolicySpec,
    meal_stage: str | None,
    elapsed_minutes: float,
    party_size: int = 4,
    historical_samples: Sequence[HistoricalDurationSample] = (),
    as_of_utc: datetime | None = None,
    overrun_flagged: bool = False,
    stage_stale_minutes: float = 0.0,
) -> RemainingDurationEstimate:
    """Estimate remaining dining duration (excluding reset_minutes) with honest evidence mode.

    Never returns <= 0 for a physically occupied seated table (minimum 5 min remaining buffer).
    Excludes any historical sample with completed_at > as_of_utc to prevent future leakage.
    """
    stage_key = (meal_stage or "DINING").strip().upper()
    if stage_key in {"CLEANING", "DIRTY", "DEPARTED"}:
        return RemainingDurationEstimate(
            evidence_mode="DETERMINISTIC_RULES",
            earliest_minutes=0,
            median_minutes=0,
            conservative_minutes=0,
            sample_size=0,
            reason=f"Table is in {stage_key} stage; only reset buffer applies.",
        )

    elapsed = max(0.0, float(elapsed_minutes))
    dining_base = max(30.0, float(policy.dining_minutes))

    # Deterministic stage-aware baseline
    e_frac, m_frac, c_frac = STAGE_REMAINING_FRACTIONS.get(stage_key, (0.35, 0.55, 0.80))
    stage_earliest = dining_base * e_frac
    stage_median = dining_base * m_frac
    stage_conservative = dining_base * c_frac

    time_rem = dining_base - elapsed
    if time_rem <= 0 or overrun_flagged:
        # Overdue seated table is NEVER treated as departed
        overdue = max(0.0, -time_rem)
        det_earliest = max(5, min(10, int(math.ceil(stage_earliest * 0.5)) if stage_earliest > 0 else 5))
        det_median = max(10, int(math.ceil(max(stage_earliest, min(20.0, 10.0 + overdue * 0.25)))))
        det_conservative = max(det_median + 10, int(math.ceil(max(stage_median, 20.0 + overdue * 0.4))))
    else:
        # Blend stage-based remaining and elapsed-based remaining conservatively
        det_earliest = max(5, int(math.ceil(min(time_rem * 0.8, stage_earliest))))
        det_median = max(det_earliest, int(math.ceil(0.5 * time_rem + 0.5 * stage_median)))
        det_conservative = max(
            det_median + 5,
            int(math.ceil(max(time_rem * 1.15, stage_conservative))),
        )

    # Slight conservative bump if stage update appears stale
    if stage_stale_minutes >= 25.0:
        det_conservative += 10
        det_median += 5

    # Filter historical samples strictly (no future data leakage)
    usable: list[HistoricalDurationSample] = []
    bucket = _party_bucket(party_size)
    bucket_completed = 0
    for s in historical_samples:
        if s.duration_minutes <= 0:
            continue
        if as_of_utc is not None and s.completed_at is not None and s.completed_at > as_of_utc:
            continue
        if _party_bucket(s.party_size) == bucket:
            usable.append(s)
            if not s.censored:
                bucket_completed += 1

    # Fall back to outlet-wide samples if bucket has < MIN_EMPIRICAL_SAMPLES
    if bucket_completed < MIN_EMPIRICAL_SAMPLES:
        usable = [
            s
            for s in historical_samples
            if s.duration_minutes > 0
            and (as_of_utc is None or s.completed_at is None or s.completed_at <= as_of_utc)
        ]
        completed_count = sum(1 for s in usable if not s.censored)
        scope_label = "outlet"
    else:
        completed_count = bucket_completed
        scope_label = f"{bucket}-party"

    if completed_count >= MIN_EMPIRICAL_SAMPLES:
        curve = _kaplan_meier_curve(usable)
        if curve and len(curve) >= 3:
            p25 = _conditional_quantile_remaining(curve, elapsed, 0.75, float(det_earliest))
            p50 = _conditional_quantile_remaining(curve, elapsed, 0.50, float(det_median))
            p80 = _conditional_quantile_remaining(curve, elapsed, 0.20, float(det_conservative))
            # Enforce monotonicity & non-zero seated floor
            e_min = max(5, int(math.ceil(p25)))
            m_min = max(e_min, int(math.ceil(p50)))
            c_min = max(m_min, int(math.ceil(p80)))
            if stage_key in {"FINISHING", "PAYMENT", "PAYING"} and not overrun_flagged:
                e_min = min(e_min, det_earliest + 5)
                m_min = min(m_min, det_median + 8)
                c_min = max(m_min, min(c_min, det_conservative + 10))
            return RemainingDurationEstimate(
                evidence_mode="EMPIRICAL_SURVIVAL",
                earliest_minutes=e_min,
                median_minutes=m_min,
                conservative_minutes=c_min,
                sample_size=completed_count,
                reason=(
                    f"Kaplan-Meier conditional survival from {completed_count} completed "
                    f"{scope_label} visits at {int(elapsed)}m elapsed."
                ),
            )

    return RemainingDurationEstimate(
        evidence_mode="DETERMINISTIC_RULES",
        earliest_minutes=det_earliest,
        median_minutes=det_median,
        conservative_minutes=det_conservative,
        sample_size=completed_count,
        reason=(
            f"Stage-aware rule ({stage_key}, {int(elapsed)}m elapsed vs "
            f"{int(dining_base)}m typical); {completed_count}/{MIN_EMPIRICAL_SAMPLES} "
            f"historical visits available."
        ),
    )


def _format_hhmm(dt: datetime, tz_name: str) -> str:
    try:
        return dt.astimezone(ZoneInfo(tz_name)).strftime("%H:%M")
    except Exception:
        return dt.astimezone(UTC).strftime("%H:%M")


def compute_table_readiness(
    snapshot: OutletSnapshot,
    *,
    historical_samples: Sequence[HistoricalDurationSample] = (),
    session_started_at: dict[UUID, datetime] | None = None,
    session_party_sizes: dict[UUID, int] | None = None,
    horizon_minutes: int = 120,
) -> dict[UUID, TableReadiness]:
    """Compute earliest / median / conservative ready UTC for every active physical table."""
    now = snapshot.as_of_utc
    reset = max(0, int(snapshot.policy.reset_minutes))
    sess_by_table: dict[UUID, LiveSessionSpec] = {s.table_id: s for s in snapshot.live_sessions}
    started_map = session_started_at or {}
    ps_map = session_party_sizes or {}
    horizon_end = now + timedelta(minutes=horizon_minutes)

    result: dict[UUID, TableReadiness] = {}
    for tbl in snapshot.tables:
        if not tbl.active:
            result[tbl.physical_table_id] = TableReadiness(
                table_id=tbl.physical_table_id,
                label=tbl.label,
                state="CLOSED",
                earliest_ready_utc=None,
                median_ready_utc=None,
                conservative_ready_utc=None,
                evidence_mode="DETERMINISTIC_RULES",
                sample_size=0,
            )
            continue

        # Check active closure covering now
        active_closure: ClosureSpec | None = None
        for cl in snapshot.closures:
            if cl.table_id == tbl.physical_table_id and cl.window.start_utc <= now < cl.window.end_utc:
                active_closure = cl
                break
        if active_closure is not None:
            if active_closure.window.end_utc >= horizon_end:
                result[tbl.physical_table_id] = TableReadiness(
                    table_id=tbl.physical_table_id,
                    label=tbl.label,
                    state="CLOSED",
                    earliest_ready_utc=None,
                    median_ready_utc=None,
                    conservative_ready_utc=None,
                    evidence_mode="DETERMINISTIC_RULES",
                    sample_size=0,
                )
            else:
                end_dt = active_closure.window.end_utc
                result[tbl.physical_table_id] = TableReadiness(
                    table_id=tbl.physical_table_id,
                    label=tbl.label,
                    state="CLOSED",
                    earliest_ready_utc=end_dt,
                    median_ready_utc=end_dt,
                    conservative_ready_utc=end_dt,
                    evidence_mode="DETERMINISTIC_RULES",
                    sample_size=0,
                )
            continue

        sess = sess_by_table.get(tbl.physical_table_id)
        if sess is None:
            result[tbl.physical_table_id] = TableReadiness(
                table_id=tbl.physical_table_id,
                label=tbl.label,
                state="READY",
                earliest_ready_utc=now,
                median_ready_utc=now,
                conservative_ready_utc=now,
                evidence_mode="DETERMINISTIC_RULES",
                sample_size=0,
            )
            continue

        if sess.departed_at is not None or sess.meal_stage.upper() in {"CLEANING", "DIRTY", "DEPARTED"}:
            dep = sess.departed_at or now
            rem_clean = max(1, int(math.ceil((dep + timedelta(minutes=reset) - now).total_seconds() / 60.0)))
            result[tbl.physical_table_id] = TableReadiness(
                table_id=tbl.physical_table_id,
                label=tbl.label,
                state="CLEANING",
                earliest_ready_utc=now + timedelta(minutes=max(1, rem_clean - 2)),
                median_ready_utc=now + timedelta(minutes=rem_clean),
                conservative_ready_utc=now + timedelta(minutes=rem_clean + 5),
                evidence_mode="DETERMINISTIC_RULES",
                sample_size=0,
                meal_stage=sess.meal_stage,
                overrun_flagged=sess.overrun_flagged,
            )
            continue

        # Occupied seated session
        started = started_map.get(tbl.physical_table_id)
        if started is not None:
            elapsed = max(0.0, (now - started).total_seconds() / 60.0)
        elif sess.expected_ready_utc is not None:
            # Infer elapsed roughly from dining+reset window without going negative
            inferred_rem = max(0.0, (sess.expected_ready_utc - now).total_seconds() / 60.0 - reset)
            elapsed = max(0.0, float(snapshot.policy.dining_minutes) - inferred_rem)
        else:
            elapsed = 0.0

        est = estimate_remaining_dining_minutes(
            policy=snapshot.policy,
            meal_stage=sess.meal_stage,
            elapsed_minutes=elapsed,
            party_size=ps_map.get(tbl.physical_table_id, tbl.seats),
            historical_samples=historical_samples,
            as_of_utc=now,
            overrun_flagged=sess.overrun_flagged,
        )
        # Never ignore explicit expected_ready_utc overrun if it is further out than rule estimate
        e_ready = now + timedelta(minutes=est.earliest_minutes + reset)
        m_ready = now + timedelta(minutes=est.median_minutes + reset)
        c_ready = now + timedelta(minutes=est.conservative_minutes + reset)
        if sess.expected_ready_high_utc is not None and sess.expected_ready_high_utc > c_ready:
            c_ready = sess.expected_ready_high_utc
        if sess.expected_ready_utc is not None and sess.overrun_flagged and sess.expected_ready_utc > m_ready:
            m_ready = sess.expected_ready_utc
        if sess.overrun_flagged and m_ready < now + timedelta(minutes=10 + reset):
            m_ready = now + timedelta(minutes=10 + reset)
            c_ready = max(c_ready, m_ready + timedelta(minutes=10))

        result[tbl.physical_table_id] = TableReadiness(
            table_id=tbl.physical_table_id,
            label=tbl.label,
            state="OVERRUNNING" if sess.overrun_flagged else "OCCUPIED",
            earliest_ready_utc=e_ready,
            median_ready_utc=m_ready,
            conservative_ready_utc=c_ready,
            evidence_mode=est.evidence_mode,
            sample_size=est.sample_size,
            meal_stage=sess.meal_stage,
            overrun_flagged=sess.overrun_flagged,
        )

    return result


def compute_combination_readiness(
    combo: CombinationSpec,
    table_readiness: dict[UUID, TableReadiness],
) -> tuple[datetime | None, datetime | None, datetime | None]:
    """Return (earliest, median, conservative) ready UTC as MAX across all component tables."""
    earliests: list[datetime] = []
    medians: list[datetime] = []
    conservatives: list[datetime] = []
    for tid in combo.member_table_ids:
        tr = table_readiness.get(tid)
        if tr is None or tr.median_ready_utc is None or tr.earliest_ready_utc is None or tr.conservative_ready_utc is None:
            return (None, None, None)
        earliests.append(tr.earliest_ready_utc)
        medians.append(tr.median_ready_utc)
        conservatives.append(tr.conservative_ready_utc)
    if not medians:
        return (None, None, None)
    return (max(earliests), max(medians), max(conservatives))


def _max_ready(
    table_ids: Sequence[UUID],
    table_readiness: dict[UUID, TableReadiness],
) -> tuple[datetime | None, datetime | None, datetime | None, TableReadiness | None]:
    e_list: list[datetime] = []
    m_list: list[datetime] = []
    c_list: list[datetime] = []
    bottleneck: TableReadiness | None = None
    for tid in table_ids:
        tr = table_readiness.get(tid)
        if tr is None or tr.median_ready_utc is None or tr.earliest_ready_utc is None or tr.conservative_ready_utc is None:
            return (None, None, None, tr)
        e_list.append(tr.earliest_ready_utc)
        m_list.append(tr.median_ready_utc)
        c_list.append(tr.conservative_ready_utc)
        if bottleneck is None or (bottleneck.median_ready_utc is not None and tr.median_ready_utc > bottleneck.median_ready_utc):
            bottleneck = tr
    if not m_list:
        return (None, None, None, None)
    return (max(e_list), max(m_list), max(c_list), bottleneck)


def _has_feasible_timely_alternative(
    snapshot: OutletSnapshot,
    booking: UpcomingBookingSpec,
    table_readiness: dict[UUID, TableReadiness],
    *,
    claims_by_table: dict[UUID, list[ActiveClaimSpec]],
    closures_by_table: dict[UUID, list[ClosureSpec]],
) -> bool:
    """Check if any compatible single table or approved combination is free AND ready on time."""
    target_interval = TimeInterval(booking.scheduled_start_utc, booking.scheduled_end_utc)
    assigned_set = set(booking.assigned_table_ids)
    req = booking.required_features

    def _table_ok(tid: UUID) -> bool:
        tr = table_readiness.get(tid)
        if tr is None or tr.median_ready_utc is None:
            return False
        if tr.median_ready_utc > booking.scheduled_start_utc:
            return False
        for cl in closures_by_table.get(tid, ()):
            if cl.window.overlaps(target_interval):
                return False
        for c in claims_by_table.get(tid, ()):
            if booking.active_allocation_id is not None and c.allocation_id == booking.active_allocation_id:
                continue
            if c.window.overlaps(target_interval):
                return False
        return True

    for tbl in snapshot.tables:
        if not tbl.active or tbl.physical_table_id in assigned_set:
            continue
        if tbl.seats < booking.party_size:
            continue
        if not req.issubset(tbl.verified_features):
            continue
        if _table_ok(tbl.physical_table_id):
            return True

    for combo in snapshot.combinations:
        if not combo.approved:
            continue
        if set(combo.member_table_ids) == assigned_set:
            continue
        if combo.effective_seats < booking.party_size:
            continue
        if not req.issubset(combo.verified_features):
            continue
        if all(_table_ok(tid) for tid in combo.member_table_ids):
            return True

    return False


def _delay_minutes(ready_utc: datetime | None, scheduled_start_utc: datetime) -> int:
    if ready_utc is None:
        return 999
    diff = (ready_utc - scheduled_start_utc).total_seconds() / 60.0
    return max(0, int(math.ceil(diff)))


def _classify_risk(
    *,
    assigned_closed: bool,
    expected_delay: int,
    worst_case_delay: int,
    has_alternative: bool,
    overrun: bool,
) -> tuple[RiskLevel, RiskLevel, RiskLevel]:
    """Return (assigned_table_risk, fulfilment_risk, overall_risk_level)."""
    if assigned_closed:
        assigned: RiskLevel = "BLOCKED"
        fulfilment: RiskLevel = "WATCH" if has_alternative else "BLOCKED"
        return (assigned, fulfilment, "BLOCKED")

    if expected_delay >= 15 or (overrun and expected_delay >= 10):
        assigned = "CRITICAL"
    elif expected_delay >= 5:
        assigned = "AT_RISK"
    elif worst_case_delay >= 10 or overrun:
        assigned = "WATCH"
    else:
        assigned = "SAFE"

    if assigned == "SAFE":
        fulfilment = "SAFE"
    elif has_alternative:
        fulfilment = "WATCH" if assigned in {"AT_RISK", "CRITICAL"} else "SAFE"
    else:
        fulfilment = assigned

    overall = assigned if assigned in {"CRITICAL", "AT_RISK", "BLOCKED"} else assigned
    return (assigned, fulfilment, overall)


def assess_reservation_risks(
    snapshot: OutletSnapshot,
    bookings: Sequence[UpcomingBookingSpec],
    table_readiness: dict[UUID, TableReadiness],
    *,
    horizon_minutes: int = 120,
) -> list[BookingRiskAssessment]:
    """Classify risk for active CONFIRMED/CHECKED_IN bookings within planning horizon."""
    now = snapshot.as_of_utc
    horizon_end = now + timedelta(minutes=horizon_minutes)
    claims_by_table: dict[UUID, list[ActiveClaimSpec]] = {}
    for c in snapshot.claims:
        claims_by_table.setdefault(c.table_id, []).append(c)
    closures_by_table: dict[UUID, list[ClosureSpec]] = {}
    for cl in snapshot.closures:
        closures_by_table.setdefault(cl.table_id, []).append(cl)

    tbl_by_id: dict[UUID, TableSpec] = {t.physical_table_id: t for t in snapshot.tables}
    assessments: list[BookingRiskAssessment] = []

    for b in sorted(bookings, key=lambda x: (x.scheduled_start_utc, x.reference_code)):
        if b.status not in {"CONFIRMED", "CHECKED_IN"}:
            continue
        if b.scheduled_start_utc > horizon_end:
            continue
        # Only skip bookings already well past grace window that never arrived
        if b.status == "CONFIRMED" and b.scheduled_start_utc < now - timedelta(
            minutes=snapshot.policy.late_grace_minutes + 30
        ):
            continue

        if not b.assigned_table_ids:
            assessments.append(
                BookingRiskAssessment(
                    booking_id=b.booking_id,
                    reference_code=b.reference_code,
                    guest_display_name=b.guest_display_name,
                    party_size=b.party_size,
                    status=b.status,
                    scheduled_start_utc=b.scheduled_start_utc,
                    assigned_table_ids=(),
                    assigned_labels=(),
                    assigned_table_risk="BLOCKED",
                    fulfilment_risk="BLOCKED",
                    risk_level="INSUFFICIENT_DATA",
                    expected_delay_minutes=0,
                    worst_case_delay_minutes=0,
                    assigned_earliest_ready_utc=None,
                    assigned_median_ready_utc=None,
                    assigned_conservative_ready_utc=None,
                    has_feasible_alternative=False,
                    evidence_mode="DETERMINISTIC_RULES",
                    sample_size=0,
                    explanation=(
                        f"Reservation {b.reference_code} for {b.party_size} has no assigned table."
                    ),
                    version=b.version,
                )
            )
            continue

        e_ready, m_ready, c_ready, bottleneck = _max_ready(b.assigned_table_ids, table_readiness)
        # Check closures during the booking's scheduled window
        target_interval = TimeInterval(b.scheduled_start_utc, b.scheduled_end_utc)
        closed_during_booking = any(
            cl.window.overlaps(target_interval)
            for tid in b.assigned_table_ids
            for cl in closures_by_table.get(tid, ())
        ) or any(
            (tbl_by_id.get(tid) is not None and not tbl_by_id[tid].active)
            for tid in b.assigned_table_ids
        )
        assigned_closed = closed_during_booking or m_ready is None

        exp_delay = 0 if assigned_closed else _delay_minutes(m_ready, b.scheduled_start_utc)
        worst_delay = 0 if assigned_closed else _delay_minutes(c_ready, b.scheduled_start_utc)
        overrun = bool(bottleneck and bottleneck.overrun_flagged)

        has_alt = _has_feasible_timely_alternative(
            snapshot,
            b,
            table_readiness,
            claims_by_table=claims_by_table,
            closures_by_table=closures_by_table,
        )

        assigned_risk, fulfilment_risk, overall = _classify_risk(
            assigned_closed=assigned_closed,
            expected_delay=exp_delay,
            worst_case_delay=worst_delay,
            has_alternative=has_alt,
            overrun=overrun,
        )

        ev_mode: EvidenceMode = bottleneck.evidence_mode if bottleneck else "DETERMINISTIC_RULES"
        s_size = bottleneck.sample_size if bottleneck else 0
        due_in = int(round((b.scheduled_start_utc - now).total_seconds() / 60.0))
        due_phrase = (
            f"due in {due_in} min"
            if due_in > 0
            else (f"{abs(due_in)} min past promised time" if due_in < 0 else "due now")
        )
        lbl = " + ".join(b.assigned_labels) or (bottleneck.label if bottleneck else "Assigned table")
        if assigned_closed:
            expl = (
                f"Reservation for {b.party_size} ({b.reference_code}) is {due_phrase}. "
                f"{lbl} is closed/unavailable during this window."
                + (" Alternative compatible table is available." if has_alt else " No compatible alternative available.")
            )
        elif overall == "SAFE":
            expl = f"Reservation for {b.party_size} ({b.reference_code}) is {due_phrase}. {lbl} is projected ready on time."
        else:
            stage_desc = (
                bottleneck.meal_stage.lower().replace("_", " ")
                if bottleneck and bottleneck.meal_stage
                else "occupied"
            )
            state_desc = (
                "remains cleaning"
                if bottleneck and bottleneck.state == "CLEANING"
                else (
                    f"is overrunning ({stage_desc})"
                    if overrun
                    else f"remains occupied ({stage_desc})"
                )
            )
            ready_str = _format_hhmm(m_ready, snapshot.timezone) if m_ready else "unknown"
            alt_note = (
                " Alternative table available."
                if has_alt
                else " No free alternative currently detected."
            )
            expl = (
                f"Reservation for {b.party_size} is {due_phrase}. {lbl} {state_desc}; "
                f"projected ready {ready_str} (+{exp_delay}m expected delay, +{worst_delay}m conservative)."
                f"{alt_note}"
            )

        assessments.append(
            BookingRiskAssessment(
                booking_id=b.booking_id,
                reference_code=b.reference_code,
                guest_display_name=b.guest_display_name,
                party_size=b.party_size,
                status=b.status,
                scheduled_start_utc=b.scheduled_start_utc,
                assigned_table_ids=b.assigned_table_ids,
                assigned_labels=b.assigned_labels,
                assigned_table_risk=assigned_risk,
                fulfilment_risk=fulfilment_risk,
                risk_level=overall,
                expected_delay_minutes=exp_delay,
                worst_case_delay_minutes=worst_delay,
                assigned_earliest_ready_utc=e_ready,
                assigned_median_ready_utc=m_ready,
                assigned_conservative_ready_utc=c_ready,
                has_feasible_alternative=has_alt,
                evidence_mode=ev_mode,
                sample_size=s_size,
                explanation=expl,
                version=b.version,
            )
        )

    risk_order = {
        "BLOCKED": 0,
        "CRITICAL": 1,
        "AT_RISK": 2,
        "WATCH": 3,
        "INSUFFICIENT_DATA": 4,
        "SAFE": 5,
    }
    assessments.sort(
        key=lambda a: (
            risk_order.get(a.risk_level, 9),
            -a.expected_delay_minutes,
            a.scheduled_start_utc,
        )
    )
    return assessments
