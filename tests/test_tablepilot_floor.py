"""Run from Tablepilot root with PYTHONPATH=apps/api python -m unittest discover -s tests -p test_tablepilot_floor.py -v
Copy this file into tests/ first. Uses pure domain code only. Two failures expected at 2e99de1b.
"""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest import TestCase, main
from uuid import UUID

from app.domain.forecasting import SectionStaffState, compute_staffing_recommendations
from app.domain.planner import (
    ActiveClaimSpec, ClosureSpec, LiveSessionSpec, OutletSnapshot, PolicySpec,
    ServiceWindowSpec, TableSpec, TimeInterval,
)
from app.domain.wait_estimator import estimate_wait_for_party

START = datetime.fromisoformat("2027-01-09T19:30:00+05:30").astimezone(UTC)
IDS = tuple(UUID(int=i) for i in range(1, 5))


def at(minutes):
    return START + timedelta(minutes=minutes)


def dinner():
    tables = tuple(
        TableSpec(key, f"T{n}", "MAIN", size,
                  frozenset({"step_free"}) if n == 2 else frozenset(), frozenset())
        for n, (key, size) in enumerate(zip(IDS, [2, 4, 4, 6]), 1)
    )
    claims = tuple(
        ActiveClaimSpec(UUID(int=n+10), IDS[n-1], "BOOKING", UUID(int=n+20),
                        TimeInterval(at(offset), at(offset+85)))
        for n, offset in [(2, 30), (4, 15)]
    )
    return OutletSnapshot(
        UUID(int=30), "BLR-01", "Asia/Kolkata", 41, START, PolicySpec(1),
        (ServiceWindowSpec(START.date(), "Dinner", at(-90), at(210)),),
        tables, (), claims, (),
        (LiveSessionSpec(IDS[2], "DESSERT", at(15), at(20), at(25), False, None),)
    )


class DinnerFloor(TestCase):
    def test_protection(self):
        r = estimate_wait_for_party(dinner(), party_size=4)
        self.assertEqual((r.action, r.range_low_minutes, r.range_high_minutes), ("WAIT", 15, 25))

    def test_reset(self):
        snap = replace(dinner(), live_sessions=(), as_of_utc=at(20))
        r = estimate_wait_for_party(snap, party_size=4)
        self.assertEqual((r.action, r.candidate_labels), ("SEAT_NOW", ("T3",)))

    def test_overrun(self):
        snap = replace(dinner(), as_of_utc=at(25))
        self.assertEqual(estimate_wait_for_party(snap, party_size=4).action, "HOST_CHECKING")

    def test_after_close(self):
        snap = replace(dinner(), live_sessions=(), as_of_utc=at(220))
        r = estimate_wait_for_party(snap, party_size=4)
        self.assertNotEqual(r.action, "SEAT_NOW", r.explanation)

    def test_emergency_closure(self):
        closure = ClosureSpec(IDS[2], TimeInterval(at(10), at(140)), "EMERGENCY")
        snap = replace(dinner(), closures=(closure,))
        r = estimate_wait_for_party(snap, party_size=4)
        self.assertNotEqual((r.range_low_minutes, r.range_high_minutes), (15, 25), r.explanation)

    def test_limited_donor(self):
        r = compute_staffing_recommendations([
            SectionStaffState("Roof", 24, 2, 0, 1),
            SectionStaffState("Main", 6, 2, 1, 1),
        ])
        self.assertEqual(r["total_uncovered"], 1)
        self.assertEqual(sum(m["count"] for m in r["proposed_moves"]), 1)


if __name__ == "__main__":
    main()
