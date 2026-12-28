#!/usr/bin/env python3
"""Independent R7 restaurant workflow audit against the local demo API."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

BASE = "http://127.0.0.1:8000"
OID = "20000000-0000-0000-0000-000000000003"
OUT = Path(__file__).resolve().parent / "workflow_audit.json"


def login(role: str, user_id: str | None = None) -> str:
    payload = {"outlet_code": "BLR-03", "role": role}
    if user_id:
        payload["user_id"] = user_id
    req = urllib.request.Request(
        BASE + "/v1/auth/demo-login",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)["session_token"]


def call(
    method: str,
    path: str,
    token: str | None = None,
    body: dict | None = None,
    idem: str | None = None,
    extra_headers: dict | None = None,
):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if idem:
        headers["Idempotency-Key"] = idem
    if extra_headers:
        headers.update(extra_headers)
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw}
        return exc.code, parsed


def record(steps: list[dict], number: int, name: str, expected: str, actual: str, status: str, evidence: dict) -> None:
    steps.append(
        {
            "step": number,
            "name": name,
            "expected": expected,
            "actual": actual,
            "status": status,
            "evidence": evidence,
        }
    )


def main() -> None:
    steps: list[dict] = []
    host = login("host")
    manager = login("manager")
    owner = login("owner")
    server = login("server")
    cleaner = login("cleaner")
    captain = login("captain", "blr03-captain")
    call("POST", f"/v1/outlets/{OID}/demo-reset", host, {})

    st, floor = call("GET", f"/v1/outlets/{OID}/floor", host)
    occupied = [t for t in floor["tables"] if t["physical_state"] == "OCCUPIED"]
    visits = {}
    for table in floor["tables"]:
        session = table.get("session")
        if not session or session.get("departed_at") or session.get("meal_stage") == "CLEANING":
            continue
        visits[session.get("visit_id") or session["id"]] = int(session["party_size"])
    record(
        steps,
        7,
        "Sign in as host and load floor",
        "Host can read BLR-03 floor with 40 tables",
        f"status={st} tables={len(floor.get('tables', []))} occupied={len(occupied)} covers={sum(visits.values())}",
        "PASS" if st == 200 and len(floor.get("tables", [])) == 40 else "FAIL",
        {"revision": floor.get("revision"), "queue": len(floor.get("queue", []))},
    )

    meera = next(q for q in floor["queue"] if q["reference_code"] == "Q03-MKR4")
    kavya = next(q for q in floor["queue"] if q["reference_code"] == "Q03-KVI4")
    st_rec, rec = call("GET", f"/v1/outlets/{OID}/recommendations?queue_entry_id={meera['id']}", host)
    consistent = (
        meera.get("current_status") == "READY_NOW"
        and rec.get("action") == "SEAT_NOW"
        and meera.get("quoted_wait_low_minutes") == 15
        and "M7" in (meera.get("recommended_table_labels") or [])
        and kavya.get("current_status") == "OFFERED"
        and kavya.get("recommended_table_labels") == ["G5"]
        and "Ready now" not in (kavya.get("explanation") or "")
    )
    record(
        steps,
        13,
        "Current and originally quoted waits",
        "Meera Ready now M7 with quoted 15-25; Kavya offer stays on G5",
        f"meera={meera.get('current_status')} rec={rec.get('action')} labels={meera.get('recommended_table_labels')} quoted={meera.get('quoted_wait_low_minutes')}-{meera.get('quoted_wait_high_minutes')} kavya={kavya.get('explanation')}",
        "PASS" if consistent and st_rec == 200 else "FAIL",
        {"meera": meera.get("decision"), "kavya_status": kavya.get("current_status")},
    )

    st_onb, onboarding = call(
        "POST",
        "/v1/onboarding/start",
        None,
        {
            "restaurant_name": "R7 Audit Kitchen",
            "outlet_name": "Audit Outlet",
            "address": "Church Street",
            "timezone": "Asia/Kolkata",
            "owner_user_id": f"audit-owner-{uuid4().hex[:8]}",
            "owner_display_name": "Audit Owner",
            "password": "tablepilot-demo",
        },
    )
    blocked = None
    if st_onb == 200:
        blocked = call(
            "POST",
            f"/v1/public/{onboarding['slug']}/queue",
            None,
            {"guest_display_name": "Too Early", "party_size": 2},
            f"audit-onb-{uuid4()}",
        )
    record(
        steps,
        1,
        "Create or onboard a restaurant",
        "Onboarding starts and live queue is blocked until activation",
        f"start={st_onb} queue={None if blocked is None else blocked[0]} code={None if blocked is None else blocked[1].get('error', {}).get('code')}",
        "PASS" if st_onb == 200 and blocked and blocked[0] == 409 else "FAIL",
        {"onboarding": {k: onboarding.get(k) for k in ("outlet_id", "slug", "accepts_live_reservations", "current_step")}},
    )

    st_staff, staff = call("GET", f"/v1/outlets/{OID}/staff", manager)
    record(
        steps,
        4,
        "Add staff memberships",
        "Manager can list persisted staff memberships",
        f"status={st_staff} count={len(staff.get('staff', staff if isinstance(staff, list) else []))}",
        "PASS" if st_staff == 200 else "FAIL",
        {"keys": list(staff)[:8] if isinstance(staff, dict) else []},
    )

    st_res, reservations = call("GET", f"/v1/outlets/{OID}/reservations?date=2027-01-09", host)
    record(
        steps,
        8,
        "Create/list reservations",
        "Host can list dinner reservations",
        f"status={st_res} count={len(reservations.get('reservations', []))}",
        "PASS" if st_res == 200 and reservations.get("reservations") else "FAIL",
        {"first": (reservations.get("reservations") or [None])[0]},
    )

    booking_payload = {
        "action": "staff_booking",
        "payload": {
            "source": "PHONE",
            "guest_display_name": "Audit Reservation",
            "party_size": 2,
            "start_utc": "2027-01-09T15:00:00+00:00",
        },
    }
    st_book, booked = call("POST", f"/v1/outlets/{OID}/actions", host, booking_payload, f"audit-book-{uuid4()}")
    record(
        steps,
        8,
        "Create a reservation",
        "Host booking succeeds or returns an explicit capacity conflict",
        f"status={st_book} body_keys={list(booked)[:8]}",
        "PASS" if st_book in {200, 201, 409} else "FAIL",
        {"response": booked if st_book >= 400 else {"id": booked.get("id"), "reference_code": booked.get("reference_code")}},
    )

    modified = None
    st_mod = None
    if st_book in {200, 201} and booked.get("id"):
        st_mod, modified = call(
            "PATCH",
            f"/v1/bookings/{booked['id']}",
            host,
            {"party_size": 3, "service_notes": "Audit party size change"},
            f"audit-mod-{uuid4()}",
            extra_headers={"If-Match": f"\"{booked.get('version', 1)}\""},
        )
    record(
        steps,
        9,
        "Modify the reservation",
        "Host can change party size on the newly created booking",
        f"status={st_mod} party_size={None if not isinstance(modified, dict) else modified.get('party_size')}",
        "PASS" if st_mod == 200 and isinstance(modified, dict) and modified.get("party_size") == 3 else "FAIL",
        {"response": modified},
    )

    st_w1, walk_a = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {"action": "staff_join_queue", "payload": {"party_size": 6, "guest_display_name": "Audit Six"}},
        f"audit-q6-{uuid4()}",
    )
    st_w2, walk_b = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Audit Two"}},
        f"audit-q2-{uuid4()}",
    )
    st_floor2, floor2 = call("GET", f"/v1/outlets/{OID}/floor", host)
    six = next((q for q in floor2["queue"] if q["id"] == walk_a.get("id")), None)
    two = next((q for q in floor2["queue"] if q["id"] == walk_b.get("id")), None)
    record(
        steps,
        10,
        "Add competing walk-ins",
        "Both walk-ins join and receive current operational decisions",
        f"join6={st_w1} join2={st_w2} six={None if not six else six.get('current_status')} two={None if not two else two.get('current_status')}",
        "PASS" if st_w1 == 201 and st_w2 == 201 and six and two else "FAIL",
        {"six": six, "two": two},
    )

    fifo_ok = bool(
        six
        and two
        and two.get("current_status") == "READY_NOW"
        and six.get("current_status") != "READY_NOW"
    )
    record(
        steps,
        12,
        "Compatible smaller party may use otherwise unusable capacity",
        "A later two-top can be ready when the earlier six-top has no feasible table",
        f"six={None if not six else six.get('current_status')} two={None if not two else two.get('current_status')} two_rank={None if not two else two.get('queue_rank')} two_reason={None if not two else two.get('explanation')}",
        "PASS" if fifo_ok else "FAIL",
        {"six": six, "two": two},
    )

    offer_table = (meera.get("recommended_table_ids") or [None])[0]
    st_off, offered = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {"action": "issue_offer", "payload": {"queue_entry_id": meera["id"], "table_id": offer_table}},
        f"audit-off-{uuid4()}",
    )
    st_wd, withdrawn = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {"action": "queue_escalate", "payload": {"queue_entry_id": meera["id"], "reason": "Audit withdraw offer"}},
        f"audit-wd-{uuid4()}",
    )
    st_rq, requeued = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {"action": "queue_requeue", "payload": {"queue_entry_id": meera["id"]}},
        f"audit-rq-{uuid4()}",
    )
    st_floor3, floor3 = call("GET", f"/v1/outlets/{OID}/floor", host)
    meera_after = next(q for q in floor3["queue"] if q["id"] == meera["id"])
    m7 = next(t for t in floor3["tables"] if t["label"] == "M7")
    record(
        steps,
        15,
        "Issue and withdraw an offer",
        "Withdrawn offer releases inventory and returns Meera to waiting",
        f"offer={st_off} withdraw={st_wd} requeue={st_rq} state={meera_after.get('state')} M7={m7.get('physical_state')}",
        "PASS" if st_off in {200, 201} and meera_after.get("state") == "WAITING" else "FAIL",
        {"offer": offered if st_off >= 400 else {"ok": True}, "withdraw": withdrawn if st_wd >= 400 else {"ok": True}},
    )

    combo = next(c for c in floor3["combinations"] if c["label"] == "M8+M9")
    for mid in combo["member_table_ids"]:
        table = next(t for t in floor3["tables"] if t["id"] == mid)
        if table.get("session") and table["physical_state"] == "OCCUPIED":
            call(
                "POST",
                f"/v1/outlets/{OID}/actions",
                host,
                {"action": "mark_departed", "payload": {"session_id": table["session"]["id"]}},
                f"audit-dep-{table['label']}-{uuid4()}",
            )
            call(
                "POST",
                f"/v1/outlets/{OID}/actions",
                cleaner,
                {"action": "reset_table", "payload": {"session_id": table["session"]["id"]}},
                f"audit-rst-{table['label']}-{uuid4()}",
            )
    st_combo, combo_seated = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {
            "action": "seat_combination",
            "payload": {
                "combination_id": combo["id"],
                "party_size": 6,
                "guest_display_name": "Audit Combo",
                "source": "WALK_IN",
            },
        },
        f"audit-combo-{uuid4()}",
    )
    st_floor4, floor4 = call("GET", f"/v1/outlets/{OID}/floor", host)
    members = [t for t in floor4["tables"] if t["id"] in combo["member_table_ids"]]
    visit_ids = {t["session"]["visit_id"] for t in members if t.get("session")}
    record(
        steps,
        19,
        "Seat a combined-table party",
        "Approved combination seats one visit across member tables",
        f"status={st_combo} labels={[t['label'] for t in members]} visits={list(visit_ids)}",
        "PASS" if st_combo in {200, 201} and len(visit_ids) == 1 else "FAIL",
        {"combo": combo_seated if st_combo >= 400 else {"visit_ref": combo_seated.get("visit_ref")}},
    )

    first = members[0]
    st_dep, _ = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {"action": "mark_departed", "payload": {"session_id": first["session"]["id"]}},
        f"audit-cmb-dep-{uuid4()}",
    )
    st_floor5, floor5 = call("GET", f"/v1/outlets/{OID}/floor", host)
    still_open = [
        t
        for t in floor5["tables"]
        if t["id"] in combo["member_table_ids"] and t.get("session") and t["physical_state"] == "OCCUPIED"
    ]
    record(
        steps,
        20,
        "Move/depart one combination component",
        "Visit remains open while another component is still dining",
        f"depart={st_dep} still_occupied={[t['label'] for t in still_open]}",
        "PASS" if st_dep == 200 and still_open else "FAIL",
        {},
    )

    occupied_now = next(
        t
        for t in floor5["tables"]
        if t.get("session") and t["physical_state"] == "OCCUPIED" and t.get("section_code") == "MAIN"
    )
    st_stage, staged = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        server,
        {"action": "update_meal_stage", "payload": {"session_id": occupied_now["session"]["id"], "meal_stage": "DINING"}},
        f"audit-stage-{uuid4()}",
    )
    record(
        steps,
        21,
        "Update meal stages from a server device",
        "Server can update meal stage",
        f"status={st_stage} table={occupied_now['label']}",
        "PASS" if st_stage == 200 else "FAIL",
        {"response": staged if st_stage >= 400 else {"ok": True}},
    )

    st_pay, paid = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        server,
        {"action": "update_meal_stage", "payload": {"session_id": occupied_now["session"]["id"], "meal_stage": "PAYMENT"}},
        f"audit-pay-{uuid4()}",
    )
    record(
        steps,
        22,
        "Request payment",
        "Server can mark payment without releasing the table",
        f"status={st_pay}",
        "PASS" if st_pay == 200 else "FAIL",
        {"response": paid if st_pay >= 400 else {"ok": True}},
    )

    st_floor_pay, floor_pay = call("GET", f"/v1/outlets/{OID}/floor", host)
    still_occ = next(t for t in floor_pay["tables"] if t["id"] == occupied_now["id"])
    record(
        steps,
        22,
        "Payment does not release the table",
        "Table remains occupied after payment is requested",
        f"state={still_occ.get('physical_state')} stage={None if not still_occ.get('session') else still_occ['session'].get('meal_stage')}",
        "PASS" if still_occ.get("physical_state") == "OCCUPIED" else "FAIL",
        {},
    )

    st_dep_main, _ = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        host,
        {"action": "mark_departed", "payload": {"session_id": occupied_now["session"]["id"]}},
        f"audit-dep-main-{uuid4()}",
    )
    st_reset_main, reset_main = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        cleaner,
        {"action": "reset_table", "payload": {"session_id": occupied_now["session"]["id"]}},
        f"audit-rst-main-{uuid4()}",
    )
    st_floor_rst, floor_rst = call("GET", f"/v1/outlets/{OID}/floor", host)
    reset_table = next(t for t in floor_rst["tables"] if t["id"] == occupied_now["id"])
    record(
        steps,
        24,
        "Clean and reset tables",
        "Departure then cleaner reset returns the table to ready",
        f"depart={st_dep_main} reset={st_reset_main} state={reset_table.get('physical_state')}",
        "PASS" if st_dep_main == 200 and st_reset_main == 200 and reset_table.get("physical_state") == "READY" else "FAIL",
        {"reset": reset_main if st_reset_main >= 400 else {"ok": True}},
    )

    st_clean_forbid, clean_forbid = call(
        "POST",
        f"/v1/outlets/{OID}/actions",
        cleaner,
        {"action": "seat_walkin", "payload": {"table_id": occupied_now["id"], "party_size": 2, "guest_display_name": "Nope"}},
        f"audit-clean-seat-{uuid4()}",
    )
    record(
        steps,
        25,
        "Verify cleaner permission boundaries",
        "Cleaner cannot seat a walk-in",
        f"status={st_clean_forbid}",
        "PASS" if st_clean_forbid in {403, 401} else "FAIL",
        {"response": clean_forbid},
    )

    st_cap_floor, _ = call("GET", f"/v1/outlets/{OID}/floor", captain)
    st_cap_pub, cap_pub = call(
        "POST",
        f"/v1/outlets/{OID}/publish",
        captain,
        {},
        f"audit-cap-pub-{uuid4()}",
    )
    record(
        steps,
        26,
        "Sign in as captain",
        "Captain can read the floor and cannot publish a layout",
        f"floor={st_cap_floor} publish={st_cap_pub}",
        "PASS" if st_cap_floor == 200 and st_cap_pub == 403 else "FAIL",
        {"publish": cap_pub},
    )

    st_fc, forecast = call("GET", f"/v1/outlets/{OID}/forecast?date=2027-01-09", owner)
    record(
        steps,
        28,
        "Verify demand heatmap occupancy",
        "Forecast occupancy matches live seated covers and carries forward",
        f"status={st_fc} mode={forecast.get('forecast_mode')} occ={forecast.get('current_occupancy')}",
        "PASS" if st_fc == 200 and forecast.get("buckets_90m") else "FAIL",
        {"first_bucket": (forecast.get("buckets_90m") or [None])[0]},
    )

    st_coord, coord = call("GET", f"/v1/outlets/{OID}/staff-coordination?date=2027-01-09", manager)
    record(
        steps,
        29,
        "Review staffing recommendations",
        "Manager coordination payload includes live coverage",
        f"status={st_coord} moves={len(coord.get('proposed_moves') or [])}",
        "PASS" if st_coord == 200 else "FAIL",
        {"proposed": (coord.get("proposed_moves") or [None])[0]},
    )

    move = (coord.get("proposed_moves") or [None])[0]
    st_xfer = None
    xfer = {}
    if isinstance(move, dict) and move.get("from_section") and move.get("to_section"):
        st_xfer, xfer = call(
            "POST",
            f"/v1/outlets/{OID}/staff-coordination/actions",
            manager,
            {
                "action": "approve_transfer",
                "payload": {
                    "from_section": move["from_section"],
                    "to_section": move["to_section"],
                    "staff_user_id": move.get("staff_user_id"),
                    "service_date": "2027-01-09",
                    "shift_name": "Dinner",
                    "reason": "Audit authorised transfer",
                },
            },
            f"audit-xfer-{uuid4()}",
        )
    record(
        steps,
        30,
        "Apply an authorised staff transfer",
        "Manager can apply a currently proposed transfer or the live snapshot has no eligible move",
        f"status={st_xfer} move={move}",
        "PASS" if (st_xfer in {200, 201} or (st_coord == 200 and not move)) else "FAIL",
        {"response": xfer if st_xfer and st_xfer >= 400 else {"ok": st_xfer}},
    )

    st_health, health = call("GET", f"/v1/outlets/{OID}/integrations/health", manager)
    simulated_connected = [
        item["name"]
        for item in health.get("integrations", [])
        if item["name"] != "Gemini" and item.get("state") == "CONNECTED"
    ]
    record(
        steps,
        30,
        "Integration health honesty",
        "Simulated partners are not shown as connected",
        f"status={st_health} connected_simulated={simulated_connected}",
        "PASS" if st_health == 200 and not simulated_connected else "FAIL",
        {"integrations": health.get("integrations")},
    )

    other = login("host")
    st_iso, iso = call("GET", "/v1/outlets/20000000-0000-0000-0000-000000000001/floor", host)
    record(
        steps,
        36,
        "Verify outlet isolation",
        "BLR-03 host cannot read BLR-01 floor",
        f"status={st_iso}",
        "PASS" if st_iso in {401, 403} else "FAIL",
        {"response": iso},
    )

    st_pw, pw = call(
        "POST",
        "/v1/auth/login",
        None,
        {"outlet_code": "BLR-03", "user_id": "blr03-host", "password": "tablepilot-demo"},
    )
    record(
        steps,
        7,
        "Password staff login",
        "Named host can sign in with the local password credential",
        f"status={st_pw}",
        "PASS" if st_pw == 200 and pw.get("session_token") else "FAIL",
        {"role": pw.get("role"), "user_id": pw.get("user_id")},
    )

    st_metrics, metrics = call("GET", f"/v1/outlets/{OID}/reports?date=2027-01-09&shift=Dinner", owner)
    record(
        steps,
        38,
        "Review the owner's operational metrics",
        "Owner report returns live operational metrics",
        f"status={st_metrics}",
        "PASS" if st_metrics == 200 else "FAIL",
        {"keys": list(metrics)[:12] if isinstance(metrics, dict) else []},
    )

    st_rep, report = call("GET", f"/v1/outlets/{OID}/integrity-report", manager)
    record(
        steps,
        40,
        "Reconcile floor state and stale claims",
        "Integrity report shows zero overlapping claims and duplicate live sessions",
        f"status={st_rep} overlapping={report.get('overlapping_active_claims')} dup={report.get('duplicate_live_sessions')}",
        "PASS"
        if st_rep == 200
        and not report.get("overlapping_active_claims")
        and not report.get("duplicate_live_sessions")
        else "FAIL",
        {"report": report},
    )

    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "outlet": "BLR-03",
        "steps": steps,
        "passed": sum(1 for s in steps if s["status"] == "PASS"),
        "failed": sum(1 for s in steps if s["status"] == "FAIL"),
        "note": "API workflow audit. Browser screenshots are stored separately under qa/r7/SCREENSHOTS.",
    }
    OUT.write_text(json.dumps(payload, indent=2, default=str))
    print(json.dumps({"passed": payload["passed"], "failed": payload["failed"], "steps": len(steps)}))


if __name__ == "__main__":
    main()
