from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_system_bypass, set_tenant_context
from app.core.errors import AppError
from app.core.passwords import hash_password
from app.services.booking_service import verify_staff_membership
from app.services.staff_auth_service import record_staff_audit
from app.services.tx import Actor

REQUIRED_STEPS = {1, 2, 3, 4, 5, 6}


async def start_onboarding(
    session: AsyncSession,
    *,
    restaurant_name: str,
    outlet_name: str,
    address: str,
    timezone: str,
    owner_user_id: str,
    owner_display_name: str,
    password: str,
) -> dict[str, Any]:
    await set_system_bypass(session)
    tz = timezone.strip() or "Asia/Kolkata"
    try:
        ZoneInfo(tz)
    except Exception as exc:
        raise AppError(422, "INVALID_TIMEZONE", "Timezone must be a valid IANA name.") from exc
    org_id = uuid4()
    outlet_id = uuid4()
    slug_base = "".join(ch.lower() if ch.isalnum() else "-" for ch in outlet_name).strip("-") or "outlet"
    slug = f"{slug_base}-{str(outlet_id)[:8]}"
    code = f"NEW-{str(outlet_id)[:4].upper()}"
    await session.execute(
        text("INSERT INTO organizations (id, name) VALUES (:id, :name)"),
        {"id": org_id, "name": restaurant_name.strip()},
    )
    await session.execute(
        text(
            """
            INSERT INTO outlets (
                id, organization_id, slug, code, name, timezone, currency, support_contact,
                pilot_mode, is_synthetic
            )
            VALUES (
                :id, :org, :slug, :code, :name, :tz, 'INR', :addr,
                'SHADOW', false
            )
            """
        ),
        {
            "id": outlet_id,
            "org": org_id,
            "slug": slug,
            "code": code,
            "name": outlet_name.strip(),
            "tz": tz,
            "addr": address.strip() or "Front desk",
        },
    )
    await session.execute(
        text("INSERT INTO outlet_state (outlet_id, revision) VALUES (:oid, 0)"),
        {"oid": outlet_id},
    )
    await session.execute(
        text(
            """
            INSERT INTO policies (
                id, outlet_id, version, effective_from, dining_minutes, reset_minutes,
                late_grace_minutes, max_online_party_size
            ) VALUES (
                :id, :oid, 1, :d, 75, 10, 10, 8
            )
            """
        ),
        {"id": uuid4(), "oid": outlet_id, "d": date.today()},
    )
    await session.execute(
        text(
            """
            INSERT INTO memberships (id, outlet_id, user_id, display_name, role, active)
            VALUES (:id, :oid, :uid, :name, 'owner', true)
            """
        ),
        {"id": uuid4(), "oid": outlet_id, "uid": owner_user_id, "name": owner_display_name},
    )
    await session.execute(
        text(
            """
            INSERT INTO staff_credentials (id, outlet_id, user_id, password_hash)
            VALUES (:id, :oid, :uid, :ph)
            """
        ),
        {"id": uuid4(), "oid": outlet_id, "uid": owner_user_id, "ph": hash_password(password)},
    )
    payload = {
        "restaurant_name": restaurant_name.strip(),
        "outlet_name": outlet_name.strip(),
        "address": address.strip(),
        "timezone": tz,
        "completed_steps": [1],
    }
    await session.execute(
        text(
            """
            INSERT INTO onboarding_progress (outlet_id, organization_id, current_step, status, payload)
            VALUES (:oid, :org, 2, 'IN_PROGRESS', CAST(:payload AS jsonb))
            """
        ),
        {"oid": outlet_id, "org": org_id, "payload": json.dumps(payload)},
    )
    return {
        "outlet_id": str(outlet_id),
        "outlet_code": code,
        "slug": slug,
        "pilot_mode": "SHADOW",
        "is_synthetic": False,
        "current_step": 2,
        "status": "IN_PROGRESS",
        "accepts_live_reservations": False,
    }


async def get_onboarding(session: AsyncSession, *, outlet_id: UUID, actor: Actor) -> dict[str, Any]:
    await set_tenant_context(session, outlet_id)
    await verify_staff_membership(session, actor, outlet_id, min_role="manager")
    row = (
        await session.execute(
            text("SELECT * FROM onboarding_progress WHERE outlet_id = :oid"),
            {"oid": outlet_id},
        )
    ).mappings().first()
    if row is None:
        return {"status": "ACTIVE", "current_step": 6, "accepts_live_reservations": True, "payload": {}}
    payload = dict(row["payload"] or {})
    return {
        "status": row["status"],
        "current_step": int(row["current_step"]),
        "payload": payload,
        "accepts_live_reservations": row["status"] == "ACTIVE",
        "updated_at": row["updated_at"].isoformat(),
    }


async def save_onboarding_step(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    step: int,
    data: dict[str, Any],
) -> dict[str, Any]:
    await set_tenant_context(session, outlet_id)
    await verify_staff_membership(session, actor, outlet_id, min_role="manager")
    if step not in REQUIRED_STEPS:
        raise AppError(422, "INVALID_STEP", "Onboarding step must be between 1 and 6.")
    row = (
        await session.execute(
            text("SELECT * FROM onboarding_progress WHERE outlet_id = :oid FOR UPDATE"),
            {"oid": outlet_id},
        )
    ).mappings().first()
    if row is None:
        raise AppError(404, "ONBOARDING_NOT_FOUND", "No onboarding record for this outlet.")
    payload = dict(row["payload"] or {})
    payload[f"step_{step}"] = data
    completed = set(payload.get("completed_steps") or [])
    completed.add(step)
    payload["completed_steps"] = sorted(completed)

    if step == 2:
        await _apply_hours(session, outlet_id, data, payload.get("timezone") or "Asia/Kolkata")
    if step == 3:
        await _apply_floor(session, outlet_id, actor, data)
    if step == 4:
        await _apply_policy(session, outlet_id, data)
    next_step = min(6, step + 1)
    status = "READY" if completed >= {1, 2, 3, 4, 5} else "IN_PROGRESS"
    await session.execute(
        text(
            """
            UPDATE onboarding_progress
            SET current_step = :step, status = :status, payload = CAST(:payload AS jsonb), updated_at = now()
            WHERE outlet_id = :oid
            """
        ),
        {"oid": outlet_id, "step": next_step, "status": status, "payload": json.dumps(payload)},
    )
    return await get_onboarding(session, outlet_id=outlet_id, actor=actor)


async def activate_outlet(session: AsyncSession, *, outlet_id: UUID, actor: Actor) -> dict[str, Any]:
    state = await get_onboarding(session, outlet_id=outlet_id, actor=actor)
    completed = set((state.get("payload") or {}).get("completed_steps") or [])
    if not {1, 2, 3, 4, 5}.issubset(completed):
        raise AppError(
            409,
            "ONBOARDING_INCOMPLETE",
            "Finish hours, floor, policy and staff setup before accepting live reservations.",
        )
    tables = int(
        await session.scalar(
            text(
                """
                SELECT COUNT(*) FROM tables t
                JOIN floor_versions f ON f.outlet_id = t.outlet_id AND f.id = t.floor_version_id
                WHERE t.outlet_id = :oid AND t.active = true AND f.status = 'PUBLISHED'
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )
    if tables < 1:
        raise AppError(409, "FLOOR_REQUIRED", "Publish at least one table before activation.")
    await session.execute(
        text(
            """
            UPDATE onboarding_progress
            SET status = 'ACTIVE', current_step = 6, updated_at = now()
            WHERE outlet_id = :oid
            """
        ),
        {"oid": outlet_id},
    )
    await record_staff_audit(
        session,
        outlet_id=outlet_id,
        actor_user_id=actor.user_id,
        action="OUTLET_ACTIVATED",
    )
    return {"status": "ACTIVE", "accepts_live_reservations": True}


async def require_live_reservations(session: AsyncSession, outlet_id: UUID) -> None:
    if not await outlet_accepts_live_reservations(session, outlet_id):
        raise AppError(
            409,
            "ONBOARDING_INCOMPLETE",
            "This restaurant is still being set up and cannot accept live reservations.",
        )


async def outlet_accepts_live_reservations(session: AsyncSession, outlet_id: UUID) -> bool:
    exists = await session.scalar(text("SELECT to_regclass('public.onboarding_progress') IS NOT NULL"))
    if not exists:
        return True
    row = (
        await session.execute(
            text("SELECT status FROM onboarding_progress WHERE outlet_id = :oid"),
            {"oid": outlet_id},
        )
    ).mappings().first()
    if row is None:
        return True
    return str(row["status"]) == "ACTIVE"


_WEEKDAY_LABELS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _validate_day_shifts(day_label: str, shifts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reject empty or duplicate (case-insensitive) shift names on one day (R9.1.1 M-02)."""
    seen_names: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for s in shifts:
        name = str(s.get("name") or "").strip()[:48]
        if not name:
            raise AppError(422, "INVALID_SHIFT_NAME", f"Shift name is required for {day_label}.")
        key = name.casefold()
        if key in seen_names:
            raise AppError(
                422,
                "DUPLICATE_SHIFT_NAME",
                f"Duplicate shift name '{name}' on {day_label}. "
                "Each shift on the same day must have a unique name.",
            )
        seen_names.add(key)
        cleaned.append({**s, "name": name})
    return cleaned


async def _flag_schedule_conflicts(
    session: AsyncSession, outlet_id: UUID, dates: list[date]
) -> None:
    """Flag active bookings that no longer fit an open service (R9.1.1 H-01). Never cancels."""
    if not dates:
        return
    await session.execute(
        text(
            """
            UPDATE bookings b
            SET needs_staff_review = true,
                review_reason = COALESCE(NULLIF(b.review_reason, ''), 'SCHEDULE_CHANGE_CONFLICT'),
                version = b.version + 1,
                updated_at = now()
            WHERE b.outlet_id = :oid
              AND b.service_date = ANY(:dates)
              AND b.status IN ('CONFIRMED', 'HELD', 'CHECKED_IN')
              AND NOT EXISTS (
                  SELECT 1 FROM services s
                  WHERE s.outlet_id = b.outlet_id
                    AND s.service_date = b.service_date
                    AND s.is_closed = false
                    AND s.opens_at_utc <= b.scheduled_start_utc
                    AND s.closes_at_utc >= b.scheduled_end_utc
              )
            """
        ),
        {"oid": outlet_id, "dates": dates},
    )


async def _apply_hours(session: AsyncSession, outlet_id: UUID, data: dict[str, Any], tz_name: str) -> None:
    tz = ZoneInfo(tz_name)
    today = datetime.now(tz).date()
    weekly = data.get("weekly_schedule")

    if isinstance(weekly, list) and weekly:
        by_weekday: dict[int, dict[str, Any]] = {}
        for entry in weekly:
            if not isinstance(entry, dict) or "weekday" not in entry:
                continue
            wd = int(entry["weekday"])
            if wd < 0 or wd > 6:
                raise AppError(422, "INVALID_WEEKDAY", "weekday must be between 0 and 6.")
            cfg = dict(entry)
            if not cfg.get("is_closed"):
                cfg["shifts"] = _validate_day_shifts(_WEEKDAY_LABELS[wd], list(cfg.get("shifts") or []))
            by_weekday[wd] = cfg
        reconciled: list[date] = []
        for offset in range(0, 14):
            service_date = today + timedelta(days=offset)
            day_cfg = by_weekday.get(service_date.weekday())
            if day_cfg is None:
                continue
            # services has no inbound FKs: replace the full date atomically so no stale rows survive.
            await session.execute(
                text("DELETE FROM services WHERE outlet_id = :oid AND service_date = :d"),
                {"oid": outlet_id, "d": service_date},
            )
            reconciled.append(service_date)
            if day_cfg.get("is_closed") or not day_cfg.get("shifts"):
                opens = datetime.combine(service_date, time(12, 0), tzinfo=tz)
                closes = datetime.combine(service_date, time(23, 0), tzinfo=tz)
                await session.execute(
                    text(
                        """
                        INSERT INTO services (
                            id, outlet_id, service_date, name, open_time, close_time,
                            opens_at_utc, closes_at_utc, is_closed
                        ) VALUES (
                            :id, :oid, :d, 'Closed', :ot, :ct, :opens, :closes, true
                        )
                        ON CONFLICT (outlet_id, service_date, name) DO UPDATE SET is_closed = true
                        """
                    ),
                    {
                        "id": uuid4(),
                        "oid": outlet_id,
                        "d": service_date,
                        "ot": time(12, 0),
                        "ct": time(23, 0),
                        "opens": opens.astimezone(UTC),
                        "closes": closes.astimezone(UTC),
                    },
                )
                continue
            for sh in day_cfg.get("shifts") or []:
                sname = str(sh["name"])
                ot_str = str(sh.get("open_time") or sh.get("opens") or "12:00")
                ct_str = str(sh.get("close_time") or sh.get("closes") or "23:00")
                ot = time.fromisoformat(ot_str)
                ct = time.fromisoformat(ct_str)
                opens = datetime.combine(service_date, ot, tzinfo=tz)
                closes = datetime.combine(service_date, ct, tzinfo=tz)
                if closes <= opens:
                    closes = closes + timedelta(days=1)
                await session.execute(
                    text(
                        """
                        INSERT INTO services (
                            id, outlet_id, service_date, name, open_time, close_time,
                            opens_at_utc, closes_at_utc, is_closed
                        ) VALUES (
                            :id, :oid, :d, :name, :ot, :ct, :opens, :closes, false
                        )
                        ON CONFLICT (outlet_id, service_date, name) DO UPDATE
                        SET open_time = EXCLUDED.open_time,
                            close_time = EXCLUDED.close_time,
                            opens_at_utc = EXCLUDED.opens_at_utc,
                            closes_at_utc = EXCLUDED.closes_at_utc,
                            is_closed = false
                        """
                    ),
                    {
                        "id": uuid4(),
                        "oid": outlet_id,
                        "d": service_date,
                        "name": sname,
                        "ot": ot,
                        "ct": ct,
                        "opens": opens.astimezone(UTC),
                        "closes": closes.astimezone(UTC),
                    },
                )
        await _flag_schedule_conflicts(session, outlet_id, reconciled)
        return

    days = data.get("operating_days") or [0, 1, 2, 3, 4, 5, 6]
    lunch = data.get("lunch") or {"opens": "12:00", "closes": "15:00"}
    dinner = data.get("dinner") or {"opens": "18:00", "closes": "23:00"}
    legacy_dates: list[date] = []
    for offset in range(0, 14):
        service_date = today + timedelta(days=offset)
        await session.execute(
            text("DELETE FROM services WHERE outlet_id = :oid AND service_date = :d"),
            {"oid": outlet_id, "d": service_date},
        )
        legacy_dates.append(service_date)
        if service_date.weekday() not in set(int(d) for d in days):
            continue
        for name, window in (("Lunch", lunch), ("Dinner", dinner)):
            opens = datetime.combine(service_date, time.fromisoformat(window["opens"]), tzinfo=tz)
            closes = datetime.combine(service_date, time.fromisoformat(window["closes"]), tzinfo=tz)
            await session.execute(
                text(
                    """
                    INSERT INTO services (
                        id, outlet_id, service_date, name, open_time, close_time,
                        opens_at_utc, closes_at_utc, is_closed
                    ) VALUES (
                        :id, :oid, :d, :name, :ot, :ct, :opens, :closes, false
                    )
                    ON CONFLICT (outlet_id, service_date, name) DO NOTHING
                    """
                ),
                {
                    "id": uuid4(),
                    "oid": outlet_id,
                    "d": service_date,
                    "name": name,
                    "ot": time.fromisoformat(window["opens"]),
                    "ct": time.fromisoformat(window["closes"]),
                    "opens": opens.astimezone(UTC),
                    "closes": closes.astimezone(UTC),
                },
            )
    await _flag_schedule_conflicts(session, outlet_id, legacy_dates)


async def _apply_floor(
    session: AsyncSession, outlet_id: UUID, actor: Actor, data: dict[str, Any]
) -> None:
    existing = await session.scalar(
        text(
            """
            SELECT COUNT(*) FROM tables t
            JOIN floor_versions f ON f.outlet_id = t.outlet_id AND f.id = t.floor_version_id
            WHERE t.outlet_id = :oid AND f.status = 'PUBLISHED' AND t.active = true
            """
        ),
        {"oid": outlet_id},
    )
    if int(existing or 0) > 0:
        return
    sections = data.get("sections") or [{"code": "MAIN", "name": "Main Dining", "min_coverage": 1}]
    tables = data.get("tables") or [
        {"label": f"T{i}", "seats": 4, "section": "MAIN", "x": 40 + ((i - 1) % 4) * 120, "y": 50 + ((i - 1) // 4) * 110}
        for i in range(1, 9)
    ]
    floor_id = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO floor_versions (
                id, outlet_id, version_number, status, created_by, published_at, layout_metadata
            ) VALUES (
                :id, :oid, 1, 'PUBLISHED', :by, now(), '{}'::jsonb
            )
            """
        ),
        {"id": floor_id, "oid": outlet_id, "by": actor.user_id},
    )
    section_ids: dict[str, UUID] = {}
    for idx, sec in enumerate(sections):
        sid = uuid4()
        code = str(sec.get("code") or f"S{idx + 1}").upper()
        section_ids[code] = sid
        await session.execute(
            text(
                """
                INSERT INTO sections (id, outlet_id, floor_version_id, code, name, min_coverage, sort_order)
                VALUES (:id, :oid, :fid, :code, :name, :minc, :ord)
                """
            ),
            {
                "id": sid,
                "oid": outlet_id,
                "fid": floor_id,
                "code": code,
                "name": str(sec.get("name") or code),
                "minc": int(sec.get("min_coverage") or 1),
                "ord": idx,
            },
        )
    for tbl in tables:
        physical_id = uuid4()
        label = str(tbl["label"])
        section_code = str(tbl.get("section") or "MAIN").upper()
        if section_code not in section_ids:
            raise AppError(422, "UNKNOWN_SECTION", f"Table {label} references unknown section {section_code}.")
        await session.execute(
            text("INSERT INTO physical_tables (outlet_id, id, label) VALUES (:oid, :id, :label)"),
            {"oid": outlet_id, "id": physical_id, "label": label},
        )
        await session.execute(
            text(
                """
                INSERT INTO tables (
                    id, outlet_id, floor_version_id, physical_table_id, section_id, label, seats,
                    x, y, width, height, verified_features, optional_attributes, active
                ) VALUES (
                    :id, :oid, :fid, :pid, :sid, :label, :seats,
                    :x, :y, 96, 72, CAST(:feat AS jsonb), '[]'::jsonb, true
                )
                """
            ),
            {
                "id": uuid4(),
                "oid": outlet_id,
                "fid": floor_id,
                "pid": physical_id,
                "sid": section_ids[section_code],
                "label": label,
                "seats": int(tbl.get("seats") or 4),
                "x": int(tbl.get("x") or 40),
                "y": int(tbl.get("y") or 50),
                "feat": json.dumps(list(tbl.get("verified_features") or [])),
            },
        )


async def _apply_policy(session: AsyncSession, outlet_id: UUID, data: dict[str, Any]) -> None:
    current = (
        await session.execute(
            text("SELECT COALESCE(MAX(version), 0) FROM policies WHERE outlet_id = :oid"),
            {"oid": outlet_id},
        )
    ).scalar()
    version = int(current or 0) + 1
    await session.execute(
        text(
            """
            INSERT INTO policies (
                id, outlet_id, version, effective_from, dining_minutes, reset_minutes,
                late_grace_minutes, max_online_party_size
            ) VALUES (
                :id, :oid, :ver, :d, :dining, :reset, :grace, :maxp
            )
            """
        ),
        {
            "id": uuid4(),
            "oid": outlet_id,
            "ver": version,
            "d": date.today(),
            "dining": int(data.get("dining_minutes") or 75),
            "reset": int(data.get("reset_minutes") or 10),
            "grace": int(data.get("late_grace_minutes") or 10),
            "maxp": int(data.get("max_party_size") or 8),
        },
    )
