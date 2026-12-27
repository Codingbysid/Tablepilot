from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.operational_decisions import (
    earlier_party_can_use_tables,
    party_from_queue_row,
    party_is_earlier,
)
from app.domain.planner import OutletSnapshot
from app.services.booking_service import verify_staff_membership
from app.services.decision_service import decisions_for_queue_rows, load_queue_party_rows
from app.services.staff_auth_service import record_staff_audit
from app.services.tx import Actor, record_event


async def record_eligible_skips(
    session: AsyncSession,
    *,
    snapshot: OutletSnapshot,
    outlet_id: UUID,
    actor: Actor,
    now: datetime,
    revision: int,
    seated_queue_id: UUID | None,
    table_ids: tuple[UUID, ...] | list[UUID],
    table_labels: tuple[str, ...] | list[str],
) -> tuple[int, int]:
    """Increment skip_count only when an earlier waiting party actually lost a feasible table.

    Returns (updated_revision, number_of_parties_skipped).
    """
    rows = (
        await session.execute(
            text(
                """
                SELECT *
                FROM queue_entries
                WHERE outlet_id = :oid AND state = 'WAITING'
                ORDER BY joined_at, created_at, id
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    seated_party = None
    if seated_queue_id is not None:
        seated_row = next((r for r in rows if r["id"] == seated_queue_id), None)
        if seated_row is None:
            seated_row = (
                await session.execute(
                    text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
                    {"oid": outlet_id, "qid": seated_queue_id},
                )
            ).mappings().first()
        if seated_row is not None:
            seated_party = party_from_queue_row(dict(seated_row))

    updated = 0
    wanted = tuple(table_ids)
    labels = ", ".join(table_labels) if table_labels else "assigned table"
    for row in rows:
        if seated_queue_id is not None and row["id"] == seated_queue_id:
            continue
        party = party_from_queue_row(dict(row))
        if seated_party is not None and not party_is_earlier(party, seated_party):
            continue
        if not earlier_party_can_use_tables(snapshot, party, wanted, now=now):
            continue
        reasons = list(row["skip_reasons"] or [])
        reasons.append(
            {
                "reason": "LATER_PARTY_TOOK_COMPATIBLE_TABLE",
                "at": now.isoformat(),
                "by": actor.user_id,
                "table_labels": list(table_labels),
                "seated_queue_id": str(seated_queue_id) if seated_queue_id else None,
            }
        )
        new_count = int(row["skip_count"] or 0) + 1
        review = new_count >= 2
        await session.execute(
            text(
                """
                UPDATE queue_entries
                SET skip_count = :cnt,
                    skip_reasons = CAST(:sr AS jsonb),
                    state = CASE WHEN :review THEN 'REVIEW' ELSE state END,
                    review_reason = CASE WHEN :review THEN :reason ELSE review_reason END,
                    version = version + 1,
                    updated_at = :now
                WHERE outlet_id = :oid AND id = :qid AND state = 'WAITING'
                """
            ),
            {
                "cnt": new_count,
                "sr": json.dumps(reasons),
                "review": review,
                "reason": f"Skipped {new_count} times; last lost {labels}",
                "now": now,
                "oid": outlet_id,
                "qid": row["id"],
            },
        )
        revision += 1
        updated += 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=revision,
            actor=actor,
            source="host",
            action="QUEUE_SKIPPED",
            entity_type="QUEUE_ENTRY",
            entity_id=row["id"],
            reason=f"Lost {labels} to a later compatible assignment",
            occurred_at=now,
        )
    return revision, updated


async def apply_priority_override(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    queue_entry_id: UUID,
    reason: str,
    table_id: UUID | None,
    now: datetime,
    snapshot: OutletSnapshot,
) -> dict[str, Any]:
    await verify_staff_membership(session, actor, outlet_id, min_role="manager")
    cleaned = reason.strip()
    if len(cleaned) < 8:
        raise AppError(422, "REASON_REQUIRED", "A manager override requires an explicit operational reason.")
    rows = await load_queue_party_rows(session, outlet_id)
    decisions = decisions_for_queue_rows(snapshot, rows, now=now)
    previous = decisions.get(str(queue_entry_id))
    if previous is None:
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
    if table_id is not None:
        from app.domain.planner import build_planning_window, evaluate_candidates

        target = next((r for r in rows if str(r["id"]) == str(queue_entry_id)), None)
        if target is None:
            raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
        window = build_planning_window(now, snapshot.policy)
        plan = evaluate_candidates(
            snapshot,
            party_size=int(target["party_size"]),
            window=window,
            required_features=list(target["required_features"] or []),
            optional_preferences=list(target["optional_preferences"] or []),
            immediate=True,
            check_service_hours=True,
        )
        if not any(table_id in cand.table_ids for cand in plan.feasible):
            raise AppError(
                409,
                "OVERRIDE_BLOCKED",
                "Manual priority cannot bypass capacity, accessibility, reservation or safety constraints.",
            )
    affected = [
        str(r["id"])
        for r in rows
        if str(r["id"]) != str(queue_entry_id) and r["state"] == "WAITING"
    ]
    override_id = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO queue_priority_overrides (
                id, outlet_id, actor_user_id, queue_entry_id, table_id, reason,
                previous_recommendation, new_recommendation, affected_party_ids
            ) VALUES (
                :id, :oid, :actor, :qid, :tid, :reason,
                CAST(:prev AS jsonb), CAST(:new AS jsonb), CAST(:aff AS jsonb)
            )
            """
        ),
        {
            "id": override_id,
            "oid": outlet_id,
            "actor": actor.user_id,
            "qid": queue_entry_id,
            "tid": table_id,
            "reason": cleaned,
            "prev": json.dumps(
                {
                    "status": previous.status,
                    "queue_rank": previous.queue_rank,
                    "recommended_table_labels": list(previous.recommended_table_labels),
                }
            ),
            "new": json.dumps({"override": True, "table_id": str(table_id) if table_id else None}),
            "aff": json.dumps(affected),
        },
    )
    await record_staff_audit(
        session,
        outlet_id=outlet_id,
        actor_user_id=actor.user_id,
        action="QUEUE_PRIORITY_OVERRIDE",
        details={
            "queue_entry_id": str(queue_entry_id),
            "reason": cleaned,
            "table_id": str(table_id) if table_id else None,
            "affected_party_ids": affected,
        },
    )
    return {
        "override_id": str(override_id),
        "queue_entry_id": str(queue_entry_id),
        "reason": cleaned,
        "affected_party_ids": affected,
        "previous_recommendation": {
            "status": previous.status,
            "queue_rank": previous.queue_rank,
            "recommended_table_labels": list(previous.recommended_table_labels),
        },
        "hard_constraints_preserved": True,
    }
