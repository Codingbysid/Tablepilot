from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_system_bypass, set_tenant_context
from app.core.clock import Clock, effective_now_utc, format_local_iso
from app.core.errors import AppError
from app.core.security import (
    ROLE_RANK,
    generate_reference_code,
    generate_token,
    hash_token,
)
from app.domain.planner import (
    build_planning_window,
    evaluate_candidates,
    list_candidate_slots,
)
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    enqueue_outbox,
    execute_capacity_command,
    load_outlet_snapshot,
    record_event,
)

EDITABLE_BOOKING_STATUSES = {"HELD", "CONFIRMED"}
CANCELLABLE_BOOKING_STATUSES = {"HELD", "CONFIRMED"}


async def resolve_outlet_by_slug(session: AsyncSession, slug: str) -> dict[str, Any]:
    async with session.begin():
        await set_system_bypass(session)
        row = (
            await session.execute(
                text(
                    """
                    SELECT id, slug, code, name, timezone, currency, support_contact, active
                    FROM outlets
                    WHERE lower(slug) = lower(:slug) AND active = true
                    """
                ),
                {"slug": slug},
            )
        ).mappings().first()
    if row is None:
        raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")
    return dict(row)


async def resolve_guest_grant(session: AsyncSession, raw_token: str) -> dict[str, Any]:
    digest = hash_token(raw_token)
    async with session.begin():
        await set_system_bypass(session)
        row = (
            await session.execute(
                text(
                    """
                    SELECT id, outlet_id, resource_type, resource_id, expires_at, revoked_at
                    FROM guest_grants
                    WHERE token_digest = :digest
                    """
                ),
                {"digest": digest},
            )
        ).mappings().first()
    if row is None or row["revoked_at"] is not None:
        raise AppError(401, "INVALID_GRANT", "Private management link is invalid or revoked.")
    if row["expires_at"].astimezone(UTC) <= datetime.now(UTC):
        # Allow demo-clock contexts to validate against outlet clock in command path;
        # real expiry is checked with generous TTL on token creation.
        raise AppError(401, "GRANT_EXPIRED", "Private management link has expired.")
    return dict(row)


async def verify_staff_membership(
    session: AsyncSession,
    actor: Actor,
    outlet_id: UUID,
    min_role: str = "server",
) -> dict[str, Any]:
    if actor.role == "guest":
        raise AppError(403, "FORBIDDEN", "Staff access required.")
    row = (
        await session.execute(
            text(
                """
                SELECT id, user_id, display_name, role, section_scope, active, session_version
                FROM memberships
                WHERE outlet_id = :oid AND user_id = :uid AND active = true
                """
            ),
            {"oid": outlet_id, "uid": actor.user_id},
        )
    ).mappings().first()
    if row is None:
        raise AppError(403, "FORBIDDEN", "No active membership for this outlet.")
    if actor.session_version is not None and int(row["session_version"] or 1) != int(actor.session_version):
        raise AppError(401, "SESSION_REVOKED", "This staff session is no longer valid. Sign in again.")
    if ROLE_RANK.get(row["role"], 0) < ROLE_RANK.get(min_role, 0):
        raise AppError(403, "FORBIDDEN", f"Requires role {min_role} or higher.")
    return dict(row)


async def get_public_availability(
    session: AsyncSession,
    *,
    slug: str,
    service_date: date | None,
    party_size: int,
    required_features: list[str],
    optional_preferences: list[str],
    clock_override: Clock | None = None,
) -> dict[str, Any]:
    outlet = await resolve_outlet_by_slug(session, slug)
    oid = outlet["id"]
    async with session.begin():
        await set_tenant_context(session, oid)
        state = (
            await session.execute(
                text("SELECT demo_clock_utc, sales_paused FROM outlet_state WHERE outlet_id = :oid"),
                {"oid": oid},
            )
        ).mappings().one()
        now_utc = effective_now_utc(state["demo_clock_utc"], override=clock_override)
        resolved_date = (
            service_date
            if service_date is not None
            else now_utc.astimezone(ZoneInfo(outlet["timezone"])).date()
        )
        snapshot = await load_outlet_snapshot(
            session, oid, now_utc=now_utc, service_dates=[resolved_date]
        )
    result = list_candidate_slots(
        snapshot,
        service_date=resolved_date,
        party_size=party_size,
        required_features=required_features,
        optional_preferences=optional_preferences,
    )
    result["outlet"] = {
        "slug": outlet["slug"],
        "code": outlet["code"],
        "name": outlet["name"],
        "timezone": outlet["timezone"],
        "support_contact": outlet["support_contact"],
        "sales_paused": bool(state["sales_paused"]),
    }
    return result


def _serialize_booking_public(row: dict[str, Any], tz_name: str, *, include_contact: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(row["id"]),
        "reference_code": row["reference_code"],
        "source": row["source"],
        "status": row["status"],
        "party_size": int(row["party_size"]),
        "service_date": row["service_date"].isoformat(),
        "scheduled_start_utc": row["scheduled_start_utc"].astimezone(UTC).isoformat(),
        "scheduled_end_utc": row["scheduled_end_utc"].astimezone(UTC).isoformat(),
        "local_start": format_local_iso(row["scheduled_start_utc"], tz_name),
        "timezone": tz_name,
        "hold_expires_at": (
            row["hold_expires_at"].astimezone(UTC).isoformat() if row["hold_expires_at"] else None
        ),
        "required_features": list(row["required_features"] or []),
        "optional_preferences": list(row["optional_preferences"] or []),
        "relaxed_preferences": list(row["relaxed_preferences"] or []),
        "service_notes": row["service_notes"] if row["notes_deleted_at"] is None else None,
        "notes_acknowledged": row["notes_acknowledged_at"] is not None,
        "needs_staff_review": bool(row["needs_staff_review"]),
        "review_reason": row["review_reason"],
        "guest_display_name": row["guest_display_name"],
        "policy_snapshot": row["policy_snapshot"],
        "version": int(row["version"]),
    }
    if include_contact and row.get("contact_method"):
        data["contact_method"] = row["contact_method"]
        data["contact_value"] = row["contact_value"]
    return data


async def create_guest_hold(
    session: AsyncSession,
    *,
    slug: str,
    start_utc: datetime,
    party_size: int,
    required_features: list[str],
    optional_preferences: list[str],
    service_notes: str | None,
    idempotency_key: str,
    clock_override: Clock | None = None,
    actor_key: str = "anonymous",
    source: str = "WEB",
) -> CommandOutcome:
    outlet = await resolve_outlet_by_slug(session, slug)
    oid: UUID = outlet["id"]
    tz_name: str = outlet["timezone"]
    actor = Actor(user_id=f"public:{actor_key}", role="guest", outlet_id=oid)

    req_norm: list[str] = sorted({f.strip().lower() for f in required_features if f.strip()})
    prefs_norm: list[str] = sorted({p.strip().lower() for p in optional_preferences if p.strip()})
    payload: dict[str, Any] = {
        "start_utc": start_utc.astimezone(UTC).isoformat(),
        "party_size": party_size,
        "required_features": req_norm,
        "optional_preferences": prefs_norm,
        "service_notes": (service_notes or "").strip(),
    }

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        if ctx.sales_paused:
            raise AppError(
                503,
                "SALES_PAUSED",
                "Online bookings are temporarily paused for this outlet. Please contact staff.",
            )
        from app.services.onboarding_service import require_live_reservations

        await require_live_reservations(session, oid)
        local_date = start_utc.astimezone(ZoneInfo(tz_name)).date()
        snapshot = await load_outlet_snapshot(
            session, oid, now_utc=ctx.now_utc, service_dates=[local_date]
        )
        if party_size > snapshot.policy.max_online_party_size:
            raise AppError(
                422,
                "OVERSIZED_PARTY_NEEDS_STAFF",
                "Parties of this size require staff assistance.",
            )
        if start_utc.astimezone(UTC) < ctx.now_utc:
            raise AppError(409, "SLOT_IN_PAST", "Selected time is in the past.")

        max_date = ctx.now_utc.astimezone(ZoneInfo(tz_name)).date() + timedelta(
            days=snapshot.policy.booking_window_days
        )
        if local_date > max_date:
            raise AppError(422, "OUTSIDE_BOOKING_WINDOW", "Selected date is outside the booking window.")

        window = build_planning_window(start_utc, snapshot.policy)
        # Check M5 aggregator conflict interval pause (never allow new holds during unresolved external conflict)
        has_ext = await session.scalar(text("SELECT to_regclass('public.external_commitments') IS NOT NULL"))
        if has_ext:
            paused_ref = await session.scalar(
                text(
                    """
                    SELECT external_booking_id
                    FROM external_commitments
                    WHERE outlet_id = :oid
                      AND status = 'NEEDS_REVIEW'
                      AND conflict_window_utc IS NOT NULL
                      AND conflict_window_utc && tstzrange(:s, :e, '[)')
                    LIMIT 1
                    """
                ),
                {"oid": oid, "s": window.start_utc, "e": window.end_utc},
            )
            if paused_ref is not None:
                raise AppError(
                    409,
                    "INTERVAL_PAUSED_CONFLICT_REVIEW",
                    "Online confirmations for this time window are paused while staff reconcile a conflicting external reservation.",
                    {"external_booking_id": str(paused_ref)},
                )
        plan = evaluate_candidates(
            snapshot,
            party_size=party_size,
            window=window,
            required_features=req_norm,
            optional_preferences=prefs_norm,
            immediate=False,
        )
        if plan.needs_staff_review:
            raise AppError(
                422,
                plan.review_reason or "NEEDS_STAFF_REVIEW",
                "Requested requirement must be confirmed with restaurant staff.",
                {"unknown_requirements": list(plan.unknown_requirements)},
            )
        if not plan.feasible:
            raise AppError(
                409,
                "SLOT_UNAVAILABLE",
                "No compatible table is available for the requested time and requirements.",
                {"reasons": [r.reason_code for r in plan.rejections]},
            )

        best = plan.feasible[0]
        booking_id = uuid4()
        allocation_id = uuid4()
        hold_expires_at = ctx.now_utc + timedelta(seconds=snapshot.policy.hold_ttl_seconds)
        ref_code = generate_reference_code(ctx.outlet_code)
        raw_token = generate_token()
        policy_snapshot = {
            "version": snapshot.policy.version,
            "dining_minutes": snapshot.policy.dining_minutes,
            "reset_minutes": snapshot.policy.reset_minutes,
            "hold_ttl_seconds": snapshot.policy.hold_ttl_seconds,
            "late_grace_minutes": snapshot.policy.late_grace_minutes,
            "early_checkin_minutes": snapshot.policy.early_checkin_minutes,
        }

        await session.execute(
            text(
                """
                INSERT INTO bookings (
                    id, outlet_id, reference_code, source, party_size,
                    service_date, scheduled_start_utc, scheduled_end_utc,
                    status, hold_expires_at, active_allocation_id,
                    required_features, optional_preferences, relaxed_preferences,
                    service_notes, policy_snapshot, guest_display_name, version
                ) VALUES (
                    :id, :oid, :ref, :src, :psize,
                    :sdate, :start_utc, :end_utc,
                    'HELD', :exp, :aid,
                    CAST(:req AS jsonb), CAST(:prefs AS jsonb), CAST(:relaxed AS jsonb),
                    :notes, CAST(:pol AS jsonb), 'Guest (pending confirmation)', 1
                )
                """
            ),
            {
                "id": booking_id,
                "oid": oid,
                "ref": ref_code,
                "src": source.upper(),
                "psize": party_size,
                "sdate": local_date,
                "start_utc": window.start_utc,
                "end_utc": window.end_utc,
                "exp": hold_expires_at,
                "aid": allocation_id,
                "req": json.dumps(payload["required_features"]),
                "prefs": json.dumps(payload["optional_preferences"]),
                "relaxed": json.dumps(list(best.relaxed_preferences)),
                "notes": payload["service_notes"] or None,
                "pol": json.dumps(policy_snapshot),
            },
        )

        for table_id in best.table_ids:
            await session.execute(
                text(
                    """
                    INSERT INTO claims (
                        outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                    ) VALUES (
                        :oid, :aid, :tid, 'HOLD', :bid, tstzrange(:s, :e, '[)'), true
                    )
                    """
                ),
                {
                    "oid": oid,
                    "aid": allocation_id,
                    "tid": table_id,
                    "bid": booking_id,
                    "s": window.start_utc,
                    "e": window.end_utc,
                },
            )

        # Grant expires 30 days after booking or far enough ahead for demo date
        grant_expiry = max(datetime.now(UTC), window.end_utc) + timedelta(days=30)
        await session.execute(
            text(
                """
                INSERT INTO guest_grants (
                    id, outlet_id, resource_type, resource_id, token_digest, expires_at
                ) VALUES (
                    :id, :oid, 'BOOKING', :bid, :digest, :exp
                )
                """
            ),
            {
                "id": uuid4(),
                "oid": oid,
                "bid": booking_id,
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
            source="web",
            action="HOLD_CREATED",
            entity_type="BOOKING",
            entity_id=booking_id,
            reason=None,
            occurred_at=ctx.now_utc,
            metadata={"party_size": party_size, "start_utc": window.start_utc.isoformat()},
        )

        body: dict[str, Any] = {
            "id": str(booking_id),
            "outlet_slug": outlet["slug"],
            "reference_code": ref_code,
            "status": "HELD",
            "party_size": party_size,
            "service_date": local_date.isoformat(),
            "scheduled_start_utc": window.start_utc.isoformat(),
            "scheduled_end_utc": window.end_utc.isoformat(),
            "local_start": format_local_iso(window.start_utc, tz_name),
            "timezone": tz_name,
            "hold_expires_at": hold_expires_at.isoformat(),
            "required_features": payload["required_features"],
            "optional_preferences": payload["optional_preferences"],
            "relaxed_preferences": list(best.relaxed_preferences),
            "policy_snapshot": policy_snapshot,
            "version": 1,
            "management_token": raw_token,
            "as_of_utc": ctx.now_utc.isoformat(),
        }
        return CommandOutcome(status_code=201, body=body, new_revision=rev)

    return await execute_capacity_command(
        session,
        outlet_id=oid,
        actor=actor,
        operation="create_hold",
        idempotency_key=idempotency_key,
        target_id=None,
        expected_version=None,
        payload=payload,
        handler=_handle,
        clock_override=clock_override,
    )


async def confirm_guest_hold(
    session: AsyncSession,
    *,
    booking_id: UUID,
    actor: Actor,
    guest_display_name: str,
    contact_method: str,
    contact_value: str,
    service_notes: str | None,
    idempotency_key: str,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    if actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Missing outlet scope.")
    if actor.role == "guest" and (
        actor.grant_resource_type != "BOOKING" or actor.grant_resource_id != booking_id
    ):
        raise AppError(403, "FORBIDDEN", "Guest session is not authorized for this booking.")

    oid = actor.outlet_id
    payload = {
        "guest_display_name": guest_display_name.strip(),
        "contact_method": contact_method.strip().lower(),
        "contact_value": contact_value.strip(),
        "service_notes": (service_notes or "").strip(),
    }

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        row = (
            await session.execute(
                text(
                    """
                    SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid
                    """
                ),
                {"oid": oid, "bid": booking_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "BOOKING_NOT_FOUND", "Booking hold not found.")
        if row["status"] == "EXPIRED":
            raise AppError(
                410,
                "HOLD_EXPIRED",
                "This hold has expired. Please check availability and select a fresh slot.",
            )
        if row["status"] != "HELD":
            raise AppError(409, "INVALID_STATE", f"Cannot confirm booking in status {row['status']}.")
        if row["hold_expires_at"] and row["hold_expires_at"].astimezone(UTC) <= ctx.now_utc:
            raise AppError(
                410,
                "HOLD_EXPIRED",
                "This hold has expired. Please check availability and select a fresh slot.",
            )

        if not payload["guest_display_name"]:
            raise AppError(422, "VALIDATION_ERROR", "Guest display name is required.")
        if not payload["contact_value"]:
            raise AppError(422, "VALIDATION_ERROR", "One contact method is required.")

        contact_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                VALUES (:cid, :oid, :name, :method, :value)
                """
            ),
            {
                "cid": contact_id,
                "oid": oid,
                "name": payload["guest_display_name"],
                "method": payload["contact_method"],
                "value": payload["contact_value"],
            },
        )

        notes = payload["service_notes"] or row["service_notes"]
        updated = (
            await session.execute(
                text(
                    """
                    UPDATE bookings
                    SET status = 'CONFIRMED',
                        hold_expires_at = NULL,
                        contact_id = :cid,
                        guest_display_name = :name,
                        service_notes = :notes,
                        version = version + 1,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :bid
                    RETURNING *
                    """
                ),
                {
                    "oid": oid,
                    "bid": booking_id,
                    "cid": contact_id,
                    "name": payload["guest_display_name"],
                    "notes": notes,
                    "now": ctx.now_utc,
                },
            )
        ).mappings().one()

        # Upgrade HOLD claims to BOOKING claims atomically
        await session.execute(
            text(
                """
                UPDATE claims
                SET owner_type = 'BOOKING'
                WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                """
            ),
            {"oid": oid, "aid": row["active_allocation_id"]},
        )

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=oid,
            revision=rev,
            actor=actor,
            source="web",
            action="BOOKING_CONFIRMED",
            entity_type="BOOKING",
            entity_id=booking_id,
            reason=None,
            occurred_at=ctx.now_utc,
            metadata={"reference_code": updated["reference_code"]},
        )
        await enqueue_outbox(
            session,
            outlet_id=oid,
            delivery_key=f"booking-confirmed:{booking_id}:{updated['version']}",
            channel="guest_notice",
            event_type="BOOKING_CONFIRMED",
            entity_type="BOOKING",
            entity_id=booking_id,
            payload={"reference_code": updated["reference_code"], "note": "Fake adapter only"},
            next_run_at=ctx.now_utc,
        )

        body = _serialize_booking_public(dict(updated), ctx.timezone)
        body["delivery_status"] = "SIMULATED_NO_MESSAGE_SENT"
        return CommandOutcome(status_code=200, body=body, new_revision=rev)

    return await execute_capacity_command(
        session,
        outlet_id=oid,
        actor=actor,
        operation="confirm_hold",
        idempotency_key=idempotency_key,
        target_id=str(booking_id),
        expected_version=None,
        payload=payload,
        handler=_handle,
        clock_override=clock_override,
    )


async def get_booking(
    session: AsyncSession,
    *,
    booking_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    if actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Missing outlet scope.")
    if actor.role == "guest" and (
        actor.grant_resource_type != "BOOKING" or actor.grant_resource_id != booking_id
    ):
        raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")

    oid = actor.outlet_id
    async with session.begin():
        await set_tenant_context(session, oid)
        if actor.role != "guest":
            await verify_staff_membership(session, actor, oid, min_role="host")
        row = (
            await session.execute(
                text(
                    """
                    SELECT b.*, o.timezone
                    FROM bookings b
                    JOIN outlets o ON o.id = b.outlet_id
                    WHERE b.outlet_id = :oid AND b.id = :bid
                    """
                ),
                {"oid": oid, "bid": booking_id},
            )
        ).mappings().first()
    if row is None:
        raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    return _serialize_booking_public(dict(row), str(row["timezone"]))


async def modify_booking_atomic(
    session: AsyncSession,
    *,
    booking_id: UUID,
    actor: Actor,
    party_size: int | None,
    start_utc: datetime | None,
    required_features: list[str] | None,
    optional_preferences: list[str] | None,
    service_notes: str | None,
    expected_version: int | None,
    idempotency_key: str,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    if actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Missing outlet scope.")
    if actor.role == "guest" and (
        actor.grant_resource_type != "BOOKING" or actor.grant_resource_id != booking_id
    ):
        raise AppError(403, "FORBIDDEN", "Guest session cannot modify this booking.")

    oid = actor.outlet_id
    req_edit: list[str] | None = (
        sorted({f.strip().lower() for f in required_features if f.strip()})
        if required_features is not None
        else None
    )
    prefs_edit: list[str] | None = (
        sorted({p.strip().lower() for p in optional_preferences if p.strip()})
        if optional_preferences is not None
        else None
    )
    payload: dict[str, Any] = {
        "party_size": party_size,
        "start_utc": start_utc.astimezone(UTC).isoformat() if start_utc else None,
        "required_features": req_edit,
        "optional_preferences": prefs_edit,
        "service_notes": service_notes,
    }

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        if a.role != "guest":
            await verify_staff_membership(s, a, o, min_role="host")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        row = (
            await session.execute(
                text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": oid, "bid": booking_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
        if expected_version is not None and int(row["version"]) != expected_version:
            raise AppError(
                409,
                "VERSION_CONFLICT",
                "Booking was updated elsewhere. Please refresh and try again.",
                {"current_version": int(row["version"])},
            )
        if row["status"] == "CHECKED_IN" and actor.role == "guest":
            raise AppError(
                409,
                "CHECKED_IN_CONTACT_HOST",
                "You are already checked in. Please speak with the host for changes.",
            )
        if row["status"] not in EDITABLE_BOOKING_STATUSES:
            raise AppError(
                409,
                "INVALID_STATE",
                f"Cannot modify booking in status {row['status']}.",
            )

        new_party_size = int(party_size) if party_size is not None else int(row["party_size"])
        new_start_utc = (
            start_utc.astimezone(UTC)
            if start_utc is not None
            else row["scheduled_start_utc"].astimezone(UTC)
        )
        new_req: list[str] = (
            req_edit if req_edit is not None else list(row["required_features"] or [])
        )
        new_prefs: list[str] = (
            prefs_edit if prefs_edit is not None else list(row["optional_preferences"] or [])
        )
        new_notes = service_notes if service_notes is not None else row["service_notes"]
        new_service_date = new_start_utc.astimezone(ZoneInfo(ctx.timezone)).date()

        snapshot = await load_outlet_snapshot(
            session, oid, now_utc=ctx.now_utc, service_dates=[new_service_date]
        )
        if new_party_size > snapshot.policy.max_online_party_size and actor.role == "guest":
            raise AppError(422, "OVERSIZED_PARTY_NEEDS_STAFF", "Party size requires staff help.")

        window = build_planning_window(new_start_utc, snapshot.policy)
        exclude_ids = (
            frozenset({row["active_allocation_id"]})
            if row["active_allocation_id"] is not None
            else frozenset()
        )
        # Atomic re-evaluation excluding the booking's OWN claims; original stays intact on failure
        plan = evaluate_candidates(
            snapshot,
            party_size=new_party_size,
            window=window,
            required_features=new_req,
            optional_preferences=new_prefs,
            immediate=False,
            exclude_allocation_ids=exclude_ids,
        )
        if plan.needs_staff_review:
            raise AppError(
                422,
                plan.review_reason or "NEEDS_STAFF_REVIEW",
                "Requested requirement needs staff review. Original booking is unchanged.",
            )
        if not plan.feasible:
            raise AppError(
                409,
                "EDIT_UNAVAILABLE_ORIGINAL_KEPT",
                "No compatible table for the requested change. Your original booking is unchanged.",
                {"reasons": [r.reason_code for r in plan.rejections]},
            )

        best = plan.feasible[0]
        old_alloc = row["active_allocation_id"]
        new_alloc = uuid4()
        owner_type = "HOLD" if row["status"] == "HELD" else "BOOKING"

        # Deactivate old claims, insert new claims atomically
        if old_alloc is not None:
            await session.execute(
                text(
                    """
                    UPDATE claims
                    SET active = false, released_at = :now
                    WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                    """
                ),
                {"oid": oid, "aid": old_alloc, "now": ctx.now_utc},
            )
        for tid in best.table_ids:
            await session.execute(
                text(
                    """
                    INSERT INTO claims (
                        outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                    ) VALUES (
                        :oid, :aid, :tid, :otype, :bid, tstzrange(:s, :e, '[)'), true
                    )
                    """
                ),
                {
                    "oid": oid,
                    "aid": new_alloc,
                    "tid": tid,
                    "otype": owner_type,
                    "bid": booking_id,
                    "s": window.start_utc,
                    "e": window.end_utc,
                },
            )

        # Reset notes ack if notes changed
        reset_ack = service_notes is not None and service_notes != row["service_notes"]
        updated = (
            await session.execute(
                text(
                    """
                    UPDATE bookings
                    SET party_size = :psize,
                        service_date = :sdate,
                        scheduled_start_utc = :start_utc,
                        scheduled_end_utc = :end_utc,
                        active_allocation_id = :aid,
                        required_features = CAST(:req AS jsonb),
                        optional_preferences = CAST(:prefs AS jsonb),
                        relaxed_preferences = CAST(:relaxed AS jsonb),
                        service_notes = :notes,
                        notes_acknowledged_at = CASE WHEN :reset_ack THEN NULL ELSE notes_acknowledged_at END,
                        notes_acknowledged_by = CASE WHEN :reset_ack THEN NULL ELSE notes_acknowledged_by END,
                        version = version + 1,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :bid
                    RETURNING *
                    """
                ),
                {
                    "oid": oid,
                    "bid": booking_id,
                    "psize": new_party_size,
                    "sdate": new_service_date,
                    "start_utc": window.start_utc,
                    "end_utc": window.end_utc,
                    "aid": new_alloc,
                    "req": json.dumps(new_req),
                    "prefs": json.dumps(new_prefs),
                    "relaxed": json.dumps(list(best.relaxed_preferences)),
                    "notes": new_notes,
                    "reset_ack": reset_ack,
                    "now": ctx.now_utc,
                },
            )
        ).mappings().one()

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=oid,
            revision=rev,
            actor=actor,
            source="web" if actor.role == "guest" else "staff",
            action="BOOKING_MODIFIED",
            entity_type="BOOKING",
            entity_id=booking_id,
            reason=None,
            occurred_at=ctx.now_utc,
            metadata={"old_allocation_id": str(old_alloc), "new_allocation_id": str(new_alloc)},
        )
        return CommandOutcome(
            status_code=200,
            body=_serialize_booking_public(dict(updated), ctx.timezone),
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=oid,
        actor=actor,
        operation="modify_booking",
        idempotency_key=idempotency_key,
        target_id=str(booking_id),
        expected_version=expected_version,
        payload=payload,
        handler=_handle,
        clock_override=clock_override,
        recheck_auth=_recheck,
    )


async def cancel_booking(
    session: AsyncSession,
    *,
    booking_id: UUID,
    actor: Actor,
    reason: str | None,
    idempotency_key: str,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    if actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Missing outlet scope.")
    if actor.role == "guest" and (
        actor.grant_resource_type != "BOOKING" or actor.grant_resource_id != booking_id
    ):
        raise AppError(403, "FORBIDDEN", "Guest session cannot cancel this booking.")

    oid = actor.outlet_id
    payload = {"reason": (reason or "").strip()}

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        if a.role != "guest":
            await verify_staff_membership(s, a, o, min_role="host")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        row = (
            await session.execute(
                text("SELECT * FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                {"oid": oid, "bid": booking_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found.")
        # Repeated cancellation is harmless and idempotent
        if row["status"] == "CANCELLED":
            body = _serialize_booking_public(dict(row), ctx.timezone)
            body["already_cancelled"] = True
            return CommandOutcome(status_code=200, body=body, new_revision=ctx.revision)
        if row["status"] == "CHECKED_IN" and actor.role == "guest":
            raise AppError(
                409,
                "CHECKED_IN_CONTACT_HOST",
                "You are already checked in. Please speak with the host to cancel.",
            )
        if row["status"] not in CANCELLABLE_BOOKING_STATUSES:
            raise AppError(
                409,
                "INVALID_STATE",
                f"Cannot cancel booking in status {row['status']}.",
            )

        if row["active_allocation_id"] is not None:
            await session.execute(
                text(
                    """
                    UPDATE claims
                    SET active = false, released_at = :now
                    WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                    """
                ),
                {"oid": oid, "aid": row["active_allocation_id"], "now": ctx.now_utc},
            )

        updated = (
            await session.execute(
                text(
                    """
                    UPDATE bookings
                    SET status = 'CANCELLED',
                        cancelled_at = :now,
                        cancellation_reason = :reason,
                        active_allocation_id = NULL,
                        hold_expires_at = NULL,
                        version = version + 1,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :bid
                    RETURNING *
                    """
                ),
                {
                    "oid": oid,
                    "bid": booking_id,
                    "reason": payload["reason"] or "Guest cancelled",
                    "now": ctx.now_utc,
                },
            )
        ).mappings().one()

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=oid,
            revision=rev,
            actor=actor,
            source="web" if actor.role == "guest" else "staff",
            action="BOOKING_CANCELLED",
            entity_type="BOOKING",
            entity_id=booking_id,
            reason=payload["reason"] or "Guest cancelled",
            occurred_at=ctx.now_utc,
        )
        return CommandOutcome(
            status_code=200,
            body=_serialize_booking_public(dict(updated), ctx.timezone),
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=oid,
        actor=actor,
        operation="cancel_booking",
        idempotency_key=idempotency_key,
        target_id=str(booking_id),
        expected_version=None,
        payload=payload,
        handler=_handle,
        clock_override=clock_override,
        recheck_auth=_recheck,
    )
