from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.core.clock import Clock, effective_now_utc, format_local_12h, format_local_iso
from app.domain.operational_decisions import natural_table_key
from app.domain.planner import build_planning_window, evaluate_candidates
from app.domain.wait_estimator import estimate_wait_for_party
from app.services.booking_service import verify_staff_membership
from app.services.decision_service import preview_party_decision
from app.services.tx import Actor, load_outlet_snapshot


async def get_walkin_preview(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    party_size: int,
    required_features: list[str] | None = None,
    optional_preferences: list[str] | None = None,
    preferred_section: str | None = None,
    clock_override: Clock | None = None,
) -> dict[str, Any]:
    """Live walk-in & party-assignment calculator with plain-English explanations."""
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

        prior_rows = (
            await session.execute(
                text(
                    """
                    SELECT party_size, required_features, optional_preferences
                    FROM queue_entries
                    WHERE outlet_id = :oid AND state = 'WAITING'
                    ORDER BY joined_at, created_at, id
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        prior_parties = [
            (
                int(r["party_size"]),
                list(r["required_features"] or []),
                list(r["optional_preferences"] or []),
            )
            for r in prior_rows
        ]

    req = [f.strip().lower() for f in (required_features or []) if f.strip()]
    prefs = [p.strip().lower() for p in (optional_preferences or []) if p.strip()]
    if preferred_section and preferred_section.strip():
        prefs.append(preferred_section.strip().lower())

    imm_win = build_planning_window(now_utc, snapshot.policy)
    plan = evaluate_candidates(
        snapshot,
        party_size=party_size,
        window=imm_win,
        required_features=req,
        optional_preferences=prefs,
        immediate=True,
        check_service_hours=True,
    )
    est = estimate_wait_for_party(
        snapshot,
        party_size=party_size,
        required_features=req,
        optional_preferences=prefs,
        prior_parties=prior_parties,
    )

    sess_by_tid = {s.table_id: s for s in snapshot.live_sessions}
    compatible_singles: list[dict[str, Any]] = []
    compatible_combos: list[dict[str, Any]] = []
    blocked_tables: list[dict[str, Any]] = []

    for idx, cand in enumerate(plan.feasible):
        # Find next booking claim on any component table after this seating window
        next_start: datetime | None = None
        for tid in cand.table_ids:
            for cl in snapshot.claims:
                if cl.table_id == tid and cl.owner_type == "BOOKING" and cl.window.start_utc > now_utc:
                    if next_start is None or cl.window.start_utc < next_start:
                        next_start = cl.window.start_utc
        until_txt = (
            f"until {format_local_12h(next_start, tz_name)}"
            if next_start is not None
            else "for the rest of service"
        )
        prefix = "Recommended " if idx == 0 else ""
        label_str = " + ".join(cand.labels)
        reason_text = f"{prefix}{label_str} — seats {cand.effective_seats} and remains available {until_txt}."
        entry = {
            "kind": "COMBINATION" if cand.is_combination else "TABLE",
            "combination_id": str(cand.combination_id) if cand.combination_id else None,
            "table_ids": [str(t) for t in cand.table_ids],
            "labels": list(cand.labels),
            "label": label_str,
            "effective_seats": cand.effective_seats,
            "unused_seats": cand.unused_seats,
            "section_codes": list(cand.section_codes),
            "preference_misses": cand.preference_misses,
            "recommended": idx == 0,
            "explanation": reason_text,
        }
        if cand.is_combination:
            compatible_combos.append(entry)
        else:
            compatible_singles.append(entry)

    feasible_single_ids = {c.table_ids[0] for c in plan.feasible if len(c.table_ids) == 1}
    for tbl in sorted(snapshot.tables, key=lambda t: t.label):
        if not tbl.active or tbl.physical_table_id in feasible_single_ids:
            continue
        if tbl.seats < party_size:
            msg = f"{tbl.label} seats {tbl.seats}, which is too small for {party_size}."
        elif not set(req).issubset(tbl.verified_features):
            msg = f"{tbl.label} does not have verified access features for this request."
        elif tbl.physical_table_id in sess_by_tid:
            s_obj = sess_by_tid[tbl.physical_table_id]
            if s_obj.meal_stage == "CLEANING":
                msg = f"{tbl.label} requires cleaning before seating."
            else:
                msg = f"{tbl.label} is currently occupied ({s_obj.meal_stage.replace('_', ' ').lower()})."
        else:
            closure = next(
                (cl for cl in snapshot.closures if cl.table_id == tbl.physical_table_id and cl.window.overlaps(imm_win)),
                None,
            )
            claim = next(
                (c for c in snapshot.claims if c.table_id == tbl.physical_table_id and c.window.overlaps(imm_win)),
                None,
            )
            if closure is not None:
                msg = f"{tbl.label} is temporarily closed."
            elif claim is not None:
                mins = max(1, int((claim.window.start_utc - now_utc).total_seconds() // 60))
                if claim.owner_type == "BOOKING":
                    msg = f"{tbl.label} is unavailable because a reservation arrives in {mins} minutes."
                elif claim.owner_type == "OFFER":
                    msg = f"{tbl.label} is currently offered to a waiting party."
                else:
                    msg = f"{tbl.label} is temporarily held."
            else:
                msg = f"{tbl.label} is outside the remaining service window."
        blocked_tables.append(
            {"table_id": str(tbl.physical_table_id), "label": tbl.label, "reason": msg}
        )

    preview_queue_rows = [
        {
            "id": f"preview-prior-{idx}",
            "party_size": size,
            "required_features": list(req_f),
            "optional_preferences": list(prefs_f),
            "state": "WAITING",
            "joined_at": now_utc,
            "skip_count": 0,
            "skip_reasons": [],
        }
        for idx, (size, req_f, prefs_f) in enumerate(prior_parties)
    ]
    # Use synthetic earlier joined_at so a new walk-in is ranked behind the current queue.
    for row in preview_queue_rows:
        row["joined_at"] = now_utc.replace(microsecond=0)
        row["id"] = __import__("uuid").uuid4()
    decision = preview_party_decision(
        snapshot,
        party_size=party_size,
        required_features=req,
        optional_preferences=prefs,
        queue_rows=preview_queue_rows,
        now=now_utc,
    )
    rec_raw = decision.get("recommended_table_labels") or []
    rec_labels = tuple(str(label) for label in rec_raw) if isinstance(rec_raw, list) else ()
    for bucket in (compatible_singles, compatible_combos):
        for entry in bucket:
            raw_labels = entry.get("labels") or []
            labels = tuple(str(label) for label in raw_labels) if isinstance(raw_labels, list) else ()
            is_recommended = bool(rec_labels) and labels == rec_labels
            entry["recommended"] = is_recommended
            prefix = "Recommended " if is_recommended else ""
            explanation = str(entry.get("explanation") or "")
            until_txt = explanation.split("remains available ", 1)[-1]
            entry["explanation"] = (
                f"{prefix}{entry['label']} — seats {entry['effective_seats']} and remains available {until_txt}"
            )
        bucket.sort(key=lambda item: (not bool(item["recommended"]), natural_table_key(str(item["label"]))))
    return {
        "outlet_code": str(outlet["code"]),
        "as_of": format_local_iso(now_utc, tz_name),
        "party_size": party_size,
        "can_seat_now": len(plan.feasible) > 0,
        "queue_allows_immediate": bool(decision.get("eligible_now")),
        "outside_service_hours": plan.review_reason == "OUTSIDE_SERVICE_HOURS",
        "dining_minutes": snapshot.policy.dining_minutes,
        "reset_minutes": snapshot.policy.reset_minutes,
        "wait_estimate": {
            "action": decision.get("action") or est.action,
            "range_low_minutes": decision.get("wait_low_minutes", est.range_low_minutes),
            "range_high_minutes": decision.get("wait_high_minutes", est.range_high_minutes),
            "estimate_status": decision.get("estimate_status") or est.estimate_status,
            "explanation": decision.get("explanation")
            or decision.get("plain_language_summary")
            or est.explanation,
        },
        "compatible_tables": compatible_singles,
        "compatible_combinations": compatible_combos,
        "blocked_tables": blocked_tables,
        "queue_decision": decision,
    }


async def get_reservations_and_timeline(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    service_date: date | None = None,
    status_filter: str | None = None,
    source_filter: str | None = None,
    section_filter: str | None = None,
    min_party_size: int | None = None,
    required_feature: str | None = None,
    clock_override: Clock | None = None,
) -> dict[str, Any]:
    """Staff reservations list + 15-minute horizontal table utilization timeline."""
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        member = await verify_staff_membership(session, actor, outlet_id, min_role="host")
        outlet = (
            await session.execute(
                text(
                    """
                    SELECT o.id, o.code, o.name, o.timezone, s.revision, s.demo_clock_utc
                    FROM outlets o JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().one()
        tz_name = str(outlet["timezone"])
        tz = ZoneInfo(tz_name)
        now_utc = effective_now_utc(outlet["demo_clock_utc"], override=clock_override)
        target_date = service_date or now_utc.astimezone(tz).date()
        late_grace_raw = await session.scalar(
            text(
                """
                SELECT late_grace_minutes FROM policies
                WHERE outlet_id = :oid
                ORDER BY version DESC
                LIMIT 1
                """
            ),
            {"oid": outlet_id},
        )
        late_grace_minutes = int(late_grace_raw) if late_grace_raw is not None else 10

        svc = (
            await session.execute(
                text(
                    """
                    SELECT opens_at_utc, closes_at_utc, name, is_closed
                    FROM services
                    WHERE outlet_id = :oid AND service_date = :sdate
                    ORDER BY opens_at_utc LIMIT 1
                    """
                ),
                {"oid": outlet_id, "sdate": target_date},
            )
        ).mappings().first()
        if svc is not None:
            win_start = svc["opens_at_utc"].astimezone(UTC)
            win_end = svc["closes_at_utc"].astimezone(UTC)
            shift_name = str(svc["name"])
        else:
            win_start = datetime(target_date.year, target_date.month, target_date.day, 18, 0, tzinfo=tz).astimezone(UTC)
            win_end = datetime(target_date.year, target_date.month, target_date.day, 23, 0, tzinfo=tz).astimezone(UTC)
            shift_name = "Dinner"

        # Build 15-minute slot headers
        slots: list[dict[str, str]] = []
        cursor = win_start
        while cursor < win_end:
            slots.append(
                {
                    "start_utc": cursor.isoformat(),
                    "label": format_local_12h(cursor, tz_name),
                }
            )
            cursor += timedelta(minutes=15)

        floor_id = await session.scalar(
            text("SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'PUBLISHED' LIMIT 1"),
            {"oid": outlet_id},
        )
        tables_rows: list[Any] = []
        if floor_id is not None:
            tables_rows = list(
                (
                    await session.execute(
                        text(
                            """
                            SELECT t.physical_table_id, t.label, t.seats, s.code AS section_code, s.name AS section_name
                            FROM tables t
                            JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                            WHERE t.outlet_id = :oid AND t.floor_version_id = :fid AND t.active = true
                            ORDER BY s.sort_order, t.label
                            """
                        ),
                        {"oid": outlet_id, "fid": floor_id},
                    )
                ).mappings().all()
            )

        # Filter tables by section if provided
        if section_filter:
            tables_rows = [r for r in tables_rows if r["section_code"] == section_filter.upper()]
        tables_rows.sort(key=lambda r: (str(r["section_code"]), natural_table_key(str(r["label"]))))
        pid_to_label = {str(r["physical_table_id"]): str(r["label"]) for r in tables_rows}

        # Claims & closures for timeline blocks
        claims_rows = (
            await session.execute(
                text(
                    """
                    SELECT c.table_id, c.owner_type, c.owner_id,
                           lower(c.window_utc) AS start_utc, upper(c.window_utc) AS end_utc,
                           b.reference_code, b.guest_display_name, b.party_size, b.status AS booking_status
                    FROM claims c
                    LEFT JOIN bookings b
                      ON c.owner_type IN ('BOOKING', 'HOLD')
                     AND b.outlet_id = c.outlet_id AND b.id = c.owner_id
                    WHERE c.outlet_id = :oid AND c.active = true
                      AND c.window_utc && tstzrange(:ws, :we, '[)')
                    """
                ),
                {"oid": outlet_id, "ws": win_start, "we": win_end},
            )
        ).mappings().all()

        closures_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, table_id, closure_type, reason,
                           lower(window_utc) AS start_utc, upper(window_utc) AS end_utc
                    FROM closures
                    WHERE outlet_id = :oid AND active = true
                      AND window_utc && tstzrange(:ws, :we, '[)')
                    """
                ),
                {"oid": outlet_id, "ws": win_start, "we": win_end},
            )
        ).mappings().all()

        sessions_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, table_id, party_size, meal_stage, seated_at, departed_at, expected_ready_high_utc
                    FROM table_sessions
                    WHERE outlet_id = :oid AND reset_at IS NULL
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        sess_by_tid = {str(r["table_id"]): r for r in sessions_rows}

        timeline_rows: list[dict[str, Any]] = []
        for tr in tables_rows:
            tid_s = str(tr["physical_table_id"])
            blocks: list[dict[str, Any]] = []
            for cr in claims_rows:
                if str(cr["table_id"]) != tid_s:
                    continue
                btype = str(cr["owner_type"])
                sess_obj = sess_by_tid.get(tid_s)
                if btype == "VISIT" and sess_obj and sess_obj["meal_stage"] == "CLEANING":
                    btype = "CLEANING"
                blocks.append(
                    {
                        "type": btype,
                        "owner_id": str(cr["owner_id"]),
                        "label": (
                            f"{cr['guest_display_name']} ({cr['party_size']})"
                            if cr["guest_display_name"]
                            else (
                                "Cleaning"
                                if btype == "CLEANING"
                                else (f"Active ({sess_obj['party_size']})" if btype == "VISIT" and sess_obj else btype.title())
                            )
                        ),
                        "reference_code": cr["reference_code"],
                        "start_utc": cr["start_utc"].astimezone(UTC).isoformat(),
                        "end_utc": cr["end_utc"].astimezone(UTC).isoformat(),
                        "start_label": format_local_12h(cr["start_utc"], tz_name),
                        "end_label": format_local_12h(cr["end_utc"], tz_name),
                    }
                )
            for cl in closures_rows:
                if str(cl["table_id"]) != tid_s:
                    continue
                blocks.append(
                    {
                        "type": "CLOSURE",
                        "owner_id": str(cl["id"]),
                        "label": f"Closed: {cl['reason']}",
                        "reference_code": None,
                        "start_utc": cl["start_utc"].astimezone(UTC).isoformat(),
                        "end_utc": cl["end_utc"].astimezone(UTC).isoformat(),
                        "start_label": format_local_12h(cl["start_utc"], tz_name),
                        "end_label": format_local_12h(cl["end_utc"], tz_name),
                    }
                )
            timeline_rows.append(
                {
                    "table_id": tid_s,
                    "label": str(tr["label"]),
                    "seats": int(tr["seats"]),
                    "section_code": str(tr["section_code"]),
                    "section_name": str(tr["section_name"]),
                    "blocks": blocks,
                }
            )

        # Full reservation list with authorized contact details (manager/owner/host)
        b_rows = (
            await session.execute(
                text(
                    """
                    SELECT b.*, c.contact_value
                    FROM bookings b
                    LEFT JOIN contacts c ON c.outlet_id = b.outlet_id AND c.id = b.contact_id
                    WHERE b.outlet_id = :oid AND b.service_date = :sdate
                    ORDER BY b.scheduled_start_utc, b.reference_code
                    """
                ),
                {"oid": outlet_id, "sdate": target_date},
            )
        ).mappings().all()

        assigned_map: dict[str, list[str]] = {}
        for cr in claims_rows:
            if cr["owner_type"] in {"BOOKING", "HOLD"}:
                lbl = pid_to_label.get(str(cr["table_id"]))
                if lbl:
                    assigned_map.setdefault(str(cr["owner_id"]), []).append(lbl)

        can_see_contact = member["role"] in {"host", "manager", "owner"}
        reservations: list[dict[str, Any]] = []
        for br in b_rows:
            if status_filter and status_filter.upper() != "ALL" and br["status"] != status_filter.upper():
                continue
            if source_filter and source_filter.upper() != "ALL" and br["source"] != source_filter.upper():
                continue
            if min_party_size is not None and int(br["party_size"]) < min_party_size:
                continue
            req_list = list(br["required_features"] or [])
            if required_feature and required_feature.lower() not in req_list:
                continue
            sched = br["scheduled_start_utc"].astimezone(UTC)
            late_min = max(0, int((now_utc - sched).total_seconds() // 60))
            reservations.append(
                {
                    "id": str(br["id"]),
                    "reference_code": br["reference_code"],
                    "guest_display_name": br["guest_display_name"],
                    "party_size": int(br["party_size"]),
                    "source": br["source"],
                    "status": br["status"],
                    "scheduled_start_utc": sched.isoformat(),
                    "scheduled_end_utc": br["scheduled_end_utc"].astimezone(UTC).isoformat(),
                    "local_time_label": format_local_12h(sched, tz_name),
                    "required_features": req_list,
                    "optional_preferences": list(br["optional_preferences"] or []),
                    "service_notes": br["service_notes"] if br["notes_deleted_at"] is None else None,
                    "contact_value": br["contact_value"] if can_see_contact else None,
                    "assigned_table_labels": sorted(set(assigned_map.get(str(br["id"]), []))),
                    "late_minutes": late_min,
                    "version": int(br["version"]),
                }
            )

    return {
        "outlet_code": str(outlet["code"]),
        "service_date": target_date.isoformat(),
        "shift_name": shift_name,
        "late_grace_minutes": late_grace_minutes,
        "window_start_utc": win_start.isoformat(),
        "window_end_utc": win_end.isoformat(),
        "now_utc": now_utc.isoformat(),
        "slots": slots,
        "reservations": reservations,
        "timeline": timeline_rows,
    }
