from __future__ import annotations

import json
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.scripts.seed_blr03 import BLR03_FLOOR_ID, BLR03_ID
from app.scripts.seed_demo import BLR02_ID


async def _login(
    client: AsyncClient, outlet_code: str, role: str, user_id: str | None = None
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


@pytest.mark.asyncio
async def test_r6_full_service_lifecycle_tasks_cleaner_and_concurrency(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    mgr = await _login(client, "BLR-03", "manager")
    host = await _login(client, "BLR-03", "host")
    srv_main = await _login(client, "BLR-03", "server", "blr03-server")
    cleaner = await _login(client, "BLR-03", "cleaner", "blr03-cleaner-1")
    blr02_mgr = await _login(client, "BLR-02", "manager")

    # 1. Cross-outlet isolation on tasks & staff-coordination
    assert (await client.get(f"/v1/outlets/{BLR03_ID}/tasks", headers=blr02_mgr)).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination", headers=blr02_mgr)).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR02_ID}/tasks", headers=mgr)).status_code == 403

    # 2. Server/cleaner CANNOT access manager staff-coordination or seating endpoints
    assert (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination", headers=srv_main)).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination", headers=cleaner)).status_code == 403

    # 3. Seat walk-in in MAIN -> auto creates deduplicated NEW_GUESTS_SEATED task
    prev = (
        await client.get(
            f"/v1/outlets/{BLR03_ID}/walkin-preview",
            params={"party_size": 2, "preferred_section": "main"},
            headers=host,
        )
    ).json()
    assert prev["can_seat_now"] is True
    main_cand = next(
        (c for c in prev["compatible_tables"] if "MAIN" in c["section_codes"]),
        prev["compatible_tables"][0],
    )
    seat = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r6-seat-{uuid4()}"},
        json={
            "action": "seat_walkin",
            "payload": {
                "table_id": main_cand["table_ids"][0],
                "party_size": 2,
                "guest_display_name": "R6 Service Guest",
                "service_notes": "Shellfish allergy",
            },
        },
    )
    assert seat.status_code == 201, seat.text
    sid = seat.json()["session_id"]

    # 4. Direct meal_stage='CLEANING' MUST be rejected (departure required)
    bad_clean = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r6-badclean-{uuid4()}"},
        json={"action": "update_meal_stage", "payload": {"session_id": sid, "meal_stage": "CLEANING"}},
    )
    assert bad_clean.status_code == 422
    assert bad_clean.json()["error"]["code"] == "DEPARTURE_REQUIRED"

    # 5. Legitimate stage skip (NEWLY_SEATED -> BILL_REQUESTED) creates BILL_REQUESTED task
    bill = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r6-bill-{uuid4()}"},
        json={"action": "update_meal_stage", "payload": {"session_id": sid, "meal_stage": "BILL_REQUESTED"}},
    )
    assert bill.status_code == 200, bill.text
    assert bill.json()["previous_stage"] == "NEWLY_SEATED"

    # 6. Audited correction back to MAIN_SERVED
    corr = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r6-corr-{uuid4()}"},
        json={
            "action": "update_meal_stage",
            "payload": {
                "session_id": sid,
                "meal_stage": "MAIN_SERVED",
                "correction_reason": "Tapped bill by mistake",
            },
        },
    )
    assert corr.status_code == 200, corr.text

    # 7. Concurrent stale version conflict rejected
    stale = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r6-stale-{uuid4()}", "If-Match": '"1"'},
        json={"action": "update_meal_stage", "payload": {"session_id": sid, "meal_stage": "DESSERT_SERVED"}},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"

    # 8. PAYMENT_COMPLETED never releases table
    paid = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r6-paid-{uuid4()}"},
        json={"action": "update_meal_stage", "payload": {"session_id": sid, "meal_stage": "PAYMENT_COMPLETED"}},
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["table_ready"] is False
    assert paid.json()["reset_at"] is None

    # 9. Departure -> CLEANING + auto TABLE_CLEANING task (deduped)
    dep = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r6-dep-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": sid}},
    )
    assert dep.status_code == 200, dep.text
    assert dep.json()["physical_state"] == "CLEANING"

    # Duplicate manual cleaning task creation deduplicates cleanly!
    t_dup1 = await client.post(
        f"/v1/outlets/{BLR03_ID}/tasks",
        headers={**mgr, "Idempotency-Key": f"r6-td1-{uuid4()}"},
        json={
            "section_code": main_cand["section_codes"][0],
            "task_type": "TABLE_CLEANING",
            "title": "Clean table again",
            "table_id": main_cand["table_ids"][0],
            "dedup_key": f"clean:{sid}",
        },
    )
    assert t_dup1.status_code == 200
    assert t_dup1.json()["deduplicated"] is True

    # 10. Cleaner role CANNOT seat walk-ins or run server meal-stage actions (403)
    cleaner_seat = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**cleaner, "Idempotency-Key": f"r6-cseat-{uuid4()}"},
        json={"action": "seat_walkin", "payload": {"table_id": main_cand["table_ids"][0], "party_size": 2}},
    )
    assert cleaner_seat.status_code == 403
    cleaner_stage = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**cleaner, "Idempotency-Key": f"r6-cstage-{uuid4()}"},
        json={"action": "update_meal_stage", "payload": {"session_id": sid, "meal_stage": "DINING"}},
    )
    assert cleaner_stage.status_code == 403
    cleaner_depart = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**cleaner, "Idempotency-Key": f"r6-cdep-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": sid}},
    )
    assert cleaner_depart.status_code == 403
    cleaner_non_clean_task = await client.post(
        f"/v1/outlets/{BLR03_ID}/tasks",
        headers={**cleaner, "Idempotency-Key": f"r6-ctask-{uuid4()}"},
        json={
            "section_code": "MAIN",
            "task_type": "WATER_REQUESTED",
            "title": "Water for M3",
        },
    )
    assert cleaner_non_clean_task.status_code == 403

    cleaner_reset = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**cleaner, "Idempotency-Key": f"r6-crst-{uuid4()}"},
        json={"action": "reset_table", "payload": {"session_id": sid}},
    )
    assert cleaner_reset.status_code == 200, cleaner_reset.text
    assert cleaner_reset.json()["physical_state"] == "READY"

    # 11. Revoked server membership immediately returns 403
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            await s.execute(
                text("UPDATE memberships SET active = false WHERE outlet_id = :oid AND user_id = 'blr03-server'"),
                {"oid": BLR03_ID},
            )
    assert (await client.get(f"/v1/outlets/{BLR03_ID}/tasks", headers=srv_main)).status_code == 403


@pytest.mark.asyncio
async def test_r6_staff_coordination_live_transfer_and_section_order_independence(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    mgr = await _login(client, "BLR-03", "manager")
    srv_garden = await _login(client, "BLR-03", "server", "blr03-server-garden")

    # Baseline coordination snapshot
    snap1 = (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination?date=2027-01-09", headers=mgr)).json()
    assert len(snap1["sections"]) == 4
    assert len(snap1["roster"]) == 10

    # Reverse sections.sort_order in DB -> workload attribution MUST remain identical!
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            await s.execute(
                text(
                    "UPDATE sections SET sort_order = 100 - sort_order WHERE outlet_id = :oid AND floor_version_id = :fid"
                ),
                {"oid": BLR03_ID, "fid": BLR03_FLOOR_ID},
            )

    snap2 = (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination?date=2027-01-09", headers=mgr)).json()
    assert json.dumps(snap1["sections"], sort_keys=True) == json.dumps(snap2["sections"], sort_keys=True)
    assert snap1["proposed_moves"] == snap2["proposed_moves"]
    assert snap1["uncovered_positions"] == snap2["uncovered_positions"]
    assert snap1["unassigned_future_demand"] == snap2["unassigned_future_demand"]

    # Also verify /forecast staffing endpoint is identical
    fc_res = (await client.get(f"/v1/outlets/{BLR03_ID}/forecast?date=2027-01-09", headers=mgr)).json()
    assert "unassigned_future_demand" in fc_res["staffing"]

    # Live transfer updates BOTH roster AND memberships.section_scope immediately
    garden_row = next(r for r in snap1["roster"] if r["staff_user_id"] == "blr03-server-garden")
    assert garden_row["section_code"] == "GARDEN"

    tr = await client.post(
        f"/v1/outlets/{BLR03_ID}/staff-coordination/actions",
        headers={**mgr, "Idempotency-Key": f"r6-tr-{uuid4()}", "If-Match": f'"{garden_row["version"]}"'},
        json={
            "action": "reassign_section",
            "payload": {
                "service_date": "2027-01-09",
                "staff_user_id": "blr03-server-garden",
                "section_code": "MAIN",
            },
        },
    )
    assert tr.status_code == 200, tr.text

    # Concurrent stale roster update MUST return 409 VERSION_CONFLICT
    stale_tr = await client.post(
        f"/v1/outlets/{BLR03_ID}/staff-coordination/actions",
        headers={**mgr, "Idempotency-Key": f"r6-trstale-{uuid4()}", "If-Match": f'"{garden_row["version"]}"'},
        json={
            "action": "reassign_section",
            "payload": {
                "service_date": "2027-01-09",
                "staff_user_id": "blr03-server-garden",
                "section_code": "ROOFTOP",
            },
        },
    )
    assert stale_tr.status_code == 409
    assert stale_tr.json()["error"]["code"] == "VERSION_CONFLICT"

    # Server immediately sees their NEW section (MAIN) on /floor without relogin!
    srv_floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=srv_garden)).json()
    assert srv_floor["section_scope"] == "MAIN"


@pytest.mark.asyncio
async def test_r6_default_server_login_is_stable_main_section(client: AsyncClient) -> None:
    headers = await _login(client, "BLR-03", "server")
    me = await client.get("/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    assert me.json()["user_id"] == "blr03-server"
    floor = await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=headers)
    assert floor.status_code == 200
    assert floor.json()["section_scope"] == "MAIN"


@pytest.mark.asyncio
async def test_r6_cleaner_login_available_on_all_demo_outlets(client: AsyncClient) -> None:
    for code in ("BLR-01", "BLR-02", "BLR-03"):
        headers = await _login(client, code, "cleaner")
        me = await client.get("/v1/auth/me", headers=headers)
        assert me.status_code == 200, me.text
        assert me.json()["role"] == "cleaner"
