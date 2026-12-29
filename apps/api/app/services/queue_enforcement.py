"""Authoritative Compatible-FIFO queue enforcement and authorised override checks (R7.6)."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.planner import OutletSnapshot, TimeInterval, evaluate_candidates
from app.services.tx import Actor, record_event

OVERRIDE_ALLOWED_ROLES = frozenset({"manager", "owner", "captain"})


async def enforce_queue_priority(
    session: AsyncSession,
    *,
    snapshot: OutletSnapshot,
    outlet_id: UUID,
    actor: Actor,
    now: datetime,
    revision: int,
    window: TimeInterval,
    chosen_table_ids: tuple[UUID, ...],
    chosen_labels: tuple[str, ...],
    target_queue_id: UUID | None,
    target_joined_at: datetime | None,
    payload: dict[str, Any],
    exclude_allocation_ids: frozenset[UUID] = frozenset(),
) -> int:
    """Block seating/offering if an earlier compatible WAITING party would be displaced.

    Must be called inside the outlet_state FOR UPDATE transaction AFTER hard feasibility
    (evaluate_candidates) has already succeeded for the chosen table(s).

    Returns the (possibly incremented) revision if an authorised override event is logged.
    """
    chosen_set = set(chosen_table_ids)

    if target_queue_id is not None and target_joined_at is not None:
        earlier_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, reference_code, guest_display_name, party_size,
                           joined_at, required_features, optional_preferences
                    FROM queue_entries
                    WHERE outlet_id = :oid
                      AND state = 'WAITING'
                      AND id != :qid
                      AND (joined_at < :jat OR (joined_at = :jat AND id < :qid))
                    ORDER BY joined_at ASC, id ASC
                    """
                ),
                {"oid": outlet_id, "qid": target_queue_id, "jat": target_joined_at},
            )
        ).mappings().all()
    else:
        # Walk-in without a queue entry is behind all currently WAITING parties
        earlier_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, reference_code, guest_display_name, party_size,
                           joined_at, required_features, optional_preferences
                    FROM queue_entries
                    WHERE outlet_id = :oid
                      AND state = 'WAITING'
                    ORDER BY joined_at ASC, id ASC
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()

    displaced: list[dict[str, Any]] = []
    for row in earlier_rows:
        plan = evaluate_candidates(
            snapshot,
            party_size=int(row["party_size"]),
            window=window,
            required_features=list(row["required_features"] or []),
            optional_preferences=list(row["optional_preferences"] or []),
            immediate=True,
            exclude_allocation_ids=exclude_allocation_ids,
            check_service_hours=True,
        )
        if not plan.feasible:
            continue
        # Does this earlier party have any feasible option that does NOT overlap chosen_set?
        has_disjoint_option = any(
            not (set(c.table_ids) & chosen_set) for c in plan.feasible
        )
        uses_chosen = any(bool(set(c.table_ids) & chosen_set) for c in plan.feasible)
        if uses_chosen and not has_disjoint_option:
            displaced.append(
                {
                    "queue_entry_id": str(row["id"]),
                    "reference_code": row["reference_code"],
                    "guest_display_name": row["guest_display_name"],
                    "party_size": int(row["party_size"]),
                    "joined_at": row["joined_at"].astimezone(UTC).isoformat(),
                }
            )

    if not displaced:
        return revision

    override_requested = bool(payload.get("override_priority"))
    if not override_requested:
        first = displaced[0]
        raise AppError(
            409,
            "QUEUE_PRIORITY_VIOLATION",
            (
                f"Earlier compatible party {first['guest_display_name']} "
                f"({first['party_size']}p, {first['reference_code']}) has priority for "
                f"{' + '.join(chosen_labels)}. Seat them first or submit an authorised override."
            ),
            {
                "override_required": True,
                "displaced_parties": displaced,
                "table_labels": list(chosen_labels),
            },
        )

    if actor.role not in OVERRIDE_ALLOWED_ROLES:
        raise AppError(
            403,
            "OVERRIDE_FORBIDDEN",
            "Only a manager, owner, or captain can authorise a queue priority override.",
            {"displaced_parties": displaced},
        )

    reason = str(payload.get("override_reason") or payload.get("reason") or "").strip()
    if not reason:
        raise AppError(
            422,
            "REASON_REQUIRED",
            "An explicit override_reason is required to bypass queue priority.",
            {"displaced_parties": displaced},
        )

    new_rev = revision + 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=new_rev,
        actor=actor,
        source=actor.role,
        action="QUEUE_PRIORITY_OVERRIDE",
        entity_type="QUEUE_ENTRY" if target_queue_id else "OUTLET",
        entity_id=target_queue_id or outlet_id,
        reason=reason,
        occurred_at=now,
        metadata={
            "table_labels": list(chosen_labels),
            "displaced_parties": displaced,
        },
    )
    return new_rev
