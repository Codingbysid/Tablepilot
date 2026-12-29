from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.core.errors import AppError
from app.core.security import generate_reference_code
from app.domain.planner import (
    TimeInterval,
    build_planning_window,
    evaluate_candidates,
)
from app.domain.wait_estimator import estimate_wait_for_party
from app.services.queue_enforcement import enforce_queue_priority
from app.services.tx import CommandOutcome, assert_booking_version, record_event

if TYPE_CHECKING:
    from app.services.actions_service import _ActionState


async def _load_prior_parties(
    state: _ActionState,
    *,
    exclude_queue_id: UUID | None = None,
    before_joined_at: datetime | None = None,
) -> list[tuple[int, list[str], list[str]]]:
    params: dict[str, Any] = {"oid": state.outlet_id}
    extra = ""
    if exclude_queue_id is not None:
        extra += " AND id != :ex_id"
        params["ex_id"] = exclude_queue_id
    if before_joined_at is not None:
        extra += " AND joined_at < :bjat"
        params["bjat"] = before_joined_at
    rows = (
        await state.session.execute(
            text(
                f"""
                SELECT party_size, required_features, optional_preferences
                FROM queue_entries
                WHERE outlet_id = :oid AND state = 'WAITING'{extra}
                ORDER BY joined_at, id
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        (
            int(r["party_size"]),
            list(r["required_features"] or []),
            list(r["optional_preferences"] or []),
        )
        for r in rows
    ]


async def _record_wait_prediction(
    state: _ActionState,
    *,
    queue_id: UUID,
    est_low: int | None,
    est_high: int | None,
    status: str,
    explanation: str,
) -> None:
    has_pred = await state.session.scalar(
        text("SELECT to_regclass('public.predictions') IS NOT NULL")
    )
    if not has_pred:
        return
    await state.session.execute(
        text(
            """
            INSERT INTO predictions (
                id, outlet_id, input_revision, cutoff_utc, horizon_minutes,
                model_version, prediction_type, payload
            ) VALUES (
                :id, :oid, :rev, :cutoff, 90,
                'baseline-v2', 'WAIT_ESTIMATE', CAST(:payload AS jsonb)
            )
            """
        ),
        {
            "id": uuid4(),
            "oid": state.outlet_id,
            "rev": state.rev,
            "cutoff": state.now,
            "payload": json.dumps(
                {
                    "queue_entry_id": str(queue_id),
                    "range_low_minutes": est_low,
                    "range_high_minutes": est_high,
                    "estimate_status": status,
                    "explanation": explanation,
                }
            ),
        },
    )


async def handle_staff_join_queue(state: _ActionState) -> CommandOutcome:
    """Host adds a walk-in party directly to the waitlist without requiring a QR scan."""
    session = state.session
    outlet_id = state.outlet_id
    payload = state.payload
    now = state.now
    rev = state.rev

    party_size = int(payload.get("party_size") or 0)
    if party_size <= 0 or party_size > 30:
        raise AppError(422, "INVALID_PARTY_SIZE", "Party size must be between 1 and 30.")

    raw_name = str(payload.get("guest_display_name") or "").strip()
    guest_name = raw_name or f"Walk-in · Party of {party_size}"
    req = sorted({str(f).strip().lower() for f in (payload.get("required_features") or []) if str(f).strip()})
    prefs = sorted({str(p).strip().lower() for p in (payload.get("optional_preferences") or []) if str(p).strip()})
    pref_section = str(payload.get("preferred_section") or "").strip().upper()
    if pref_section and pref_section.lower() not in prefs:
        prefs.append(pref_section.lower())
    notes_parts = []
    if payload.get("occasion"):
        notes_parts.append(f"Occasion: {str(payload['occasion']).strip()}")
    if payload.get("service_notes"):
        notes_parts.append(str(payload["service_notes"] or "").strip())
    service_notes = " · ".join(notes_parts) or None

    prior = await _load_prior_parties(state)
    est = estimate_wait_for_party(
        state.snapshot,
        party_size=party_size,
        required_features=req,
        optional_preferences=prefs,
        prior_parties=prior,
    )

    contact_id: UUID | None = None
    contact_val = str(payload.get("contact_value") or "").strip()
    if contact_val:
        contact_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                VALUES (:cid, :oid, :name, 'phone', :val)
                """
            ),
            {"cid": contact_id, "oid": outlet_id, "name": guest_name, "val": contact_val},
        )

    qid = uuid4()
    ref = generate_reference_code(f"Q{state.ctx.outlet_code[-2:]}")
    local_date = now.astimezone(ZoneInfo(state.ctx.timezone)).date()
    await session.execute(
        text(
            """
            INSERT INTO queue_entries (
                id, outlet_id, reference_code, guest_display_name, contact_id,
                party_size, service_date, joined_at,
                required_features, optional_preferences, service_notes,
                state, wait_low_minutes, wait_high_minutes,
                quoted_wait_low_minutes, quoted_wait_high_minutes, quoted_at,
                estimate_status, explanation_text, reason_codes,
                estimate_as_of_utc, version
            ) VALUES (
                :id, :oid, :ref, :name, :cid,
                :psize, :sdate, :now,
                CAST(:req AS jsonb), CAST(:prefs AS jsonb), :notes,
                'WAITING', :low, :high,
                :low, :high, :now,
                :estatus, :expl, CAST(:rcodes AS jsonb),
                :now, 1
            )
            """
        ),
        {
            "id": qid,
            "oid": outlet_id,
            "ref": ref,
            "name": guest_name,
            "cid": contact_id,
            "psize": party_size,
            "sdate": local_date,
            "now": now,
            "req": json.dumps(req),
            "prefs": json.dumps(prefs),
            "notes": service_notes,
            "low": est.range_low_minutes,
            "high": est.range_high_minutes,
            "estatus": est.estimate_status,
            "expl": est.explanation,
            "rcodes": json.dumps(list(est.reason_codes)),
        },
    )

    rev += 1
    await _record_wait_prediction(
        state,
        queue_id=qid,
        est_low=est.range_low_minutes,
        est_high=est.range_high_minutes,
        status=est.estimate_status,
        explanation=est.explanation,
    )
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="host",
        action="QUEUE_JOINED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason=est.action,
        occurred_at=now,
        metadata={"party_size": party_size, "added_by": "staff"},
    )
    return CommandOutcome(
        status_code=201,
        body={
            "id": str(qid),
            "reference_code": ref,
            "guest_display_name": guest_name,
            "party_size": party_size,
            "state": "WAITING",
            "estimate_status": est.estimate_status,
            "wait_low_minutes": est.range_low_minutes,
            "wait_high_minutes": est.range_high_minutes,
            "explanation": est.explanation,
            "version": 1,
        },
        new_revision=rev,
    )


async def handle_queue_update(state: _ActionState) -> CommandOutcome:
    """Update waiting party details/requirements and recompute its wait estimate."""
    session = state.session
    outlet_id = state.outlet_id
    payload = state.payload
    now = state.now
    rev = state.rev

    qid = UUID(str(payload["queue_entry_id"]))
    row = (
        await session.execute(
            text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
            {"oid": outlet_id, "qid": qid},
        )
    ).mappings().first()
    if row is None:
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
    if state.expected_version is not None and int(row["version"]) != state.expected_version:
        raise AppError(409, "VERSION_CONFLICT", "This waitlist entry changed. Close and reopen it.")
    if row["state"] == "OFFERED":
        raise AppError(409, "OFFER_PENDING", "Withdraw the offer for review before editing.")
    if row["state"] not in {"WAITING", "REVIEW"}:
        raise AppError(409, "INVALID_STATE", f"Cannot edit queue entry in state {row['state']}.")

    new_name = str(payload.get("guest_display_name") or row["guest_display_name"]).strip()
    raw_size = payload.get("party_size")
    new_size = int(raw_size) if raw_size is not None else int(row["party_size"])
    if new_size <= 0 or new_size > 30:
        raise AppError(422, "INVALID_PARTY_SIZE", "Party size must be between 1 and 30.")
    new_req = (
        sorted({str(f).strip().lower() for f in payload["required_features"] if str(f).strip()})
        if "required_features" in payload
        else list(row["required_features"] or [])
    )
    new_prefs = (
        sorted({str(p).strip().lower() for p in payload["optional_preferences"] if str(p).strip()})
        if "optional_preferences" in payload
        else list(row["optional_preferences"] or [])
    )
    new_notes = (
        (str(payload["service_notes"] or "").strip() or None)
        if "service_notes" in payload
        else row["service_notes"]
    )

    prior = await _load_prior_parties(state, exclude_queue_id=qid, before_joined_at=row["joined_at"])
    est = estimate_wait_for_party(
        state.snapshot,
        party_size=new_size,
        required_features=new_req,
        optional_preferences=new_prefs,
        prior_parties=prior,
    )
    await session.execute(
        text(
            """
            UPDATE queue_entries
            SET guest_display_name = :name,
                party_size = :psize,
                required_features = CAST(:req AS jsonb),
                optional_preferences = CAST(:prefs AS jsonb),
                service_notes = :notes,
                wait_low_minutes = :low,
                wait_high_minutes = :high,
                estimate_status = :estatus,
                explanation_text = :expl,
                estimate_as_of_utc = :now,
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :qid
            """
        ),
        {
            "oid": outlet_id,
            "qid": qid,
            "name": new_name,
            "psize": new_size,
            "req": json.dumps(new_req),
            "prefs": json.dumps(new_prefs),
            "notes": new_notes,
            "low": est.range_low_minutes,
            "high": est.range_high_minutes,
            "estatus": est.estimate_status,
            "expl": est.explanation,
            "now": now,
        },
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="host",
        action="QUEUE_UPDATED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason=None,
        occurred_at=now,
        metadata={"party_size": new_size},
    )
    return CommandOutcome(
        status_code=200,
        body={
            "id": str(qid),
            "party_size": new_size,
            "guest_display_name": new_name,
            "wait_low_minutes": est.range_low_minutes,
            "wait_high_minutes": est.range_high_minutes,
            "explanation": est.explanation,
        },
        new_revision=rev,
    )


async def handle_queue_acknowledge(state: _ActionState) -> CommandOutcome:
    """Host acknowledges an offered party's arrival without auto-seating or extending deadline."""
    session = state.session
    outlet_id = state.outlet_id
    now = state.now
    rev = state.rev
    qid = UUID(str(state.payload["queue_entry_id"]))
    row = (
        await session.execute(
            text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
            {"oid": outlet_id, "qid": qid},
        )
    ).mappings().first()
    if row is None:
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
    if row["state"] != "OFFERED" or row["active_offer_id"] is None:
        raise AppError(409, "NO_ACTIVE_OFFER", "Party has no active offer to acknowledge.")
    offer = (
        await session.execute(
            text("SELECT * FROM offers WHERE outlet_id = :oid AND id = :ofid"),
            {"oid": outlet_id, "ofid": row["active_offer_id"]},
        )
    ).mappings().first()
    if offer is None or offer["status"] not in {"ACTIVE", "ACKNOWLEDGED"}:
        raise AppError(410, "OFFER_EXPIRED", "Offer is no longer active.")
    if offer["expires_at"].astimezone(UTC) <= now:
        raise AppError(410, "OFFER_EXPIRED", "Offer has expired.")

    await session.execute(
        text(
            """
            UPDATE offers
            SET status = 'ACKNOWLEDGED', acknowledged_at = COALESCE(acknowledged_at, :now)
            WHERE outlet_id = :oid AND id = :ofid
            """
        ),
        {"oid": outlet_id, "ofid": offer["id"], "now": now},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="host",
        action="OFFER_ACKNOWLEDGED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason="Staff marked guest arrived",
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"id": str(qid), "offer_status": "ACKNOWLEDGED", "expires_at": offer["expires_at"].astimezone(UTC).isoformat()},
        new_revision=rev,
    )


async def withdraw_offer(state: _ActionState, qid: UUID) -> None:
    """Inside the outlet write lock, end any active hold before detaching the party."""
    await state.session.execute(
        text("""
            WITH withdrawn AS (
                UPDATE offers SET status = 'CANCELLED', closed_at = :now
                WHERE outlet_id = :oid AND queue_entry_id = :qid
                  AND status IN ('ACTIVE', 'ACKNOWLEDGED')
                RETURNING allocation_id
            )
            UPDATE claims SET active = false, released_at = :now
            WHERE outlet_id = :oid AND owner_type = 'OFFER' AND active
              AND allocation_id IN (SELECT allocation_id FROM withdrawn)
        """),
        {"oid": state.outlet_id, "qid": qid, "now": state.now},
    )


async def handle_queue_escalate(state: _ActionState) -> CommandOutcome:
    """Escalate a waiting or repeatedly skipped party into manager review."""
    session = state.session
    outlet_id = state.outlet_id
    now = state.now
    rev = state.rev
    qid = UUID(str(state.payload["queue_entry_id"]))
    reason = str(state.payload.get("reason") or "Escalated to manager").strip()

    row = (
        await session.execute(
            text("SELECT state FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
            {"oid": outlet_id, "qid": qid},
        )
    ).mappings().first()
    if row is None:
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
    if row["state"] in {"SEATED", "COMPLETED", "LEFT"}:
        raise AppError(409, "INVALID_STATE", f"Cannot escalate queue entry in state {row['state']}.")

    await withdraw_offer(state, qid)
    await session.execute(
        text(
            """
            UPDATE queue_entries
            SET state = 'REVIEW', active_offer_id = NULL, review_reason = :reason, version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :qid
            """
        ),
        {"oid": outlet_id, "qid": qid, "reason": reason, "now": now},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="host",
        action="QUEUE_ESCALATED",
        entity_type="QUEUE_ENTRY",
        entity_id=qid,
        reason=reason,
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"id": str(qid), "state": "REVIEW", "review_reason": reason},
        new_revision=rev,
    )


async def handle_seat_combination(state: _ActionState) -> CommandOutcome:
    """Atomically seat a walk-in, queue party, or booking across all component tables of an approved combination.

    All component tables share one `visit_id`, so resetting any single component leaves the visit
    active until the final component resets.
    """
    session = state.session
    outlet_id = state.outlet_id
    payload = state.payload
    snapshot = state.snapshot
    now = state.now
    rev = state.rev

    combo_id_raw = payload.get("combination_id")
    if not combo_id_raw:
        raise AppError(422, "MISSING_COMBINATION", "combination_id is required.")
    combo_id = UUID(str(combo_id_raw))
    combo = next((c for c in snapshot.combinations if c.combination_id == combo_id and c.approved), None)
    if combo is None:
        raise AppError(404, "COMBINATION_NOT_FOUND", "Approved table combination not found.")

    party_size = int(payload["party_size"])
    req = list(payload.get("required_features") or [])
    prefs = list(payload.get("optional_preferences") or [])
    guest_name = str(payload.get("guest_display_name") or f"Walk-in · Party of {party_size}").strip()
    source = str(payload.get("source") or "WALK_IN").upper()
    if source not in {"WALK_IN", "WEB", "PHONE", "WHATSAPP", "SWIGGY_DINEOUT", "ZOMATO", "DISTRICT"}:
        source = "WALK_IN"

    qid_raw = payload.get("queue_entry_id")
    qid: UUID | None = UUID(str(qid_raw)) if qid_raw else None
    queue_row = None
    offer_row = None
    exclude_ids: frozenset[UUID] = frozenset()
    if qid is not None:
        queue_row = (
            await session.execute(
                text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
                {"oid": outlet_id, "qid": qid},
            )
        ).mappings().first()
        if queue_row is None:
            raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
        if queue_row["state"] in {"SEATED", "COMPLETED"}:
            raise AppError(409, "ALREADY_SEATED", "This party is already seated; offer cannot be reused.")
        if queue_row["state"] not in {"WAITING", "OFFERED"}:
            raise AppError(409, "INVALID_QUEUE_STATE", "Refresh the waitlist before seating.")
        if queue_row["active_offer_id"] is not None:
            offer_row = (
                await session.execute(
                    text("SELECT * FROM offers WHERE outlet_id = :oid AND id = :off_id"),
                    {"oid": outlet_id, "off_id": queue_row["active_offer_id"]},
                )
            ).mappings().first()
            if offer_row is not None and offer_row["status"] in {"ACTIVE", "ACKNOWLEDGED"}:
                exclude_ids = frozenset({offer_row["allocation_id"]})
        if queue_row["state"] == "OFFERED" and (
            not offer_row or not exclude_ids or offer_row["expires_at"] <= now or offer_row["queue_entry_id"] != qid
        ):
            raise AppError(409, "OFFER_CHANGED", "This offer is no longer valid. Refresh the waitlist.")
        if queue_row["state"] == "WAITING" and queue_row["active_offer_id"] is not None:
            raise AppError(409, "OFFER_CHANGED", "Review the previous offer before seating.")

    seat_win = TimeInterval(
        start_utc=now,
        end_utc=now + timedelta(minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes),
    )
    plan = evaluate_candidates(
        snapshot,
        party_size=party_size,
        window=seat_win,
        required_features=req,
        optional_preferences=prefs,
        immediate=True,
        exclude_allocation_ids=exclude_ids,
        check_service_hours=True,
    )
    chosen = next((c for c in plan.feasible if c.combination_id == combo_id), None)
    if chosen is None:
        raise AppError(
            409,
            "COMBINATION_NOT_SAFE",
            f"Combination {combo.label} is unavailable because one or more component tables are occupied, cleaning, closed, or reserved.",
            {"reasons": [r.reason_code for r in plan.rejections]},
        )

    if offer_row is None:
        rev = await enforce_queue_priority(
            session,
            snapshot=snapshot,
            outlet_id=outlet_id,
            actor=state.actor,
            now=now,
            revision=rev,
            window=seat_win,
            chosen_table_ids=tuple(combo.member_table_ids),
            chosen_labels=tuple(chosen.labels),
            target_queue_id=qid,
            target_joined_at=queue_row["joined_at"] if queue_row is not None else None,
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

    visit_id = uuid4()
    alloc_id = uuid4()
    local_date = now.astimezone(ZoneInfo(state.ctx.timezone)).date()
    first_tbl = state.tbl_by_id[combo.member_table_ids[0]]
    vref = f"C-{generate_reference_code(state.ctx.outlet_code)}"
    notes = str(payload.get("service_notes") or "").strip() or None
    wait_min = (
        max(0, int((now - queue_row["joined_at"].astimezone(UTC)).total_seconds() // 60))
        if queue_row is not None
        else 0
    )
    arrived_at = queue_row["joined_at"] if queue_row is not None else now

    await session.execute(
        text(
            """
            INSERT INTO visits (
                id, outlet_id, visit_ref, source, queue_entry_id, party_size, service_date,
                section_code, arrived_at, seated_at, arrival_observed, status, disposition, wait_minutes
            ) VALUES (
                :vid, :oid, :vref, :src, :qid, :psize, :sdate,
                :sec, :arr, :now, true, 'SEATED', 'SEATED', :wait
            )
            """
        ),
        {
            "vid": visit_id,
            "oid": outlet_id,
            "vref": vref,
            "src": source,
            "qid": qid,
            "psize": party_size,
            "sdate": local_date,
            "sec": first_tbl.section_code,
            "arr": arrived_at,
            "now": now,
            "wait": wait_min,
        },
    )

    session_ids: list[str] = []
    for tid in combo.member_table_ids:
        tbl = state.tbl_by_id[tid]
        sid = uuid4()
        session_ids.append(str(sid))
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
                "sid": sid,
                "oid": outlet_id,
                "tid": tid,
                "vid": visit_id,
                "psize": party_size,
                "sec": tbl.section_code,
                "now": now,
                "low": now + timedelta(minutes=snapshot.policy.dining_minutes - 10),
                "exp": now + timedelta(minutes=snapshot.policy.dining_minutes),
                "high": now + timedelta(minutes=snapshot.policy.dining_minutes + 15),
                "notes": notes,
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
                "sid": sid,
                "s": seat_win.start_utc,
                "e": seat_win.end_utc,
            },
        )

    if qid is not None:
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
        actor=state.actor,
        source="host",
        action="COMBINATION_SEATED",
        entity_type="VISIT",
        entity_id=visit_id,
        reason=f"Seated {guest_name} across {combo.label}",
        occurred_at=now,
        metadata={"combination_label": combo.label, "table_labels": list(chosen.labels)},
    )
    from app.services.queue_fairness import record_eligible_skips

    rev, _ = await record_eligible_skips(
        session,
        snapshot=snapshot,
        outlet_id=outlet_id,
        actor=state.actor,
        now=now,
        revision=rev,
        seated_queue_id=qid,
        table_ids=tuple(combo.member_table_ids),
        table_labels=tuple(chosen.labels),
    )
    return CommandOutcome(
        status_code=201,
        body={
            "visit_id": str(visit_id),
            "visit_ref": vref,
            "combination_id": str(combo_id),
            "combination_label": combo.label,
            "session_ids": session_ids,
            "table_labels": list(chosen.labels),
        },
        new_revision=rev,
    )


async def handle_modify_staff_booking(state: _ActionState) -> CommandOutcome:
    """Atomically reschedule, resize, or reassign a booking. Preserves original on conflict."""
    session = state.session
    outlet_id = state.outlet_id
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
    if b["status"] not in {"CONFIRMED", "CHECKED_IN", "NEEDS_REVIEW"}:
        raise AppError(409, "INVALID_STATE", f"Cannot modify booking in status {b['status']}.")
    assert_booking_version(b, state.expected_version, payload=payload)

    new_start = (
        datetime.fromisoformat(str(payload["start_utc"])).astimezone(UTC)
        if payload.get("start_utc")
        else b["scheduled_start_utc"].astimezone(UTC)
    )
    new_size = int(payload["party_size"]) if payload.get("party_size") is not None else int(b["party_size"])
    new_req = (
        list(payload["required_features"])
        if "required_features" in payload
        else list(b["required_features"] or [])
    )
    new_prefs = (
        list(payload["optional_preferences"])
        if "optional_preferences" in payload
        else list(b["optional_preferences"] or [])
    )
    new_notes = (
        (str(payload["service_notes"] or "").strip() or None)
        if "service_notes" in payload
        else b["service_notes"]
    )
    requested_tid = state.resolve_table(str(payload["table_id"])) if payload.get("table_id") else None

    new_win = build_planning_window(new_start, snapshot.policy)
    old_start = b["scheduled_start_utc"].astimezone(UTC)
    start_changed = new_start.astimezone(UTC) != old_start
    earliest_allowed_start = now - timedelta(minutes=snapshot.policy.late_grace_minutes)
    if new_win.end_utc <= now or (start_changed and new_start < earliest_allowed_start):
        raise AppError(
            422,
            "ELAPSED_BOOKING_WINDOW",
            "Cannot reschedule a reservation into a past or already elapsed window. The original reservation has been preserved.",
        )
    exclude = frozenset({b["active_allocation_id"]}) if b["active_allocation_id"] else frozenset()
    plan = evaluate_candidates(
        snapshot,
        party_size=new_size,
        window=new_win,
        required_features=new_req,
        optional_preferences=new_prefs,
        immediate=False,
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
            "MODIFICATION_UNAVAILABLE",
            "No compatible table is available for the requested time and party size. The original reservation has been preserved.",
            {"reasons": [r.reason_code for r in plan.rejections]},
        )

    # Atomic swap inside savepoint: release old claim only after new claim inserts cleanly
    old_alloc = b["active_allocation_id"]
    new_alloc = uuid4()
    new_sdate = new_start.astimezone(ZoneInfo(state.ctx.timezone)).date()
    async with session.begin_nested():
        if old_alloc is not None:
            await session.execute(
                text(
                    """
                    UPDATE claims SET active = false, released_at = :now
                    WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                    """
                ),
                {"oid": outlet_id, "aid": old_alloc, "now": now},
            )
        for tid in chosen.table_ids:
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
                    "aid": new_alloc,
                    "tid": tid,
                    "bid": bid,
                    "s": new_win.start_utc,
                    "e": new_win.end_utc,
                },
            )
        next_status = str(b["status"])
        clear_checkin = False
        if next_status == "NEEDS_REVIEW":
            next_status = "CONFIRMED"
        elif next_status == "CHECKED_IN":
            early_open = new_win.start_utc - timedelta(minutes=snapshot.policy.early_checkin_minutes)
            if now < early_open:
                next_status = "CONFIRMED"
                clear_checkin = True

        updated = (
            await session.execute(
                text(
                    """
                    UPDATE bookings
                    SET party_size = :psize,
                        service_date = :sdate,
                        scheduled_start_utc = :s,
                        scheduled_end_utc = :e,
                        status = :next_status,
                        checked_in_at = CASE WHEN :clear_ci THEN NULL ELSE checked_in_at END,
                        needs_staff_review = false,
                        review_reason = NULL,
                        active_allocation_id = :aid,
                        required_features = CAST(:req AS jsonb),
                        optional_preferences = CAST(:prefs AS jsonb),
                        service_notes = :notes,
                        version = version + 1,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :bid
                    RETURNING version, status
                    """
                ),
                {
                    "oid": outlet_id,
                    "bid": bid,
                    "psize": new_size,
                    "sdate": new_sdate,
                    "s": new_win.start_utc,
                    "e": new_win.end_utc,
                    "next_status": next_status,
                    "clear_ci": clear_checkin,
                    "aid": new_alloc,
                    "req": json.dumps(new_req),
                    "prefs": json.dumps(new_prefs),
                    "notes": new_notes,
                    "now": now,
                },
            )
        ).mappings().one()

    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="host",
        action="BOOKING_MODIFIED",
        entity_type="BOOKING",
        entity_id=bid,
        reason=None,
        occurred_at=now,
        metadata={"tables": list(chosen.labels), "party_size": new_size},
    )
    return CommandOutcome(
        status_code=200,
        body={
            "id": str(bid),
            "version": int(updated["version"]),
            "status": str(updated["status"]),
            "assigned_tables": list(chosen.labels),
            "scheduled_start_utc": new_win.start_utc.isoformat(),
            "party_size": new_size,
        },
        new_revision=rev,
    )


async def _insert_arrived_left_visit(
    session: Any,
    *,
    outlet_id: UUID,
    b: Any,
    snapshot: Any,
    now: datetime,
) -> None:
    """Record an ARRIVED_LEFT visit row preserving observed check-in timestamp."""
    section_code = "MAIN"
    if b["active_allocation_id"] is not None:
        sec = await session.scalar(
            text(
                """
                SELECT s.code
                FROM claims c
                JOIN tables t ON t.outlet_id = c.outlet_id AND t.physical_table_id = c.table_id
                JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                JOIN floor_versions f ON f.outlet_id = t.outlet_id AND f.id = t.floor_version_id AND f.status = 'PUBLISHED'
                WHERE c.outlet_id = :oid AND c.allocation_id = :aid
                LIMIT 1
                """
            ),
            {"oid": outlet_id, "aid": b["active_allocation_id"]},
        )
        if sec:
            section_code = str(sec)

    sched = b["scheduled_start_utc"].astimezone(UTC)
    arr: datetime | None = b["checked_in_at"].astimezone(UTC) if b["checked_in_at"] is not None else None
    has_arr = arr is not None
    guest_lateness = max(0, int((arr - sched).total_seconds() // 60)) if arr is not None else None
    on_time_elig = bool(
        arr is not None and arr <= sched + timedelta(minutes=snapshot.policy.late_grace_minutes)
    )
    on_time_ok: bool | None = False if on_time_elig else None

    await session.execute(
        text(
            """
            INSERT INTO visits (
                id, outlet_id, visit_ref, source, booking_id, party_size, service_date,
                section_code, promised_at_utc, arrived_at, checked_in_at, seated_at,
                arrival_observed, guest_lateness_minutes, status, disposition,
                on_time_eligible, on_time_seated
            ) VALUES (
                :vid, :oid, :vref, :src, :bid, :psize, :sdate,
                :sec, :prom, :arr, :ci, NULL,
                :obs, :glate, 'ARRIVED_LEFT', 'ARRIVED_LEFT',
                :elig, :ok
            )
            """
        ),
        {
            "vid": uuid4(),
            "oid": outlet_id,
            "vref": f"AL-{b['reference_code']}",
            "src": b["source"],
            "bid": b["id"],
            "psize": b["party_size"],
            "sdate": b["service_date"],
            "sec": section_code,
            "prom": sched,
            "arr": arr,
            "ci": arr,
            "obs": has_arr,
            "glate": guest_lateness,
            "elig": on_time_elig,
            "ok": on_time_ok,
        },
    )


async def handle_mark_arrived_left(state: _ActionState) -> CommandOutcome:
    """Explicitly record a checked-in guest who left without being seated."""
    session = state.session
    outlet_id = state.outlet_id
    now = state.now
    rev = state.rev
    bid = UUID(str(state.payload["booking_id"]))
    reason = str(state.payload.get("reason") or "Arrived guest left unseated").strip()

    b = (
        await session.execute(
            text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": outlet_id, "bid": bid},
        )
    ).mappings().first()
    if b is None:
        raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    assert_booking_version(b, state.expected_version, payload=state.payload)
    if b["status"] == "LEFT_UNSEATED":
        return CommandOutcome(
            status_code=200,
            body={
                "id": str(bid),
                "status": "LEFT_UNSEATED",
                "disposition": "ARRIVED_LEFT",
                "already_recorded": True,
            },
            new_revision=rev,
        )
    if b["status"] != "CHECKED_IN":
        raise AppError(
            409,
            "INVALID_STATE",
            f"Only CHECKED_IN bookings can be marked arrived-left (current: {b['status']}).",
        )

    await _insert_arrived_left_visit(
        session,
        outlet_id=outlet_id,
        b=b,
        snapshot=state.snapshot,
        now=now,
    )
    if b["active_allocation_id"] is not None:
        await session.execute(
            text(
                """
                UPDATE claims SET active = false, released_at = :now
                WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                """
            ),
            {"oid": outlet_id, "aid": b["active_allocation_id"], "now": now},
        )
    await session.execute(
        text(
            """
            UPDATE bookings
            SET status = 'LEFT_UNSEATED',
                cancelled_at = :now,
                cancellation_reason = :reason,
                active_allocation_id = NULL,
                version = version + 1,
                updated_at = :now
            WHERE outlet_id = :oid AND id = :bid
            """
        ),
        {"oid": outlet_id, "bid": bid, "now": now, "reason": reason},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="host",
        action="BOOKING_ARRIVED_LEFT",
        entity_type="BOOKING",
        entity_id=bid,
        reason=reason,
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"id": str(bid), "status": "LEFT_UNSEATED", "disposition": "ARRIVED_LEFT"},
        new_revision=rev,
    )


async def handle_cancel_staff_booking(state: _ActionState) -> CommandOutcome:
    """Idempotently cancel a booking and release its protected claims."""
    session = state.session
    outlet_id = state.outlet_id
    now = state.now
    rev = state.rev
    bid = UUID(str(state.payload["booking_id"]))
    reason = str(state.payload.get("reason") or "Cancelled by staff").strip()

    b = (
        await session.execute(
            text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": outlet_id, "bid": bid},
        )
    ).mappings().first()
    if b is None:
        raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    assert_booking_version(b, state.expected_version, payload=state.payload)
    if b["status"] == "CANCELLED":
        return CommandOutcome(
            status_code=200,
            body={"id": str(bid), "status": "CANCELLED", "already_cancelled": True},
            new_revision=rev,
        )
    if b["status"] in {"SEATED", "COMPLETED", "NO_SHOW", "EXPIRED", "LEFT_UNSEATED"}:
        raise AppError(
            409,
            "INVALID_STATE",
            f"Cannot cancel a booking in status {b['status']}.",
        )

    arrived_left = b["status"] == "CHECKED_IN"
    if arrived_left:
        await _insert_arrived_left_visit(
            session,
            outlet_id=outlet_id,
            b=b,
            snapshot=state.snapshot,
            now=now,
        )

    if b["active_allocation_id"] is not None:
        await session.execute(
            text(
                """
                UPDATE claims SET active = false, released_at = :now
                WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                """
            ),
            {"oid": outlet_id, "aid": b["active_allocation_id"], "now": now},
        )
    await session.execute(
        text(
            """
            UPDATE bookings
            SET status = 'CANCELLED', cancelled_at = :now, cancellation_reason = :reason,
                active_allocation_id = NULL, version = version + 1, updated_at = :now
            WHERE outlet_id = :oid AND id = :bid
            """
        ),
        {"oid": outlet_id, "bid": bid, "now": now, "reason": reason},
    )
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="host",
        action="BOOKING_CANCELLED",
        entity_type="BOOKING",
        entity_id=bid,
        reason=reason,
        occurred_at=now,
        metadata={"arrived_left": arrived_left},
    )
    return CommandOutcome(
        status_code=200,
        body={"id": str(bid), "status": "CANCELLED", "already_cancelled": False, "arrived_left": arrived_left},
        new_revision=rev,
    )


async def handle_reopen_closure(state: _ActionState) -> CommandOutcome:
    """Manager/owner reopens a temporarily closed table."""
    session = state.session
    outlet_id = state.outlet_id
    now = state.now
    rev = state.rev
    tid = state.resolve_table(state.payload.get("table_id") or state.payload.get("table_label"))
    res = await session.execute(
        text(
            """
            UPDATE closures
            SET active = false, resolved_at = :now
            WHERE outlet_id = :oid AND table_id = :tid AND active = true
            RETURNING id
            """
        ),
        {"oid": outlet_id, "tid": tid, "now": now},
    )
    if res.first() is None:
        raise AppError(404, "NO_ACTIVE_CLOSURE", "No active closure exists for this table.")
    rev += 1
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=state.actor,
        source="manager",
        action="CLOSURE_REOPENED",
        entity_type="TABLE",
        entity_id=tid,
        reason=str(state.payload.get("reason") or "Reopened by manager").strip(),
        occurred_at=now,
    )
    return CommandOutcome(
        status_code=200,
        body={"table_id": str(tid), "status": "REOPENED"},
        new_revision=rev,
    )
