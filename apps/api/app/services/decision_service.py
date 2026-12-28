from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.operational_decisions import (
    OperationalParty,
    compute_party_decision,
    compute_queue_decisions,
    decision_to_dict,
    overlay_queue_row,
    party_from_queue_row,
)
from app.domain.planner import OutletSnapshot


async def load_queue_party_rows(session: AsyncSession, outlet_id: UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT q.*, o.status AS offer_status, o.table_ids AS offer_table_ids,
                       po.occurred_at AS priority_override_at,
                       po.reason AS priority_override_reason
                FROM queue_entries q
                LEFT JOIN offers o ON o.outlet_id = q.outlet_id AND o.id = q.active_offer_id
                LEFT JOIN LATERAL (
                    SELECT qpo.occurred_at, qpo.reason
                    FROM queue_priority_overrides qpo
                    WHERE qpo.outlet_id = q.outlet_id AND qpo.queue_entry_id = q.id
                    ORDER BY qpo.occurred_at DESC
                    LIMIT 1
                ) po ON true
                WHERE q.outlet_id = :oid
                  AND q.state IN ('WAITING', 'OFFERED', 'REVIEW')
                ORDER BY q.joined_at, q.created_at, q.id
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


def decisions_for_queue_rows(
    snapshot: OutletSnapshot,
    rows: list[dict[str, Any]],
    *,
    now: datetime,
) -> dict[str, Any]:
    parties = [party_from_queue_row(r, snapshot) for r in rows]
    return compute_queue_decisions(snapshot, parties, now=now)


def preview_party_decision(
    snapshot: OutletSnapshot,
    *,
    party_size: int,
    required_features: list[str],
    optional_preferences: list[str],
    queue_rows: list[dict[str, Any]],
    now: datetime,
) -> dict[str, Any]:
    parties = [party_from_queue_row(r, snapshot) for r in queue_rows]
    preview = OperationalParty(
        party_id=None,
        kind="QUEUE",
        party_size=party_size,
        required_features=tuple(required_features),
        optional_preferences=tuple(optional_preferences),
        state="WAITING",
        joined_at=now,
    )
    decision = compute_party_decision(
        snapshot,
        preview,
        queue_parties=parties + [preview],
        now=now,
        queue_rank=len([p for p in parties if p.state == "WAITING"]) + 1,
    )
    return decision_to_dict(decision)


def apply_decisions_to_queue_list(
    queue_list: list[dict[str, Any]],
    decisions: dict[str, Any],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in queue_list:
        decision = decisions.get(str(row["id"]))
        if decision is None:
            out.append(row)
            continue
        out.append(overlay_queue_row(row, decision))
    return out
