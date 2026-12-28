from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.core.clock import Clock, effective_now_utc
from app.core.errors import AppError
from app.core.security import compute_payload_fingerprint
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
)


@dataclass(frozen=True)
class Actor:
    user_id: str
    role: str
    outlet_id: UUID | None = None
    section_scope: str | None = None
    grant_resource_type: str | None = None
    grant_resource_id: UUID | None = None
    session_version: int | None = None

    @property
    def scope_key(self) -> str:
        if self.role == "guest":
            return f"guest:{self.grant_resource_type}:{self.grant_resource_id}"
        return f"staff:{self.user_id}"


@dataclass(frozen=True)
class CommandContext:
    session: AsyncSession
    outlet_id: UUID
    outlet_code: str
    timezone: str
    now_utc: datetime
    revision: int
    actor: Actor
    sales_paused: bool


@dataclass(frozen=True)
class CommandOutcome:
    status_code: int
    body: dict[str, Any]
    new_revision: int | None = None
    audit_events: tuple[dict[str, Any], ...] = ()
    outbox_items: tuple[dict[str, Any], ...] = ()
    replayed: bool = False


def assert_booking_version(
    booking_row: Any,
    expected_version: int | None,
    *,
    payload: dict[str, Any] | None = None,
) -> None:
    """Enforce optimistic concurrency on a locked booking row (R7.4)."""
    payload_ver_raw = payload.get("expected_version") if payload else None
    payload_ver = int(payload_ver_raw) if payload_ver_raw is not None else None
    current_ver = int(booking_row["version"])
    if expected_version is not None and payload_ver is not None and expected_version != payload_ver:
        raise AppError(
            409,
            "RESERVATION_VERSION_CONFLICT",
            "This reservation was updated by another staff member.",
            {
                "expected_version": expected_version,
                "current_version": current_ver,
                "refresh_required": True,
            },
        )
    effective_expected = expected_version if expected_version is not None else payload_ver
    if effective_expected is not None and current_ver != effective_expected:
        raise AppError(
            409,
            "RESERVATION_VERSION_CONFLICT",
            "This reservation was updated by another staff member.",
            {
                "expected_version": effective_expected,
                "current_version": current_ver,
                "refresh_required": True,
            },
        )


async def load_outlet_snapshot(
    session: AsyncSession,
    outlet_id: UUID,
    *,
    now_utc: datetime,
    service_dates: list[date] | None = None,
    use_draft_floor: bool = False,
) -> OutletSnapshot:
    row = (
        await session.execute(
            text(
                """
                SELECT o.id, o.code, o.timezone, s.revision
                FROM outlets o
                JOIN outlet_state s ON s.outlet_id = o.id
                WHERE o.id = :oid
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().one()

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
    ).mappings().one()

    policy = PolicySpec(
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
    )

    if service_dates:
        svc_rows = (
            await session.execute(
                text(
                    """
                    SELECT service_date, name, opens_at_utc, closes_at_utc, is_closed
                    FROM services
                    WHERE outlet_id = :oid AND service_date = ANY(:dates)
                    ORDER BY opens_at_utc
                    """
                ),
                {"oid": outlet_id, "dates": service_dates},
            )
        ).mappings().all()
    else:
        local_today = now_utc.astimezone(ZoneInfo(row["timezone"])).date()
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
                    "d_start": local_today - timedelta(days=1),
                    "d_end": local_today + timedelta(days=2),
                },
            )
        ).mappings().all()

    services = tuple(
        ServiceWindowSpec(
            service_date=r["service_date"],
            name=r["name"],
            opens_at_utc=r["opens_at_utc"].astimezone(UTC),
            closes_at_utc=r["closes_at_utc"].astimezone(UTC),
            is_closed=bool(r["is_closed"]),
        )
        for r in svc_rows
    )

    floor_status = "DRAFT" if use_draft_floor else "PUBLISHED"
    floor_row = (
        await session.execute(
            text(
                """
                SELECT id FROM floor_versions
                WHERE outlet_id = :oid AND status = :status
                ORDER BY version_number DESC
                LIMIT 1
                """
            ),
            {"oid": outlet_id, "status": floor_status},
        )
    ).mappings().first()

    tables: list[TableSpec] = []
    combinations: list[CombinationSpec] = []
    if floor_row is not None:
        fid = floor_row["id"]
        tbl_rows = (
            await session.execute(
                text(
                    """
                    SELECT t.physical_table_id, t.label, s.code AS section_code,
                           t.seats, t.verified_features, t.optional_attributes, t.active
                    FROM tables t
                    JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                    WHERE t.outlet_id = :oid AND t.floor_version_id = :fid
                    ORDER BY t.label, t.physical_table_id
                    """
                ),
                {"oid": outlet_id, "fid": fid},
            )
        ).mappings().all()
        tables = [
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
        ]

        combo_rows = (
            await session.execute(
                text(
                    """
                    SELECT c.id, c.label, c.effective_seats, c.verified_features,
                           c.optional_attributes, c.approved
                    FROM combinations c
                    WHERE c.outlet_id = :oid AND c.floor_version_id = :fid
                    ORDER BY c.label, c.id
                    """
                ),
                {"oid": outlet_id, "fid": fid},
            )
        ).mappings().all()
        members_by_combo: dict[UUID, list[UUID]] = {}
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
            combinations.append(
                CombinationSpec(
                    combination_id=cr["id"],
                    label=cr["label"],
                    effective_seats=int(cr["effective_seats"]),
                    member_table_ids=tuple(members_by_combo.get(cr["id"], ())),
                    verified_features=frozenset(cr["verified_features"] or []),
                    optional_attributes=frozenset(cr["optional_attributes"] or []),
                    approved=bool(cr["approved"]),
                )
            )

    claim_rows = (
        await session.execute(
            text(
                """
                SELECT allocation_id, table_id, owner_type, owner_id,
                       lower(window_utc) AS start_utc, upper(window_utc) AS end_utc
                FROM claims
                WHERE outlet_id = :oid AND active = true
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    claims = tuple(
        ActiveClaimSpec(
            allocation_id=r["allocation_id"],
            table_id=r["table_id"],
            owner_type=r["owner_type"],
            owner_id=r["owner_id"],
            window=TimeInterval(
                start_utc=r["start_utc"].astimezone(UTC),
                end_utc=r["end_utc"].astimezone(UTC),
            ),
        )
        for r in claim_rows
    )

    closure_rows = (
        await session.execute(
            text(
                """
                SELECT table_id, closure_type,
                       lower(window_utc) AS start_utc, upper(window_utc) AS end_utc
                FROM closures
                WHERE outlet_id = :oid AND active = true
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    closures = tuple(
        ClosureSpec(
            table_id=r["table_id"],
            closure_type=r["closure_type"],
            window=TimeInterval(
                start_utc=r["start_utc"].astimezone(UTC),
                end_utc=r["end_utc"].astimezone(UTC),
            ),
        )
        for r in closure_rows
    )

    sess_rows = (
        await session.execute(
            text(
                """
                SELECT table_id, section_code, meal_stage,
                       expected_ready_low_utc, expected_ready_utc, expected_ready_high_utc,
                       overrun_flagged, departed_at
                FROM table_sessions
                WHERE outlet_id = :oid AND reset_at IS NULL
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    live_sessions: list[LiveSessionSpec] = []
    section_load: dict[str, int] = {}
    for sr in sess_rows:
        section_load[sr["section_code"]] = section_load.get(sr["section_code"], 0) + 1
        live_sessions.append(
            LiveSessionSpec(
                table_id=sr["table_id"],
                meal_stage=sr["meal_stage"],
                expected_ready_low_utc=(
                    sr["expected_ready_low_utc"].astimezone(UTC)
                    if sr["expected_ready_low_utc"]
                    else None
                ),
                expected_ready_utc=(
                    sr["expected_ready_utc"].astimezone(UTC) if sr["expected_ready_utc"] else None
                ),
                expected_ready_high_utc=(
                    sr["expected_ready_high_utc"].astimezone(UTC)
                    if sr["expected_ready_high_utc"]
                    else None
                ),
                overrun_flagged=bool(sr["overrun_flagged"]),
                departed_at=sr["departed_at"].astimezone(UTC) if sr["departed_at"] else None,
            )
        )

    return OutletSnapshot(
        outlet_id=outlet_id,
        outlet_code=row["code"],
        timezone=row["timezone"],
        revision=int(row["revision"]),
        as_of_utc=now_utc.astimezone(UTC),
        policy=policy,
        services=services,
        tables=tuple(tables),
        combinations=tuple(combinations),
        claims=claims,
        closures=closures,
        live_sessions=tuple(live_sessions),
        section_load=section_load,
    )


async def record_event(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    revision: int,
    actor: Actor,
    source: str,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    reason: str | None,
    occurred_at: datetime,
    metadata: dict[str, Any] | None = None,
) -> UUID:
    event_id = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO events (
                id, outlet_id, revision, actor_id, actor_role, source,
                action, entity_type, entity_id, reason, metadata, occurred_at
            ) VALUES (
                :id, :oid, :rev, :actor_id, :actor_role, :source,
                :action, :entity_type, :entity_id, :reason, CAST(:meta AS jsonb), :occ
            )
            """
        ),
        {
            "id": event_id,
            "oid": outlet_id,
            "rev": revision,
            "actor_id": actor.user_id,
            "actor_role": actor.role,
            "source": source,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "reason": reason,
            "meta": json.dumps(metadata or {}, default=str),
            "occ": occurred_at.astimezone(UTC),
        },
    )
    return event_id


async def enqueue_outbox(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    delivery_key: str,
    channel: str,
    event_type: str,
    entity_type: str,
    entity_id: UUID | None,
    payload: dict[str, Any],
    next_run_at: datetime,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO outbox (
                id, outlet_id, delivery_key, channel, event_type,
                entity_type, entity_id, payload, status, next_run_at
            ) VALUES (
                :id, :oid, :dkey, :channel, :etype,
                :entity_type, :entity_id, CAST(:payload AS jsonb), 'PENDING', :nra
            )
            ON CONFLICT (outlet_id, delivery_key) DO NOTHING
            """
        ),
        {
            "id": uuid4(),
            "oid": outlet_id,
            "dkey": delivery_key,
            "channel": channel,
            "etype": event_type,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "payload": json.dumps(payload, default=str),
            "nra": next_run_at.astimezone(UTC),
        },
    )


async def sweep_due_holds_and_offers(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    now_utc: datetime,
    current_revision: int,
) -> tuple[int, int]:
    """Expire due holds (and offers if M2 tables exist). Equality with deadline = expired.

    Returns (updated_revision, expired_count).
    """
    expired_count = 0
    rev = current_revision
    system_actor = Actor(user_id="system:sweep", role="system", outlet_id=outlet_id)

    due_holds = (
        await session.execute(
            text(
                """
                SELECT id, active_allocation_id
                FROM bookings
                WHERE outlet_id = :oid
                  AND status = 'HELD'
                  AND hold_expires_at IS NOT NULL
                  AND hold_expires_at <= :now
                ORDER BY hold_expires_at, id
                """
            ),
            {"oid": outlet_id, "now": now_utc},
        )
    ).mappings().all()

    for hold in due_holds:
        rev += 1
        expired_count += 1
        await session.execute(
            text(
                """
                UPDATE bookings
                SET status = 'EXPIRED', version = version + 1, updated_at = :now
                WHERE outlet_id = :oid AND id = :bid
                """
            ),
            {"oid": outlet_id, "bid": hold["id"], "now": now_utc},
        )
        if hold["active_allocation_id"] is not None:
            await session.execute(
                text(
                    """
                    UPDATE claims
                    SET active = false, released_at = :now
                    WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                    """
                ),
                {"oid": outlet_id, "aid": hold["active_allocation_id"], "now": now_utc},
            )
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=system_actor,
            source="sweep",
            action="HOLD_EXPIRED",
            entity_type="BOOKING",
            entity_id=hold["id"],
            reason="HOLD_TTL_ELAPSED",
            occurred_at=now_utc,
        )

    due_offers = (
        await session.execute(
            text(
                """
                SELECT id, queue_entry_id, allocation_id
                FROM offers
                WHERE outlet_id = :oid
                  AND status IN ('ACTIVE', 'ACKNOWLEDGED')
                  AND expires_at <= :now
                ORDER BY expires_at, id
                """
            ),
            {"oid": outlet_id, "now": now_utc},
        )
    ).mappings().all()
    for off in due_offers:
        rev += 1
        expired_count += 1
        await session.execute(
            text(
                """
                UPDATE offers
                SET status = 'EXPIRED', closed_at = :now
                WHERE outlet_id = :oid AND id = :offer_id
                """
            ),
            {"oid": outlet_id, "offer_id": off["id"], "now": now_utc},
        )
        await session.execute(
            text(
                """
                UPDATE queue_entries
                SET state = 'REVIEW',
                    review_reason = 'OFFER_EXPIRED',
                    active_offer_id = NULL,
                    version = version + 1,
                    updated_at = :now
                WHERE outlet_id = :oid AND id = :qid AND state = 'OFFERED'
                """
            ),
            {"oid": outlet_id, "qid": off["queue_entry_id"], "now": now_utc},
        )
        await session.execute(
            text(
                """
                UPDATE claims
                SET active = false, released_at = :now
                WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                """
            ),
            {"oid": outlet_id, "aid": off["allocation_id"], "now": now_utc},
        )
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=system_actor,
            source="sweep",
            action="OFFER_EXPIRED",
            entity_type="QUEUE_ENTRY",
            entity_id=off["queue_entry_id"],
            reason="OFFER_TTL_ELAPSED",
            occurred_at=now_utc,
            metadata={"offer_id": str(off["id"])},
        )

    if expired_count > 0:
        await session.execute(
            text(
                """
                UPDATE outlet_state
                SET revision = :rev, updated_at = :now
                WHERE outlet_id = :oid
                """
            ),
            {"oid": outlet_id, "rev": rev, "now": now_utc},
        )

    return rev, expired_count


async def execute_capacity_command(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    operation: str,
    idempotency_key: str,
    target_id: str | None,
    expected_version: int | None,
    payload: dict[str, Any],
    handler: Callable[[CommandContext], Awaitable[CommandOutcome]],
    clock_override: Clock | None = None,
    recheck_auth: Callable[[AsyncSession, Actor, UUID], Awaitable[None]] | None = None,
    on_commit_notify: Callable[[UUID, int], Awaitable[None]] | None = None,
) -> CommandOutcome:
    """Single transactional capacity writer protocol (ARCHITECTURE.md Section 4).

    1. Set transaction-local tenant RLS context and lock outlet_state FOR UPDATE.
    2. Recheck authorization under the lock.
    3. Check Idempotency-Key + payload fingerprint (409 KEY_REUSED on mismatch).
    4. Sweep due holds & offers outside the mutation savepoint so expiries persist.
    5. Run handler inside SAVEPOINT; on AppError rollback savepoint, commit sweep, re-raise.
    6. Persist command result, events, outbox, and increment outlet revision atomically.
    """
    if not idempotency_key or len(idempotency_key.strip()) < 4:
        raise AppError(400, "MISSING_IDEMPOTENCY_KEY", "Idempotency-Key header is required.")

    key = idempotency_key.strip()
    fingerprint = compute_payload_fingerprint(
        outlet_id=str(outlet_id),
        actor_scope=actor.scope_key,
        operation=operation,
        target_id=target_id,
        expected_version=expected_version,
        payload=payload,
    )

    if session.in_transaction():
        await session.rollback()

    await session.begin()
    try:
        # 1. Tenant RLS context + outlet lock
        await set_tenant_context(session, outlet_id)
        lock_row = (
            await session.execute(
                text(
                    """
                    SELECT s.revision, s.demo_clock_utc, s.sales_paused, o.code, o.timezone
                    FROM outlet_state s
                    JOIN outlets o ON o.id = s.outlet_id
                    WHERE s.outlet_id = :oid
                    FOR UPDATE OF s
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()

        if lock_row is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")

        # 2. Recheck authorization under lock
        if recheck_auth is not None:
            await recheck_auth(session, actor, outlet_id)

        now_utc = effective_now_utc(lock_row["demo_clock_utc"], override=clock_override)
        current_rev = int(lock_row["revision"])

        # 3. Idempotency replay check
        existing = (
            await session.execute(
                text(
                    """
                    SELECT payload_fingerprint, status_code, response_body
                    FROM commands
                    WHERE outlet_id = :oid
                      AND actor_scope = :scope
                      AND operation = :op
                      AND idempotency_key = :key
                    """
                ),
                {
                    "oid": outlet_id,
                    "scope": actor.scope_key,
                    "op": operation,
                    "key": key,
                },
            )
        ).mappings().first()

        if existing is not None:
            if existing["payload_fingerprint"] != fingerprint:
                raise AppError(
                    409,
                    "KEY_REUSED",
                    "Idempotency-Key was already used with a different request payload.",
                )
            await session.commit()
            return CommandOutcome(
                status_code=int(existing["status_code"]),
                body=dict(existing["response_body"]),
                replayed=True,
            )

        # 4. Sweep due holds/offers outside savepoint so expiries survive rollback
        rev_after_sweep, expired_count = await sweep_due_holds_and_offers(
            session,
            outlet_id=outlet_id,
            now_utc=now_utc,
            current_revision=current_rev,
        )

        # 5. Execute mutation inside SAVEPOINT
        ctx = CommandContext(
            session=session,
            outlet_id=outlet_id,
            outlet_code=str(lock_row["code"]),
            timezone=str(lock_row["timezone"]),
            now_utc=now_utc,
            revision=rev_after_sweep,
            actor=actor,
            sales_paused=bool(lock_row["sales_paused"]),
        )

        sp = await session.begin_nested()
        try:
            outcome = await handler(ctx)
            final_rev = rev_after_sweep
            if outcome.new_revision is not None:
                final_rev = outcome.new_revision
            elif outcome.status_code < 400:
                final_rev = rev_after_sweep + 1

            await session.execute(
                text(
                    """
                    UPDATE outlet_state
                    SET revision = :rev, updated_at = :now
                    WHERE outlet_id = :oid
                    """
                ),
                {"oid": outlet_id, "rev": final_rev, "now": now_utc},
            )

            # Never cache raw bearer tokens in commands table
            cached_body = {
                k: v for k, v in outcome.body.items() if k not in {"management_token", "queue_token"}
            }
            await session.execute(
                text(
                    """
                    INSERT INTO commands (
                        id, outlet_id, actor_scope, operation, idempotency_key,
                        payload_fingerprint, status_code, response_body
                    ) VALUES (
                        :id, :oid, :scope, :op, :key,
                        :fp, :sc, CAST(:body AS jsonb)
                    )
                    """
                ),
                {
                    "id": uuid4(),
                    "oid": outlet_id,
                    "scope": actor.scope_key,
                    "op": operation,
                    "key": key,
                    "fp": fingerprint,
                    "sc": outcome.status_code,
                    "body": json.dumps(cached_body, default=str),
                },
            )
            await sp.commit()
        except AppError:
            await sp.rollback()
            # Persist sweep expiries even when mutation failed
            if expired_count > 0:
                await session.commit()
                if on_commit_notify is not None:
                    await on_commit_notify(outlet_id, rev_after_sweep)
            else:
                await session.rollback()
            raise

        await session.commit()
        if on_commit_notify is not None:
            await on_commit_notify(outlet_id, final_rev)
        return CommandOutcome(
            status_code=outcome.status_code,
            body=outcome.body,
            new_revision=final_rev,
        )
    except AppError:
        if session.in_transaction():
            await session.rollback()
        raise
    except Exception:
        if session.in_transaction():
            await session.rollback()
        raise
