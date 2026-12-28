from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.scripts.seed_demo import BLR01_ID, BLR01_TABLES


async def _login(client: AsyncClient, role: str = "host") -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": role})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_fifty_concurrent_holds_one_winner(client: AsyncClient) -> None:
    app = create_app()
    transport = ASGITransport(app=app)

    async def attempt(idx: int) -> int:
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            r = await ac.post(
                "/v1/public/blr-01/holds",
                headers={"Idempotency-Key": f"r7-hold-{idx}-{uuid4()}"},
                json={
                    "start_utc": "2027-01-09T16:00:00+00:00",
                    "party_size": 4,
                    "required_features": ["step_free"],
                    "optional_preferences": [],
                },
            )
            return r.status_code

    statuses = await asyncio.gather(*(attempt(i) for i in range(50)))
    assert statuses.count(201) == 1
    assert statuses.count(409) == 49


@pytest.mark.asyncio
async def test_two_hosts_cannot_seat_or_offer_same_table(client: AsyncClient) -> None:
    host = await _login(client)
    app = create_app()
    transport = ASGITransport(app=app)
    joined = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-q-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Race Guest"}},
    )
    qid = joined.json()["id"]

    async def offer() -> int:
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            r = await ac.post(
                f"/v1/outlets/{BLR01_ID}/actions",
                headers={**host, "Idempotency-Key": f"r7-off-{uuid4()}"},
                json={"action": "issue_offer", "payload": {"queue_entry_id": qid, "table_id": str(BLR01_TABLES["T1"])}},
            )
            return r.status_code

    offer_statuses = await asyncio.gather(offer(), offer())
    assert sorted(offer_statuses)[0] in {200, 201}
    assert 409 in offer_statuses or offer_statuses.count(201) + offer_statuses.count(200) == 1

    async def seat() -> int:
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            r = await ac.post(
                f"/v1/outlets/{BLR01_ID}/actions",
                headers={**host, "Idempotency-Key": f"r7-seat-{uuid4()}"},
                json={
                    "action": "seat_walkin",
                    "payload": {"table_id": str(BLR01_TABLES["T1"]), "party_size": 2, "guest_display_name": "Race Walkin"},
                },
            )
            return r.status_code

    seat_status = await seat()
    assert seat_status == 409, f"Expected 409 when seating a table with an active offer, got {seat_status}"


@pytest.mark.asyncio
async def test_two_hosts_cannot_seat_same_table(client: AsyncClient) -> None:
    host = await _login(client)
    app = create_app()
    transport = ASGITransport(app=app)

    async def seat() -> int:
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            r = await ac.post(
                f"/v1/outlets/{BLR01_ID}/actions",
                headers={**host, "Idempotency-Key": f"r7-seat-{uuid4()}"},
                json={
                    "action": "seat_walkin",
                    "payload": {"table_id": str(BLR01_TABLES["T1"]), "party_size": 2, "guest_display_name": "Race Walkin"},
                },
            )
            return r.status_code

    seat_statuses = await asyncio.gather(seat(), seat())
    assert sorted(seat_statuses) == [201, 409]


async def _race(n: int, factory):
    app = create_app()
    transport = ASGITransport(app=app)

    async def one(idx: int) -> int:
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            return await factory(ac, idx)

    return await asyncio.gather(*(one(i) for i in range(n)))


def _assert_one_winner(statuses: list[int], success: set[int], rejected: set[int] | None = None) -> None:
    allowed_reject = rejected or {409, 412}
    winners = [s for s in statuses if s in success]
    assert len(winners) == 1, statuses
    assert all(s in success or s in allowed_reject for s in statuses), statuses


@pytest.mark.asyncio
async def test_fifty_concurrent_seats_one_winner(client: AsyncClient) -> None:
    host = await _login(client)

    async def seat(ac: AsyncClient, idx: int) -> int:
        r = await ac.post(
            f"/v1/outlets/{BLR01_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-seat50-{idx}-{uuid4()}"},
            json={
                "action": "seat_walkin",
                "payload": {"table_id": str(BLR01_TABLES["T1"]), "party_size": 2, "guest_display_name": f"Seat {idx}"},
            },
        )
        return r.status_code

    _assert_one_winner(await _race(50, seat), {200, 201})


@pytest.mark.asyncio
async def test_fifty_concurrent_offers_one_winner(client: AsyncClient) -> None:
    host = await _login(client)
    joined = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-join50-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Offer Race"}},
    )
    qid = joined.json()["id"]
    rec = await client.get(
        f"/v1/outlets/{BLR01_ID}/recommendations",
        params={"queue_entry_id": qid},
        headers=host,
    )
    table_id = (rec.json().get("compatible_table_ids") or rec.json().get("recommended_table_ids") or [str(BLR01_TABLES["T1"])])[0]

    async def offer(ac: AsyncClient, idx: int) -> int:
        r = await ac.post(
            f"/v1/outlets/{BLR01_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-off50-{idx}-{uuid4()}"},
            json={"action": "issue_offer", "payload": {"queue_entry_id": qid, "table_id": table_id}},
        )
        return r.status_code

    _assert_one_winner(await _race(50, offer), {200, 201})


@pytest.mark.asyncio
async def test_fifty_concurrent_resets_one_winner(client: AsyncClient) -> None:
    host = await _login(client)
    seated = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-seat-reset-{uuid4()}"},
        json={
            "action": "seat_walkin",
            "payload": {"table_id": str(BLR01_TABLES["T1"]), "party_size": 2, "guest_display_name": "Reset Race"},
        },
    )
    assert seated.status_code in {200, 201}, seated.text
    session_id = seated.json().get("session_id") or seated.json().get("id")
    departed = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-dep-reset-{uuid4()}"},
        json={"action": "mark_departed", "payload": {"session_id": session_id}},
    )
    assert departed.status_code == 200, departed.text

    async def reset(ac: AsyncClient, idx: int) -> int:
        r = await ac.post(
            f"/v1/outlets/{BLR01_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-rst50-{idx}-{uuid4()}"},
            json={"action": "reset_table", "payload": {"session_id": session_id}},
        )
        return r.status_code

    _assert_one_winner(await _race(50, reset), {200, 201}, {404, 409, 412})


@pytest.mark.asyncio
async def test_fifty_concurrent_transfers_one_winner(client: AsyncClient) -> None:
    from app.scripts.seed_blr03 import BLR03_ID

    login = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-03", "role": "manager"})
    client.cookies.clear()
    mgr = {"Authorization": f"Bearer {login.json()['session_token']}"}
    coord = (await client.get(f"/v1/outlets/{BLR03_ID}/staff-coordination?date=2027-01-09", headers=mgr)).json()
    assert coord.get("proposed_moves"), coord
    move = coord["proposed_moves"][0]

    async def transfer(ac: AsyncClient, idx: int) -> int:
        r = await ac.post(
            f"/v1/outlets/{BLR03_ID}/staff-coordination/actions",
            headers={**mgr, "Idempotency-Key": f"r7-tr50-{idx}-{uuid4()}"},
            json={
                "action": "approve_transfer",
                "payload": {
                    "from_section": move["from_section"],
                    "to_section": move["to_section"],
                    "reason": move["reason"],
                    "service_date": "2027-01-09",
                    "shift_name": "Dinner",
                },
            },
        )
        return r.status_code

    _assert_one_winner(await _race(50, transfer), {200, 201})


@pytest.mark.asyncio
async def test_fifty_concurrent_reservation_edits_one_winner(client: AsyncClient) -> None:
    from app.scripts.seed_blr03 import BLR03_ID

    login = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-03", "role": "host"})
    client.cookies.clear()
    host = {"Authorization": f"Bearer {login.json()['session_token']}"}
    reservations = (await client.get(f"/v1/outlets/{BLR03_ID}/reservations", headers=host)).json()["reservations"]
    target = reservations[0]

    async def edit(ac: AsyncClient, idx: int) -> int:
        r = await ac.post(
            f"/v1/outlets/{BLR03_ID}/actions",
            headers={**host, "Idempotency-Key": f"r7-ed50-{idx}-{uuid4()}", "If-Match": f'"{target["version"]}"'},
            json={"action": "modify_staff_booking", "payload": {"booking_id": target["id"], "party_size": target["party_size"]}},
        )
        return r.status_code

    _assert_one_winner(await _race(50, edit), {200, 201})


@pytest.mark.asyncio
async def test_fifty_concurrent_layout_publishes_one_winner(client: AsyncClient) -> None:
    login = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "manager"})
    client.cookies.clear()
    mgr = {"Authorization": f"Bearer {login.json()['session_token']}"}
    draft = (await client.get(f"/v1/outlets/{BLR01_ID}/floor-draft", headers=mgr)).json()
    saved = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r7-draft-{uuid4()}"},
        json={
            "sections": draft["sections"],
            "tables": draft["tables"],
            "combinations": draft["combinations"],
            "layout_metadata": draft.get("layout_metadata") or {},
        },
    )
    assert saved.status_code == 200, saved.text
    draft_id = saved.json()["draft_id"]
    draft_rev = saved.json()["draft_revision"]

    async def publish(ac: AsyncClient, idx: int) -> int:
        r = await ac.post(
            f"/v1/outlets/{BLR01_ID}/publish",
            headers={**mgr, "Idempotency-Key": f"r7-pub50-{idx}-{uuid4()}"},
            json={"draft_id": draft_id, "expected_draft_revision": draft_rev},
        )
        return r.status_code

    _assert_one_winner(await _race(50, publish), {200, 201}, {404, 409, 412})
