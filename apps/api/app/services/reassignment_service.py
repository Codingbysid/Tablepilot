"""R8 Command Centre, Reassignment Recommendation Service, Alert States & End-of-Service Ledger."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.adapters.sse import notify_outlet_revision
from app.core.clock import effective_now_utc, format_local_12h
from app.core.errors import AppError
from app.domain.planner import OutletSnapshot, TimeInterval
from app.domain.reassignment_optimizer import solve_reassignments
from app.domain.reservation_risk import (
    BookingRiskAssessment,
    HistoricalDurationSample,
    TableReadiness,
    UpcomingBookingSpec,
    assess_reservation_risks,
    compute_table_readiness,
)
from app.services.booking_service import verify_staff_membership
from app.services.pilot_mode_service import is_shadow_mode
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    assert_booking_version,
    execute_capacity_command,
    load_outlet_snapshot,
    record_event,
)

RECOMMENDATION_TTL_MINUTES = 5
VALID_ALERT_ACTIONS = frozenset({"acknowledge", "snooze", "assign", "resolve", "reopen"})


async def _load_risk_inputs(
    session: AsyncSession,
    outlet_id: UUID,
    snapshot: OutletSnapshot,
    *,
    horizon_minutes: int = 120,
) -> tuple[
    list[UpcomingBookingSpec],
    dict[UUID, datetime],
    dict[UUID, int],
    list[HistoricalDurationSample],
]:
    now = snapshot.as_of_utc
    horizon_end = now + timedelta(minutes=horizon_minutes)
    lower_bound = now - timedelta(minutes=snapshot.policy.late_grace_minutes + 45)

    tbl_by_id = {t.physical_table_id: t for t in snapshot.tables}
    claims_by_alloc: dict[UUID, list[UUID]] = {}
    for c in snapshot.claims:
        claims_by_alloc.setdefault(c.allocation_id, []).append(c.table_id)

    booking_rows = (
        await session.execute(
            text(
                """
                SELECT id, reference_code, guest_display_name, party_size, status,
                       scheduled_start_utc, scheduled_end_utc, active_allocation_id,
                       required_features, optional_preferences, checked_in_at, version
                FROM bookings
                WHERE outlet_id = :oid
                  AND status IN ('CONFIRMED', 'CHECKED_IN')
                  AND scheduled_start_utc >= :lo
                  AND scheduled_start_utc <= :hi
                ORDER BY scheduled_start_utc ASC, reference_code ASC
                """
            ),
            {"oid": outlet_id, "lo": lower_bound, "hi": horizon_end},
        )
    ).mappings().all()

    bookings: list[UpcomingBookingSpec] = []
    for r in booking_rows:
        aid = r["active_allocation_id"]
        tids = tuple(claims_by_alloc.get(aid, [])) if aid is not None else ()
        # If no claim matched (e.g. closed table or orphaned), keep empty
        labels = tuple(tbl_by_id[tid].label for tid in tids if tid in tbl_by_id)
        combo_id: UUID | None = None
        if len(tids) > 1:
            tset = set(tids)
            for combo in snapshot.combinations:
                if set(combo.member_table_ids) == tset:
                    combo_id = combo.combination_id
                    break
        bookings.append(
            UpcomingBookingSpec(
                booking_id=r["id"],
                reference_code=r["reference_code"],
                guest_display_name=r["guest_display_name"],
                party_size=int(r["party_size"]),
                status=r["status"],
                scheduled_start_utc=r["scheduled_start_utc"].astimezone(UTC),
                scheduled_end_utc=r["scheduled_end_utc"].astimezone(UTC),
                assigned_table_ids=tids,
                assigned_labels=labels,
                active_allocation_id=aid,
                required_features=frozenset(r["required_features"] or []),
                optional_preferences=frozenset(r["optional_preferences"] or []),
                checked_in_at=r["checked_in_at"].astimezone(UTC) if r["checked_in_at"] else None,
                version=int(r["version"]),
                combination_id=combo_id,
            )
        )

    # Live session start times & party sizes
    sess_rows = (
        await session.execute(
            text(
                """
                SELECT table_id, seated_at, party_size
                FROM table_sessions
                WHERE outlet_id = :oid AND reset_at IS NULL
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    started_map = {r["table_id"]: r["seated_at"].astimezone(UTC) for r in sess_rows if r["seated_at"]}
    ps_map = {r["table_id"]: int(r["party_size"]) for r in sess_rows if r["party_size"] is not None}

    # Historical completed visit durations (visit-deduplicated, excludes cleaning & incomplete transfers, strictly <= now)
    hist_rows = (
        await session.execute(
            text(
                """
                SELECT
                    COALESCE(ts.visit_id, ts.id) AS distinct_visit_id,
                    MAX(COALESCE(v.party_size, ts.party_size)) AS party_size,
                    MIN(COALESCE(v.seated_at, ts.seated_at)) AS seated_at,
                    MAX(COALESCE(v.departed_at, ts.departed_at)) AS departed_at
                FROM table_sessions ts
                LEFT JOIN visits v
                  ON v.outlet_id = ts.outlet_id AND v.id = ts.visit_id
                WHERE ts.outlet_id = :oid
                  AND COALESCE(v.seated_at, ts.seated_at) IS NOT NULL
                GROUP BY COALESCE(ts.visit_id, ts.id)
                HAVING BOOL_AND(ts.departed_at IS NOT NULL)
                   AND MAX(COALESCE(v.departed_at, ts.departed_at)) <= :as_of
                   AND MAX(COALESCE(v.departed_at, ts.departed_at)) > MIN(COALESCE(v.seated_at, ts.seated_at))
                ORDER BY MAX(COALESCE(v.departed_at, ts.departed_at)) DESC
                LIMIT 500
                """
            ),
            {"oid": outlet_id, "as_of": now},
        )
    ).mappings().all()
    samples = [
        HistoricalDurationSample(
            duration_minutes=int((r["departed_at"] - r["seated_at"]).total_seconds() // 60),
            party_size=int(r["party_size"] or 4),
            censored=False,
            completed_at=r["departed_at"].astimezone(UTC),
        )
        for r in hist_rows
    ]
    return bookings, started_map, ps_map, samples


def _serialize_assessment(a: BookingRiskAssessment, tz_name: str) -> dict[str, Any]:
    return {
        "booking_id": str(a.booking_id),
        "reference_code": a.reference_code,
        "guest_display_name": a.guest_display_name,
        "party_size": a.party_size,
        "status": a.status,
        "scheduled_start_utc": a.scheduled_start_utc.isoformat(),
        "scheduled_label": format_local_12h(a.scheduled_start_utc, tz_name),
        "assigned_table_ids": [str(x) for x in a.assigned_table_ids],
        "assigned_labels": list(a.assigned_labels),
        "assigned_table_risk": a.assigned_table_risk,
        "fulfilment_risk": a.fulfilment_risk,
        "risk_level": a.risk_level,
        "expected_delay_minutes": a.expected_delay_minutes,
        "worst_case_delay_minutes": a.worst_case_delay_minutes,
        "assigned_earliest_ready_utc": (
            a.assigned_earliest_ready_utc.isoformat() if a.assigned_earliest_ready_utc else None
        ),
        "assigned_median_ready_utc": (
            a.assigned_median_ready_utc.isoformat() if a.assigned_median_ready_utc else None
        ),
        "assigned_median_ready_label": (
            format_local_12h(a.assigned_median_ready_utc, tz_name)
            if a.assigned_median_ready_utc
            else None
        ),
        "assigned_conservative_ready_utc": (
            a.assigned_conservative_ready_utc.isoformat()
            if a.assigned_conservative_ready_utc
            else None
        ),
        "has_feasible_alternative": a.has_feasible_alternative,
        "evidence_mode": a.evidence_mode,
        "sample_size": a.sample_size,
        "explanation": a.explanation,
        "version": a.version,
    }


def _serialize_recommendation_row(r: Any) -> dict[str, Any]:
    return {
        "id": str(r["id"]),
        "input_revision": int(r["input_revision"]),
        "trigger_booking_id": str(r["trigger_booking_id"]),
        "booking_versions": dict(r["booking_versions"] or {}),
        "proposed_moves": list(r["proposed_moves"] or []),
        "affected_queue_ids": list(r["affected_queue_ids"] or []),
        "delay_before_minutes": int(r["delay_before_minutes"]),
        "delay_after_minutes": int(r["delay_after_minutes"]),
        "estimated_delay_reduction_minutes": int(r["estimated_delay_reduction_minutes"]),
        "evidence_mode": r["evidence_mode"],
        "risk_level": r["risk_level"],
        "explanation": r["explanation"],
        "required_role": r["required_role"],
        "status": r["status"],
        "expires_at": r["expires_at"].astimezone(UTC).isoformat(),
        "decided_by": r["decided_by"],
        "decided_at": r["decided_at"].astimezone(UTC).isoformat() if r["decided_at"] else None,
        "decision_note": r["decision_note"],
        "created_at": r["created_at"].astimezone(UTC).isoformat(),
    }


async def evaluate_reassignments_in_tx(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    now_utc: datetime,
    horizon_minutes: int = 120,
) -> tuple[list[BookingRiskAssessment], dict[UUID, TableReadiness], list[dict[str, Any]]]:
    """Evaluate R8.1 risks + R8.2 proposals and persist fresh PENDING recommendations."""
    snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=now_utc)
    bookings, started_map, ps_map, samples = await _load_risk_inputs(
        session, outlet_id, snapshot, horizon_minutes=horizon_minutes
    )
    readiness = compute_table_readiness(
        snapshot,
        historical_samples=samples,
        session_started_at=started_map,
        session_party_sizes=ps_map,
        horizon_minutes=horizon_minutes,
    )
    assessments = assess_reservation_risks(
        snapshot, bookings, readiness, horizon_minutes=horizon_minutes
    )
    proposals = solve_reassignments(snapshot, bookings, assessments, readiness, budget_ms=25.0)

    # Mark expired pending recs first
    await session.execute(
        text(
            """
            UPDATE reassignment_recommendations
            SET status = 'EXPIRED', updated_at = :now
            WHERE outlet_id = :oid AND status = 'PENDING' AND expires_at <= :now
            """
        ),
        {"oid": outlet_id, "now": now_utc},
    )

    expires_at = now_utc + timedelta(minutes=RECOMMENDATION_TTL_MINUTES)
    persisted: list[dict[str, Any]] = []
    for p in proposals:
        if not p.feasible:
            continue
        # Supersede prior pending proposals for the same trigger booking
        await session.execute(
            text(
                """
                UPDATE reassignment_recommendations
                SET status = 'SUPERSEDED', updated_at = :now
                WHERE outlet_id = :oid
                  AND trigger_booking_id = :bid
                  AND status = 'PENDING'
                """
            ),
            {"oid": outlet_id, "bid": p.trigger_booking_id, "now": now_utc},
        )
        rec_id = uuid4()
        b_versions = {str(k): int(v) for k, v in p.booking_versions.items()}
        moves_json = [m.to_dict() for m in p.moves]
        # DB risk_level check allows WATCH, AT_RISK, CRITICAL, BLOCKED
        risk_lv = p.risk_level if p.risk_level in {"WATCH", "AT_RISK", "CRITICAL", "BLOCKED"} else "AT_RISK"
        await session.execute(
            text(
                """
                INSERT INTO reassignment_recommendations (
                    id, outlet_id, input_revision, trigger_booking_id,
                    booking_versions, proposed_moves, affected_queue_ids,
                    delay_before_minutes, delay_after_minutes,
                    estimated_delay_reduction_minutes, evidence_mode,
                    risk_level, explanation, required_role, status,
                    expires_at, created_at, updated_at
                ) VALUES (
                    :id, :oid, :rev, :tbid,
                    CAST(:bvers AS jsonb), CAST(:moves AS jsonb), '[]'::jsonb,
                    :dbefore, :dafter, :dred, :emode,
                    :rlv, :expl, :role, 'PENDING',
                    :exp, :now, :now
                )
                """
            ),
            {
                "id": rec_id,
                "oid": outlet_id,
                "rev": snapshot.revision,
                "tbid": p.trigger_booking_id,
                "bvers": json.dumps(b_versions),
                "moves": json.dumps(moves_json),
                "dbefore": p.delay_before_minutes,
                "dafter": p.delay_after_minutes,
                "dred": p.estimated_delay_reduction_minutes,
                "emode": p.evidence_mode,
                "rlv": risk_lv,
                "expl": p.explanation,
                "role": p.required_role,
                "exp": expires_at,
                "now": now_utc,
            },
        )
        persisted.append(
            {
                "id": str(rec_id),
                "input_revision": snapshot.revision,
                "trigger_booking_id": str(p.trigger_booking_id),
                "booking_versions": b_versions,
                "proposed_moves": moves_json,
                "affected_queue_ids": [],
                "delay_before_minutes": p.delay_before_minutes,
                "delay_after_minutes": p.delay_after_minutes,
                "estimated_delay_reduction_minutes": p.estimated_delay_reduction_minutes,
                "evidence_mode": p.evidence_mode,
                "risk_level": risk_lv,
                "explanation": p.explanation,
                "required_role": p.required_role,
                "status": "PENDING",
                "expires_at": expires_at.isoformat(),
                "strategy": p.strategy,
                "feasible": True,
                "guidance": p.guidance,
            }
        )

    return assessments, readiness, persisted


async def evaluate_reassignments(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    horizon_minutes: int = 120,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        row = (
            await session.execute(
                text(
                    """
                    SELECT o.timezone, s.demo_clock_utc, s.revision
                    FROM outlets o
                    JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")
        now_utc = effective_now_utc(row["demo_clock_utc"])
        assessments, _, recs = await evaluate_reassignments_in_tx(
            session, outlet_id=outlet_id, now_utc=now_utc, horizon_minutes=horizon_minutes
        )
        tz_name = str(row["timezone"])
    return {
        "as_of_utc": now_utc.isoformat(),
        "assessments": [_serialize_assessment(a, tz_name) for a in assessments],
        "recommendations": recs,
    }


async def _compute_end_of_service_summary(
    session: AsyncSession,
    outlet_id: UUID,
    tz_name: str,
    now_utc: datetime,
) -> dict[str, Any]:
    local_dt = now_utc.astimezone(ZoneInfo(tz_name))
    service_date = local_dt.date()
    shift_name = "Dinner" if local_dt.hour >= 16 else "Lunch"

    waiting_rows = (
        await session.execute(
            text(
                """
                SELECT id, reference_code, guest_display_name, party_size, state, joined_at
                FROM queue_entries
                WHERE outlet_id = :oid AND state IN ('WAITING', 'OFFERED')
                ORDER BY joined_at ASC
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()

    open_bookings = (
        await session.execute(
            text(
                """
                SELECT id, reference_code, guest_display_name, party_size, status, scheduled_start_utc
                FROM bookings
                WHERE outlet_id = :oid AND status IN ('CONFIRMED', 'CHECKED_IN', 'NEEDS_REVIEW')
                ORDER BY scheduled_start_utc ASC
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()

    late_bookings = [
        r
        for r in open_bookings
        if r["status"] == "CONFIRMED" and r["scheduled_start_utc"].astimezone(UTC) < now_utc
    ]

    live_tables = (
        await session.execute(
            text(
                """
                SELECT ts.id, pt.label, ts.party_size, ts.meal_stage, ts.departed_at, ts.seated_at
                FROM table_sessions ts
                JOIN physical_tables pt ON pt.outlet_id = ts.outlet_id AND pt.id = ts.table_id
                WHERE ts.outlet_id = :oid AND ts.reset_at IS NULL
                ORDER BY pt.label ASC
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    occupied_tables = [r for r in live_tables if r["departed_at"] is None]
    cleaning_tables = [r for r in live_tables if r["departed_at"] is not None]

    active_offers = int(
        await session.scalar(
            text(
                """
                SELECT count(*) FROM offers
                WHERE outlet_id = :oid AND status IN ('ACTIVE', 'ACKNOWLEDGED')
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )

    ext_conflicts = int(
        await session.scalar(
            text(
                """
                SELECT count(*) FROM external_commitments
                WHERE outlet_id = :oid AND status = 'CONFLICT'
                """
            ),
            {"oid": outlet_id},
        )
        or 0
    )

    total_open = (
        len(waiting_rows)
        + len(open_bookings)
        + len(occupied_tables)
        + len(cleaning_tables)
        + active_offers
        + ext_conflicts
    )
    return {
        "service_date": service_date.isoformat(),
        "shift_name": shift_name,
        "as_of_utc": now_utc.isoformat(),
        "ready_to_close": total_open == 0,
        "counts": {
            "waiting_parties": len(waiting_rows),
            "unresolved_reservations": len(open_bookings),
            "late_arrivals": len(late_bookings),
            "active_offers": active_offers,
            "occupied_tables": len(occupied_tables),
            "cleaning_tables": len(cleaning_tables),
            "external_conflicts": ext_conflicts,
        },
        "items": {
            "waiting_parties": [
                {
                    "id": str(r["id"]),
                    "reference_code": r["reference_code"],
                    "guest_display_name": r["guest_display_name"],
                    "party_size": int(r["party_size"]),
                    "state": r["state"],
                }
                for r in waiting_rows
            ],
            "unresolved_reservations": [
                {
                    "id": str(r["id"]),
                    "reference_code": r["reference_code"],
                    "guest_display_name": r["guest_display_name"],
                    "party_size": int(r["party_size"]),
                    "status": r["status"],
                    "scheduled_label": format_local_12h(r["scheduled_start_utc"], tz_name),
                    "is_late": r["status"] == "CONFIRMED"
                    and r["scheduled_start_utc"].astimezone(UTC) < now_utc,
                }
                for r in open_bookings
            ],
            "occupied_tables": [
                {"table_label": r["label"], "party_size": int(r["party_size"] or 0), "meal_stage": r["meal_stage"]}
                for r in occupied_tables
            ],
            "cleaning_tables": [{"table_label": r["label"]} for r in cleaning_tables],
        },
    }


async def get_command_centre(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    horizon_minutes: int = 120,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="server")
        meta = (
            await session.execute(
                text(
                    """
                    SELECT o.timezone, o.pilot_mode, o.is_synthetic, s.demo_clock_utc, s.revision
                    FROM outlets o
                    JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if meta is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")
        tz_name = str(meta["timezone"])
        now_utc = effective_now_utc(meta["demo_clock_utc"])
        snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=now_utc)
        bookings, started_map, ps_map, samples = await _load_risk_inputs(
            session, outlet_id, snapshot, horizon_minutes=horizon_minutes
        )
        readiness = compute_table_readiness(
            snapshot,
            historical_samples=samples,
            session_started_at=started_map,
            session_party_sizes=ps_map,
            horizon_minutes=horizon_minutes,
        )
        assessments = assess_reservation_risks(
            snapshot, bookings, readiness, horizon_minutes=horizon_minutes
        )

        # Active pending recommendations
        rec_rows = (
            await session.execute(
                text(
                    """
                    SELECT *
                    FROM reassignment_recommendations
                    WHERE outlet_id = :oid
                      AND status = 'PENDING'
                      AND expires_at > :now
                    ORDER BY created_at DESC
                    """
                ),
                {"oid": outlet_id, "now": now_utc},
            )
        ).mappings().all()

        # Alert states
        state_rows = (
            await session.execute(
                text(
                    """
                    SELECT alert_key, status, assigned_to_user_id, snoozed_until_utc,
                           acknowledged_by, acknowledged_at, resolved_by, resolved_at, note
                    FROM alert_states
                    WHERE outlet_id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        state_by_key = {str(r["alert_key"]): r for r in state_rows}

        # Build deduplicated smart alerts from live operational truth
        raw_alerts: list[dict[str, Any]] = []
        for a in assessments:
            if a.risk_level in {"BLOCKED", "CRITICAL", "AT_RISK"}:
                key = f"risk:{a.booking_id}"
                raw_alerts.append(
                    {
                        "alert_key": key,
                        "category": "RESERVATION_RISK",
                        "severity": "critical" if a.risk_level in {"BLOCKED", "CRITICAL"} else "warning",
                        "title": f"{a.guest_display_name} ({a.reference_code}) · {a.risk_level.replace('_', ' ')}",
                        "message": a.explanation,
                        "entity_type": "BOOKING",
                        "entity_id": str(a.booking_id),
                        "condition_active": True,
                    }
                )
        for sess in snapshot.live_sessions:
            if sess.overrun_flagged and sess.departed_at is None:
                tbl = next((t for t in snapshot.tables if t.physical_table_id == sess.table_id), None)
                lbl = tbl.label if tbl else "Table"
                key = f"overrun:{sess.table_id}"
                raw_alerts.append(
                    {
                        "alert_key": key,
                        "category": "OVERRUN",
                        "severity": "warning",
                        "title": f"{lbl} running over",
                        "message": f"{lbl} ({sess.meal_stage.lower().replace('_', ' ')}) is past expected turn time.",
                        "entity_type": "TABLE",
                        "entity_id": str(sess.table_id),
                        "condition_active": True,
                    }
                )

        smart_alerts: list[dict[str, Any]] = []
        for al in raw_alerts:
            st = state_by_key.get(al["alert_key"])
            snoozed_until = st["snoozed_until_utc"].astimezone(UTC) if st and st["snoozed_until_utc"] else None
            snoozed_active = bool(snoozed_until and snoozed_until > now_utc)
            smart_alerts.append(
                {
                    **al,
                    "state": str(st["status"]) if st else "OPEN",
                    "assigned_to_user_id": st["assigned_to_user_id"] if st else None,
                    "acknowledged_by": st["acknowledged_by"] if st else None,
                    "acknowledged_at": (
                        st["acknowledged_at"].astimezone(UTC).isoformat()
                        if st and st["acknowledged_at"]
                        else None
                    ),
                    "snoozed_until_utc": snoozed_until.isoformat() if snoozed_until else None,
                    "is_snoozed": snoozed_active,
                    "note": st["note"] if st else None,
                }
            )

        # Actionable priority queue buckets (STRICTLY NON-DOUBLE-COUNTED)
        seen_ids: set[str] = set()
        needs_action: list[dict[str, Any]] = []
        arrived_waiting: list[dict[str, Any]] = []
        at_risk: list[dict[str, Any]] = []
        arriving_soon: list[dict[str, Any]] = []
        waiting_walkins: list[dict[str, Any]] = []

        risk_by_bid = {a.booking_id: a for a in assessments}

        # 1. NEEDS_REVIEW bookings -> Needs Action
        review_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, reference_code, guest_display_name, party_size, status,
                           scheduled_start_utc, review_reason
                    FROM bookings
                    WHERE outlet_id = :oid AND status = 'NEEDS_REVIEW'
                    ORDER BY scheduled_start_utc ASC
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        for r in review_rows:
            bid_s = str(r["id"])
            seen_ids.add(f"bk:{bid_s}")
            needs_action.append(
                {
                    "id": bid_s,
                    "kind": "BOOKING",
                    "reference_code": r["reference_code"],
                    "guest_display_name": r["guest_display_name"],
                    "party_size": int(r["party_size"]),
                    "status": "NEEDS_REVIEW",
                    "reason": r["review_reason"] or "Needs staff review",
                    "scheduled_label": format_local_12h(r["scheduled_start_utc"], tz_name),
                }
            )

        # 2. Checked-in bookings -> Arrived & Waiting
        for b in bookings:
            if b.status == "CHECKED_IN":
                key_s = f"bk:{b.booking_id}"
                if key_s in seen_ids:
                    continue
                seen_ids.add(key_s)
                ra = risk_by_bid.get(b.booking_id)
                arrived_waiting.append(
                    {
                        "id": str(b.booking_id),
                        "kind": "BOOKING",
                        "reference_code": b.reference_code,
                        "guest_display_name": b.guest_display_name,
                        "party_size": b.party_size,
                        "status": b.status,
                        "risk_level": ra.risk_level if ra else "SAFE",
                        "table_labels": list(b.assigned_labels),
                        "scheduled_label": format_local_12h(b.scheduled_start_utc, tz_name),
                    }
                )

        # 3. At-Risk / Critical / Blocked upcoming confirmed bookings -> At Risk
        for a in assessments:
            key_s = f"bk:{a.booking_id}"
            if key_s in seen_ids:
                continue
            if a.risk_level in {"BLOCKED", "CRITICAL", "AT_RISK"}:
                seen_ids.add(key_s)
                at_risk.append(
                    {
                        "id": str(a.booking_id),
                        "kind": "BOOKING",
                        "reference_code": a.reference_code,
                        "guest_display_name": a.guest_display_name,
                        "party_size": a.party_size,
                        "status": a.status,
                        "risk_level": a.risk_level,
                        "expected_delay_minutes": a.expected_delay_minutes,
                        "table_labels": list(a.assigned_labels),
                        "scheduled_label": format_local_12h(a.scheduled_start_utc, tz_name),
                    }
                )

        # 4. Remaining confirmed bookings -> Arriving Soon
        for b in bookings:
            key_s = f"bk:{b.booking_id}"
            if key_s in seen_ids:
                continue
            seen_ids.add(key_s)
            ra = risk_by_bid.get(b.booking_id)
            arriving_soon.append(
                {
                    "id": str(b.booking_id),
                    "kind": "BOOKING",
                    "reference_code": b.reference_code,
                    "guest_display_name": b.guest_display_name,
                    "party_size": b.party_size,
                    "status": b.status,
                    "risk_level": ra.risk_level if ra else "SAFE",
                    "table_labels": list(b.assigned_labels),
                    "scheduled_label": format_local_12h(b.scheduled_start_utc, tz_name),
                }
            )

        # 5. Waiting walk-ins
        q_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, reference_code, guest_display_name, party_size, state,
                           wait_low_minutes, wait_high_minutes, joined_at
                    FROM queue_entries
                    WHERE outlet_id = :oid AND state IN ('WAITING', 'OFFERED')
                    ORDER BY joined_at ASC
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        for q in q_rows:
            waiting_walkins.append(
                {
                    "id": str(q["id"]),
                    "kind": "QUEUE",
                    "reference_code": q["reference_code"],
                    "guest_display_name": q["guest_display_name"],
                    "party_size": int(q["party_size"]),
                    "status": q["state"],
                    "wait_low_minutes": q["wait_low_minutes"],
                    "wait_high_minutes": q["wait_high_minutes"],
                }
            )

        eos = await _compute_end_of_service_summary(session, outlet_id, tz_name, now_utc)

    return {
        "outlet_id": str(outlet_id),
        "as_of_utc": now_utc.isoformat(),
        "revision": int(meta["revision"]),
        "pilot_mode": str(meta["pilot_mode"]),
        "is_synthetic": bool(meta["is_synthetic"]),
        "early_checkin_minutes": int(snapshot.policy.early_checkin_minutes),
        "late_grace_minutes": int(snapshot.policy.late_grace_minutes),
        "risk_assessments": [_serialize_assessment(a, tz_name) for a in assessments],
        "recommendations": [_serialize_recommendation_row(r) for r in rec_rows],
        "alerts": smart_alerts,
        "priority_buckets": {
            "needs_action": needs_action,
            "arrived_and_waiting": arrived_waiting,
            "at_risk": at_risk,
            "arriving_soon": arriving_soon,
            "waiting_walkins": waiting_walkins,
        },
        "end_of_service": {
            "ready_to_close": eos["ready_to_close"],
            "counts": eos["counts"],
        },
    }


async def _persist_terminal_recommendation_status(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    rec_id: UUID,
    new_status: str,
    note: str,
) -> None:
    """Persist SUPERSEDED/EXPIRED outside the rolled-back capacity savepoint (R9.1 H-02)."""
    if session.in_transaction():
        await session.rollback()
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await session.execute(
            text(
                """
                UPDATE reassignment_recommendations
                SET status = :status,
                    decision_note = :note,
                    updated_at = now()
                WHERE outlet_id = :oid
                  AND id = :rid
                  AND status = 'PENDING'
                """
            ),
            {"oid": outlet_id, "rid": rec_id, "status": new_status, "note": note[:300]},
        )


async def apply_reassignment(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    rec_id: UUID,
    actor: Actor,
    idempotency_key: str,
    note: str | None = None,
) -> CommandOutcome:
    """Atomically apply a PENDING reassignment recommendation inside execute_capacity_command."""
    async def _handle(ctx: CommandContext) -> CommandOutcome:
        if await is_shadow_mode(session, outlet_id):
            raise AppError(
                403,
                "SHADOW_MODE_BLOCKED",
                "Reassignment cannot be applied while outlet is in SHADOW mode. Log a shadow observation instead.",
            )

        rec = (
            await session.execute(
                text(
                    """
                    SELECT *
                    FROM reassignment_recommendations
                    WHERE outlet_id = :oid AND id = :rid
                    FOR UPDATE
                    """
                ),
                {"oid": outlet_id, "rid": rec_id},
            )
        ).mappings().first()
        if rec is None:
            raise AppError(404, "RECOMMENDATION_NOT_FOUND", "Reassignment recommendation not found.")
        rec_data = dict(rec)

        if rec_data["status"] != "PENDING":
            raise AppError(
                409,
                "RECOMMENDATION_NOT_PENDING",
                f"Recommendation is no longer pending (status={rec_data['status']}).",
            )
        if rec_data["expires_at"].astimezone(UTC) <= ctx.now_utc:
            await session.execute(
                text(
                    """
                    UPDATE reassignment_recommendations
                    SET status = 'EXPIRED', updated_at = :now
                    WHERE outlet_id = :oid AND id = :rid
                    """
                ),
                {"oid": outlet_id, "rid": rec_id, "now": ctx.now_utc},
            )
            raise AppError(
                410,
                "RECOMMENDATION_EXPIRED",
                "This reassignment recommendation has expired. Re-evaluate to get fresh options.",
            )

        proposed_moves: list[dict[str, Any]] = list(rec_data["proposed_moves"] or [])
        if not proposed_moves:
            raise AppError(409, "NO_MOVES_IN_RECOMMENDATION", "Recommendation contains no executable moves.")

        # Role check: host+ for single direct move, manager+ for multi-booking swap
        is_swap = len(proposed_moves) > 1 or rec_data["required_role"] in {"manager", "owner"}
        if is_swap and actor.role not in {"manager", "owner"}:
            raise AppError(
                403,
                "ROLE_FORBIDDEN",
                "Only a manager or owner can approve a multi-booking swap.",
            )
        if not is_swap and actor.role not in {"host", "captain", "manager", "owner"}:
            raise AppError(403, "ROLE_FORBIDDEN", "Insufficient role to apply reassignment.")

        expected_versions: dict[str, int] = {
            str(k): int(v) for k, v in dict(rec_data["booking_versions"] or {}).items()
        }
        moving_booking_ids = [UUID(m["booking_id"]) for m in proposed_moves]

        # Lock and verify EVERY affected booking version BEFORE mutating anything
        booking_rows: dict[UUID, dict[str, Any]] = {}
        for bid in moving_booking_ids:
            brow = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM bookings
                        WHERE outlet_id = :oid AND id = :bid
                        FOR UPDATE
                        """
                    ),
                    {"oid": outlet_id, "bid": bid},
                )
            ).mappings().first()
            if brow is None:
                await session.execute(
                    text(
                        """
                        UPDATE reassignment_recommendations
                        SET status = 'SUPERSEDED', updated_at = :now
                        WHERE outlet_id = :oid AND id = :rid
                        """
                    ),
                    {"oid": outlet_id, "rid": rec_id, "now": ctx.now_utc},
                )
                raise AppError(404, "BOOKING_NOT_FOUND", f"Booking {bid} not found.")
            exp_ver = expected_versions.get(str(bid))
            try:
                assert_booking_version(brow, exp_ver)
            except AppError:
                await session.execute(
                    text(
                        """
                        UPDATE reassignment_recommendations
                        SET status = 'SUPERSEDED', updated_at = :now
                        WHERE outlet_id = :oid AND id = :rid
                        """
                    ),
                    {"oid": outlet_id, "rid": rec_id, "now": ctx.now_utc},
                )
                raise
            booking_rows[bid] = dict(brow)

        # Re-validate live feasibility against locked snapshot excluding ALL moving bookings' old allocations
        snapshot = await load_outlet_snapshot(session, outlet_id, now_utc=ctx.now_utc)
        tbl_by_id = {t.physical_table_id: t for t in snapshot.tables}
        excluded_allocs = {
            b_item["active_allocation_id"]
            for b_item in booking_rows.values()
            if b_item["active_allocation_id"] is not None
        }
        active_claims = [c for c in snapshot.claims if c.allocation_id not in excluded_allocs]
        for mv in proposed_moves:
            bid = UUID(mv["booking_id"])
            b_item = booking_rows[bid]
            to_tids = [UUID(x) for x in mv["to_table_ids"]]
            iv = TimeInterval(
                b_item["scheduled_start_utc"].astimezone(UTC),
                b_item["scheduled_end_utc"].astimezone(UTC),
            )
            req = set(b_item["required_features"] or [])
            total_seats = 0
            for tid in to_tids:
                tbl = tbl_by_id.get(tid)
                if tbl is None or not tbl.active:
                    raise AppError(409, "REASSIGNMENT_NO_LONGER_VALID", "A target table is no longer active.")
                total_seats += tbl.seats
                if not req.issubset(tbl.verified_features):
                    raise AppError(409, "REASSIGNMENT_NO_LONGER_VALID", "Target table lacks required features.")
                for cl in snapshot.closures:
                    if cl.table_id == tid and cl.window.overlaps(iv):
                        raise AppError(409, "REASSIGNMENT_NO_LONGER_VALID", "Target table is closed during booking window.")
                for c in active_claims:
                    if c.table_id == tid and c.window.overlaps(iv):
                        raise AppError(409, "REASSIGNMENT_NO_LONGER_VALID", "Target table has a conflicting claim.")
            if total_seats < int(b_item["party_size"]):
                raise AppError(409, "REASSIGNMENT_NO_LONGER_VALID", "Target table capacity insufficient.")

        # Execute strictly ALL-OR-NOTHING inside a SAVEPOINT
        new_rev = ctx.revision + 1
        updated_bookings: list[dict[str, Any]] = []
        async with session.begin_nested():
            # Step 1: Deactivate ALL moving bookings' old claims first so swaps never self-collide on GiST
            for _bid, b_item in booking_rows.items():
                if b_item["active_allocation_id"] is not None:
                    await session.execute(
                        text(
                            """
                            UPDATE claims
                            SET active = false, released_at = :now
                            WHERE outlet_id = :oid AND allocation_id = :aid AND active = true
                            """
                        ),
                        {"oid": outlet_id, "aid": b_item["active_allocation_id"], "now": ctx.now_utc},
                    )

            # Step 2: Insert new claims & bump version for ALL moving bookings
            for mv in proposed_moves:
                bid = UUID(mv["booking_id"])
                b_item = booking_rows[bid]
                to_tids = [UUID(x) for x in mv["to_table_ids"]]
                new_alloc_id = uuid4()
                start_utc = b_item["scheduled_start_utc"].astimezone(UTC)
                end_utc = b_item["scheduled_end_utc"].astimezone(UTC)
                for tid in to_tids:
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
                            "aid": new_alloc_id,
                            "tid": tid,
                            "bid": bid,
                            "st": start_utc,
                            "en": end_utc,
                            "now": ctx.now_utc,
                        },
                    )
                new_ver = int(b_item["version"]) + 1
                await session.execute(
                    text(
                        """
                        UPDATE bookings
                        SET active_allocation_id = :aid,
                            version = :ver,
                            updated_at = :now
                        WHERE outlet_id = :oid AND id = :bid
                        """
                    ),
                    {"oid": outlet_id, "bid": bid, "aid": new_alloc_id, "ver": new_ver, "now": ctx.now_utc},
                )
                updated_bookings.append(
                    {
                        "booking_id": str(bid),
                        "reference_code": b_item["reference_code"],
                        "version": new_ver,
                        "allocation_id": str(new_alloc_id),
                        "to_labels": mv["to_labels"],
                    }
                )

            await session.execute(
                text(
                    """
                    UPDATE reassignment_recommendations
                    SET status = 'ACCEPTED',
                        decided_by = :by,
                        decided_at = :now,
                        decision_note = :note,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :rid
                    """
                ),
                {
                    "oid": outlet_id,
                    "rid": rec_id,
                    "by": actor.user_id,
                    "now": ctx.now_utc,
                    "note": (note or "").strip()[:300] or None,
                },
            )
            await record_event(
                session,
                outlet_id=outlet_id,
                revision=new_rev,
                actor=actor,
                source="staff",
                action="REASSIGNMENT_APPLIED",
                entity_type="REASSIGNMENT_RECOMMENDATION",
                entity_id=rec_id,
                reason=str(rec_data["explanation"])[:300],
                occurred_at=ctx.now_utc,
                metadata={
                    "moves": proposed_moves,
                    "updated_bookings": updated_bookings,
                    "note": (note or "").strip() or None,
                },
            )

        return CommandOutcome(
            status_code=200,
            body={
                "recommendation_id": str(rec_id),
                "status": "ACCEPTED",
                "updated_bookings": updated_bookings,
                "revision": new_rev,
            },
            new_revision=new_rev,
        )

    try:
        outcome = await execute_capacity_command(
            session,
            outlet_id=outlet_id,
            actor=actor,
            operation=f"apply_reassignment:{rec_id}",
            idempotency_key=idempotency_key,
            target_id=str(rec_id),
            expected_version=None,
            payload={"recommendation_id": str(rec_id), "note": note or ""},
            handler=_handle,
        )
    except AppError as exc:
        if exc.code == "RESERVATION_VERSION_CONFLICT":
            await _persist_terminal_recommendation_status(
                session,
                outlet_id=outlet_id,
                rec_id=rec_id,
                new_status="SUPERSEDED",
                note=exc.message,
            )
        elif exc.code == "RECOMMENDATION_EXPIRED":
            await _persist_terminal_recommendation_status(
                session,
                outlet_id=outlet_id,
                rec_id=rec_id,
                new_status="EXPIRED",
                note=exc.message,
            )
        raise
    if outcome.new_revision is not None and not outcome.replayed:
        await notify_outlet_revision(outlet_id, outcome.new_revision)
    return outcome


async def dismiss_reassignment(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    rec_id: UUID,
    actor: Actor,
    reason: str | None = None,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        now_utc = datetime.now(UTC)
        state = (
            await session.execute(
                text("SELECT revision, demo_clock_utc FROM outlet_state WHERE outlet_id = :oid FOR UPDATE"),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if state is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")
        now_utc = effective_now_utc(state["demo_clock_utc"])
        rec = (
            await session.execute(
                text(
                    """
                    UPDATE reassignment_recommendations
                    SET status = 'DISMISSED',
                        decided_by = :by,
                        decided_at = :now,
                        decision_note = :note,
                        updated_at = :now
                    WHERE outlet_id = :oid AND id = :rid AND status = 'PENDING'
                    RETURNING id, status
                    """
                ),
                {
                    "oid": outlet_id,
                    "rid": rec_id,
                    "by": actor.user_id,
                    "now": now_utc,
                    "note": (reason or "").strip()[:300] or None,
                },
            )
        ).mappings().first()
        if rec is None:
            raise AppError(404, "RECOMMENDATION_NOT_FOUND", "Pending recommendation not found.")
        new_rev = int(state["revision"]) + 1
        await session.execute(
            text("UPDATE outlet_state SET revision = :rev WHERE outlet_id = :oid"),
            {"rev": new_rev, "oid": outlet_id},
        )
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=new_rev,
            actor=actor,
            source="staff",
            action="REASSIGNMENT_DISMISSED",
            entity_type="REASSIGNMENT_RECOMMENDATION",
            entity_id=rec_id,
            reason=(reason or "Staff dismissed reassignment recommendation")[:300],
            occurred_at=now_utc,
        )
    await notify_outlet_revision(outlet_id, new_rev)
    return {"recommendation_id": str(rec_id), "status": "DISMISSED", "revision": new_rev}


async def update_alert_state(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    alert_key: str,
    actor: Actor,
    action: str,
    snooze_minutes: int | None = None,
    assigned_to_user_id: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    act = action.strip().lower()
    if act not in VALID_ALERT_ACTIONS:
        raise AppError(422, "INVALID_ALERT_ACTION", f"Action must be one of {sorted(VALID_ALERT_ACTIONS)}.")
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        clk = await session.scalar(
            text("SELECT demo_clock_utc FROM outlet_state WHERE outlet_id = :oid"),
            {"oid": outlet_id},
        )
        now_utc = effective_now_utc(clk)
        if act == "acknowledge":
            new_status = "ACKNOWLEDGED"
            snoozed_until = None
            ack_by, ack_at = actor.user_id, now_utc
            res_by, res_at = None, None
        elif act == "snooze":
            mins = max(1, min(120, int(snooze_minutes or 10)))
            new_status = "SNOOZED"
            snoozed_until = now_utc + timedelta(minutes=mins)
            ack_by, ack_at = actor.user_id, now_utc
            res_by, res_at = None, None
        elif act == "resolve":
            new_status = "RESOLVED"
            snoozed_until = None
            ack_by, ack_at = None, None
            res_by, res_at = actor.user_id, now_utc
        elif act == "reopen":
            new_status = "OPEN"
            snoozed_until = None
            ack_by, ack_at = None, None
            res_by, res_at = None, None
        else:  # assign
            new_status = "ACKNOWLEDGED"
            snoozed_until = None
            ack_by, ack_at = actor.user_id, now_utc
            res_by, res_at = None, None

        await session.execute(
            text(
                """
                INSERT INTO alert_states (
                    outlet_id, alert_key, status, assigned_to_user_id, snoozed_until_utc,
                    acknowledged_by, acknowledged_at, resolved_by, resolved_at, note, updated_at
                ) VALUES (
                    :oid, :key, :st, :assignee, :snooze,
                    :ack_by, :ack_at, :res_by, :res_at, :note, :now
                )
                ON CONFLICT (outlet_id, alert_key) DO UPDATE SET
                    status = EXCLUDED.status,
                    assigned_to_user_id = COALESCE(EXCLUDED.assigned_to_user_id, alert_states.assigned_to_user_id),
                    snoozed_until_utc = EXCLUDED.snoozed_until_utc,
                    acknowledged_by = COALESCE(EXCLUDED.acknowledged_by, alert_states.acknowledged_by),
                    acknowledged_at = COALESCE(EXCLUDED.acknowledged_at, alert_states.acknowledged_at),
                    resolved_by = EXCLUDED.resolved_by,
                    resolved_at = EXCLUDED.resolved_at,
                    note = COALESCE(EXCLUDED.note, alert_states.note),
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "oid": outlet_id,
                "key": alert_key[:160],
                "st": new_status,
                "assignee": (assigned_to_user_id or "").strip() or None,
                "snooze": snoozed_until,
                "ack_by": ack_by,
                "ack_at": ack_at,
                "res_by": res_by,
                "res_at": res_at,
                "note": (note or "").strip()[:300] or None,
                "now": now_utc,
            },
        )
    return {
        "alert_key": alert_key[:160],
        "status": new_status,
        "assigned_to_user_id": (assigned_to_user_id or "").strip() or None,
        "snoozed_until_utc": snoozed_until.isoformat() if snoozed_until else None,
        "updated_at": now_utc.isoformat(),
    }


async def get_end_of_service(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="server")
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
        now_utc = effective_now_utc(row["demo_clock_utc"])
        summary = await _compute_end_of_service_summary(session, outlet_id, str(row["timezone"]), now_utc)
        history = (
            await session.execute(
                text(
                    """
                    SELECT id, service_date, shift_name, summary_json, closed_by, closed_at, notes
                    FROM service_reconciliations
                    WHERE outlet_id = :oid
                    ORDER BY closed_at DESC
                    LIMIT 10
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
    return {
        **summary,
        "recent_reconciliations": [
            {
                "id": str(h["id"]),
                "service_date": h["service_date"].isoformat(),
                "shift_name": h["shift_name"],
                "summary": dict(h["summary_json"] or {}),
                "closed_by": h["closed_by"],
                "closed_at": h["closed_at"].astimezone(UTC).isoformat(),
                "notes": h["notes"],
            }
            for h in history
        ],
    }


async def close_end_of_service(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    notes: str | None = None,
) -> dict[str, Any]:
    if actor.role not in {"manager", "owner", "captain"}:
        raise AppError(403, "ROLE_FORBIDDEN", "Only manager, owner, or captain can record shift closeout.")
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="captain")
        row = (
            await session.execute(
                text(
                    """
                    SELECT o.timezone, s.demo_clock_utc, s.revision
                    FROM outlets o JOIN outlet_state s ON s.outlet_id = o.id
                    WHERE o.id = :oid
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if row is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")
        now_utc = effective_now_utc(row["demo_clock_utc"])
        # Snapshot open items WITHOUT auto-cancelling or auto-marking no-shows
        summary = await _compute_end_of_service_summary(session, outlet_id, str(row["timezone"]), now_utc)
        rec_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO service_reconciliations (
                    id, outlet_id, service_date, shift_name, summary_json, closed_by, closed_at, notes
                ) VALUES (
                    :id, :oid, :sd, :shift, CAST(:summary AS jsonb), :by, :now, :notes
                )
                """
            ),
            {
                "id": rec_id,
                "oid": outlet_id,
                "sd": datetime.fromisoformat(summary["service_date"]).date(),
                "shift": summary["shift_name"],
                "summary": json.dumps(summary["counts"]),
                "by": actor.user_id,
                "now": now_utc,
                "notes": (notes or "").strip()[:500] or None,
            },
        )
        new_rev = int(row["revision"]) + 1
        await session.execute(
            text("UPDATE outlet_state SET revision = :rev WHERE outlet_id = :oid"),
            {"rev": new_rev, "oid": outlet_id},
        )
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=new_rev,
            actor=actor,
            source="staff",
            action="END_OF_SERVICE_RECORDED",
            entity_type="SERVICE_RECONCILIATION",
            entity_id=rec_id,
            reason=(notes or "Shift closeout recorded without auto-cancelling open entries.")[:300],
            occurred_at=now_utc,
            metadata=summary["counts"],
        )
    return {
        "id": str(rec_id),
        "service_date": summary["service_date"],
        "shift_name": summary["shift_name"],
        "summary": summary["counts"],
        "closed_by": actor.user_id,
        "closed_at": now_utc.isoformat(),
        "notes": (notes or "").strip()[:500] or None,
        "ready_to_close": summary["ready_to_close"],
    }
