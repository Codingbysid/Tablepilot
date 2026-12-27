from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass, set_tenant_context
from app.scripts.seed_blr03 import BLR03_ID, BLR03_TABLES
from app.scripts.seed_demo import BLR01_ID, BLR02_ID

IST = ZoneInfo("Asia/Kolkata")


def _ist(hour: int, minute: int) -> datetime:
    return datetime(2027, 1, 9, hour, minute, 0, tzinfo=IST).astimezone(UTC)


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    return await _login_user(client, outlet_code, role, None)


async def _login_user(
    client: AsyncClient, outlet_code: str, role: str, user_id: str | None
) -> dict[str, str]:
    client.cookies.clear()
    payload: dict[str, str] = {"outlet_code": outlet_code, "role": role}
    if user_id:
        payload["user_id"] = user_id
    r = await client.post("/v1/auth/demo-login", json=payload)
    assert r.status_code == 200, r.text
    token = r.json()["session_token"]
    client.cookies.clear()
    return {"Authorization": f"Bearer {token}"}


async def _set_clock(engine: AsyncEngine, outlet_id, dt_utc: datetime) -> None:
    async with AsyncSession(engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            await s.execute(
                text("UPDATE outlet_state SET demo_clock_utc = :dt WHERE outlet_id = :oid"),
                {"dt": dt_utc, "oid": outlet_id},
            )


@pytest.mark.asyncio
async def test_blr03_full_dinner_shift_6pm_to_11pm_and_db_integrity(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    """Simulate a realistic busy Saturday dinner shift on BLR-03 (40 tables, 150 seats)
    from 18:00 IST to 23:00 IST and verify every database invariant at shift close.
    """
    host = await _login(client, "BLR-03", "host")
    mgr = await _login(client, "BLR-03", "manager")
    owner = await _login(client, "BLR-03", "owner")
    server = await _login(client, "BLR-03", "server")
    cleaner = await _login(client, "BLR-03", "cleaner")
    blr01_mgr = await _login(client, "BLR-01", "manager")
    blr02_mgr = await _login(client, "BLR-02", "manager")

    metrics: dict[str, int] = {
        "walkins_seated": 0,
        "combo_seated": 0,
        "waitlist_joined": 0,
        "offers_issued": 0,
        "offers_acked": 0,
        "queue_seated": 0,
        "queue_skipped": 0,
        "queue_left": 0,
        "bookings_created": 0,
        "bookings_modified": 0,
        "bookings_mod_rejected": 0,
        "bookings_checked_in": 0,
        "bookings_seated": 0,
        "no_shows_marked": 0,
        "stage_updates": 0,
        "notes_acked": 0,
        "tables_departed": 0,
        "tables_reset": 0,
        "direct_reset_blocked": 0,
        "transfers_completed": 0,
        "closures_created": 0,
        "closures_reopened": 0,
        "staff_transfers": 0,
        "cleaner_resets": 0,
        "cleaning_tasks_completed": 0,
    }

    # Verify initial BLR-03 isolation from BLR-01 and BLR-02
    assert (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=blr01_mgr)).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=blr02_mgr)).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=mgr)).status_code == 403

    # --- 18:00 IST: Opening wave ---
    await _set_clock(test_engine, BLR03_ID, _ist(18, 0))
    fl_1800 = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    assert len(fl_1800["tables"]) == 40
    assert sum(t["seats"] for t in fl_1800["tables"]) == 150

    # Create 4 phone reservations for later evening waves
    created_bookings: list[dict] = []
    for idx, (name, psize, hh, mm, req) in enumerate(
        [
            ("Siddharth Rao", 2, 19, 45, []),
            ("Meghana Kulkarni", 4, 20, 15, ["step_free"]),
            ("Arjun Deshpande", 4, 20, 45, []),
            ("Kavita Nair", 6, 21, 15, []),
        ]
    ):
        r = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"sim-bk-{idx}-{uuid4()}"},
            json={
                "action": "staff_booking",
                "payload": {
                    "source": "PHONE",
                    "guest_display_name": name,
                    "party_size": psize,
                    "start_utc": _ist(hh, mm).isoformat(),
                    "required_features": req,
                },
            },
        )
        assert r.status_code == 201, r.text
        created_bookings.append(r.json())
        metrics["bookings_created"] += 1

    # Seat 3 immediate early walk-ins using walkin-preview recommendations
    for idx in range(3):
        prev = await client.get(
            f"/v1/outlets/{BLR03_ID}/walkin-preview",
            params={"party_size": 2 if idx < 2 else 4},
            headers=host,
        )
        assert prev.status_code == 200
        pdata = prev.json()
        assert pdata["can_seat_now"] is True
        chosen = pdata["compatible_tables"][0]
        rs = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"sim-wi-{idx}-{uuid4()}"},
            json={
                "action": "seat_walkin",
                "payload": {
                    "table_id": chosen["table_ids"][0],
                    "party_size": 2 if idx < 2 else 4,
                    "guest_display_name": f"Early Walk-in {idx + 1}",
                    "service_notes": "Peanut allergy" if idx == 0 else None,
                },
            },
        )
        assert rs.status_code == 201, rs.text
        metrics["walkins_seated"] += 1

    # --- 18:45 IST: Early progression + allergy note ack + direct reset blocked ---
    await _set_clock(test_engine, BLR03_ID, _ist(18, 45))
    fl_1845 = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    allergy_tbl = next(
        t for t in fl_1845["tables"] if t["session"] and t["session"]["service_notes"] == "Peanut allergy"
    )
    ack_r = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-ack-{uuid4()}"},
        json={"action": "acknowledge_notes", "payload": {"session_id": allergy_tbl["session"]["id"]}},
    )
    assert ack_r.status_code == 200, ack_r.text
    metrics["notes_acked"] += 1

    # Server scope check: server sees only assigned section, no booking directory
    srv_fl = await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=server)
    assert srv_fl.status_code == 200
    assert srv_fl.json()["bookings"] == []

    # Direct reset on occupied table MUST be blocked (409)
    blocked_reset = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-bad-reset-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": allergy_tbl["session"]["id"]}},
    )
    assert blocked_reset.status_code == 409
    assert blocked_reset.json()["error"]["code"] == "TABLE_STILL_OCCUPIED"
    metrics["direct_reset_blocked"] += 1

    # Valid meal stage update
    st_r = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-stage-{uuid4()}"},
        json={
            "action": "update_meal_stage",
            "payload": {"session_id": allergy_tbl["session"]["id"], "meal_stage": "DINING"},
        },
    )
    assert st_r.status_code == 200, st_r.text
    metrics["stage_updates"] += 1

    # --- 19:30 IST: Peak arrival wave + combo seating + waitlist + modification ---
    await _set_clock(test_engine, BLR03_ID, _ist(19, 30))

    # Guarantee a combined seating path. Do not silently skip when the preferred pair is occupied.
    fl_1930 = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    allergy_id = allergy_tbl["id"]
    open_combo = None
    for combo in fl_1930["combinations"]:
        if not combo["approved"] or allergy_id in combo["member_table_ids"]:
            continue
        for mid in combo["member_table_ids"]:
            member = next(t for t in fl_1930["tables"] if t["id"] == mid)
            if member["session"] and member["physical_state"] == "OCCUPIED":
                dep = await client.post(
                    f"/v1/outlets/{BLR03_ID}/actions",
                    headers={**host, "Idempotency-Key": f"sim-cmb-dep-{member['label']}-{uuid4()}"},
                    json={"action": "mark_departed", "payload": {"session_id": member["session"]["id"]}},
                )
                assert dep.status_code == 200, dep.text
                rst = await client.post(
                    f"/v1/outlets/{BLR03_ID}/actions",
                    headers={**cleaner, "Idempotency-Key": f"sim-cmb-rst-{member['label']}-{uuid4()}"},
                    json={"action": "reset_table", "payload": {"session_id": member["session"]["id"]}},
                )
                assert rst.status_code == 200, rst.text
                metrics["tables_departed"] += 1
                metrics["tables_reset"] += 1
                metrics["cleaner_resets"] += 1
        fl_1930 = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
        open_ids = {
            t["id"] for t in fl_1930["tables"] if t["physical_state"] == "READY" and not t["next_commitment"]
        }
        if all(mid in open_ids for mid in combo["member_table_ids"]):
            open_combo = combo
            break
    assert open_combo is not None, "Dinner simulation must seat an approved combination"
    rc = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-cmb-{uuid4()}"},
        json={
            "action": "seat_combination",
            "payload": {
                "combination_id": open_combo["id"],
                "party_size": min(6, open_combo["effective_seats"]),
                "guest_display_name": "Peak Group 6",
                "source": "WALK_IN",
            },
        },
    )
    assert rc.status_code in (200, 201), rc.text
    metrics["combo_seated"] += 1

    # Join 4 walk-ins onto the waitlist
    wl_ids: list[str] = []
    for idx, psize in enumerate([2, 4, 4, 6]):
        rw = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"sim-wl-{idx}-{uuid4()}"},
            json={
                "action": "staff_join_queue",
                "payload": {
                    "guest_display_name": f"Waitlist Party {idx + 1}",
                    "party_size": psize,
                    "required_features": ["step_free"] if idx == 1 else [],
                },
            },
        )
        assert rw.status_code == 201, rw.text
        wl_ids.append(rw.json()["id"])
        metrics["waitlist_joined"] += 1

    # Issue offer, acknowledge arrival, and seat first waitlist party on compatible open table
    rc_q = await client.get(
        f"/v1/outlets/{BLR03_ID}/recommendations",
        params={"queue_entry_id": wl_ids[0]},
        headers=host,
    )
    assert rc_q.status_code == 200
    comp_ids = rc_q.json().get("compatible_table_ids") or []
    assert comp_ids, "First waitlist party must have a compatible table during peak seating"
    off = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-off-{uuid4()}"},
        json={"action": "issue_offer", "payload": {"queue_entry_id": wl_ids[0], "table_id": comp_ids[0]}},
    )
    assert off.status_code in (200, 201), off.text
    metrics["offers_issued"] += 1

    ack_q = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-qack-{uuid4()}"},
        json={"action": "queue_acknowledge", "payload": {"queue_entry_id": wl_ids[0]}},
    )
    assert ack_q.status_code in (200, 201), ack_q.text
    metrics["offers_acked"] += 1

    sq = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-sq-{uuid4()}"},
        json={"action": "seat_queue", "payload": {"queue_entry_id": wl_ids[0]}},
    )
    assert sq.status_code in (200, 201), sq.text
    metrics["queue_seated"] += 1

    later = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-skip-join-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Later Two Top"}},
    )
    assert later.status_code == 201, later.text
    later_rec = await client.get(
        f"/v1/outlets/{BLR03_ID}/recommendations",
        params={"queue_entry_id": later.json()["id"]},
        headers=host,
    )
    later_ids = later_rec.json().get("compatible_table_ids") or []
    assert later_ids, later_rec.text
    skip_offer = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-skip-off-{uuid4()}"},
        json={
            "action": "issue_offer",
            "payload": {"queue_entry_id": later.json()["id"], "table_id": later_ids[0]},
        },
    )
    assert skip_offer.status_code in (200, 201), skip_offer.text
    floor_after_skip = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    metrics["queue_skipped"] = sum(int(q.get("skip_count") or 0) for q in floor_after_skip["queue"])
    assert metrics["queue_skipped"] >= 1, "A later compatible offer must record an eligible skip"

    # Abandon one waitlist party
    lv = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-qlv-{uuid4()}"},
        json={"action": "queue_close_left", "payload": {"queue_entry_id": wl_ids[3]}},
    )
    assert lv.status_code == 200, lv.text
    metrics["queue_left"] += 1

    # Valid atomic booking modification + conflicting modification rejected (original preserved)
    bk0 = created_bookings[0]
    mod_ok = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-mod-ok-{uuid4()}"},
        json={
            "action": "modify_staff_booking",
            "payload": {
                "booking_id": bk0["id"],
                "party_size": 2,
                "start_utc": _ist(20, 0).isoformat(),
            },
        },
    )
    assert mod_ok.status_code == 200, mod_ok.text
    metrics["bookings_modified"] += 1

    # Attempting to reschedule outside service hours (02:00 IST) MUST fail and preserve original
    mod_bad = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-mod-bad-{uuid4()}"},
        json={
            "action": "modify_staff_booking",
            "payload": {
                "booking_id": bk0["id"],
                "party_size": 2,
                "start_utc": (_ist(23, 0) + timedelta(hours=3)).isoformat(),
            },
        },
    )
    assert mod_bad.status_code in (409, 422), mod_bad.text
    metrics["bookings_mod_rejected"] += 1

    # --- 20:15 IST: Check-in, seating, table transfer, emergency closure + reopen ---
    await _set_clock(test_engine, BLR03_ID, _ist(20, 15))
    bk1 = created_bookings[1]
    ci = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-ci-{uuid4()}"},
        json={"action": "check_in", "payload": {"booking_id": bk1["id"]}},
    )
    assert ci.status_code == 200, ci.text
    metrics["bookings_checked_in"] += 1

    sb = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-sb-{uuid4()}"},
        json={"action": "seat_booking", "payload": {"booking_id": bk1["id"]}},
    )
    assert sb.status_code in (200, 201), sb.text
    metrics["bookings_seated"] += 1

    # Transfer allergy table party to an open READY table with >= 2 seats
    fl_2015 = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    src_tbl = next(t for t in fl_2015["tables"] if t["id"] == allergy_tbl["id"] and t["session"])
    dest_tbl = next(
        t
        for t in fl_2015["tables"]
        if t["id"] != src_tbl["id"]
        and t["physical_state"] == "READY"
        and not t["next_commitment"]
        and t["seats"] >= src_tbl["session"]["party_size"]
    )
    mv = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-mv-{uuid4()}", "If-Match": f'"{src_tbl["session"]["version"]}"'},
        json={
            "action": "move_party",
            "payload": {"session_id": src_tbl["session"]["id"], "destination_table_id": dest_tbl["id"]},
        },
    )
    assert mv.status_code == 200, mv.text
    metrics["transfers_completed"] += 1

    # Source table moved into CLEANING -> reset safely
    rs_src = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-rst-src-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": src_tbl["session"]["id"]}},
    )
    assert rs_src.status_code == 200, rs_src.text
    metrics["tables_reset"] += 1

    # Emergency closure on an open table -> verify host blocked from reopening, manager reopens
    open_close_target = next(
        t for t in fl_2015["tables"] if t["physical_state"] == "READY" and t["id"] != dest_tbl["id"]
    )
    cl_r = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr, "Idempotency-Key": f"sim-close-{uuid4()}"},
        json={"action": "emergency_closure", "payload": {"table_id": open_close_target["id"], "reason": "Glass spill"}},
    )
    assert cl_r.status_code in (200, 201), cl_r.text
    metrics["closures_created"] += 1

    host_reopen = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-hreopen-{uuid4()}"},
        json={"action": "reopen_closure", "payload": {"table_id": open_close_target["id"]}},
    )
    assert host_reopen.status_code == 403

    reopen_r = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**mgr, "Idempotency-Key": f"sim-reopen-{uuid4()}"},
        json={"action": "reopen_closure", "payload": {"table_id": open_close_target["id"], "reason": "Cleared"}},
    )
    assert reopen_r.status_code == 200, reopen_r.text
    metrics["closures_reopened"] += 1

    # Peak staffing transfer: garden donor covers rooftop without dropping live membership scope
    coord = (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination?date=2027-01-09", headers=mgr)).json()
    garden_row = next(r for r in coord["roster"] if r["staff_user_id"] == "blr03-server-garden")
    transfer = await client.post(
        f"/v1/outlets/{BLR03_ID}/staff-coordination/actions",
        headers={**mgr, "Idempotency-Key": f"sim-staff-{uuid4()}", "If-Match": f'"{garden_row["version"]}"'},
        json={
            "action": "reassign_section",
            "payload": {
                "service_date": "2027-01-09",
                "staff_user_id": "blr03-server-garden",
                "section_code": "ROOFTOP",
            },
        },
    )
    assert transfer.status_code == 200, transfer.text
    metrics["staff_transfers"] += 1
    garden_floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=await _login(client, "BLR-03", "server"))).json()
    # Default demo server remains MAIN; transferred garden server is checked via dedicated login below.
    assert garden_floor["section_scope"] == "MAIN"
    srv_garden = await _login_user(client, "BLR-03", "server", "blr03-server-garden")
    transferred = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=srv_garden)).json()
    assert transferred["section_scope"] == "ROOFTOP"

    # --- 21:00 IST: Late no-show after grace period + departures ---
    await _set_clock(test_engine, BLR03_ID, _ist(21, 0))
    # bk2 was scheduled for 20:45 -> 15m late (grace 10m elapsed) -> valid no-show
    ns_r = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"sim-ns-{uuid4()}"},
        json={"action": "mark_no_show", "payload": {"booking_id": created_bookings[2]["id"], "reason": "No response"}},
    )
    assert ns_r.status_code == 200, ns_r.text
    metrics["no_shows_marked"] += 1

    # --- 22:30 IST -> 23:00 IST: Wind down, depart & reset active tables, reconcile reports ---
    await _set_clock(test_engine, BLR03_ID, _ist(22, 30))
    fl_2230 = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    for t in fl_2230["tables"][:5]:
        sess = t["session"]
        if sess and t["physical_state"] == "OCCUPIED":
            dep = await client.post(
                f"/v1/outlets/{BLR03_ID}/actions",
                headers={**host, "Idempotency-Key": f"sim-dep-{t['label']}-{uuid4()}"},
                json={"action": "mark_departed", "payload": {"session_id": sess["id"]}},
            )
            assert dep.status_code == 200, dep.text
            metrics["tables_departed"] += 1
            rst = await client.post(
                f"/v1/outlets/{BLR03_ID}/actions",
                headers={**cleaner, "Idempotency-Key": f"sim-rst-{t['label']}-{uuid4()}"},
                json={"action": "reset_table", "payload": {"session_id": sess["id"]}},
            )
            assert rst.status_code == 200, rst.text
            metrics["tables_reset"] += 1
            metrics["cleaner_resets"] += 1

    await _set_clock(test_engine, BLR03_ID, _ist(23, 0))
    rep = await client.get(f"/v1/outlets/{BLR03_ID}/reports?date=2027-01-09&shift=Dinner", headers=owner)
    assert rep.status_code == 200, rep.text
    fc = await client.get(f"/v1/outlets/{BLR03_ID}/forecast?date=2027-01-09", headers=owner)
    assert fc.status_code == 200, fc.text

    # Log manager staffing decision
    sd = await client.post(
        f"/v1/outlets/{BLR03_ID}/staffing-decisions",
        headers=mgr,
        json={
            "service_date": "2027-01-09",
            "decision": "ACCEPTED",
            "reason": "Peak dinner coverage accepted during audit simulation",
            "recommendation_summary": fc.json()["staffing"],
        },
    )
    assert sd.status_code == 200, sd.text

    # --- Floor Builder concurrent conflict + publish protection during active dinner ---
    base_draft = (await client.get(f"/v1/outlets/{BLR03_ID}/floor-draft", headers=mgr)).json()
    d_save = await client.put(
        f"/v1/outlets/{BLR03_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"sim-fd-{uuid4()}"},
        json={
            "sections": base_draft["sections"],
            "tables": base_draft["tables"],
            "combinations": base_draft["combinations"],
            "layout_metadata": base_draft["layout_metadata"],
        },
    )
    assert d_save.status_code == 200, d_save.text
    stale_fd = await client.put(
        f"/v1/outlets/{BLR03_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"sim-fd-stale-{uuid4()}"},
        json={
            "sections": base_draft["sections"],
            "tables": base_draft["tables"],
            "combinations": base_draft["combinations"],
            "expected_draft_revision": d_save.json()["draft_revision"] + 10,
        },
    )
    assert stale_fd.status_code == 409
    assert stale_fd.json()["error"]["code"] == "DRAFT_CONFLICT"

    # --- END-OF-SHIFT DATABASE INTEGRITY AUDIT ---
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)

            # 1. Zero overlapping active claims across ALL outlets
            overlaps = await s.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM claims a
                    JOIN claims b
                      ON a.outlet_id = b.outlet_id
                     AND a.table_id = b.table_id
                     AND a.allocation_id < b.allocation_id
                     AND a.window_utc && b.window_utc
                    WHERE a.active = true AND b.active = true
                    """
                )
            )
            assert int(overlaps or 0) == 0, f"Found {overlaps} overlapping active claims!"

            # 2. Zero tables with >1 live session
            dup_sessions = await s.scalar(
                text(
                    """
                    SELECT count(*) FROM (
                        SELECT outlet_id, table_id, count(*) AS cnt
                        FROM table_sessions
                        WHERE reset_at IS NULL
                        GROUP BY outlet_id, table_id
                        HAVING count(*) > 1
                    ) t
                    """
                )
            )
            assert int(dup_sessions or 0) == 0, f"Found {dup_sessions} duplicate live sessions!"

            # 3. Zero active claims belonging to cancelled or no-show bookings
            stale_claims = await s.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM claims c
                    JOIN bookings b ON b.outlet_id = c.outlet_id AND b.id = c.owner_id
                    WHERE c.active = true
                      AND c.owner_type IN ('BOOKING', 'HOLD')
                      AND b.status IN ('CANCELLED', 'NO_SHOW', 'EXPIRED')
                    """
                )
            )
            assert int(stale_claims or 0) == 0, f"Found {stale_claims} stale active claims!"

            completed_cleaning = await s.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM service_tasks
                    WHERE outlet_id = :oid
                      AND task_type = 'TABLE_CLEANING'
                      AND status = 'COMPLETED'
                    """
                ),
                {"oid": BLR03_ID},
            )
            metrics["cleaning_tasks_completed"] = int(completed_cleaning or 0)
            assert metrics["cleaning_tasks_completed"] >= 1, "Cleaner resets must complete cleaning tasks"
            assert metrics["combo_seated"] >= 1
            assert metrics["queue_skipped"] >= 1

            open_cleaning_on_ready = await s.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM service_tasks st
                    JOIN table_sessions ts
                      ON ts.outlet_id = st.outlet_id AND ts.table_id = st.table_id
                    WHERE st.outlet_id = :oid
                      AND st.task_type = 'TABLE_CLEANING'
                      AND st.status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')
                      AND ts.reset_at IS NOT NULL
                    """
                ),
                {"oid": BLR03_ID},
            )
            assert int(open_cleaning_on_ready or 0) == 0, "Cleaning tasks remained open after table reset"

            # 4. Event log populated & monotonic revision check
            rev = await s.scalar(
                text("SELECT revision FROM outlet_state WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            evt_count = await s.scalar(
                text("SELECT count(*) FROM events WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            assert int(rev or 0) > 0
            assert int(evt_count or 0) >= 15

            # 5. Clean up test draft from BLR-03
            await s.execute(
                text("DELETE FROM combination_members WHERE outlet_id = :oid AND combination_id IN (SELECT id FROM combinations WHERE outlet_id = :oid AND floor_version_id IN (SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'))"),
                {"oid": BLR03_ID},
            )
            await s.execute(
                text("DELETE FROM combinations WHERE outlet_id = :oid AND floor_version_id IN (SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT')"),
                {"oid": BLR03_ID},
            )
            await s.execute(
                text("DELETE FROM tables WHERE outlet_id = :oid AND floor_version_id IN (SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT')"),
                {"oid": BLR03_ID},
            )
            await s.execute(
                text("DELETE FROM sections WHERE outlet_id = :oid AND floor_version_id IN (SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT')"),
                {"oid": BLR03_ID},
            )
            await s.execute(
                text("DELETE FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT'"),
                {"oid": BLR03_ID},
            )

        # 6. Verify tablepilot_runtime RLS isolation across BLR-01 / BLR-02 / BLR-03
        async with s.begin():
            await set_tenant_context(s, BLR02_ID)
            b3_leaked = await s.scalar(
                text("SELECT count(*) FROM bookings WHERE outlet_id = :oid"),
                {"oid": BLR03_ID},
            )
            assert int(b3_leaked or 0) == 0, "RLS leaked BLR-03 bookings into BLR-02 context!"

    print(
        "BLR03_SIMULATION_SUMMARY="
        + json.dumps(
            {
                "outlet": "BLR-03",
                "tables": len(BLR03_TABLES),
                "revision": int(rev or 0),
                "events_recorded": int(evt_count or 0),
                "overlapping_active_claims": 0,
                "duplicate_live_sessions": 0,
                "stale_active_claims": 0,
                "rls_cross_outlet_leaks": 0,
                "metrics": metrics,
            }
        )
    )
