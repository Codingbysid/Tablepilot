from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.core.clock import effective_now_utc, format_local_iso
from app.core.errors import AppError
from app.domain.forecast_engine import (
    OccupancyState,
    build_horizon_buckets,
    choose_forecast_mode,
    duration_estimates,
    remaining_dining_minutes,
)
from app.domain.forecasting import (
    SectionStaffState,
    compute_staffing_recommendations,
    compute_walkin_baseline,
)
from app.domain.reporting import metric_box, percentile
from app.services.booking_service import verify_staff_membership
from app.services.tx import Actor, record_event


async def get_shift_report(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    service_date: date,
    shift_name: str = "Dinner",
    section_code: str | None = None,
) -> dict[str, Any]:
    """Compute O01 shift metrics + O02 bill coverage. Never turn missing data into zero."""
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")

        outlet = (
            await session.execute(
                text(
                    """
                    SELECT o.code, o.name, o.timezone, o.currency, s.demo_clock_utc, s.revision
                    FROM outlets o JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().one()
        now_utc = effective_now_utc(outlet["demo_clock_utc"])
        tz_name = str(outlet["timezone"])
        period_local = f"{service_date.isoformat()} · {shift_name} ({tz_name})"
        as_of_iso = now_utc.isoformat()

        # Service hours for available seat-hours
        svc = (
            await session.execute(
                text(
                    """
                    SELECT opens_at_utc, closes_at_utc, is_closed
                    FROM services
                    WHERE outlet_id = :oid AND service_date = :sdate AND lower(name) = lower(:sname)
                    LIMIT 1
                    """
                ),
                {"oid": outlet_id, "sdate": service_date, "sname": shift_name},
            )
        ).mappings().first()

        # Published tables & physical seats
        floor = (
            await session.execute(
                text("SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'PUBLISHED' LIMIT 1"),
                {"oid": outlet_id},
            )
        ).mappings().first()
        total_seats = 0
        if floor is not None:
            if section_code:
                total_seats = int(
                    await session.scalar(
                        text(
                            """
                            SELECT COALESCE(SUM(t.seats), 0)
                            FROM tables t JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                            WHERE t.outlet_id = :oid AND t.floor_version_id = :fid AND t.active = true AND upper(s.code) = upper(:sec)
                            """
                        ),
                        {"oid": outlet_id, "fid": floor["id"], "sec": section_code},
                    )
                    or 0
                )
            else:
                total_seats = int(
                    await session.scalar(
                        text(
                            "SELECT COALESCE(SUM(seats), 0) FROM tables WHERE outlet_id = :oid AND floor_version_id = :fid AND active = true"
                        ),
                        {"oid": outlet_id, "fid": floor["id"]},
                    )
                    or 0
                )

        available_seat_hours: float | None = None
        if svc is not None and not svc["is_closed"]:
            oh = (svc["closes_at_utc"] - svc["opens_at_utc"]).total_seconds() / 3600.0
            if oh > 0 and total_seats > 0:
                available_seat_hours = round(total_seats * oh, 2)

        # Visits for service date (filter section if specified)
        v_sql = "SELECT * FROM visits WHERE outlet_id = :oid AND service_date = :sdate"
        v_params: dict[str, Any] = {"oid": outlet_id, "sdate": service_date}
        if section_code:
            v_sql += " AND upper(section_code) = upper(:sec)"
            v_params["sec"] = section_code
        visits = [dict(r) for r in (await session.execute(text(v_sql), v_params)).mappings().all()]

        # Bookings outcome counts for service date
        booking_counts = (
            await session.execute(
                text(
                    """
                    SELECT
                        count(*) FILTER (
                            WHERE status IN ('CONFIRMED', 'CHECKED_IN', 'SEATED', 'COMPLETED', 'NO_SHOW', 'CANCELLED', 'LEFT_UNSEATED')
                        ) AS confirmed_reservations,
                        count(*) FILTER (WHERE status = 'CANCELLED') AS total_cancellations,
                        count(*) FILTER (WHERE status = 'CANCELLED' AND checked_in_at IS NULL) AS guest_cancellations,
                        count(*) FILTER (WHERE status = 'NO_SHOW') AS no_shows,
                        count(*) FILTER (WHERE status = 'CHECKED_IN') AS currently_checked_in
                    FROM bookings
                    WHERE outlet_id = :oid AND service_date = :sdate
                    """
                ),
                {"oid": outlet_id, "sdate": service_date},
            )
        ).mappings().one()
        confirmed_reservations = int(booking_counts["confirmed_reservations"] or 0)
        cancellations = int(booking_counts["total_cancellations"] or 0)
        guest_cancellations = int(booking_counts["guest_cancellations"] or 0)
        no_shows = int(booking_counts["no_shows"] or 0)
        currently_checked_in = int(booking_counts["currently_checked_in"] or 0)
        abandoned_waits = int(
            await session.scalar(
                text("SELECT count(*) FROM queue_entries WHERE outlet_id = :oid AND service_date = :sdate AND state = 'LEFT'"),
                {"oid": outlet_id, "sdate": service_date},
            )
            or 0
        )
        joined_waits = int(
            await session.scalar(
                text("SELECT count(*) FROM queue_entries WHERE outlet_id = :oid AND service_date = :sdate"),
                {"oid": outlet_id, "sdate": service_date},
            )
            or 0
        )

        BOOKED_SOURCES = {"WEB", "PHONE", "EXTERNAL", "WHATSAPP", "SWIGGY_DINEOUT", "ZOMATO", "DISTRICT"}
        seated_visits = [v for v in visits if v["status"] in {"SEATED", "COMPLETED"}]
        booked_visits = [v for v in visits if v["source"] in BOOKED_SOURCES]
        booked_seated = [v for v in seated_visits if v["source"] in BOOKED_SOURCES]

        booked_covers = sum(int(v["party_size"]) for v in booked_seated)
        walkin_covers = sum(int(v["party_size"]) for v in seated_visits if v["source"] == "WALK_IN")
        total_covers = booked_covers + walkin_covers

        # Walk-in wait distribution
        walkin_waits = [float(v["wait_minutes"]) for v in seated_visits if v["source"] == "WALK_IN" and v["wait_minutes"] is not None]

        # Explicit reservation attribution separating observed arrival from unknown-arrival seats
        observed_arrival_visits = [v for v in booked_visits if v.get("arrival_observed") is True]
        actual_arrivals = len(observed_arrival_visits) + currently_checked_in
        on_time_arrivals = sum(1 for v in observed_arrival_visits if v["on_time_eligible"] is True)
        late_arrivals = sum(1 for v in observed_arrival_visits if v["on_time_eligible"] is False)
        arrived_but_left = sum(
            1 for v in booked_visits if v["status"] == "ARRIVED_LEFT" or v.get("disposition") == "ARRIVED_LEFT"
        )
        unable_to_honour = sum(
            1 for v in booked_visits if v["status"] == "UNABLE_TO_HONOUR" or v.get("disposition") == "UNABLE_TO_HONOUR"
        )
        unknown_arrival_seats = sum(1 for v in booked_seated if v.get("arrival_observed") is False)

        # Restaurant delay strictly over seated visits with observed arrival
        res_delays = [
            float(v["reservation_delay_minutes"])
            for v in booked_seated
            if v.get("arrival_observed") is True and v["reservation_delay_minutes"] is not None
        ]
        # Schedule lateness over seated booked visits (includes unknown-arrival direct seats)
        sched_lateness = [
            float(v["schedule_lateness_minutes"])
            for v in booked_seated
            if v.get("schedule_lateness_minutes") is not None
        ]

        # On-time seating denominator: observed-arrival eligible reservations ONLY
        # (includes eligible ARRIVED_LEFT failures; excludes NO_SHOW, pre-arrival cancels, late arrivals, unknown arrivals).
        on_time_elig_rows = [
            v for v in booked_visits if v.get("arrival_observed") is True and v["on_time_eligible"] is True
        ]
        on_time_ok_rows = [v for v in on_time_elig_rows if v["on_time_seated"] is True]
        on_time_excluded = len(booked_visits) - len(on_time_elig_rows)
        on_time_status = (
            "UNAVAILABLE"
            if not on_time_elig_rows
            else ("PARTIAL" if unknown_arrival_seats > 0 else "COMPLETE")
        )
        res_delay_status = (
            "UNAVAILABLE"
            if not res_delays
            else ("PARTIAL" if unknown_arrival_seats > 0 else "COMPLETE")
        )

        # Seat utilization: occupied guest-hours (excluding cleaning) / available seat-hours
        sess_rows = (
            await session.execute(
                text(
                    """
                    SELECT ts.party_size, ts.seated_at, ts.departed_at, ts.reset_at, ts.section_code
                    FROM table_sessions ts
                    WHERE ts.outlet_id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()

        occupied_guest_hours = 0.0
        missing_events: list[dict[str, str]] = []
        for v in booked_seated:
            if v.get("arrival_observed") is False:
                missing_events.append(
                    {
                        "type": "MISSING_ARRIVAL_TIMESTAMP",
                        "detail": f"Visit {v['visit_ref']} was seated without a recorded check-in timestamp",
                    }
                )
        shift_start = svc["opens_at_utc"].astimezone(UTC) if svc else None
        shift_end = svc["closes_at_utc"].astimezone(UTC) if svc else None

        for sr in sess_rows:
            if section_code and sr["section_code"].upper() != section_code.upper():
                continue
            s_start = sr["seated_at"].astimezone(UTC)
            s_end = (sr["departed_at"] or now_utc).astimezone(UTC)
            if shift_start and shift_end:
                clip_start = max(s_start, shift_start)
                clip_end = min(s_end, shift_end)
                if clip_end > clip_start:
                    occupied_guest_hours += int(sr["party_size"]) * (
                        (clip_end - clip_start).total_seconds() / 3600.0
                    )
            if sr["departed_at"] is None and now_utc > s_start + timedelta(hours=3):
                missing_events.append(
                    {"type": "MISSING_DEPARTURE", "detail": f"Session in {sr['section_code']} open > 3h"}
                )

        utilization: float | None = None
        util_status = "UNAVAILABLE"
        if available_seat_hours and available_seat_hours > 0:
            utilization = round(occupied_guest_hours / available_seat_hours, 4)
            util_status = "COMPLETE" if not missing_events else "PARTIAL"

        # O02 Bill reconciliation from canonical checks
        total_visits_count = len(seated_visits)
        check_rows = (
            await session.execute(
                text("SELECT * FROM checks WHERE outlet_id = :oid AND service_date = :sdate"),
                {"oid": outlet_id, "sdate": service_date},
            )
        ).mappings().all()

        checks_by_visit: dict[UUID, list[dict[str, Any]]] = {}
        for cr in check_rows:
            checks_by_visit.setdefault(cr["visit_id"], []).append(dict(cr))

        matched_visits = 0
        matched_covers = 0
        net_sales_paise = 0
        for v in seated_visits:
            v_checks = checks_by_visit.get(v["id"], [])
            if not v_checks:
                missing_events.append(
                    {"type": "MISSING_BILL", "detail": f"Visit {v['visit_ref']} has no finalized bill"}
                )
                continue
            if all(bool(c["finalized"]) for c in v_checks):
                matched_visits += 1
                matched_covers += int(v["party_size"])
                for c in v_checks:
                    net_sales_paise += int(c["net_paise"]) - int(c["refund_paise"])
            else:
                missing_events.append(
                    {"type": "UNFINALIZED_BILL", "detail": f"Visit {v['visit_ref']} has open bill"}
                )

        if len(check_rows) == 0:
            bill_status = "UNAVAILABLE"
            coverage_pct: float | None = None
            reported_sales: int | None = None
            avg_per_cover: float | None = None
            sales_per_seat_hr: float | None = None
        else:
            coverage_pct = (
                round((matched_visits / total_visits_count) * 100.0, 2)
                if total_visits_count > 0
                else None
            )
            bill_status = (
                "COMPLETE"
                if total_visits_count > 0 and matched_visits == total_visits_count
                else "PARTIAL"
            )
            reported_sales = net_sales_paise
            avg_per_cover = round(net_sales_paise / matched_covers, 2) if matched_covers > 0 else None
            sales_per_seat_hr = (
                round(net_sales_paise / available_seat_hours, 2)
                if available_seat_hours and available_seat_hours > 0
                else None
            )

        channel_breakdown: dict[str, dict[str, int]] = {}
        for v in seated_visits:
            ch = str(v["source"])
            entry = channel_breakdown.setdefault(ch, {"visits": 0, "covers": 0, "matched_visits": 0, "net_sales_paise": 0})
            entry["visits"] += 1
            entry["covers"] += int(v["party_size"])
            v_ch = checks_by_visit.get(v["id"], [])
            if v_ch and all(bool(c["finalized"]) for c in v_ch):
                entry["matched_visits"] += 1
                entry["net_sales_paise"] += sum(int(c["net_paise"]) - int(c["refund_paise"]) for c in v_ch)

        return {
            "outlet": {"id": str(outlet_id), "code": outlet["code"], "name": outlet["name"], "currency": outlet["currency"]},
            "service_date": service_date.isoformat(),
            "shift": shift_name,
            "section_filter": section_code,
            "period_local": period_local,
            "service_period": period_local,
            "timezone": tz_name,
            "as_of_utc": as_of_iso,
            "reservation_outcomes": {
                "confirmed_reservations": confirmed_reservations,
                "actual_arrivals": actual_arrivals,
                "on_time_arrivals": on_time_arrivals,
                "late_arrivals": late_arrivals,
                "no_shows": no_shows,
                "guest_cancellations": guest_cancellations,
                "arrived_but_left": arrived_but_left,
                "unable_to_honour": unable_to_honour,
                "unknown_arrival_seats": unknown_arrival_seats,
            },
            "metrics": {
                "booked_covers": metric_box(value=booked_covers, numerator=booked_covers, denominator=total_covers or None, count=len(seated_visits), status="COMPLETE" if seated_visits else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="covers", timezone=tz_name),
                "walkin_covers": metric_box(value=walkin_covers, numerator=walkin_covers, denominator=total_covers or None, count=len(seated_visits), status="COMPLETE" if seated_visits else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="covers", timezone=tz_name),
                "confirmed_reservations": metric_box(value=confirmed_reservations, numerator=confirmed_reservations, denominator=None, count=confirmed_reservations, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="bookings", timezone=tz_name),
                "actual_arrivals": metric_box(value=actual_arrivals, numerator=actual_arrivals, denominator=confirmed_reservations or None, count=actual_arrivals, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="parties", timezone=tz_name),
                "on_time_arrivals": metric_box(value=on_time_arrivals, numerator=on_time_arrivals, denominator=actual_arrivals or None, count=on_time_arrivals, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="parties", timezone=tz_name),
                "late_arrivals": metric_box(value=late_arrivals, numerator=late_arrivals, denominator=actual_arrivals or None, count=late_arrivals, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="parties", timezone=tz_name),
                "guest_cancellations": metric_box(value=guest_cancellations, numerator=guest_cancellations, denominator=None, count=guest_cancellations, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="bookings", timezone=tz_name),
                "cancellations": metric_box(value=cancellations, numerator=cancellations, denominator=None, count=cancellations, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="bookings", timezone=tz_name),
                "no_shows": metric_box(value=no_shows, numerator=no_shows, denominator=None, count=no_shows, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="bookings", timezone=tz_name),
                "arrived_but_left": metric_box(value=arrived_but_left, numerator=arrived_but_left, denominator=None, count=arrived_but_left, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="parties", timezone=tz_name),
                "unable_to_honour": metric_box(value=unable_to_honour, numerator=unable_to_honour, denominator=None, count=unable_to_honour, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="parties", timezone=tz_name),
                "unknown_arrival_seats": metric_box(value=unknown_arrival_seats, numerator=unknown_arrival_seats, denominator=len(booked_seated) or None, count=unknown_arrival_seats, status="COMPLETE", period_local=period_local, as_of_utc=as_of_iso, unit="parties", timezone=tz_name),
                "abandoned_waits": metric_box(value=abandoned_waits, numerator=abandoned_waits, denominator=joined_waits or None, count=joined_waits, status="COMPLETE" if joined_waits > 0 else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="parties", timezone=tz_name),
                "seat_utilization": metric_box(value=utilization, numerator=round(occupied_guest_hours, 2), denominator=available_seat_hours, count=total_seats, status=util_status, period_local=period_local, as_of_utc=as_of_iso, unit="ratio", timezone=tz_name),
                "walkin_wait_median_min": metric_box(value=percentile(walkin_waits, 0.5), numerator=None, denominator=len(walkin_waits) or None, count=len(walkin_waits), status="COMPLETE" if walkin_waits else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "walkin_wait_p90_min": metric_box(value=percentile(walkin_waits, 0.9), numerator=None, denominator=len(walkin_waits) or None, count=len(walkin_waits), status="COMPLETE" if walkin_waits else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "reservation_delay_median_min": metric_box(value=percentile(res_delays, 0.5), numerator=None, denominator=len(res_delays), count=len(res_delays), included_count=len(res_delays), excluded_count=unknown_arrival_seats, status=res_delay_status, period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "reservation_delay_p90_min": metric_box(value=percentile(res_delays, 0.9), numerator=None, denominator=len(res_delays), count=len(res_delays), included_count=len(res_delays), excluded_count=unknown_arrival_seats, status=res_delay_status, period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "reservation_delay_p95_min": metric_box(value=percentile(res_delays, 0.95), numerator=None, denominator=len(res_delays), count=len(res_delays), included_count=len(res_delays), excluded_count=unknown_arrival_seats, status=res_delay_status, period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "schedule_lateness_median_min": metric_box(value=percentile(sched_lateness, 0.5), numerator=None, denominator=len(sched_lateness), count=len(sched_lateness), included_count=len(sched_lateness), excluded_count=len(booked_seated) - len(sched_lateness), status="COMPLETE" if sched_lateness else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "schedule_lateness_p90_min": metric_box(value=percentile(sched_lateness, 0.9), numerator=None, denominator=len(sched_lateness), count=len(sched_lateness), included_count=len(sched_lateness), excluded_count=len(booked_seated) - len(sched_lateness), status="COMPLETE" if sched_lateness else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "schedule_lateness_p95_min": metric_box(value=percentile(sched_lateness, 0.95), numerator=None, denominator=len(sched_lateness), count=len(sched_lateness), included_count=len(sched_lateness), excluded_count=len(booked_seated) - len(sched_lateness), status="COMPLETE" if sched_lateness else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="min", timezone=tz_name),
                "on_time_seating_pct": metric_box(value=round((len(on_time_ok_rows) / len(on_time_elig_rows)) * 100.0, 2) if on_time_elig_rows else None, numerator=len(on_time_ok_rows), denominator=len(on_time_elig_rows), count=len(on_time_elig_rows), included_count=len(on_time_elig_rows), excluded_count=on_time_excluded, status=on_time_status, period_local=period_local, as_of_utc=as_of_iso, unit="%", timezone=tz_name),
                "bill_coverage_pct": metric_box(value=coverage_pct, numerator=matched_visits, denominator=total_visits_count or None, count=total_visits_count, status=bill_status, period_local=period_local, as_of_utc=as_of_iso, unit="%", timezone=tz_name),
                "net_sales_paise": metric_box(value=reported_sales, numerator=reported_sales, denominator=matched_visits if bill_status != "UNAVAILABLE" else None, count=matched_visits, status=bill_status, period_local=period_local, as_of_utc=as_of_iso, unit="paise", timezone=tz_name),
                "avg_per_matched_cover_paise": metric_box(value=avg_per_cover, numerator=reported_sales, denominator=matched_covers or None, count=matched_covers, status=bill_status, period_local=period_local, as_of_utc=as_of_iso, unit="paise", timezone=tz_name),
                "sales_per_available_seat_hour_paise": metric_box(value=sales_per_seat_hr, numerator=reported_sales, denominator=available_seat_hours, count=total_seats, status=bill_status if available_seat_hours else "UNAVAILABLE", period_local=period_local, as_of_utc=as_of_iso, unit="paise/seat-hr", timezone=tz_name),
            },
            "channel_breakdown": channel_breakdown,
            "missing_events": missing_events,
        }


EXPECTED_CSV_FIELDS = ["outlet_code", "visit_ref", "source", "bill_id", "revision", "net_paise", "refund_paise", "finalized"]


async def process_bill_import(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    mode: str,  # "PREVIEW" | "COMMIT" | "MANUAL"
    csv_text: str | None = None,
    manual_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validated CSV/manual bill reconciliation (O02). Idempotent on identical revision."""
    norm_mode = mode.upper()
    if norm_mode not in {"PREVIEW", "COMMIT", "MANUAL"}:
        raise AppError(422, "INVALID_MODE", "Mode must be PREVIEW, COMMIT, or MANUAL.")

    raw_rows: list[dict[str, Any]] = []
    if csv_text is not None:
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        if not reader.fieldnames or [f.strip() for f in reader.fieldnames] != EXPECTED_CSV_FIELDS:
            raise AppError(
                422,
                "INVALID_CSV_HEADER",
                f"CSV header must be exactly: {','.join(EXPECTED_CSV_FIELDS)}",
            )
        raw_rows = [{k.strip(): (v.strip() if v is not None else "") for k, v in r.items()} for r in reader]
    elif manual_rows is not None:
        raw_rows = manual_rows
    else:
        raise AppError(422, "MISSING_DATA", "Provide csv_text or manual_rows.")

    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        outlet = (
            await session.execute(
                text("SELECT code FROM outlets WHERE id = :oid"),
                {"oid": outlet_id},
            )
        ).mappings().one()
        outlet_code = str(outlet["code"])

        results: list[dict[str, Any]] = []
        applied = 0
        noops = 0
        rejected = 0
        seen_in_batch: dict[tuple[str, str], tuple[int, int, int, bool]] = {}

        import_id = uuid4()
        if norm_mode in {"COMMIT", "MANUAL"}:
            await session.execute(
                text(
                    """
                    INSERT INTO imports (id, outlet_id, source, mode, row_count, status, created_by)
                    VALUES (:id, :oid, 'manual_csv', :imode, :rc, 'PREVIEW', :by)
                    """
                ),
                {
                    "id": import_id,
                    "oid": outlet_id,
                    "imode": "CSV" if csv_text is not None else "MANUAL",
                    "rc": len(raw_rows),
                    "by": actor.user_id,
                },
            )

        for idx, row in enumerate(raw_rows, start=1):
            row_code = str(row.get("outlet_code", "")).strip()
            visit_ref = str(row.get("visit_ref", "")).strip()
            source = str(row.get("source", "")).strip().lower()
            bill_id = str(row.get("bill_id", "")).strip()

            if row_code.upper() != outlet_code.upper():
                rejected += 1
                results.append({"row": idx, "status": "REJECTED", "error": f"OUTLET_MISMATCH: expected {outlet_code}"})
                continue
            try:
                rev = int(row["revision"])
                net_paise = int(row["net_paise"])
                refund_paise = int(row.get("refund_paise", 0))
                fin_raw = str(row.get("finalized", "false")).strip().lower()
                finalized = fin_raw in {"true", "1", "yes"}
            except Exception:
                rejected += 1
                results.append({"row": idx, "status": "REJECTED", "error": "INVALID_NUMERIC_FIELD"})
                continue

            if rev <= 0 or net_paise < 0 or refund_paise < 0 or refund_paise > net_paise:
                rejected += 1
                results.append({"row": idx, "status": "REJECTED", "error": "INVALID_AMOUNT_OR_REVISION"})
                continue

            bkey = (source, bill_id)
            sig = (rev, net_paise, refund_paise, finalized)
            if bkey in seen_in_batch:
                if seen_in_batch[bkey][0] == rev and seen_in_batch[bkey] != sig:
                    rejected += 1
                    results.append({"row": idx, "status": "REJECTED", "error": "CONFLICTING_DUPLICATE_REVISION"})
                    continue
                if seen_in_batch[bkey] == sig:
                    noops += 1
                    results.append({"row": idx, "status": "NOOP", "bill_id": bill_id})
                    continue
            seen_in_batch[bkey] = sig

            visit = (
                await session.execute(
                    text("SELECT id, service_date FROM visits WHERE outlet_id = :oid AND visit_ref = :vref"),
                    {"oid": outlet_id, "vref": visit_ref},
                )
            ).mappings().first()
            if visit is None:
                rejected += 1
                results.append({"row": idx, "status": "REJECTED", "error": f"UNKNOWN_VISIT: {visit_ref}"})
                continue

            existing = (
                await session.execute(
                    text("SELECT * FROM checks WHERE outlet_id = :oid AND source = :src AND bill_id = :bid"),
                    {"oid": outlet_id, "src": source, "bid": bill_id},
                )
            ).mappings().first()

            if existing is not None:
                if rev < int(existing["revision"]):
                    rejected += 1
                    results.append({"row": idx, "status": "REJECTED", "error": "STALE_REVISION"})
                    continue
                if rev == int(existing["revision"]):
                    if (
                        int(existing["net_paise"]) == net_paise
                        and int(existing["refund_paise"]) == refund_paise
                        and bool(existing["finalized"]) == finalized
                    ):
                        noops += 1
                        results.append({"row": idx, "status": "NOOP", "bill_id": bill_id})
                        continue
                    rejected += 1
                    results.append({"row": idx, "status": "REJECTED", "error": "CONFLICTING_SAME_REVISION"})
                    continue

                if norm_mode in {"COMMIT", "MANUAL"}:
                    await session.execute(
                        text(
                            """
                            UPDATE checks
                            SET revision = :rev, net_paise = :net, refund_paise = :ref,
                                finalized = :fin, import_id = :iid, updated_at = now()
                            WHERE outlet_id = :oid AND id = :cid
                            """
                        ),
                        {
                            "oid": outlet_id,
                            "cid": existing["id"],
                            "rev": rev,
                            "net": net_paise,
                            "ref": refund_paise,
                            "fin": finalized,
                            "iid": import_id,
                        },
                    )
                applied += 1
                results.append({"row": idx, "status": "UPDATE", "bill_id": bill_id, "revision": rev})
            else:
                if norm_mode in {"COMMIT", "MANUAL"}:
                    await session.execute(
                        text(
                            """
                            INSERT INTO checks (
                                id, outlet_id, visit_id, source, bill_id, revision,
                                net_paise, refund_paise, finalized, service_date, import_id
                            ) VALUES (
                                :id, :oid, :vid, :src, :bid, :rev,
                                :net, :ref, :fin, :sdate, :iid
                            )
                            """
                        ),
                        {
                            "id": uuid4(),
                            "oid": outlet_id,
                            "vid": visit["id"],
                            "src": source,
                            "bid": bill_id,
                            "rev": rev,
                            "net": net_paise,
                            "ref": refund_paise,
                            "fin": finalized,
                            "sdate": visit["service_date"],
                            "iid": import_id,
                        },
                    )
                applied += 1
                results.append({"row": idx, "status": "INSERT", "bill_id": bill_id, "revision": rev})

        if norm_mode in {"COMMIT", "MANUAL"}:
            await session.execute(
                text(
                    """
                    UPDATE imports
                    SET applied_count = :app, noop_count = :nop, rejected_count = :rej,
                        status = :st, summary = CAST(:sum AS jsonb)
                    WHERE outlet_id = :oid AND id = :iid
                    """
                ),
                {
                    "oid": outlet_id,
                    "iid": import_id,
                    "app": applied,
                    "nop": noops,
                    "rej": rejected,
                    "st": "COMMITTED" if rejected == 0 or applied > 0 else "REJECTED",
                    "sum": json.dumps({"applied": applied, "noops": noops, "rejected": rejected}),
                },
            )

    return {
        "mode": norm_mode,
        "import_id": str(import_id) if norm_mode in {"COMMIT", "MANUAL"} else None,
        "row_count": len(raw_rows),
        "applied_count": applied,
        "noop_count": noops,
        "rejected_count": rejected,
        "rows": results,
    }


async def get_demand_and_staffing_forecast(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    service_date: date | None = None,
) -> dict[str, Any]:
    """O03 demand baseline + O04 workload/staffing recommendations. Zero future data leakage."""
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        outlet = (
            await session.execute(
                text(
                    """
                    SELECT o.code, o.timezone, s.demo_clock_utc, s.revision
                    FROM outlets o JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().one()
        now_utc = effective_now_utc(outlet["demo_clock_utc"])
        tz_name = str(outlet["timezone"])
        tz = ZoneInfo(tz_name)
        target_date = service_date or now_utc.astimezone(tz).date()

        pol = (
            await session.execute(
                text("SELECT workload_points, points_per_server FROM policies WHERE outlet_id = :oid ORDER BY version DESC LIMIT 1"),
                {"oid": outlet_id},
            )
        ).mappings().one()
        wp = dict(pol["workload_points"] or {})
        pts_per_server = int(pol["points_per_server"])

        # Sections and capacity
        floor = (
            await session.execute(
                text("SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'PUBLISHED' LIMIT 1"),
                {"oid": outlet_id},
            )
        ).mappings().first()
        sections: list[dict[str, Any]] = []
        cap_by_section: dict[str, int] = {}
        if floor is not None:
            sec_rows = (
                await session.execute(
                    text(
                        """
                        SELECT s.code, s.name, s.min_coverage, s.unavailable, COALESCE(SUM(t.seats), 0) AS seats
                        FROM sections s
                        LEFT JOIN tables t ON t.outlet_id = s.outlet_id AND t.section_id = s.id AND t.active = true
                        WHERE s.outlet_id = :oid AND s.floor_version_id = :fid
                        GROUP BY s.code, s.name, s.min_coverage, s.unavailable
                        ORDER BY s.code
                        """
                    ),
                    {"oid": outlet_id, "fid": floor["id"]},
                )
            ).mappings().all()
            for sr in sec_rows:
                sections.append(dict(sr))
                cap_by_section[sr["code"]] = int(sr["seats"])

        # Historical comparable prior weekdays (STRICTLY service_date < target_date -> NO future leakage!)
        target_dow = target_date.weekday()
        hist_dates_rows = (
            await session.execute(
                text(
                    """
                    SELECT DISTINCT service_date
                    FROM visits
                    WHERE outlet_id = :oid
                      AND service_date < :tdate
                      AND EXTRACT(ISODOW FROM service_date) = :isodow
                    ORDER BY service_date DESC
                    LIMIT 8
                    """
                ),
                {"oid": outlet_id, "tdate": target_date, "isodow": target_dow + 1},
            )
        ).scalars().all()

        # Total walk-in covers per comparable prior weekday
        hist_walkin_totals: dict[str, list[int]] = {s["code"]: [] for s in sections}
        for hd in hist_dates_rows:
            for sc in cap_by_section:
                cnt = int(
                    await session.scalar(
                        text(
                            """
                            SELECT COALESCE(SUM(party_size), 0)
                            FROM visits
                            WHERE outlet_id = :oid AND service_date = :d
                              AND upper(section_code) = upper(:sec) AND source = 'WALK_IN'
                            """
                        ),
                        {"oid": outlet_id, "d": hd, "sec": sc},
                    )
                    or 0
                )
                hist_walkin_totals[sc].append(cnt)

        # Upcoming confirmed bookings (excluding checked-in/seated already counted on floor)
        upcoming_bookings = (
            await session.execute(
                text(
                    """
                    SELECT id, party_size, scheduled_start_utc, scheduled_end_utc
                    FROM bookings
                    WHERE outlet_id = :oid AND service_date = :sdate AND status = 'CONFIRMED'
                    """
                ),
                {"oid": outlet_id, "sdate": target_date},
            )
        ).mappings().all()

        # Build 6 x 15-minute buckets for next 90 minutes, carrying occupancy forward.
        buckets: list[dict[str, Any]] = []
        mode_overall = "booked-only"
        obs_count = len(hist_dates_rows)
        booked_by_bucket: list[int] = []
        walkin_by_bucket: list[float] = []
        for i in range(12):
            b_start = now_utc + timedelta(minutes=i * 15)
            b_end = b_start + timedelta(minutes=15)
            booked_covers = sum(
                int(b["party_size"])
                for b in upcoming_bookings
                if b_start <= b["scheduled_start_utc"].astimezone(UTC) < b_end
            )
            est_walkins = 0.0
            for sc in cap_by_section:
                med, mode, _ = compute_walkin_baseline(hist_walkin_totals[sc])
                if med is not None:
                    # Historical shift median remains the cold-start walk-in baseline.
                    # Occupancy is carried separately so seated covers are not reset each bucket.
                    est_walkins += round(med / 20.0, 2)
                    mode_overall = mode
            booked_by_bucket.append(booked_covers)
            walkin_by_bucket.append(est_walkins)

        live_occ = (
            await session.execute(
                text(
                    """
                    SELECT ts.visit_id, ts.section_code, ts.meal_stage, ts.departed_at,
                           ts.seated_at, ts.expected_ready_utc, v.party_size
                    FROM table_sessions ts
                    LEFT JOIN visits v ON v.outlet_id = ts.outlet_id AND v.id = ts.visit_id
                    WHERE ts.outlet_id = :oid AND ts.reset_at IS NULL
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        seen_occ: set[str] = set()
        occupied_covers = 0
        occupied_tables = 0
        cleaning_tables = 0
        active_visit_starts: list[tuple[int, datetime | None, datetime | None]] = []
        section_occupied_covers: dict[str, int] = {code: 0 for code in cap_by_section}
        section_seen: dict[str, set[str]] = {code: set() for code in cap_by_section}
        for sr in live_occ:
            if sr["meal_stage"] == "CLEANING" or sr["departed_at"] is not None:
                cleaning_tables += 1
                continue
            occupied_tables += 1
            vkey = str(sr["visit_id"] or "")
            section_code = str(sr["section_code"] or "")
            if vkey and vkey in seen_occ:
                continue
            if vkey:
                seen_occ.add(vkey)
            covers = int(sr["party_size"] or 0)
            occupied_covers += covers
            if section_code in section_occupied_covers and (not vkey or vkey not in section_seen[section_code]):
                if vkey:
                    section_seen[section_code].add(vkey)
                section_occupied_covers[section_code] += covers
            active_visit_starts.append((covers, sr["seated_at"], sr.get("expected_ready_utc")))

        # Sample turn durations ONLY from completed visits (never open-session elapsed times).
        completed_dur_rows = (
            await session.execute(
                text(
                    """
                    SELECT EXTRACT(EPOCH FROM (departed_at - seated_at)) / 60.0 AS minutes
                    FROM visits
                    WHERE outlet_id = :oid
                      AND seated_at IS NOT NULL
                      AND departed_at IS NOT NULL
                      AND departed_at > seated_at
                    ORDER BY departed_at DESC
                    LIMIT 200
                    """
                ),
                {"oid": outlet_id},
            )
        ).scalars().all()
        duration_samples = [max(1, int(round(float(m)))) for m in completed_dur_rows if m is not None]

        closed_tables = int(
            await session.scalar(
                text(
                    """
                    SELECT COUNT(DISTINCT table_id) FROM closures
                    WHERE outlet_id = :oid AND active = true
                    """
                ),
                {"oid": outlet_id},
            )
            or 0
        )
        total_tables = sum(1 for _ in cap_by_section) and int(
            await session.scalar(
                text(
                    """
                    SELECT COUNT(*) FROM tables t
                    JOIN floor_versions f ON f.outlet_id = t.outlet_id AND f.id = t.floor_version_id
                    WHERE t.outlet_id = :oid AND f.status = 'PUBLISHED' AND t.active = true
                    """
                ),
                {"oid": outlet_id},
            )
            or 0
        )
        total_cap = sum(cap_by_section.values())
        duration = duration_estimates(duration_samples, policy_dining=75)
        median_dining = int(duration["median_minutes"])
        raw_departures = [0] * 12
        for covers, seated_at, expected_ready_utc in active_visit_starts:
            if expected_ready_utc is not None:
                rem = max(0, int((expected_ready_utc.astimezone(UTC) - now_utc).total_seconds() // 60))
            elif seated_at is not None:
                elapsed = int((now_utc - seated_at.astimezone(UTC)).total_seconds() // 60)
                rem = remaining_dining_minutes(elapsed_minutes=elapsed, expected_total=median_dining)
            else:
                rem = median_dining
            # Conservative: keep currently seated covers in bucket 0; earliest projected departure is bucket 1.
            bucket_idx = max(1, rem // 15)
            if 0 <= bucket_idx < 12:
                raw_departures[bucket_idx] += covers
        expected_departures: list[int] = []
        remaining_occ = occupied_covers
        for raw_dep in raw_departures:
            dep = min(remaining_occ, raw_dep)
            expected_departures.append(dep)
            remaining_occ -= dep
        occupancy = OccupancyState(
            occupied_covers=occupied_covers,
            occupied_tables=occupied_tables,
            cleaning_tables=cleaning_tables,
            closed_tables=closed_tables,
            available_tables=max(0, total_tables - occupied_tables - cleaning_tables - closed_tables),
            available_seats=max(0, total_cap - occupied_covers),
            total_tables=total_tables,
            total_seats=total_cap,
        )
        carried = build_horizon_buckets(
            now_utc=now_utc,
            horizon_minutes=180,
            interval_minutes=15,
            booked_by_bucket=booked_by_bucket,
            walkin_by_bucket=walkin_by_bucket,
            occupancy=occupancy,
            expected_departures_by_bucket=expected_departures,
            dining_minutes=int(duration["median_minutes"]),
            reset_minutes=10,
        )
        for i, bucket in enumerate(carried):
            b_start = now_utc + timedelta(minutes=i * 15)
            buckets.append(
                {
                    **bucket,
                    "local_label": format_local_iso(b_start, tz_name)[11:16],
                    "predicted_demand": round(
                        bucket["booked_covers"] + bucket["expected_walkin_covers"], 2
                    ),
                }
            )
        forecast_mode = choose_forecast_mode(
            historical_observations=obs_count, has_intraday_history=False
        )

        # Compute current workload points per section from active sessions + actual allocated bookings
        # (section-order independent; combined-table visits counted once!)
        stage_point_map = {
            "NEWLY_SEATED": int(wp.get("newly_seated", 3)),
            "MENU_PROVIDED": int(wp.get("ordering", 2)),
            "ORDERING": int(wp.get("ordering", 2)),
            "ORDER_TAKEN": int(wp.get("ordering", 2)),
            "STARTERS_SERVED": int(wp.get("dining", 1)),
            "DINING": int(wp.get("dining", 1)),
            "MAIN_SERVED": int(wp.get("dining", 1)),
            "DESSERT": int(wp.get("finishing", 1)),
            "DESSERT_SERVED": int(wp.get("finishing", 1)),
            "BILL_REQUESTED": int(wp.get("ordering", 2)),
            "PAYMENT": int(wp.get("ordering", 2)),
            "PAYMENT_COMPLETED": int(wp.get("ordering", 2)),
            "FINISHING": int(wp.get("finishing", 1)),
            "CLEANING": int(wp.get("resetting", 1)),
        }
        load_by_section: dict[str, int] = {s["code"]: 0 for s in sections}
        live_sess = (
            await session.execute(
                text(
                    """
                    SELECT id, visit_id, section_code, meal_stage, departed_at
                    FROM table_sessions
                    WHERE outlet_id = :oid AND reset_at IS NULL
                    ORDER BY section_code, id
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        seen_visits: set[str] = set()
        for sr in live_sess:
            sc = sr["section_code"]
            if sc not in load_by_section:
                continue
            if sr["meal_stage"] == "CLEANING" or sr["departed_at"] is not None:
                load_by_section[sc] += stage_point_map["CLEANING"]
                continue
            vkey = str(sr["visit_id"] or sr["id"])
            if vkey in seen_visits:
                continue
            seen_visits.add(vkey)
            load_by_section[sc] += stage_point_map.get(sr["meal_stage"], 1)

        # Attribute upcoming confirmed/checked-in bookings (next 30m) using REAL active claims
        unassigned_future_demand = 0
        if floor is not None:
            alloc_rows = (
                await session.execute(
                    text(
                        """
                        SELECT b.id,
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
                          AND b.service_date = :sdate
                          AND b.status IN ('CONFIRMED', 'CHECKED_IN')
                          AND b.scheduled_start_utc >= :wstart
                          AND b.scheduled_start_utc < :wend
                        ORDER BY b.id
                        """
                    ),
                    {
                        "oid": outlet_id,
                        "fid": floor["id"],
                        "sdate": target_date,
                        "wstart": now_utc,
                        "wend": now_utc + timedelta(minutes=30),
                    },
                )
            ).mappings().all()
            for ar in alloc_rows:
                psec = ar["primary_section"]
                if psec and psec in load_by_section:
                    load_by_section[psec] += int(wp.get("arriving", 3))
                else:
                    unassigned_future_demand += 1

        # Load roster (only active on-shift server/captain staff)
        roster_rows = (
            await session.execute(
                text(
                    """
                    SELECT section_code, eligible_donor, role, status, reassigned_from_section
                    FROM roster
                    WHERE outlet_id = :oid AND service_date = :sdate AND active = true
                    """
                ),
                {"oid": outlet_id, "sdate": target_date},
            )
        ).mappings().all()
        assigned_by_sec: dict[str, int] = {s["code"]: 0 for s in sections}
        donors_by_sec: dict[str, int] = {s["code"]: 0 for s in sections}
        for rr in roster_rows:
            sc = rr["section_code"]
            if sc not in assigned_by_sec:
                continue
            if str(rr.get("role") or "server") not in {"server", "captain"}:
                continue
            if str(rr.get("status") or "ON_SHIFT") not in {"ON_SHIFT", "TEMPORARY_SUPPORT"}:
                continue
            assigned_by_sec[sc] += 1
            if (
                rr["eligible_donor"]
                and not rr.get("reassigned_from_section")
                and str(rr.get("status") or "ON_SHIFT") == "ON_SHIFT"
            ):
                donors_by_sec[sc] += 1

        staff_states = [
            SectionStaffState(
                section_code=s["code"],
                workload_points=load_by_section.get(s["code"], 0),
                assigned_servers=assigned_by_sec.get(s["code"], 0),
                eligible_donors=donors_by_sec.get(s["code"], 0),
                min_coverage=int(s["min_coverage"]),
                active=not bool(s.get("unavailable")),
            )
            for s in sections
        ]
        staffing = compute_staffing_recommendations(staff_states, points_per_server=pts_per_server)
        staffing["unassigned_future_demand"] = unassigned_future_demand

        # Recent staffing decisions
        dec_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, decision, decision_reason, decided_by, decided_at, section_loads, recommendations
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
        "as_of_utc": now_utc.isoformat(),
        "mode": mode_overall,
        "forecast_mode": forecast_mode,
        "confidence": "LOW" if forecast_mode in {"BOOKED_ONLY", "POLICY_BASELINE"} else "MEDIUM",
        "duration_model": duration,
        "current_occupancy": {
            "occupied_covers": occupied_covers,
            "occupied_tables": occupied_tables,
            "cleaning_tables": cleaning_tables,
            "closed_tables": closed_tables,
            "available_tables": occupancy.available_tables,
        },
        "historical_observations": obs_count,
        "buckets_90m": buckets[:6],
        "buckets_180m": buckets,
        "horizons": {
            "30": buckets[:2],
            "60": buckets[:4],
            "90": buckets[:6],
            "180": buckets[:12],
        },
        "heatmap": {
            "interval_minutes": 15,
            "rows": [
                {
                    "section_code": s["code"],
                    "capacity": cap_by_section.get(s["code"], 0),
                    "cells": [
                        {
                            "local_label": b["local_label"],
                            "projected_occupied_covers": (
                                round(
                                    section_occupied_covers.get(s["code"], 0)
                                    * (b["occupied_covers"] / occupied_covers),
                                    2,
                                )
                                if occupied_covers
                                else 0
                            ),
                            "expected_arrivals": b["expected_arrivals"],
                            "available_tables": b["available_physical_tables"],
                            "utilisation": round(
                                (
                                    (
                                        section_occupied_covers.get(s["code"], 0)
                                        * (b["occupied_covers"] / occupied_covers)
                                    )
                                    / cap_by_section.get(s["code"], 1)
                                )
                                if occupied_covers and cap_by_section.get(s["code"])
                                else 0,
                                3,
                            ),
                            "actual_occupied_covers": section_occupied_covers.get(s["code"], 0),
                            "confidence": "LOW"
                            if forecast_mode in {"BOOKED_ONLY", "POLICY_BASELINE"}
                            else "MEDIUM",
                        }
                        for b in buckets[:12]
                    ],
                }
                for s in sections
            ],
            "actual_occupied_covers": occupied_covers,
        },
        "next_shift_preview": {
            "service_date": (target_date + timedelta(days=1)).isoformat(),
            "mode": mode_overall,
        },
        "staffing": staffing,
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


async def upsert_roster(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    service_date: date,
    shift_name: str,
    assignments: list[dict[str, Any]],
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        await session.execute(
            text("DELETE FROM roster WHERE outlet_id = :oid AND service_date = :sdate AND shift_name = :sn"),
            {"oid": outlet_id, "sdate": service_date, "sn": shift_name},
        )
        for a in assignments:
            await session.execute(
                text(
                    """
                    INSERT INTO roster (
                        id, outlet_id, service_date, shift_name, staff_user_id,
                        staff_name, section_code, role, eligible_donor, active
                    ) VALUES (
                        :id, :oid, :sdate, :sn, :uid,
                        :name, :sec, :role, :donor, true
                    )
                    """
                ),
                {
                    "id": uuid4(),
                    "oid": outlet_id,
                    "sdate": service_date,
                    "sn": shift_name,
                    "uid": str(a["staff_user_id"]),
                    "name": str(a["staff_name"]),
                    "sec": str(a["section_code"]).upper(),
                    "role": str(a.get("role", "server")),
                    "donor": bool(a.get("eligible_donor", False)),
                },
            )
    return {"service_date": service_date.isoformat(), "shift_name": shift_name, "count": len(assignments)}


async def log_staffing_decision(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    service_date: date,
    decision: str,
    reason: str,
    recommendation_summary: dict[str, Any],
) -> dict[str, Any]:
    norm = decision.upper()
    if norm not in {"ACCEPTED", "DISMISSED"}:
        raise AppError(422, "INVALID_DECISION", "Decision must be ACCEPTED or DISMISSED.")
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        state = (
            await session.execute(
                text("SELECT revision, demo_clock_utc FROM outlet_state WHERE outlet_id = :oid FOR UPDATE"),
                {"oid": outlet_id},
            )
        ).mappings().one()
        now_utc = effective_now_utc(state["demo_clock_utc"])
        snap_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO workload_snapshots (
                    id, outlet_id, service_date, shift_name, as_of_utc,
                    section_loads, recommendations, uncovered_positions,
                    decision, decision_reason, decided_by, decided_at
                ) VALUES (
                    :id, :oid, :sdate, 'Dinner', :now,
                    '{}'::jsonb, CAST(:rec AS jsonb), '[]'::jsonb,
                    :dec, :reason, :by, :now
                )
                """
            ),
            {
                "id": snap_id,
                "oid": outlet_id,
                "sdate": service_date,
                "now": now_utc,
                "rec": json.dumps(recommendation_summary, default=str),
                "dec": norm,
                "reason": reason,
                "by": actor.user_id,
            },
        )
        rev = int(state["revision"]) + 1
        await session.execute(
            text("UPDATE outlet_state SET revision = :rev, updated_at = :now WHERE outlet_id = :oid"),
            {"oid": outlet_id, "rev": rev, "now": now_utc},
        )
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source="manager",
            action=f"STAFFING_MOVE_{norm}",
            entity_type="WORKLOAD_SNAPSHOT",
            entity_id=snap_id,
            reason=reason,
            occurred_at=now_utc,
        )
    return {"id": str(snap_id), "decision": norm, "reason": reason}


async def _compute_pilot_window_metrics(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    start_date: date,
    end_date: date,
    tz_name: str,
) -> dict[str, Any]:
    """Compute honest, denominator-explicit operational metrics for a date range."""
    tz = ZoneInfo(tz_name)
    start_utc = datetime(start_date.year, start_date.month, start_date.day, tzinfo=tz).astimezone(UTC)
    end_utc = (
        datetime(end_date.year, end_date.month, end_date.day, tzinfo=tz) + timedelta(days=1)
    ).astimezone(UTC)

    def _m(
        label: str,
        val: float | int | None,
        *,
        num: int | None = None,
        den: int | None = None,
        unit: str = "",
    ) -> dict[str, Any]:
        if val is None or (den is not None and den == 0):
            return {
                "label": label,
                "value": None,
                "numerator": num,
                "denominator": den,
                "unit": unit,
                "completeness": "UNAVAILABLE",
            }
        return {
            "label": label,
            "value": round(float(val), 1) if isinstance(val, float) else val,
            "numerator": num,
            "denominator": den,
            "unit": unit,
            "completeness": "COMPLETE",
        }

    # Bookings in window
    bk = (
        await session.execute(
            text(
                """
                SELECT count(*) AS total_bookings,
                       COALESCE(SUM(party_size), 0) AS total_covers,
                       count(*) FILTER (WHERE status = 'CANCELLED') AS cancelled_count,
                       count(*) FILTER (WHERE status = 'NO_SHOW') AS no_show_count
                FROM bookings
                WHERE outlet_id = :oid
                  AND scheduled_start_utc >= :st AND scheduled_start_utc < :en
                  AND status != 'HOLD'
                """
            ),
            {"oid": outlet_id, "st": start_utc, "en": end_utc},
        )
    ).mappings().one()

    # Visits in window
    vis_rows = (
        await session.execute(
            text(
                """
                SELECT booking_id, status, disposition, arrival_observed,
                       on_time_eligible, on_time_seated,
                       reservation_delay_minutes, wait_minutes
                FROM visits
                WHERE outlet_id = :oid
                  AND COALESCE(promised_at_utc, arrived_at, seated_at, created_at) >= :st
                  AND COALESCE(promised_at_utc, arrived_at, seated_at, created_at) < :en
                """
            ),
            {"oid": outlet_id, "st": start_utc, "en": end_utc},
        )
    ).mappings().all()

    res_vis = [v for v in vis_rows if v["booking_id"] is not None]
    arrived_res = [v for v in res_vis if v["arrival_observed"] is True]
    eligible = [v for v in arrived_res if v["on_time_eligible"] is True]
    on_time_num = sum(1 for v in eligible if v["on_time_seated"] is True)
    on_time_den = len(eligible)
    on_time_pct = (100.0 * on_time_num / on_time_den) if on_time_den > 0 else None

    delays = sorted(
        float(v["reservation_delay_minutes"])
        for v in arrived_res
        if v["status"] in {"SEATED", "COMPLETED"} and v["reservation_delay_minutes"] is not None
    )
    walkin_waits = sorted(
        float(v["wait_minutes"])
        for v in vis_rows
        if v["booking_id"] is None and v["wait_minutes"] is not None
    )
    arrived_left = sum(1 for v in res_vis if v["status"] == "ARRIVED_LEFT" or v["disposition"] == "ARRIVED_LEFT")
    unable_to_honour = sum(
        1 for v in res_vis if v["status"] == "UNABLE_TO_HONOUR" or v["disposition"] == "UNABLE_TO_HONOUR"
    )
    no_shows = max(
        int(bk["no_show_count"] or 0),
        sum(1 for v in res_vis if v["status"] == "NO_SHOW"),
    )

    # Queue abandonment & skips
    q = (
        await session.execute(
            text(
                """
                SELECT count(*) AS total_q,
                       count(*) FILTER (WHERE state IN ('LEFT', 'EXPIRED')) AS abandoned_q,
                       COALESCE(SUM(skip_count), 0) AS skips
                FROM queue_entries
                WHERE outlet_id = :oid AND joined_at >= :st AND joined_at < :en
                """
            ),
            {"oid": outlet_id, "st": start_utc, "en": end_utc},
        )
    ).mappings().one()
    q_tot = int(q["total_q"] or 0)
    q_abn = int(q["abandoned_q"] or 0)

    # Cleaning turnaround (departed_at -> reset_at)
    clean_rows = (
        await session.execute(
            text(
                """
                SELECT EXTRACT(EPOCH FROM (reset_at - departed_at)) / 60.0 AS mins
                FROM table_sessions
                WHERE outlet_id = :oid
                  AND departed_at >= :st AND departed_at < :en
                  AND reset_at IS NOT NULL AND reset_at >= departed_at
                """
            ),
            {"oid": outlet_id, "st": start_utc, "en": end_utc},
        )
    ).scalars().all()
    clean_mins = sorted(float(m) for m in clean_rows if m is not None)

    # Reassignment recommendation acceptance rate
    rr = (
        await session.execute(
            text(
                """
                SELECT count(*) FILTER (WHERE status = 'ACCEPTED') AS acc,
                       count(*) FILTER (WHERE status IN ('ACCEPTED', 'DISMISSED')) AS decided
                FROM reassignment_recommendations
                WHERE outlet_id = :oid AND created_at >= :st AND created_at < :en
                """
            ),
            {"oid": outlet_id, "st": start_utc, "en": end_utc},
        )
    ).mappings().one()
    rr_acc = int(rr["acc"] or 0)
    rr_dec = int(rr["decided"] or 0)

    # Priority override count
    overrides = int(
        await session.scalar(
            text(
                """
                SELECT count(*) FROM events
                WHERE outlet_id = :oid
                  AND action = 'QUEUE_PRIORITY_OVERRIDE'
                  AND occurred_at >= :st AND occurred_at < :en
                """
            ),
            {"oid": outlet_id, "st": start_utc, "en": end_utc},
        )
        or 0
    )

    # System-induced overlapping active claims (must be 0 thanks to GiST exclusion)
    double_allocs = int(
        await session.scalar(
            text(
                """
                SELECT count(*) FROM claims c1
                JOIN claims c2
                  ON c1.outlet_id = c2.outlet_id
                 AND c1.table_id = c2.table_id
                 AND c1.allocation_id < c2.allocation_id
                 AND c1.window_utc && c2.window_utc
                WHERE c1.outlet_id = :oid AND c1.active = true AND c2.active = true
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )

    # Seat utilization (occupied seat-minutes / available seat-hours)
    tot_seats = int(
        await session.scalar(
            text(
                """
                SELECT COALESCE(SUM(t.seats), 0)
                FROM tables t
                JOIN floor_versions fv ON fv.outlet_id = t.outlet_id AND fv.id = t.floor_version_id
                WHERE t.outlet_id = :oid AND fv.status = 'PUBLISHED' AND t.active = true
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )
    svc_hours = float(
        await session.scalar(
            text(
                """
                SELECT COALESCE(SUM(EXTRACT(EPOCH FROM (closes_at_utc - opens_at_utc)) / 3600.0), 0)
                FROM services
                WHERE outlet_id = :oid
                  AND service_date >= :sd AND service_date <= :ed
                  AND is_closed = false
                """
            ),
            {"oid": outlet_id, "sd": start_date, "ed": end_date},
        )
        or 0.0
    )
    occ_seat_hours = float(
        await session.scalar(
            text(
                """
                SELECT COALESCE(SUM(ts.party_size * EXTRACT(EPOCH FROM (COALESCE(ts.departed_at, :en) - ts.seated_at)) / 3600.0), 0)
                FROM table_sessions ts
                WHERE ts.outlet_id = :oid
                  AND ts.seated_at >= :st AND ts.seated_at < :en
                  AND ts.party_size IS NOT NULL
                """
            ),
            {"oid": outlet_id, "st": start_utc, "en": end_utc},
        )
        or 0.0
    )
    avail_seat_hours = tot_seats * svc_hours
    util_pct = (100.0 * occ_seat_hours / avail_seat_hours) if avail_seat_hours > 0 else None

    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "metrics": {
            "total_booked_covers": _m("Total booked covers", int(bk["total_covers"] or 0), den=int(bk["total_bookings"] or 0), unit="covers"),
            "arrived_reservation_parties": _m("Arrived reservation parties", len(arrived_res), num=len(arrived_res), den=int(bk["total_bookings"] or 0), unit="parties"),
            "on_time_seating_pct": _m("On-time seating %", on_time_pct, num=on_time_num, den=on_time_den, unit="%"),
            "restaurant_delay_p50": _m("Restaurant delay (median)", percentile(delays, 50) if delays else None, den=len(delays), unit="min"),
            "restaurant_delay_p90": _m("Restaurant delay (p90)", percentile(delays, 90) if delays else None, den=len(delays), unit="min"),
            "restaurant_delay_p95": _m("Restaurant delay (p95)", percentile(delays, 95) if delays else None, den=len(delays), unit="min"),
            "walkin_wait_p50": _m("Walk-in wait (median)", percentile(walkin_waits, 50) if walkin_waits else None, den=len(walkin_waits), unit="min"),
            "walkin_wait_p90": _m("Walk-in wait (p90)", percentile(walkin_waits, 90) if walkin_waits else None, den=len(walkin_waits), unit="min"),
            "walkin_wait_p95": _m("Walk-in wait (p95)", percentile(walkin_waits, 95) if walkin_waits else None, den=len(walkin_waits), unit="min"),
            "queue_abandonment_pct": _m("Queue abandonment rate", (100.0 * q_abn / q_tot) if q_tot > 0 else None, num=q_abn, den=q_tot, unit="%"),
            "no_shows": _m("No-shows", no_shows, unit="parties"),
            "cancellations": _m("Cancellations", int(bk["cancelled_count"] or 0), unit="parties"),
            "arrived_but_left": _m("Arrived but left", arrived_left, unit="parties"),
            "unable_to_honour": _m("Unable to honour", unable_to_honour, unit="parties"),
            "eligible_skips": _m("Eligible skips", int(q["skips"] or 0), unit="events"),
            "seat_utilization_pct": _m("Seat utilization", util_pct, den=int(round(avail_seat_hours)) if avail_seat_hours > 0 else 0, unit="%"),
            "cleaning_turnaround_p50": _m("Cleaning turnaround (median)", percentile(clean_mins, 50) if clean_mins else None, den=len(clean_mins), unit="min"),
            "recommendation_acceptance_pct": _m("Reassignment acceptance rate", (100.0 * rr_acc / rr_dec) if rr_dec > 0 else None, num=rr_acc, den=rr_dec, unit="%"),
            "priority_overrides": _m("Queue priority overrides", overrides, unit="events"),
            "double_allocation_incidents": _m("System double-allocation incidents", double_allocs, unit="incidents"),
        },
    }


async def get_pilot_metrics_comparison(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    baseline_start: date | None = None,
    baseline_end: date | None = None,
    assisted_start: date | None = None,
    assisted_end: date | None = None,
) -> dict[str, Any]:
    """Compare Baseline vs Assisted pilot periods with explicit denominators and zero fake numbers."""
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        outlet = (
            await session.execute(
                text("SELECT code, name, timezone, pilot_mode, is_synthetic FROM outlets WHERE id = :oid"),
                {"oid": outlet_id},
            )
        ).mappings().one()
        tz_name = str(outlet["timezone"])

        # Auto-resolve from pilot_periods if caller omitted explicit dates
        if baseline_start is None or assisted_start is None:
            periods = (
                await session.execute(
                    text(
                        """
                        SELECT phase, start_date, end_date FROM pilot_periods
                        WHERE outlet_id = :oid ORDER BY start_date DESC
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
            for p in periods:
                if p["phase"] == "BASELINE" and baseline_start is None:
                    baseline_start, baseline_end = p["start_date"], p["end_date"]
                elif p["phase"] in {"ASSISTED", "LIVE"} and assisted_start is None:
                    assisted_start, assisted_end = p["start_date"], p["end_date"]

        base_data = (
            await _compute_pilot_window_metrics(
                session,
                outlet_id=outlet_id,
                start_date=baseline_start,
                end_date=baseline_end or baseline_start,
                tz_name=tz_name,
            )
            if baseline_start is not None
            else None
        )
        asst_data = (
            await _compute_pilot_window_metrics(
                session,
                outlet_id=outlet_id,
                start_date=assisted_start,
                end_date=assisted_end or assisted_start,
                tz_name=tz_name,
            )
            if assisted_start is not None
            else None
        )

    deltas: dict[str, float | None] = {}
    if base_data and asst_data:
        for k in base_data["metrics"]:
            bv = base_data["metrics"][k]["value"]
            av = asst_data["metrics"][k]["value"]
            if bv is not None and av is not None:
                deltas[k] = round(float(av) - float(bv), 1)
            else:
                deltas[k] = None

    return {
        "outlet_id": str(outlet_id),
        "outlet_code": outlet["code"],
        "pilot_mode": str(outlet["pilot_mode"]),
        "is_synthetic": bool(outlet["is_synthetic"]),
        "excluded_from_real_rollups": bool(outlet["is_synthetic"]),
        "timezone": tz_name,
        "baseline": base_data,
        "assisted": asst_data,
        "deltas": deltas,
    }
