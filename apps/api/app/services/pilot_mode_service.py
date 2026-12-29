"""R9 Pilot Mode Service, Pre-Activation Readiness Gate & Shadow Observations."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.core.config import get_settings
from app.core.errors import AppError
from app.services.booking_service import verify_staff_membership
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    execute_capacity_command,
    record_event,
)

VALID_PILOT_MODES = frozenset({"DEMO", "SHADOW", "ASSISTED", "LIVE"})
VALID_PILOT_PHASES = frozenset({"BASELINE", "SHADOW", "ASSISTED", "LIVE"})


async def get_outlet_pilot_mode(session: AsyncSession, outlet_id: UUID) -> dict[str, Any]:
    row = (
        await session.execute(
            text("SELECT id, code, name, pilot_mode, is_synthetic FROM outlets WHERE id = :oid"),
            {"oid": outlet_id},
        )
    ).mappings().first()
    if row is None:
        raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")
    return {
        "outlet_id": str(row["id"]),
        "code": row["code"],
        "name": row["name"],
        "pilot_mode": str(row["pilot_mode"]),
        "is_synthetic": bool(row["is_synthetic"]),
    }


async def is_shadow_mode(session: AsyncSession, outlet_id: UUID) -> bool:
    mode = await session.scalar(
        text("SELECT pilot_mode FROM outlets WHERE id = :oid"),
        {"oid": outlet_id},
    )
    return str(mode or "").upper() == "SHADOW"


async def validate_pilot_activation(session: AsyncSession, outlet_id: UUID) -> dict[str, Any]:
    """Run Pre-Activation Readiness Gate checks for switching an outlet to LIVE mode."""
    outlet_row = (
        await session.execute(
            text("SELECT timezone, pilot_mode, is_synthetic FROM outlets WHERE id = :oid"),
            {"oid": outlet_id},
        )
    ).mappings().first()
    if outlet_row is None:
        raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")

    tz_ok = False
    tz_val = str(outlet_row["timezone"] or "").strip()
    if tz_val:
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo(tz_val)
            tz_ok = True
        except Exception:
            tz_ok = False

    active_tables = int(
        await session.scalar(
            text(
                """
                SELECT count(*)
                FROM tables t
                JOIN floor_versions fv ON fv.outlet_id = t.outlet_id AND fv.id = t.floor_version_id
                WHERE t.outlet_id = :oid AND fv.status = 'PUBLISHED' AND t.active = true
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )
    published_floors = int(
        await session.scalar(
            text(
                """
                SELECT count(*) FROM floor_versions
                WHERE outlet_id = :oid AND status = 'PUBLISHED'
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )
    configured_shifts = int(
        await session.scalar(
            text(
                """
                SELECT count(*) FROM services
                WHERE outlet_id = :oid AND is_closed = false
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )
    policy_count = int(
        await session.scalar(
            text("SELECT count(*) FROM policies WHERE outlet_id = :oid"),
            {"oid": outlet_id},
        )
        or 0
    )
    mgr_creds = int(
        await session.scalar(
            text(
                """
                SELECT count(*)
                FROM memberships m
                LEFT JOIN staff_credentials sc
                    ON sc.outlet_id = m.outlet_id AND sc.user_id = m.user_id
                WHERE m.outlet_id = :oid
                  AND m.active = true
                  AND m.role IN ('owner', 'manager')
                  AND sc.id IS NOT NULL
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )
    onboarding_status = await session.scalar(
        text("SELECT status FROM onboarding_progress WHERE outlet_id = :oid"),
        {"oid": outlet_id},
    )
    onboarding_ok = onboarding_status is None or str(onboarding_status) == "ACTIVE"

    checks = [
        {
            "key": "published_floor",
            "label": "Published floor plan with >= 1 active table",
            "passed": published_floors >= 1 and active_tables >= 1,
            "detail": f"{published_floors} published floor(s), {active_tables} active table(s).",
        },
        {
            "key": "configured_services",
            "label": "At least one open service shift configured",
            "passed": configured_shifts >= 1,
            "detail": f"{configured_shifts} open shift(s) configured.",
        },
        {
            "key": "timezone_and_policy",
            "label": "Valid outlet timezone and seating policy",
            "passed": tz_ok and policy_count >= 1,
            "detail": f"timezone={tz_val or 'missing'}, policy_versions={policy_count}.",
        },
        {
            "key": "manager_credentials",
            "label": "At least one active owner/manager with password credentials",
            "passed": mgr_creds >= 1,
            "detail": f"{mgr_creds} active owner/manager credential(s).",
        },
        {
            "key": "onboarding_complete",
            "label": "No unresolved critical onboarding steps",
            "passed": onboarding_ok,
            "detail": f"onboarding_status={onboarding_status or 'LEGACY_ACTIVE'}.",
        },
    ]
    missing = [c["key"] for c in checks if not c["passed"]]
    return {
        "ready_for_live": len(missing) == 0,
        "missing_items": missing,
        "checks": checks,
    }


async def get_pilot_status(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="server")
        mode_info = await get_outlet_pilot_mode(session, outlet_id)
        gate = await validate_pilot_activation(session, outlet_id)
        periods = (
            await session.execute(
                text(
                    """
                    SELECT id, phase, start_date, end_date, notes, created_by, created_at
                    FROM pilot_periods
                    WHERE outlet_id = :oid
                    ORDER BY start_date DESC, created_at DESC
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        obs_count = int(
            await session.scalar(
                text("SELECT count(*) FROM shadow_observations WHERE outlet_id = :oid"),
                {"oid": outlet_id},
            )
            or 0
        )

    return {
        **mode_info,
        "activation_gate": gate,
        "pilot_periods": [
            {
                "id": str(p["id"]),
                "phase": p["phase"],
                "start_date": p["start_date"].isoformat(),
                "end_date": p["end_date"].isoformat(),
                "notes": p["notes"],
                "created_by": p["created_by"],
                "created_at": p["created_at"].astimezone(UTC).isoformat(),
            }
            for p in periods
        ],
        "shadow_observation_count": obs_count,
    }


async def set_outlet_pilot_mode(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    mode: str,
    reason: str | None,
    idempotency_key: str,
) -> CommandOutcome:
    target_mode = mode.strip().upper()
    if target_mode not in VALID_PILOT_MODES:
        raise AppError(422, "INVALID_PILOT_MODE", f"Mode must be one of {sorted(VALID_PILOT_MODES)}.")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        if actor.role != "owner":
            raise AppError(403, "ROLE_FORBIDDEN", "Only an owner can change outlet pilot mode.")

        info = await get_outlet_pilot_mode(session, outlet_id)
        settings = get_settings()
        if target_mode == "DEMO" and settings.is_production and not info["is_synthetic"]:
            raise AppError(
                403,
                "DEMO_MODE_FORBIDDEN",
                "DEMO mode cannot be enabled on non-synthetic outlets in production.",
            )

        if target_mode == "LIVE":
            gate = await validate_pilot_activation(session, outlet_id)
            if not gate["ready_for_live"]:
                raise AppError(
                    409,
                    "ACTIVATION_GATE_FAILED",
                    "Outlet does not yet meet all pre-activation requirements for LIVE mode.",
                    {"missing_items": gate["missing_items"], "checks": gate["checks"]},
                )

        prev_mode = info["pilot_mode"]
        await session.execute(
            text("UPDATE outlets SET pilot_mode = :mode WHERE id = :oid"),
            {"mode": target_mode, "oid": outlet_id},
        )
        new_rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=new_rev,
            actor=actor,
            source="staff",
            action="PILOT_MODE_CHANGED",
            entity_type="OUTLET",
            entity_id=outlet_id,
            reason=(reason or f"Changed pilot mode from {prev_mode} to {target_mode}")[:300],
            occurred_at=ctx.now_utc,
            metadata={"previous_mode": prev_mode, "new_mode": target_mode},
        )
        return CommandOutcome(
            status_code=200,
            body={
                "outlet_id": str(outlet_id),
                "previous_mode": prev_mode,
                "pilot_mode": target_mode,
                "is_synthetic": info["is_synthetic"],
                "revision": new_rev,
            },
            new_revision=new_rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation="set_pilot_mode",
        idempotency_key=idempotency_key,
        target_id=str(outlet_id),
        expected_version=None,
        payload={"mode": target_mode, "reason": reason or ""},
        handler=_handle,
    )


async def create_pilot_period(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    phase: str,
    start_date: date,
    end_date: date,
    notes: str | None,
) -> dict[str, Any]:
    phase_up = phase.strip().upper()
    if phase_up not in VALID_PILOT_PHASES:
        raise AppError(422, "INVALID_PHASE", f"Phase must be one of {sorted(VALID_PILOT_PHASES)}.")
    if end_date < start_date:
        raise AppError(422, "INVALID_DATE_RANGE", "end_date must be >= start_date.")
    if actor.role not in {"owner", "manager"}:
        raise AppError(403, "ROLE_FORBIDDEN", "Only owner or manager can define pilot periods.")

    pid = uuid4()
    now = datetime.now(UTC)
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        await session.execute(
            text(
                """
                INSERT INTO pilot_periods (id, outlet_id, phase, start_date, end_date, notes, created_by, created_at)
                VALUES (:id, :oid, :phase, :sd, :ed, :notes, :by, :now)
                """
            ),
            {
                "id": pid,
                "oid": outlet_id,
                "phase": phase_up,
                "sd": start_date,
                "ed": end_date,
                "notes": (notes or "").strip() or None,
                "by": actor.user_id,
                "now": now,
            },
        )
    return {
        "id": str(pid),
        "phase": phase_up,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "notes": (notes or "").strip() or None,
        "created_by": actor.user_id,
        "created_at": now.isoformat(),
    }


async def record_shadow_observation(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    decision_type: str,
    recommended: dict[str, Any],
    actual: dict[str, Any],
    notes: str | None,
) -> dict[str, Any]:
    if actor.role not in {"host", "captain", "manager", "owner"}:
        raise AppError(403, "ROLE_FORBIDDEN", "Staff role required to log shadow observations.")
    oid_row = uuid4()
    now = datetime.now(UTC)
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        await session.execute(
            text(
                """
                INSERT INTO shadow_observations (
                    id, outlet_id, observed_at, actor_id, decision_type,
                    recommended_json, actual_json, notes
                ) VALUES (
                    :id, :oid, :now, :actor, :dtype,
                    CAST(:rec AS jsonb), CAST(:act AS jsonb), :notes
                )
                """
            ),
            {
                "id": oid_row,
                "oid": outlet_id,
                "now": now,
                "actor": actor.user_id,
                "dtype": decision_type.strip()[:64],
                "rec": json.dumps(recommended),
                "act": json.dumps(actual),
                "notes": (notes or "").strip()[:500] or None,
            },
        )
    return {
        "id": str(oid_row),
        "outlet_id": str(outlet_id),
        "observed_at": now.isoformat(),
        "actor_id": actor.user_id,
        "decision_type": decision_type.strip()[:64],
        "recommended": recommended,
        "actual": actual,
        "notes": (notes or "").strip()[:500] or None,
    }
