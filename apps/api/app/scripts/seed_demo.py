from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_engine, set_system_bypass
from app.core.config import get_settings
from app.scripts.seed_blr03 import BLR03_ID, seed_blr03_outlet

IST = ZoneInfo("Asia/Kolkata")
SERVICE_DATE = date(2027, 1, 9)
DEMO_CLOCK_IST = datetime(2027, 1, 9, 19, 30, 0, tzinfo=IST)
DEMO_CLOCK_UTC = DEMO_CLOCK_IST.astimezone(UTC)

# Deterministic UUIDs so repeated seeds and cross-outlet tests are reproducible
ORG_ID = UUID("10000000-0000-0000-0000-000000000001")

BLR01_ID = UUID("20000000-0000-0000-0000-000000000001")
BLR02_ID = UUID("20000000-0000-0000-0000-000000000002")

BLR01_POLICY_ID = UUID("21000000-0000-0000-0000-000000000001")
BLR02_POLICY_ID = UUID("21000000-0000-0000-0000-000000000002")

BLR01_FLOOR_ID = UUID("22000000-0000-0000-0000-000000000001")
BLR02_FLOOR_ID = UUID("22000000-0000-0000-0000-000000000002")

BLR01_TABLES = {
    "T1": UUID("23000000-0000-0000-0000-000000000101"),
    "T2": UUID("23000000-0000-0000-0000-000000000102"),
    "T3": UUID("23000000-0000-0000-0000-000000000103"),
    "T4": UUID("23000000-0000-0000-0000-000000000104"),
}
BLR02_TABLES = {
    "T1": UUID("23000000-0000-0000-0000-000000000201"),
    "T2": UUID("23000000-0000-0000-0000-000000000202"),
    "T3": UUID("23000000-0000-0000-0000-000000000203"),
    "T4": UUID("23000000-0000-0000-0000-000000000204"),
}

BLR01_SECTIONS = {
    "MAIN": UUID("24000000-0000-0000-0000-000000000101"),
    "ROOFTOP": UUID("24000000-0000-0000-0000-000000000102"),
}
BLR02_SECTIONS = {
    "MAIN": UUID("24000000-0000-0000-0000-000000000201"),
    "ROOFTOP": UUID("24000000-0000-0000-0000-000000000202"),
}

BLR01_BOOKING_T2_ID = UUID("25000000-0000-0000-0000-000000000102")
BLR01_ALLOC_T2_ID = UUID("26000000-0000-0000-0000-000000000102")
BLR01_BOOKING_T4_ID = UUID("25000000-0000-0000-0000-000000000104")
BLR01_ALLOC_T4_ID = UUID("26000000-0000-0000-0000-000000000104")
BLR01_SESSION_T3_ID = UUID("27000000-0000-0000-0000-000000000103")
BLR01_ALLOC_T3_ID = UUID("26000000-0000-0000-0000-000000000103")

BLR02_BOOKING_T2_ID = UUID("25000000-0000-0000-0000-000000000202")
BLR02_ALLOC_T2_ID = UUID("26000000-0000-0000-0000-000000000202")


def _ist(hour: int, minute: int, d: date = SERVICE_DATE) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, 0, tzinfo=IST).astimezone(UTC)


async def seed_outlet(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    slug: str,
    code: str,
    name: str,
    policy_id: UUID,
    floor_id: UUID,
    sections: dict[str, UUID],
    tables: dict[str, UUID],
    staff_prefix: str,
    reset_operational: bool = False,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO outlets (id, organization_id, slug, code, name, timezone, currency, support_contact)
            VALUES (:id, :org, :slug, :code, :name, 'Asia/Kolkata', 'INR', :support)
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": outlet_id,
            "org": ORG_ID,
            "slug": slug,
            "code": code,
            "name": name,
            "support": f"+91 80 4000 000{code[-1]} (Synthetic Desk)",
        },
    )

    if reset_operational:
        # Clean operational rows for this outlet only
        for tbl in [
            "shadow_observations",
            "pilot_periods",
            "reservation_import_rows",
            "reservation_imports",
            "service_reconciliations",
            "alert_states",
            "reassignment_recommendations",
            "queue_priority_overrides",
            "service_tasks",
            "external_commitments",
            "aggregator_configs",
            "model_evaluations",
            "provider_webhooks",
            "whatsapp_messages",
            "whatsapp_threads",
            "channel_usage_caps",
            "channel_consents",
            "checks",
            "imports",
            "workload_snapshots",
            "roster",
            "recommendations",
            "predictions",
            "offers",
            "queue_entries",
            "outbox",
            "events",
            "commands",
            "guest_grants",
            "table_sessions",
            "visits",
            "claims",
            "closures",
            "bookings",
            "contacts",
        ]:
            exists = await session.scalar(text(f"SELECT to_regclass('public.{tbl}') IS NOT NULL"))
            if exists:
                await session.execute(text(f"DELETE FROM {tbl} WHERE outlet_id = :oid"), {"oid": outlet_id})
        # Demo reset restores the published floor; leftover drafts otherwise keep shifted tables.
        if await session.scalar(text("SELECT to_regclass('public.floor_versions') IS NOT NULL")):
            await session.execute(
                text(
                    """
                    DELETE FROM combination_members
                    WHERE outlet_id = :oid
                      AND combination_id IN (
                        SELECT id FROM combinations
                        WHERE outlet_id = :oid
                          AND floor_version_id IN (
                            SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'
                          )
                      )
                    """
                ),
                {"oid": outlet_id},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM combinations
                    WHERE outlet_id = :oid
                      AND floor_version_id IN (
                        SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'
                      )
                    """
                ),
                {"oid": outlet_id},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM tables
                    WHERE outlet_id = :oid
                      AND floor_version_id IN (
                        SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'
                      )
                    """
                ),
                {"oid": outlet_id},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM sections
                    WHERE outlet_id = :oid
                      AND floor_version_id IN (
                        SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'
                      )
                    """
                ),
                {"oid": outlet_id},
            )
            await session.execute(
                text("DELETE FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'"),
                {"oid": outlet_id},
            )
        await session.execute(
            text(
                """
                UPDATE outlet_state
                SET revision = 0, demo_clock_utc = :clock, sales_paused = false, updated_at = :clock
                WHERE outlet_id = :oid
                """
            ),
            {"oid": outlet_id, "clock": DEMO_CLOCK_UTC},
        )
        if await session.scalar(
            text(
                """
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'outlets' AND column_name = 'pilot_mode'
                )
                """
            )
        ):
            await session.execute(
                text("UPDATE outlets SET pilot_mode = 'DEMO', is_synthetic = true WHERE id = :oid"),
                {"oid": outlet_id},
            )

    await session.execute(
        text(
            """
            INSERT INTO outlet_state (outlet_id, revision, demo_clock_utc, sales_paused, updated_at)
            VALUES (:oid, 0, :clock, false, :clock)
            ON CONFLICT (outlet_id) DO NOTHING
            """
        ),
        {"oid": outlet_id, "clock": DEMO_CLOCK_UTC},
    )

    # Seed default WhatsApp usage cap for 2027-01 if table exists
    has_caps = await session.scalar(text("SELECT to_regclass('public.channel_usage_caps') IS NOT NULL"))
    if has_caps:
        cap_id = UUID(f"29500000-0000-0000-{code[-1]}000-000000000001")
        await session.execute(
            text(
                """
                INSERT INTO channel_usage_caps (id, outlet_id, channel, period_month, limit_count, used_count, updated_at)
                VALUES (:id, :oid, 'whatsapp', '2027-01', 500, 0, :clock)
                ON CONFLICT (outlet_id, channel, period_month) DO NOTHING
                """
            ),
            {"id": cap_id, "oid": outlet_id, "clock": DEMO_CLOCK_UTC},
        )

    # Seed M5 aggregator configs if table exists
    has_agg = await session.scalar(text("SELECT to_regclass('public.aggregator_configs') IS NOT NULL"))
    if has_agg:
        import hashlib
        settings = get_settings()
        secrets_map = {
            "swiggy_dineout": settings.AGGREGATOR_WEBHOOK_SECRET_SWIGGY,
            "zomato": settings.AGGREGATOR_WEBHOOK_SECRET_ZOMATO,
            "district": settings.AGGREGATOR_WEBHOOK_SECRET_DISTRICT,
        }
        for idx, (src, sec) in enumerate(secrets_map.items(), start=1):
            aid = UUID(f"29600000-0000-0000-{code[-1]}000-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO aggregator_configs (id, outlet_id, source, enabled, auto_confirm_when_available, webhook_secret_hash, updated_at)
                    VALUES (:id, :oid, :src, true, true, :sh, :clock)
                    ON CONFLICT (outlet_id, source) DO NOTHING
                    """
                ),
                {
                    "id": aid,
                    "oid": outlet_id,
                    "src": src,
                    "sh": hashlib.sha256(sec.encode("utf-8")).hexdigest(),
                    "clock": DEMO_CLOCK_UTC,
                },
            )

    # Seed staff roles
    roles = [
        ("owner", f"{staff_prefix}-owner", f"{code} Owner", None),
        ("manager", f"{staff_prefix}-manager", f"{code} Manager", None),
        ("host", f"{staff_prefix}-host", f"{code} Host", None),
        ("server", f"{staff_prefix}-server", f"{code} Server (Main)", "MAIN"),
        ("cleaner", f"{staff_prefix}-cleaner", f"{code} Cleaner", None),
        ("captain", f"{staff_prefix}-captain", f"{code} Captain", "MAIN"),
    ]
    for idx, (role, uid, dname, sec_scope) in enumerate(roles, start=1):
        mid = UUID(f"28000000-0000-0000-{code[-1]}000-{idx:012d}")
        await session.execute(
            text(
                """
                INSERT INTO memberships (id, outlet_id, user_id, display_name, role, section_scope, active)
                VALUES (:id, :oid, :uid, :dname, :role, :scope, true)
                ON CONFLICT (outlet_id, id) DO UPDATE SET active = true, revoked_at = NULL
                """
            ),
            {"id": mid, "oid": outlet_id, "uid": uid, "dname": dname, "role": role, "scope": sec_scope},
        )

    # Policy
    await session.execute(
        text(
            """
            INSERT INTO policies (id, outlet_id, version, effective_from)
            VALUES (:id, :oid, 1, '2026-12-01')
            ON CONFLICT (outlet_id, id) DO NOTHING
            """
        ),
        {"id": policy_id, "oid": outlet_id},
    )

    # Services: seed 2027-01-08 through 2027-01-12 so date changes work in demo & tests
    for day_offset in range(-1, 4):
        sdate = SERVICE_DATE + timedelta(days=day_offset)
        sid = UUID(f"29000000-0000-0000-{code[-1]}000-{(day_offset + 10):012d}")
        await session.execute(
            text(
                """
                INSERT INTO services (
                    id, outlet_id, service_date, name, open_time, close_time,
                    is_closed, opens_at_utc, closes_at_utc
                ) VALUES (
                    :id, :oid, :sdate, 'Dinner', :ot, :ct, false, :open_utc, :close_utc
                )
                ON CONFLICT (outlet_id, service_date, name) DO NOTHING
                """
            ),
            {
                "id": sid,
                "oid": outlet_id,
                "sdate": sdate,
                "ot": time(18, 0),
                "ct": time(23, 0),
                "open_utc": _ist(18, 0, sdate),
                "close_utc": _ist(23, 0, sdate),
            },
        )

    # Floor version (published)
    await session.execute(
        text(
            """
            INSERT INTO floor_versions (id, outlet_id, version_number, status, created_by, published_at)
            VALUES (:fid, :oid, 1, 'PUBLISHED', 'system:seed', :clock)
            ON CONFLICT (outlet_id, id) DO NOTHING
            """
        ),
        {"fid": floor_id, "oid": outlet_id, "clock": DEMO_CLOCK_UTC},
    )

    # Sections
    for scode, sname, min_cov, order in [
        ("MAIN", "Main Dining", 1, 1),
        ("ROOFTOP", "Rooftop", 1, 2),
    ]:
        await session.execute(
            text(
                """
                INSERT INTO sections (id, outlet_id, floor_version_id, code, name, min_coverage, sort_order)
                VALUES (:id, :oid, :fid, :code, :name, :min_cov, :ord)
                ON CONFLICT (outlet_id, id) DO NOTHING
                """
            ),
            {
                "id": sections[scode],
                "oid": outlet_id,
                "fid": floor_id,
                "code": scode,
                "name": sname,
                "min_cov": min_cov,
                "ord": order,
            },
        )

    # Tables: T1 (2 seats, window), T2 (4 seats, verified step_free, indoor),
    #         T3 (4 seats, indoor), T4 (6 seats, rooftop)
    table_defs = [
        ("T1", "MAIN", 2, 40, 40, 90, 70, [], ["window"]),
        ("T2", "MAIN", 4, 170, 40, 110, 80, ["step_free"], ["indoor"]),
        ("T3", "MAIN", 4, 40, 150, 110, 80, [], ["indoor"]),
        ("T4", "ROOFTOP", 6, 330, 80, 130, 90, [], ["rooftop"]),
    ]
    for idx, (label, scode, seats, x, y, w, h, vfeat, opt) in enumerate(table_defs, start=1):
        tid = tables[label]
        row_id = UUID(f"23100000-0000-0000-{code[-1]}000-{idx:012d}")
        await session.execute(
            text(
                """
                INSERT INTO physical_tables (outlet_id, id, label)
                VALUES (:oid, :pid, :label)
                ON CONFLICT (outlet_id, id) DO NOTHING
                """
            ),
            {"oid": outlet_id, "pid": tid, "label": label},
        )
        await session.execute(
            text(
                """
                INSERT INTO tables (
                    id, outlet_id, floor_version_id, physical_table_id, section_id,
                    label, seats, x, y, width, height, verified_features, optional_attributes, active
                ) VALUES (
                    :id, :oid, :fid, :pid, :sid,
                    :label, :seats, :x, :y, :w, :h, CAST(:vf AS jsonb), CAST(:oa AS jsonb), true
                )
                ON CONFLICT (outlet_id, id) DO NOTHING
                """
            ),
            {
                "id": row_id,
                "oid": outlet_id,
                "fid": floor_id,
                "pid": tid,
                "sid": sections[scode],
                "label": label,
                "seats": seats,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "vf": json.dumps(vfeat),
                "oa": json.dumps(opt),
            },
        )


async def seed_demo_data(
    session: AsyncSession,
    *,
    reset: bool = False,
    target_outlet_id: UUID | None = None,
) -> None:
    policy_snapshot = json.dumps(
        {
            "version": 1,
            "dining_minutes": 75,
            "reset_minutes": 10,
            "hold_ttl_seconds": 180,
            "late_grace_minutes": 10,
            "early_checkin_minutes": 15,
        }
    )

    async with session.begin():
        await set_system_bypass(session)
        await session.execute(
            text(
                """
                INSERT INTO organizations (id, name)
                VALUES (:id, 'TablePilot Bengaluru Demo Group')
                ON CONFLICT (id) DO NOTHING
                """
            ),
            {"id": ORG_ID},
        )

        reset_01 = reset and (target_outlet_id is None or target_outlet_id == BLR01_ID)
        reset_02 = reset and (target_outlet_id is None or target_outlet_id == BLR02_ID)
        reset_03 = reset and (target_outlet_id is None or target_outlet_id == BLR03_ID)

        if target_outlet_id is None or target_outlet_id == BLR01_ID:
            await seed_outlet(
                session,
                outlet_id=BLR01_ID,
                slug="blr-01",
                code="BLR-01",
                name="Banyan Courtyard (Indiranagar)",
                policy_id=BLR01_POLICY_ID,
                floor_id=BLR01_FLOOR_ID,
                sections=BLR01_SECTIONS,
                tables=BLR01_TABLES,
                staff_prefix="blr01",
                reset_operational=reset_01,
            )

        if target_outlet_id is None or target_outlet_id == BLR02_ID:
            await seed_outlet(
                session,
                outlet_id=BLR02_ID,
                slug="blr-02",
                code="BLR-02",
                name="Kaveri Veranda (Koramangala)",
                policy_id=BLR02_POLICY_ID,
                floor_id=BLR02_FLOOR_ID,
                sections=BLR02_SECTIONS,
                tables=BLR02_TABLES,
                staff_prefix="blr02",
                reset_operational=reset_02,
            )

        if target_outlet_id is None or target_outlet_id == BLR03_ID:
            await seed_blr03_outlet(session, reset=reset_03)

        # BLR-01 Reference Service commitments (idempotent)
        # T2: Confirmed step-free party of 4 at 20:00 IST ([20:00, 21:25))
        exists_t2 = await session.scalar(
            text("SELECT 1 FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": BLR01_ID, "bid": BLR01_BOOKING_T2_ID},
        )
        if not exists_t2:
            c2 = UUID("25100000-0000-0000-0000-000000000102")
            await session.execute(
                text(
                    """
                    INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                    VALUES (:id, :oid, 'Ananya Rao', 'phone', '+91 90000 10002')
                    ON CONFLICT (outlet_id, id) DO NOTHING
                    """
                ),
                {"id": c2, "oid": BLR01_ID},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO bookings (
                        id, outlet_id, reference_code, source, party_size, service_date,
                        scheduled_start_utc, scheduled_end_utc, status, active_allocation_id,
                        required_features, optional_preferences, relaxed_preferences,
                        service_notes, policy_snapshot, contact_id, guest_display_name, version
                    ) VALUES (
                        :id, :oid, 'BLR01-STEP4', 'WEB', 4, :sdate,
                        :s, :e, 'CONFIRMED', :aid,
                        '["step_free"]'::jsonb, '[]'::jsonb, '[]'::jsonb,
                        'Step-free access verified. Severe peanut allergy.',
                        CAST(:pol AS jsonb), :cid, 'Ananya Rao', 1
                    )
                    """
                ),
                {
                    "id": BLR01_BOOKING_T2_ID,
                    "oid": BLR01_ID,
                    "sdate": SERVICE_DATE,
                    "s": _ist(20, 0),
                    "e": _ist(21, 25),
                    "aid": BLR01_ALLOC_T2_ID,
                    "pol": policy_snapshot,
                    "cid": c2,
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO claims (
                        outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                    ) VALUES (
                        :oid, :aid, :tid, 'BOOKING', :bid, tstzrange(:s, :e, '[)'), true
                    )
                    ON CONFLICT (outlet_id, allocation_id, table_id) DO NOTHING
                    """
                ),
                {
                    "oid": BLR01_ID,
                    "aid": BLR01_ALLOC_T2_ID,
                    "tid": BLR01_TABLES["T2"],
                    "bid": BLR01_BOOKING_T2_ID,
                    "s": _ist(20, 0),
                    "e": _ist(21, 25),
                },
            )

        # T4: Confirmed party of 6 at 19:45 IST ([19:45, 21:10))
        exists_t4 = await session.scalar(
            text("SELECT 1 FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": BLR01_ID, "bid": BLR01_BOOKING_T4_ID},
        )
        if not exists_t4:
            c4 = UUID("25100000-0000-0000-0000-000000000104")
            await session.execute(
                text(
                    """
                    INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                    VALUES (:id, :oid, 'Vikram Nair', 'phone', '+91 90000 10004')
                    ON CONFLICT (outlet_id, id) DO NOTHING
                    """
                ),
                {"id": c4, "oid": BLR01_ID},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO bookings (
                        id, outlet_id, reference_code, source, party_size, service_date,
                        scheduled_start_utc, scheduled_end_utc, status, active_allocation_id,
                        required_features, optional_preferences, relaxed_preferences,
                        service_notes, policy_snapshot, contact_id, guest_display_name, version
                    ) VALUES (
                        :id, :oid, 'BLR01-ROOF6', 'PHONE', 6, :sdate,
                        :s, :e, 'CONFIRMED', :aid,
                        '[]'::jsonb, '["rooftop"]'::jsonb, '[]'::jsonb,
                        'Birthday dinner.',
                        CAST(:pol AS jsonb), :cid, 'Vikram Nair', 1
                    )
                    """
                ),
                {
                    "id": BLR01_BOOKING_T4_ID,
                    "oid": BLR01_ID,
                    "sdate": SERVICE_DATE,
                    "s": _ist(19, 45),
                    "e": _ist(21, 10),
                    "aid": BLR01_ALLOC_T4_ID,
                    "pol": policy_snapshot,
                    "cid": c4,
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO claims (
                        outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                    ) VALUES (
                        :oid, :aid, :tid, 'BOOKING', :bid, tstzrange(:s, :e, '[)'), true
                    )
                    ON CONFLICT (outlet_id, allocation_id, table_id) DO NOTHING
                    """
                ),
                {
                    "oid": BLR01_ID,
                    "aid": BLR01_ALLOC_T4_ID,
                    "tid": BLR01_TABLES["T4"],
                    "bid": BLR01_BOOKING_T4_ID,
                    "s": _ist(19, 45),
                    "e": _ist(21, 10),
                },
            )

        # T3: Occupied dessert session (expected ready 19:50, range 19:45–19:55 IST)
        exists_t3 = await session.scalar(
            text("SELECT 1 FROM table_sessions WHERE outlet_id = :oid AND id = :sid"),
            {"oid": BLR01_ID, "sid": BLR01_SESSION_T3_ID},
        )
        if not exists_t3:
            has_visits = await session.scalar(text("SELECT to_regclass('public.visits') IS NOT NULL"))
            visit_id: UUID | None = None
            if has_visits:
                visit_id = UUID("27100000-0000-0000-0000-000000000103")
                await session.execute(
                    text(
                        """
                        INSERT INTO visits (
                            id, outlet_id, visit_ref, source, party_size, service_date,
                            section_code, arrived_at, seated_at, status
                        ) VALUES (
                            :vid, :oid, 'BLR01-V-T3', 'WALK_IN', 4, :sdate,
                            'MAIN', :arr, :seated, 'SEATED'
                        )
                        ON CONFLICT (outlet_id, id) DO NOTHING
                        """
                    ),
                    {
                        "vid": visit_id,
                        "oid": BLR01_ID,
                        "sdate": SERVICE_DATE,
                        "arr": _ist(18, 25),
                        "seated": _ist(18, 25),
                    },
                )
            await session.execute(
                text(
                    """
                    INSERT INTO table_sessions (
                        id, outlet_id, table_id, visit_id, party_size, section_code,
                        meal_stage, seated_at, stage_updated_at,
                        expected_ready_low_utc, expected_ready_utc, expected_ready_high_utc,
                        service_notes, version
                    ) VALUES (
                        :sid, :oid, :tid, :vid, 4, 'MAIN',
                        'DESSERT', :seated, :seated,
                        :low, :exp, :high,
                        'Shellfish allergy (demo note)', 1
                    )
                    """
                ),
                {
                    "sid": BLR01_SESSION_T3_ID,
                    "oid": BLR01_ID,
                    "tid": BLR01_TABLES["T3"],
                    "vid": visit_id,
                    "seated": _ist(18, 25),
                    "low": _ist(19, 45),
                    "exp": _ist(19, 50),
                    "high": _ist(19, 55),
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
                    ON CONFLICT (outlet_id, allocation_id, table_id) DO NOTHING
                    """
                ),
                {
                    "oid": BLR01_ID,
                    "aid": BLR01_ALLOC_T3_ID,
                    "tid": BLR01_TABLES["T3"],
                    "sid": BLR01_SESSION_T3_ID,
                    "s": _ist(18, 25),
                    "e": _ist(19, 50),
                },
            )

        # BLR-02 isolated booking with identical table label T2
        exists_b2 = await session.scalar(
            text("SELECT 1 FROM bookings WHERE outlet_id = :oid AND id = :bid"),
            {"oid": BLR02_ID, "bid": BLR02_BOOKING_T2_ID},
        )
        if not exists_b2:
            cb2 = UUID("25100000-0000-0000-0000-000000000202")
            await session.execute(
                text(
                    """
                    INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                    VALUES (:id, :oid, 'Kiran Menon', 'phone', '+91 90000 20002')
                    ON CONFLICT (outlet_id, id) DO NOTHING
                    """
                ),
                {"id": cb2, "oid": BLR02_ID},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO bookings (
                        id, outlet_id, reference_code, source, party_size, service_date,
                        scheduled_start_utc, scheduled_end_utc, status, active_allocation_id,
                        required_features, optional_preferences, relaxed_preferences,
                        service_notes, policy_snapshot, contact_id, guest_display_name, version
                    ) VALUES (
                        :id, :oid, 'BLR02-ISO4', 'WEB', 4, :sdate,
                        :s, :e, 'CONFIRMED', :aid,
                        '[]'::jsonb, '["indoor"]'::jsonb, '[]'::jsonb,
                        'BLR-02 private note',
                        CAST(:pol AS jsonb), :cid, 'Kiran Menon', 1
                    )
                    """
                ),
                {
                    "id": BLR02_BOOKING_T2_ID,
                    "oid": BLR02_ID,
                    "sdate": SERVICE_DATE,
                    "s": _ist(20, 0),
                    "e": _ist(21, 25),
                    "aid": BLR02_ALLOC_T2_ID,
                    "pol": policy_snapshot,
                    "cid": cb2,
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO claims (
                        outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                    ) VALUES (
                        :oid, :aid, :tid, 'BOOKING', :bid, tstzrange(:s, :e, '[)'), true
                    )
                    ON CONFLICT (outlet_id, allocation_id, table_id) DO NOTHING
                    """
                ),
                {
                    "oid": BLR02_ID,
                    "aid": BLR02_ALLOC_T2_ID,
                    "tid": BLR02_TABLES["T2"],
                    "bid": BLR02_BOOKING_T2_ID,
                    "s": _ist(20, 0),
                    "e": _ist(21, 25),
                },
            )

        if await session.scalar(text("SELECT to_regclass('public.staff_credentials') IS NOT NULL")):
            from app.services.staff_auth_service import seed_demo_credentials

            for oid in (BLR01_ID, BLR02_ID, BLR03_ID):
                await seed_demo_credentials(session, oid)


async def main() -> None:
    settings = get_settings()
    if settings.is_production:
        print("ERROR: seed_demo refuses to run when APP_ENV=production.", file=sys.stderr)
        sys.exit(1)

    engine = get_engine()
    async with AsyncSession(engine) as session:
        await seed_demo_data(session, reset=False)
    await engine.dispose()
    print("Seeded BLR-01, BLR-02, and BLR-03 demo fixtures idempotently (2027-01-09 19:30 IST).")


if __name__ == "__main__":
    asyncio.run(main())
