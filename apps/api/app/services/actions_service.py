from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.sse import notify_outlet_revision
from app.core.clock import Clock
from app.core.errors import AppError
from app.core.security import generate_reference_code
from app.domain.planner import (
    OutletSnapshot,
    TableSpec,
    TimeInterval,
    build_planning_window,
    evaluate_candidates,
)
from app.services.booking_service import verify_staff_membership
from app.services.queue_enforcement import enforce_queue_priority
from app.services.r4_actions import (
    handle_cancel_staff_booking,
    handle_mark_arrived_left,
    handle_modify_staff_booking,
    handle_queue_acknowledge,
    handle_queue_escalate,
    handle_queue_update,
    handle_reopen_closure,
    handle_seat_combination,
    handle_staff_join_queue,
    withdraw_offer,
)
from app.services.r6_coordination import create_service_task_in_tx
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    assert_booking_version,
    execute_capacity_command,
    load_outlet_snapshot,
    record_event,
)
from app.worker.runner import schedule_wait_recompute

SERVER_ALLOWED_ACTIONS = {"update_meal_stage", "mark_departed", "reset_table", "acknowledge_notes"}
CLEANER_ALLOWED_ACTIONS = {"reset_table"}
MANAGER_REQUIRED_ACTIONS = {"emergency_closure", "reopen_closure", "resolve_exception"}
VALID_MEAL_STAGES = {
    "NEWLY_SEATED",
    "MENU_PROVIDED",
    "ORDERING",
    "ORDER_TAKEN",
    "STARTERS_SERVED",
    "DINING",
    "MAIN_SERVED",
    "DESSERT",
    "DESSERT_SERVED",
    "BILL_REQUESTED",
    "PAYMENT",
    "PAYMENT_COMPLETED",
    "FINISHING",
}

@dataclass(slots=True)
class _ActionState:
    """Shared transactional snapshot and request context for a single team action."""

    session: AsyncSession
    outlet_id: UUID
    actor: Actor
    payload: dict[str, Any]
    snapshot: OutletSnapshot
    now: datetime
    rev: int
    tbl_by_id: dict[UUID, TableSpec]
    tbl_by_label: dict[str, TableSpec]
    expected_version: int | None
    ctx: CommandContext

    def resolve_table(self, raw: str | None) -> UUID:
        if not raw:
            raise AppError(422, "MISSING_TABLE", "Table identifier is required.")
        try:
            tid = UUID(str(raw))
            if tid in self.tbl_by_id:
                return tid
        except ValueError:
            pass
        if raw.upper() in self.tbl_by_label:
            return self.tbl_by_label[raw.upper()].physical_table_id
        raise AppError(404, "TABLE_NOT_FOUND", f"Table '{raw}' not found in this outlet.")


ActionHandler = Callable[[_ActionState], Awaitable[CommandOutcome]]


async def _handle_staff_booking(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    ctx = state.ctx
    if not payload.get("start_utc"):
        raise AppError(422, "VALIDATION_ERROR", "Reservation start time is required.")
    try:
        start_utc = datetime.fromisoformat(str(payload["start_utc"])).astimezone(UTC)
    except ValueError as exc:
        raise AppError(422, "VALIDATION_ERROR", "Reservation start time must be an ISO timestamp.") from exc
    party_size = int(payload["party_size"])
    req = list(payload.get("required_features") or [])
    prefs = list(payload.get("optional_preferences") or [])
    source = str(payload.get("source") or "PHONE").upper()
    if source not in {
        "PHONE",
        "EXTERNAL",
        "WEB",
        "WHATSAPP",
        "SWIGGY_DINEOUT",
        "ZOMATO",
        "DISTRICT",
    }:
        source = "PHONE"
    ext_provider = payload.get("external_provider") or (
        source.lower() if source in {"SWIGGY_DINEOUT", "ZOMATO", "DISTRICT"} else None
    )
    ext_ref = payload.get("external_ref") or payload.get("external_booking_id")
    guest_name = str(payload.get("guest_display_name") or "").strip()
    if not guest_name:
        raise AppError(422, "VALIDATION_ERROR", "Guest display name is required.")

    local_date = start_utc.astimezone(ZoneInfo(ctx.timezone)).date()
    window = build_planning_window(start_utc, snapshot.policy)
    earliest_allowed_start = now - timedelta(minutes=snapshot.policy.late_grace_minutes)
    if window.end_utc <= now or start_utc < earliest_allowed_start:
        raise AppError(
            422,
            "ELAPSED_BOOKING_WINDOW",
            "Cannot create a reservation in a past or already elapsed service window.",
        )
    plan = evaluate_candidates(
        snapshot,
        party_size=party_size,
        window=window,
        required_features=req,
        optional_preferences=prefs,
        immediate=False,
    )

    booking_id = uuid4()
    ref = generate_reference_code(ctx.outlet_code)
    contact_id: UUID | None = None
    if payload.get("contact_value"):
        contact_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                VALUES (:id, :oid, :name, :m, :v)
                """
            ),
            {
                "id": contact_id,
                "oid": outlet_id,
                "name": guest_name,
                "m": str(payload.get("contact_method") or "phone"),
                "v": str(payload["contact_value"]),
            },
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

    # Conflicting external promise becomes NEEDS_REVIEW, NEVER a silent second confirmation
    if not plan.feasible or plan.needs_staff_review:
        if source == "EXTERNAL" and payload.get("already_promised", False):
            reason = plan.review_reason or "EXTERNAL_CONFLICT"
            await session.execute(
                text(
                    """
                    INSERT INTO bookings (
                        id, outlet_id, reference_code, source, external_provider, external_ref,
                        party_size, service_date, scheduled_start_utc, scheduled_end_utc,
                        status, required_features, optional_preferences, service_notes,
                        needs_staff_review, review_reason, policy_snapshot, contact_id,
                        guest_display_name, version
                    ) VALUES (
                        :id, :oid, :ref, 'EXTERNAL', :prov, :eref,
                        :psize, :sdate, :s, :e,
                        'NEEDS_REVIEW', CAST(:req AS jsonb), CAST(:prefs AS jsonb), :notes,
                        true, :reason, CAST(:pol AS jsonb), :cid, :name, 1
                    )
                    """
                ),
                {
                    "id": booking_id,
                    "oid": outlet_id,
                    "ref": ref,
                    "prov": ext_provider,
                    "eref": ext_ref,
                    "psize": party_size,
                    "sdate": local_date,
                    "s": window.start_utc,
                    "e": window.end_utc,
                    "req": json.dumps(req),
                    "prefs": json.dumps(prefs),
                    "notes": payload.get("service_notes"),
                    "reason": reason,
                    "pol": pol_snap,
                    "cid": contact_id,
                    "name": guest_name,
                },
            )
            rev += 1
            await record_event(
                session,
                outlet_id=outlet_id,
                revision=rev,
                actor=actor,
                source="external",
                action="EXTERNAL_CONFLICT_LOGGED",
                entity_type="BOOKING",
                entity_id=booking_id,
                reason=reason,
                occurred_at=now,
            )
            return CommandOutcome(
                status_code=202,
                body={
                    "id": str(booking_id),
                    "reference_code": ref,
                    "status": "NEEDS_REVIEW",
                    "review_reason": reason,
                },
                new_revision=rev,
            )
        raise AppError(
            409,
            "CAPACITY_CONFLICT",
            "Cannot confirm booking: no compatible table available.",
            {"reasons": [r.reason_code for r in plan.rejections]},
        )

    best = plan.feasible[0]
    alloc_id = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO bookings (
                id, outlet_id, reference_code, source, external_provider, external_ref,
                party_size, service_date, scheduled_start_utc, scheduled_end_utc,
                status, active_allocation_id, required_features, optional_preferences,
                relaxed_preferences, service_notes, policy_snapshot, contact_id,
                guest_display_name, version
            ) VALUES (
                :id, :oid, :ref, :src, :prov, :eref,
                :psize, :sdate, :s, :e,
                'CONFIRMED', :aid, CAST(:req AS jsonb), CAST(:prefs AS jsonb),
                CAST(:relaxed AS jsonb), :notes, CAST(:pol AS jsonb), :cid, :name, 1
            )
            """
        ),
        {
            "id": booking_id,
            "oid": outlet_id,
            "ref": ref,
            "src": source,
            "prov": ext_provider,
            "eref": ext_ref,
            "psize": party_size,
            "sdate": local_date,
            "s": window.start_utc,
            "e": window.end_utc,
            "aid": alloc_id,
            "req": json.dumps(req),
            "prefs": json.dumps(prefs),
            "relaxed": json.dumps(list(best.relaxed_preferences)),
            "notes": payload.get("service_notes"),
            "pol": pol_snap,
            "cid": contact_id,
            "name": guest_name,
        },
    )
    for tid in best.table_ids:
        await session.execute(
            text(
                """
                INSERT INTO claims (
                    outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                ) VALUES (
                    :oid, :aid, :tid, 'BOOKING', :bid, tstzrange(:s, :e, '[)'), true
                )
                """
            ),
            {
                "oid": outlet_id,
                "aid": alloc_id,
                "tid": tid,
                "bid": booking_id,
                "s": window.start_utc,
                "e": window.end_utc,
            },
        )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source=source.lower(),
        action="STAFF_BOOKING_CREATED",
        entity_type="BOOKING",
        entity_id=booking_id,
        reason=None,
        occurred_at=now,
        metadata={"party_size": party_size, "labels": list(best.labels)},
    )
    return CommandOutcome(
        status_code=201,
        body={
            "id": str(booking_id),
            "reference_code": ref,
            "status": "CONFIRMED",
            "table_labels": list(best.labels),
        },
        new_revision=rev,
    )


async def _handle_check_in(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    bid = UUID(str(payload["booking_id"]))
    b = (
        await session.execute(
            text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": outlet_id, "bid": bid},
        )
    ).mappings().first()
    if b is None:
        raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    assert_booking_version(b, state.expected_version, payload=payload)
    if b["status"] == "CHECKED_IN":
        return CommandOutcome(status_code=200, body={"id": str(bid), "status": "CHECKED_IN"}, new_revision=rev)
    if b["status"] != "CONFIRMED":
        raise AppError(409, "INVALID_STATE", f"Cannot check in booking in status {b['status']}.")
    earliest = b["scheduled_start_utc"].astimezone(UTC) - timedelta(
        minutes=snapshot.policy.early_checkin_minutes
    )
    if now < earliest:
        raise AppError(
            409,
            "TOO_EARLY_FOR_CHECKIN",
            f"Check-in opens {snapshot.policy.early_checkin_minutes} min before the booking.",
        )
    await session.execute(
        text(
            """
            UPDATE bookings
            SET status = 'CHECKED_IN', checked_in_at = :now, version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :bid
            """
        ),
        {"oid": outlet_id, "bid": bid, "now": now},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="BOOKING_CHECKED_IN",
        entity_type="BOOKING",
        entity_id=bid,
        reason=None,
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"id": str(bid), "status": "CHECKED_IN", "checked_in_at": now.isoformat()},
        new_revision=rev,
    )


async def _handle_mark_no_show(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    bid = UUID(str(payload["booking_id"]))
    reason = str(payload.get("reason") or "Guest did not arrive after grace period")
    b = (
        await session.execute(
            text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": outlet_id, "bid": bid},
        )
    ).mappings().first()
    if b is None:
        raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    assert_booking_version(b, state.expected_version, payload=payload)
    if b["status"] != "CONFIRMED":
        raise AppError(409, "INVALID_STATE", f"Cannot mark no-show in status {b['status']}.")
    grace_end = b["scheduled_start_utc"].astimezone(UTC) + timedelta(
        minutes=snapshot.policy.late_grace_minutes
    )
    if now < grace_end:
        raise AppError(
            409,
            "GRACE_PERIOD_ACTIVE",
            f"Cannot mark no-show before the {snapshot.policy.late_grace_minutes}-minute grace period ends.",
        )
    if b["active_allocation_id"] is not None:
        await session.execute(
            text(
                "UPDATE claims SET active = false, released_at = :now WHERE outlet_id = :oid AND allocation_id = :aid"
            ),
            {"oid": outlet_id, "aid": b["active_allocation_id"], "now": now},
        )
    await session.execute(
        text(
            """
            UPDATE bookings
            SET status = 'NO_SHOW', active_allocation_id = NULL, version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :bid
            """
        ),
        {"oid": outlet_id, "bid": bid, "now": now},
    )
    await session.execute(
        text(
            """
            INSERT INTO visits (
                id, outlet_id, visit_ref, source, booking_id, party_size, service_date,
                section_code, promised_at_utc, arrived_at, checked_in_at, seated_at,
                arrival_observed, status, disposition,
                on_time_eligible, on_time_seated
            ) VALUES (
                :vid, :oid, :vref, :src, :bid, :psize, :sdate,
                'MAIN', :prom, NULL, NULL, NULL,
                false, 'NO_SHOW', 'NO_SHOW', false, NULL
            )
            """
        ),
        {
            "vid": uuid4(),
            "oid": outlet_id,
            "vref": f"NS-{b['reference_code']}",
            "src": b["source"],
            "bid": bid,
            "psize": b["party_size"],
            "sdate": b["service_date"],
            "prom": b["scheduled_start_utc"],
        },
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="BOOKING_NO_SHOW",
        entity_type="BOOKING",
        entity_id=bid,
        reason=reason,
        occurred_at=now,
    )
    return CommandOutcome(status_code=200, body={"id": str(bid), "status": "NO_SHOW"}, new_revision=rev)


async def _handle_issue_offer(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    tbl_by_id = state.tbl_by_id
    _resolve_table = state.resolve_table
    qid = UUID(str(payload["queue_entry_id"]))
    table_id = _resolve_table(payload.get("table_id") or payload.get("table_label"))
    tbl = tbl_by_id[table_id]

    q = (
        await session.execute(
            text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
            {"oid": outlet_id, "qid": qid},
        )
    ).mappings().first()
    if q is None:
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
    if q["state"] != "WAITING":
        raise AppError(409, "INVALID_QUEUE_STATE", f"Cannot offer table to party in state {q['state']}.")

    # Enforce physical readiness, capacity, verified requirements, and full future protection window
    offer_expiry = now + timedelta(seconds=snapshot.policy.offer_ttl_seconds)
    offer_window = TimeInterval(
        start_utc=now,
        end_utc=offer_expiry + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
    )
    plan = evaluate_candidates(
        snapshot,
        party_size=int(q["party_size"]),
        window=offer_window,
        required_features=list(q["required_features"] or []),
        optional_preferences=list(q["optional_preferences"] or []),
        immediate=True,
        check_service_hours=True,
    )
    matched = next((c for c in plan.feasible if c.table_ids == (table_id,)), None)
    if matched is None:
        reasons = [r.reason_code for r in plan.rejections if r.label == tbl.label]
        raise AppError(
            409,
            "TABLE_NOT_SAFE_FOR_OFFER",
            f"Cannot offer {tbl.label}: protected, occupied, cleaning, or incompatible.",
            {"reasons": reasons or [r.reason_code for r in plan.rejections]},
        )

    rev = await enforce_queue_priority(
        session,
        snapshot=snapshot,
        outlet_id=outlet_id,
        actor=actor,
        now=now,
        revision=rev,
        window=offer_window,
        chosen_table_ids=(table_id,),
        chosen_labels=(tbl.label,),
        target_queue_id=qid,
        target_joined_at=q["joined_at"],
        payload=payload,
    )

    offer_id = uuid4()
    alloc_id = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO claims (
                outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
            ) VALUES (
                :oid, :aid, :tid, 'OFFER', :off_id, tstzrange(:s, :e, '[)'), true
            )
            """
        ),
        {
            "oid": outlet_id,
            "aid": alloc_id,
            "tid": table_id,
            "off_id": offer_id,
            "s": offer_window.start_utc,
            "e": offer_window.end_utc,
        },
    )
    await session.execute(
        text(
            """
            INSERT INTO offers (
                id, outlet_id, queue_entry_id, allocation_id, table_ids,
                status, issued_at, expires_at, issued_by
            ) VALUES (
                :id, :oid, :qid, :aid, CAST(:tids AS jsonb),
                'ACTIVE', :now, :exp, :by
            )
            """
        ),
        {
            "id": offer_id,
            "oid": outlet_id,
            "qid": qid,
            "aid": alloc_id,
            "tids": json.dumps([str(table_id)]),
            "now": now,
            "exp": offer_expiry,
            "by": actor.user_id,
        },
    )
    await session.execute(
        text(
            """
            UPDATE queue_entries
            SET state = 'OFFERED',
                active_offer_id = :off_id,
                estimate_status = 'READY_OFFERED',
                explanation_text = :expl,
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :qid
            """
        ),
        {
            "oid": outlet_id,
            "qid": qid,
            "off_id": offer_id,
            "expl": f"Table ready! Offer valid for {snapshot.policy.offer_ttl_seconds // 60} min.",
            "now": now,
        },
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="OFFER_ISSUED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason=f"OFFERED_{tbl.label}",
        occurred_at=now,
        metadata={"offer_id": str(offer_id), "table_label": tbl.label},
    )
    from app.services.queue_fairness import record_eligible_skips

    rev, _ = await record_eligible_skips(
        session,
        snapshot=snapshot,
        outlet_id=outlet_id,
        actor=actor,
        now=now,
        revision=rev,
        seated_queue_id=qid,
        table_ids=(table_id,),
        table_labels=(tbl.label,),
    )
    return CommandOutcome(
        status_code=201,
        body={
            "offer_id": str(offer_id),
            "queue_entry_id": str(qid),
            "table_label": tbl.label,
            "expires_at": offer_expiry.isoformat(),
            "status": "ACTIVE",
        },
        new_revision=rev,
    )


async def _handle_seat_booking(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    tbl_by_id = state.tbl_by_id
    _resolve_table = state.resolve_table
    bid = UUID(str(payload["booking_id"]))
    b = (
        await session.execute(
            text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": outlet_id, "bid": bid},
        )
    ).mappings().first()
    if b is None:
        raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    assert_booking_version(b, state.expected_version, payload=payload)
    if b["status"] not in {"CHECKED_IN", "CONFIRMED"}:
        raise AppError(409, "INVALID_STATE", f"Cannot seat booking in status {b['status']}.")

    if now < b["scheduled_start_utc"] - timedelta(minutes=snapshot.policy.early_checkin_minutes):
        raise AppError(409, "TOO_EARLY_FOR_CHECKIN", "The check-in window has not opened yet.")

    requested_tid = _resolve_table(payload["table_id"]) if payload.get("table_id") else None
    seat_window = TimeInterval(
        start_utc=now,
        end_utc=now + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
    )
    exclude = (
        frozenset({b["active_allocation_id"]})
        if b["active_allocation_id"] is not None
        else frozenset()
    )
    plan = evaluate_candidates(
        snapshot,
        party_size=int(b["party_size"]),
        window=seat_window,
        required_features=list(b["required_features"] or []),
        optional_preferences=list(b["optional_preferences"] or []),
        immediate=True,
        exclude_allocation_ids=exclude,
        check_service_hours=True,
    )
    chosen = (
        next((c for c in plan.feasible if c.table_ids == (requested_tid,)), None)
        if requested_tid is not None
        else (plan.feasible[0] if plan.feasible else None)
    )
    if chosen is None:
        raise AppError(
            409,
            "TABLE_NOT_READY_OR_INCOMPATIBLE",
            "Requested table is not ready, incompatible with verified requirements, or conflicts with another claim.",
            {"reasons": [r.reason_code for r in plan.rejections]},
        )

    if b["active_allocation_id"] is not None:
        await session.execute(
            text(
                "UPDATE claims SET active = false, released_at = :now WHERE outlet_id = :oid AND allocation_id = :aid"
            ),
            {"oid": outlet_id, "aid": b["active_allocation_id"], "now": now},
        )

    # Separate observed arrival from promised time; never fabricate check-in or 0-min delay.
    sched = b["scheduled_start_utc"].astimezone(UTC)
    grace_end = sched + timedelta(minutes=snapshot.policy.late_grace_minutes)
    has_observed_arrival = b["checked_in_at"] is not None
    schedule_lateness = max(0, int((now - sched).total_seconds() // 60))

    arrived_val: datetime | None = (
        b["checked_in_at"].astimezone(UTC) if has_observed_arrival else None
    )
    guest_lateness: int | None = None
    post_arrival_wait: int | None = None
    delay_min: int | None = None
    on_time_elig = False
    on_time_ok: bool | None = None

    if arrived_val is not None:
        guest_lateness = max(0, int((arrived_val - sched).total_seconds() // 60))
        post_arrival_wait = max(0, int((now - arrived_val).total_seconds() // 60))
        ref_time = max(sched, arrived_val)
        delay_min = max(0, int((now - ref_time).total_seconds() // 60))
        on_time_elig = arrived_val <= grace_end
        on_time_ok = (delay_min <= 10) if on_time_elig else None

    primary_tid = chosen.table_ids[0]
    primary_tbl = tbl_by_id[primary_tid]
    visit_id = uuid4()
    alloc_id = uuid4()
    session_id = uuid4()

    await session.execute(
        text(
            """
            INSERT INTO visits (
                id, outlet_id, visit_ref, source, booking_id, party_size, service_date,
                section_code, promised_at_utc, arrived_at, checked_in_at, seated_at,
                arrival_observed, guest_lateness_minutes, post_arrival_wait_minutes,
                schedule_lateness_minutes, status, disposition,
                reservation_delay_minutes, on_time_eligible, on_time_seated
            ) VALUES (
                :vid, :oid, :vref, :src, :bid, :psize, :sdate,
                :sec, :prom, :arr, :ci, :now,
                :obs, :glate, :pwait,
                :slate, 'SEATED', 'SEATED',
                :delay, :elig, :ok
            )
            """
        ),
        {
            "vid": visit_id,
            "oid": outlet_id,
            "vref": f"V-{b['reference_code']}",
            "src": b["source"],
            "bid": bid,
            "psize": b["party_size"],
            "sdate": b["service_date"],
            "sec": primary_tbl.section_code,
            "prom": sched,
            "arr": arrived_val,
            "ci": arrived_val,
            "now": now,
            "obs": has_observed_arrival,
            "glate": guest_lateness,
            "pwait": post_arrival_wait,
            "slate": schedule_lateness,
            "delay": delay_min,
            "elig": on_time_elig,
            "ok": on_time_ok,
        },
    )
    for tid in chosen.table_ids:
        comp_tbl = tbl_by_id[tid]
        comp_sid = session_id if tid == primary_tid else uuid4()
        await session.execute(
            text(
                """
                INSERT INTO table_sessions (
                    id, outlet_id, table_id, visit_id, booking_id, party_size, section_code,
                    meal_stage, seated_at,
                    expected_ready_low_utc, expected_ready_utc, expected_ready_high_utc,
                    service_notes, notes_acknowledged_at, notes_acknowledged_by, version
                ) VALUES (
                    :sid, :oid, :tid, :vid, :bid, :psize, :sec,
                    'NEWLY_SEATED', :now,
                    :low, :exp, :high,
                    :notes, :nack_at, :nack_by, 1
                )
                """
            ),
            {
                "sid": comp_sid,
                "oid": outlet_id,
                "tid": tid,
                "vid": visit_id,
                "bid": bid,
                "psize": b["party_size"],
                "sec": comp_tbl.section_code,
                "now": now,
                "low": now + timedelta(minutes=max(10, snapshot.policy.dining_minutes - 5)),
                "exp": seat_window.end_utc,
                "high": seat_window.end_utc + timedelta(minutes=10),
                "notes": b["service_notes"],
                "nack_at": b["notes_acknowledged_at"],
                "nack_by": b["notes_acknowledged_by"],
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO claims (
                    outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                ) VALUES (
                    :oid, :aid, :tid, 'VISIT', :sid, tstzrange(:s, :e, '[)'), true
                )
                """
            ),
            {
                "oid": outlet_id,
                "aid": alloc_id,
                "tid": tid,
                "sid": comp_sid,
                "s": seat_window.start_utc,
                "e": seat_window.end_utc,
            },
        )
    await session.execute(
        text(
            """
            UPDATE bookings
            SET status = 'SEATED',
                active_allocation_id = :aid,
                seated_at = :now,
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :bid
            """
        ),
        {"oid": outlet_id, "bid": bid, "aid": alloc_id, "now": now},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="BOOKING_SEATED",
        entity_type="BOOKING",
        entity_id=bid,
        reason=None,
        occurred_at=now,
        metadata={
            "table_label": primary_tbl.label,
            "delay_minutes": delay_min,
            "schedule_lateness_minutes": schedule_lateness,
            "arrival_observed": has_observed_arrival,
        },
    )
    return CommandOutcome(
        status_code=200,
        body={
            "booking_id": str(bid),
            "session_id": str(session_id),
            "visit_id": str(visit_id),
            "table_label": primary_tbl.label,
            "reservation_delay_minutes": delay_min,
            "schedule_lateness_minutes": schedule_lateness,
            "arrival_observed": has_observed_arrival,
            "status": "SEATED",
        },
        new_revision=rev,
    )


async def _handle_seat_queue(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    tbl_by_id = state.tbl_by_id
    ctx = state.ctx
    _resolve_table = state.resolve_table
    qid = UUID(str(payload["queue_entry_id"]))
    q = (
        await session.execute(
            text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
            {"oid": outlet_id, "qid": qid},
        )
    ).mappings().first()
    if q is None:
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
    if q["state"] in {"SEATED", "COMPLETED"}:
        raise AppError(409, "ALREADY_SEATED", "This party is already seated; offer cannot be reused.")

    if q["state"] not in {"WAITING", "OFFERED"}:
        raise AppError(409, "INVALID_QUEUE_STATE", "Refresh the waitlist before seating.")
    exclude_ids: frozenset[UUID] = frozenset()
    offer_row = None
    if q["active_offer_id"] is not None:
        offer_row = (
            await session.execute(
                text("SELECT * FROM offers WHERE outlet_id = :oid AND id = :off_id"),
                {"oid": outlet_id, "off_id": q["active_offer_id"]},
            )
        ).mappings().first()
        if offer_row is not None and offer_row["status"] in {"ACTIVE", "ACKNOWLEDGED"}:
            exclude_ids = frozenset({offer_row["allocation_id"]})

    if q["state"] == "OFFERED" and (
        not offer_row or not exclude_ids or offer_row["expires_at"] <= now
        or offer_row["queue_entry_id"] != qid
    ):
        raise AppError(409, "OFFER_CHANGED", "This offer is no longer valid. Refresh the waitlist.")
    if q["state"] == "WAITING" and q["active_offer_id"] is not None:
        raise AppError(409, "OFFER_CHANGED", "Review the previous offer before seating.")
    target_tid = (
        _resolve_table(payload["table_id"])
        if payload.get("table_id")
        else (
            UUID(str(offer_row["table_ids"][0]))
            if offer_row is not None and offer_row["table_ids"]
            else None
        )
    )
    if offer_row and [str(target_tid)] != list(offer_row["table_ids"]):
        raise AppError(409, "OFFER_CHANGED", "Confirm the offered table or withdraw the offer.")
    seat_window = TimeInterval(
        start_utc=now,
        end_utc=now + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
    )
    plan = evaluate_candidates(
        snapshot,
        party_size=int(q["party_size"]),
        window=seat_window,
        required_features=list(q["required_features"] or []),
        optional_preferences=list(q["optional_preferences"] or []),
        immediate=True,
        exclude_allocation_ids=exclude_ids,
        check_service_hours=True,
    )
    chosen = (
        next((c for c in plan.feasible if c.table_ids == (target_tid,)), None)
        if target_tid is not None
        else (plan.feasible[0] if plan.feasible else None)
    )
    if chosen is None:
        raise AppError(
            409,
            "TABLE_NOT_SAFE_TO_SEAT",
            "Cannot seat party here: table is protected, occupied, cleaning, or incompatible.",
            {"reasons": [r.reason_code for r in plan.rejections]},
        )

    if offer_row is None:
        rev = await enforce_queue_priority(
            session,
            snapshot=snapshot,
            outlet_id=outlet_id,
            actor=actor,
            now=now,
            revision=rev,
            window=seat_window,
            chosen_table_ids=tuple(chosen.table_ids),
            chosen_labels=tuple(chosen.labels),
            target_queue_id=qid,
            target_joined_at=q["joined_at"],
            payload=payload,
            exclude_allocation_ids=exclude_ids,
        )

    if offer_row is not None:
        await session.execute(
            text(
                "UPDATE claims SET active = false, released_at = :now WHERE outlet_id = :oid AND allocation_id = :aid"
            ),
            {"oid": outlet_id, "aid": offer_row["allocation_id"], "now": now},
        )
        await session.execute(
            text("UPDATE offers SET status = 'SEATED', closed_at = :now WHERE outlet_id = :oid AND id = :oid2"),
            {"oid": outlet_id, "oid2": offer_row["id"], "now": now},
        )

    primary_tid = chosen.table_ids[0]
    primary_tbl = tbl_by_id[primary_tid]
    wait_min = max(0, int((now - q["joined_at"].astimezone(UTC)).total_seconds() // 60))
    visit_id = uuid4()
    alloc_id = uuid4()
    session_id = uuid4()
    local_date = now.astimezone(ZoneInfo(ctx.timezone)).date()

    await session.execute(
        text(
            """
            INSERT INTO visits (
                id, outlet_id, visit_ref, source, queue_entry_id, party_size, service_date,
                section_code, arrived_at, seated_at, arrival_observed, status, disposition, wait_minutes
            ) VALUES (
                :vid, :oid, :vref, 'WALK_IN', :qid, :psize, :sdate,
                :sec, :arr, :now, true, 'SEATED', 'SEATED', :wait
            )
            """
        ),
        {
            "vid": visit_id,
            "oid": outlet_id,
            "vref": f"V-{q['reference_code']}",
            "qid": qid,
            "psize": q["party_size"],
            "sdate": local_date,
            "sec": primary_tbl.section_code,
            "arr": q["joined_at"],
            "now": now,
            "wait": wait_min,
        },
    )
    for tid in chosen.table_ids:
        comp_tbl = tbl_by_id[tid]
        comp_sid = session_id if tid == primary_tid else uuid4()
        await session.execute(
            text(
                """
                INSERT INTO table_sessions (
                    id, outlet_id, table_id, visit_id, party_size, section_code,
                    meal_stage, seated_at,
                    expected_ready_low_utc, expected_ready_utc, expected_ready_high_utc,
                    service_notes, version
                ) VALUES (
                    :sid, :oid, :tid, :vid, :psize, :sec,
                    'NEWLY_SEATED', :now,
                    :low, :exp, :high,
                    :notes, 1
                )
                """
            ),
            {
                "sid": comp_sid,
                "oid": outlet_id,
                "tid": tid,
                "vid": visit_id,
                "psize": q["party_size"],
                "sec": comp_tbl.section_code,
                "now": now,
                "low": now + timedelta(minutes=max(10, snapshot.policy.dining_minutes - 5)),
                "exp": seat_window.end_utc,
                "high": seat_window.end_utc + timedelta(minutes=10),
                "notes": q["service_notes"],
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO claims (
                    outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                ) VALUES (
                    :oid, :aid, :tid, 'VISIT', :sid, tstzrange(:s, :e, '[)'), true
                )
                """
            ),
            {
                "oid": outlet_id,
                "aid": alloc_id,
                "tid": tid,
                "sid": comp_sid,
                "s": seat_window.start_utc,
                "e": seat_window.end_utc,
            },
        )
    await session.execute(
        text(
            """
            UPDATE queue_entries
            SET state = 'SEATED',
                active_offer_id = NULL,
                estimate_status = 'SEATED',
                seated_at = :now,
                wait_low_minutes = 0,
                wait_high_minutes = 0,
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :qid
            """
        ),
        {"oid": outlet_id, "qid": qid, "now": now},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="QUEUE_SEATED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason=None,
        occurred_at=now,
        metadata={"table_label": primary_tbl.label, "wait_minutes": wait_min},
    )
    from app.services.queue_fairness import record_eligible_skips

    rev, _ = await record_eligible_skips(
        session,
        snapshot=snapshot,
        outlet_id=outlet_id,
        actor=actor,
        now=now,
        revision=rev,
        seated_queue_id=qid,
        table_ids=tuple(chosen.table_ids),
        table_labels=tuple(chosen.labels),
    )
    return CommandOutcome(
        status_code=200,
        body={
            "queue_entry_id": str(qid),
            "session_id": str(session_id),
            "visit_id": str(visit_id),
            "table_label": primary_tbl.label,
            "wait_minutes": wait_min,
            "status": "SEATED",
        },
        new_revision=rev,
    )


async def _handle_seat_walkin(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    tbl_by_id = state.tbl_by_id
    ctx = state.ctx
    _resolve_table = state.resolve_table
    table_id = _resolve_table(payload.get("table_id") or payload.get("table_label"))
    party_size = int(payload["party_size"])
    req = list(payload.get("required_features") or [])
    seat_window = TimeInterval(
        start_utc=now,
        end_utc=now + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
    )
    plan = evaluate_candidates(
        snapshot,
        party_size=party_size,
        window=seat_window,
        required_features=req,
        immediate=True,
        check_service_hours=True,
    )
    chosen = next((c for c in plan.feasible if c.table_ids == (table_id,)), None)
    if chosen is None:
        raise AppError(
            409,
            "TABLE_NOT_SAFE_TO_SEAT",
            "Cannot seat walk-in here: table is protected, occupied, cleaning, or incompatible.",
            {"reasons": [r.reason_code for r in plan.rejections]},
        )
    tbl = tbl_by_id[table_id]
    rev = await enforce_queue_priority(
        session,
        snapshot=snapshot,
        outlet_id=outlet_id,
        actor=actor,
        now=now,
        revision=rev,
        window=seat_window,
        chosen_table_ids=(table_id,),
        chosen_labels=(tbl.label,),
        target_queue_id=None,
        target_joined_at=None,
        payload=payload,
    )
    visit_id = uuid4()
    alloc_id = uuid4()
    session_id = uuid4()
    vref = f"W-{generate_reference_code(ctx.outlet_code)}"
    local_date = now.astimezone(ZoneInfo(ctx.timezone)).date()
    await session.execute(
        text(
            """
            INSERT INTO visits (
                id, outlet_id, visit_ref, source, party_size, service_date,
                section_code, arrived_at, seated_at, arrival_observed, status, disposition, wait_minutes
            ) VALUES (
                :vid, :oid, :vref, 'WALK_IN', :psize, :sdate,
                :sec, :now, :now, true, 'SEATED', 'SEATED', 0
            )
            """
        ),
        {
            "vid": visit_id,
            "oid": outlet_id,
            "vref": vref,
            "psize": party_size,
            "sdate": local_date,
            "sec": tbl.section_code,
            "now": now,
        },
    )
    await session.execute(
        text(
            """
            INSERT INTO table_sessions (
                id, outlet_id, table_id, visit_id, party_size, section_code,
                meal_stage, seated_at, expected_ready_low_utc, expected_ready_utc, expected_ready_high_utc,
                service_notes, version
            ) VALUES (
                :sid, :oid, :tid, :vid, :psize, :sec,
                'NEWLY_SEATED', :now, :low, :exp, :high, :notes, 1
            )
            """
        ),
        {
            "sid": session_id,
            "oid": outlet_id,
            "tid": table_id,
            "vid": visit_id,
            "psize": party_size,
            "sec": tbl.section_code,
            "now": now,
            "low": now + timedelta(minutes=max(10, snapshot.policy.dining_minutes - 5)),
            "exp": seat_window.end_utc,
            "high": seat_window.end_utc + timedelta(minutes=10),
            "notes": payload.get("service_notes"),
        },
    )
    await session.execute(
        text(
            """
            INSERT INTO claims (
                outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
            ) VALUES (
                :oid, :aid, :tid, 'VISIT', :sid, tstzrange(:s, :e, '[)'), true
            )
            """
        ),
        {
            "oid": outlet_id,
            "aid": alloc_id,
            "tid": table_id,
            "sid": session_id,
            "s": seat_window.start_utc,
            "e": seat_window.end_utc,
        },
    )
    await create_service_task_in_tx(
        session,
        outlet_id=outlet_id,
        section_code=tbl.section_code,
        table_id=table_id,
        session_id=session_id,
        visit_id=visit_id,
        task_type="NEW_GUESTS_SEATED",
        title=f"Greet new guests at {tbl.label} ({party_size}p)",
        notes=payload.get("service_notes"),
        priority="HIGH",
        created_by=actor.user_id,
        dedup_key=f"seated:{session_id}",
        due_at_utc=now + timedelta(minutes=3),
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="WALKIN_SEATED",
        entity_type="TABLE_SESSION",
        entity_id=session_id,
        reason=None,
        occurred_at=now,
    )
    from app.services.queue_fairness import record_eligible_skips

    rev, _ = await record_eligible_skips(
        session,
        snapshot=snapshot,
        outlet_id=outlet_id,
        actor=actor,
        now=now,
        revision=rev,
        seated_queue_id=None,
        table_ids=(table_id,),
        table_labels=(tbl.label,),
    )
    return CommandOutcome(
        status_code=201,
        body={"session_id": str(session_id), "visit_id": str(visit_id), "table_label": tbl.label},
        new_revision=rev,
    )


async def _handle_update_meal_stage(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    now = state.now
    rev = state.rev
    expected_version = state.expected_version
    sid = UUID(str(payload["session_id"]))
    stage = str(payload["meal_stage"]).upper()
    if stage == "CLEANING":
        raise AppError(
            422,
            "DEPARTURE_REQUIRED",
            "Use mark_departed to move a table into cleaning after guests leave.",
        )
    if stage not in VALID_MEAL_STAGES:
        raise AppError(422, "INVALID_MEAL_STAGE", f"Unknown meal stage '{stage}'.")
    sess = (
        await session.execute(
            text("SELECT * FROM table_sessions WHERE outlet_id = :oid AND id = :sid AND reset_at IS NULL"),
            {"oid": outlet_id, "sid": sid},
        )
    ).mappings().first()
    if sess is None:
        raise AppError(404, "SESSION_NOT_FOUND", "Active table session not found.")
    if sess["departed_at"] is not None or sess["meal_stage"] == "CLEANING":
        raise AppError(409, "TABLE_CLEANING", "Cannot change meal stage while table is cleaning.")
    if expected_version is not None and int(sess["version"]) != expected_version:
        raise AppError(409, "VERSION_CONFLICT", "Table session was updated elsewhere.")

    prev_stage = str(sess["meal_stage"])
    correction_reason = str(payload.get("correction_reason") or "").strip() or None
    await session.execute(
        text(
            """
            UPDATE table_sessions
            SET meal_stage = :stage,
                stage_updated_at = :now,
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :sid
            """
        ),
        {"oid": outlet_id, "sid": sid, "stage": stage, "now": now},
    )
    if stage == "BILL_REQUESTED":
        await create_service_task_in_tx(
            session,
            outlet_id=outlet_id,
            section_code=str(sess["section_code"]),
            table_id=sess["table_id"],
            session_id=sid,
            visit_id=sess["visit_id"],
            task_type="BILL_REQUESTED",
            title=f"Bill requested ({sess['party_size']}p)",
            priority="HIGH",
            created_by=actor.user_id,
            dedup_key=f"bill:{sid}",
            due_at_utc=now + timedelta(minutes=5),
        )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source=actor.role,
        action="MEAL_STAGE_UPDATED",
        entity_type="TABLE_SESSION",
        entity_id=sid,
        reason=correction_reason or stage,
        occurred_at=now,
        metadata={"previous_stage": prev_stage, "new_stage": stage},
    )
    return CommandOutcome(
        status_code=200,
        body={
            "session_id": str(sid),
            "meal_stage": stage,
            "previous_stage": prev_stage,
            "stage_updated_at": now.isoformat(),
            "reset_at": None,
            "table_ready": False,
        },
        new_revision=rev,
    )


async def _handle_acknowledge_notes(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    now = state.now
    rev = state.rev
    sid = UUID(str(payload["session_id"]))
    sess = (
        await session.execute(
            text("SELECT * FROM table_sessions WHERE outlet_id = :oid AND id = :sid AND reset_at IS NULL"),
            {"oid": outlet_id, "sid": sid},
        )
    ).mappings().first()
    if sess is None:
        raise AppError(404, "SESSION_NOT_FOUND", "Active table session not found.")
    await session.execute(
        text(
            """
            UPDATE table_sessions
            SET notes_acknowledged_at = :now, notes_acknowledged_by = :by,
                version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :sid
            """
        ),
        {"oid": outlet_id, "sid": sid, "now": now, "by": actor.user_id},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source=actor.role,
        action="NOTES_ACKNOWLEDGED",
        entity_type="TABLE_SESSION",
        entity_id=sid,
        reason="Service/allergy note acknowledged",
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"session_id": str(sid), "notes_acknowledged": True},
        new_revision=rev,
    )


async def _handle_mark_departed(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    sid = UUID(str(payload["session_id"]))
    sess = (
        await session.execute(
            text("SELECT * FROM table_sessions WHERE outlet_id = :oid AND id = :sid AND reset_at IS NULL"),
            {"oid": outlet_id, "sid": sid},
        )
    ).mappings().first()
    if sess is None:
        raise AppError(404, "SESSION_NOT_FOUND", "Active table session not found.")
    if sess["departed_at"] is not None:
        return CommandOutcome(
            status_code=200,
            body={"session_id": str(sid), "physical_state": "CLEANING"},
            new_revision=rev,
        )
    await session.execute(
        text(
            """
            UPDATE table_sessions
            SET meal_stage = 'CLEANING',
                departed_at = :now,
                expected_ready_low_utc = :clean_end,
                expected_ready_utc = :clean_end,
                expected_ready_high_utc = :clean_high,
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :sid
            """
        ),
        {
            "oid": outlet_id,
            "sid": sid,
            "now": now,
            "clean_end": now + timedelta(minutes=snapshot.policy.reset_minutes),
            "clean_high": now + timedelta(minutes=snapshot.policy.reset_minutes + 5),
        },
    )
    remaining_diners = 0
    if sess["visit_id"] is not None:
        remaining_diners = int(
            await session.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM table_sessions
                    WHERE outlet_id = :oid
                      AND visit_id = :vid
                      AND id <> :sid
                      AND reset_at IS NULL
                      AND departed_at IS NULL
                      AND meal_stage <> 'CLEANING'
                    """
                ),
                {"oid": outlet_id, "vid": sess["visit_id"], "sid": sid},
            )
            or 0
        )
        if remaining_diners == 0:
            await session.execute(
                text(
                    """
                    UPDATE visits
                    SET departed_at = COALESCE(departed_at, :now)
                    WHERE outlet_id = :oid AND id = :vid
                    """
                ),
                {"oid": outlet_id, "vid": sess["visit_id"], "now": now},
            )
    if sess["booking_id"] is not None and remaining_diners == 0:
        await session.execute(
            text(
                """
                UPDATE bookings
                SET status = 'COMPLETED', completed_at = :now, version = version + 1
                WHERE outlet_id = :oid AND id = :bid
                """
            ),
            {"oid": outlet_id, "bid": sess["booking_id"], "now": now},
        )
    tlabel = await session.scalar(
        text("SELECT label FROM physical_tables WHERE outlet_id = :oid AND id = :pid"),
        {"oid": outlet_id, "pid": sess["table_id"]},
    )
    await create_service_task_in_tx(
        session,
        outlet_id=outlet_id,
        section_code=str(sess["section_code"]),
        table_id=sess["table_id"],
        session_id=sid,
        visit_id=sess["visit_id"],
        task_type="TABLE_CLEANING",
        title=f"Clean and reset {tlabel or 'table'}",
        notes="Guests departed; clean and confirm ready.",
        priority="HIGH",
        created_by=actor.user_id,
        dedup_key=f"clean:{sid}",
        due_at_utc=now + timedelta(minutes=snapshot.policy.reset_minutes),
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source=actor.role,
        action="PARTY_DEPARTED",
        entity_type="TABLE_SESSION",
        entity_id=sid,
        reason="Table moved to CLEANING",
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"session_id": str(sid), "physical_state": "CLEANING"},
        new_revision=rev,
    )


async def _handle_reset_table(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    now = state.now
    rev = state.rev
    sid = UUID(str(payload["session_id"]))
    sess = (
        await session.execute(
            text("SELECT * FROM table_sessions WHERE outlet_id = :oid AND id = :sid AND reset_at IS NULL"),
            {"oid": outlet_id, "sid": sid},
        )
    ).mappings().first()
    if sess is None:
        raise AppError(404, "SESSION_NOT_FOUND", "Active table session not found.")
    if sess["departed_at"] is None and sess["meal_stage"] != "CLEANING":
        raise AppError(
            409,
            "TABLE_STILL_OCCUPIED",
            "Cannot reset a table while guests are still seated. Record departure first.",
        )
    await session.execute(
        text(
            """
            UPDATE table_sessions
            SET reset_at = :now,
                departed_at = COALESCE(departed_at, :now),
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :sid
            """
        ),
        {"oid": outlet_id, "sid": sid, "now": now},
    )
    await session.execute(
        text(
            """
            UPDATE claims
            SET active = false, released_at = :now
            WHERE outlet_id = :oid AND owner_type = 'VISIT' AND owner_id = :sid AND active = true
            """
        ),
        {"oid": outlet_id, "sid": sid, "now": now},
    )
    if sess["visit_id"] is not None:
        remaining_diners = await session.scalar(
            text(
                """
                SELECT count(*)
                FROM table_sessions
                WHERE outlet_id = :oid
                  AND visit_id = :vid
                  AND reset_at IS NULL
                  AND departed_at IS NULL
                  AND meal_stage <> 'CLEANING'
                """
            ),
            {"oid": outlet_id, "vid": sess["visit_id"]},
        )
        if int(remaining_diners or 0) == 0:
            still_open = await session.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM table_sessions
                    WHERE outlet_id = :oid AND visit_id = :vid AND reset_at IS NULL
                    """
                ),
                {"oid": outlet_id, "vid": sess["visit_id"]},
            )
            if int(still_open or 0) == 0:
                await session.execute(
                    text(
                        """
                        UPDATE visits
                        SET departed_at = COALESCE(departed_at, :now),
                            completed_at = COALESCE(completed_at, :now),
                            status = 'COMPLETED'
                        WHERE outlet_id = :oid AND id = :vid
                        """
                    ),
                    {"oid": outlet_id, "vid": sess["visit_id"], "now": now},
                )
    if await session.scalar(text("SELECT to_regclass('public.service_tasks') IS NOT NULL")):
        await session.execute(
            text(
                """
                UPDATE service_tasks
                SET status = 'COMPLETED', completed_at_utc = :now, completed_by = :by,
                    version = version + 1, updated_at = :now
                WHERE outlet_id = :oid AND table_id = :tid AND task_type = 'TABLE_CLEANING'
                  AND status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')
                """
            ),
            {"oid": outlet_id, "tid": sess["table_id"], "now": now, "by": actor.user_id},
        )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source=actor.role,
        action="TABLE_RESET",
        entity_type="TABLE_SESSION",
        entity_id=sid,
        reason="Table cleaned and ready",
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"session_id": str(sid), "physical_state": "READY"},
        new_revision=rev,
    )


async def _handle_move_party(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    tbl_by_id = state.tbl_by_id
    expected_version = state.expected_version
    _resolve_table = state.resolve_table
    sid = UUID(str(payload["session_id"]))
    dest_tid = _resolve_table(payload.get("destination_table_id") or payload.get("table_id"))
    sess = (
        await session.execute(
            text("SELECT * FROM table_sessions WHERE outlet_id = :oid AND id = :sid AND reset_at IS NULL"),
            {"oid": outlet_id, "sid": sid},
        )
    ).mappings().first()
    if sess is None:
        raise AppError(404, "SESSION_NOT_FOUND", "Active table session not found.")
    if expected_version is not None and int(sess["version"]) != expected_version:
        raise AppError(409, "VERSION_CONFLICT", "Stale move rejected: table state changed.")
    if sess["table_id"] == dest_tid:
        raise AppError(422, "SAME_TABLE", "Destination table must differ from source table.")

    # Require mandatory features from linked booking if any
    req_feats: list[str] = []
    if sess["booking_id"] is not None:
        rf = await session.scalar(
            text("SELECT required_features FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": outlet_id, "bid": sess["booking_id"]},
        )
        req_feats = list(rf or [])

    move_window = TimeInterval(
        start_utc=now,
        end_utc=now + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
    )
    plan = evaluate_candidates(
        snapshot,
        party_size=int(sess["party_size"]),
        window=move_window,
        required_features=req_feats,
        immediate=True,
        check_service_hours=False,
    )
    dest_ok = next((c for c in plan.feasible if c.table_ids == (dest_tid,)), None)
    if dest_ok is None:
        raise AppError(
            409,
            "MOVE_REJECTED",
            "Destination table is not ready, incompatible, or protected.",
            {"reasons": [r.reason_code for r in plan.rejections]},
        )

    dest_tbl = tbl_by_id[dest_tid]
    # Leave source table in CLEANING (retaining short reset claim)
    await session.execute(
        text(
            """
            UPDATE table_sessions
            SET meal_stage = 'CLEANING', departed_at = :now,
                expected_ready_low_utc = :clean_end,
                expected_ready_utc = :clean_end,
                expected_ready_high_utc = :clean_high,
                version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :sid
            """
        ),
        {
            "oid": outlet_id,
            "sid": sid,
            "now": now,
            "clean_end": now + timedelta(minutes=snapshot.policy.reset_minutes),
            "clean_high": now + timedelta(minutes=snapshot.policy.reset_minutes + 5),
        },
    )
    # Create new session at destination preserving visit_id & booking_id
    new_sid = uuid4()
    new_alloc = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO table_sessions (
                id, outlet_id, table_id, visit_id, booking_id, party_size, section_code,
                meal_stage, seated_at, expected_ready_low_utc, expected_ready_utc, expected_ready_high_utc,
                service_notes, notes_acknowledged_at, notes_acknowledged_by, version
            ) VALUES (
                :nsid, :oid, :dtid, :vid, :bid, :psize, :sec,
                :stage, :seated_at, :low, :exp, :high,
                :notes, :nack_at, :nack_by, 1
            )
            """
        ),
        {
            "nsid": new_sid,
            "oid": outlet_id,
            "dtid": dest_tid,
            "vid": sess["visit_id"],
            "bid": sess["booking_id"],
            "psize": sess["party_size"],
            "sec": dest_tbl.section_code,
            "stage": sess["meal_stage"],
            "seated_at": sess["seated_at"],
            "low": sess["expected_ready_low_utc"],
            "exp": sess["expected_ready_utc"],
            "high": sess["expected_ready_high_utc"],
            "notes": sess["service_notes"],
            "nack_at": sess["notes_acknowledged_at"],
            "nack_by": sess["notes_acknowledged_by"],
        },
    )
    await session.execute(
        text(
            """
            INSERT INTO claims (
                outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
            ) VALUES (
                :oid, :aid, :tid, 'VISIT', :sid, tstzrange(:s, :e, '[)'), true
            )
            """
        ),
        {
            "oid": outlet_id,
            "aid": new_alloc,
            "tid": dest_tid,
            "sid": new_sid,
            "s": move_window.start_utc,
            "e": move_window.end_utc,
        },
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="PARTY_MOVED",
        entity_type="TABLE_SESSION",
        entity_id=new_sid,
        reason=f"Moved to {dest_tbl.label}; source left CLEANING",
        occurred_at=now,
        metadata={"from_session_id": str(sid), "to_table_label": dest_tbl.label},
    )
    return CommandOutcome(
        status_code=200,
        body={
            "source_session_id": str(sid),
            "source_state": "CLEANING",
            "destination_session_id": str(new_sid),
            "destination_table_label": dest_tbl.label,
        },
        new_revision=rev,
    )


async def _handle_queue_skip(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    now = state.now
    rev = state.rev
    qid = UUID(str(payload["queue_entry_id"]))
    reason = str(payload.get("reason") or "").strip()
    if not reason:
        raise AppError(422, "REASON_REQUIRED", "A reason code is required to skip a queued party.")
    q = (
        await session.execute(
            text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
            {"oid": outlet_id, "qid": qid},
        )
    ).mappings().first()
    if q is None:
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
    reasons_list: list[dict[str, Any]] = list(q["skip_reasons"] or [])
    reasons_list.append({"reason": reason, "at": now.isoformat(), "by": actor.user_id})
    await session.execute(
        text(
            """
            UPDATE queue_entries
            SET skip_count = skip_count + 1,
                skip_reasons = CAST(:sr AS jsonb),
                version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :qid
            """
        ),
        {"oid": outlet_id, "qid": qid, "sr": json.dumps(reasons_list), "now": now},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="QUEUE_SKIPPED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason=reason,
        occurred_at=now,
    )
    return CommandOutcome(status_code=200, body={"queue_entry_id": str(qid), "skip_count": int(q["skip_count"]) + 1}, new_revision=rev)


async def _handle_queue_requeue(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    now = state.now
    rev = state.rev
    qid = UUID(str(payload["queue_entry_id"]))
    changed = await session.scalar(
        text(
            """
            UPDATE queue_entries
            SET state = 'WAITING', review_reason = NULL, active_offer_id = NULL,
                version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :qid AND state = 'REVIEW'
            RETURNING id
            """
        ),
        {"oid": outlet_id, "qid": qid, "now": now},
    )
    if changed is None:
        raise AppError(409, "INVALID_QUEUE_STATE", "This party has changed. Refresh the waitlist.")
    await withdraw_offer(state, qid)
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="QUEUE_REQUEUED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason="Requeued with original join timestamp",
        occurred_at=now,
    )
    return CommandOutcome(status_code=200, body={"queue_entry_id": str(qid), "state": "WAITING"}, new_revision=rev)


async def _handle_queue_close_left(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    now = state.now
    rev = state.rev
    qid = UUID(str(payload["queue_entry_id"]))
    changed = await session.scalar(
        text(
            """
            UPDATE queue_entries
            SET state = 'LEFT', left_at = :now, active_offer_id = NULL,
                version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :qid AND state IN ('WAITING', 'REVIEW', 'OFFERED')
            RETURNING id
            """
        ),
        {"oid": outlet_id, "qid": qid, "now": now},
    )
    if changed is None:
        raise AppError(409, "INVALID_QUEUE_STATE", "This party has changed. Refresh the waitlist.")
    await withdraw_offer(state, qid)
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="host",
        action="QUEUE_CLOSED_LEFT",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason=str(payload.get("reason") or "Closed by host"),
        occurred_at=now,
    )
    return CommandOutcome(status_code=200, body={"queue_entry_id": str(qid), "state": "LEFT"}, new_revision=rev)


async def _handle_emergency_closure(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    now = state.now
    rev = state.rev
    tbl_by_id = state.tbl_by_id
    _resolve_table = state.resolve_table
    tid = _resolve_table(payload.get("table_id") or payload.get("table_label"))
    reason = str(payload.get("reason") or "Emergency maintenance").strip()
    end_utc = (
        datetime.fromisoformat(str(payload["end_utc"])).astimezone(UTC)
        if payload.get("end_utc")
        else now + timedelta(hours=4)
    )
    closure_id = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO closures (
                id, outlet_id, table_id, window_utc, closure_type, reason, created_by, active
            ) VALUES (
                :id, :oid, :tid, tstzrange(:s, :e, '[)'), 'EMERGENCY', :reason, :by, true
            )
            """
        ),
        {
            "id": closure_id,
            "oid": outlet_id,
            "tid": tid,
            "s": now,
            "e": end_utc,
            "reason": reason,
            "by": actor.user_id,
        },
    )
    # Flag impacted bookings without ever deleting or cancelling them
    impacted = (
        await session.execute(
            text(
                """
                SELECT b.id, b.reference_code
                FROM claims c
                JOIN bookings b ON b.outlet_id = c.outlet_id AND b.id = c.owner_id
                WHERE c.outlet_id = :oid AND c.table_id = :tid
                  AND c.active = true AND c.owner_type IN ('BOOKING', 'HOLD')
                  AND c.window_utc && tstzrange(:s, :e, '[)')
                """
            ),
            {"oid": outlet_id, "tid": tid, "s": now, "e": end_utc},
        )
    ).mappings().all()
    for ib in impacted:
        await session.execute(
            text(
                """
                UPDATE bookings
                SET needs_staff_review = true,
                    review_reason = :reason,
                    version = version + 1,
                    updated_at = :now
                WHERE outlet_id = :oid AND id = :bid
                """
            ),
            {"oid": outlet_id, "bid": ib["id"], "reason": f"EMERGENCY_CLOSURE: {reason}", "now": now},
        )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="manager",
        action="EMERGENCY_CLOSURE_CREATED",
        entity_type="TABLE",
        entity_id=tid,
        reason=reason,
        occurred_at=now,
        metadata={"impacted_bookings": [r["reference_code"] for r in impacted]},
    )
    return CommandOutcome(
        status_code=201,
        body={
            "closure_id": str(closure_id),
            "table_label": tbl_by_id[tid].label,
            "impacted_bookings": [r["reference_code"] for r in impacted],
            "bookings_preserved": True,
        },
        new_revision=rev,
    )


async def _handle_resolve_exception(state: _ActionState) -> CommandOutcome:
    session = state.session
    outlet_id = state.outlet_id
    actor = state.actor
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev
    _resolve_table = state.resolve_table
    reason = str(payload.get("reason") or "").strip()
    if not reason:
        raise AppError(422, "REASON_REQUIRED", "Override/exception reason is required.")
    target_bid = payload.get("booking_id")
    if target_bid and payload.get("table_id"):
        bid = UUID(str(target_bid))
        tid = _resolve_table(str(payload["table_id"]))
        b = (
            await session.execute(
                text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": outlet_id, "bid": bid},
            )
        ).mappings().first()
        if b is None:
            raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
        assert_booking_version(b, state.expected_version, payload=payload)
        win = TimeInterval(
            start_utc=b["scheduled_start_utc"].astimezone(UTC),
            end_utc=b["scheduled_end_utc"].astimezone(UTC),
        )
        exclude = frozenset({b["active_allocation_id"]}) if b["active_allocation_id"] else frozenset()
        plan = evaluate_candidates(
            snapshot,
            party_size=int(b["party_size"]),
            window=win,
            required_features=list(b["required_features"] or []),
            immediate=False,
            exclude_allocation_ids=exclude,
            check_service_hours=False,
        )
        ok = next((c for c in plan.feasible if c.table_ids == (tid,)), None)
        if ok is None:
            raise AppError(
                409,
                "OVERRIDE_BLOCKED_BY_INVARIANT",
                "Manager exception cannot bypass capacity, active commitments, or verified accessibility requirements.",
                {"reasons": [r.reason_code for r in plan.rejections]},
            )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=actor,
        source="manager",
        action="EXCEPTION_LOGGED",
        entity_type="BOOKING" if target_bid else "OUTLET",
        entity_id=UUID(str(target_bid)) if target_bid else outlet_id,
        reason=reason,
        occurred_at=now,
    )
    return CommandOutcome(status_code=200, body={"status": "LOGGED", "reason": reason}, new_revision=rev)

_ACTION_HANDLERS: dict[str, ActionHandler] = {
    "staff_booking": _handle_staff_booking,
    "check_in": _handle_check_in,
    "mark_no_show": _handle_mark_no_show,
    "issue_offer": _handle_issue_offer,
    "seat_booking": _handle_seat_booking,
    "seat_queue": _handle_seat_queue,
    "seat_walkin": _handle_seat_walkin,
    "update_meal_stage": _handle_update_meal_stage,
    "acknowledge_notes": _handle_acknowledge_notes,
    "mark_departed": _handle_mark_departed,
    "reset_table": _handle_reset_table,
    "move_party": _handle_move_party,
    "queue_skip": _handle_queue_skip,
    "queue_requeue": _handle_queue_requeue,
    "queue_close_left": _handle_queue_close_left,
    "emergency_closure": _handle_emergency_closure,
    "reopen_closure": handle_reopen_closure,
    "resolve_exception": _handle_resolve_exception,
    "staff_join_queue": handle_staff_join_queue,
    "queue_update": handle_queue_update,
    "queue_acknowledge": handle_queue_acknowledge,
    "queue_escalate": handle_queue_escalate,
    "seat_combination": handle_seat_combination,
    "modify_staff_booking": handle_modify_staff_booking,
    "cancel_staff_booking": handle_cancel_staff_booking,
    "mark_arrived_left": handle_mark_arrived_left,
}


async def execute_team_action(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    action: str,
    payload: dict[str, Any],
    idempotency_key: str,
    expected_version: int | None = None,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    """Dispatch an authenticated staff action inside the single outlet capacity transaction.

    Locking `outlet_state` via `execute_capacity_command` serializes all mutations for an outlet;
    re-checking role and server section scope inside the transaction prevents stale-grant writes.
    """
    min_role = (
        "cleaner"
        if action in CLEANER_ALLOWED_ACTIONS
        else (
            "server"
            if action in SERVER_ALLOWED_ACTIONS
            else ("manager" if action in MANAGER_REQUIRED_ACTIONS else "host")
        )
    )

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        member = await verify_staff_membership(s, a, o, min_role=min_role)
        # Rank alone is not enough if cleaner/server ever share a rank; cleaners may only reset.
        if member["role"] == "cleaner" and action not in CLEANER_ALLOWED_ACTIONS:
            raise AppError(403, "FORBIDDEN", "Cleaning staff can only confirm table resets.")
        # Re-check section scope for servers (cleaner can reset any cleaning table in outlet)
        if member["role"] == "server" and member["section_scope"]:
            target_session_id = payload.get("session_id")
            if target_session_id:
                sec = await s.scalar(
                    text("SELECT section_code FROM table_sessions WHERE outlet_id = :oid AND id = :sid"),
                    {"oid": o, "sid": UUID(str(target_session_id))},
                )
                if sec is not None and sec != member["section_scope"]:
                    raise AppError(403, "SECTION_FORBIDDEN", "Server can only update their assigned section.")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        handler = _ACTION_HANDLERS.get(action)
        if handler is None:
            raise AppError(422, "UNKNOWN_ACTION", f"Unsupported action '{action}'.")
        from app.services.onboarding_service import require_live_reservations

        if action in {"staff_booking", "staff_join_queue"}:
            await require_live_reservations(session, outlet_id)
        snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=ctx.now_utc)
        state = _ActionState(
            session=session,
            outlet_id=outlet_id,
            actor=actor,
            payload=payload,
            snapshot=snapshot,
            now=ctx.now_utc,
            rev=ctx.revision,
            tbl_by_id={t.physical_table_id: t for t in snapshot.tables},
            tbl_by_label={t.label.upper(): t for t in snapshot.tables},
            expected_version=expected_version,
            ctx=ctx,
        )
        return await handler(state)

    outcome = await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation=f"team_action:{action}",
        idempotency_key=idempotency_key,
        target_id=str(payload.get("booking_id") or payload.get("queue_entry_id") or payload.get("session_id") or ""),
        expected_version=expected_version,
        payload={"action": action, **payload},
        handler=_handle,
        clock_override=clock_override,
        recheck_auth=_recheck,
        on_commit_notify=notify_outlet_revision,
    )
    if (
        not outcome.replayed
        and outcome.status_code < 400
        and (
            action
            in {
                "staff_booking",
                "mark_no_show",
                "mark_arrived_left",
                "seat_booking",
                "seat_queue",
                "seat_walkin",
                "seat_combination",
                "mark_departed",
                "reset_table",
                "queue_requeue",
                "queue_close_left",
                "queue_escalate",
                "staff_join_queue",
            }
            or (
                action == "update_meal_stage"
                and str(payload.get("meal_stage") or "").upper()
                in {"PAYMENT", "PAYMENT_COMPLETED", "FINISHING"}
            )
        )
    ):
        schedule_wait_recompute(outlet_id)
    return outcome
