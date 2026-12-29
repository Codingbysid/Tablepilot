"""R8.2 Bounded Reassignment Optimizer.

Computes safe, human-approved recovery proposals for bookings classified AT_RISK, CRITICAL,
or BLOCKED. NEVER mutates DB state or auto-applies changes.

Strategies (bounded wall-clock budget, default 25ms per outlet):
  1. Single direct reassignment (table or approved combination) -> required_role='host'
  2. Pairwise 2-booking swap between compatible future bookings -> required_role='manager'
  3. INTERVENTION_REQUIRED (feasible=False) with structured operational guidance
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.domain.planner import (
    ActiveClaimSpec,
    ClosureSpec,
    CombinationSpec,
    OutletSnapshot,
    TableSpec,
    TimeInterval,
)
from app.domain.reservation_risk import (
    BookingRiskAssessment,
    EvidenceMode,
    TableReadiness,
    UpcomingBookingSpec,
)


@dataclass(frozen=True)
class ProposedMove:
    booking_id: UUID
    reference_code: str
    guest_display_name: str
    party_size: int
    from_table_ids: tuple[UUID, ...]
    from_labels: tuple[str, ...]
    to_table_ids: tuple[UUID, ...]
    to_labels: tuple[str, ...]
    combination_id: UUID | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "booking_id": str(self.booking_id),
            "reference_code": self.reference_code,
            "guest_display_name": self.guest_display_name,
            "party_size": self.party_size,
            "from_table_ids": [str(x) for x in self.from_table_ids],
            "from_labels": list(self.from_labels),
            "to_table_ids": [str(x) for x in self.to_table_ids],
            "to_labels": list(self.to_labels),
            "combination_id": str(self.combination_id) if self.combination_id else None,
        }


@dataclass(frozen=True)
class ReassignmentProposal:
    trigger_booking_id: UUID
    strategy: str  # "DIRECT_MOVE" | "PAIRWISE_SWAP" | "INTERVENTION_REQUIRED"
    feasible: bool
    moves: tuple[ProposedMove, ...]
    booking_versions: dict[UUID, int]
    delay_before_minutes: int
    delay_after_minutes: int
    estimated_delay_reduction_minutes: int
    risk_level: str
    evidence_mode: EvidenceMode
    required_role: str  # "host" | "manager"
    explanation: str
    guidance: str | None = None
    score: tuple[int, ...] = field(default_factory=tuple)


def _delay_from_ready(ready_utc: datetime | None, scheduled_start_utc: datetime) -> int:
    if ready_utc is None:
        return 999
    return max(0, int(math.ceil((ready_utc - scheduled_start_utc).total_seconds() / 60.0)))


def _slot_is_free_and_safe(
    *,
    table_ids: Sequence[UUID],
    booking: UpcomingBookingSpec,
    table_readiness: dict[UUID, TableReadiness],
    claims_by_table: dict[UUID, list[ActiveClaimSpec]],
    closures_by_table: dict[UUID, list[ClosureSpec]],
    tbl_by_id: dict[UUID, TableSpec],
    excluded_allocation_ids: frozenset[UUID],
) -> tuple[bool, int]:
    """Return (feasible, projected_delay_minutes) for placing booking on table_ids."""
    interval = TimeInterval(booking.scheduled_start_utc, booking.scheduled_end_utc)
    max_delay = 0

    for tid in table_ids:
        tbl = tbl_by_id.get(tid)
        if tbl is None or not tbl.active:
            return (False, 999)
        for cl in closures_by_table.get(tid, ()):
            if cl.window.overlaps(interval):
                return (False, 999)
        for c in claims_by_table.get(tid, ()):
            if c.allocation_id in excluded_allocation_ids:
                continue
            if c.window.overlaps(interval):
                return (False, 999)
        tr = table_readiness.get(tid)
        if tr is None or tr.median_ready_utc is None:
            return (False, 999)
        max_delay = max(max_delay, _delay_from_ready(tr.median_ready_utc, booking.scheduled_start_utc))

    return (True, max_delay)


def _candidate_options_for_booking(
    booking: UpcomingBookingSpec,
    tables: Sequence[TableSpec],
    combinations: Sequence[CombinationSpec],
) -> list[tuple[tuple[UUID, ...], tuple[str, ...], int, UUID | None, frozenset[str], str]]:
    """Return (table_ids, labels, seats, combination_id, verified_features, section_code)."""
    options: list[tuple[tuple[UUID, ...], tuple[str, ...], int, UUID | None, frozenset[str], str]] = []
    tbl_by_id = {t.physical_table_id: t for t in tables}
    req = booking.required_features

    for t in tables:
        if not t.active or t.seats < booking.party_size:
            continue
        if not req.issubset(t.verified_features):
            continue
        options.append(
            ((t.physical_table_id,), (t.label,), t.seats, None, t.verified_features, t.section_code)
        )

    for combo in combinations:
        if not combo.approved or combo.effective_seats < booking.party_size:
            continue
        if not req.issubset(combo.verified_features):
            continue
        if not all(tid in tbl_by_id and tbl_by_id[tid].active for tid in combo.member_table_ids):
            continue
        labels = tuple(tbl_by_id[tid].label for tid in combo.member_table_ids)
        sec = tbl_by_id[combo.member_table_ids[0]].section_code if combo.member_table_ids else ""
        options.append(
            (combo.member_table_ids, labels, combo.effective_seats, combo.combination_id, combo.verified_features, sec)
        )

    return options


def _rank_key(
    *,
    delayed_count: int,
    max_delay: int,
    total_delay: int,
    moved_count: int,
    step_free_penalty: int,
    wasted_seats: int,
    section_load: int,
    stable_label: str,
) -> tuple[int, int, int, int, int, int, int, str]:
    """Lexicographic ranking per R8.2 specification."""
    return (
        delayed_count,
        max_delay,
        total_delay,
        moved_count,
        step_free_penalty,
        wasted_seats,
        section_load,
        stable_label,
    )


def solve_reassignments(
    snapshot: OutletSnapshot,
    bookings: Sequence[UpcomingBookingSpec],
    assessments: Sequence[BookingRiskAssessment],
    table_readiness: dict[UUID, TableReadiness],
    *,
    budget_ms: float = 25.0,
) -> list[ReassignmentProposal]:
    """Compute bounded reassignment proposals for AT_RISK, CRITICAL, and BLOCKED bookings."""
    deadline = time.perf_counter() + (budget_ms / 1000.0)
    tbl_by_id: dict[UUID, TableSpec] = {t.physical_table_id: t for t in snapshot.tables}
    booking_by_id: dict[UUID, UpcomingBookingSpec] = {b.booking_id: b for b in bookings}

    claims_by_table: dict[UUID, list[ActiveClaimSpec]] = {}
    for c in snapshot.claims:
        claims_by_table.setdefault(c.table_id, []).append(c)
    closures_by_table: dict[UUID, list[ClosureSpec]] = {}
    for cl in snapshot.closures:
        closures_by_table.setdefault(cl.table_id, []).append(cl)

    # Track tables already claimed by an earlier proposal in this batch so two simultaneous
    # at-risk bookings are not recommended the exact same destination table for overlapping times.
    reserved_intervals: dict[UUID, list[TimeInterval]] = {}

    def _overlaps_reserved(table_ids: Sequence[UUID], interval: TimeInterval) -> bool:
        for tid in table_ids:
            for iv in reserved_intervals.get(tid, ()):
                if iv.overlaps(interval):
                    return True
        return False

    # Pre-sort bookings needing recovery
    at_risk_assessments = [
        a
        for a in assessments
        if a.risk_level in {"BLOCKED", "CRITICAL", "AT_RISK"}
        and a.booking_id in booking_by_id
    ]
    # All upcoming movable CONFIRMED/CHECKED_IN bookings for pairwise swap
    swappable_bookings = [
        b
        for b in bookings
        if b.status in {"CONFIRMED", "CHECKED_IN"} and b.assigned_table_ids
    ]

    proposals: list[ReassignmentProposal] = []

    for assess in at_risk_assessments:
        b = booking_by_id[assess.booking_id]
        current_set = set(b.assigned_table_ids)
        delay_before = assess.expected_delay_minutes if assess.risk_level != "BLOCKED" else 999
        b_interval = TimeInterval(b.scheduled_start_utc, b.scheduled_end_utc)
        excl_b = frozenset({b.active_allocation_id}) if b.active_allocation_id else frozenset()

        best_key: tuple[int, int, int, int, int, int, int, str] | None = None
        best_proposal: ReassignmentProposal | None = None

        # Strategy 1: Single direct move (host+ permitted)
        options = _candidate_options_for_booking(b, snapshot.tables, snapshot.combinations)
        for to_ids, to_labels, seats, combo_id, vfeats, sec_code in options:
            if set(to_ids) == current_set:
                continue
            if _overlaps_reserved(to_ids, b_interval):
                continue
            ok, new_delay = _slot_is_free_and_safe(
                table_ids=to_ids,
                booking=b,
                table_readiness=table_readiness,
                claims_by_table=claims_by_table,
                closures_by_table=closures_by_table,
                tbl_by_id=tbl_by_id,
                excluded_allocation_ids=excl_b,
            )
            if not ok:
                continue
            if new_delay >= delay_before:
                continue
            # Preserve scarce step_free tables for parties needing step_free
            step_free_penalty = (
                1 if ("step_free" in vfeats and "step_free" not in b.required_features) else 0
            )
            wasted = max(0, seats - b.party_size)
            sec_load = snapshot.section_load.get(sec_code, 0)
            key = _rank_key(
                delayed_count=1 if new_delay > 0 else 0,
                max_delay=new_delay,
                total_delay=new_delay,
                moved_count=1,
                step_free_penalty=step_free_penalty,
                wasted_seats=wasted,
                section_load=sec_load,
                stable_label="+".join(to_labels),
            )
            if best_key is None or key < best_key:
                best_key = key
                reduction = (delay_before - new_delay) if delay_before < 999 else 0
                to_str = " + ".join(to_labels)
                from_str = " + ".join(b.assigned_labels)
                expl = (
                    f"Move {b.reference_code} ({b.party_size}p) from {from_str} to {to_str}"
                    + (
                        " to clear closure conflict."
                        if assess.risk_level == "BLOCKED"
                        else f" (cuts expected delay from {delay_before}m to {new_delay}m)."
                    )
                )
                best_proposal = ReassignmentProposal(
                    trigger_booking_id=b.booking_id,
                    strategy="DIRECT_MOVE",
                    feasible=True,
                    moves=(
                        ProposedMove(
                            booking_id=b.booking_id,
                            reference_code=b.reference_code,
                            guest_display_name=b.guest_display_name,
                            party_size=b.party_size,
                            from_table_ids=b.assigned_table_ids,
                            from_labels=b.assigned_labels,
                            to_table_ids=to_ids,
                            to_labels=to_labels,
                            combination_id=combo_id,
                        ),
                    ),
                    booking_versions={b.booking_id: b.version},
                    delay_before_minutes=0 if delay_before >= 999 else delay_before,
                    delay_after_minutes=new_delay,
                    estimated_delay_reduction_minutes=reduction,
                    risk_level=assess.risk_level,
                    evidence_mode=assess.evidence_mode,
                    required_role="host",
                    explanation=expl,
                    score=key[:7],
                )

        # Strategy 2: Pairwise 2-booking swap (manager+ required), bounded by wall-clock budget
        if (
            (best_proposal is None or best_proposal.delay_after_minutes > 0)
            and time.perf_counter() < deadline
        ):
            for other in swappable_bookings:
                if time.perf_counter() >= deadline:
                    break
                if other.booking_id == b.booking_id:
                    continue
                if set(other.assigned_table_ids) == current_set:
                    continue
                # Avoid swapping with a booking that is already checked in and being seated elsewhere
                if other.status == "CHECKED_IN" and other.scheduled_start_utc <= snapshot.as_of_utc:
                    continue
                # Check compatibility for b -> other's tables and other -> b's tables
                b_dest = other.assigned_table_ids
                o_dest = b.assigned_table_ids
                b_dest_tables = [tbl_by_id[t] for t in b_dest if t in tbl_by_id]
                o_dest_tables = [tbl_by_id[t] for t in o_dest if t in tbl_by_id]
                if len(b_dest_tables) != len(b_dest) or len(o_dest_tables) != len(o_dest):
                    continue
                # Capacity & verified feature checks (single table or approved combination)
                b_seats = (
                    b_dest_tables[0].seats
                    if len(b_dest_tables) == 1
                    else sum(t.seats for t in b_dest_tables)
                )
                o_seats = (
                    o_dest_tables[0].seats
                    if len(o_dest_tables) == 1
                    else sum(t.seats for t in o_dest_tables)
                )
                b_feats = (
                    frozenset.intersection(*(t.verified_features for t in b_dest_tables))
                    if b_dest_tables
                    else frozenset()
                )
                o_feats = (
                    frozenset.intersection(*(t.verified_features for t in o_dest_tables))
                    if o_dest_tables
                    else frozenset()
                )
                if b_seats < b.party_size or not b.required_features.issubset(b_feats):
                    continue
                if o_seats < other.party_size or not other.required_features.issubset(o_feats):
                    continue
                o_interval = TimeInterval(other.scheduled_start_utc, other.scheduled_end_utc)
                if _overlaps_reserved(b_dest, b_interval) or _overlaps_reserved(o_dest, o_interval):
                    continue

                excl_both = frozenset(
                    aid
                    for aid in (b.active_allocation_id, other.active_allocation_id)
                    if aid is not None
                )
                ok_b, new_b_delay = _slot_is_free_and_safe(
                    table_ids=b_dest,
                    booking=b,
                    table_readiness=table_readiness,
                    claims_by_table=claims_by_table,
                    closures_by_table=closures_by_table,
                    tbl_by_id=tbl_by_id,
                    excluded_allocation_ids=excl_both,
                )
                if not ok_b:
                    continue
                ok_o, new_o_delay = _slot_is_free_and_safe(
                    table_ids=o_dest,
                    booking=other,
                    table_readiness=table_readiness,
                    claims_by_table=claims_by_table,
                    closures_by_table=closures_by_table,
                    tbl_by_id=tbl_by_id,
                    excluded_allocation_ids=excl_both,
                )
                if not ok_o:
                    continue
                # Never worsen the swapped partner beyond the improvement achieved
                _, old_o_delay = _slot_is_free_and_safe(
                    table_ids=other.assigned_table_ids,
                    booking=other,
                    table_readiness=table_readiness,
                    claims_by_table=claims_by_table,
                    closures_by_table=closures_by_table,
                    tbl_by_id=tbl_by_id,
                    excluded_allocation_ids=excl_both,
                )
                if old_o_delay < 999 and new_o_delay > old_o_delay:
                    continue
                if new_b_delay >= delay_before:
                    continue

                step_pen = (
                    (1 if ("step_free" in b_feats and "step_free" not in b.required_features) else 0)
                    + (1 if ("step_free" in o_feats and "step_free" not in other.required_features) else 0)
                )
                wasted = max(0, b_seats - b.party_size) + max(0, o_seats - other.party_size)
                key = _rank_key(
                    delayed_count=(1 if new_b_delay > 0 else 0) + (1 if new_o_delay > 0 else 0),
                    max_delay=max(new_b_delay, new_o_delay),
                    total_delay=new_b_delay + new_o_delay,
                    moved_count=2,
                    step_free_penalty=step_pen,
                    wasted_seats=wasted,
                    section_load=0,
                    stable_label=f"{'+'.join(other.assigned_labels)}<->{'+'.join(b.assigned_labels)}",
                )
                if best_key is None or key < best_key:
                    best_key = key
                    reduction = (delay_before - new_b_delay) if delay_before < 999 else 0
                    b_from_s = " + ".join(b.assigned_labels)
                    o_from_s = " + ".join(other.assigned_labels)
                    expl = (
                        f"Atomic swap: move {b.reference_code} ({b.party_size}p) {b_from_s} → {o_from_s} "
                        f"and {other.reference_code} ({other.party_size}p) {o_from_s} → {b_from_s} "
                        f"(reduces delay for {b.reference_code} from "
                        f"{'closed' if delay_before >= 999 else f'{delay_before}m'} to {new_b_delay}m "
                        f"without delaying {other.reference_code})."
                    )
                    best_proposal = ReassignmentProposal(
                        trigger_booking_id=b.booking_id,
                        strategy="PAIRWISE_SWAP",
                        feasible=True,
                        moves=(
                            ProposedMove(
                                booking_id=b.booking_id,
                                reference_code=b.reference_code,
                                guest_display_name=b.guest_display_name,
                                party_size=b.party_size,
                                from_table_ids=b.assigned_table_ids,
                                from_labels=b.assigned_labels,
                                to_table_ids=b_dest,
                                to_labels=other.assigned_labels,
                                combination_id=other.combination_id,
                            ),
                            ProposedMove(
                                booking_id=other.booking_id,
                                reference_code=other.reference_code,
                                guest_display_name=other.guest_display_name,
                                party_size=other.party_size,
                                from_table_ids=other.assigned_table_ids,
                                from_labels=other.assigned_labels,
                                to_table_ids=o_dest,
                                to_labels=b.assigned_labels,
                                combination_id=b.combination_id,
                            ),
                        ),
                        booking_versions={b.booking_id: b.version, other.booking_id: other.version},
                        delay_before_minutes=0 if delay_before >= 999 else delay_before,
                        delay_after_minutes=new_b_delay,
                        estimated_delay_reduction_minutes=reduction,
                        risk_level=assess.risk_level,
                        evidence_mode=assess.evidence_mode,
                        required_role="manager",
                        explanation=expl,
                        score=key[:7],
                    )

        if best_proposal is not None:
            proposals.append(best_proposal)
            for mv in best_proposal.moves:
                mb = booking_by_id.get(mv.booking_id)
                if mb is not None:
                    miv = TimeInterval(mb.scheduled_start_utc, mb.scheduled_end_utc)
                    for tid in mv.to_table_ids:
                        reserved_intervals.setdefault(tid, []).append(miv)
        else:
            # Strategy 3: Honest INTERVENTION_REQUIRED
            guidance = (
                f"No safe alternative table or swap available for {b.reference_code}. "
                + (
                    "Contact guest immediately to reschedule or hold on priority waitlist."
                    if assess.risk_level == "BLOCKED"
                    else f"Advise guest of ~{assess.expected_delay_minutes}m projected delay "
                    f"(conservative +{assess.worst_case_delay_minutes}m) or expedite reset."
                )
            )
            proposals.append(
                ReassignmentProposal(
                    trigger_booking_id=b.booking_id,
                    strategy="INTERVENTION_REQUIRED",
                    feasible=False,
                    moves=(),
                    booking_versions={b.booking_id: b.version},
                    delay_before_minutes=assess.expected_delay_minutes,
                    delay_after_minutes=assess.expected_delay_minutes,
                    estimated_delay_reduction_minutes=0,
                    risk_level=assess.risk_level,
                    evidence_mode=assess.evidence_mode,
                    required_role="manager",
                    explanation=assess.explanation,
                    guidance=guidance,
                )
            )

    return proposals
