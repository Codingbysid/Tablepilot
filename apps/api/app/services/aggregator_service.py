from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.channels import AggregatorSource, ExternalBookingPayload
from app.adapters.db import set_system_bypass, set_tenant_context
from app.adapters.sse import notify_outlet_revision
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import generate_reference_code
from app.domain.planner import build_planning_window, evaluate_candidates
from app.services.booking_service import verify_staff_membership
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    execute_capacity_command,
    load_outlet_snapshot,
    record_event,
)

IST = ZoneInfo("Asia/Kolkata")


def get_aggregator_secret(source: AggregatorSource) -> str:
    s = get_settings()
    if source == AggregatorSource.SWIGGY_DINEOUT:
        return s.AGGREGATOR_WEBHOOK_SECRET_SWIGGY
    if source == AggregatorSource.ZOMATO:
        return s.AGGREGATOR_WEBHOOK_SECRET_ZOMATO
    return s.AGGREGATOR_WEBHOOK_SECRET_DISTRICT


def verify_aggregator_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    actual = signature_header.removeprefix("sha256=").strip()
    return hmac.compare_digest(expected, actual)


async def _resolve_outlet_by_code(session: AsyncSession, code: str) -> dict[str, Any]:
    async with session.begin():
        await set_system_bypass(session)
        row = (
            await session.execute(
                text("SELECT id, code, slug, name, timezone FROM outlets WHERE upper(code) = upper(:code)"),
                {"code": code},
            )
        ).mappings().first()
    if row is None:
        raise AppError(404, "OUTLET_NOT_FOUND", f"Outlet '{code}' not found.")
    return dict(row)


def parse_aggregator_text_deterministic(
    raw_text: str, *, outlet_code: str, default_source: AggregatorSource = AggregatorSource.SWIGGY_DINEOUT
) -> ExternalBookingPayload:
    """Deterministic regex parser for pasted Swiggy Dineout / Zomato / District notifications."""
    low = raw_text.lower()
    if "zomato" in low:
        source = AggregatorSource.ZOMATO
    elif "district" in low:
        source = AggregatorSource.DISTRICT
    elif "swiggy" in low or "dineout" in low:
        source = AggregatorSource.SWIGGY_DINEOUT
    else:
        source = default_source

    m_id = re.search(r"(?:id|ref|booking|#)[:\s#]*([A-Z0-9-]{4,32})", raw_text, re.IGNORECASE)
    ext_id = m_id.group(1).upper() if m_id else f"IMP-{hashlib.sha256(raw_text.encode()).hexdigest()[:8].upper()}"

    m_name = re.search(r"(?:guest|name)[:\s]+([A-Za-z][A-Za-z\s]{1,40})", raw_text, re.IGNORECASE)
    guest_name = m_name.group(1).strip().split("\n")[0].strip() if m_name else "Aggregator Guest"

    m_size = re.search(r"(?:party|guests|pax|for)[:\s]+(\d{1,2})", low)
    party_size = int(m_size.group(1)) if m_size else 4

    m_date = re.search(r"(202\d-\d{2}-\d{2})", raw_text)
    sdate = date.fromisoformat(m_date.group(1)) if m_date else date(2027, 1, 9)

    m_time24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", raw_text)
    hour = int(m_time24.group(1)) if m_time24 else 20
    minute = int(m_time24.group(2)) if m_time24 else 0
    sched = datetime(sdate.year, sdate.month, sdate.day, hour, minute, tzinfo=IST)

    req: list[str] = []
    if "step-free" in low or "step free" in low or "step_free" in low:
        req.append("step_free")

    is_voucher = "voucher only" in low or "discount voucher" in low or "pay bill" in low

    return ExternalBookingPayload(
        source=source,
        external_booking_id=ext_id,
        outlet_code=outlet_code,
        event_type="CREATED",
        guest_name=guest_name,
        party_size=party_size,
        scheduled_at=sched,
        required_features=req,
        is_discount_voucher_only=is_voucher,
        raw_payload={"pasted_text": raw_text},
    )


async def ingest_external_booking(
    session: AsyncSession,
    *,
    payload: ExternalBookingPayload,
    actor: Actor | None = None,
    idempotency_key: str | None = None,
) -> CommandOutcome:
    """Ingest a normalized Swiggy/Zomato/District commitment through the single tx.py writer."""
    outlet = await _resolve_outlet_by_code(session, payload.outlet_code)
    oid: UUID = outlet["id"]
    tz_name = str(outlet["timezone"])
    cmd_actor = actor or Actor(
        user_id=f"webhook:{payload.source.value}",
        role="system",
        outlet_id=oid,
    )
    key = idempotency_key or f"agg-{payload.source.value}-{payload.external_booking_id}-{payload.event_type}"
    src_upper = payload.source.value.upper()

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        now = ctx.now_utc
        rev = ctx.revision
        sched_utc = payload.scheduled_at.astimezone(UTC)
        local_date = sched_utc.astimezone(ZoneInfo(tz_name)).date()
        snapshot = await load_outlet_snapshot(session, oid, now_utc=now, service_dates=[local_date])
        window = build_planning_window(sched_utc, snapshot.policy)

        existing = (
            await session.execute(
                text(
                    """
                    SELECT * FROM external_commitments
                    WHERE outlet_id = :oid AND source = :src AND external_booking_id = :eid
                    """
                ),
                {"oid": oid, "src": payload.source.value, "eid": payload.external_booking_id},
            )
        ).mappings().first()

        # --- CANCELLED ---
        if payload.event_type == "CANCELLED":
            if existing is None:
                cid = uuid4()
                await session.execute(
                    text(
                        """
                        INSERT INTO external_commitments (
                            id, outlet_id, source, external_booking_id, status,
                            guest_name, party_size, scheduled_at, is_discount_voucher_only,
                            raw_payload, updated_at
                        ) VALUES (
                            :id, :oid, :src, :eid, 'CANCELLED',
                            :gname, :psize, :sat, :vouch, CAST(:raw AS jsonb), :now
                        )
                        """
                    ),
                    {
                        "id": cid,
                        "oid": oid,
                        "src": payload.source.value,
                        "eid": payload.external_booking_id,
                        "gname": payload.guest_name,
                        "psize": payload.party_size,
                        "sat": sched_utc,
                        "vouch": payload.is_discount_voucher_only,
                        "raw": json.dumps(payload.raw_payload, default=str),
                        "now": now,
                    },
                )
                rev += 1
                return CommandOutcome(
                    status_code=200,
                    body={"commitment_id": str(cid), "status": "CANCELLED"},
                    new_revision=rev,
                )

            if existing["booking_id"] is not None:
                b = (
                    await session.execute(
                        text("SELECT active_allocation_id FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                        {"oid": oid, "bid": existing["booking_id"]},
                    )
                ).mappings().first()
                if b and b["active_allocation_id"]:
                    await session.execute(
                        text("UPDATE claims SET active = false, released_at = :now WHERE outlet_id = :oid AND allocation_id = :aid"),
                        {"oid": oid, "aid": b["active_allocation_id"], "now": now},
                    )
                await session.execute(
                    text(
                        """
                        UPDATE bookings SET status = 'CANCELLED', active_allocation_id = NULL,
                            cancelled_at = :now, cancellation_reason = 'Cancelled via aggregator', version = version + 1
                        WHERE outlet_id = :oid AND id = :bid
                        """
                    ),
                    {"oid": oid, "bid": existing["booking_id"], "now": now},
                )
            await session.execute(
                text(
                    """
                    UPDATE external_commitments
                    SET status = 'CANCELLED', conflict_window_utc = NULL, interval_paused_until = NULL, updated_at = :now
                    WHERE outlet_id = :oid AND id = :cid
                    """
                ),
                {"oid": oid, "cid": existing["id"], "now": now},
            )
            rev += 1
            await record_event(
                session,
                outlet_id=oid,
                revision=rev,
                actor=cmd_actor,
                source=payload.source.value,
                action="EXTERNAL_BOOKING_CANCELLED",
                entity_type="EXTERNAL_COMMITMENT",
                entity_id=existing["id"],
                reason=payload.external_booking_id,
                occurred_at=now,
            )
            return CommandOutcome(
                status_code=200,
                body={"commitment_id": str(existing["id"]), "status": "CANCELLED"},
                new_revision=rev,
            )

        # --- DISCOUNT VOUCHER ONLY (PRD Sec 1: do NOT claim a table!) ---
        if payload.is_discount_voucher_only:
            cid = existing["id"] if existing else uuid4()
            if existing is None:
                await session.execute(
                    text(
                        """
                        INSERT INTO external_commitments (
                            id, outlet_id, source, external_booking_id, status,
                            booking_id, guest_name, party_size, scheduled_at,
                            is_discount_voucher_only, raw_payload, updated_at
                        ) VALUES (
                            :id, :oid, :src, :eid, 'MATCHED',
                            NULL, :gname, :psize, :sat, true, CAST(:raw AS jsonb), :now
                        )
                        """
                    ),
                    {
                        "id": cid,
                        "oid": oid,
                        "src": payload.source.value,
                        "eid": payload.external_booking_id,
                        "gname": payload.guest_name,
                        "psize": payload.party_size,
                        "sat": sched_utc,
                        "raw": json.dumps(payload.raw_payload, default=str),
                        "now": now,
                    },
                )
            rev += 1
            await record_event(
                session,
                outlet_id=oid,
                revision=rev,
                actor=cmd_actor,
                source=payload.source.value,
                action="DISCOUNT_VOUCHER_LOGGED",
                entity_type="EXTERNAL_COMMITMENT",
                entity_id=cid,
                reason="No table claimed (voucher only)",
                occurred_at=now,
            )
            return CommandOutcome(
                status_code=200,
                body={
                    "commitment_id": str(cid),
                    "status": "MATCHED",
                    "is_discount_voucher_only": True,
                    "table_claimed": False,
                },
                new_revision=rev,
            )

        # --- CREATED / MODIFIED ---
        # If modifying an existing matched booking, exclude its own claims
        exclude_ids: frozenset[UUID] = frozenset()
        old_booking_id: UUID | None = existing["booking_id"] if existing else None
        old_alloc: UUID | None = None
        if old_booking_id is not None:
            old_alloc = await session.scalar(
                text("SELECT active_allocation_id FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": oid, "bid": old_booking_id},
            )
            if old_alloc is not None:
                exclude_ids = frozenset({old_alloc})

        prefs = [payload.seating_preference] if payload.seating_preference else []
        plan = evaluate_candidates(
            snapshot,
            party_size=payload.party_size,
            window=window,
            required_features=payload.required_features,
            optional_preferences=prefs,
            immediate=False,
            exclude_allocation_ids=exclude_ids,
        )

        # No feasible capacity -> NEEDS_REVIEW + PAUSE overlapping online confirmations!
        if not plan.feasible or plan.needs_staff_review:
            reason = plan.review_reason or "CAPACITY_CONFLICT"
            if plan.rejections:
                reason = f"{reason}: {', '.join(r.reason_code for r in plan.rejections[:4])}"
            cid = existing["id"] if existing else uuid4()
            if existing is None:
                await session.execute(
                    text(
                        """
                        INSERT INTO external_commitments (
                            id, outlet_id, source, external_booking_id, status,
                            booking_id, guest_name, party_size, scheduled_at,
                            conflict_window_utc, is_discount_voucher_only, raw_payload,
                            conflict_reason, interval_paused_until, updated_at
                        ) VALUES (
                            :id, :oid, :src, :eid, 'NEEDS_REVIEW',
                            NULL, :gname, :psize, :sat,
                            tstzrange(:ws, :we, '[)'), false, CAST(:raw AS jsonb),
                            :creason, :we, :now
                        )
                        """
                    ),
                    {
                        "id": cid,
                        "oid": oid,
                        "src": payload.source.value,
                        "eid": payload.external_booking_id,
                        "gname": payload.guest_name,
                        "psize": payload.party_size,
                        "sat": sched_utc,
                        "ws": window.start_utc,
                        "we": window.end_utc,
                        "raw": json.dumps(payload.raw_payload, default=str),
                        "creason": reason,
                        "now": now,
                    },
                )
            else:
                await session.execute(
                    text(
                        """
                        UPDATE external_commitments
                        SET status = 'NEEDS_REVIEW',
                            conflict_window_utc = tstzrange(:ws, :we, '[)'),
                            conflict_reason = :creason,
                            interval_paused_until = :we,
                            updated_at = :now
                        WHERE outlet_id = :oid AND id = :cid
                        """
                    ),
                    {"oid": oid, "cid": cid, "ws": window.start_utc, "we": window.end_utc, "creason": reason, "now": now},
                )
            rev += 1
            await record_event(
                session,
                outlet_id=oid,
                revision=rev,
                actor=cmd_actor,
                source=payload.source.value,
                action="EXTERNAL_CONFLICT_NEEDS_REVIEW",
                entity_type="EXTERNAL_COMMITMENT",
                entity_id=cid,
                reason=reason,
                occurred_at=now,
            )
            return CommandOutcome(
                status_code=202,
                body={
                    "commitment_id": str(cid),
                    "source": payload.source.value,
                    "external_booking_id": payload.external_booking_id,
                    "status": "NEEDS_REVIEW",
                    "conflict_reason": reason,
                    "interval_paused_until": window.end_utc.isoformat(),
                },
                new_revision=rev,
            )

        # Feasible -> atomically create/update booking + claims and mark MATCHED
        best = plan.feasible[0]
        new_alloc = uuid4()
        if old_alloc is not None:
            await session.execute(
                text("UPDATE claims SET active = false, released_at = :now WHERE outlet_id = :oid AND allocation_id = :aid"),
                {"oid": oid, "aid": old_alloc, "now": now},
            )

        pol_snap = json.dumps(
            {
                "version": snapshot.policy.version,
                "dining_minutes": snapshot.policy.dining_minutes,
                "reset_minutes": snapshot.policy.reset_minutes,
                "hold_ttl_seconds": snapshot.policy.hold_ttl_seconds,
                "late_grace_minutes": snapshot.policy.late_grace_minutes,
                "early_checkin_minutes": snapshot.policy.early_checkin_minutes,
            }
        )

        if old_booking_id is None:
            booking_id = uuid4()
            ref_code = generate_reference_code(src_upper[:3])
            await session.execute(
                text(
                    """
                    INSERT INTO bookings (
                        id, outlet_id, reference_code, source, external_provider, external_ref,
                        party_size, service_date, scheduled_start_utc, scheduled_end_utc,
                        status, active_allocation_id, required_features, optional_preferences,
                        relaxed_preferences, service_notes, policy_snapshot, guest_display_name, version
                    ) VALUES (
                        :id, :oid, :ref, :src, :prov, :eref,
                        :psize, :sdate, :ws, :we,
                        'CONFIRMED', :aid, CAST(:req AS jsonb), CAST(:prefs AS jsonb),
                        CAST(:rel AS jsonb), :notes, CAST(:pol AS jsonb), :gname, 1
                    )
                    """
                ),
                {
                    "id": booking_id,
                    "oid": oid,
                    "ref": ref_code,
                    "src": src_upper,
                    "prov": payload.source.value,
                    "eref": payload.external_booking_id,
                    "psize": payload.party_size,
                    "sdate": local_date,
                    "ws": window.start_utc,
                    "we": window.end_utc,
                    "aid": new_alloc,
                    "req": json.dumps(payload.required_features),
                    "prefs": json.dumps(prefs),
                    "rel": json.dumps(list(best.relaxed_preferences)),
                    "notes": payload.service_notes,
                    "pol": pol_snap,
                    "gname": payload.guest_name,
                },
            )
        else:
            booking_id = old_booking_id
            ref_code = str(
                await session.scalar(
                    text("SELECT reference_code FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                    {"oid": oid, "bid": booking_id},
                )
            )
            await session.execute(
                text(
                    """
                    UPDATE bookings
                    SET party_size = :psize, service_date = :sdate,
                        scheduled_start_utc = :ws, scheduled_end_utc = :we,
                        active_allocation_id = :aid, version = version + 1, updated_at = :now
                    WHERE outlet_id = :oid AND id = :bid
                    """
                ),
                {
                    "oid": oid,
                    "bid": booking_id,
                    "psize": payload.party_size,
                    "sdate": local_date,
                    "ws": window.start_utc,
                    "we": window.end_utc,
                    "aid": new_alloc,
                    "now": now,
                },
            )

        for tid in best.table_ids:
            await session.execute(
                text(
                    """
                    INSERT INTO claims (
                        outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                    ) VALUES (
                        :oid, :aid, :tid, 'BOOKING', :bid, tstzrange(:ws, :we, '[)'), true
                    )
                    """
                ),
                {
                    "oid": oid,
                    "aid": new_alloc,
                    "tid": tid,
                    "bid": booking_id,
                    "ws": window.start_utc,
                    "we": window.end_utc,
                },
            )

        cid = existing["id"] if existing else uuid4()
        if existing is None:
            await session.execute(
                text(
                    """
                    INSERT INTO external_commitments (
                        id, outlet_id, source, external_booking_id, status,
                        booking_id, guest_name, party_size, scheduled_at,
                        is_discount_voucher_only, raw_payload, updated_at
                    ) VALUES (
                        :id, :oid, :src, :eid, 'MATCHED',
                        :bid, :gname, :psize, :sat, false, CAST(:raw AS jsonb), :now
                    )
                    """
                ),
                {
                    "id": cid,
                    "oid": oid,
                    "src": payload.source.value,
                    "eid": payload.external_booking_id,
                    "bid": booking_id,
                    "gname": payload.guest_name,
                    "psize": payload.party_size,
                    "sat": sched_utc,
                    "raw": json.dumps(payload.raw_payload, default=str),
                    "now": now,
                },
            )
        else:
            await session.execute(
                text(
                    """
                    UPDATE external_commitments
                    SET status = 'MATCHED', booking_id = :bid, conflict_window_utc = NULL,
                        conflict_reason = NULL, interval_paused_until = NULL, updated_at = :now
                    WHERE outlet_id = :oid AND id = :cid
                    """
                ),
                {"oid": oid, "cid": cid, "bid": booking_id, "now": now},
            )

        rev += 1
        await record_event(
            session,
            outlet_id=oid,
            revision=rev,
            actor=cmd_actor,
            source=payload.source.value,
            action="EXTERNAL_BOOKING_MATCHED",
            entity_type="EXTERNAL_COMMITMENT",
            entity_id=cid,
            reason=f"Matched {ref_code} to {', '.join(best.labels)}",
            occurred_at=now,
        )
        return CommandOutcome(
            status_code=201 if existing is None else 200,
            body={
                "commitment_id": str(cid),
                "booking_id": str(booking_id),
                "reference_code": ref_code,
                "source": payload.source.value,
                "status": "MATCHED",
                "table_labels": list(best.labels),
            },
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=oid,
        actor=cmd_actor,
        operation=f"aggregator_ingest:{payload.source.value}",
        idempotency_key=key,
        target_id=payload.external_booking_id,
        expected_version=None,
        payload=payload.model_dump(mode="json"),
        handler=_handle,
        on_commit_notify=notify_outlet_revision,
    )


async def list_external_commitments(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> list[dict[str, Any]]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        rows = (
            await session.execute(
                text(
                    """
                    SELECT id, source, external_booking_id, status, booking_id,
                           guest_name, party_size, scheduled_at,
                           is_discount_voucher_only, conflict_reason,
                           interval_paused_until, resolved_by, resolution_note, updated_at
                    FROM external_commitments
                    WHERE outlet_id = :oid
                    ORDER BY CASE WHEN status = 'NEEDS_REVIEW' THEN 0 ELSE 1 END, scheduled_at DESC
                    LIMIT 50
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "source": r["source"],
            "external_booking_id": r["external_booking_id"],
            "status": r["status"],
            "booking_id": str(r["booking_id"]) if r["booking_id"] else None,
            "guest_name": r["guest_name"],
            "party_size": int(r["party_size"]),
            "scheduled_at": r["scheduled_at"].isoformat(),
            "is_discount_voucher_only": bool(r["is_discount_voucher_only"]),
            "conflict_reason": r["conflict_reason"],
            "interval_paused_until": r["interval_paused_until"].isoformat() if r["interval_paused_until"] else None,
            "resolved_by": r["resolved_by"],
            "resolution_note": r["resolution_note"],
        }
        for r in rows
    ]


async def resolve_external_commitment(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    commitment_id: UUID,
    actor: Actor,
    resolution_action: str,
    resolution_note: str,
    idempotency_key: str,
) -> CommandOutcome:
    """Resolve a NEEDS_REVIEW external commitment, lifting the interval pause once cleared."""
    if not resolution_note.strip():
        raise AppError(422, "REASON_REQUIRED", "Resolution note is required.")

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        await verify_staff_membership(s, a, o, min_role="host")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        row = (
            await session.execute(
                text("SELECT * FROM external_commitments WHERE outlet_id = :oid AND id = :cid"),
                {"oid": outlet_id, "cid": commitment_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "COMMITMENT_NOT_FOUND", "External commitment not found.")
        if row["status"] == "RESOLVED":
            return CommandOutcome(
                status_code=200,
                body={"commitment_id": str(commitment_id), "status": "RESOLVED"},
                new_revision=ctx.revision,
            )

        await session.execute(
            text(
                """
                UPDATE external_commitments
                SET status = 'RESOLVED',
                    conflict_window_utc = NULL,
                    interval_paused_until = NULL,
                    resolved_by = :by,
                    resolution_note = :note,
                    updated_at = :now
                WHERE outlet_id = :oid AND id = :cid
                """
            ),
            {
                "oid": outlet_id,
                "cid": commitment_id,
                "by": actor.user_id,
                "note": f"{resolution_action}: {resolution_note.strip()}",
                "now": ctx.now_utc,
            },
        )
        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source="host",
            action="EXTERNAL_CONFLICT_RESOLVED",
            entity_type="EXTERNAL_COMMITMENT",
            entity_id=commitment_id,
            reason=resolution_note.strip(),
            occurred_at=ctx.now_utc,
            metadata={"resolution_action": resolution_action},
        )
        return CommandOutcome(
            status_code=200,
            body={
                "commitment_id": str(commitment_id),
                "status": "RESOLVED",
                "interval_pause_lifted": True,
                "resolution_action": resolution_action,
            },
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation="resolve_external_commitment",
        idempotency_key=idempotency_key,
        target_id=str(commitment_id),
        expected_version=None,
        payload={"resolution_action": resolution_action, "resolution_note": resolution_note},
        handler=_handle,
        recheck_auth=_recheck,
        on_commit_notify=notify_outlet_revision,
    )
