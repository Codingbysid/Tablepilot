from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_system_bypass, set_tenant_context


async def run_retention_job(
    session: AsyncSession,
    *,
    now_utc: datetime | None = None,
    contact_retention_days: int = 30,
) -> dict[str, int]:
    """Delete service/allergy notes post-service and purge contacts 30 days post-completion."""
    cutoff_now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    contact_cutoff = cutoff_now - timedelta(days=contact_retention_days)

    async with session.begin():
        await set_system_bypass(session)
        outlet_ids: list[UUID] = list(
            (await session.execute(text("SELECT id FROM outlets"))).scalars().all()
        )

    notes_deleted = 0
    contacts_purged = 0

    for oid in outlet_ids:
        async with session.begin():
            await set_tenant_context(session, oid)
            r1 = await session.execute(
                text(
                    """
                    UPDATE bookings
                    SET service_notes = NULL, notes_deleted_at = :now
                    WHERE outlet_id = :oid
                      AND status IN ('COMPLETED', 'CANCELLED', 'NO_SHOW', 'EXPIRED')
                      AND service_notes IS NOT NULL
                      AND notes_deleted_at IS NULL
                    """
                ),
                {"oid": oid, "now": cutoff_now},
            )
            r2 = await session.execute(
                text(
                    """
                    UPDATE table_sessions
                    SET service_notes = NULL, notes_deleted_at = :now
                    WHERE outlet_id = :oid
                      AND reset_at IS NOT NULL
                      AND service_notes IS NOT NULL
                      AND notes_deleted_at IS NULL
                    """
                ),
                {"oid": oid, "now": cutoff_now},
            )
            r3 = await session.execute(
                text(
                    """
                    UPDATE queue_entries
                    SET service_notes = NULL, notes_deleted_at = :now
                    WHERE outlet_id = :oid
                      AND state IN ('COMPLETED', 'LEFT')
                      AND service_notes IS NOT NULL
                      AND notes_deleted_at IS NULL
                    """
                ),
                {"oid": oid, "now": cutoff_now},
            )
            notes_deleted += (
                int(getattr(r1, "rowcount", 0) or 0)
                + int(getattr(r2, "rowcount", 0) or 0)
                + int(getattr(r3, "rowcount", 0) or 0)
            )

            r4 = await session.execute(
                text(
                    """
                    UPDATE contacts c
                    SET display_name = '[PURGED]',
                        contact_value = '[PURGED]',
                        purged_at = :now
                    WHERE c.outlet_id = :oid
                      AND c.purged_at IS NULL
                      AND c.retain_reason IS NULL
                      AND c.created_at <= :cutoff
                      AND NOT EXISTS (
                          SELECT 1 FROM bookings b
                          WHERE b.outlet_id = c.outlet_id
                            AND b.contact_id = c.id
                            AND b.status IN ('HELD', 'CONFIRMED', 'CHECKED_IN', 'SEATED')
                      )
                    """
                ),
                {"oid": oid, "now": cutoff_now, "cutoff": contact_cutoff},
            )
            contacts_purged += int(getattr(r4, "rowcount", 0) or 0)

    return {"notes_deleted": notes_deleted, "contacts_purged": contacts_purged}
