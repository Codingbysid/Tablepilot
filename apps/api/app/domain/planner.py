from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class TimeInterval:
    start_utc: datetime
    end_utc: datetime

    def __post_init__(self) -> None:
        if self.end_utc <= self.start_utc:
            raise ValueError("TimeInterval must be half-open with end > start")

    def overlaps(self, other: TimeInterval) -> bool:
        return self.start_utc < other.end_utc and other.start_utc < self.end_utc


@dataclass(frozen=True)
class TableSpec:
    physical_table_id: UUID
    label: str
    section_code: str
    seats: int
    verified_features: frozenset[str]
    optional_attributes: frozenset[str]
    active: bool = True


@dataclass(frozen=True)
class CombinationSpec:
    combination_id: UUID
    label: str
    effective_seats: int
    member_table_ids: tuple[UUID, ...]
    verified_features: frozenset[str]
    optional_attributes: frozenset[str]
    approved: bool = True


@dataclass(frozen=True)
class ActiveClaimSpec:
    allocation_id: UUID
    table_id: UUID
    owner_type: str
    owner_id: UUID
    window: TimeInterval


@dataclass(frozen=True)
class ClosureSpec:
    table_id: UUID
    window: TimeInterval
    closure_type: str


@dataclass(frozen=True)
class LiveSessionSpec:
    table_id: UUID
    meal_stage: str
    expected_ready_low_utc: datetime | None
    expected_ready_utc: datetime | None
    expected_ready_high_utc: datetime | None
    overrun_flagged: bool
    departed_at: datetime | None


@dataclass(frozen=True)
class ServiceWindowSpec:
    service_date: date
    name: str
    opens_at_utc: datetime
    closes_at_utc: datetime
    is_closed: bool = False


@dataclass(frozen=True)
class PolicySpec:
    version: int
    dining_minutes: int = 75
    reset_minutes: int = 10
    hold_ttl_seconds: int = 180
    offer_ttl_seconds: int = 300
    slot_interval_minutes: int = 15
    early_checkin_minutes: int = 15
    late_grace_minutes: int = 10
    booking_window_days: int = 30
    max_online_party_size: int = 8
    verified_features: frozenset[str] = frozenset(
        {"step_free", "high_chair", "accessible_restroom"}
    )
    optional_preferences: frozenset[str] = frozenset(
        {"rooftop", "window", "indoor", "quiet"}
    )


@dataclass(frozen=True)
class OutletSnapshot:
    outlet_id: UUID
    outlet_code: str
    timezone: str
    revision: int
    as_of_utc: datetime
    policy: PolicySpec
    services: tuple[ServiceWindowSpec, ...]
    tables: tuple[TableSpec, ...]
    combinations: tuple[CombinationSpec, ...]
    claims: tuple[ActiveClaimSpec, ...]
    closures: tuple[ClosureSpec, ...]
    live_sessions: tuple[LiveSessionSpec, ...]
    section_load: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class CandidateSet:
    table_ids: tuple[UUID, ...]
    labels: tuple[str, ...]
    effective_seats: int
    section_codes: tuple[str, ...]
    is_combination: bool
    combination_id: UUID | None
    preference_misses: int
    relaxed_preferences: tuple[str, ...]
    unused_seats: int
    component_count: int
    projected_section_overload: int


@dataclass(frozen=True)
class RejectionDetail:
    label: str
    reason_code: str


@dataclass(frozen=True)
class PlannerResult:
    source_revision: int
    feasible: tuple[CandidateSet, ...]
    rejections: tuple[RejectionDetail, ...]
    unknown_requirements: tuple[str, ...]
    needs_staff_review: bool
    review_reason: str | None


def build_planning_window(start_utc: datetime, policy: PolicySpec) -> TimeInterval:
    start = start_utc.astimezone(UTC)
    end = start + timedelta(minutes=policy.dining_minutes + policy.reset_minutes)
    return TimeInterval(start_utc=start, end_utc=end)


def find_enclosing_service(
    snapshot: OutletSnapshot, window: TimeInterval
) -> ServiceWindowSpec | None:
    for svc in snapshot.services:
        if svc.is_closed:
            continue
        if svc.opens_at_utc <= window.start_utc and window.end_utc <= svc.closes_at_utc:
            return svc
    return None


def classify_requirements(
    required_features: list[str] | frozenset[str],
    policy: PolicySpec,
) -> tuple[frozenset[str], tuple[str, ...]]:
    known: set[str] = set()
    unknown: list[str] = []
    for raw in sorted({f.strip().lower() for f in required_features if f.strip()}):
        if raw in policy.verified_features:
            known.add(raw)
        else:
            unknown.append(raw)
    return frozenset(known), tuple(unknown)


def evaluate_candidates(
    snapshot: OutletSnapshot,
    *,
    party_size: int,
    window: TimeInterval,
    required_features: list[str] | frozenset[str] = (),
    optional_preferences: list[str] | frozenset[str] = (),
    immediate: bool = False,
    exclude_allocation_ids: frozenset[UUID] = frozenset(),
    check_service_hours: bool = True,
) -> PlannerResult:
    """Deterministic P0 planner. Pure function over an immutable snapshot."""
    policy = snapshot.policy
    if party_size <= 0:
        return PlannerResult(
            source_revision=snapshot.revision,
            feasible=(),
            rejections=(),
            unknown_requirements=(),
            needs_staff_review=True,
            review_reason="INVALID_PARTY_SIZE",
        )

    known_req, unknown_req = classify_requirements(required_features, policy)
    if unknown_req:
        return PlannerResult(
            source_revision=snapshot.revision,
            feasible=(),
            rejections=tuple(
                RejectionDetail(label=f, reason_code="UNKNOWN_REQUIREMENT_NEEDS_STAFF")
                for f in unknown_req
            ),
            unknown_requirements=unknown_req,
            needs_staff_review=True,
            review_reason="UNKNOWN_REQUIREMENT_NEEDS_STAFF",
        )

    prefs = frozenset(
        p.strip().lower()
        for p in optional_preferences
        if p.strip()
    )

    if check_service_hours and find_enclosing_service(snapshot, window) is None:
        return PlannerResult(
            source_revision=snapshot.revision,
            feasible=(),
            rejections=(RejectionDetail(label="SERVICE", reason_code="OUTSIDE_SERVICE_HOURS"),),
            unknown_requirements=(),
            needs_staff_review=False,
            review_reason="OUTSIDE_SERVICE_HOURS",
        )

    table_by_id = {t.physical_table_id: t for t in snapshot.tables if t.active}
    session_by_table = {s.table_id: s for s in snapshot.live_sessions}
    active_claims_by_table: dict[UUID, list[ActiveClaimSpec]] = {}
    for claim in snapshot.claims:
        if claim.allocation_id in exclude_allocation_ids:
            continue
        active_claims_by_table.setdefault(claim.table_id, []).append(claim)

    closures_by_table: dict[UUID, list[ClosureSpec]] = {}
    for closure in snapshot.closures:
        closures_by_table.setdefault(closure.table_id, []).append(closure)

    feasible: list[CandidateSet] = []
    rejections: list[RejectionDetail] = []

    def _check_component(table_id: UUID) -> str | None:
        t = table_by_id.get(table_id)
        if t is None:
            return "TABLE_INACTIVE"
        sess = session_by_table.get(table_id)
        if immediate and sess is not None:
            if sess.meal_stage == "CLEANING" or sess.departed_at is not None:
                return f"{t.label}_CLEANING"
            return f"{t.label}_OCCUPIED"
        if not immediate and sess is not None and sess.overrun_flagged:
            return f"{t.label}_OVERRUN"
        for closure in closures_by_table.get(table_id, []):
            if closure.window.overlaps(window):
                return f"{t.label}_CLOSED"
        for claim in active_claims_by_table.get(table_id, []):
            if claim.window.overlaps(window):
                return f"{t.label}_PROTECTED"
        return None

    # 1. Single tables (stable order by label/id)
    for t in sorted(table_by_id.values(), key=lambda x: (x.label, str(x.physical_table_id))):
        if t.seats < party_size:
            rejections.append(RejectionDetail(label=t.label, reason_code=f"{t.label}_TOO_SMALL"))
            continue
        if not known_req.issubset(t.verified_features):
            missing = ",".join(sorted(known_req - t.verified_features))
            rejections.append(
                RejectionDetail(label=t.label, reason_code=f"{t.label}_MISSING_{missing.upper()}")
            )
            continue
        err = _check_component(t.physical_table_id)
        if err is not None:
            rejections.append(RejectionDetail(label=t.label, reason_code=err))
            continue

        relaxed = tuple(sorted(prefs - t.optional_attributes))
        overload = snapshot.section_load.get(t.section_code, 0)
        feasible.append(
            CandidateSet(
                table_ids=(t.physical_table_id,),
                labels=(t.label,),
                effective_seats=t.seats,
                section_codes=(t.section_code,),
                is_combination=False,
                combination_id=None,
                preference_misses=len(relaxed),
                relaxed_preferences=relaxed,
                unused_seats=t.seats - party_size,
                component_count=1,
                projected_section_overload=overload,
            )
        )

    # 2. Manager-approved combinations
    for combo in sorted(
        (c for c in snapshot.combinations if c.approved),
        key=lambda c: (c.label, str(c.combination_id)),
    ):
        if combo.effective_seats < party_size:
            rejections.append(
                RejectionDetail(label=combo.label, reason_code=f"{combo.label}_TOO_SMALL")
            )
            continue
        if not known_req.issubset(combo.verified_features):
            rejections.append(
                RejectionDetail(
                    label=combo.label, reason_code=f"{combo.label}_MISSING_REQUIREMENT"
                )
            )
            continue
        comp_error: str | None = None
        for member_id in combo.member_table_ids:
            comp_error = _check_component(member_id)
            if comp_error is not None:
                break
        if comp_error is not None:
            rejections.append(RejectionDetail(label=combo.label, reason_code=comp_error))
            continue

        member_tables = [table_by_id[mid] for mid in combo.member_table_ids]
        sections = tuple(sorted({mt.section_code for mt in member_tables}))
        relaxed = tuple(sorted(prefs - combo.optional_attributes))
        overload = max((snapshot.section_load.get(sc, 0) for sc in sections), default=0)
        sorted_ids = tuple(sorted(combo.member_table_ids, key=str))
        sorted_labels = tuple(sorted(mt.label for mt in member_tables))
        feasible.append(
            CandidateSet(
                table_ids=sorted_ids,
                labels=sorted_labels,
                effective_seats=combo.effective_seats,
                section_codes=sections,
                is_combination=True,
                combination_id=combo.combination_id,
                preference_misses=len(relaxed),
                relaxed_preferences=relaxed,
                unused_seats=combo.effective_seats - party_size,
                component_count=len(sorted_ids),
                projected_section_overload=overload,
            )
        )

    feasible.sort(
        key=lambda c: (
            c.preference_misses,
            c.unused_seats,
            c.component_count,
            c.projected_section_overload,
            tuple(str(tid) for tid in c.table_ids),
        )
    )

    return PlannerResult(
        source_revision=snapshot.revision,
        feasible=tuple(feasible),
        rejections=tuple(rejections),
        unknown_requirements=(),
        needs_staff_review=False,
        review_reason=None,
    )


def list_candidate_slots(
    snapshot: OutletSnapshot,
    *,
    service_date: date,
    party_size: int,
    required_features: list[str] | frozenset[str] = (),
    optional_preferences: list[str] | frozenset[str] = (),
    exclude_allocation_ids: frozenset[UUID] = frozenset(),
) -> dict[str, object]:
    """Generate slot availability for a local service date without exposing table IDs."""
    policy = snapshot.policy
    tz = ZoneInfo(snapshot.timezone)

    known_req, unknown_req = classify_requirements(required_features, policy)
    if unknown_req:
        return {
            "service_date": service_date.isoformat(),
            "timezone": snapshot.timezone,
            "party_size": party_size,
            "unknown_requirements": list(unknown_req),
            "needs_staff_review": True,
            "review_reason": "UNKNOWN_REQUIREMENT_NEEDS_STAFF",
            "slots": [],
            "alternatives": [],
        }

    if party_size > policy.max_online_party_size:
        return {
            "service_date": service_date.isoformat(),
            "timezone": snapshot.timezone,
            "party_size": party_size,
            "unknown_requirements": [],
            "needs_staff_review": True,
            "review_reason": "OVERSIZED_PARTY_NEEDS_STAFF",
            "slots": [],
            "alternatives": [],
        }

    services_for_date = [
        s for s in snapshot.services if s.service_date == service_date and not s.is_closed
    ]
    if not services_for_date:
        return {
            "service_date": service_date.isoformat(),
            "timezone": snapshot.timezone,
            "party_size": party_size,
            "unknown_requirements": [],
            "needs_staff_review": False,
            "review_reason": "CLOSED_FOR_DATE",
            "slots": [],
            "alternatives": [],
        }

    step = timedelta(minutes=policy.slot_interval_minutes)
    slots: list[dict[str, object]] = []
    for svc in sorted(services_for_date, key=lambda s: s.opens_at_utc):
        cursor = svc.opens_at_utc
        while cursor + timedelta(minutes=policy.dining_minutes + policy.reset_minutes) <= svc.closes_at_utc:
            if cursor >= snapshot.as_of_utc:
                window = build_planning_window(cursor, policy)
                res = evaluate_candidates(
                    snapshot,
                    party_size=party_size,
                    window=window,
                    required_features=required_features,
                    optional_preferences=optional_preferences,
                    immediate=False,
                    exclude_allocation_ids=exclude_allocation_ids,
                )
                if res.feasible:
                    best = res.feasible[0]
                    local_dt = cursor.astimezone(tz)
                    slots.append(
                        {
                            "start_utc": cursor.astimezone(UTC).isoformat(),
                            "local_time": local_dt.strftime("%H:%M"),
                            "local_date": local_dt.date().isoformat(),
                            "available": True,
                            "relaxed_preferences": list(best.relaxed_preferences),
                            "guaranteed_features": sorted(known_req),
                            "disclosure": (
                                f"Preference relaxed: {', '.join(best.relaxed_preferences)}"
                                if best.relaxed_preferences
                                else None
                            ),
                        }
                    )
            cursor += step

    needs_review = False
    review_reason: str | None = None
    if not slots and known_req:
        # Check if any active table/combination has the required verified features at all
        has_any_verified = any(
            t.active and t.seats >= party_size and known_req.issubset(t.verified_features)
            for t in snapshot.tables
        ) or any(
            c.approved
            and c.effective_seats >= party_size
            and known_req.issubset(c.verified_features)
            for c in snapshot.combinations
        )
        if not has_any_verified:
            needs_review = True
            review_reason = "NO_VERIFIED_MATCH_CONTACT_STAFF"

    return {
        "service_date": service_date.isoformat(),
        "timezone": snapshot.timezone,
        "party_size": party_size,
        "unknown_requirements": [],
        "needs_staff_review": needs_review,
        "review_reason": review_reason,
        "slots": slots,
        "policy": {
            "dining_minutes": policy.dining_minutes,
            "reset_minutes": policy.reset_minutes,
            "hold_ttl_seconds": policy.hold_ttl_seconds,
            "late_grace_minutes": policy.late_grace_minutes,
            "early_checkin_minutes": policy.early_checkin_minutes,
        },
        "as_of_utc": snapshot.as_of_utc.astimezone(UTC).isoformat(),
    }
