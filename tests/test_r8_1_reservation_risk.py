"""R8.1 Predictive Reservation Risk Detection & Survival Curve Tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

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
from app.domain.reservation_risk import (
    HistoricalDurationSample,
    UpcomingBookingSpec,
    assess_reservation_risks,
    compute_combination_readiness,
    compute_table_readiness,
    estimate_remaining_dining_minutes,
)


def _now() -> datetime:
    return datetime(2027, 1, 9, 14, 0, tzinfo=UTC)


def _make_snapshot(
    *,
    tables: list[TableSpec],
    combos: list[CombinationSpec] = (),
    sessions: list[LiveSessionSpec] = (),
    claims: list[ActiveClaimSpec] = (),
    closures: list[ClosureSpec] = (),
    policy: PolicySpec | None = None,
) -> OutletSnapshot:
    return OutletSnapshot(
        outlet_id=uuid4(),
        outlet_code="TST-01",
        timezone="Asia/Kolkata",
        revision=1,
        as_of_utc=_now(),
        policy=policy or PolicySpec(version=1, dining_minutes=75, reset_minutes=10),
        services=(),
        tables=tuple(tables),
        combinations=tuple(combos),
        claims=tuple(claims),
        closures=tuple(closures),
        live_sessions=tuple(sessions),
    )


def test_deterministic_stage_aware_fallback_and_overdue_non_eviction() -> None:
    pol = PolicySpec(version=1, dining_minutes=75, reset_minutes=10)
    early = estimate_remaining_dining_minutes(
        policy=pol, meal_stage="ORDERING", elapsed_minutes=10, party_size=4
    )
    late = estimate_remaining_dining_minutes(
        policy=pol, meal_stage="FINISHING", elapsed_minutes=65, party_size=4
    )
    overdue = estimate_remaining_dining_minutes(
        policy=pol, meal_stage="DINING", elapsed_minutes=105, party_size=4, overrun_flagged=True
    )
    assert early.evidence_mode == "DETERMINISTIC_RULES"
    assert early.median_minutes > late.median_minutes
    assert early.earliest_minutes <= early.median_minutes <= early.conservative_minutes
    # Overdue table is NEVER assumed already departed
    assert overdue.earliest_minutes >= 5
    assert overdue.median_minutes >= 10
    assert overdue.conservative_minutes > overdue.median_minutes


def test_empirical_kaplan_meier_survival_and_no_future_leakage() -> None:
    now = _now()
    pol = PolicySpec(version=1, dining_minutes=75, reset_minutes=10)
    past_samples = [
        HistoricalDurationSample(
            duration_minutes=float(50 + (i % 5) * 10),
            party_size=4,
            censored=False,
            completed_at=now - timedelta(days=1, minutes=i),
        )
        for i in range(25)
    ]
    # Add censored ongoing samples and future samples (must be ignored!)
    future_samples = [
        HistoricalDurationSample(
            duration_minutes=300.0,
            party_size=4,
            censored=False,
            completed_at=now + timedelta(hours=2),
        )
        for _ in range(30)
    ]
    censored = [
        HistoricalDurationSample(duration_minutes=45.0, party_size=4, censored=True, completed_at=now)
        for _ in range(5)
    ]

    est = estimate_remaining_dining_minutes(
        policy=pol,
        meal_stage="DINING",
        elapsed_minutes=45,
        party_size=4,
        historical_samples=past_samples + future_samples + censored,
        as_of_utc=now,
    )
    assert est.evidence_mode == "EMPIRICAL_SURVIVAL"
    assert est.sample_size == 25
    assert est.earliest_minutes <= est.median_minutes <= est.conservative_minutes
    # Future 300-min outliers must NOT leak into the estimate
    assert est.conservative_minutes < 100


def test_combination_readiness_takes_max_across_components() -> None:
    now = _now()
    t1_id, t2_id = uuid4(), uuid4()
    tables = [
        TableSpec(t1_id, "M8", "MAIN", 4, frozenset(), frozenset()),
        TableSpec(t2_id, "M9", "MAIN", 4, frozenset(), frozenset()),
    ]
    combo = CombinationSpec(uuid4(), "M8+M9", 6, (t1_id, t2_id), frozenset(), frozenset())
    sessions = [
        LiveSessionSpec(
            table_id=t1_id,
            meal_stage="DINING",
            expected_ready_low_utc=now + timedelta(minutes=25),
            expected_ready_utc=now + timedelta(minutes=35),
            expected_ready_high_utc=now + timedelta(minutes=50),
            overrun_flagged=True,
            departed_at=None,
        )
    ]
    snap = _make_snapshot(tables=tables, combos=[combo], sessions=sessions)
    readiness = compute_table_readiness(snap)
    assert readiness[t2_id].state == "READY"
    assert readiness[t1_id].state == "OVERRUNNING"
    ce, cm, cc = compute_combination_readiness(combo, readiness)
    assert cm == readiness[t1_id].median_ready_utc
    assert cc == readiness[t1_id].conservative_ready_utc
    assert ce == readiness[t1_id].earliest_ready_utc


def test_assigned_table_risk_vs_fulfilment_risk() -> None:
    now = _now()
    t3_id, t4_id = uuid4(), uuid4()
    tables = [
        TableSpec(t3_id, "T3", "MAIN", 4, frozenset(), frozenset()),
        TableSpec(t4_id, "T4", "MAIN", 4, frozenset(), frozenset()),
    ]
    sessions = [
        LiveSessionSpec(
            table_id=t3_id,
            meal_stage="DINING",
            expected_ready_low_utc=now + timedelta(minutes=30),
            expected_ready_utc=now + timedelta(minutes=45),
            expected_ready_high_utc=now + timedelta(minutes=60),
            overrun_flagged=True,
            departed_at=None,
        )
    ]
    alloc_id = uuid4()
    booking = UpcomingBookingSpec(
        booking_id=uuid4(),
        reference_code="BK-RISK1",
        guest_display_name="Priya",
        party_size=4,
        status="CONFIRMED",
        scheduled_start_utc=now + timedelta(minutes=20),
        scheduled_end_utc=now + timedelta(minutes=105),
        assigned_table_ids=(t3_id,),
        assigned_labels=("T3",),
        active_allocation_id=alloc_id,
    )
    snap = _make_snapshot(
        tables=tables,
        sessions=sessions,
        claims=[ActiveClaimSpec(alloc_id, t3_id, "BOOKING", booking.booking_id, TimeInterval(booking.scheduled_start_utc, booking.scheduled_end_utc))],
    )
    readiness = compute_table_readiness(snap)
    assessments = assess_reservation_risks(snap, [booking], readiness)
    assert len(assessments) == 1
    a = assessments[0]
    assert a.assigned_table_risk == "CRITICAL"
    assert a.has_feasible_alternative is True
    assert a.fulfilment_risk == "WATCH"
    assert a.expected_delay_minutes >= 20
    # Zero uncalibrated probability % in deterministic rules mode
    assert "%" not in a.explanation
    assert a.evidence_mode == "DETERMINISTIC_RULES"
