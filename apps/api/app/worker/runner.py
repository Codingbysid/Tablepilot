from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_session_factory, set_system_bypass, set_tenant_context
from app.adapters.providers import get_messaging_adapter
from app.adapters.sse import notify_outlet_revision
from app.adapters.whatsapp import send_whatsapp_message
from app.core.clock import effective_now_utc
from app.services.decision_service import decisions_for_queue_rows, load_queue_party_rows
from app.services.tx import (
    Actor,
    load_outlet_snapshot,
    record_event,
    sweep_due_holds_and_offers,
)

logger = logging.getLogger("tablepilot.worker")

_recompute_tasks: dict[UUID, asyncio.Task[None]] = {}
_recompute_dirty: set[UUID] = set()
_recompute_loop: asyncio.AbstractEventLoop | None = None


def _ensure_recompute_loop() -> asyncio.AbstractEventLoop:
    global _recompute_loop
    loop = asyncio.get_running_loop()
    if _recompute_loop is not loop:
        _recompute_tasks.clear()
        _recompute_dirty.clear()
        _recompute_loop = loop
    return loop


async def _run_background_recompute(outlet_id: UUID) -> None:
    try:
        while True:
            _recompute_dirty.discard(outlet_id)
            factory = get_session_factory()
            new_rev: int | None = None
            updated = 0
            async with factory() as session:
                async with session.begin():
                    await set_tenant_context(session, outlet_id)
                    state = (
                        await session.execute(
                            text(
                                """
                                SELECT revision, demo_clock_utc
                                FROM outlet_state
                                WHERE outlet_id = :oid
                                FOR UPDATE
                                """
                            ),
                            {"oid": outlet_id},
                        )
                    ).mappings().first()
                    if state is not None:
                        now_utc = effective_now_utc(state["demo_clock_utc"])
                        rev = int(state["revision"])
                        new_rev, updated = await recompute_outlet_wait_estimates(
                            session,
                            outlet_id=outlet_id,
                            now_utc=now_utc,
                            current_revision=rev,
                            flag_overruns=False,
                        )
            if updated > 0 and new_rev is not None:
                await notify_outlet_revision(outlet_id, new_rev)
            if outlet_id not in _recompute_dirty:
                break
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Background wait recompute failed for outlet %s", outlet_id)
    finally:
        _recompute_tasks.pop(outlet_id, None)
        _recompute_dirty.discard(outlet_id)


def schedule_wait_recompute(outlet_id: UUID) -> None:
    """Coalesce and execute wait-estimate recomputation outside the write lock."""
    try:
        loop = _ensure_recompute_loop()
    except RuntimeError:
        return
    existing = _recompute_tasks.get(outlet_id)
    if existing is not None and not existing.done():
        _recompute_dirty.add(outlet_id)
        return
    _recompute_dirty.discard(outlet_id)
    _recompute_tasks[outlet_id] = loop.create_task(_run_background_recompute(outlet_id))


async def cancel_pending_recomputes() -> None:
    tasks = list(_recompute_tasks.values())
    _recompute_tasks.clear()
    _recompute_dirty.clear()
    if not tasks:
        return
    try:
        current = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _recompute_loop is not current:
        return
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def recompute_outlet_wait_estimates(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    now_utc: datetime,
    current_revision: int,
    flag_overruns: bool = True,
) -> tuple[int, int]:
    """Recompute active queue wait ranges and (optionally) overrun alerts for one outlet."""
    snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=now_utc)
    updated = 0
    rev = current_revision
    sys_actor = Actor(user_id="system:worker", role="system", outlet_id=outlet_id)

    if flag_overruns:
        # Flag overdue occupied sessions (overrun_flagged = true)
        live_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, table_id, expected_ready_high_utc, overrun_flagged, meal_stage
                    FROM table_sessions
                    WHERE outlet_id = :oid AND reset_at IS NULL
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()

        for sr in live_rows:
            high = sr["expected_ready_high_utc"]
            if high is not None and now_utc >= high.astimezone(UTC) and not sr["overrun_flagged"]:
                await session.execute(
                    text(
                        """
                        UPDATE table_sessions
                        SET overrun_flagged = true, version = version + 1, updated_at = :now
                        WHERE outlet_id = :oid AND id = :sid
                        """
                    ),
                    {"oid": outlet_id, "sid": sr["id"], "now": now_utc},
                )
                rev += 1
                updated += 1
                await record_event(
                    session,
                    outlet_id=outlet_id,
                    revision=rev,
                    actor=sys_actor,
                    source="worker",
                    action="OVERRUN_FLAGGED",
                    entity_type="TABLE_SESSION",
                    entity_id=sr["id"],
                    reason="EXPECTED_READY_PASSED",
                    occurred_at=now_utc,
                )

        if updated > 0:
            snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=now_utc)

    waiting_rows = await load_queue_party_rows(session, outlet_id)
    waiting_rows = [qr for qr in waiting_rows if qr["state"] == "WAITING"]
    decisions = decisions_for_queue_rows(snapshot, waiting_rows, now=now_utc)
    for qr in waiting_rows:
        decision = decisions[str(qr["id"])]
        est_low = decision.wait_low_minutes
        est_high = decision.wait_high_minutes
        est_status = decision.estimate_status
        est_expl = decision.explanation
        est_codes = decision.reason_codes
        changed = (
            est_low != qr["wait_low_minutes"]
            or est_high != qr["wait_high_minutes"]
            or est_status != qr["estimate_status"]
            or est_expl != qr["explanation_text"]
        )
        await session.execute(
            text(
                """
                UPDATE queue_entries
                SET wait_low_minutes = :low,
                    wait_high_minutes = :high,
                    estimate_status = :estatus,
                    explanation_text = :expl,
                    reason_codes = CAST(:rcodes AS jsonb),
                    estimate_as_of_utc = :now,
                    version = CASE WHEN :changed THEN version + 1 ELSE version END,
                    updated_at = :now
                WHERE outlet_id = :oid AND id = :qid
                """
            ),
            {
                "oid": outlet_id,
                "qid": qr["id"],
                "low": est_low,
                "high": est_high,
                "estatus": est_status,
                "expl": est_expl,
                "rcodes": json.dumps(list(est_codes)),
                "now": now_utc,
                "changed": changed,
            },
        )
        if changed:
            updated += 1

    if updated > 0:
        await session.execute(
            text("UPDATE outlet_state SET revision = :rev, updated_at = :now WHERE outlet_id = :oid"),
            {"oid": outlet_id, "rev": rev, "now": now_utc},
        )

    return rev, updated


async def process_outbox_for_outlet(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    now_utc: datetime,
) -> int:
    adapter = get_messaging_adapter()
    rows = (
        await session.execute(
            text(
                """
                SELECT id, delivery_key, channel, event_type, entity_type, entity_id, payload, attempts
                FROM outbox
                WHERE outlet_id = :oid
                  AND status = 'PENDING'
                  AND next_run_at <= :now
                ORDER BY created_at
                LIMIT 20
                """
            ),
            {"oid": outlet_id, "now": now_utc},
        )
    ).mappings().all()

    processed = 0
    for row in rows:
        try:
            payload_dict = dict(row["payload"] or {})
            if row["channel"] == "whatsapp" and payload_dict.get("to_phone_e164"):
                wa_res = await send_whatsapp_message(
                    session,
                    outlet_id=outlet_id,
                    thread_id=str(payload_dict.get("thread_id") or "outbox"),
                    to_phone_e164=str(payload_dict["to_phone_e164"]),
                    body=str(payload_dict.get("body") or row["event_type"]),
                    delivery_key=str(row["delivery_key"]),
                    now_utc=now_utc,
                )
                new_status = (
                    "DELIVERED"
                    if wa_res.delivered
                    else ("CANCELLED" if wa_res.status == "BLOCKED_OPT_OUT" else "NEEDS_REVIEW")
                )
                note = wa_res.reason or wa_res.status
            else:
                res = await adapter.send(
                    delivery_key=row["delivery_key"],
                    channel=row["channel"],
                    event_type=row["event_type"],
                    recipient=None,
                    payload=payload_dict,
                )
                new_status = "DELIVERED" if res.provider == "fake" or res.delivered else "NEEDS_REVIEW"
                note = res.reason or "OK"
            await session.execute(
                text(
                    """
                    UPDATE outbox
                    SET status = :status,
                        attempts = attempts + 1,
                        last_error = :note,
                        delivered_at = :now
                    WHERE outlet_id = :oid AND id = :id
                    """
                ),
                {
                    "oid": outlet_id,
                    "id": row["id"],
                    "status": new_status,
                    "note": note,
                    "now": now_utc,
                },
            )
            processed += 1
        except Exception as exc:
            attempts = int(row["attempts"]) + 1
            new_status = "NEEDS_REVIEW" if attempts >= 5 else "PENDING"
            next_run = now_utc + timedelta(seconds=min(300, 15 * (2**attempts)))
            await session.execute(
                text(
                    """
                    UPDATE outbox
                    SET status = :status,
                        attempts = :att,
                        last_error = :err,
                        next_run_at = :nra
                    WHERE outlet_id = :oid AND id = :id
                    """
                ),
                {
                    "oid": outlet_id,
                    "id": row["id"],
                    "status": new_status,
                    "att": attempts,
                    "err": str(exc)[:300],
                    "nra": next_run,
                },
            )
    return processed


async def run_worker_once(session: AsyncSession) -> dict[str, Any]:
    """Run one deterministic sweep + recomputation + outbox pass across all active outlets."""
    async with session.begin():
        await set_system_bypass(session)
        outlet_ids = list(
            (await session.execute(text("SELECT id FROM outlets WHERE active = true"))).scalars().all()
        )

    total_expired = 0
    total_recomputed = 0
    total_outbox = 0
    notifications: list[tuple[UUID, int]] = []

    for oid in outlet_ids:
        async with session.begin():
            await set_tenant_context(session, oid)
            state = (
                await session.execute(
                    text(
                        """
                        SELECT revision, demo_clock_utc
                        FROM outlet_state
                        WHERE outlet_id = :oid
                        FOR UPDATE
                        """
                    ),
                    {"oid": oid},
                )
            ).mappings().first()
            if state is None:
                continue
            ready = await session.scalar(
                text(
                    """
                    SELECT EXISTS (SELECT 1 FROM policies WHERE outlet_id = :oid)
                    """
                ),
                {"oid": oid},
            )
            onboarding = None
            if await session.scalar(text("SELECT to_regclass('public.onboarding_progress') IS NOT NULL")):
                onboarding = await session.scalar(
                    text("SELECT status FROM onboarding_progress WHERE outlet_id = :oid"),
                    {"oid": oid},
                )
            if not ready or (onboarding is not None and str(onboarding) != "ACTIVE"):
                continue
            now_utc = effective_now_utc(state["demo_clock_utc"])
            rev = int(state["revision"])

            rev, expired = await sweep_due_holds_and_offers(
                session, outlet_id=oid, now_utc=now_utc, current_revision=rev
            )
            has_queue = await session.scalar(text("SELECT to_regclass('public.queue_entries') IS NOT NULL"))
            recomputed = 0
            if has_queue:
                rev, recomputed = await recompute_outlet_wait_estimates(
                    session, outlet_id=oid, now_utc=now_utc, current_revision=rev
                )
            outbox_done = await process_outbox_for_outlet(session, outlet_id=oid, now_utc=now_utc)

            total_expired += expired
            total_recomputed += recomputed
            total_outbox += outbox_done
            if expired > 0 or recomputed > 0:
                notifications.append((oid, rev))

    for oid, rev in notifications:
        await notify_outlet_revision(oid, rev)

    # Non-blocking R8 reassignment evaluation OUTSIDE outlet_state FOR UPDATE lock
    for oid in outlet_ids:
        try:
            async with session.begin():
                await set_tenant_context(session, oid)
                has_rr = await session.scalar(
                    text("SELECT to_regclass('public.reassignment_recommendations') IS NOT NULL")
                )
                if not has_rr:
                    continue
                needs_eval = await session.scalar(
                    text(
                        """
                        SELECT (
                            EXISTS (
                                SELECT 1 FROM table_sessions
                                WHERE outlet_id = :oid AND reset_at IS NULL AND overrun_flagged = true
                            )
                            OR EXISTS (
                                SELECT 1 FROM closures
                                WHERE outlet_id = :oid AND active = true AND upper(window_utc) > now()
                            )
                        )
                        """
                    ),
                    {"oid": oid},
                )
                if needs_eval:
                    clk = await session.scalar(
                        text("SELECT demo_clock_utc FROM outlet_state WHERE outlet_id = :oid"),
                        {"oid": oid},
                    )
                    from app.services.reassignment_service import evaluate_reassignments_in_tx

                    await evaluate_reassignments_in_tx(
                        session, outlet_id=oid, now_utc=effective_now_utc(clk)
                    )
        except Exception:
            logger.exception("Non-blocking R8 reassignment evaluation failed for outlet %s", oid)

    return {
        "outlets": len(outlet_ids),
        "expired": total_expired,
        "recomputed": total_recomputed,
        "outbox_processed": total_outbox,
    }
