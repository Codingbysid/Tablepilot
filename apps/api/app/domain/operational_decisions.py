from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.domain.planner import (
    LiveSessionSpec,
    OutletSnapshot,
    PlannerResult,
    build_planning_window,
    evaluate_candidates,
)
from app.domain.wait_estimator import WaitEstimate, estimate_wait_for_party

DECISION_TTL = timedelta(seconds=45)


class _DecisionCache:
    """Per-snapshot memoization for planner and wait estimates. Never shared across requests."""

    def __init__(self, snapshot: OutletSnapshot, now: datetime) -> None:
        self.snapshot = snapshot
        self.now = now
        self.window = build_planning_window(now, snapshot.policy)
        self._plans: dict[tuple[object, ...], PlannerResult] = {}
        self._estimates: dict[tuple[object, ...], WaitEstimate] = {}

    def plan(
        self,
        *,
        party_size: int,
        required_features: tuple[str, ...],
        optional_preferences: tuple[str, ...],
        occupied: tuple[UUID, ...] = (),
    ) -> PlannerResult:
        key = (party_size, required_features, optional_preferences, occupied)
        cached = self._plans.get(key)
        if cached is not None:
            return cached
        snap = occupy_tables_for_lookahead(self.snapshot, occupied) if occupied else self.snapshot
        result = evaluate_candidates(
            snap,
            party_size=party_size,
            window=self.window,
            required_features=required_features,
            optional_preferences=optional_preferences,
            immediate=True,
            check_service_hours=True,
        )
        self._plans[key] = result
        return result

    def estimate(
        self,
        *,
        party_size: int,
        required_features: tuple[str, ...],
        optional_preferences: tuple[str, ...],
        prior: list[tuple[int, tuple[str, ...], tuple[str, ...]]],
    ) -> WaitEstimate:
        key = (party_size, required_features, optional_preferences, tuple(prior))
        cached = self._estimates.get(key)
        if cached is not None:
            return cached
        result = estimate_wait_for_party(
            self.snapshot,
            party_size=party_size,
            required_features=required_features,
            optional_preferences=optional_preferences,
            prior_parties=prior,
        )
        self._estimates[key] = result
        return result

PRIORITY_CLASS_RANK = {
    "CHECKED_IN_RESERVATION": 0,
    "RESERVATION_IN_WINDOW": 1,
    "DELAYED_RESERVATION": 2,
    "ACKNOWLEDGED_OFFER": 3,
    "MANAGER_PRIORITY_OVERRIDE": 4,
    "WAITING_WALKIN": 5,
    "LATE_ARRIVAL": 6,
    "NO_SHOW_CANDIDATE": 7,
    "MANAGER_REVIEW": 8,
}


@dataclass(frozen=True)
class OperationalParty:
    party_id: UUID | None
    kind: str
    party_size: int
    required_features: tuple[str, ...]
    optional_preferences: tuple[str, ...]
    state: str
    joined_at: datetime | None = None
    created_at: datetime | None = None
    skip_count: int = 0
    skip_reasons: tuple[Any, ...] = ()
    quoted_low_minutes: int | None = None
    quoted_high_minutes: int | None = None
    quoted_at: datetime | None = None
    offer_status: str | None = None
    offer_table_ids: tuple[UUID, ...] = ()
    offer_table_labels: tuple[str, ...] = ()
    checked_in: bool = False
    scheduled_start_utc: datetime | None = None
    guest_label: str = ""
    priority_override_at: datetime | None = None
    priority_override_reason: str | None = None


@dataclass(frozen=True)
class SeatingOption:
    table_ids: tuple[UUID, ...]
    labels: tuple[str, ...]
    seats: int
    explanation: str
    rank: int
    combination: bool = False


@dataclass(frozen=True)
class OperationalDecision:
    party_id: str | None
    outlet_id: str
    revision: int
    computed_at: datetime
    valid_until: datetime
    status: str
    eligible_now: bool
    wait_low_minutes: int | None
    wait_high_minutes: int | None
    recommended_table_ids: tuple[str, ...]
    recommended_table_labels: tuple[str, ...]
    recommendations: tuple[SeatingOption, ...]
    alternatives: tuple[SeatingOption, ...]
    rejected: tuple[dict[str, str], ...]
    confidence: str
    reason_codes: tuple[str, ...]
    plain_language_summary: str
    next_review_at: datetime
    quoted_wait: dict[str, Any]
    queue_rank: int | None
    eligible_table_count: int
    estimated_next_opportunity: str | None
    priority_class: str
    priority_explanation: str
    skip_count: int
    skip_reason: str | None
    recommended_action: str
    override_available: bool
    action: str
    estimate_status: str
    explanation: str
    candidate_table_ids: tuple[UUID, ...]
    candidate_labels: tuple[str, ...]


def natural_table_key(label: str) -> tuple[str, int, str]:
    match = re.match(r"^([A-Za-z]+)(\d+)$", label.strip())
    if match:
        return match.group(1).upper(), int(match.group(2)), label
    return label, 0, label


def classify_priority(party: OperationalParty, *, now: datetime, late_grace_minutes: int) -> str:
    if party.state == "REVIEW":
        return "MANAGER_REVIEW"
    if party.kind == "BOOKING":
        if party.checked_in:
            return "CHECKED_IN_RESERVATION"
        if party.scheduled_start_utc is None:
            return "RESERVATION_IN_WINDOW"
        late_min = (now - party.scheduled_start_utc).total_seconds() / 60.0
        if late_min > late_grace_minutes:
            return "NO_SHOW_CANDIDATE"
        if late_min > 0:
            return "LATE_ARRIVAL"
        return "RESERVATION_IN_WINDOW"
    if party.offer_status == "ACKNOWLEDGED" or party.state == "OFFERED":
        return "ACKNOWLEDGED_OFFER"
    if party.state == "REVIEW":
        return "MANAGER_REVIEW"
    if party.state == "WAITING" and party.priority_override_at is not None:
        return "MANAGER_PRIORITY_OVERRIDE"
    return "WAITING_WALKIN"


def party_is_earlier(party: OperationalParty, target: OperationalParty) -> bool:
    if party.state == "WAITING" and target.state == "WAITING":
        p_ovr = party.priority_override_at
        t_ovr = target.priority_override_at
        if p_ovr is not None and t_ovr is None:
            return True
        if p_ovr is None and t_ovr is not None:
            return False
        if p_ovr is not None and t_ovr is not None and p_ovr != t_ovr:
            return p_ovr < t_ovr
    if party.joined_at is not None and target.joined_at is not None and party.joined_at != target.joined_at:
        return party.joined_at < target.joined_at
    if party.created_at is not None and target.created_at is not None and party.created_at != target.created_at:
        return party.created_at < target.created_at
    return str(party.party_id or "") < str(target.party_id or "")


def _prior_walkins(
    parties: list[OperationalParty],
    target: OperationalParty,
    *,
    now: datetime,
) -> list[tuple[int, tuple[str, ...], tuple[str, ...]]]:
    prior: list[tuple[int, tuple[str, ...], tuple[str, ...]]] = []
    for party in parties:
        if party.kind != "QUEUE" or party.state != "WAITING":
            continue
        if party.joined_at is not None and party.joined_at > now:
            continue
        if target.party_id is not None and party.party_id == target.party_id:
            continue
        if target.joined_at is not None and party.joined_at is not None:
            if not party_is_earlier(party, target):
                continue
        elif target.party_id is None:
            # New walk-in previews join at the back of the current waiting queue.
            pass
        prior.append((party.party_size, party.required_features, party.optional_preferences))
    return prior


def _status_from_estimate(est: WaitEstimate, party: OperationalParty) -> str:
    if party.state == "OFFERED":
        return "OFFERED"
    if party.state == "REVIEW" or est.action == "NEEDS_STAFF_REVIEW":
        return "NEEDS_REVIEW"
    if est.action == "SEAT_NOW":
        return "READY_NOW"
    if est.action == "HOST_CHECKING":
        return "HOST_CHECKING"
    return "WAIT"


def _map_action(status: str, est: WaitEstimate) -> str:
    if status == "READY_NOW":
        return "SEAT_NOW"
    if status == "NEEDS_REVIEW":
        return "NEEDS_STAFF_REVIEW"
    if status == "HOST_CHECKING":
        return "HOST_CHECKING"
    if status == "OFFERED":
        return "WAIT"
    return est.action


def _confidence(est: WaitEstimate) -> str:
    if est.action == "SEAT_NOW":
        return "HIGH"
    if est.range_low_minutes is not None and est.range_high_minutes is not None:
        spread = est.range_high_minutes - est.range_low_minutes
        return "HIGH" if spread <= 10 else "MEDIUM"
    return "LOW"


def _option_explanation(labels: tuple[str, ...], seats: int, party_size: int, *, now_label: str) -> str:
    joined = " + ".join(labels)
    unused = max(0, seats - party_size)
    fit = f"Party of {party_size} fits {seats} seats"
    extra = f" Preserves {unused} unused seats for larger parties." if unused >= 2 else ""
    return f"{joined}: {fit}. Available {now_label}.{extra}"


def compute_party_decision(
    snapshot: OutletSnapshot,
    party: OperationalParty,
    *,
    queue_parties: list[OperationalParty] | None = None,
    now: datetime | None = None,
    queue_rank: int | None = None,
    cache: _DecisionCache | None = None,
) -> OperationalDecision:
    now_utc = (now or snapshot.as_of_utc).astimezone(UTC)
    cache = cache or _DecisionCache(snapshot, now_utc)
    parties = queue_parties or []
    prior = _prior_walkins(parties, party, now=now_utc) if party.kind != "BOOKING" else []
    est = cache.estimate(
        party_size=party.party_size,
        required_features=party.required_features,
        optional_preferences=party.optional_preferences,
        prior=prior,
    )
    plan = cache.plan(
        party_size=party.party_size,
        required_features=party.required_features,
        optional_preferences=party.optional_preferences,
    )
    status = _status_from_estimate(est, party)
    # A physically free table is not enough when an earlier compatible party still needs it.
    if status == "READY_NOW" and est.range_low_minutes not in {0, None}:
        status = "WAIT"
    if status == "READY_NOW" and prior and est.action != "SEAT_NOW":
        status = "WAIT"

    earlier_waiting = [
        p
        for p in parties
        if p.kind == "QUEUE"
        and p.state == "WAITING"
        and p.party_id != party.party_id
        and party_is_earlier(p, party)
    ]
    safe_feasible = []
    for cand in plan.feasible:
        if any(
            assignment_starves_earlier_party(
                snapshot, earlier, cand.table_ids, now=now_utc, cache=cache
            )
            for earlier in earlier_waiting
        ):
            continue
        safe_feasible.append(cand)
    if status == "READY_NOW" and plan.feasible and not safe_feasible:
        status = "WAIT"

    options: list[SeatingOption] = []
    ranked = safe_feasible or list(plan.feasible)
    for idx, cand in enumerate(ranked[:4]):
        options.append(
            SeatingOption(
                table_ids=cand.table_ids,
                labels=cand.labels,
                seats=cand.effective_seats,
                explanation=_option_explanation(
                    cand.labels, cand.effective_seats, party.party_size, now_label="now"
                ),
                rank=idx + 1,
                combination=cand.is_combination,
            )
        )
    recommended = options[:1]
    alternatives = tuple(options[1:4])
    rejected = tuple(
        {"label": r.label, "reason_code": r.reason_code, "explanation": r.reason_code.replace("_", " ").title()}
        for r in plan.rejections[:12]
    )
    rec_ids = tuple(
        str(t)
        for t in (
            (recommended[0].table_ids if recommended and status == "READY_NOW" else ())
            or est.candidate_table_ids
            or (recommended[0].table_ids if recommended else ())
        )
    )
    rec_labels = tuple(
        (recommended[0].labels if recommended and status == "READY_NOW" else ())
        or est.candidate_labels
        or (recommended[0].labels if recommended else ())
    )
    if status != "READY_NOW":
        # Keep projected labels for wait explanations, but they are not immediately seatable.
        pass

    priority_class = classify_priority(
        party, now=now_utc, late_grace_minutes=snapshot.policy.late_grace_minutes
    )
    rec_join = ", ".join(rec_labels) if rec_labels else "compatible table"
    offer_join = ", ".join(party.offer_table_labels) if party.offer_table_labels else "the offered table"
    explanation = est.explanation
    if status == "READY_NOW":
        explanation = f"Ready now: {rec_join} is compatible and clear of upcoming commitments."
        summary = (
            f"Current status: Ready now. Recommended table: {rec_join}. {explanation}"
        )
        recommended_action = "SEAT_OR_OFFER"
    elif status == "WAIT" and est.action == "SEAT_NOW":
        explanation = (
            "A compatible table is physically free, but seating this party now "
            "would remove the last feasible opportunity for an earlier waiting party."
        )
        summary = f"Current status: Wait. {explanation}"
        recommended_action = "KEEP_WAITING"
    elif status == "WAIT" and est.range_low_minutes is not None and est.range_high_minutes is not None:
        explanation = est.explanation
        summary = (
            f"Current status: Wait {est.range_low_minutes}–{est.range_high_minutes} min. {est.explanation}"
        )
        recommended_action = "KEEP_WAITING"
    elif status == "OFFERED":
        explanation = (
            f"Offer active on {offer_join}. Wait for acknowledgement, seating, withdrawal, or expiry."
        )
        summary = f"Current status: Offered. {explanation}"
        recommended_action = "FOLLOW_OFFER"
        rec_labels = party.offer_table_labels or rec_labels
        rec_ids = tuple(str(tid) for tid in party.offer_table_ids) or rec_ids
    elif status == "NEEDS_REVIEW":
        explanation = est.explanation or "Host review required before seating."
        summary = explanation
        recommended_action = "HOST_REVIEW"
    else:
        explanation = est.explanation or "Host checking current availability."
        summary = explanation
        recommended_action = "HOST_REVIEW"

    quoted = {
        "low_minutes": party.quoted_low_minutes,
        "high_minutes": party.quoted_high_minutes,
        "quoted_at": party.quoted_at.astimezone(UTC).isoformat() if party.quoted_at else None,
    }
    skip_reason = None
    if party.skip_reasons:
        last = party.skip_reasons[-1]
        skip_reason = str(last.get("reason") if isinstance(last, dict) else last)

    valid_until = now_utc + DECISION_TTL
    return OperationalDecision(
        party_id=str(party.party_id) if party.party_id else None,
        outlet_id=str(snapshot.outlet_id),
        revision=snapshot.revision,
        computed_at=now_utc,
        valid_until=valid_until,
        status=status,
        eligible_now=status == "READY_NOW",
        wait_low_minutes=(
            0
            if status == "READY_NOW"
            else (None if est.range_low_minutes in {0, None} and status != "READY_NOW" else est.range_low_minutes)
        ),
        wait_high_minutes=(
            0
            if status == "READY_NOW"
            else (None if est.range_high_minutes in {0, None} and status != "READY_NOW" else est.range_high_minutes)
        ),
        recommended_table_ids=rec_ids if status in {"READY_NOW", "OFFERED"} else (),
        recommended_table_labels=rec_labels if status in {"READY_NOW", "OFFERED"} else (),
        recommendations=tuple(recommended) if status == "READY_NOW" else (),
        alternatives=alternatives if status == "READY_NOW" else tuple(options[:3]),
        rejected=rejected,
        confidence=_confidence(est),
        reason_codes=est.reason_codes,
        plain_language_summary=summary,
        next_review_at=est.next_review_at_utc,
        quoted_wait=quoted,
        queue_rank=queue_rank,
        eligible_table_count=len(plan.feasible),
        estimated_next_opportunity=", ".join(est.candidate_labels) if est.candidate_labels else None,
        priority_class=priority_class,
        priority_explanation=_priority_explanation(party, priority_class, queue_rank, prior),
        skip_count=party.skip_count,
        skip_reason=skip_reason,
        recommended_action=recommended_action,
        override_available=True,
        action=_map_action(status, est),
        estimate_status="ESTIMATED" if est.estimate_status == "ESTIMATED" else est.estimate_status,
        explanation=explanation,
        candidate_table_ids=est.candidate_table_ids,
        candidate_labels=est.candidate_labels,
    )


def _priority_explanation(
    party: OperationalParty,
    priority_class: str,
    queue_rank: int | None,
    prior: list[tuple[int, tuple[str, ...], tuple[str, ...]]],
) -> str:
    rank_txt = f"Queue rank {queue_rank}. " if queue_rank is not None else ""
    if priority_class == "CHECKED_IN_RESERVATION":
        return f"{rank_txt}Checked-in reservation is protected ahead of later walk-ins."
    if priority_class == "ACKNOWLEDGED_OFFER":
        return f"{rank_txt}Active offer already holds compatible inventory."
    if priority_class == "MANAGER_PRIORITY_OVERRIDE":
        reason_suffix = f" ({party.priority_override_reason})" if party.priority_override_reason else ""
        return f"{rank_txt}Manager priority override applied{reason_suffix}. Hard constraints preserved."
    if prior:
        return (
            f"{rank_txt}Compatible FIFO: {len(prior)} earlier waiting "
            f"{'party' if len(prior) == 1 else 'parties'} keep priority for tables they can use."
        )
    return f"{rank_txt}No earlier compatible waiting party needs the next feasible table."


def compute_queue_decisions(
    snapshot: OutletSnapshot,
    parties: list[OperationalParty],
    *,
    now: datetime | None = None,
) -> dict[str, OperationalDecision]:
    now_utc = (now or snapshot.as_of_utc).astimezone(UTC)
    cache = _DecisionCache(snapshot, now_utc)
    ordered = sorted(
        parties,
        key=lambda p: (
            PRIORITY_CLASS_RANK.get(
                classify_priority(p, now=now_utc, late_grace_minutes=snapshot.policy.late_grace_minutes),
                9,
            ),
            p.priority_override_at or p.joined_at or now_utc,
            p.joined_at or now_utc,
            p.created_at or p.joined_at or now_utc,
            str(p.party_id or ""),
        ),
    )
    decisions: dict[str, OperationalDecision] = {}
    waiting_rank = 0
    for party in ordered:
        if party.party_id is None:
            continue
        rank = None
        if party.kind == "QUEUE" and party.state in {"WAITING", "OFFERED", "REVIEW"}:
            waiting_rank += 1
            rank = waiting_rank
        decisions[str(party.party_id)] = compute_party_decision(
            snapshot, party, queue_parties=parties, now=now_utc, queue_rank=rank, cache=cache
        )
    return decisions


def decision_to_dict(decision: OperationalDecision) -> dict[str, Any]:
    return {
        "party_id": decision.party_id,
        "outlet_id": decision.outlet_id,
        "revision": decision.revision,
        "computed_at": decision.computed_at.isoformat(),
        "valid_until": decision.valid_until.isoformat(),
        "status": decision.status,
        "eligible_now": decision.eligible_now,
        "wait_low_minutes": decision.wait_low_minutes,
        "wait_high_minutes": decision.wait_high_minutes,
        "recommended_table_ids": list(decision.recommended_table_ids),
        "recommended_table_labels": list(decision.recommended_table_labels),
        "recommendations": [
            {
                "table_ids": [str(t) for t in opt.table_ids],
                "labels": list(opt.labels),
                "seats": opt.seats,
                "explanation": opt.explanation,
                "rank": opt.rank,
                "combination": opt.combination,
            }
            for opt in decision.recommendations
        ],
        "alternatives": [
            {
                "table_ids": [str(t) for t in opt.table_ids],
                "labels": list(opt.labels),
                "seats": opt.seats,
                "explanation": opt.explanation,
                "rank": opt.rank,
                "combination": opt.combination,
            }
            for opt in decision.alternatives
        ],
        "rejected": list(decision.rejected),
        "confidence": decision.confidence,
        "reason_codes": list(decision.reason_codes),
        "plain_language_summary": decision.plain_language_summary,
        "next_review_at": decision.next_review_at.isoformat(),
        "quoted_wait": decision.quoted_wait,
        "queue_rank": decision.queue_rank,
        "eligible_table_count": decision.eligible_table_count,
        "estimated_next_opportunity": decision.estimated_next_opportunity,
        "priority_class": decision.priority_class,
        "priority_explanation": decision.priority_explanation,
        "skip_count": decision.skip_count,
        "skip_reason": decision.skip_reason,
        "recommended_action": decision.recommended_action,
        "override_available": decision.override_available,
        "action": decision.action,
        "estimate_status": decision.estimate_status,
        "explanation": decision.explanation,
    }


def overlay_queue_row(row: dict[str, Any], decision: OperationalDecision) -> dict[str, Any]:
    updated = dict(row)
    updated["wait_low_minutes"] = decision.wait_low_minutes
    updated["wait_high_minutes"] = decision.wait_high_minutes
    updated["estimate_status"] = (
        "READY_OFFERED" if row.get("state") == "OFFERED" else decision.estimate_status
    )
    updated["explanation"] = decision.explanation
    updated["reason_codes"] = list(decision.reason_codes)
    updated["decision"] = decision_to_dict(decision)
    updated["quoted_wait_low_minutes"] = decision.quoted_wait.get("low_minutes")
    updated["quoted_wait_high_minutes"] = decision.quoted_wait.get("high_minutes")
    updated["quoted_at"] = decision.quoted_wait.get("quoted_at")
    updated["queue_rank"] = decision.queue_rank
    updated["priority_class"] = decision.priority_class
    updated["priority_explanation"] = decision.priority_explanation
    updated["recommended_table_ids"] = list(decision.recommended_table_ids)
    updated["recommended_table_labels"] = list(decision.recommended_table_labels)
    updated["current_status"] = decision.status
    return updated


def _as_uuid_tuple(values: Any) -> tuple[UUID, ...]:
    out: list[UUID] = []
    for value in values or []:
        out.append(value if isinstance(value, UUID) else UUID(str(value)))
    return tuple(out)


def party_from_queue_row(row: dict[str, Any], snapshot: OutletSnapshot | None = None) -> OperationalParty:
    quoted_at = row.get("quoted_at") or row.get("joined_at")
    raw_offer = row.get("offer")
    offer: dict[str, Any] = raw_offer if isinstance(raw_offer, dict) else {}
    offer_ids = _as_uuid_tuple(row.get("offer_table_ids") or offer.get("table_ids") or [])
    labels = tuple(str(label) for label in (row.get("offer_table_labels") or offer.get("table_labels") or []))
    if snapshot is not None and offer_ids and not labels:
        id_to_label = {table.physical_table_id: table.label for table in snapshot.tables}
        labels = tuple(id_to_label[tid] for tid in offer_ids if tid in id_to_label)
    return OperationalParty(
        party_id=row["id"] if isinstance(row["id"], UUID) else UUID(str(row["id"])),
        kind="QUEUE",
        party_size=int(row["party_size"]),
        required_features=tuple(row.get("required_features") or []),
        optional_preferences=tuple(row.get("optional_preferences") or []),
        state=str(row["state"]),
        joined_at=row.get("joined_at"),
        created_at=row.get("created_at"),
        skip_count=int(row.get("skip_count") or 0),
        skip_reasons=tuple(row.get("skip_reasons") or []),
        quoted_low_minutes=row.get("quoted_wait_low_minutes", row.get("wait_low_minutes")),
        quoted_high_minutes=row.get("quoted_wait_high_minutes", row.get("wait_high_minutes")),
        quoted_at=quoted_at,
        offer_status=row.get("offer_status") or offer.get("status"),
        offer_table_ids=offer_ids,
        offer_table_labels=labels,
        guest_label=str(row.get("guest_display_name") or ""),
        priority_override_at=row.get("priority_override_at"),
        priority_override_reason=row.get("priority_override_reason"),
    )


def occupy_tables_for_lookahead(
    snapshot: OutletSnapshot,
    table_ids: Iterable[UUID],
) -> OutletSnapshot:
    """Hypothetical occupancy used only for bounded starvation checks."""
    extra = tuple(
        LiveSessionSpec(
            table_id=tid,
            meal_stage="ORDERING",
            expected_ready_low_utc=None,
            expected_ready_utc=None,
            expected_ready_high_utc=None,
            overrun_flagged=False,
            departed_at=None,
        )
        for tid in table_ids
    )
    return replace(snapshot, live_sessions=tuple(list(snapshot.live_sessions) + list(extra)))


def assignment_starves_earlier_party(
    snapshot: OutletSnapshot,
    earlier: OperationalParty,
    table_ids: Iterable[UUID],
    *,
    now: datetime,
    cache: _DecisionCache | None = None,
) -> bool:
    """True when seating the later party would leave the earlier party with no feasible table."""
    cache = cache or _DecisionCache(snapshot, now)
    before = cache.plan(
        party_size=earlier.party_size,
        required_features=earlier.required_features,
        optional_preferences=earlier.optional_preferences,
    )
    if not before.feasible:
        return False
    wanted = set(table_ids)
    if not any(wanted.intersection(cand.table_ids) for cand in before.feasible):
        return False
    occupied = tuple(sorted(wanted, key=str))
    after = cache.plan(
        party_size=earlier.party_size,
        required_features=earlier.required_features,
        optional_preferences=earlier.optional_preferences,
        occupied=occupied,
    )
    return not after.feasible


def earlier_party_can_use_tables(
    snapshot: OutletSnapshot,
    earlier: OperationalParty,
    table_ids: Iterable[UUID],
    *,
    now: datetime,
) -> bool:
    window = build_planning_window(now, snapshot.policy)
    plan = evaluate_candidates(
        snapshot,
        party_size=earlier.party_size,
        window=window,
        required_features=earlier.required_features,
        optional_preferences=earlier.optional_preferences,
        immediate=True,
        check_service_hours=True,
    )
    wanted = set(table_ids)
    return any(wanted.intersection(cand.table_ids) for cand in plan.feasible)
