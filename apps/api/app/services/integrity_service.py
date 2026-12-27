from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def operational_integrity_report(session: AsyncSession, outlet_id: UUID) -> dict[str, Any]:
    overlap = (
        await session.execute(
            text(
                """
                SELECT c1.table_id, c1.owner_id, c2.owner_id
                FROM claims c1
                JOIN claims c2
                  ON c1.outlet_id = c2.outlet_id
                 AND c1.table_id = c2.table_id
                 AND c1.allocation_id < c2.allocation_id
                 AND c1.active AND c2.active
                 AND c1.window_utc && c2.window_utc
                WHERE c1.outlet_id = :oid
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    dup_sessions = (
        await session.execute(
            text(
                """
                SELECT table_id, COUNT(*) AS n
                FROM table_sessions
                WHERE outlet_id = :oid AND reset_at IS NULL
                GROUP BY table_id
                HAVING COUNT(*) > 1
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    stranded_offers = (
        await session.execute(
            text(
                """
                SELECT o.id, o.status, o.queue_entry_id
                FROM offers o
                LEFT JOIN queue_entries q
                  ON q.outlet_id = o.outlet_id AND q.id = o.queue_entry_id
                WHERE o.outlet_id = :oid
                  AND o.status IN ('ACTIVE', 'ACKNOWLEDGED')
                  AND (q.id IS NULL OR q.state <> 'OFFERED' OR q.active_offer_id <> o.id)
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    stale_claims = (
        await session.execute(
            text(
                """
                SELECT c.allocation_id, c.owner_type, c.owner_id
                FROM claims c
                WHERE c.outlet_id = :oid AND c.active = true
                  AND upper(c.window_utc) <= now()
                  AND c.owner_type IN ('HOLD', 'OFFER')
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    return {
        "outlet_id": str(outlet_id),
        "overlapping_active_claims": [dict(r) for r in overlap],
        "duplicate_live_sessions": [dict(r) for r in dup_sessions],
        "stranded_offers": [dict(r) | {"id": str(r["id"]), "queue_entry_id": str(r["queue_entry_id"])} for r in stranded_offers],
        "stale_active_hold_or_offer_claims": [
            dict(r) | {"allocation_id": str(r["allocation_id"]), "owner_id": str(r["owner_id"])} for r in stale_claims
        ],
        "ok": not overlap and not dup_sessions and not stranded_offers and not stale_claims,
        "repair": "Read-only. Use dry-run repair procedures; this report never mutates data.",
    }


async def integrity_repair_preview(session: AsyncSession, outlet_id: UUID) -> dict[str, Any]:
    report = await operational_integrity_report(session, outlet_id)
    actions = []
    for offer in report["stranded_offers"]:
        actions.append(
            {
                "action": "WITHDRAW_STRANDED_OFFER",
                "offer_id": offer["id"],
                "dry_run": True,
            }
        )
    for claim in report["stale_active_hold_or_offer_claims"]:
        actions.append(
            {
                "action": "RELEASE_STALE_CLAIM",
                "allocation_id": claim["allocation_id"],
                "dry_run": True,
            }
        )
    return {
        "outlet_id": str(outlet_id),
        "dry_run": True,
        "mutated": False,
        "proposed_actions": actions,
        "report": report,
    }
