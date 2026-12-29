from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings

IST = ZoneInfo("Asia/Kolkata")
SERVICE_DATE = date(2027, 1, 9)
DEMO_CLOCK_UTC = datetime(2027, 1, 9, 19, 30, 0, tzinfo=IST).astimezone(UTC)

ORG_ID = UUID("10000000-0000-0000-0000-000000000001")
BLR03_ID = UUID("20000000-0000-0000-0000-000000000003")
BLR03_POLICY_ID = UUID("21000000-0000-0000-0000-000000000003")
BLR03_FLOOR_ID = UUID("22000000-0000-0000-0000-000000000003")

BLR03_SECTION_DEFS: list[tuple[str, str, int, int]] = [
    ("MAIN", "Main Dining", 2, 1),
    ("ROOFTOP", "Rooftop", 2, 2),
    ("GARDEN", "Outdoor Garden", 1, 3),
    ("PRIVATE", "Private Dining", 1, 4),
]

BLR03_SECTIONS: dict[str, UUID] = {
    code: UUID(f"34000000-0000-0000-0003-{idx:012d}")
    for idx, (code, _, _, _) in enumerate(BLR03_SECTION_DEFS, start=1)
}

# (label, section_code, seats, x, y, width, height, verified_features, optional_attributes)
# Exact totals: MAIN 14/52, ROOFTOP 10/40, GARDEN 10/34, PRIVATE 6/24 => 40 tables / 150 seats.
BLR03_TABLE_DEFS: list[tuple[str, str, int, int, int, int, int, list[str], list[str]]] = [
    # Main Dining (14 tables, 52 seats) — top-left zone x:40..560, y:60..360
    ("M1", "MAIN", 2, 40, 65, 86, 66, ["step_free"], ["window"]),
    ("M2", "MAIN", 2, 142, 65, 86, 66, ["step_free"], ["window"]),
    ("M3", "MAIN", 2, 244, 65, 86, 66, [], ["window"]),
    ("M4", "MAIN", 2, 346, 65, 86, 66, [], ["indoor"]),
    ("M5", "MAIN", 2, 448, 65, 86, 66, [], ["indoor"]),
    ("M6", "MAIN", 4, 40, 152, 96, 74, ["step_free"], ["indoor"]),
    ("M7", "MAIN", 4, 152, 152, 96, 74, ["step_free"], ["indoor"]),
    ("M8", "MAIN", 4, 264, 152, 96, 74, [], ["indoor"]),
    ("M9", "MAIN", 4, 376, 152, 96, 74, [], ["indoor"]),
    ("M10", "MAIN", 4, 488, 152, 96, 74, [], ["indoor"]),
    ("M11", "MAIN", 4, 40, 248, 96, 74, [], ["indoor"]),
    ("M12", "MAIN", 6, 152, 248, 134, 78, ["step_free"], ["booth"]),
    ("M13", "MAIN", 6, 302, 248, 134, 78, [], ["booth"]),
    ("M14", "MAIN", 6, 452, 248, 134, 78, [], ["booth"]),
    # Rooftop (10 tables, 40 seats) — top-right zone x:650..1150, y:60..360
    ("R1", "ROOFTOP", 2, 650, 65, 86, 66, [], ["rooftop"]),
    ("R2", "ROOFTOP", 2, 752, 65, 86, 66, [], ["rooftop"]),
    ("R3", "ROOFTOP", 2, 854, 65, 86, 66, [], ["rooftop"]),
    ("R4", "ROOFTOP", 4, 650, 152, 96, 74, [], ["rooftop"]),
    ("R5", "ROOFTOP", 4, 762, 152, 96, 74, [], ["rooftop"]),
    ("R6", "ROOFTOP", 4, 874, 152, 96, 74, [], ["rooftop"]),
    ("R7", "ROOFTOP", 4, 986, 152, 96, 74, [], ["rooftop"]),
    ("R8", "ROOFTOP", 4, 650, 248, 96, 74, [], ["rooftop"]),
    ("R9", "ROOFTOP", 6, 762, 248, 134, 78, [], ["rooftop"]),
    ("R10", "ROOFTOP", 8, 912, 248, 170, 78, [], ["rooftop", "large_group"]),
    # Outdoor Garden (10 tables, 34 seats) — bottom-left zone x:40..560, y:420..710
    ("G1", "GARDEN", 2, 40, 425, 86, 66, ["step_free"], ["outdoor"]),
    ("G2", "GARDEN", 2, 142, 425, 86, 66, [], ["outdoor"]),
    ("G3", "GARDEN", 2, 244, 425, 86, 66, [], ["outdoor"]),
    ("G4", "GARDEN", 2, 346, 425, 86, 66, [], ["outdoor"]),
    ("G5", "GARDEN", 4, 40, 512, 96, 74, ["step_free"], ["outdoor"]),
    ("G6", "GARDEN", 4, 152, 512, 96, 74, [], ["outdoor"]),
    ("G7", "GARDEN", 4, 264, 512, 96, 74, [], ["outdoor"]),
    ("G8", "GARDEN", 4, 376, 512, 96, 74, [], ["outdoor"]),
    ("G9", "GARDEN", 4, 488, 512, 96, 74, [], ["outdoor"]),
    ("G10", "GARDEN", 6, 40, 608, 134, 78, [], ["outdoor"]),
    # Private Dining (6 tables, 24 seats) — bottom-right zone x:650..1150, y:420..710
    ("P1", "PRIVATE", 2, 650, 425, 86, 66, [], ["private"]),
    ("P2", "PRIVATE", 2, 752, 425, 86, 66, [], ["private"]),
    ("P3", "PRIVATE", 4, 650, 512, 96, 74, ["step_free"], ["private"]),
    ("P4", "PRIVATE", 4, 762, 512, 96, 74, [], ["private"]),
    ("P5", "PRIVATE", 4, 874, 512, 96, 74, [], ["private"]),
    ("P6", "PRIVATE", 8, 650, 608, 170, 78, ["step_free"], ["private", "large_group"]),
]

BLR03_TABLES: dict[str, UUID] = {
    td[0]: UUID(f"33000000-0000-0000-0003-{idx:012d}")
    for idx, td in enumerate(BLR03_TABLE_DEFS, start=1)
}

BLR03_COMBO_DEFS: list[tuple[str, list[str], int, list[str], list[str]]] = [
    ("M6+M7", ["M6", "M7"], 6, ["step_free"], ["indoor"]),
    ("M8+M9", ["M8", "M9"], 6, [], ["indoor"]),
    ("R4+R5", ["R4", "R5"], 6, [], ["rooftop"]),
    ("G5+G6", ["G5", "G6"], 6, [], ["outdoor"]),
    ("P3+P4", ["P3", "P4"], 8, [], ["private"]),
]

OPERATIONAL_TABLES_TO_CLEAR = [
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
]


def _ist(hour: int, minute: int, d: date = SERVICE_DATE) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, 0, tzinfo=IST).astimezone(UTC)


async def seed_blr03_outlet(session: AsyncSession, *, reset: bool = False) -> None:
    """Seed BLR-03 — The Garden Social (40 tables, 150 seats, 4 sections) idempotently."""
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

    await session.execute(
        text(
            """
            INSERT INTO outlets (id, organization_id, slug, code, name, timezone, currency, support_contact)
            VALUES (:id, :org, 'blr-03', 'BLR-03', 'The Garden Social', 'Asia/Kolkata', 'INR', :support)
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": BLR03_ID,
            "org": ORG_ID,
            "support": "+91 80 4000 0003 (Synthetic Desk)",
        },
    )

    if reset:
        for tbl in OPERATIONAL_TABLES_TO_CLEAR:
            exists = await session.scalar(text(f"SELECT to_regclass('public.{tbl}') IS NOT NULL"))
            if exists:
                await session.execute(text(f"DELETE FROM {tbl} WHERE outlet_id = :oid"), {"oid": BLR03_ID})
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
                {"oid": BLR03_ID},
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
                {"oid": BLR03_ID},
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
                {"oid": BLR03_ID},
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
                {"oid": BLR03_ID},
            )
            await session.execute(
                text("DELETE FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'"),
                {"oid": BLR03_ID},
            )
            # Restore the seeded 40-table published layout after editor publish/stress tests.
            await session.execute(
                text("DELETE FROM combination_members WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            await session.execute(
                text("DELETE FROM combinations WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            await session.execute(
                text("DELETE FROM tables WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            await session.execute(
                text("DELETE FROM sections WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            await session.execute(
                text("DELETE FROM floor_versions WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            await session.execute(
                text("DELETE FROM physical_tables WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
        await session.execute(
            text(
                """
                UPDATE policies
                SET points_per_server = 6,
                    workload_points = '{"arriving": 3, "newly_seated": 3, "ordering": 2, "dining": 1, "finishing": 1, "resetting": 1}'::jsonb,
                    dining_minutes = 75,
                    reset_minutes = 10
                WHERE outlet_id = :oid
                """
            ),
            {"oid": BLR03_ID},
        )
        await session.execute(
            text(
                """
                UPDATE outlet_state
                SET revision = 0, demo_clock_utc = :clock, sales_paused = false, updated_at = :clock
                WHERE outlet_id = :oid
                """
            ),
            {"oid": BLR03_ID, "clock": DEMO_CLOCK_UTC},
        )

    await session.execute(
        text(
            """
            INSERT INTO outlet_state (outlet_id, revision, demo_clock_utc, sales_paused, updated_at)
            VALUES (:oid, 0, :clock, false, :clock)
            ON CONFLICT (outlet_id) DO NOTHING
            """
        ),
        {"oid": BLR03_ID, "clock": DEMO_CLOCK_UTC},
    )

    # Channel caps & aggregator configs
    if await session.scalar(text("SELECT to_regclass('public.channel_usage_caps') IS NOT NULL")):
        await session.execute(
            text(
                """
                INSERT INTO channel_usage_caps (id, outlet_id, channel, period_month, limit_count, used_count, updated_at)
                VALUES (:id, :oid, 'whatsapp', '2027-01', 1000, 0, :clock)
                ON CONFLICT (outlet_id, channel, period_month) DO NOTHING
                """
            ),
            {"id": UUID("39500000-0000-0000-0003-000000000001"), "oid": BLR03_ID, "clock": DEMO_CLOCK_UTC},
        )

    if await session.scalar(text("SELECT to_regclass('public.aggregator_configs') IS NOT NULL")):
        settings = get_settings()
        secrets_map = {
            "swiggy_dineout": settings.AGGREGATOR_WEBHOOK_SECRET_SWIGGY,
            "zomato": settings.AGGREGATOR_WEBHOOK_SECRET_ZOMATO,
            "district": settings.AGGREGATOR_WEBHOOK_SECRET_DISTRICT,
        }
        for idx, (src, sec) in enumerate(secrets_map.items(), start=1):
            await session.execute(
                text(
                    """
                    INSERT INTO aggregator_configs (id, outlet_id, source, enabled, auto_confirm_when_available, webhook_secret_hash, updated_at)
                    VALUES (:id, :oid, :src, true, true, :sh, :clock)
                    ON CONFLICT (outlet_id, source) DO NOTHING
                    """
                ),
                {
                    "id": UUID(f"39600000-0000-0000-0003-{idx:012d}"),
                    "oid": BLR03_ID,
                    "src": src,
                    "sh": hashlib.sha256(sec.encode("utf-8")).hexdigest(),
                    "clock": DEMO_CLOCK_UTC,
                },
            )

    # Staff memberships (preserve indices 1..7 so repeated seeds never collide with existing UUIDs)
    staff_members = [
        ("owner", "blr03-owner", "Priya Sundaram", None),
        ("manager", "blr03-manager", "Karthik Hegde", None),
        ("host", "blr03-host", "Neha Kulkarni", None),
        ("server", "blr03-server", "Arjun Verma (Main)", "MAIN"),
        ("server", "blr03-server-rooftop", "Divya Menon (Rooftop)", "ROOFTOP"),
        ("server", "blr03-server-garden", "Rahul Shetty (Garden)", "GARDEN"),
        ("server", "blr03-server-private", "Sneha Joshi (Private)", "PRIVATE"),
        # R6 additions (1 manager, 2 hosts, 8 servers, 2 cleaners total)
        ("host", "blr03-host-2", "Meera Nair", None),
        ("server", "blr03-server-2", "Deepak Nair (Main)", "MAIN"),
        ("server", "blr03-server-rooftop-2", "Tanvi Rao (Rooftop)", "ROOFTOP"),
        ("server", "blr03-server-garden-2", "Ankit Verma (Garden)", "GARDEN"),
        ("server", "blr03-server-private-2", "Kiran Rao (Private)", "PRIVATE"),
        ("cleaner", "blr03-cleaner-1", "Suresh Babu (Cleaning)", None),
        ("cleaner", "blr03-cleaner-2", "Lakshmi Devi (Cleaning)", None),
        ("captain", "blr03-captain", "Ananya Captain (Main)", "MAIN"),
    ]
    for idx, (role, uid, dname, scope) in enumerate(staff_members, start=1):
        await session.execute(
            text(
                """
                INSERT INTO memberships (id, outlet_id, user_id, display_name, role, section_scope, active)
                VALUES (:id, :oid, :uid, :dname, :role, :scope, true)
                ON CONFLICT (outlet_id, id) DO UPDATE SET active = true, revoked_at = NULL, section_scope = EXCLUDED.section_scope
                """
            ),
            {
                "id": UUID(f"38000000-0000-0000-0003-{idx:012d}"),
                "oid": BLR03_ID,
                "uid": uid,
                "dname": dname,
                "role": role,
                "scope": scope,
            },
        )

    # Roster for Saturday 2027-01-09 Dinner if table exists
    if await session.scalar(text("SELECT to_regclass('public.roster') IS NOT NULL")):
        # Preserve existing roster UUIDs (1..6) and append new R6 staff (7..10)
        roster_rows = [
            ("blr03-server", "Arjun Verma", "MAIN", "server", True),
            ("blr03-server-2", "Deepak Nair", "MAIN", "server", True),
            ("blr03-server-rooftop", "Divya Menon", "ROOFTOP", "server", True),
            ("blr03-server-rooftop-2", "Tanvi Rao", "ROOFTOP", "server", False),
            ("blr03-server-garden", "Rahul Shetty", "GARDEN", "server", True),
            ("blr03-server-private", "Sneha Joshi", "PRIVATE", "server", False),
            ("blr03-server-garden-2", "Ankit Verma", "GARDEN", "server", True),
            ("blr03-server-private-2", "Kiran Rao", "PRIVATE", "server", True),
            ("blr03-cleaner-1", "Suresh Babu", "MAIN", "cleaner", False),
            ("blr03-cleaner-2", "Lakshmi Devi", "ROOFTOP", "cleaner", False),
        ]
        for idx, (uid, name, sec, role, donor) in enumerate(roster_rows, start=1):
            await session.execute(
                text(
                    """
                    INSERT INTO roster (
                        id, outlet_id, service_date, shift_name,
                        staff_user_id, staff_name, section_code, role, eligible_donor, active
                    ) VALUES (
                        :id, :oid, :sdate, 'Dinner',
                        :uid, :name, :sec, :role, :donor, true
                    )
                    ON CONFLICT (outlet_id, service_date, shift_name, staff_user_id) DO NOTHING
                    """
                ),
                {
                    "id": UUID(f"38500000-0000-0000-0003-{idx:012d}"),
                    "oid": BLR03_ID,
                    "sdate": SERVICE_DATE,
                    "uid": uid,
                    "name": name,
                    "sec": sec,
                    "role": role,
                    "donor": donor,
                },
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
        {"id": BLR03_POLICY_ID, "oid": BLR03_ID},
    )

    # Services (Dinner 18:00-23:00 IST for 2027-01-08 through 2027-01-12)
    for day_offset in range(-1, 4):
        sdate = SERVICE_DATE + timedelta(days=day_offset)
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
                "id": UUID(f"39000000-0000-0000-0003-{(day_offset + 10):012d}"),
                "oid": BLR03_ID,
                "sdate": sdate,
                "ot": time(18, 0),
                "ct": time(23, 0),
                "open_utc": _ist(18, 0, sdate),
                "close_utc": _ist(23, 0, sdate),
            },
        )

    # Floor version (PUBLISHED)
    await session.execute(
        text(
            """
            INSERT INTO floor_versions (id, outlet_id, version_number, status, created_by, published_at)
            VALUES (:fid, :oid, 1, 'PUBLISHED', 'system:seed', :clock)
            ON CONFLICT (outlet_id, id) DO NOTHING
            """
        ),
        {"fid": BLR03_FLOOR_ID, "oid": BLR03_ID, "clock": DEMO_CLOCK_UTC},
    )

    # Sections
    for scode, sname, min_cov, order in BLR03_SECTION_DEFS:
        await session.execute(
            text(
                """
                INSERT INTO sections (id, outlet_id, floor_version_id, code, name, min_coverage, sort_order)
                VALUES (:id, :oid, :fid, :code, :name, :mc, :ord)
                ON CONFLICT (outlet_id, id) DO NOTHING
                """
            ),
            {
                "id": BLR03_SECTIONS[scode],
                "oid": BLR03_ID,
                "fid": BLR03_FLOOR_ID,
                "code": scode,
                "name": sname,
                "mc": min_cov,
                "ord": order,
            },
        )

    # Physical tables & floor layout rows
    for idx, (label, scode, seats, x, y, w, h, vfeat, opt) in enumerate(BLR03_TABLE_DEFS, start=1):
        pid = BLR03_TABLES[label]
        await session.execute(
            text(
                """
                INSERT INTO physical_tables (outlet_id, id, label)
                VALUES (:oid, :pid, :label)
                ON CONFLICT (outlet_id, id) DO NOTHING
                """
            ),
            {"oid": BLR03_ID, "pid": pid, "label": label},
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
                "id": UUID(f"33100000-0000-0000-0003-{idx:012d}"),
                "oid": BLR03_ID,
                "fid": BLR03_FLOOR_ID,
                "pid": pid,
                "sid": BLR03_SECTIONS[scode],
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

    # Approved table combinations
    for idx, (clabel, members, eff_seats, vfeat, opt) in enumerate(BLR03_COMBO_DEFS, start=1):
        cid = UUID(f"33200000-0000-0000-0003-{idx:012d}")
        await session.execute(
            text(
                """
                INSERT INTO combinations (
                    id, outlet_id, floor_version_id, label, effective_seats,
                    verified_features, optional_attributes, approved
                ) VALUES (
                    :id, :oid, :fid, :label, :seats, CAST(:vf AS jsonb), CAST(:oa AS jsonb), true
                )
                ON CONFLICT (outlet_id, id) DO NOTHING
                """
            ),
            {
                "id": cid,
                "oid": BLR03_ID,
                "fid": BLR03_FLOOR_ID,
                "label": clabel,
                "seats": eff_seats,
                "vf": json.dumps(vfeat),
                "oa": json.dumps(opt),
            },
        )
        for m_label in members:
            await session.execute(
                text(
                    """
                    INSERT INTO combination_members (outlet_id, combination_id, physical_table_id)
                    VALUES (:oid, :cid, :pid)
                    ON CONFLICT (outlet_id, combination_id, physical_table_id) DO NOTHING
                    """
                ),
                {"oid": BLR03_ID, "cid": cid, "pid": BLR03_TABLES[m_label]},
            )

    # Ensure initial R6 service tasks exist on both fresh and upgraded DBs
    await _seed_initial_service_tasks(session)

    # Check whether operational scenario already seeded (skip if exists for idempotency)
    has_scenario = await session.scalar(
        text("SELECT 1 FROM table_sessions WHERE outlet_id = :oid LIMIT 1"),
        {"oid": BLR03_ID},
    )
    if has_scenario:
        return

    # Deterministic Saturday evening scenario (2027-01-09 19:30 IST):
    # 12 occupied + 2 overrunning + 3 cleaning sessions (disjoint tables)
    # (label, section, party_size, stage, seated_hm, exp_low_hm, exp_hm, exp_high_hm, overrun, departed_hm, notes)
    sessions_spec: list[
        tuple[
            str,
            str,
            int,
            str,
            tuple[int, int],
            tuple[int, int],
            tuple[int, int],
            tuple[int, int],
            bool,
            tuple[int, int] | None,
            str | None,
        ]
    ] = [
        # 12 Occupied
        ("M1", "MAIN", 2, "DINING", (18, 45), (19, 55), (20, 0), (20, 10), False, None, None),
        ("M4", "MAIN", 2, "PAYMENT", (18, 25), (19, 35), (19, 40), (19, 50), False, None, None),
        ("M8", "MAIN", 4, "ORDERING", (19, 10), (20, 20), (20, 25), (20, 35), False, None, "Severe tree-nut allergy"),
        ("M14", "MAIN", 6, "DINING", (18, 50), (20, 0), (20, 5), (20, 15), False, None, None),
        ("R1", "ROOFTOP", 2, "DESSERT", (18, 30), (19, 40), (19, 45), (19, 55), False, None, None),
        ("R4", "ROOFTOP", 4, "NEWLY_SEATED", (19, 22), (20, 32), (20, 37), (20, 47), False, None, "Birthday candle with dessert"),
        ("R8", "ROOFTOP", 4, "FINISHING", (18, 20), (19, 32), (19, 38), (19, 48), False, None, None),
        ("G2", "GARDEN", 2, "DINING", (18, 55), (20, 5), (20, 10), (20, 20), False, None, None),
        ("G6", "GARDEN", 4, "ORDERING", (19, 12), (20, 22), (20, 27), (20, 37), False, None, None),
        ("G9", "GARDEN", 4, "DESSERT", (18, 35), (19, 45), (19, 50), (20, 0), False, None, None),
        ("P1", "PRIVATE", 2, "PAYMENT", (18, 28), (19, 38), (19, 42), (19, 52), False, None, None),
        ("P4", "PRIVATE", 4, "DINING", (18, 48), (19, 58), (20, 3), (20, 13), False, None, None),
        # 2 Overrunning
        ("M10", "MAIN", 4, "PAYMENT", (17, 55), (19, 10), (19, 15), (19, 20), True, None, "Requested split bill"),
        ("R6", "ROOFTOP", 4, "FINISHING", (18, 0), (19, 15), (19, 20), (19, 25), True, None, None),
        # 3 Cleaning (departed, awaiting reset)
        ("M3", "MAIN", 2, "CLEANING", (18, 10), (19, 25), (19, 30), (19, 35), False, (19, 23), None),
        ("R2", "ROOFTOP", 2, "CLEANING", (18, 12), (19, 25), (19, 30), (19, 35), False, (19, 23), None),
        ("G7", "GARDEN", 4, "CLEANING", (18, 10), (19, 25), (19, 30), (19, 35), False, (19, 23), None),
    ]
    has_visits = bool(await session.scalar(text("SELECT to_regclass('public.visits') IS NOT NULL")))
    for idx, (tlabel, scode, psize, stage, s_hm, low_hm, exp_hm, high_hm, overrun, dep_hm, notes) in enumerate(sessions_spec, start=1):
        sid = UUID(f"37000000-0000-0000-0003-{idx:012d}")
        aid = UUID(f"36000000-0000-0000-0003-{idx:012d}")
        vid: UUID | None = None
        if has_visits:
            vid = UUID(f"37100000-0000-0000-0003-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO visits (
                        id, outlet_id, visit_ref, source, party_size, service_date,
                        section_code, arrived_at, seated_at, status
                    ) VALUES (
                        :vid, :oid, :vref, 'WALK_IN', :psize, :sdate,
                        :sec, :arr, :seated, 'SEATED'
                    )
                    """
                ),
                {
                    "vid": vid,
                    "oid": BLR03_ID,
                    "vref": f"BLR03-V-{tlabel}",
                    "psize": psize,
                    "sdate": SERVICE_DATE,
                    "sec": scode,
                    "arr": _ist(*s_hm),
                    "seated": _ist(*s_hm),
                },
            )
        await session.execute(
            text(
                """
                INSERT INTO table_sessions (
                    id, outlet_id, table_id, visit_id, party_size, section_code,
                    meal_stage, seated_at, stage_updated_at, departed_at,
                    expected_ready_low_utc, expected_ready_utc, expected_ready_high_utc,
                    overrun_flagged, service_notes, version
                ) VALUES (
                    :sid, :oid, :tid, :vid, :psize, :sec,
                    :stage, :seated, :seated, :departed,
                    :low, :exp, :high,
                    :overrun, :notes, 1
                )
                """
            ),
            {
                "sid": sid,
                "oid": BLR03_ID,
                "tid": BLR03_TABLES[tlabel],
                "vid": vid,
                "psize": psize,
                "sec": scode,
                "stage": stage,
                "seated": _ist(*s_hm),
                "departed": _ist(*dep_hm) if dep_hm else None,
                "low": _ist(*low_hm),
                "exp": _ist(*exp_hm),
                "high": _ist(*high_hm),
                "overrun": overrun,
                "notes": notes,
            },
        )
        claim_end = max(_ist(*exp_hm), _ist(19, 35))
        if overrun:
            claim_end = _ist(19, 40)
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
                "oid": BLR03_ID,
                "aid": aid,
                "tid": BLR03_TABLES[tlabel],
                "sid": sid,
                "s": _ist(*s_hm),
                "e": claim_end,
            },
        )

    # 1 Checked-in + 2 Late + 7 Protected Upcoming Bookings (all disjoint tables)
    bookings_spec: list[
        tuple[str, str, str, str, int, tuple[int, int], str, list[str], list[str], str | None, bool]
    ] = [
        # (ref, guest, table, source, party_size, start_hm, status, req, prefs, notes, checked_in)
        ("BLR03-CHK4", "Aarav Malhotra", "R7", "WEB", 4, (19, 30), "CHECKED_IN", [], ["rooftop"], "Anniversary toast", True),
        ("BLR03-LATE1", "Nikhil Kapoor", "M11", "PHONE", 4, (19, 15), "CONFIRMED", [], ["indoor"], "Running 10 min behind", False),
        ("BLR03-LATE2", "Shruti Iyer", "G8", "ZOMATO", 4, (19, 15), "CONFIRMED", [], ["outdoor"], None, False),
        ("BLR03-SF4", "Anjali Menon", "M6", "WEB", 4, (19, 40), "CONFIRMED", ["step_free"], ["indoor"], "Wheelchair space required", False),
        ("BLR03-ZOM6", "Devika Rao", "R9", "ZOMATO", 6, (19, 45), "CONFIRMED", [], ["rooftop"], "Celebrating promotion", False),
        ("BLR03-SWG6", "Pranav Kulkarni", "G10", "SWIGGY_DINEOUT", 6, (19, 50), "CONFIRMED", [], ["outdoor"], "High chair requested", False),
        ("BLR03-VIP8", "Vikramaditya Jain", "P6", "WHATSAPP", 8, (20, 0), "CONFIRMED", ["step_free"], ["private"], "Nut-free menu please", False),
        ("BLR03-DST6", "Ishita Sharma", "M12", "DISTRICT", 6, (20, 0), "CONFIRMED", [], ["booth"], None, False),
        ("BLR03-ROOF8", "Karan Bhatia", "R10", "PHONE", 8, (20, 30), "CONFIRMED", [], ["rooftop"], "Group dinner", False),
        ("BLR03-BOOTH6", "Sonal Deshpande", "M13", "WEB", 6, (21, 0), "CONFIRMED", [], ["booth"], None, False),
    ]
    for idx, (ref, gname, tlabel, src, psize, s_hm, status, req, prefs, notes, checked_in) in enumerate(bookings_spec, start=1):
        cid = UUID(f"35100000-0000-0000-0003-{idx:012d}")
        bid = UUID(f"35000000-0000-0000-0003-{idx:012d}")
        aid = UUID(f"36100000-0000-0000-0003-{idx:012d}")
        start_dt = _ist(*s_hm)
        end_dt = start_dt + timedelta(minutes=85)
        await session.execute(
            text(
                """
                INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value)
                VALUES (:id, :oid, :name, 'phone', :phone)
                """
            ),
            {"id": cid, "oid": BLR03_ID, "name": gname, "phone": f"+91 98450 3{idx:04d}"},
        )
        await session.execute(
            text(
                """
                INSERT INTO bookings (
                    id, outlet_id, reference_code, source, party_size, service_date,
                    scheduled_start_utc, scheduled_end_utc, status, active_allocation_id,
                    required_features, optional_preferences, relaxed_preferences,
                    service_notes, policy_snapshot, contact_id, guest_display_name,
                    checked_in_at, version
                ) VALUES (
                    :id, :oid, :ref, :src, :psize, :sdate,
                    :s, :e, :status, :aid,
                    CAST(:req AS jsonb), CAST(:prefs AS jsonb), '[]'::jsonb,
                    :notes, CAST(:pol AS jsonb), :cid, :gname,
                    :chk, 1
                )
                """
            ),
            {
                "id": bid,
                "oid": BLR03_ID,
                "ref": ref,
                "src": src,
                "psize": psize,
                "sdate": SERVICE_DATE,
                "s": start_dt,
                "e": end_dt,
                "status": status,
                "aid": aid,
                "req": json.dumps(req),
                "prefs": json.dumps(prefs),
                "notes": notes,
                "pol": policy_snapshot,
                "cid": cid,
                "gname": gname,
                "chk": _ist(19, 26) if checked_in else None,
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
                """
            ),
            {
                "oid": BLR03_ID,
                "aid": aid,
                "tid": BLR03_TABLES[tlabel],
                "bid": bid,
                "s": start_dt,
                "e": end_dt,
            },
        )

    # Queue entries (3 WAITING + 1 OFFERED on G5)
    if await session.scalar(text("SELECT to_regclass('public.queue_entries') IS NOT NULL")):
        q_waiting = [
            (1, "Q03-MKR4", "Meera Krishnan", 4, (19, 6), [], ["indoor"], 15, 25, "Table turnover expected soon."),
            (2, "Q03-RDH2", "Rohan Deshmukh", 2, (19, 18), ["step_free"], ["window"], 0, 10, "Step-free table M2 is ready now."),
            (3, "Q03-SFG6", "Siddharth & Friends", 6, (19, 24), [], ["rooftop"], 20, 35, "Watching 6-seat and combined tables."),
        ]
        for idx, ref, gname, psize, j_hm, req, prefs, wl, wh, expl in q_waiting:
            qid = UUID(f"37500000-0000-0000-0003-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO queue_entries (
                        id, outlet_id, reference_code, guest_display_name,
                        party_size, service_date, joined_at,
                        required_features, optional_preferences,
                        state, wait_low_minutes, wait_high_minutes,
                        quoted_wait_low_minutes, quoted_wait_high_minutes, quoted_at,
                        estimate_status, explanation_text, reason_codes,
                        estimate_as_of_utc, version
                    ) VALUES (
                        :id, :oid, :ref, :gname,
                        :psize, :sdate, :jat,
                        CAST(:req AS jsonb), CAST(:prefs AS jsonb),
                        'WAITING', :wl, :wh,
                        :wl, :wh, :jat,
                        'ESTIMATED', :expl, '[]'::jsonb,
                        :as_of, 1
                    )
                    """
                ),
                {
                    "id": qid,
                    "oid": BLR03_ID,
                    "ref": ref,
                    "gname": gname,
                    "psize": psize,
                    "sdate": SERVICE_DATE,
                    "jat": _ist(*j_hm),
                    "req": json.dumps(req),
                    "prefs": json.dumps(prefs),
                    "wl": wl,
                    "wh": wh,
                    "expl": expl,
                    "as_of": DEMO_CLOCK_UTC,
                },
            )

        # Offered party on G5 (step-free garden 4-top), offer expiring 19:34 IST
        oq_id = UUID("37500000-0000-0000-0003-000000000004")
        offer_id = UUID("37600000-0000-0000-0003-000000000004")
        offer_alloc = UUID("36200000-0000-0000-0003-000000000004")
        await session.execute(
            text(
                """
                INSERT INTO queue_entries (
                    id, outlet_id, reference_code, guest_display_name,
                    party_size, service_date, joined_at,
                    required_features, optional_preferences,
                    state, active_offer_id, wait_low_minutes, wait_high_minutes,
                    quoted_wait_low_minutes, quoted_wait_high_minutes, quoted_at,
                    estimate_status, explanation_text, reason_codes,
                    estimate_as_of_utc, version
                ) VALUES (
                    :id, :oid, 'Q03-KVI4', 'Kavya Iyer',
                    4, :sdate, :jat,
                    '["step_free"]'::jsonb, '["outdoor"]'::jsonb,
                    'OFFERED', :offer_id, 0, 0,
                    0, 0, :jat,
                    'READY_OFFERED', 'Table G5 is ready — waiting for confirmation.', '[]'::jsonb,
                    :as_of, 2
                )
                """
            ),
            {
                "id": oq_id,
                "oid": BLR03_ID,
                "sdate": SERVICE_DATE,
                "jat": _ist(19, 2),
                "offer_id": offer_id,
                "as_of": DEMO_CLOCK_UTC,
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO offers (
                    id, outlet_id, queue_entry_id, allocation_id, table_ids,
                    status, issued_at, expires_at, issued_by
                ) VALUES (
                    :oid_row, :oid, :qid, :aid, CAST(:tids AS jsonb),
                    'ACTIVE', :issued, :exp, 'blr03-host'
                )
                """
            ),
            {
                "oid_row": offer_id,
                "oid": BLR03_ID,
                "qid": oq_id,
                "aid": offer_alloc,
                "tids": json.dumps([str(BLR03_TABLES["G5"])]),
                "issued": _ist(19, 29),
                "exp": _ist(19, 34),
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO claims (
                    outlet_id, allocation_id, table_id, owner_type, owner_id, window_utc, active
                ) VALUES (
                    :oid, :aid, :tid, 'OFFER', :offer_id, tstzrange(:s, :e, '[)'), true
                )
                """
            ),
            {
                "oid": BLR03_ID,
                "aid": offer_alloc,
                "tid": BLR03_TABLES["G5"],
                "offer_id": offer_id,
                "s": _ist(19, 29),
                "e": _ist(20, 54),
            },
        )

async def _seed_initial_service_tasks(session: AsyncSession) -> None:
    # Seed initial deduplicated R6 service tasks idempotently on both fresh and upgraded DBs
    if not await session.scalar(text("SELECT to_regclass('public.service_tasks') IS NOT NULL")):
        return
    initial_tasks = [
        ("M3", "MAIN", "TABLE_CLEANING", "Clean and reset M3", "Guests departed; wipe and reset for 2.", "HIGH", "blr03-cleaner-1", "Suresh Babu", "clean:BLR03:M3"),
        ("R2", "ROOFTOP", "TABLE_CLEANING", "Clean and reset R2", "Reset outdoor table before next turn.", "HIGH", "blr03-cleaner-2", "Lakshmi Devi", "clean:BLR03:R2"),
        ("G7", "GARDEN", "TABLE_CLEANING", "Clean and reset G7", "Prepare garden 4-top.", "NORMAL", "blr03-cleaner-1", "Suresh Babu", "clean:BLR03:G7"),
        ("M8", "MAIN", "SERVICE_ASSISTANCE", "Review allergy note on M8", "Guest supplied dietary information; review required.", "URGENT", "blr03-server", "Arjun Verma", "note:BLR03:M8"),
        ("R4", "ROOFTOP", "HIGH_CHAIR_REQUIRED", "High chair requested at R4", "Bring sanitized high chair to Rooftop R4.", "HIGH", "blr03-server-rooftop", "Divya Menon", "hc:BLR03:R4"),
    ]
    for idx, (tlabel, sec, ttype, title, notes, prio, auid, aname, dkey) in enumerate(initial_tasks, start=1):
        await session.execute(
            text(
                """
                INSERT INTO service_tasks (
                    id, outlet_id, section_code, table_id, task_type, title, notes,
                    priority, status, assigned_to_user_id, assigned_to_name,
                    created_by, dedup_key, due_at_utc
                ) VALUES (
                    :id, :oid, :sec, :tid, :ttype, :title, :notes,
                    :prio, 'OPEN', :auid, :aname,
                    'system:seed', :dkey, :due
                )
                ON CONFLICT DO NOTHING
                """
            ),
            {
                "id": UUID(f"39900000-0000-0000-0003-{idx:012d}"),
                "oid": BLR03_ID,
                "sec": sec,
                "tid": BLR03_TABLES[tlabel],
                "ttype": ttype,
                "title": title,
                "notes": notes,
                "prio": prio,
                "auid": auid,
                "aname": aname,
                "dkey": dkey,
                "due": _ist(19, 40),
            },
        )
