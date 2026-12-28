from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.scripts.seed_blr03 import BLR03_ID
from app.scripts.seed_demo import BLR01_ID, BLR01_TABLES


async def _login(client: AsyncClient, outlet: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet, "role": role})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_combo_visit_cleaning_and_single_cover_count(client: AsyncClient) -> None:
    host = await _login(client, "BLR-03", "host")
    cleaner = await _login(client, "BLR-03", "cleaner")
    floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    m8 = next(t for t in floor["tables"] if t["label"] == "M8")
    if m8["session"]:
        dep_prep = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-prep-dep-{uuid4()}"},
            json={"action": "mark_departed", "payload": {"session_id": m8["session"]["id"]}},
        )
        assert dep_prep.status_code == 200, dep_prep.text
        rst_prep = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-prep-rst-{uuid4()}"},
            json={"action": "reset_table", "payload": {"session_id": m8["session"]["id"]}},
        )
        assert rst_prep.status_code == 200, rst_prep.text
        floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    combo = next((c for c in floor["combinations"] if c["label"] == "M8+M9" and c["approved"]), None)
    assert combo is not None, "Fixture must expose approved combination M8+M9"
    assert all(
        next(t for t in floor["tables"] if t["id"] == mid)["physical_state"] == "READY"
        for mid in combo["member_table_ids"]
    ), "M8+M9 must be physically ready after the setup reset"
    seated = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-combo-{uuid4()}"},
        json={
            "action": "seat_combination",
            "payload": {
                "combination_id": combo["id"],
                "party_size": min(6, combo["effective_seats"]),
                "guest_display_name": "R7 Combo Party",
                "source": "WALK_IN",
            },
        },
    )
    assert seated.status_code in (200, 201), seated.text
    after = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    members = [t for t in after["tables"] if t["id"] in combo["member_table_ids"]]
    visit_ids = {t["session"]["visit_id"] for t in members if t["session"]}
    assert len(visit_ids) == 1
    first = members[0]
    dep = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-dep-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": first["session"]["id"]}},
    )
    assert dep.status_code == 200, dep.text
    mid = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    still = [t for t in mid["tables"] if t["id"] in combo["member_table_ids"] and t["session"]]
    assert any(t["session"] and t["physical_state"] == "OCCUPIED" for t in still) or len(combo["member_table_ids"]) == 1
    for table in mid["tables"]:
        if table["id"] in combo["member_table_ids"] and table["session"] and table["physical_state"] == "CLEANING":
            rst = await client.post(
                f"/v1/outlets/{BLR03_ID}/actions",
                headers={**cleaner, "Idempotency-Key": f"r7-rst-{table['label']}-{uuid4()}"},
                json={"action": "reset_table", "payload": {"session_id": table["session"]["id"]}},
            )
            assert rst.status_code == 200, rst.text
    remaining = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    for table in remaining["tables"]:
        if table["id"] in combo["member_table_ids"] and table["session"]:
            if table["physical_state"] == "OCCUPIED":
                await client.post(
                    f"/v1/outlets/{BLR03_ID}/actions",
                    headers={**host, "Idempotency-Key": f"r7-dep2-{uuid4()}"},
                    json={"action": "mark_departed", "payload": {"session_id": table["session"]["id"]}},
                )
    final_floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    for table in final_floor["tables"]:
        if table["id"] in combo["member_table_ids"] and table["session"]:
            rst = await client.post(
                f"/v1/outlets/{BLR03_ID}/actions",
                headers={**host, "Idempotency-Key": f"r7-final-{uuid4()}"},
                json={"action": "reset_table", "payload": {"session_id": table["session"]["id"]}},
            )
            assert rst.status_code == 200, rst.text


@pytest.mark.asyncio
async def test_withdrawn_offer_releases_inventory(client: AsyncClient) -> None:
    host = await _login(client, "BLR-01", "host")
    joined = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-join-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Offer Guest"}},
    )
    assert joined.status_code == 201, joined.text
    qid = joined.json()["id"]
    offer = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-off-{uuid4()}"},
        json={"action": "issue_offer", "payload": {"queue_entry_id": qid, "table_id": str(BLR01_TABLES["T1"])}},
    )
    # T1 may be incompatible for the reference fixture; skip only if the planner rejects it.
    if offer.status_code not in (200, 201):
        rec = await client.get(
            f"/v1/outlets/{BLR01_ID}/recommendations",
            params={"queue_entry_id": qid},
            headers=host,
        )
        ids = rec.json().get("compatible_table_ids") or []
        assert ids, rec.text
        offer = await client.post(
            f"/v1/outlets/{BLR01_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-off2-{uuid4()}"},
            json={"action": "issue_offer", "payload": {"queue_entry_id": qid, "table_id": ids[0]}},
        )
    assert offer.status_code in (200, 201), offer.text
    withdrawn = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-wd-{uuid4()}"},
        json={
            "action": "queue_escalate",
            "payload": {"queue_entry_id": qid, "reason": "Guest stepped out; withdraw offer"},
        },
    )
    assert withdrawn.status_code == 200, withdrawn.text
    requeued = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-rq-{uuid4()}"},
        json={"action": "queue_requeue", "payload": {"queue_entry_id": qid}},
    )
    assert requeued.status_code == 200, requeued.text
    floor = (await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host)).json()
    row = next(q for q in floor["queue"] if q["id"] == qid)
    assert row["state"] == "WAITING"
    assert row["offer"] is None


@pytest.mark.asyncio
async def test_stale_queue_edit_rejected(client: AsyncClient) -> None:
    host = await _login(client, "BLR-03", "host")
    floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    waiting = next(q for q in floor["queue"] if q["state"] == "WAITING")
    stale = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-stale-{uuid4()}", "If-Match": '"1"'},
        json={
            "action": "queue_update",
            "payload": {"queue_entry_id": waiting["id"], "party_size": waiting["party_size"]},
        },
    )
    if waiting["version"] != 1:
        assert stale.status_code in {409, 412}
    else:
        # Fixture queue versions start at 1; a mismatched If-Match must still be rejected.
        mismatch = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-stale2-{uuid4()}", "If-Match": '"99"'},
            json={
                "action": "queue_update",
                "payload": {"queue_entry_id": waiting["id"], "party_size": waiting["party_size"]},
            },
        )
        assert mismatch.status_code in {409, 412}


@pytest.mark.asyncio
async def test_duplicate_transfer_rejected(client: AsyncClient) -> None:
    mgr = await _login(client, "BLR-03", "manager")
    coord = (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination?date=2027-01-09", headers=mgr)).json()
    assert coord.get("proposed_moves"), "Fixture must expose a safe surplus staff transfer"
    move = coord["proposed_moves"][0]
    first = await client.post(
        f"/v1/outlets/{BLR03_ID}/staff-coordination/actions",
        headers={**mgr, "Idempotency-Key": f"r7-tr-{uuid4()}"},
        json={
            "action": "approve_transfer",
            "payload": {"from_section": move["from_section"], "to_section": move["to_section"], "reason": move["reason"]},
        },
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        f"/v1/outlets/{BLR03_ID}/staff-coordination/actions",
        headers={**mgr, "Idempotency-Key": f"r7-tr2-{uuid4()}"},
        json={
            "action": "approve_transfer",
            "payload": {"from_section": move["from_section"], "to_section": move["to_section"], "reason": move["reason"]},
        },
    )
    assert second.status_code in {409, 422}


@pytest.mark.asyncio
async def test_combo_reset_releases_all_visit_claims_and_reseats(
    client: AsyncClient, test_engine
) -> None:
    from sqlalchemy import text
    from app.adapters.db import set_tenant_context
    from sqlalchemy.ext.asyncio import AsyncSession

    host = await _login(client, "BLR-03", "host")
    cleaner = await _login(client, "BLR-03", "cleaner")
    floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    combo = next((c for c in floor["combinations"] if c["label"] == "M8+M9" and c["approved"]), None)
    assert combo is not None, "Fixture must expose approved combination M8+M9"

    # Ensure both M8 and M9 start clean/READY
    for table in floor["tables"]:
        if table["id"] in combo["member_table_ids"] and table["session"]:
            if table["physical_state"] == "OCCUPIED":
                await client.post(
                    f"/v1/outlets/{BLR03_ID}/actions",
                    headers={**host, "Idempotency-Key": f"aud-h02-prep-dep-{table['label']}-{uuid4()}"},
                    json={"action": "mark_departed", "payload": {"session_id": table["session"]["id"]}},
                )
            await client.post(
                f"/v1/outlets/{BLR03_ID}/actions",
                headers={**cleaner, "Idempotency-Key": f"aud-h02-prep-rst-{table['label']}-{uuid4()}"},
                json={"action": "reset_table", "payload": {"session_id": table["session"]["id"]}},
            )

    party_size = min(6, combo["effective_seats"])
    joined = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"aud-h02-q-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": party_size, "guest_display_name": "Combo Queue Party"}},
    )
    assert joined.status_code in (200, 201), joined.text
    qid = joined.json()["id"]

    seated = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"aud-h02-seat-{uuid4()}"},
        json={
            "action": "seat_combination",
            "payload": {
                "combination_id": combo["id"],
                "party_size": party_size,
                "guest_display_name": "Combo Queue Party",
                "queue_entry_id": qid,
                "source": "WALK_IN",
            },
        },
    )
    assert seated.status_code == 201, seated.text

    # Queue entry must be marked SEATED in DB (and no longer in active/waiting floor queue)
    after_seat = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    assert not any(q["id"] == qid for q in after_seat["queue"]), "Seated party should leave active waitlist"
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_tenant_context(s, BLR03_ID)
            q_state = await s.scalar(
                text("SELECT state FROM queue_entries WHERE outlet_id = :oid AND id = :qid"),
                {"oid": BLR03_ID, "qid": qid},
            )
            assert q_state == "SEATED", f"Expected queue_entries.state='SEATED', got {q_state!r}"

    # Depart both component tables, then reset both
    members = [t for t in after_seat["tables"] if t["id"] in combo["member_table_ids"]]
    for t in members:
        dep = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"aud-h02-dep-{t['label']}-{uuid4()}"},
            json={"action": "mark_departed", "payload": {"session_id": t["session"]["id"]}},
        )
        assert dep.status_code == 200, dep.text
    for t in members:
        rst = await client.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**cleaner, "Idempotency-Key": f"aud-h02-rst-{t['label']}-{uuid4()}"},
            json={"action": "reset_table", "payload": {"session_id": t["session"]["id"]}},
        )
        assert rst.status_code == 200, rst.text

    # Assert zero active VISIT claims remain for M8 and M9
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_tenant_context(s, BLR03_ID)
            active_claims = await s.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM claims
                    WHERE outlet_id = :oid
                      AND owner_type = 'VISIT'
                      AND active = true
                      AND table_id::text = ANY(:tids)
                    """
                ),
                {"oid": BLR03_ID, "tids": list(combo["member_table_ids"])},
            )
            assert int(active_claims or 0) == 0, f"Expected 0 active VISIT claims, found {active_claims}"

    # Immediately re-seat the combination
    reseated = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"aud-h02-reseat-{uuid4()}"},
        json={
            "action": "seat_combination",
            "payload": {
                "combination_id": combo["id"],
                "party_size": party_size,
                "guest_display_name": "Combo Re-seat Party",
                "source": "WALK_IN",
            },
        },
    )
    assert reseated.status_code == 201, reseated.text

