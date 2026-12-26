from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db, set_tenant_context
from app.adapters.sse import notify_outlet_revision
from app.api.v1.auth import require_staff_actor
from app.core.clock import format_local_iso
from app.core.config import get_settings
from app.core.errors import AppError
from app.scripts.seed_blr03 import BLR03_ID
from app.scripts.seed_demo import (
    BLR01_ID,
    BLR02_ID,
    seed_demo_data,
)
from app.services.booking_service import verify_staff_membership
from app.services.tx import Actor, sweep_due_holds_and_offers
from app.worker.runner import recompute_outlet_wait_estimates

router = APIRouter(tags=["demo"])


class DemoClockRequest(BaseModel):
    set_time_utc: datetime | None = None
    advance_minutes: int | None = None


def _ensure_demo_enabled() -> None:
    settings = get_settings()
    if settings.is_production or not settings.demo_features_enabled:
        raise AppError(404, "NOT_FOUND", "Demo controls are disabled in production.")


@router.post("/outlets/{outlet_id}/demo-clock")
async def update_demo_clock(
    outlet_id: UUID,
    body: DemoClockRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    _ensure_demo_enabled()
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="host")
        row = (
            await db.execute(
                text(
                    """
                    SELECT s.demo_clock_utc, s.revision, o.timezone
                    FROM outlet_state s JOIN outlets o ON o.id = s.outlet_id
                    WHERE s.outlet_id = :oid FOR UPDATE OF s
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")

        current = (row["demo_clock_utc"] or datetime.now(UTC)).astimezone(UTC)
        if body.set_time_utc is not None:
            new_clock = body.set_time_utc.astimezone(UTC)
        elif body.advance_minutes is not None:
            new_clock = current + timedelta(minutes=body.advance_minutes)
        else:
            new_clock = current

        rev = int(row["revision"]) + 1
        await db.execute(
            text("UPDATE outlet_state SET demo_clock_utc = :dt, revision = :rev, updated_at = :dt WHERE outlet_id = :oid"),
            {"oid": outlet_id, "dt": new_clock, "rev": rev},
        )
        rev, expired = await sweep_due_holds_and_offers(
            db, outlet_id=outlet_id, now_utc=new_clock, current_revision=rev
        )
        rev, recomputed = await recompute_outlet_wait_estimates(
            db, outlet_id=outlet_id, now_utc=new_clock, current_revision=rev
        )
        tz_name = str(row["timezone"])

    await notify_outlet_revision(outlet_id, rev)
    return {
        "demo_clock_utc": new_clock.isoformat(),
        "local_clock": format_local_iso(new_clock, tz_name),
        "revision": rev,
        "expired": expired,
        "recomputed": recomputed,
    }


@router.post("/outlets/{outlet_id}/demo-reset")
async def reset_demo_outlet(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    _ensure_demo_enabled()
    # Verify membership first
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="host")

    # Reset only the requested demo outlet (keeping other outlets untouched)
    if outlet_id in {BLR01_ID, BLR02_ID, BLR03_ID}:
        await seed_demo_data(db, reset=True, target_outlet_id=outlet_id)
    else:
        raise AppError(404, "NOT_FOUND", "Only seeded demo outlets can be reset.")

    await notify_outlet_revision(outlet_id, 0)
    return {"status": "reset", "outlet_id": str(outlet_id)}
