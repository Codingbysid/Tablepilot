from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.adapters.sse import notify_outlet_revision
from app.core.clock import Clock, FixedClock, effective_now_utc
from app.core.errors import AppError
from app.domain.forecasting import SectionStaffState, compute_staffing_recommendations
from app.services.booking_service import verify_staff_membership
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    execute_capacity_command,
    record_event,
)

VALID_TASK_TYPES = {
    "NEW_GUESTS_SEATED",
    "WATER_REQUESTED",
    "HIGH_CHAIR_REQUIRED",
    "SERVICE_ASSISTANCE",
    "BIRTHDAY_ARRANGEMENT",
    "ACCESSIBILITY_ASSISTANCE",
    "BILL_REQUESTED",
    "TABLE_CLEANING",
    "MANAGER_ASSISTANCE",
}
VALID_PRIORITIES = {"LOW", "NORMAL", "HIGH", "URGENT"}
ACTIVE_TASK_STATUSES = ("OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "ESCALATED")

# Default R6 meal-stage workload weights (overridable via policies.workload_points)
DEFAULT_STAGE_POINTS = {
    "NEWLY_SEATED": 3,
    "MENU_PROVIDED": 2,
    "ORDERING": 2,
    "ORDER_TAKEN": 2,
    "STARTERS_SERVED": 1,
    "DINING": 1,
    "MAIN_SERVED": 1,
    "DESSERT": 1,
    "DESSERT_SERVED": 1,
    "BILL_REQUESTED": 2,
    "PAYMENT": 2,
    "PAYMENT_COMPLETED": 2,
    "FINISHING": 1,
    "CLEANING": 1,
}


def _serialize_task(r: Any) -> dict[str, Any]:
    return {
        "id": str(r["id"]),
        "outlet_id": str(r["outlet_id"]),
        "section_code": r["section_code"],
        "table_id": str(r["table_id"]) if r["table_id"] else None,
        "table_label": r.get("table_label"),
        "session_id": str(r["session_id"]) if r["session_id"] else None,
        "visit_id": str(r["visit_id"]) if r["visit_id"] else None,
        "task_type": r["task_type"],
        "title": r["title"],
        "notes": r["notes"],
        "priority": r["priority"],
        "status": r["status"],
        "assigned_to_user_id": r["assigned_to_user_id"],
        "assigned_to_name": r["assigned_to_name"],
        "created_by": r["created_by"],
        "due_at_utc": r["due_at_utc"].astimezone(UTC).isoformat() if r["due_at_utc"] else None,
        "completed_at_utc": (
            r["completed_at_utc"].astimezone(UTC).isoformat() if r["completed_at_utc"] else None
        ),
        "completed_by": r["completed_by"],
        "version": int(r["version"]),
        "created_at": r["created_at"].astimezone(UTC).isoformat(),
        "updated_at": r["updated_at"].astimezone(UTC).isoformat(),
    }


async def create_service_task_in_tx(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    section_code: str,
    task_type: str,
    title: str,
    created_by: str,
    table_id: UUID | None = None,
    session_id: UUID | None = None,
    visit_id: UUID | None = None,
    notes: str | None = None,
    priority: str = "NORMAL",
    assigned_to_user_id: str | None = None,
    assigned_to_name: str | None = None,
    dedup_key: str | None = None,
    due_at_utc: datetime | None = None,
) -> UUID | None:
    """Insert a deduplicated service task inside an existing transaction.

    Returns None if an active task with the same dedup_key already exists.
    """
    norm_type = task_type.upper()
    norm_prio = priority.upper()
    if norm_type not in VALID_TASK_TYPES or norm_prio not in VALID_PRIORITIES:
        return None
    has_table = await session.scalar(text("SELECT to_regclass('public.service_tasks') IS NOT NULL"))
    if not has_table:
        return None

    tid = uuid4()
    res = await session.execute(
        text(
            """
            INSERT INTO service_tasks (
                id, outlet_id, section_code, table_id, session_id, visit_id,
                task_type, title, notes, priority, status,
                assigned_to_user_id, assigned_to_name, created_by, dedup_key, due_at_utc
            ) VALUES (
                :id, :oid, :sec, :table_id, :session_id, :visit_id,
                :ttype, :title, :notes, :prio, 'OPEN',
                :auid, :aname, :by, :dkey, :due
            )
            ON CONFLICT DO NOTHING
            RETURNING id
            """
        ),
        {
            "id": tid,
            "oid": outlet_id,
            "sec": section_code.upper(),
            "table_id": table_id,
            "session_id": session_id,
            "visit_id": visit_id,
            "ttype": norm_type,
            "title": title[:160],
            "notes": notes[:500] if notes else None,
            "prio": norm_prio,
            "auid": assigned_to_user_id,
            "aname": assigned_to_name,
            "by": created_by,
            "dkey": dedup_key,
            "due": due_at_utc,
        },
    )
    return res.scalar()


async def list_service_tasks(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    status_filter: str | None = None,
    section_filter: str | None = None,
    include_completed: bool = False,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        member = await verify_staff_membership(session, actor, outlet_id, min_role="cleaner")
        role = str(member["role"])
        live_scope = member["section_scope"]

        clauses = ["t.outlet_id = :oid"]
        params: dict[str, Any] = {"oid": outlet_id}
        if status_filter:
            clauses.append("t.status = :status")
            params["status"] = status_filter.upper()
        elif not include_completed:
            clauses.append("t.status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')")

        if section_filter:
            clauses.append("upper(t.section_code) = upper(:sec)")
            params["sec"] = section_filter

        # Scope visibility strictly by live membership role/section
        if role == "cleaner":
            clauses.append("(t.task_type = 'TABLE_CLEANING' OR t.assigned_to_user_id = :uid)")
            params["uid"] = actor.user_id
        elif role == "server" and live_scope:
            clauses.append("(upper(t.section_code) = upper(:scope) OR t.assigned_to_user_id = :uid)")
            params["scope"] = live_scope
            params["uid"] = actor.user_id

        rows = (
            await session.execute(
                text(
                    f"""
                    SELECT t.*, pt.label AS table_label
                    FROM service_tasks t
                    LEFT JOIN physical_tables pt ON pt.outlet_id = t.outlet_id AND pt.id = t.table_id
                    WHERE {' AND '.join(clauses)}
                    ORDER BY
                        CASE t.priority
                            WHEN 'URGENT' THEN 0
                            WHEN 'HIGH' THEN 1
                            WHEN 'NORMAL' THEN 2
                            ELSE 3
                        END,
                        t.created_at ASC
                    LIMIT 200
                    """
                ),
                params,
            )
        ).mappings().all()

        return {
            "actor_role": role,
            "section_scope": live_scope,
            "tasks": [_serialize_task(dict(r)) for r in rows],
        }


async def create_service_task(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    section_code: str,
    task_type: str,
    title: str,
    table_id: UUID | None = None,
    session_id: UUID | None = None,
    visit_id: UUID | None = None,
    notes: str | None = None,
    priority: str = "NORMAL",
    assigned_to_user_id: str | None = None,
    assigned_to_name: str | None = None,
    dedup_key: str | None = None,
    due_in_minutes: int | None = None,
    idempotency_key: str,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    norm_type = task_type.upper()
    norm_prio = priority.upper()
    if norm_type not in VALID_TASK_TYPES:
        raise AppError(422, "INVALID_TASK_TYPE", f"Unsupported task type '{task_type}'.")
    if norm_prio not in VALID_PRIORITIES:
        raise AppError(422, "INVALID_PRIORITY", f"Unsupported priority '{priority}'.")

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        member = await verify_staff_membership(s, a, o, min_role="cleaner")
        if member["role"] == "cleaner" and norm_type != "TABLE_CLEANING":
            raise AppError(403, "FORBIDDEN", "Cleaning staff can only create table-cleaning tasks.")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        due = ctx.now_utc + timedelta(minutes=due_in_minutes) if due_in_minutes else None
        effective_dedup = dedup_key or (
            f"auto:{norm_type}:{table_id or session_id or section_code.upper()}"
            if norm_type in {"TABLE_CLEANING", "BILL_REQUESTED", "WATER_REQUESTED", "HIGH_CHAIR_REQUIRED"}
            else None
        )
        created_id = await create_service_task_in_tx(
            session,
            outlet_id=outlet_id,
            section_code=section_code,
            task_type=norm_type,
            title=title.strip() or norm_type.replace("_", " ").title(),
            created_by=actor.user_id,
            table_id=table_id,
            session_id=session_id,
            visit_id=visit_id,
            notes=notes,
            priority=norm_prio,
            assigned_to_user_id=assigned_to_user_id,
            assigned_to_name=assigned_to_name,
            dedup_key=effective_dedup,
            due_at_utc=due,
        )
        if created_id is None and effective_dedup:
            existing = (
                await session.execute(
                    text(
                        """
                        SELECT t.*, pt.label AS table_label
                        FROM service_tasks t
                        LEFT JOIN physical_tables pt ON pt.outlet_id = t.outlet_id AND pt.id = t.table_id
                        WHERE t.outlet_id = :oid AND t.dedup_key = :dk
                          AND t.status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')
                        LIMIT 1
                        """
                    ),
                    {"oid": outlet_id, "dk": effective_dedup},
                )
            ).mappings().first()
            if existing is not None:
                return CommandOutcome(
                    status_code=200,
                    body={"task": _serialize_task(dict(existing)), "deduplicated": True},
                    new_revision=ctx.revision,
                )
            raise AppError(409, "TASK_CONFLICT", "Active task already exists.")

        row = (
            await session.execute(
                text(
                    """
                    SELECT t.*, pt.label AS table_label
                    FROM service_tasks t
                    LEFT JOIN physical_tables pt ON pt.outlet_id = t.outlet_id AND pt.id = t.table_id
                    WHERE t.outlet_id = :oid AND t.id = :tid
                    """
                ),
                {"oid": outlet_id, "tid": created_id},
            )
        ).mappings().one()

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source=actor.role,
            action="TASK_CREATED",
            entity_type="SERVICE_TASK",
            entity_id=created_id,
            reason=norm_type,
            occurred_at=ctx.now_utc,
            metadata={"section_code": section_code.upper(), "priority": norm_prio},
        )
        return CommandOutcome(
            status_code=201,
            body={"task": _serialize_task(dict(row)), "deduplicated": False},
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation="create_service_task",
        idempotency_key=idempotency_key,
        target_id=str(table_id or section_code),
        expected_version=None,
        payload={
            "section_code": section_code,
            "task_type": norm_type,
            "title": title,
            "table_id": str(table_id) if table_id else None,
            "priority": norm_prio,
            "dedup_key": dedup_key,
        },
        handler=_handle,
        clock_override=clock_override,
        recheck_auth=_recheck,
        on_commit_notify=notify_outlet_revision,
    )


async def act_on_service_task(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    task_id: UUID,
    actor: Actor,
    action: str,
    payload: dict[str, Any],
    idempotency_key: str,
    expected_version: int | None = None,
    clock_override: Clock | None = None,
) -> CommandOutcome:
    norm = action.lower().strip()
    if norm not in {"accept", "start", "complete", "cancel", "reassign", "escalate"}:
        raise AppError(422, "INVALID_TASK_ACTION", f"Unsupported task action '{action}'.")

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        min_role = "manager" if norm in {"reassign", "cancel"} else "cleaner"
        await verify_staff_membership(s, a, o, min_role=min_role)

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        task = (
            await session.execute(
                text("SELECT * FROM service_tasks WHERE outlet_id = :oid AND id = :tid"),
                {"oid": outlet_id, "tid": task_id},
            )
        ).mappings().first()
        if task is None:
            raise AppError(404, "TASK_NOT_FOUND", "Service task not found.")
        member = await verify_staff_membership(session, actor, outlet_id, min_role="cleaner")
        if member["role"] == "cleaner":
            assigned = task["assigned_to_user_id"] == actor.user_id
            if str(task["task_type"]) != "TABLE_CLEANING" and not assigned:
                raise AppError(403, "FORBIDDEN", "Cleaning staff can only act on cleaning tasks.")
        if expected_version is not None and int(task["version"]) != expected_version:
            raise AppError(409, "VERSION_CONFLICT", "Task was updated by another staff member.")

        status = str(task["status"])
        auid = task["assigned_to_user_id"]
        aname = task["assigned_to_name"]
        prio = task["priority"]
        completed_at = task["completed_at_utc"]
        completed_by = task["completed_by"]
        notes = task["notes"]

        actor_name = await session.scalar(
            text("SELECT display_name FROM memberships WHERE outlet_id = :oid AND user_id = :uid AND active = true"),
            {"oid": outlet_id, "uid": actor.user_id},
        )

        if norm == "accept":
            status = "ACKNOWLEDGED"
            auid = auid or actor.user_id
            aname = aname or (actor_name or actor.user_id)
        elif norm == "start":
            status = "IN_PROGRESS"
            auid = auid or actor.user_id
            aname = aname or (actor_name or actor.user_id)
        elif norm == "complete":
            status = "COMPLETED"
            completed_at = ctx.now_utc
            completed_by = actor.user_id
        elif norm == "cancel":
            status = "CANCELLED"
        elif norm == "escalate":
            status = "ESCALATED"
            prio = "URGENT"
            if payload.get("reason"):
                notes = f"{notes + ' | ' if notes else ''}Escalated: {payload['reason']}"
        elif norm == "reassign":
            auid = str(payload.get("assigned_to_user_id") or "").strip() or None
            aname = str(payload.get("assigned_to_name") or "").strip() or auid
            if not auid:
                raise AppError(422, "MISSING_ASSIGNEE", "assigned_to_user_id is required to reassign.")

        updated = (
            await session.execute(
                text(
                    """
                    UPDATE service_tasks
                    SET status = :status,
                        priority = :prio,
                        assigned_to_user_id = :auid,
                        assigned_to_name = :aname,
                        notes = :notes,
                        completed_at_utc = :cat,
                        completed_by = :cby,
                        version = version + 1,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :tid
                    RETURNING *
                    """
                ),
                {
                    "oid": outlet_id,
                    "tid": task_id,
                    "status": status,
                    "prio": prio,
                    "auid": auid,
                    "aname": aname,
                    "notes": notes,
                    "cat": completed_at,
                    "cby": completed_by,
                    "now": ctx.now_utc,
                },
            )
        ).mappings().one()
        tlabel = None
        if updated["table_id"]:
            tlabel = await session.scalar(
                text("SELECT label FROM physical_tables WHERE outlet_id = :oid AND id = :pid"),
                {"oid": outlet_id, "pid": updated["table_id"]},
            )
        out_dict = dict(updated)
        out_dict["table_label"] = tlabel

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source=actor.role,
            action=f"TASK_{norm.upper()}",
            entity_type="SERVICE_TASK",
            entity_id=task_id,
            reason=str(payload.get("reason") or status),
            occurred_at=ctx.now_utc,
        )
        return CommandOutcome(
            status_code=200,
            body={"task": _serialize_task(out_dict)},
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation=f"task_action:{norm}",
        idempotency_key=idempotency_key,
        target_id=str(task_id),
        expected_version=expected_version,
        payload={"action": norm, **payload},
        handler=_handle,
        clock_override=clock_override,
        recheck_auth=_recheck,
        on_commit_notify=notify_outlet_revision,
    )


async def get_staff_coordination_snapshot(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    service_date: date | None = None,
    shift_name: str = "Dinner",
    clock_override: Clock | None = None,
) -> dict[str, Any]:
    """Manager-only live staff coordination view with exact claim-based section attribution."""
    async with (session.begin_nested() if session.in_transaction() else session.begin()):
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")

        outlet = (
            await session.execute(
                text(
                    """
                    SELECT o.code, o.name, o.timezone, s.revision, s.demo_clock_utc
                    FROM outlets o JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().one()
        tz_name = str(outlet["timezone"])
        now_utc = effective_now_utc(outlet["demo_clock_utc"], override=clock_override)
        target_date = service_date or now_utc.astimezone(ZoneInfo(tz_name)).date()

        pol = (
            await session.execute(
                text("SELECT workload_points, points_per_server FROM policies WHERE outlet_id = :oid ORDER BY version DESC LIMIT 1"),
                {"oid": outlet_id},
            )
        ).mappings().one()
        raw_wp = dict(pol["workload_points"] or {})
        pts_per_server = int(pol["points_per_server"] or 6)
        stage_pts = dict(DEFAULT_STAGE_POINTS)
        stage_pts["NEWLY_SEATED"] = int(raw_wp.get("newly_seated", 3))
        stage_pts["ORDERING"] = int(raw_wp.get("ordering", 2))
        stage_pts["ORDER_TAKEN"] = int(raw_wp.get("ordering", 2))
        stage_pts["MENU_PROVIDED"] = int(raw_wp.get("ordering", 2))
        stage_pts["DINING"] = int(raw_wp.get("dining", 1))
        stage_pts["CLEANING"] = int(raw_wp.get("resetting", 1))
        arriving_pts = int(raw_wp.get("arriving", 3))

        floor = (
            await session.execute(
                text("SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'PUBLISHED' LIMIT 1"),
                {"oid": outlet_id},
            )
        ).mappings().first()
        sections: list[dict[str, Any]] = []
        if floor is not None:
            sec_rows = (
                await session.execute(
                    text(
                        """
                        SELECT code, name, min_coverage, unavailable
                        FROM sections
                        WHERE outlet_id = :oid AND floor_version_id = :fid
                        ORDER BY code
                        """
                    ),
                    {"oid": outlet_id, "fid": floor["id"]},
                )
            ).mappings().all()
            sections = [dict(r) for r in sec_rows]

        sec_codes = {s["code"] for s in sections}
        metrics_by_sec: dict[str, dict[str, Any]] = {
            s["code"]: {
                "section_code": s["code"],
                "section_name": s["name"],
                "active": not bool(s["unavailable"]),
                "min_coverage": int(s["min_coverage"]),
                "active_tables": 0,
                "seated_covers": 0,
                "newly_seated": 0,
                "awaiting_orders": 0,
                "awaiting_payment": 0,
                "cleaning_backlog": 0,
                "upcoming_reservations": 0,
                "workload_points": 0,
                "assigned_servers": 0,
                "eligible_donors": 0,
                "assigned_staff": [],
            }
            for s in sections
        }

        # Deduplicate live sessions by visit_id so combined-table visits count ONCE
        live_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, visit_id, section_code, party_size, meal_stage, departed_at
                    FROM table_sessions
                    WHERE outlet_id = :oid AND reset_at IS NULL
                    ORDER BY section_code, id
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        seen_visits: set[str] = set()
        for sr in live_rows:
            sc = sr["section_code"]
            if sc not in metrics_by_sec:
                continue
            m = metrics_by_sec[sc]
            is_cleaning = sr["meal_stage"] == "CLEANING" or sr["departed_at"] is not None
            if is_cleaning:
                m["cleaning_backlog"] += 1
                m["workload_points"] += stage_pts.get("CLEANING", 1)
                continue
            m["active_tables"] += 1
            dedup_vkey = str(sr["visit_id"] or sr["id"])
            if dedup_vkey in seen_visits:
                continue
            seen_visits.add(dedup_vkey)
            m["seated_covers"] += int(sr["party_size"])
            st = str(sr["meal_stage"]).upper()
            m["workload_points"] += stage_pts.get(st, 1)
            if st == "NEWLY_SEATED":
                m["newly_seated"] += 1
            elif st in {"MENU_PROVIDED", "ORDERING", "ORDER_TAKEN"}:
                m["awaiting_orders"] += 1
            elif st in {"BILL_REQUESTED", "PAYMENT", "PAYMENT_COMPLETED", "FINISHING"}:
                m["awaiting_payment"] += 1

        # Exact claim-based attribution for upcoming reservations (next 30 min)
        # Never dump bookings onto sections[0]! Track unallocated bookings explicitly.
        unassigned_future_demand = 0
        if floor is not None:
            bk_rows = (
                await session.execute(
                    text(
                        """
                        SELECT b.id, b.party_size, b.scheduled_start_utc,
                               (
                                   SELECT s.code
                                   FROM claims c
                                   JOIN tables t ON t.outlet_id = c.outlet_id
                                       AND t.floor_version_id = :fid
                                       AND t.physical_table_id = c.table_id
                                   JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                                   WHERE c.outlet_id = b.outlet_id
                                     AND c.owner_type = 'BOOKING'
                                     AND c.owner_id = b.id
                                     AND c.active = true
                                   ORDER BY s.code, t.label
                                   LIMIT 1
                               ) AS primary_section
                        FROM bookings b
                        WHERE b.outlet_id = :oid
                          AND b.status IN ('CONFIRMED', 'CHECKED_IN')
                          AND b.scheduled_start_utc >= :wstart
                          AND b.scheduled_start_utc < :wend
                        ORDER BY b.id
                        """
                    ),
                    {
                        "oid": outlet_id,
                        "fid": floor["id"],
                        "wstart": now_utc - timedelta(minutes=15),
                        "wend": now_utc + timedelta(minutes=30),
                    },
                )
            ).mappings().all()
            for br in bk_rows:
                psec = br["primary_section"]
                if psec and psec in metrics_by_sec:
                    metrics_by_sec[psec]["upcoming_reservations"] += 1
                    metrics_by_sec[psec]["workload_points"] += arriving_pts
                else:
                    unassigned_future_demand += 1

        # Load live roster for service date
        roster_rows = (
            await session.execute(
                text(
                    """
                    SELECT *
                    FROM roster
                    WHERE outlet_id = :oid AND service_date = :sdate AND shift_name = :sn
                    ORDER BY section_code, staff_name
                    """
                ),
                {"oid": outlet_id, "sdate": target_date, "sn": shift_name},
            )
        ).mappings().all()
        roster_list: list[dict[str, Any]] = []
        for rr in roster_rows:
            st_status = str(rr.get("status") or "ON_SHIFT")
            is_on_shift = bool(rr["active"]) and st_status in {"ON_SHIFT", "TEMPORARY_SUPPORT"}
            sc = rr["section_code"]
            r_dict = {
                "id": str(rr["id"]),
                "staff_user_id": rr["staff_user_id"],
                "staff_name": rr["staff_name"],
                "section_code": sc,
                "role": rr["role"],
                "status": st_status,
                "eligible_donor": bool(rr["eligible_donor"]),
                "is_temporary_support": bool(rr.get("is_temporary_support")),
                "reassigned_from_section": rr.get("reassigned_from_section"),
                "active": bool(rr["active"]),
                "version": int(rr.get("version") or 1),
            }
            roster_list.append(r_dict)
            if rr["role"] in {"server", "captain"} and is_on_shift and sc in sec_codes:
                metrics_by_sec[sc]["assigned_servers"] += 1
                metrics_by_sec[sc]["assigned_staff"].append(r_dict)
                if bool(rr["eligible_donor"]) and not rr.get("reassigned_from_section") and st_status == "ON_SHIFT":
                    metrics_by_sec[sc]["eligible_donors"] += 1

        staff_states = [
            SectionStaffState(
                section_code=m["section_code"],
                workload_points=m["workload_points"],
                assigned_servers=m["assigned_servers"],
                eligible_donors=m["eligible_donors"],
                min_coverage=m["min_coverage"],
                active=m["active"],
            )
            for m in metrics_by_sec.values()
        ]
        recs = compute_staffing_recommendations(staff_states, points_per_server=pts_per_server)
        rec_by_sec = {r["section_code"]: r for r in recs["sections"]}

        section_cards: list[dict[str, Any]] = []
        for code in sorted(metrics_by_sec.keys()):
            m = metrics_by_sec[code]
            rr_sec = rec_by_sec[code]
            req = int(rr_sec["required_servers"])
            assigned = int(m["assigned_servers"])
            if not m["active"]:
                indicator = "GREY"
            elif assigned < req or (m["workload_points"] > assigned * pts_per_server and assigned > 0):
                indicator = "RED"
            elif m["workload_points"] >= max(1, int(assigned * pts_per_server * 0.75)):
                indicator = "AMBER"
            else:
                indicator = "GREEN"
            section_cards.append(
                {
                    **m,
                    "required_servers": req,
                    "projected_assigned": rr_sec["projected_assigned"],
                    "status_indicator": indicator,
                }
            )

        dec_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, decision, decision_reason, decided_by, decided_at
                    FROM workload_snapshots
                    WHERE outlet_id = :oid AND service_date = :sdate AND decision IS NOT NULL
                    ORDER BY decided_at DESC LIMIT 10
                    """
                ),
                {"oid": outlet_id, "sdate": target_date},
            )
        ).mappings().all()

        return {
            "outlet_code": outlet["code"],
            "service_date": target_date.isoformat(),
            "shift_name": shift_name,
            "revision": int(outlet["revision"]),
            "points_per_server": pts_per_server,
            "sections": section_cards,
            "roster": roster_list,
            "proposed_moves": recs["proposed_moves"],
            "uncovered_positions": recs["uncovered_positions"],
            "total_uncovered": recs["total_uncovered"],
            "unassigned_future_demand": unassigned_future_demand,
            "decisions": [
                {
                    "id": str(d["id"]),
                    "decision": d["decision"],
                    "reason": d["decision_reason"],
                    "decided_by": d["decided_by"],
                    "decided_at": d["decided_at"].isoformat() if d["decided_at"] else None,
                }
                for d in dec_rows
            ],
        }


async def execute_staff_coordination_action(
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
    """Transactional manager staff coordination mutations persisting roster AND live memberships."""
    norm = action.lower().strip()
    allowed = {
        "assign_section",
        "reassign_section",
        "add_temporary_support",
        "mark_unavailable",
        "start_shift",
        "end_shift",
        "approve_transfer",
        "dismiss_recommendation",
    }
    if norm not in allowed:
        raise AppError(422, "INVALID_ACTION", f"Unsupported coordination action '{action}'.")

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        await verify_staff_membership(s, a, o, min_role="manager")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        sdate = (
            date.fromisoformat(str(payload["service_date"]))
            if payload.get("service_date")
            else ctx.now_utc.astimezone(ZoneInfo(ctx.timezone)).date()
        )
        shift_name = str(payload.get("shift_name") or "Dinner")

        if norm == "dismiss_recommendation":
            reason = str(payload.get("reason") or "Dismissed by manager").strip()
            snap_id = uuid4()
            await session.execute(
                text(
                    """
                    INSERT INTO workload_snapshots (
                        id, outlet_id, service_date, shift_name, as_of_utc,
                        section_loads, recommendations, uncovered_positions,
                        decision, decision_reason, decided_by, decided_at
                    ) VALUES (
                        :id, :oid, :sdate, :sn, :now,
                        '{}'::jsonb, CAST(:rec AS jsonb), '[]'::jsonb,
                        'DISMISSED', :reason, :by, :now
                    )
                    """
                ),
                {
                    "id": snap_id,
                    "oid": outlet_id,
                    "sdate": sdate,
                    "sn": shift_name,
                    "now": ctx.now_utc,
                    "rec": json.dumps(payload.get("recommendation_summary") or {}, default=str),
                    "reason": reason,
                    "by": actor.user_id,
                },
            )
            rev = ctx.revision + 1
            await record_event(
                session,
                outlet_id=outlet_id,
                revision=rev,
                actor=actor,
                source="manager",
                action="STAFFING_MOVE_DISMISSED",
                entity_type="WORKLOAD_SNAPSHOT",
                entity_id=snap_id,
                reason=reason,
                occurred_at=ctx.now_utc,
            )
            return CommandOutcome(status_code=200, body={"status": "DISMISSED", "reason": reason}, new_revision=rev)

        if norm == "add_temporary_support":
            uid = str(payload.get("staff_user_id") or f"temp-{uuid4().hex[:6]}").strip()
            sname = str(payload.get("staff_name") or "Temp Support").strip()
            sec = str(payload["section_code"]).strip().upper()
            role = str(payload.get("role") or "server")
            rid = uuid4()
            await session.execute(
                text(
                    """
                    INSERT INTO roster (
                        id, outlet_id, service_date, shift_name, staff_user_id, staff_name,
                        section_code, role, eligible_donor, active, status, is_temporary_support,
                        shift_started_at, updated_at, version
                    ) VALUES (
                        :id, :oid, :sdate, :sn, :uid, :name,
                        :sec, :role, false, true, 'TEMPORARY_SUPPORT', true,
                        :now, :now, 1
                    )
                    ON CONFLICT (outlet_id, service_date, shift_name, staff_user_id)
                    DO UPDATE SET section_code = EXCLUDED.section_code,
                                  status = 'TEMPORARY_SUPPORT',
                                  is_temporary_support = true,
                                  active = true,
                                  updated_at = :now,
                                  version = roster.version + 1
                    """
                ),
                {
                    "id": rid,
                    "oid": outlet_id,
                    "sdate": sdate,
                    "sn": shift_name,
                    "uid": uid,
                    "name": sname,
                    "sec": sec,
                    "role": role,
                    "now": ctx.now_utc,
                },
            )
            rev = ctx.revision + 1
            await record_event(
                session,
                outlet_id=outlet_id,
                revision=rev,
                actor=actor,
                source="manager",
                action="STAFF_TEMP_SUPPORT_ADDED",
                entity_type="ROSTER",
                entity_id=rid,
                reason=f"{sname} -> {sec}",
                occurred_at=ctx.now_utc,
            )
            return CommandOutcome(
                status_code=201,
                body={"staff_user_id": uid, "section_code": sec, "status": "TEMPORARY_SUPPORT"},
                new_revision=rev,
            )

        if norm == "approve_transfer":
            from_sec = str(payload["from_section"]).strip().upper()
            to_sec = str(payload["to_section"]).strip().upper()
            if from_sec == to_sec:
                raise AppError(422, "SAME_SECTION", "Source and destination sections must differ.")
            # Recompute under the same outlet lock, including updated roster and seating.
            live = await get_staff_coordination_snapshot(
                session, outlet_id=outlet_id, actor=actor, service_date=sdate,
                shift_name=shift_name, clock_override=FixedClock(ctx.now_utc),
            )
            if not any(
                move["from_section"] == from_sec and move["to_section"] == to_sec
                for move in live["proposed_moves"]
            ):
                raise AppError(409, "TRANSFER_STALE", "Staffing changed. Review the current suggestions.")
            # Pick specified staff_user_id or first eligible donor in from_sec
            target_uid = payload.get("staff_user_id")
            if target_uid:
                donor = (
                    await session.execute(
                        text(
                            """
                            SELECT * FROM roster
                            WHERE outlet_id = :oid AND service_date = :sdate AND shift_name = :sn
                              AND staff_user_id = :uid AND upper(section_code) = :fsec
                              AND eligible_donor = true AND reassigned_from_section IS NULL
                              AND role IN ('server', 'captain')
                              AND active = true AND status = 'ON_SHIFT'
                            FOR UPDATE
                            """
                        ),
                        {"oid": outlet_id, "sdate": sdate, "sn": shift_name, "uid": str(target_uid), "fsec": from_sec},
                    )
                ).mappings().first()
            else:
                donor = (
                    await session.execute(
                        text(
                            """
                            SELECT * FROM roster
                            WHERE outlet_id = :oid AND service_date = :sdate AND shift_name = :sn
                              AND upper(section_code) = :fsec AND eligible_donor = true AND role IN ('server', 'captain')
                              AND active = true AND status = 'ON_SHIFT' AND reassigned_from_section IS NULL
                            ORDER BY staff_name
                            LIMIT 1
                            FOR UPDATE
                            """
                        ),
                        {"oid": outlet_id, "sdate": sdate, "sn": shift_name, "fsec": from_sec},
                    )
                ).mappings().first()
            if donor is None:
                raise AppError(409, "NO_ELIGIBLE_DONOR", f"No eligible on-shift staff available in {from_sec} to transfer.")

            if expected_version is not None and int(donor["version"]) != expected_version:
                raise AppError(409, "VERSION_CONFLICT", "This staff assignment changed. Refresh.")
            await session.execute(
                text(
                    """
                    UPDATE roster
                    SET section_code = :tsec,
                        reassigned_from_section = :fsec,
                        updated_at = :now,
                        version = version + 1
                    WHERE outlet_id = :oid AND id = :rid
                    """
                ),
                {"oid": outlet_id, "rid": donor["id"], "tsec": to_sec, "fsec": from_sec, "now": ctx.now_utc},
            )
            # Propagate live transfer to active membership so the server immediately sees the new section
            await session.execute(
                text(
                    """
                    UPDATE memberships
                    SET section_scope = :tsec
                    WHERE outlet_id = :oid AND user_id = :uid AND active = true AND role IN ('server', 'captain')
                    """
                ),
                {"oid": outlet_id, "uid": donor["staff_user_id"], "tsec": to_sec},
            )
            snap_id = uuid4()
            reason = str(payload.get("reason") or f"Transferred {donor['staff_name']} from {from_sec} to {to_sec}")
            await session.execute(
                text(
                    """
                    INSERT INTO workload_snapshots (
                        id, outlet_id, service_date, shift_name, as_of_utc,
                        section_loads, recommendations, uncovered_positions,
                        decision, decision_reason, decided_by, decided_at
                    ) VALUES (
                        :id, :oid, :sdate, :sn, :now,
                        '{}'::jsonb, CAST(:rec AS jsonb), '[]'::jsonb,
                        'ACCEPTED', :reason, :by, :now
                    )
                    """
                ),
                {
                    "id": snap_id,
                    "oid": outlet_id,
                    "sdate": sdate,
                    "sn": shift_name,
                    "now": ctx.now_utc,
                    "rec": json.dumps({"from_section": from_sec, "to_section": to_sec, "staff_user_id": donor["staff_user_id"]}),
                    "reason": reason,
                    "by": actor.user_id,
                },
            )
            rev = ctx.revision + 1
            await record_event(
                session,
                outlet_id=outlet_id,
                revision=rev,
                actor=actor,
                source="manager",
                action="STAFF_TRANSFERRED",
                entity_type="ROSTER",
                entity_id=donor["id"],
                reason=reason,
                occurred_at=ctx.now_utc,
            )
            return CommandOutcome(
                status_code=200,
                body={
                    "staff_user_id": donor["staff_user_id"],
                    "staff_name": donor["staff_name"],
                    "from_section": from_sec,
                    "to_section": to_sec,
                    "status": "TRANSFERRED",
                },
                new_revision=rev,
            )

        # Direct roster entry updates: assign_section, reassign_section, mark_unavailable, start_shift, end_shift
        staff_uid = str(payload.get("staff_user_id") or "").strip()
        if not staff_uid:
            raise AppError(422, "MISSING_STAFF", "staff_user_id is required.")
        rrow = (
            await session.execute(
                text(
                    """
                    SELECT * FROM roster
                    WHERE outlet_id = :oid AND service_date = :sdate AND shift_name = :sn AND staff_user_id = :uid
                    FOR UPDATE
                    """
                ),
                {"oid": outlet_id, "sdate": sdate, "sn": shift_name, "uid": staff_uid},
            )
        ).mappings().first()
        if rrow is None:
            raise AppError(404, "ROSTER_NOT_FOUND", "Staff roster entry not found for this shift.")
        if expected_version is not None and int(rrow.get("version") or 1) != expected_version:
            raise AppError(409, "VERSION_CONFLICT", "Staff assignment was updated elsewhere.")

        next_sec = str(rrow["section_code"])
        next_status = str(rrow.get("status") or "ON_SHIFT")
        next_active = bool(rrow["active"])
        reassigned_from = rrow.get("reassigned_from_section")
        started_at = rrow.get("shift_started_at")
        ended_at = rrow.get("shift_ended_at")

        if norm in {"assign_section", "reassign_section"}:
            target_sec = str(payload["section_code"]).strip().upper()
            if target_sec != next_sec:
                reassigned_from = next_sec
                next_sec = target_sec
            await session.execute(
                text(
                    """
                    UPDATE memberships
                    SET section_scope = :sec
                    WHERE outlet_id = :oid AND user_id = :uid AND active = true AND role IN ('server', 'captain')
                    """
                ),
                {"oid": outlet_id, "uid": staff_uid, "sec": next_sec},
            )
        elif norm == "mark_unavailable":
            next_status = "UNAVAILABLE"
            next_active = False
        elif norm == "start_shift":
            next_status = "ON_SHIFT"
            next_active = True
            started_at = ctx.now_utc
            ended_at = None
        elif norm == "end_shift":
            next_status = "OFF_SHIFT"
            next_active = False
            ended_at = ctx.now_utc

        await session.execute(
            text(
                """
                UPDATE roster
                SET section_code = :sec,
                    status = :status,
                    active = :active,
                    reassigned_from_section = :rfrom,
                    shift_started_at = :sstart,
                    shift_ended_at = :send,
                    updated_at = :now,
                    version = version + 1
                WHERE outlet_id = :oid AND id = :rid
                """
            ),
            {
                "oid": outlet_id,
                "rid": rrow["id"],
                "sec": next_sec,
                "status": next_status,
                "active": next_active,
                "rfrom": reassigned_from,
                "sstart": started_at,
                "send": ended_at,
                "now": ctx.now_utc,
            },
        )
        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source="manager",
            action=f"STAFF_{norm.upper()}",
            entity_type="ROSTER",
            entity_id=rrow["id"],
            reason=f"{rrow['staff_name']} -> {next_sec} ({next_status})",
            occurred_at=ctx.now_utc,
        )
        return CommandOutcome(
            status_code=200,
            body={
                "staff_user_id": staff_uid,
                "section_code": next_sec,
                "status": next_status,
                "active": next_active,
            },
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation=f"staff_coord:{norm}",
        idempotency_key=idempotency_key,
        target_id=str(payload.get("staff_user_id") or payload.get("to_section") or outlet_id),
        expected_version=expected_version,
        payload={"action": norm, **payload},
        handler=_handle,
        clock_override=clock_override,
        recheck_auth=_recheck,
        on_commit_notify=notify_outlet_revision,
    )
