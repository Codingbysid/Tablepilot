"""R8.2 Bounded Reassignment Optimizer Scenarios & 10/40/75/100-Table Benchmark."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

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
from app.domain.reassignment_optimizer import solve_reassignments
from app.domain.reservation_risk import (
    UpcomingBookingSpec,
    assess_reservation_risks,
    compute_table_readiness,
)


def _now() -> datetime:
    return datetime(2027, 1, 9, 14, 0, tzinfo=UTC)


def _snap(
    tables: list[TableSpec],
    combos: list[CombinationSpec] = (),
    sessions: list[LiveSessionSpec] = (),
    claims: list[ActiveClaimSpec] = (),
    closures: list[ClosureSpec] = (),
) -> OutletSnapshot:
    return OutletSnapshot(
        outlet_id=uuid4(),
        outlet_code="TST-01",
        timezone="Asia/Kolkata",
        revision=1,
        as_of_utc=_now(),
        policy=PolicySpec(version=1, dining_minutes=75, reset_minutes=10),
        services=(),
        tables=tuple(tables),
        combinations=tuple(combos),
        claims=tuple(claims),
        closures=tuple(closures),
        live_sessions=tuple(sessions),
    )


def _bk(
    ref: str,
    party_size: int,
    tids: tuple[UUID, ...],
    labels: tuple[str, ...],
    start_offset_min: int,
    req: frozenset[str] = frozenset(),
    status: str = "CONFIRMED",
    combo_id: UUID | None = None,
) -> tuple[UpcomingBookingSpec, list[ActiveClaimSpec]]:
    now = _now()
    st = now + timedelta(minutes=start_offset_min)
    en = st + timedelta(minutes=85)
    bid = uuid4()
    aid = uuid4()
    b = UpcomingBookingSpec(
        booking_id=bid,
        reference_code=ref,
        guest_display_name=f"Guest {ref}",
        party_size=party_size,
        status=status,
        scheduled_start_utc=st,
        scheduled_end_utc=en,
        assigned_table_ids=tids,
        assigned_labels=labels,
        active_allocation_id=aid,
        required_features=req,
        combination_id=combo_id,
    )
    claims = [ActiveClaimSpec(aid, tid, "BOOKING", bid, TimeInterval(st, en)) for tid in tids]
    return b, claims


def test_r8_2_scenario_1_direct_move() -> None:
    t1, t2 = uuid4(), uuid4()
    now = _now()
    b1, c1 = _bk("B1", 4, (t1,), ("T1",), 15)
    s = _snap(
        [TableSpec(t1, "T1", "MAIN", 4, frozenset(), frozenset()), TableSpec(t2, "T2", "MAIN", 4, frozenset(), frozenset())],
        sessions=[LiveSessionSpec(t1, "DINING", now + timedelta(minutes=30), now + timedelta(minutes=40), now + timedelta(minutes=55), True, None)],
        claims=c1,
    )
    rd = compute_table_readiness(s)
    assess = assess_reservation_risks(s, [b1], rd)
    props = solve_reassignments(s, [b1], assess, rd)
    assert len(props) == 1
    assert props[0].feasible is True
    assert props[0].strategy == "DIRECT_MOVE"
    assert props[0].required_role == "host"
    assert props[0].moves[0].to_labels == ("T2",)
    assert props[0].delay_after_minutes == 0


def test_r8_2_scenario_2_pairwise_swap() -> None:
    t1, t2 = uuid4(), uuid4()
    now = _now()
    # B1 (4p) at +15m is stuck behind overrun on T1; B2 (4p) at +75m is on free T2.
    # T1 will be ready at +40m, well before B2 arrives at +75m!
    # B1 is NOT overlapping B2, so T2 is free at +15m? Wait: make B2 start at +60m (overlaps B1's 15..100 window!)
    b1, c1 = _bk("B1", 4, (t1,), ("T1",), 15)
    b2, c2 = _bk("B2", 4, (t2,), ("T2",), 60)
    s = _snap(
        [TableSpec(t1, "T1", "MAIN", 4, frozenset(), frozenset()), TableSpec(t2, "T2", "MAIN", 4, frozenset(), frozenset())],
        sessions=[LiveSessionSpec(t1, "DINING", now + timedelta(minutes=30), now + timedelta(minutes=40), now + timedelta(minutes=55), True, None)],
        claims=c1 + c2,
    )
    rd = compute_table_readiness(s)
    assess = assess_reservation_risks(s, [b1, b2], rd)
    props = solve_reassignments(s, [b1, b2], assess, rd)
    assert len(props) == 1
    assert props[0].feasible is True
    assert props[0].strategy == "PAIRWISE_SWAP"
    assert props[0].required_role == "manager"
    assert len(props[0].moves) == 2
    assert props[0].delay_after_minutes == 0


def test_r8_2_scenario_3_4p_to_6p_without_displacing_6top() -> None:
    t1, t6_busy, t6_free = uuid4(), uuid4(), uuid4()
    now = _now()
    b1, c1 = _bk("B4", 4, (t1,), ("T1",), 15)
    b6, c6 = _bk("B6", 6, (t6_busy,), ("T6A",), 20)
    s = _snap(
        [
            TableSpec(t1, "T1", "MAIN", 4, frozenset(), frozenset()),
            TableSpec(t6_busy, "T6A", "MAIN", 6, frozenset(), frozenset()),
            TableSpec(t6_free, "T6B", "MAIN", 6, frozenset(), frozenset()),
        ],
        sessions=[LiveSessionSpec(t1, "DINING", now + timedelta(minutes=30), now + timedelta(minutes=40), now + timedelta(minutes=55), True, None)],
        claims=c1 + c6,
    )
    rd = compute_table_readiness(s)
    assess = assess_reservation_risks(s, [b1, b6], rd)
    props = solve_reassignments(s, [b1, b6], assess, rd)
    assert props[0].feasible is True
    assert props[0].moves[0].to_labels == ("T6B",)


def test_r8_2_scenario_4_approved_combination() -> None:
    t1, m8, m9 = uuid4(), uuid4(), uuid4()
    now = _now()
    b1, c1 = _bk("B6", 6, (t1,), ("T1",), 15)
    combo = CombinationSpec(uuid4(), "M8+M9", 6, (m8, m9), frozenset(), frozenset(), approved=True)
    s = _snap(
        [
            TableSpec(t1, "T1", "MAIN", 6, frozenset(), frozenset()),
            TableSpec(m8, "M8", "MAIN", 4, frozenset(), frozenset()),
            TableSpec(m9, "M9", "MAIN", 4, frozenset(), frozenset()),
        ],
        combos=[combo],
        sessions=[LiveSessionSpec(t1, "DINING", now + timedelta(minutes=30), now + timedelta(minutes=40), now + timedelta(minutes=55), True, None)],
        claims=c1,
    )
    rd = compute_table_readiness(s)
    assess = assess_reservation_risks(s, [b1], rd)
    props = solve_reassignments(s, [b1], assess, rd)
    assert props[0].feasible is True
    assert props[0].moves[0].combination_id == combo.combination_id
    assert set(props[0].moves[0].to_labels) == {"M8", "M9"}


def test_r8_2_scenario_5_step_free_preservation() -> None:
    t1, t_acc, t_std = uuid4(), uuid4(), uuid4()
    now = _now()
    b_std, c_std = _bk("STD", 4, (t1,), ("T1",), 15)
    s = _snap(
        [
            TableSpec(t1, "T1", "MAIN", 4, frozenset(), frozenset()),
            TableSpec(t_acc, "T_ACC", "MAIN", 4, frozenset({"step_free"}), frozenset()),
            TableSpec(t_std, "T_STD", "MAIN", 4, frozenset(), frozenset()),
        ],
        sessions=[LiveSessionSpec(t1, "DINING", now + timedelta(minutes=30), now + timedelta(minutes=40), now + timedelta(minutes=55), True, None)],
        claims=c_std,
    )
    rd = compute_table_readiness(s)
    assess = assess_reservation_risks(s, [b_std], rd)
    props = solve_reassignments(s, [b_std], assess, rd)
    # Must prefer T_STD over scarce step_free table T_ACC for non-step-free party
    assert props[0].moves[0].to_labels == ("T_STD",)


def test_r8_2_scenario_6_emergency_closure_recovery() -> None:
    t1, t2 = uuid4(), uuid4()
    now = _now()
    b1, c1 = _bk("CL1", 4, (t1,), ("T1",), 30)
    s = _snap(
        [TableSpec(t1, "T1", "MAIN", 4, frozenset(), frozenset()), TableSpec(t2, "T2", "MAIN", 4, frozenset(), frozenset())],
        claims=c1,
        closures=[ClosureSpec(t1, TimeInterval(now, now + timedelta(hours=3)), "MAINTENANCE")],
    )
    rd = compute_table_readiness(s)
    assess = assess_reservation_risks(s, [b1], rd)
    assert assess[0].assigned_table_risk == "BLOCKED"
    props = solve_reassignments(s, [b1], assess, rd)
    assert props[0].feasible is True
    assert props[0].moves[0].to_labels == ("T2",)


def test_r8_2_scenarios_7_8_9_10_overrun_early_simultaneous_and_no_alt() -> None:
    t1, t2, t3, t4 = uuid4(), uuid4(), uuid4(), uuid4()
    now = _now()
    # Two simultaneous at-risk bookings, only ONE free table -> one gets DIRECT_MOVE, other INTERVENTION_REQUIRED
    b1, c1 = _bk("S1", 4, (t1,), ("T1",), 10, status="CHECKED_IN")  # early arrival
    b2, c2 = _bk("S2", 4, (t2,), ("T2",), 15)
    b3, c3 = _bk("S3", 4, (t3,), ("T3",), 15)
    s = _snap(
        [
            TableSpec(t1, "T1", "MAIN", 4, frozenset(), frozenset()),
            TableSpec(t2, "T2", "MAIN", 4, frozenset(), frozenset()),
            TableSpec(t3, "T3", "MAIN", 4, frozenset(), frozenset()),
            TableSpec(t4, "T4", "MAIN", 4, frozenset(), frozenset()),
        ],
        sessions=[
            LiveSessionSpec(t1, "DINING", now + timedelta(minutes=30), now + timedelta(minutes=40), now + timedelta(minutes=55), True, None),
            LiveSessionSpec(t2, "DINING", now + timedelta(minutes=30), now + timedelta(minutes=40), now + timedelta(minutes=55), True, None),
        ],
        claims=c1 + c2 + c3,
    )
    rd = compute_table_readiness(s)
    assess = assess_reservation_risks(s, [b1, b2, b3], rd)
    props = solve_reassignments(s, [b1, b2, b3], assess, rd)
    by_bid = {p.trigger_booking_id: p for p in props}
    assert by_bid[b1.booking_id].feasible is True
    assert by_bid[b1.booking_id].moves[0].to_labels == ("T4",)
    assert by_bid[b2.booking_id].feasible is False
    assert by_bid[b2.booking_id].strategy == "INTERVENTION_REQUIRED"
    assert by_bid[b2.booking_id].guidance is not None


def test_r8_2_solver_benchmark_10_40_75_100_tables() -> None:
    now = _now()
    for n in (10, 40, 75, 100):
        tables = [
            TableSpec(uuid4(), f"T{i+1}", f"S{i % 4}", 4 if i % 3 else 6, frozenset(), frozenset())
            for i in range(n)
        ]
        bookings: list[UpcomingBookingSpec] = []
        claims: list[ActiveClaimSpec] = []
        sessions: list[LiveSessionSpec] = []
        for i in range(n // 2):
            t = tables[i]
            b, c = _bk(f"BK{i}", 4, (t.physical_table_id,), (t.label,), 20 + (i % 5) * 15)
            bookings.append(b)
            claims.extend(c)
            if i < max(2, n // 10):
                sessions.append(
                    LiveSessionSpec(
                        t.physical_table_id,
                        "DINING",
                        now + timedelta(minutes=30),
                        now + timedelta(minutes=45),
                        now + timedelta(minutes=60),
                        True,
                        None,
                    )
                )
        s = _snap(tables, sessions=sessions, claims=claims)
        rd = compute_table_readiness(s)
        assess = assess_reservation_risks(s, bookings, rd)
        t0 = time.perf_counter()
        props = solve_reassignments(s, bookings, assess, rd, budget_ms=25.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        print(f"[R8.2 Benchmark] n={n} tables -> {elapsed_ms:.2f}ms ({len(props)} proposals)")
        assert elapsed_ms < 50.0, f"Solver exceeded 50ms at {n} tables: {elapsed_ms:.2f}ms"
