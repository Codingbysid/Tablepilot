"""R9 Existing Reservation CSV Import & Reconciliation Service.

Supports flexible column mapping, strict outlet-timezone parsing, dry-run preview with
preview_hash, and idempotent transactional commit inside execute_capacity_command.
Conflicting rows are NEVER silently confirmed and NEVER silently discarded: they land in
bookings with status='NEEDS_REVIEW' and active_allocation_id=NULL.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.core.errors import AppError
from app.core.security import generate_reference_code
from app.domain.planner import TimeInterval, evaluate_candidates
from app.services.booking_service import verify_staff_membership
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    execute_capacity_command,
    load_outlet_snapshot,
    record_event,
)

DEFAULT_COLUMNS = (
    "external_ref",
    "source",
    "guest_display_name",
    "contact_value",
    "date",
    "time",
    "party_size",
    "status",
    "section_preference",
    "required_features",
    "service_notes",
    "table_label",
)

ALLOWED_SOURCES = frozenset(
    {"WEB", "PHONE", "WHATSAPP", "SWIGGY_DINEOUT", "ZOMATO", "DISTRICT"}
)
TERMINAL_STATUSES = frozenset({"CANCELLED", "NO_SHOW", "COMPLETED"})


def _compute_preview_hash(csv_text: str, column_mapping: dict[str, str]) -> str:
    payload = json.dumps(
        {"csv": csv_text.strip(), "mapping": sorted(column_mapping.items())},
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _normalize_source(raw: str) -> str:
    s = raw.strip().upper().replace(" ", "_")
    if s in ALLOWED_SOURCES:
        return s
    if "SWIGGY" in s:
        return "SWIGGY_DINEOUT"
    if "ZOMATO" in s:
        return "ZOMATO"
    if "DISTRICT" in s:
        return "DISTRICT"
    if "WHATSAPP" in s or "WA" == s:
        return "WHATSAPP"
    if "WEB" in s or "ONLINE" in s:
        return "WEB"
    return "PHONE"


def _parse_csv_rows(
    csv_text: str,
    column_mapping: dict[str, str] | None = None,
) -> list[tuple[int, dict[str, str], dict[str, str]]]:
    mapping = {k.strip(): v.strip() for k, v in (column_mapping or {}).items() if v and v.strip()}
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        raise AppError(422, "INVALID_CSV", "CSV file must contain a header row.")
    rows: list[tuple[int, dict[str, str], dict[str, str]]] = []
    for idx, raw in enumerate(reader, start=1):
        clean_raw = {str(k).strip(): str(v).strip() for k, v in raw.items() if k is not None and v is not None}
        if not any(clean_raw.values()):
            continue
        mapped: dict[str, str] = {}
        for canonical in DEFAULT_COLUMNS:
            src_col = mapping.get(canonical, canonical)
            mapped[canonical] = clean_raw.get(src_col, "")
        rows.append((idx, mapped, clean_raw))
    if len(rows) > 500:
        raise AppError(422, "CSV_TOO_LARGE", "Maximum 500 rows per reservation import.")
    return rows


def _parse_start_utc(date_str: str, time_str: str, tz_name: str) -> datetime | None:
    d_s = date_str.strip()
    t_s = time_str.strip()
    if not d_s or not t_s:
        return None
    tz = ZoneInfo(tz_name)
    for d_fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        for t_fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p"):
            try:
                naive = datetime.strptime(f"{d_s} {t_s}", f"{d_fmt} {t_fmt}")
                return naive.replace(tzinfo=tz).astimezone(UTC)
            except ValueError:
                continue
    return None


def _parse_features(raw: str) -> list[str]:
    if not raw.strip():
        return []
    parts = [p.strip().lower().replace(" ", "_") for p in raw.replace(";", ",").split(",")]
    return sorted({p for p in parts if p})


async def _load_existing_external_refs(session: AsyncSession, outlet_id: UUID) -> set[tuple[str, str]]:
    existing: set[tuple[str, str]] = set()
    b_rows = (
        await session.execute(
            text(
                """
                SELECT external_provider, external_ref
                FROM bookings
                WHERE outlet_id = :oid AND external_ref IS NOT NULL
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    for r in b_rows:
        existing.add((str(r["external_provider"] or "").upper(), str(r["external_ref"])))

    ext_exists = await session.scalar(text("SELECT to_regclass('public.external_commitments') IS NOT NULL"))
    if ext_exists:
        e_rows = (
            await session.execute(
                text(
                    """
                SELECT source, external_booking_id
                FROM external_commitments
                WHERE outlet_id = :oid AND external_booking_id IS NOT NULL
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        for r in e_rows:
            existing.add((str(r["source"] or "").upper(), str(r["external_booking_id"])))
    return existing


async def preview_reservation_import(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    csv_text: str,
    column_mapping: dict[str, str] | None = None,
    source_filename: str | None = None,
    allow_historical_status: bool = True,
) -> dict[str, Any]:
    if actor.role not in {"manager", "owner"}:
        raise AppError(403, "ROLE_FORBIDDEN", "Only manager or owner can preview reservation imports.")
    mapping = column_mapping or {}
    parsed = _parse_csv_rows(csv_text, mapping)
    preview_hash = _compute_preview_hash(csv_text, mapping)

    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        row = (
            await session.execute(
                text(
                    """
                    SELECT o.timezone, s.demo_clock_utc
                    FROM outlets o JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")
        tz_name = str(row["timezone"])
        from app.core.clock import effective_now_utc

        now_utc = effective_now_utc(row["demo_clock_utc"])
        distinct_dates: set[date] = set()
        for _, m, _ in parsed:
            st = _parse_start_utc(m["date"], m["time"], tz_name)
            if st is not None:
                distinct_dates.add(st.astimezone(ZoneInfo(tz_name)).date())
        snapshot = await load_outlet_snapshot(
            session,
            outlet_id,
            now_utc=now_utc,
            service_dates=sorted(distinct_dates) if distinct_dates else None,
        )
        existing_refs = await _load_existing_external_refs(session, outlet_id)

        tbl_by_label = {t.label.upper(): t for t in snapshot.tables if t.active}
        seen_in_csv: set[tuple[str, str]] = set()
        # Simulate local claim intervals during preview so two conflicting CSV rows catch each other
        preview_rows: list[dict[str, Any]] = []
        planned_intervals: list[tuple[UUID, TimeInterval]] = []
        counts = {"PREVIEW_VALID": 0, "PREVIEW_CONFLICT": 0, "DUPLICATE": 0, "INVALID": 0}

        for row_num, m, raw in parsed:
            ext_ref = m["external_ref"].strip() or None
            source = _normalize_source(m["source"])
            guest_name = m["guest_display_name"].strip()
            status_in = (m["status"].strip().upper() or "CONFIRMED")
            req_feats = _parse_features(m["required_features"])
            table_hint = m["table_label"].strip().upper() or None

            if not guest_name:
                counts["INVALID"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "outcome": "INVALID",
                        "reason": "Missing guest_display_name.",
                        "raw_row": raw,
                    }
                )
                continue

            try:
                party_size = int(m["party_size"])
            except Exception:
                counts["INVALID"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "outcome": "INVALID",
                        "reason": f"Invalid party_size: {m['party_size']!r}.",
                        "raw_row": raw,
                    }
                )
                continue
            if party_size < 1 or party_size > 30:
                counts["INVALID"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "party_size": party_size,
                        "outcome": "INVALID",
                        "reason": "party_size must be between 1 and 30.",
                        "raw_row": raw,
                    }
                )
                continue

            start_utc = _parse_start_utc(m["date"], m["time"], tz_name)
            if start_utc is None:
                counts["INVALID"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "party_size": party_size,
                        "outcome": "INVALID",
                        "reason": f"Invalid date/time ({m['date']} {m['time']}) for timezone {tz_name}.",
                        "raw_row": raw,
                    }
                )
                continue

            # Duplicate check
            if ext_ref:
                ref_key = (source, ext_ref)
                if ref_key in existing_refs or ref_key in seen_in_csv:
                    counts["DUPLICATE"] += 1
                    preview_rows.append(
                        {
                            "row_number": row_num,
                            "external_ref": ext_ref,
                            "source": source,
                            "guest_display_name": guest_name,
                            "party_size": party_size,
                            "scheduled_start_utc": start_utc.isoformat(),
                            "outcome": "DUPLICATE",
                            "reason": "Matching (source, external_ref) already exists or repeats in CSV.",
                            "raw_row": raw,
                        }
                    )
                    continue
                seen_in_csv.add(ref_key)

            end_utc = start_utc + timedelta(
                minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes
            )
            is_terminal = allow_historical_status and status_in in TERMINAL_STATUSES
            if not is_terminal and end_utc <= now_utc:
                counts["INVALID"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "party_size": party_size,
                        "scheduled_start_utc": start_utc.isoformat(),
                        "outcome": "INVALID",
                        "reason": "Elapsed booking window.",
                        "raw_row": raw,
                    }
                )
                continue

            if is_terminal:
                counts["PREVIEW_VALID"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "party_size": party_size,
                        "scheduled_start_utc": start_utc.isoformat(),
                        "status": status_in,
                        "outcome": "PREVIEW_VALID",
                        "reason": f"Historical terminal status ({status_in}); no table claim required.",
                        "raw_row": raw,
                    }
                )
                continue

            unsupported = [f for f in req_feats if f not in snapshot.policy.verified_features]
            if unsupported:
                counts["PREVIEW_CONFLICT"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "party_size": party_size,
                        "scheduled_start_utc": start_utc.isoformat(),
                        "outcome": "PREVIEW_CONFLICT",
                        "reason": f"Unsupported required_features: {', '.join(unsupported)}. Will route to NEEDS_REVIEW.",
                        "raw_row": raw,
                    }
                )
                continue

            window = TimeInterval(start_utc, end_utc)
            plan = evaluate_candidates(
                snapshot,
                party_size=party_size,
                window=window,
                required_features=req_feats,
                optional_preferences=[m["section_preference"].strip().lower()] if m["section_preference"].strip() else [],
                immediate=False,
                check_service_hours=True,
            )
            chosen_ids: tuple[UUID, ...] | None = None
            chosen_labels: tuple[str, ...] = ()
            if table_hint:
                hint_tbl = tbl_by_label.get(table_hint)
                if hint_tbl is not None:
                    for c in plan.feasible:
                        if set(c.table_ids) == {hint_tbl.physical_table_id}:
                            if not any(tid in c.table_ids and iv.overlaps(window) for tid, iv in planned_intervals):
                                chosen_ids = tuple(c.table_ids)
                                chosen_labels = tuple(c.labels)
                                break
                if chosen_ids is None:
                    counts["PREVIEW_CONFLICT"] += 1
                    preview_rows.append(
                        {
                            "row_number": row_num,
                            "external_ref": ext_ref,
                            "source": source,
                            "guest_display_name": guest_name,
                            "party_size": party_size,
                            "scheduled_start_utc": start_utc.isoformat(),
                            "outcome": "PREVIEW_CONFLICT",
                            "reason": f"Requested table {table_hint} is unavailable/incompatible. Will route to NEEDS_REVIEW.",
                            "raw_row": raw,
                        }
                    )
                    continue
            else:
                for c in plan.feasible:
                    if not any(tid in c.table_ids and iv.overlaps(window) for tid, iv in planned_intervals):
                        chosen_ids = tuple(c.table_ids)
                        chosen_labels = tuple(c.labels)
                        break

            if chosen_ids is None:
                reasons = [r.reason_code for r in plan.rejections] if plan.rejections else []
                reason_text = (
                    f"Outside configured service hours / closed service ({', '.join(sorted(set(reasons)))}). Will route to NEEDS_REVIEW."
                    if "OUTSIDE_SERVICE_HOURS" in reasons
                    else "No compatible table available for this window. Will route to NEEDS_REVIEW."
                )
                counts["PREVIEW_CONFLICT"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "party_size": party_size,
                        "scheduled_start_utc": start_utc.isoformat(),
                        "outcome": "PREVIEW_CONFLICT",
                        "reason": reason_text,
                        "raw_row": raw,
                    }
                )
            else:
                for tid in chosen_ids:
                    planned_intervals.append((tid, window))
                counts["PREVIEW_VALID"] += 1
                preview_rows.append(
                    {
                        "row_number": row_num,
                        "external_ref": ext_ref,
                        "source": source,
                        "guest_display_name": guest_name,
                        "party_size": party_size,
                        "scheduled_start_utc": start_utc.isoformat(),
                        "suggested_tables": list(chosen_labels),
                        "outcome": "PREVIEW_VALID",
                        "reason": f"Compatible table(s) available: {' + '.join(chosen_labels)}.",
                        "raw_row": raw,
                    }
                )

    return {
        "preview_hash": preview_hash,
        "source_filename": source_filename,
        "timezone": tz_name,
        "total_rows": len(preview_rows),
        "counts": {
            "valid": counts["PREVIEW_VALID"],
            "conflict": counts["PREVIEW_CONFLICT"],
            "duplicate": counts["DUPLICATE"],
            "invalid": counts["INVALID"],
        },
        "rows": preview_rows,
    }


async def commit_reservation_import(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    csv_text: str,
    idempotency_key: str,
    column_mapping: dict[str, str] | None = None,
    source_filename: str | None = None,
    allow_historical_status: bool = True,
) -> CommandOutcome:
    if actor.role not in {"manager", "owner"}:
        raise AppError(403, "ROLE_FORBIDDEN", "Only manager or owner can commit reservation imports.")
    mapping = column_mapping or {}
    parsed = _parse_csv_rows(csv_text, mapping)

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        distinct_dates: set[date] = set()
        for _, m, _ in parsed:
            st = _parse_start_utc(m["date"], m["time"], ctx.timezone)
            if st is not None:
                distinct_dates.add(st.astimezone(ZoneInfo(ctx.timezone)).date())
        snapshot = await load_outlet_snapshot(
            session,
            outlet_id,
            now_utc=ctx.now_utc,
            service_dates=sorted(distinct_dates) if distinct_dates else None,
        )
        existing_refs = await _load_existing_external_refs(session, outlet_id)
        tbl_by_label = {t.label.upper(): t for t in snapshot.tables if t.active}

        import_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO reservation_imports (
                    id, outlet_id, idempotency_key, source_filename, column_mapping,
                    status, total_rows, created_by, created_at
                ) VALUES (
                    :id, :oid, :ikey, :fname, CAST(:cmap AS jsonb),
                    'COMMITTED', :tot, :by, :now
                )
                """
            ),
            {
                "id": import_id,
                "oid": outlet_id,
                "ikey": idempotency_key,
                "fname": (source_filename or "")[:200] or None,
                "cmap": json.dumps(mapping),
                "tot": len(parsed),
                "by": actor.user_id,
                "now": ctx.now_utc,
            },
        )

        seen_in_csv: set[tuple[str, str]] = set()
        planned_intervals: list[tuple[UUID, TimeInterval]] = []
        confirmed_c = 0
        needs_review_c = 0
        duplicate_c = 0
        invalid_c = 0
        results: list[dict[str, Any]] = []

        async def _log_row(
            row_num: int,
            outcome: str,
            reason: str,
            raw: dict[str, str],
            *,
            ext_ref: str | None = None,
            source: str | None = None,
            guest_name: str | None = None,
            party_size: int | None = None,
            start_utc: datetime | None = None,
            booking_id: UUID | None = None,
        ) -> None:
            await session.execute(
                text(
                    """
                    INSERT INTO reservation_import_rows (
                        id, outlet_id, import_id, row_number, external_ref, source,
                        guest_display_name, party_size, scheduled_start_utc,
                        outcome, booking_id, reason, raw_row
                    ) VALUES (
                        :id, :oid, :iid, :rn, :eref, :src,
                        :gname, :ps, :st, :out, :bid, :rsn, CAST(:raw AS jsonb)
                    )
                    """
                ),
                {
                    "id": uuid4(),
                    "oid": outlet_id,
                    "iid": import_id,
                    "rn": row_num,
                    "eref": ext_ref,
                    "src": source,
                    "gname": guest_name,
                    "ps": party_size,
                    "st": start_utc,
                    "out": outcome,
                    "bid": booking_id,
                    "rsn": reason[:400],
                    "raw": json.dumps(raw),
                },
            )
            results.append(
                {
                    "row_number": row_num,
                    "outcome": outcome,
                    "reason": reason,
                    "booking_id": str(booking_id) if booking_id else None,
                    "guest_display_name": guest_name,
                    "external_ref": ext_ref,
                }
            )

        for row_num, m, raw in parsed:
            ext_ref = m["external_ref"].strip() or None
            source = _normalize_source(m["source"])
            guest_name = m["guest_display_name"].strip()
            status_in = m["status"].strip().upper() or "CONFIRMED"
            req_feats = _parse_features(m["required_features"])
            table_hint = m["table_label"].strip().upper() or None
            contact_val = m["contact_value"].strip() or None
            notes = m["service_notes"].strip() or None

            if not guest_name:
                invalid_c += 1
                await _log_row(row_num, "INVALID", "Missing guest_display_name.", raw, ext_ref=ext_ref, source=source)
                continue
            try:
                party_size = int(m["party_size"])
            except Exception:
                invalid_c += 1
                await _log_row(row_num, "INVALID", f"Invalid party_size: {m['party_size']!r}.", raw, ext_ref=ext_ref, source=source, guest_name=guest_name)
                continue
            if party_size < 1 or party_size > 30:
                invalid_c += 1
                await _log_row(row_num, "INVALID", "party_size must be between 1 and 30.", raw, ext_ref=ext_ref, source=source, guest_name=guest_name, party_size=party_size)
                continue
            start_utc = _parse_start_utc(m["date"], m["time"], ctx.timezone)
            if start_utc is None:
                invalid_c += 1
                await _log_row(row_num, "INVALID", f"Invalid date/time for timezone {ctx.timezone}.", raw, ext_ref=ext_ref, source=source, guest_name=guest_name, party_size=party_size)
                continue

            if ext_ref:
                ref_key = (source, ext_ref)
                if ref_key in existing_refs or ref_key in seen_in_csv:
                    duplicate_c += 1
                    await _log_row(row_num, "DUPLICATE", "Already imported or repeated in CSV.", raw, ext_ref=ext_ref, source=source, guest_name=guest_name, party_size=party_size, start_utc=start_utc)
                    continue
                seen_in_csv.add(ref_key)
                existing_refs.add(ref_key)

            end_utc = start_utc + timedelta(
                minutes=snapshot.policy.dining_minutes + snapshot.policy.reset_minutes
            )
            is_terminal = allow_historical_status and status_in in TERMINAL_STATUSES
            if not is_terminal and end_utc <= ctx.now_utc:
                invalid_c += 1
                await _log_row(row_num, "INVALID", "Elapsed booking window.", raw, ext_ref=ext_ref, source=source, guest_name=guest_name, party_size=party_size, start_utc=start_utc)
                continue

            # Create contact if supplied
            contact_id: UUID | None = None
            if contact_val:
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
                        "oid": outlet_id,
                        "name": guest_name[:120],
                        "method": "email" if "@" in contact_val else "phone",
                        "val": contact_val[:120],
                    },
                )

            ref_code = generate_reference_code("IMP")
            booking_id = uuid4()
            svc_date = start_utc.astimezone(ZoneInfo(ctx.timezone)).date()
            pol_snap_json = json.dumps(
                {
                    "version": snapshot.policy.version,
                    "dining_minutes": snapshot.policy.dining_minutes,
                    "reset_minutes": snapshot.policy.reset_minutes,
                }
            )

            if is_terminal:
                await session.execute(
                    text(
                        """
                        INSERT INTO bookings (
                            id, outlet_id, reference_code, contact_id, guest_display_name,
                            party_size, source, external_provider, external_ref,
                            service_date, status, scheduled_start_utc, scheduled_end_utc,
                            required_features, optional_preferences, service_notes,
                            policy_snapshot, active_allocation_id, needs_staff_review,
                            version, created_at, updated_at
                        ) VALUES (
                            :id, :oid, :ref, :cid, :gname,
                            :ps, :src, :eprov, :eref,
                            :sdate, :st, :su, :eu,
                            CAST(:req AS jsonb), CAST(:opt AS jsonb), :notes,
                            CAST(:psnap AS jsonb), NULL, false,
                            1, :now, :now
                        )
                        """
                    ),
                    {
                        "id": booking_id,
                        "oid": outlet_id,
                        "ref": ref_code,
                        "cid": contact_id,
                        "gname": guest_name[:120],
                        "ps": party_size,
                        "src": source,
                        "eprov": source if ext_ref else None,
                        "eref": ext_ref,
                        "sdate": svc_date,
                        "st": status_in,
                        "su": start_utc,
                        "eu": end_utc,
                        "req": json.dumps(req_feats),
                        "opt": json.dumps([]),
                        "notes": notes,
                        "psnap": pol_snap_json,
                        "now": ctx.now_utc,
                    },
                )
                confirmed_c += 1
                await _log_row(row_num, "CONFIRMED", f"Imported historical {status_in} booking.", raw, ext_ref=ext_ref, source=source, guest_name=guest_name, party_size=party_size, start_utc=start_utc, booking_id=booking_id)
                continue

            # Check verified features & capacity
            unsupported = [f for f in req_feats if f not in snapshot.policy.verified_features]
            chosen_ids: tuple[UUID, ...] | None = None
            chosen_labels: tuple[str, ...] = ()
            conflict_reason: str | None = None

            if unsupported:
                conflict_reason = f"Unsupported required_features: {', '.join(unsupported)}."
            else:
                window = TimeInterval(start_utc, end_utc)
                plan = evaluate_candidates(
                    snapshot,
                    party_size=party_size,
                    window=window,
                    required_features=req_feats,
                    optional_preferences=[m["section_preference"].strip().lower()] if m["section_preference"].strip() else [],
                    immediate=False,
                    check_service_hours=True,
                )
                if table_hint:
                    hint_tbl = tbl_by_label.get(table_hint)
                    if hint_tbl is not None:
                        for c in plan.feasible:
                            if set(c.table_ids) == {hint_tbl.physical_table_id}:
                                if not any(tid in c.table_ids and iv.overlaps(window) for tid, iv in planned_intervals):
                                    chosen_ids = tuple(c.table_ids)
                                    chosen_labels = tuple(c.labels)
                                    break
                    if chosen_ids is None:
                        conflict_reason = f"Requested table {table_hint} is unavailable/incompatible."
                else:
                    for c in plan.feasible:
                        if not any(tid in c.table_ids and iv.overlaps(window) for tid, iv in planned_intervals):
                            chosen_ids = tuple(c.table_ids)
                            chosen_labels = tuple(c.labels)
                            break
                    if chosen_ids is None:
                        reasons = [r.reason_code for r in plan.rejections] if plan.rejections else []
                        conflict_reason = (
                            f"Outside configured service hours / closed service ({', '.join(sorted(set(reasons)))})."
                            if "OUTSIDE_SERVICE_HOURS" in reasons
                            else "No compatible table available for this window."
                        )

            if chosen_ids is None:
                # Route to NEEDS_REVIEW — NEVER silently confirmed, NEVER silently dropped
                await session.execute(
                    text(
                        """
                        INSERT INTO bookings (
                            id, outlet_id, reference_code, contact_id, guest_display_name,
                            party_size, source, external_provider, external_ref,
                            service_date, status, scheduled_start_utc, scheduled_end_utc,
                            required_features, optional_preferences, service_notes,
                            policy_snapshot, active_allocation_id, needs_staff_review,
                            review_reason, version, created_at, updated_at
                        ) VALUES (
                            :id, :oid, :ref, :cid, :gname,
                            :ps, :src, :eprov, :eref,
                            :sdate, 'NEEDS_REVIEW', :su, :eu,
                            CAST(:req AS jsonb), CAST(:opt AS jsonb), :notes,
                            CAST(:psnap AS jsonb), NULL, true,
                            :rreason, 1, :now, :now
                        )
                        """
                    ),
                    {
                        "id": booking_id,
                        "oid": outlet_id,
                        "ref": ref_code,
                        "cid": contact_id,
                        "gname": guest_name[:120],
                        "ps": party_size,
                        "src": source,
                        "eprov": source if ext_ref else None,
                        "eref": ext_ref,
                        "sdate": svc_date,
                        "su": start_utc,
                        "eu": end_utc,
                        "req": json.dumps(req_feats),
                        "opt": json.dumps([m["section_preference"].strip().lower()] if m["section_preference"].strip() else []),
                        "notes": notes,
                        "psnap": pol_snap_json,
                        "rreason": conflict_reason or "Conflict during CSV import",
                        "now": ctx.now_utc,
                    },
                )
                needs_review_c += 1
                await _log_row(row_num, "NEEDS_REVIEW", conflict_reason or "Conflict during import", raw, ext_ref=ext_ref, source=source, guest_name=guest_name, party_size=party_size, start_utc=start_utc, booking_id=booking_id)
            else:
                alloc_id = uuid4()
                await session.execute(
                    text(
                        """
                        INSERT INTO bookings (
                            id, outlet_id, reference_code, contact_id, guest_display_name,
                            party_size, source, external_provider, external_ref,
                            service_date, status, scheduled_start_utc, scheduled_end_utc,
                            required_features, optional_preferences, service_notes,
                            policy_snapshot, active_allocation_id, needs_staff_review,
                            version, created_at, updated_at
                        ) VALUES (
                            :id, :oid, :ref, :cid, :gname,
                            :ps, :src, :eprov, :eref,
                            :sdate, 'CONFIRMED', :su, :eu,
                            CAST(:req AS jsonb), CAST(:opt AS jsonb), :notes,
                            CAST(:psnap AS jsonb), :aid, false,
                            1, :now, :now
                        )
                        """
                    ),
                    {
                        "id": booking_id,
                        "oid": outlet_id,
                        "ref": ref_code,
                        "cid": contact_id,
                        "gname": guest_name[:120],
                        "ps": party_size,
                        "src": source,
                        "eprov": source if ext_ref else None,
                        "eref": ext_ref,
                        "sdate": svc_date,
                        "su": start_utc,
                        "eu": end_utc,
                        "req": json.dumps(req_feats),
                        "opt": json.dumps([m["section_preference"].strip().lower()] if m["section_preference"].strip() else []),
                        "notes": notes,
                        "psnap": pol_snap_json,
                        "aid": alloc_id,
                        "now": ctx.now_utc,
                    },
                )
                window = TimeInterval(start_utc, end_utc)
                for tid in chosen_ids:
                    await session.execute(
                        text(
                            """
                            INSERT INTO claims (
                                outlet_id, allocation_id, table_id, owner_type, owner_id,
                                window_utc, active, created_at
                            ) VALUES (
                                :oid, :aid, :tid, 'BOOKING', :bid,
                                tstzrange(:st, :en, '[)'), true, :now
                            )
                            """
                        ),
                        {
                            "oid": outlet_id,
                            "aid": alloc_id,
                            "tid": tid,
                            "bid": booking_id,
                            "st": start_utc,
                            "en": end_utc,
                            "now": ctx.now_utc,
                        },
                    )
                    planned_intervals.append((tid, window))
                confirmed_c += 1
                await _log_row(row_num, "CONFIRMED", f"Assigned {' + '.join(chosen_labels)}.", raw, ext_ref=ext_ref, source=source, guest_name=guest_name, party_size=party_size, start_utc=start_utc, booking_id=booking_id)

        final_status = "PARTIAL" if (needs_review_c > 0 or invalid_c > 0) else "COMMITTED"
        summary = {
            "confirmed": confirmed_c,
            "needs_review": needs_review_c,
            "duplicate": duplicate_c,
            "invalid": invalid_c,
        }
        await session.execute(
            text(
                """
                UPDATE reservation_imports
                SET status = :st,
                    confirmed_count = :cc,
                    needs_review_count = :nrc,
                    duplicate_count = :dc,
                    invalid_count = :ic,
                    summary_json = CAST(:sum AS jsonb),
                    committed_at = :now
                WHERE outlet_id = :oid AND id = :iid
                """
            ),
            {
                "oid": outlet_id,
                "iid": import_id,
                "st": final_status,
                "cc": confirmed_c,
                "nrc": needs_review_c,
                "dc": duplicate_c,
                "ic": invalid_c,
                "sum": json.dumps(summary),
                "now": ctx.now_utc,
            },
        )
        new_rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=new_rev,
            actor=actor,
            source="staff",
            action="RESERVATION_IMPORT_COMMITTED",
            entity_type="RESERVATION_IMPORT",
            entity_id=import_id,
            reason=f"Imported CSV: {confirmed_c} confirmed, {needs_review_c} needs review, {duplicate_c} duplicate, {invalid_c} invalid.",
            occurred_at=ctx.now_utc,
            metadata=summary,
        )
        return CommandOutcome(
            status_code=200,
            body={
                "import_id": str(import_id),
                "status": final_status,
                "counts": summary,
                "total_rows": len(parsed),
                "rows": results,
                "revision": new_rev,
            },
            new_revision=new_rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation="reservation_import_commit",
        idempotency_key=idempotency_key,
        target_id=str(outlet_id),
        expected_version=None,
        payload={"source_filename": source_filename or "", "rows": len(parsed)},
        handler=_handle,
    )


async def list_reservation_imports(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    if actor.role not in {"manager", "owner", "captain", "host"}:
        raise AppError(403, "ROLE_FORBIDDEN", "Insufficient role.")
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        rows = (
            await session.execute(
                text(
                    """
                    SELECT id, source_filename, status, total_rows, confirmed_count,
                           needs_review_count, duplicate_count, invalid_count,
                           summary_json, created_by, created_at, committed_at
                    FROM reservation_imports
                    WHERE outlet_id = :oid
                    ORDER BY created_at DESC
                    LIMIT 25
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
    return {
        "imports": [
            {
                "id": str(r["id"]),
                "source_filename": r["source_filename"],
                "status": r["status"],
                "total_rows": int(r["total_rows"]),
                "confirmed_count": int(r["confirmed_count"]),
                "needs_review_count": int(r["needs_review_count"]),
                "duplicate_count": int(r["duplicate_count"]),
                "invalid_count": int(r["invalid_count"]),
                "summary": dict(r["summary_json"] or {}),
                "created_by": r["created_by"],
                "created_at": r["created_at"].astimezone(UTC).isoformat(),
                "committed_at": r["committed_at"].astimezone(UTC).isoformat() if r["committed_at"] else None,
            }
            for r in rows
        ]
    }
