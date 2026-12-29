from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.adapters.sse import notify_outlet_revision
from app.core.clock import Clock, effective_now_utc, format_local_12h, format_local_iso
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import generate_reference_code, generate_token, hash_token
from app.domain.operational_decisions import decision_to_dict, overlay_queue_row
from app.domain.planner import (
    ActiveClaimSpec,
    ClosureSpec,
    CombinationSpec,
    LiveSessionSpec,
    OutletSnapshot,
    PolicySpec,
    ServiceWindowSpec,
    TableSpec,
    TimeInterval,
    build_planning_window,
    evaluate_candidates,
)
from app.domain.wait_estimator import estimate_wait_for_party
from app.services.booking_service import resolve_outlet_by_slug, verify_staff_membership
from app.services.decision_service import (
    apply_decisions_to_queue_list,
    decisions_for_queue_rows,
    load_queue_party_rows,
)
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    execute_capacity_command,
    load_outlet_snapshot,
    record_event,
)


def _serialize_queue_guest(row: dict[str, Any], offer: dict[str, Any] | None, tz_name: str) -> dict[str, Any]:
    """Strict guest view: never expose other parties or internal table IDs."""
    return {
        "id": str(row["id"]),
        "reference_code": row["reference_code"],
        "party_size": int(row["party_size"]),
        "state": row["state"],
        "estimate_status": row["estimate_status"],
        "wait_low_minutes": row["wait_low_minutes"],
        "wait_high_minutes": row["wait_high_minutes"],
        "quoted_wait_low_minutes": row.get("quoted_wait_low_minutes", row["wait_low_minutes"]),
        "quoted_wait_high_minutes": row.get("quoted_wait_high_minutes", row["wait_high_minutes"]),
        "quoted_at": (
            row["quoted_at"].astimezone(UTC).isoformat()
            if row.get("quoted_at") is not None
            else None
        ),
        "explanation": row["explanation_text"],
        "current_status": row.get("current_status"),
        "decision": row.get("decision"),
        "joined_at": row["joined_at"].astimezone(UTC).isoformat(),
        "estimate_as_of_utc": row["estimate_as_of_utc"].astimezone(UTC).isoformat(),
        "local_as_of": format_local_iso(row["estimate_as_of_utc"], tz_name),
        "review_reason": row["review_reason"],
        "version": int(row["version"]),
        "offer": (
            {
                "id": str(offer["id"]),
                "status": offer["status"],
                "issued_at": offer["issued_at"].astimezone(UTC).isoformat(),
                "expires_at": offer["expires_at"].astimezone(UTC).isoformat(),
                "acknowledged_at": (
                    offer["acknowledged_at"].astimezone(UTC).isoformat()
                    if offer["acknowledged_at"]
                    else None
                ),
            }
            if offer is not None
            else None
        ),
    }


async def join_public_queue(
    session: AsyncSession,
    *,
    slug: str,
    guest_display_name: str,
    contact_method: str | None,
    contact_value: str | None,
    party_size: int,
    required_features: list[str],
    optional_preferences: list[str],
    service_notes: str | None,
    idempotency_key: str,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    outlet = await resolve_outlet_by_slug(session, slug)
    oid: UUID = outlet["id"]
    tz_name: str = outlet["timezone"]
    actor = Actor(user_id="public:qr", role="guest", outlet_id=oid)

    req_norm: list[str] = sorted({f.strip().lower() for f in required_features if f.strip()})
    prefs_norm: list[str] = sorted({p.strip().lower() for p in optional_preferences if p.strip()})
    payload: dict[str, Any] = {
        "guest_display_name": guest_display_name.strip(),
        "party_size": party_size,
        "required_features": req_norm,
        "optional_preferences": prefs_norm,
        "service_notes": (service_notes or "").strip(),
    }

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        if not payload["guest_display_name"]:
            raise AppError(422, "VALIDATION_ERROR", "Display name is required.")
        from app.services.onboarding_service import require_live_reservations

        await require_live_reservations(session, oid)
        snapshot = await load_outlet_snapshot(session, oid, now_utc=ctx.now_utc)
        local_date = ctx.now_utc.astimezone(ZoneInfo(tz_name)).date()

        prior_rows = await load_queue_party_rows(session, oid)
        prior_parties = [
            (
                int(r["party_size"]),
                list(r["required_features"] or []),
                list(r["optional_preferences"] or []),
            )
            for r in prior_rows
            if r["state"] == "WAITING"
        ]
        est = estimate_wait_for_party(
            snapshot,
            party_size=party_size,
            required_features=req_norm,
            optional_preferences=prefs_norm,
            prior_parties=prior_parties,
        )

        contact_id: UUID | None = None
        if contact_value and contact_value.strip():
            contact_id = uuid4()
            await session.execute(
                text(
                    """
                    INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                    VALUES (:cid, :oid, :name, :method, :val)
                    """
                ),
                {
                    "cid": contact_id,
                    "oid": oid,
                    "name": payload["guest_display_name"],
                    "method": (contact_method or "phone").strip().lower(),
                    "val": contact_value.strip(),
                },
            )

        qid = uuid4()
        ref = generate_reference_code(f"Q{ctx.outlet_code[-2:]}")
        raw_token = generate_token()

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
                "oid": oid,
                "ref": ref,
                "name": payload["guest_display_name"],
                "cid": contact_id,
                "psize": party_size,
                "sdate": local_date,
                "now": ctx.now_utc,
                "req": json.dumps(payload["required_features"]),
                "prefs": json.dumps(payload["optional_preferences"]),
                "notes": payload["service_notes"] or None,
                "low": est.range_low_minutes,
                "high": est.range_high_minutes,
                "estatus": est.estimate_status,
                "expl": est.explanation,
                "rcodes": json.dumps(list(est.reason_codes)),
            },
        )

        grant_expiry = max(datetime.now(UTC), ctx.now_utc) + timedelta(days=7)
        await session.execute(
            text(
                """
                INSERT INTO guest_grants (
                    id, outlet_id, resource_type, resource_id, token_digest, expires_at
                ) VALUES (
                    :id, :oid, 'QUEUE_ENTRY', :qid, :digest, :exp
                )
                """
            ),
            {
                "id": uuid4(),
                "oid": oid,
                "qid": qid,
                "digest": hash_token(raw_token),
                "exp": grant_expiry,
            },
        )

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=oid,
            revision=rev,
            actor=actor,
            source="qr_queue",
            action="QUEUE_JOINED",
            entity_type="QUEUE_ENTRY",
            entity_id=qid,
            reason=est.action,
            occurred_at=ctx.now_utc,
            metadata={"party_size": party_size, "range": [est.range_low_minutes, est.range_high_minutes]},
        )

        body: dict[str, Any] = {
            "id": str(qid),
            "outlet_slug": outlet["slug"],
            "reference_code": ref,
            "party_size": party_size,
            "state": "WAITING",
            "estimate_status": est.estimate_status,
            "wait_low_minutes": est.range_low_minutes,
            "wait_high_minutes": est.range_high_minutes,
            "explanation": est.explanation,
            "joined_at": ctx.now_utc.isoformat(),
            "estimate_as_of_utc": ctx.now_utc.isoformat(),
            "local_as_of": format_local_iso(ctx.now_utc, tz_name),
            "offer": None,
            "version": 1,
            "queue_token": raw_token,
        }
        return CommandOutcome(status_code=201, body=body, new_revision=rev)

    return await execute_capacity_command(
        session,
        outlet_id=oid,
        actor=actor,
        operation="join_queue",
        idempotency_key=idempotency_key,
        target_id=None,
        expected_version=None,
        payload=payload,
        handler=_handle,
        clock_override=clock_override,
        on_commit_notify=notify_outlet_revision,
    )


async def get_queue_entry_guest(
    session: AsyncSession,
    *,
    queue_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    if actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Missing outlet scope.")
    if actor.role == "guest" and (
        actor.grant_resource_type != "QUEUE_ENTRY" or actor.grant_resource_id != queue_id
    ):
        raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")

    oid = actor.outlet_id
    async with session.begin():
        await set_tenant_context(session, oid)
        if actor.role != "guest":
            await verify_staff_membership(session, actor, oid, min_role="host")
        row = (
            await session.execute(
                text(
                    """
                    SELECT q.*, o.timezone
                    FROM queue_entries q
                    JOIN outlets o ON o.id = q.outlet_id
                    WHERE q.outlet_id = :oid AND q.id = :qid
                    """
                ),
                {"oid": oid, "qid": queue_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")
        offer_row = None
        if row["active_offer_id"] is not None:
            offer_row = (
                await session.execute(
                    text("SELECT * FROM offers WHERE outlet_id = :oid AND id = :offer_id"),
                    {"oid": oid, "offer_id": row["active_offer_id"]},
                )
            ).mappings().first()
        tz_name = str(row["timezone"])
        now_utc = effective_now_utc(
            (
                await session.execute(
                    text("SELECT demo_clock_utc FROM outlet_state WHERE outlet_id = :oid"),
                    {"oid": oid},
                )
            ).scalar()
        )
        snapshot = await load_outlet_snapshot(session, oid, now_utc=now_utc)
        queue_rows = await load_queue_party_rows(session, oid)
        decisions = decisions_for_queue_rows(snapshot, queue_rows, now=now_utc)
        live_row = dict(row)
        live_row["offer_status"] = offer_row["status"] if offer_row else None
        decision = decisions.get(str(queue_id))
        if decision is not None:
            overlay = overlay_queue_row(
                {
                    **live_row,
                    "id": str(live_row["id"]),
                    "explanation": live_row["explanation_text"],
                    "reason_codes": list(live_row["reason_codes"] or []),
                },
                decision,
            )
            live_row["wait_low_minutes"] = overlay["wait_low_minutes"]
            live_row["wait_high_minutes"] = overlay["wait_high_minutes"]
            live_row["estimate_status"] = overlay["estimate_status"]
            live_row["explanation_text"] = overlay["explanation"]
            live_row["quoted_wait_low_minutes"] = overlay.get("quoted_wait_low_minutes")
            live_row["quoted_wait_high_minutes"] = overlay.get("quoted_wait_high_minutes")
            live_row["quoted_at"] = row.get("quoted_at")
            live_row["current_status"] = overlay.get("current_status")
            live_row["decision"] = overlay.get("decision")
    return _serialize_queue_guest(live_row, dict(offer_row) if offer_row else None, tz_name)


async def guest_queue_action(
    session: AsyncSession,
    *,
    queue_id: UUID,
    actor: Actor,
    action: str,
    idempotency_key: str,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    if actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Missing outlet scope.")
    if actor.role == "guest" and (
        actor.grant_resource_type != "QUEUE_ENTRY" or actor.grant_resource_id != queue_id
    ):
        raise AppError(403, "FORBIDDEN", "Not authorized for this queue entry.")

    oid = actor.outlet_id
    norm_action = action.strip().lower()
    if norm_action not in {"acknowledge", "leave"}:
        raise AppError(422, "INVALID_ACTION", "Action must be 'acknowledge' or 'leave'.")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        row = (
            await session.execute(
                text("SELECT * FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
                {"oid": oid, "qid": queue_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "QUEUE_NOT_FOUND", "Queue entry not found.")

        if norm_action == "acknowledge":
            if row["state"] != "OFFERED" or row["active_offer_id"] is None:
                raise AppError(409, "NO_ACTIVE_OFFER", "No active table offer to acknowledge.")
            offer = (
                await session.execute(
                    text("SELECT * FROM offers WHERE outlet_id = :oid AND id = :offer_id"),
                    {"oid": oid, "offer_id": row["active_offer_id"]},
                )
            ).mappings().first()
            if offer is None or offer["status"] not in {"ACTIVE", "ACKNOWLEDGED"}:
                raise AppError(410, "OFFER_EXPIRED", "This offer is no longer active.")
            if offer["expires_at"].astimezone(UTC) <= ctx.now_utc:
                raise AppError(410, "OFFER_EXPIRED", "This offer has expired.")

            # Acknowledgement keeps the SAME deadline and does NOT mark seated!
            await session.execute(
                text(
                    """
                    UPDATE offers
                    SET status = 'ACKNOWLEDGED',
                        acknowledged_at = COALESCE(acknowledged_at, :now)
                    WHERE outlet_id = :oid AND id = :offer_id
                    """
                ),
                {"oid": oid, "offer_id": offer["id"], "now": ctx.now_utc},
            )
            updated_offer = (
                await session.execute(
                    text("SELECT * FROM offers WHERE outlet_id = :oid AND id = :offer_id"),
                    {"oid": oid, "offer_id": offer["id"]},
                )
            ).mappings().one()
            rev = ctx.revision + 1
            await record_event(
                session,
                outlet_id=oid,
                revision=rev,
                actor=actor,
                source="qr_queue",
                action="OFFER_ACKNOWLEDGED",
                entity_type="QUEUE_ENTRY",
                entity_id=queue_id,
                reason=None,
                occurred_at=ctx.now_utc,
                metadata={"offer_id": str(offer["id"])},
            )
            body = _serialize_queue_guest(dict(row), dict(updated_offer), ctx.timezone)
            return CommandOutcome(status_code=200, body=body, new_revision=rev)

        # leave
        if row["state"] == "LEFT":
            return CommandOutcome(
                status_code=200,
                body=_serialize_queue_guest(dict(row), None, ctx.timezone),
                new_revision=ctx.revision,
            )
        if row["state"] in {"SEATED", "COMPLETED"}:
            raise AppError(409, "ALREADY_SEATED", "Party is already seated.")

        if row["active_offer_id"] is not None:
            offer = (
                await session.execute(
                    text("SELECT allocation_id FROM offers WHERE outlet_id = :oid AND id = :offer_id"),
                    {"oid": oid, "offer_id": row["active_offer_id"]},
                )
            ).mappings().first()
            if offer is not None:
                await session.execute(
                    text(
                        """
                        UPDATE claims SET active = false, released_at = :now
                        WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                        """
                    ),
                    {"oid": oid, "aid": offer["allocation_id"], "now": ctx.now_utc},
                )
            await session.execute(
                text(
                    """
                    UPDATE offers SET status = 'CANCELLED', closed_at = :now
                    WHERE outlet_id = :oid AND id = :offer_id
                    """
                ),
                {"oid": oid, "offer_id": row["active_offer_id"], "now": ctx.now_utc},
            )

        updated = (
            await session.execute(
                text(
                    """
                    UPDATE queue_entries
                    SET state = 'LEFT',
                        active_offer_id = NULL,
                        left_at = :now,
                        version = version + 1,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :qid
                    RETURNING *
                    """
                ),
                {"oid": oid, "qid": queue_id, "now": ctx.now_utc},
            )
        ).mappings().one()
        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=oid,
            revision=rev,
            actor=actor,
            source="qr_queue",
            action="QUEUE_LEFT",
            entity_type="QUEUE_ENTRY",
            entity_id=queue_id,
            reason="Guest left waitlist",
            occurred_at=ctx.now_utc,
        )
        return CommandOutcome(
            status_code=200,
            body=_serialize_queue_guest(dict(updated), None, ctx.timezone),
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=oid,
        actor=actor,
        operation=f"queue_{norm_action}",
        idempotency_key=idempotency_key,
        target_id=str(queue_id),
        expected_version=None,
        payload={"action": norm_action},
        handler=_handle,
        clock_override=clock_override,
        on_commit_notify=notify_outlet_revision,
    )


async def get_floor_snapshot(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    at_offset_minutes: int = 0,
    clock_override: Clock | None = None,
) -> dict[str, Any]:
    if at_offset_minutes < 0 or at_offset_minutes > 90:
        raise AppError(422, "INVALID_OFFSET", "Forecast slider offset must be between 0 and 90 minutes.")

    async with session.begin():
        await set_tenant_context(session, outlet_id)
        member = await verify_staff_membership(session, actor, outlet_id, min_role="cleaner")
        is_server = member["role"] in {"server", "cleaner"}
        section_scope = member["section_scope"] if member["role"] == "server" else None

        outlet = (
            await session.execute(
                text(
                    """
                    SELECT o.id, o.code, o.slug, o.name, o.timezone,
                           o.pilot_mode, o.is_synthetic,
                           org.name AS organization_name,
                           s.revision, s.demo_clock_utc, s.sales_paused
                    FROM outlets o
                    JOIN organizations org ON org.id = o.organization_id
                    JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().one()

        now_utc = effective_now_utc(outlet["demo_clock_utc"], override=clock_override)
        view_utc = now_utc + timedelta(minutes=at_offset_minutes)
        tz_name = str(outlet["timezone"])
        local_dt = now_utc.astimezone(ZoneInfo(tz_name))
        settings = get_settings()

        service_row = (
            await session.execute(
                text(
                    """
                    SELECT name, service_date, open_time, close_time, opens_at_utc, closes_at_utc, is_closed
                    FROM services
                    WHERE outlet_id = :oid AND service_date = :sdate
                    ORDER BY opens_at_utc
                    LIMIT 1
                    """
                ),
                {"oid": outlet_id, "sdate": local_dt.date()},
            )
        ).mappings().first()
        current_shift: dict[str, Any] = {
            "name": str(service_row["name"]) if service_row else "Closed",
            "service_date": str(service_row["service_date"]) if service_row else local_dt.date().isoformat(),
            "open_label": (
                format_local_12h(service_row["opens_at_utc"], tz_name) if service_row else "—"
            ),
            "close_label": (
                format_local_12h(service_row["closes_at_utc"], tz_name) if service_row else "—"
            ),
            "is_open": bool(
                service_row
                and not service_row["is_closed"]
                and service_row["opens_at_utc"].astimezone(UTC)
                <= now_utc
                < service_row["closes_at_utc"].astimezone(UTC)
            ),
        }

        pol_row = (
            await session.execute(
                text(
                    """
                    SELECT * FROM policies
                    WHERE outlet_id = :oid
                    ORDER BY version DESC
                    LIMIT 1
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        policy_summary = {
            "late_grace_minutes": int(pol_row["late_grace_minutes"]) if pol_row else 10,
            "early_checkin_minutes": int(pol_row["early_checkin_minutes"]) if pol_row else 15,
        }

        floor = (
            await session.execute(
                text(
                    """
                    SELECT id, version_number, layout_metadata FROM floor_versions
                    WHERE outlet_id = :oid AND status = 'PUBLISHED'
                    LIMIT 1
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()

        sections_list: list[dict[str, Any]] = []
        tables_list: list[dict[str, Any]] = []
        combos_list: list[dict[str, Any]] = []
        alerts: list[dict[str, Any]] = []

        tbl_rows: Sequence[Any] = ()
        sess_rows: Sequence[Any] = ()
        claim_rows: Sequence[Any] = ()
        closure_rows: Sequence[Any] = ()
        combo_rows: Sequence[Any] = ()
        members_by_combo: dict[UUID, list[UUID]] = {}
        q_rows: Sequence[Any] = ()

        if floor is not None:
            fid = floor["id"]
            sec_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, code, name, min_coverage, sort_order, floor_name, color, unavailable
                        FROM sections
                        WHERE outlet_id = :oid AND floor_version_id = :fid
                        ORDER BY sort_order, code
                        """
                    ),
                    {"oid": outlet_id, "fid": fid},
                )
            ).mappings().all()
            sections_list = [
                {
                    "id": str(r["id"]),
                    "code": r["code"],
                    "name": r["name"],
                    "min_coverage": int(r["min_coverage"]),
                    "floor_name": r["floor_name"] or "Ground Floor",
                    "color": r["color"] or "#0F766E",
                    "unavailable": bool(r["unavailable"]),
                }
                for r in sec_rows
                if not is_server or not section_scope or r["code"] == section_scope
            ]

            tbl_rows = (
                await session.execute(
                    text(
                        """
                        SELECT t.*, s.code AS section_code, s.name AS section_name
                        FROM tables t
                        JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                        WHERE t.outlet_id = :oid AND t.floor_version_id = :fid
                        ORDER BY t.label
                        """
                    ),
                    {"oid": outlet_id, "fid": fid},
                )
            ).mappings().all()

            sess_rows = (
                await session.execute(
                    text(
                        """
                        SELECT ts.*, b.reference_code AS booking_ref, b.guest_display_name
                        FROM table_sessions ts
                        LEFT JOIN bookings b ON b.outlet_id = ts.outlet_id AND b.id = ts.booking_id
                        WHERE ts.outlet_id = :oid AND ts.reset_at IS NULL
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            sess_by_table = {r["table_id"]: dict(r) for r in sess_rows}

            claim_rows = (
                await session.execute(
                    text(
                        """
                        SELECT c.allocation_id, c.table_id, c.owner_type, c.owner_id,
                               lower(c.window_utc) AS start_utc, upper(c.window_utc) AS end_utc,
                               b.reference_code, b.guest_display_name, b.party_size, b.required_features
                        FROM claims c
                        LEFT JOIN bookings b ON c.owner_type IN ('BOOKING', 'HOLD')
                            AND b.outlet_id = c.outlet_id AND b.id = c.owner_id
                        WHERE c.outlet_id = :oid AND c.active = true
                        ORDER BY lower(c.window_utc)
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            claims_by_table: dict[UUID, list[dict[str, Any]]] = {}
            for cr in claim_rows:
                claims_by_table.setdefault(cr["table_id"], []).append(dict(cr))

            closure_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, table_id, closure_type, reason,
                               lower(window_utc) AS start_utc, upper(window_utc) AS end_utc
                        FROM closures
                        WHERE outlet_id = :oid AND active = true
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            closures_by_table: dict[UUID, list[dict[str, Any]]] = {}
            for cl in closure_rows:
                closures_by_table.setdefault(cl["table_id"], []).append(dict(cl))

            for tr in tbl_rows:
                if is_server and section_scope and tr["section_code"] != section_scope:
                    continue
                pid = tr["physical_table_id"]
                sess = sess_by_table.get(pid)
                t_claims = claims_by_table.get(pid, [])
                t_closures = closures_by_table.get(pid, [])

                # Physical status
                active_closure = next(
                    (
                        cl
                        for cl in t_closures
                        if cl["start_utc"].astimezone(UTC) <= view_utc < cl["end_utc"].astimezone(UTC)
                    ),
                    None,
                )
                if active_closure is not None:
                    phys_state = "CLOSED"
                elif sess is not None:
                    if sess["meal_stage"] == "CLEANING" or sess["departed_at"] is not None:
                        phys_state = "CLEANING"
                    else:
                        phys_state = "OCCUPIED"
                else:
                    phys_state = "READY"

                # Next protected booking/hold/offer claim
                upcoming = [
                    c
                    for c in t_claims
                    if c["owner_type"] in {"BOOKING", "HOLD", "OFFER"}
                    and c["end_utc"].astimezone(UTC) > view_utc
                ]
                next_claim = upcoming[0] if upcoming else None
                next_label = None
                upcoming_protect_label = None
                if next_claim is not None:
                    start_local = format_local_12h(next_claim["start_utc"], tz_name)
                    if next_claim["owner_type"] == "BOOKING":
                        upcoming_protect_label = f"Protected {start_local.upper()}"
                        if phys_state == "READY":
                            next_label = f"Ready now · protected at {start_local}"
                        else:
                            next_label = f"Protected at {start_local}"
                    elif next_claim["owner_type"] == "HOLD":
                        upcoming_protect_label = f"Held {start_local.upper()}"
                        next_label = f"Held for {start_local}"
                    elif next_claim["owner_type"] == "OFFER":
                        upcoming_protect_label = "Offer pending"
                        next_label = "Active queue offer"
                elif phys_state == "READY":
                    next_label = "Ready now"

                # Overrun & alert detection
                if sess is not None:
                    high = sess["expected_ready_high_utc"]
                    if high is not None and now_utc >= high.astimezone(UTC):
                        alerts.append(
                            {
                                "type": "OVERRUN",
                                "severity": "high",
                                "title": f"{tr['label']} running over",
                                "table_label": tr["label"],
                                "recommended_action": f"Check with {tr['label']} and review upcoming commitments.",
                                "message": f"{tr['label']} has passed expected ready time ({format_local_12h(high, tz_name)}). Host review required.",
                            }
                        )
                    if sess["service_notes"] and sess["notes_deleted_at"] is None and sess["notes_acknowledged_at"] is None:
                        alerts.append(
                            {
                                "type": "NOTES_UNACKNOWLEDGED",
                                "severity": "medium",
                                "title": f"Unacknowledged note on {tr['label']}",
                                "table_label": tr["label"],
                                "session_id": str(sess["id"]),
                                "recommended_action": "Review and acknowledge the service or allergy note.",
                                "message": f"{tr['label']} has unacknowledged allergy/service notes.",
                            }
                        )

                if phys_state == "CLOSED":
                    for c in t_claims:
                        if c["owner_type"] == "BOOKING":
                            alerts.append(
                                {
                                    "type": "CLOSURE_IMPACTS_BOOKING",
                                    "severity": "high",
                                    "title": f"Closed table affects {c['reference_code']}",
                                    "table_label": tr["label"],
                                    "booking_id": str(c["owner_id"]),
                                    "recommended_action": "Reassign the reservation or contact the guest.",
                                    "message": f"Closed table {tr['label']} has protected booking {c['reference_code']}. Reassign or contact guest.",
                                }
                            )

                elapsed_min = (
                    max(0, int((now_utc - sess["seated_at"].astimezone(UTC)).total_seconds() // 60))
                    if sess is not None
                    else None
                )

                tables_list.append(
                    {
                        "id": str(pid),
                        "label": tr["label"],
                        "section_code": tr["section_code"],
                        "section_name": tr["section_name"],
                        "seats": int(tr["seats"]),
                        "min_party_size": int(tr.get("min_party_size") or 1),
                        "shape": tr.get("shape") or "rect",
                        "rotation": int(tr.get("rotation") or 0),
                        "floor_name": tr.get("floor_name") or "Ground Floor",
                        "locked": bool(tr.get("locked") or False),
                        "x": int(tr["x"]),
                        "y": int(tr["y"]),
                        "width": int(tr["width"]),
                        "height": int(tr["height"]),
                        "verified_features": list(tr["verified_features"] or []),
                        "optional_attributes": list(tr["optional_attributes"] or []),
                        "physical_state": phys_state,
                        "status_label": next_label or phys_state,
                        "upcoming_protect_label": upcoming_protect_label,
                        "closure_reason": str(active_closure["reason"]) if active_closure else None,
                        "session": (
                            {
                                "id": str(sess["id"]),
                                "visit_id": str(sess["visit_id"]) if sess["visit_id"] else None,
                                "party_size": int(sess["party_size"]),
                                "meal_stage": sess["meal_stage"],
                                "seated_at": sess["seated_at"].astimezone(UTC).isoformat(),
                                "stage_updated_at": (
                                    (sess.get("stage_updated_at") or sess.get("updated_at") or sess["seated_at"])
                                    .astimezone(UTC)
                                    .isoformat()
                                ),
                                "elapsed_minutes": elapsed_min,
                                "expected_ready_low_utc": (
                                    sess["expected_ready_low_utc"].astimezone(UTC).isoformat()
                                    if sess["expected_ready_low_utc"]
                                    else None
                                ),
                                "expected_ready_utc": (
                                    sess["expected_ready_utc"].astimezone(UTC).isoformat()
                                    if sess["expected_ready_utc"]
                                    else None
                                ),
                                "expected_ready_high_utc": (
                                    sess["expected_ready_high_utc"].astimezone(UTC).isoformat()
                                    if sess["expected_ready_high_utc"]
                                    else None
                                ),
                                "overrun_flagged": bool(
                                    sess["overrun_flagged"]
                                    or (
                                        sess["expected_ready_high_utc"] is not None
                                        and now_utc >= sess["expected_ready_high_utc"].astimezone(UTC)
                                    )
                                ),
                                "departed_at": (
                                    sess["departed_at"].astimezone(UTC).isoformat()
                                    if sess["departed_at"]
                                    else None
                                ),
                                "service_notes": (
                                    sess["service_notes"]
                                    if sess["notes_deleted_at"] is None
                                    else None
                                ),
                                "notes_acknowledged": sess["notes_acknowledged_at"] is not None,
                                "version": int(sess["version"]),
                            }
                            if sess is not None
                            else None
                        ),
                        "next_commitment": (
                            {
                                "owner_type": next_claim["owner_type"],
                                "owner_id": str(next_claim["owner_id"]),
                                "reference_code": next_claim["reference_code"],
                                "guest_display_name": (
                                    None if is_server else next_claim["guest_display_name"]
                                ),
                                "party_size": next_claim["party_size"],
                                "required_features": list(next_claim["required_features"] or []),
                                "start_utc": next_claim["start_utc"].astimezone(UTC).isoformat(),
                                "end_utc": next_claim["end_utc"].astimezone(UTC).isoformat(),
                                "local_start_label": format_local_12h(next_claim["start_utc"], tz_name),
                            }
                            if next_claim is not None
                            else None
                        ),
                    }
                )

            combo_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, label, effective_seats, verified_features, optional_attributes, approved
                        FROM combinations
                        WHERE outlet_id = :oid AND floor_version_id = :fid
                        ORDER BY label
                        """
                    ),
                    {"oid": outlet_id, "fid": fid},
                )
            ).mappings().all()
            if combo_rows:
                cids = [cr["id"] for cr in combo_rows]
                cm_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT combination_id, physical_table_id
                            FROM combination_members
                            WHERE outlet_id = :oid AND combination_id = ANY(:cids)
                            ORDER BY combination_id, physical_table_id
                            """
                        ),
                        {"oid": outlet_id, "cids": cids},
                    )
                ).mappings().all()
                for cm in cm_rows:
                    members_by_combo.setdefault(cm["combination_id"], []).append(cm["physical_table_id"])
            for cr in combo_rows:
                mids = members_by_combo.get(cr["id"], [])
                combos_list.append(
                    {
                        "id": str(cr["id"]),
                        "label": cr["label"],
                        "effective_seats": int(cr["effective_seats"]),
                        "member_table_ids": [str(m) for m in mids],
                        "verified_features": list(cr["verified_features"] or []),
                        "optional_attributes": list(cr["optional_attributes"] or []),
                        "approved": bool(cr["approved"]),
                    }
                )

        # Map physical_table_id -> label and owner_id -> assigned table IDs/labels for bookings & offers
        pid_to_label = {t["id"]: t["label"] for t in tables_list}
        booking_claims_map: dict[str, list[str]] = {}
        if floor is not None:
            for cr_list in claims_by_table.values():
                for cr_item in cr_list:
                    if cr_item["owner_type"] in {"BOOKING", "HOLD"}:
                        booking_claims_map.setdefault(str(cr_item["owner_id"]), []).append(
                            str(cr_item["table_id"])
                        )

        # Upcoming bookings (hidden from servers per PRD: no guest directory)
        bookings_list: list[dict[str, Any]] = []
        queue_list: list[dict[str, Any]] = []
        if not is_server:
            b_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, reference_code, source, party_size, status,
                               scheduled_start_utc, scheduled_end_utc,
                               required_features, optional_preferences,
                               service_notes, notes_deleted_at, notes_acknowledged_at,
                               guest_display_name, needs_staff_review, review_reason,
                               checked_in_at, seated_at, version
                        FROM bookings
                        WHERE outlet_id = :oid
                          AND status IN ('HELD', 'CONFIRMED', 'CHECKED_IN', 'NEEDS_REVIEW')
                        ORDER BY scheduled_start_utc, reference_code
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            for br in b_rows:
                sched = br["scheduled_start_utc"].astimezone(UTC)
                late_min = int((now_utc - sched).total_seconds() // 60)
                if br["status"] == "CONFIRMED" and late_min >= 10:
                    alerts.append(
                        {
                            "type": "LATE_ARRIVAL",
                            "severity": "medium",
                            "title": f"{br['guest_display_name']} is {late_min} min late",
                            "booking_id": str(br["id"]),
                            "reference_code": br["reference_code"],
                            "recommended_action": "Call the guest or review whether to release the table.",
                            "message": f"{br['reference_code']} ({br['guest_display_name']}) is {late_min} min late — grace elapsed, host review required.",
                        }
                    )
                if br["status"] == "NEEDS_REVIEW":
                    alerts.append(
                        {
                            "type": "EXTERNAL_CONFLICT",
                            "severity": "high",
                            "title": f"Booking conflict: {br['reference_code']}",
                            "booking_id": str(br["id"]),
                            "reference_code": br["reference_code"],
                            "recommended_action": "Assign a safe alternative table or contact the guest.",
                            "message": f"Conflict reconciliation required for {br['reference_code']}: {br['review_reason']}",
                        }
                    )
                assigned_ids = sorted(set(booking_claims_map.get(str(br["id"]), [])))
                assigned_labels = sorted(pid_to_label[i] for i in assigned_ids if i in pid_to_label)
                bookings_list.append(
                    {
                        "id": str(br["id"]),
                        "reference_code": br["reference_code"],
                        "source": br["source"],
                        "party_size": int(br["party_size"]),
                        "status": br["status"],
                        "scheduled_start_utc": sched.isoformat(),
                        "scheduled_end_utc": br["scheduled_end_utc"].astimezone(UTC).isoformat(),
                        "local_time_label": format_local_12h(sched, tz_name),
                        "required_features": list(br["required_features"] or []),
                        "optional_preferences": list(br["optional_preferences"] or []),
                        "service_notes": (
                            br["service_notes"] if br["notes_deleted_at"] is None else None
                        ),
                        "notes_acknowledged": br["notes_acknowledged_at"] is not None,
                        "guest_display_name": br["guest_display_name"],
                        "needs_staff_review": bool(br["needs_staff_review"]),
                        "review_reason": br["review_reason"],
                        "checked_in_at": (
                            br["checked_in_at"].astimezone(UTC).isoformat()
                            if br["checked_in_at"]
                            else None
                        ),
                        "late_minutes": max(0, late_min),
                        "assigned_table_ids": assigned_ids,
                        "assigned_table_labels": assigned_labels,
                        "version": int(br["version"]),
                    }
                )

            q_rows = (
                await session.execute(
                    text(
                        """
                        SELECT q.*, o.id AS offer_id, o.status AS offer_status,
                               o.expires_at AS offer_expires_at, o.acknowledged_at AS offer_ack_at,
                               o.table_ids AS offer_table_ids,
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
            for qr in q_rows:
                if qr["state"] == "OFFERED" and qr["offer_expires_at"]:
                    rem = int((qr["offer_expires_at"].astimezone(UTC) - now_utc).total_seconds())
                    if rem <= 120:
                        alerts.append(
                            {
                                "type": "OFFER_EXPIRING",
                                "severity": "medium",
                                "queue_entry_id": str(qr["id"]),
                                "message": f"Offer for {qr['guest_display_name']} expires in {max(0, rem)}s.",
                            }
                        )
                if qr["state"] == "REVIEW":
                    alerts.append(
                        {
                            "type": "QUEUE_REVIEW",
                            "severity": "medium",
                            "queue_entry_id": str(qr["id"]),
                            "message": f"Queue entry {qr['guest_display_name']} requires host review ({qr['review_reason']}).",
                        }
                    )
                if int(qr["skip_count"]) >= 2:
                    alerts.append(
                        {
                            "type": "QUEUE_SKIP_ALERT",
                            "severity": "medium",
                            "queue_entry_id": str(qr["id"]),
                            "message": f"{qr['guest_display_name']} has been skipped {qr['skip_count']} times.",
                        }
                    )
                elapsed_wait = max(
                    0, int((now_utc - qr["joined_at"].astimezone(UTC)).total_seconds() // 60)
                )
                if qr["state"] == "WAITING" and elapsed_wait >= 30:
                    alerts.append(
                        {
                            "type": "LONG_WAIT",
                            "severity": "medium",
                            "title": f"Long wait: {qr['guest_display_name']} ({elapsed_wait}m)",
                            "queue_entry_id": str(qr["id"]),
                            "recommended_action": "Review upcoming openings or check in with the guest.",
                            "message": f"{qr['guest_display_name']} has waited {elapsed_wait} minutes.",
                        }
                    )
                offer_tids = [str(x) for x in (qr["offer_table_ids"] or [])]
                offer_labels = sorted(pid_to_label[i] for i in offer_tids if i in pid_to_label)
                queue_list.append(
                    {
                        "id": str(qr["id"]),
                        "reference_code": qr["reference_code"],
                        "guest_display_name": qr["guest_display_name"],
                        "party_size": int(qr["party_size"]),
                        "state": qr["state"],
                        "joined_at": qr["joined_at"].astimezone(UTC).isoformat(),
                        "joined_local": format_local_12h(qr["joined_at"], tz_name),
                        "elapsed_wait_minutes": elapsed_wait,
                        "required_features": list(qr["required_features"] or []),
                        "optional_preferences": list(qr["optional_preferences"] or []),
                        "service_notes": (
                            qr["service_notes"] if qr["notes_deleted_at"] is None else None
                        ),
                        "wait_low_minutes": qr["wait_low_minutes"],
                        "wait_high_minutes": qr["wait_high_minutes"],
                        "quoted_wait_low_minutes": qr.get("quoted_wait_low_minutes", qr["wait_low_minutes"]),
                        "quoted_wait_high_minutes": qr.get("quoted_wait_high_minutes", qr["wait_high_minutes"]),
                        "quoted_at": (
                            qr["quoted_at"].astimezone(UTC).isoformat()
                            if qr.get("quoted_at") is not None
                            else qr["joined_at"].astimezone(UTC).isoformat()
                        ),
                        "estimate_status": qr["estimate_status"],
                        "explanation": qr["explanation_text"],
                        "reason_codes": list(qr["reason_codes"] or []),
                        "skip_count": int(qr["skip_count"]),
                        "skip_reasons": list(qr["skip_reasons"] or []),
                        "review_reason": qr["review_reason"],
                        "version": int(qr["version"]),
                        "offer": (
                            {
                                "id": str(qr["offer_id"]),
                                "status": qr["offer_status"],
                                "expires_at": qr["offer_expires_at"].astimezone(UTC).isoformat(),
                                "acknowledged_at": (
                                    qr["offer_ack_at"].astimezone(UTC).isoformat()
                                    if qr["offer_ack_at"]
                                    else None
                                ),
                                "table_ids": offer_tids,
                                "table_labels": offer_labels,
                            }
                            if qr["offer_id"] is not None
                            else None
                        ),
                    }
                )

            # M4 escalated WhatsApp threads
            wa_esc = (
                await session.execute(
                    text(
                        """
                        SELECT thread_id, guest_phone_ref, escalation_reason
                        FROM whatsapp_threads
                        WHERE outlet_id = :oid AND escalated = true
                        ORDER BY last_message_at DESC LIMIT 10
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            for we in wa_esc:
                alerts.append(
                    {
                        "type": "WHATSAPP_ESCALATION",
                        "severity": "high",
                        "thread_id": we["thread_id"],
                        "message": f"WhatsApp guest ({we['guest_phone_ref']}) needs host help: {we['escalation_reason']}",
                    }
                )

            # M5 external aggregator conflicts (NEEDS_REVIEW)
            ext_conflicts = (
                await session.execute(
                    text(
                        """
                        SELECT id, source, external_booking_id, guest_name, party_size, conflict_reason, interval_paused_until
                        FROM external_commitments
                        WHERE outlet_id = :oid AND status = 'NEEDS_REVIEW'
                        ORDER BY updated_at DESC LIMIT 10
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            for ec in ext_conflicts:
                alerts.append(
                    {
                        "type": "EXTERNAL_CONFLICT",
                        "severity": "high",
                        "commitment_id": str(ec["id"]),
                        "source": ec["source"],
                        "message": f"{ec['source'].upper()} conflict ({ec['external_booking_id']}, {ec['guest_name']} × {ec['party_size']}): {ec['conflict_reason']}. Online confirmations paused for overlapping window.",
                    }
                )

            if queue_list and at_offset_minutes == 0 and pol_row is not None:
                svc_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT service_date, name, opens_at_utc, closes_at_utc, is_closed
                            FROM services
                            WHERE outlet_id = :oid
                              AND service_date BETWEEN :d_start AND :d_end
                            ORDER BY opens_at_utc
                            """
                        ),
                        {
                            "oid": outlet_id,
                            "d_start": local_dt.date() - timedelta(days=1),
                            "d_end": local_dt.date() + timedelta(days=2),
                        },
                    )
                ).mappings().all()
                section_load: dict[str, int] = {}
                for sr in sess_rows:
                    section_load[sr["section_code"]] = section_load.get(sr["section_code"], 0) + 1
                snapshot = OutletSnapshot(
                    outlet_id=outlet_id,
                    outlet_code=str(outlet["code"]),
                    timezone=tz_name,
                    revision=int(outlet["revision"]),
                    as_of_utc=now_utc.astimezone(UTC),
                    policy=PolicySpec(
                        version=int(pol_row["version"]),
                        dining_minutes=int(pol_row["dining_minutes"]),
                        reset_minutes=int(pol_row["reset_minutes"]),
                        hold_ttl_seconds=int(pol_row["hold_ttl_seconds"]),
                        offer_ttl_seconds=int(pol_row["offer_ttl_seconds"]),
                        slot_interval_minutes=int(pol_row["slot_interval_minutes"]),
                        early_checkin_minutes=int(pol_row["early_checkin_minutes"]),
                        late_grace_minutes=int(pol_row["late_grace_minutes"]),
                        booking_window_days=int(pol_row["booking_window_days"]),
                        max_online_party_size=int(pol_row["max_online_party_size"]),
                        verified_features=frozenset(pol_row["verified_features"] or []),
                        optional_preferences=frozenset(pol_row["optional_preferences"] or []),
                    ),
                    services=tuple(
                        ServiceWindowSpec(
                            service_date=r["service_date"],
                            name=r["name"],
                            opens_at_utc=r["opens_at_utc"].astimezone(UTC),
                            closes_at_utc=r["closes_at_utc"].astimezone(UTC),
                            is_closed=bool(r["is_closed"]),
                        )
                        for r in svc_rows
                    ),
                    tables=tuple(
                        TableSpec(
                            physical_table_id=r["physical_table_id"],
                            label=r["label"],
                            section_code=r["section_code"],
                            seats=int(r["seats"]),
                            verified_features=frozenset(r["verified_features"] or []),
                            optional_attributes=frozenset(r["optional_attributes"] or []),
                            active=bool(r["active"]),
                        )
                        for r in tbl_rows
                    ),
                    combinations=tuple(
                        CombinationSpec(
                            combination_id=cr["id"],
                            label=cr["label"],
                            effective_seats=int(cr["effective_seats"]),
                            member_table_ids=tuple(sorted(members_by_combo.get(cr["id"], ()))),
                            verified_features=frozenset(cr["verified_features"] or []),
                            optional_attributes=frozenset(cr["optional_attributes"] or []),
                            approved=bool(cr["approved"]),
                        )
                        for cr in combo_rows
                    ),
                    claims=tuple(
                        ActiveClaimSpec(
                            allocation_id=cr["allocation_id"],
                            table_id=cr["table_id"],
                            owner_type=cr["owner_type"],
                            owner_id=cr["owner_id"],
                            window=TimeInterval(
                                start_utc=cr["start_utc"].astimezone(UTC),
                                end_utc=cr["end_utc"].astimezone(UTC),
                            ),
                        )
                        for cr in claim_rows
                    ),
                    closures=tuple(
                        ClosureSpec(
                            table_id=cl["table_id"],
                            closure_type=cl["closure_type"],
                            window=TimeInterval(
                                start_utc=cl["start_utc"].astimezone(UTC),
                                end_utc=cl["end_utc"].astimezone(UTC),
                            ),
                        )
                        for cl in closure_rows
                    ),
                    live_sessions=tuple(
                        LiveSessionSpec(
                            table_id=sr["table_id"],
                            meal_stage=sr["meal_stage"],
                            expected_ready_low_utc=(
                                sr["expected_ready_low_utc"].astimezone(UTC)
                                if sr["expected_ready_low_utc"]
                                else None
                            ),
                            expected_ready_utc=(
                                sr["expected_ready_utc"].astimezone(UTC)
                                if sr["expected_ready_utc"]
                                else None
                            ),
                            expected_ready_high_utc=(
                                sr["expected_ready_high_utc"].astimezone(UTC)
                                if sr["expected_ready_high_utc"]
                                else None
                            ),
                            overrun_flagged=bool(sr["overrun_flagged"]),
                            departed_at=sr["departed_at"].astimezone(UTC) if sr["departed_at"] else None,
                        )
                        for sr in sess_rows
                    ),
                    section_load=section_load,
                )
                decisions = decisions_for_queue_rows(
                    snapshot, [dict(r) for r in q_rows], now=now_utc
                )
                queue_list = apply_decisions_to_queue_list(queue_list, decisions)

    return {
        "outlet": {
            "id": str(outlet["id"]),
            "code": outlet["code"],
            "slug": outlet["slug"],
            "name": outlet["name"],
            "timezone": tz_name,
            "sales_paused": bool(outlet["sales_paused"]),
            "pilot_mode": str(outlet.get("pilot_mode") or "ASSISTED"),
            "is_synthetic": bool(outlet.get("is_synthetic") or False),
        },
        "policy": policy_summary,
        "organization_name": str(outlet["organization_name"]),
        "demo_features_enabled": settings.demo_features_enabled,
        "current_shift": current_shift,
        "revision": int(outlet["revision"]),
        "as_of_utc": now_utc.isoformat(),
        "view_utc": view_utc.isoformat(),
        "local_as_of": format_local_iso(now_utc, tz_name),
        "local_view": format_local_iso(view_utc, tz_name),
        "at_offset_minutes": at_offset_minutes,
        "read_only_forecast": at_offset_minutes > 0,
        "actor_role": member["role"],
        "section_scope": section_scope,
        "floor_version_number": int(floor["version_number"]) if floor else 0,
        "layout_metadata": dict(floor["layout_metadata"] or {}) if floor else {},
        "sections": sections_list,
        "tables": tables_list,
        "combinations": combos_list,
        "bookings": bookings_list,
        "queue": queue_list,
        "alerts": alerts,
        "decision_computed_at": now_utc.isoformat(),
    }


async def get_recommendations(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    party_size: int | None = None,
    required_features: list[str] | None = None,
    queue_entry_id: UUID | None = None,
    booking_id: UUID | None = None,
    clock_override: Clock | None = None,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        outlet = (
            await session.execute(
                text(
                    """
                    SELECT o.code, o.timezone, s.revision, s.demo_clock_utc
                    FROM outlets o JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().one()
        tz_name = str(outlet["timezone"])
        now_utc = effective_now_utc(outlet["demo_clock_utc"], override=clock_override)
        snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=now_utc)

        target_size = party_size
        target_req = list(required_features or [])
        target_prefs: list[str] = []
        has_active_target = party_size is not None
        exclude_alloc: frozenset[UUID] = frozenset()

        if queue_entry_id is not None:
            q_row = (
                await session.execute(
                    text(
                        """
                        SELECT party_size, required_features, optional_preferences
                        FROM queue_entries
                        WHERE outlet_id = :oid AND id = :qid
                        """
                    ),
                    {"oid": outlet_id, "qid": queue_entry_id},
                )
            ).mappings().first()
            if q_row is not None:
                target_size = int(q_row["party_size"])
                target_req = list(q_row["required_features"] or [])
                target_prefs = list(q_row["optional_preferences"] or [])
                has_active_target = True
        elif booking_id is not None:
            b_row = (
                await session.execute(
                    text(
                        """
                        SELECT party_size, required_features, optional_preferences, active_allocation_id
                        FROM bookings
                        WHERE outlet_id = :oid AND id = :bid
                        """
                    ),
                    {"oid": outlet_id, "bid": booking_id},
                )
            ).mappings().first()
            if b_row is not None:
                target_size = int(b_row["party_size"])
                target_req = list(b_row["required_features"] or [])
                target_prefs = list(b_row["optional_preferences"] or [])
                if b_row["active_allocation_id"] is not None:
                    exclude_alloc = frozenset({b_row["active_allocation_id"]})
                has_active_target = True
        elif target_size is None:
            first_q = (
                await session.execute(
                    text(
                        """
                        SELECT party_size, required_features, optional_preferences FROM queue_entries
                        WHERE outlet_id = :oid AND state = 'WAITING'
                        ORDER BY joined_at, created_at, id LIMIT 1
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().first()
            if first_q is not None:
                target_size = int(first_q["party_size"])
                target_req = list(first_q["required_features"] or [])
                target_prefs = list(first_q["optional_preferences"] or [])
                has_active_target = True
            else:
                target_size = 4

        resolved_size: int = target_size if target_size is not None else 4
        queue_rows = await load_queue_party_rows(session, outlet_id)
        selected_decision = None
        if queue_entry_id is not None:
            selected_decision = decisions_for_queue_rows(snapshot, queue_rows, now=now_utc).get(
                str(queue_entry_id)
            )
        elif booking_id is None and has_active_target:
            first_waiting = next((r for r in queue_rows if r["state"] == "WAITING"), None)
            if first_waiting is not None:
                selected_decision = decisions_for_queue_rows(snapshot, queue_rows, now=now_utc).get(
                    str(first_waiting["id"])
                )
        est = estimate_wait_for_party(
            snapshot,
            party_size=resolved_size,
            required_features=target_req,
            optional_preferences=target_prefs,
        )
        rec_action = est.action
        rec_low = est.range_low_minutes
        rec_high = est.range_high_minutes
        rec_reasons = list(est.reason_codes)
        rec_expl = est.explanation
        rec_labels = list(est.candidate_labels)
        rec_ids = [str(t) for t in est.candidate_table_ids]
        rec_review = est.next_review_at_utc
        if selected_decision is not None:
            rec_action = selected_decision.action
            rec_low = selected_decision.wait_low_minutes
            rec_high = selected_decision.wait_high_minutes
            rec_reasons = list(est.reason_codes or selected_decision.reason_codes)
            rec_expl = selected_decision.explanation
            rec_labels = list(
                selected_decision.recommended_table_labels or selected_decision.candidate_labels
            )
            rec_ids = [
                str(t)
                for t in (
                    selected_decision.recommended_table_ids or selected_decision.candidate_table_ids
                )
            ]
            rec_review = selected_decision.next_review_at

        # Build plain-language per-table guidance without exposing raw reason codes
        imm_win = build_planning_window(now_utc, snapshot.policy)
        imm_plan = evaluate_candidates(
            snapshot,
            party_size=resolved_size,
            window=imm_win,
            required_features=target_req,
            optional_preferences=target_prefs,
            immediate=True,
            exclude_allocation_ids=exclude_alloc,
            check_service_hours=True,
        )
        # Keep labels and IDs paired in planner order, including non-numeric labels.
        singles = [c for c in imm_plan.feasible if len(c.table_ids) == 1]
        feasible_ids = [str(c.table_ids[0]) for c in singles]
        feasible_labels = [c.labels[0] for c in singles]
        sess_by_tid = {s.table_id: s for s in snapshot.live_sessions}
        table_guidance: list[dict[str, Any]] = []
        for tbl in sorted(snapshot.tables, key=lambda t: t.label):
            if not tbl.active:
                continue
            tid_str = str(tbl.physical_table_id)
            if tid_str in feasible_ids:
                table_guidance.append(
                    {
                        "table_id": tid_str,
                        "label": tbl.label,
                        "seats": tbl.seats,
                        "status": "COMPATIBLE",
                        "plain_reason": f"{tbl.label} seats {tbl.seats} and is open for this party.",
                    }
                )
                continue
            if tbl.seats < resolved_size:
                reason_txt = f"Seats {tbl.seats} — too small for a party of {resolved_size}."
            elif not set(target_req).issubset(tbl.verified_features):
                reason_txt = "Does not have the verified access features requested."
            elif tbl.physical_table_id in sess_by_tid:
                s_obj = sess_by_tid[tbl.physical_table_id]
                stage_txt = s_obj.meal_stage.replace("_", " ").lower()
                if s_obj.meal_stage == "CLEANING":
                    reason_txt = "Needs cleaning before seating."
                else:
                    reason_txt = f"Currently occupied ({stage_txt})."
            else:
                blocking_claim = next(
                    (
                        c
                        for c in snapshot.claims
                        if c.table_id == tbl.physical_table_id and c.window.overlaps(imm_win)
                    ),
                    None,
                )
                blocking_closure = next(
                    (
                        cl
                        for cl in snapshot.closures
                        if cl.table_id == tbl.physical_table_id and cl.window.overlaps(imm_win)
                    ),
                    None,
                )
                if blocking_closure is not None:
                    reason_txt = (
                        "Temporarily closed for emergency maintenance."
                        if blocking_closure.closure_type == "EMERGENCY"
                        else "Temporarily closed."
                    )
                elif blocking_claim is not None:
                    b_time = format_local_12h(blocking_claim.window.start_utc, tz_name)
                    if blocking_claim.owner_type == "BOOKING":
                        reason_txt = f"Protected for a reservation at {b_time}."
                    elif blocking_claim.owner_type == "OFFER":
                        reason_txt = "Currently offered to a waiting party."
                    else:
                        reason_txt = f"Temporarily held for {b_time}."
                else:
                    reason_txt = "Unavailable for this service window."
            table_guidance.append(
                {
                    "table_id": tid_str,
                    "label": tbl.label,
                    "seats": tbl.seats,
                    "status": "BLOCKED",
                    "plain_reason": reason_txt,
                }
            )

        plain_summary = rec_expl
        if selected_decision is not None:
            plain_summary = selected_decision.plain_language_summary
        if not has_active_target:
            plain_summary = "No waiting parties right now. Select a guest or table to review seating options."

    return {
        "outlet": outlet["code"],
        "revision": int(outlet["revision"]),
        "as_of": format_local_iso(now_utc, tz_name),
        "party_size": resolved_size,
        "has_active_target": has_active_target,
        "action": rec_action,
        "range_minutes": (
            [rec_low, rec_high] if rec_low is not None and rec_high is not None else None
        ),
        "reasons": rec_reasons,
        "explanation": rec_expl,
        "plain_summary": plain_summary,
        "candidate_labels": rec_labels,
        "candidate_table_ids": rec_ids,
        "compatible_table_ids": feasible_ids,
        "compatible_table_labels": feasible_labels,
        "table_guidance": table_guidance,
        "next_review_at": format_local_iso(rec_review, tz_name),
        "decision": decision_to_dict(selected_decision) if selected_decision is not None else None,
        "computed_at": now_utc.isoformat(),
        "valid_until": (
            selected_decision.valid_until.isoformat() if selected_decision is not None else None
        ),
    }


async def get_outlet_context(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    include_queue: bool = False,
    clock_override: Clock | None = None,
) -> dict[str, Any]:
    """Lightweight outlet context for non-floor pages (Waitlist, Owner, Staff, Integrations)."""
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        member = await verify_staff_membership(session, actor, outlet_id, min_role="cleaner")
        is_server = member["role"] in {"server", "cleaner"}
        section_scope = member["section_scope"] if member["role"] == "server" else None

        outlet = (
            await session.execute(
                text(
                    """
                    SELECT o.id, o.code, o.slug, o.name, o.timezone,
                           o.pilot_mode, o.is_synthetic,
                           org.name AS organization_name,
                           s.revision, s.demo_clock_utc, s.sales_paused
                    FROM outlets o
                    JOIN organizations org ON org.id = o.organization_id
                    JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().one()

        now_utc = effective_now_utc(outlet["demo_clock_utc"], override=clock_override)
        tz_name = str(outlet["timezone"])
        local_dt = now_utc.astimezone(ZoneInfo(tz_name))
        settings = get_settings()

        service_row = (
            await session.execute(
                text(
                    """
                    SELECT name, service_date, open_time, close_time, opens_at_utc, closes_at_utc, is_closed
                    FROM services
                    WHERE outlet_id = :oid AND service_date = :sdate
                    ORDER BY opens_at_utc
                    LIMIT 1
                    """
                ),
                {"oid": outlet_id, "sdate": local_dt.date()},
            )
        ).mappings().first()
        current_shift: dict[str, Any] = {
            "name": str(service_row["name"]) if service_row else "Closed",
            "service_date": str(service_row["service_date"]) if service_row else local_dt.date().isoformat(),
            "open_label": format_local_12h(service_row["opens_at_utc"], tz_name) if service_row else "—",
            "close_label": format_local_12h(service_row["closes_at_utc"], tz_name) if service_row else "—",
            "is_open": bool(
                service_row
                and not service_row["is_closed"]
                and service_row["opens_at_utc"].astimezone(UTC)
                <= now_utc
                < service_row["closes_at_utc"].astimezone(UTC)
            ),
        }

        ctx_pol_row = (
            await session.execute(
                text(
                    """
                    SELECT late_grace_minutes, early_checkin_minutes
                    FROM policies
                    WHERE outlet_id = :oid
                    ORDER BY version DESC
                    LIMIT 1
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        ctx_policy = {
            "late_grace_minutes": int(ctx_pol_row["late_grace_minutes"]) if ctx_pol_row else 10,
            "early_checkin_minutes": int(ctx_pol_row["early_checkin_minutes"]) if ctx_pol_row else 15,
        }

        floor_id = await session.scalar(
            text(
                """
                SELECT id FROM floor_versions
                WHERE outlet_id = :oid AND status = 'PUBLISHED'
                LIMIT 1
                """
            ),
            {"oid": outlet_id},
        )
        sections_list: list[dict[str, Any]] = []
        tables_min: list[dict[str, str]] = []
        pid_to_label: dict[str, str] = {}
        if floor_id is not None:
            sec_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, code, name, min_coverage, sort_order, floor_name, color, unavailable
                        FROM sections
                        WHERE outlet_id = :oid AND floor_version_id = :fid
                        ORDER BY sort_order, code
                        """
                    ),
                    {"oid": outlet_id, "fid": floor_id},
                )
            ).mappings().all()
            sections_list = [
                {
                    "id": str(r["id"]),
                    "code": r["code"],
                    "name": r["name"],
                    "min_coverage": int(r["min_coverage"]),
                    "floor_name": r["floor_name"] or "Ground Floor",
                    "color": r["color"] or "#0F766E",
                    "unavailable": bool(r["unavailable"]),
                }
                for r in sec_rows
                if not is_server or not section_scope or r["code"] == section_scope
            ]
            if include_queue:
                t_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT physical_table_id, label
                            FROM tables
                            WHERE outlet_id = :oid AND floor_version_id = :fid
                            ORDER BY label
                            """
                        ),
                        {"oid": outlet_id, "fid": floor_id},
                    )
                ).mappings().all()
                for tr in t_rows:
                    tid_s = str(tr["physical_table_id"])
                    lbl = str(tr["label"])
                    tables_min.append({"id": tid_s, "label": lbl})
                    pid_to_label[tid_s] = lbl

        alerts: list[dict[str, Any]] = []
        queue_list: list[dict[str, Any]] = []
        if not is_server:
            wa_esc = (
                await session.execute(
                    text(
                        """
                        SELECT thread_id, guest_phone_ref, escalation_reason
                        FROM whatsapp_threads
                        WHERE outlet_id = :oid AND escalated = true
                        ORDER BY last_message_at DESC LIMIT 10
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            for we in wa_esc:
                alerts.append(
                    {
                        "type": "WHATSAPP_ESCALATION",
                        "severity": "high",
                        "thread_id": we["thread_id"],
                        "message": f"WhatsApp guest ({we['guest_phone_ref']}) needs host help: {we['escalation_reason']}",
                    }
                )
            ext_conflicts = (
                await session.execute(
                    text(
                        """
                        SELECT id, source, external_booking_id, guest_name, party_size, conflict_reason
                        FROM external_commitments
                        WHERE outlet_id = :oid AND status = 'NEEDS_REVIEW'
                        ORDER BY updated_at DESC LIMIT 10
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            for ec in ext_conflicts:
                alerts.append(
                    {
                        "type": "EXTERNAL_CONFLICT",
                        "severity": "high",
                        "commitment_id": str(ec["id"]),
                        "source": ec["source"],
                        "message": f"{ec['source'].upper()} conflict ({ec['external_booking_id']}, {ec['guest_name']} × {ec['party_size']}): {ec['conflict_reason']}. Online confirmations paused for overlapping window.",
                    }
                )

            if include_queue:
                q_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT q.*, o.id AS offer_id, o.status AS offer_status,
                                   o.expires_at AS offer_expires_at, o.acknowledged_at AS offer_ack_at,
                                   o.table_ids AS offer_table_ids,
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
                for qr in q_rows:
                    elapsed_wait = max(
                        0, int((now_utc - qr["joined_at"].astimezone(UTC)).total_seconds() // 60)
                    )
                    if qr["state"] == "REVIEW":
                        alerts.append(
                            {
                                "type": "QUEUE_REVIEW",
                                "severity": "medium",
                                "queue_entry_id": str(qr["id"]),
                                "message": f"Queue entry {qr['guest_display_name']} requires host review ({qr['review_reason']}).",
                            }
                        )
                    if qr["state"] == "WAITING" and elapsed_wait >= 30:
                        alerts.append(
                            {
                                "type": "LONG_WAIT",
                                "severity": "medium",
                                "title": f"Long wait: {qr['guest_display_name']} ({elapsed_wait}m)",
                                "queue_entry_id": str(qr["id"]),
                                "recommended_action": "Review upcoming openings or check in with the guest.",
                                "message": f"{qr['guest_display_name']} has waited {elapsed_wait} minutes.",
                            }
                        )
                    offer_tids = [str(x) for x in (qr["offer_table_ids"] or [])]
                    offer_labels = sorted(pid_to_label[i] for i in offer_tids if i in pid_to_label)
                    queue_list.append(
                        {
                            "id": str(qr["id"]),
                            "reference_code": qr["reference_code"],
                            "guest_display_name": qr["guest_display_name"],
                            "party_size": int(qr["party_size"]),
                            "state": qr["state"],
                            "joined_at": qr["joined_at"].astimezone(UTC).isoformat(),
                            "joined_local": format_local_12h(qr["joined_at"], tz_name),
                            "elapsed_wait_minutes": elapsed_wait,
                            "required_features": list(qr["required_features"] or []),
                            "optional_preferences": list(qr["optional_preferences"] or []),
                            "service_notes": (
                                qr["service_notes"] if qr["notes_deleted_at"] is None else None
                            ),
                            "wait_low_minutes": qr["wait_low_minutes"],
                            "wait_high_minutes": qr["wait_high_minutes"],
                            "quoted_wait_low_minutes": qr.get("quoted_wait_low_minutes", qr["wait_low_minutes"]),
                            "quoted_wait_high_minutes": qr.get("quoted_wait_high_minutes", qr["wait_high_minutes"]),
                            "quoted_at": (
                                qr["quoted_at"].astimezone(UTC).isoformat()
                                if qr.get("quoted_at") is not None
                                else qr["joined_at"].astimezone(UTC).isoformat()
                            ),
                            "estimate_status": qr["estimate_status"],
                            "explanation": qr["explanation_text"],
                            "reason_codes": list(qr["reason_codes"] or []),
                            "skip_count": int(qr["skip_count"]),
                            "skip_reasons": list(qr["skip_reasons"] or []),
                            "review_reason": qr["review_reason"],
                            "version": int(qr["version"]),
                            "offer": (
                                {
                                    "id": str(qr["offer_id"]),
                                    "status": qr["offer_status"],
                                    "expires_at": qr["offer_expires_at"].astimezone(UTC).isoformat(),
                                    "acknowledged_at": (
                                        qr["offer_ack_at"].astimezone(UTC).isoformat()
                                        if qr["offer_ack_at"]
                                        else None
                                    ),
                                    "table_ids": offer_tids,
                                    "table_labels": offer_labels,
                                }
                                if qr["offer_id"] is not None
                                else None
                            ),
                        }
                    )
                if queue_list:
                    snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=now_utc)
                    decisions = decisions_for_queue_rows(
                        snapshot, [dict(r) for r in q_rows], now=now_utc
                    )
                    queue_list = apply_decisions_to_queue_list(queue_list, decisions)

    result: dict[str, Any] = {
        "outlet": {
            "id": str(outlet["id"]),
            "code": outlet["code"],
            "slug": outlet["slug"],
            "name": outlet["name"],
            "timezone": tz_name,
            "sales_paused": bool(outlet["sales_paused"]),
            "pilot_mode": str(outlet.get("pilot_mode") or "ASSISTED"),
            "is_synthetic": bool(outlet.get("is_synthetic") or False),
        },
        "policy": ctx_policy,
        "organization_name": str(outlet["organization_name"]),
        "demo_features_enabled": settings.demo_features_enabled,
        "current_shift": current_shift,
        "revision": int(outlet["revision"]),
        "as_of_utc": now_utc.isoformat(),
        "local_as_of": format_local_iso(now_utc, tz_name),
        "actor_role": member["role"],
        "section_scope": section_scope,
        "sections": sections_list,
        "alerts": alerts,
    }
    if include_queue:
        result["tables"] = tables_min
        result["queue"] = queue_list
    return result
