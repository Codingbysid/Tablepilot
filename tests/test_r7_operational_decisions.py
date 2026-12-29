from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from test_tablepilot_floor import dinner

from app.domain.forecast_engine import OccupancyState, build_horizon_buckets, carry_occupancy
from app.domain.operational_decisions import (
    OperationalParty,
    compute_party_decision,
    compute_queue_decisions,
    natural_table_key,
)
from app.domain.planner import (
    CombinationSpec,
    OutletSnapshot,
    PolicySpec,
    ServiceWindowSpec,
    TableSpec,
)
from app.scripts.seed_blr03 import BLR03_ID
from app.scripts.seed_demo import BLR01_ID

IST = ZoneInfo("Asia/Kolkata")


async def _login(client: AsyncClient, outlet_code: str, role: str, user_id: str | None = None) -> dict[str, str]:
    payload: dict[str, str] = {"outlet_code": outlet_code, "role": role}
    if user_id:
        payload["user_id"] = user_id
    r = await client.post("/v1/auth/demo-login", json=payload)
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


def test_natural_table_order() -> None:
    labels = ["M10", "M2", "M1", "M3"]
    assert sorted(labels, key=natural_table_key) == ["M1", "M2", "M3", "M10"]


def test_compatible_fifo_smaller_party_can_use_unusable_capacity() -> None:
    snap = dinner()
    earlier = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=6,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=snap.as_of_utc - timedelta(minutes=30),
    )
    later = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=2,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=snap.as_of_utc - timedelta(minutes=10),
    )
    # Dinner fixture: only T1 (2 seats) is immediately free. A 6-top cannot use it.
    decisions = compute_queue_decisions(snap, [earlier, later], now=snap.as_of_utc)
    assert decisions[str(earlier.party_id)].queue_rank == 1
    assert decisions[str(later.party_id)].queue_rank == 2
    assert decisions[str(later.party_id)].status == "READY_NOW"
    assert decisions[str(earlier.party_id)].status != "READY_NOW"


def test_identical_snapshots_are_deterministic() -> None:
    snap = dinner()
    party = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=4,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=snap.as_of_utc,
        quoted_low_minutes=15,
        quoted_high_minutes=25,
        quoted_at=snap.as_of_utc,
    )
    a = compute_party_decision(snap, party, queue_parties=[party], now=snap.as_of_utc)
    b = compute_party_decision(snap, party, queue_parties=[party], now=snap.as_of_utc)
    assert a.status == b.status
    assert a.wait_low_minutes == b.wait_low_minutes
    assert a.quoted_wait["low_minutes"] == 15
    assert a.wait_low_minutes != 0 or a.status != "READY_NOW"


def test_occupancy_is_carried_across_buckets() -> None:
    assert carry_occupancy(occupied_current=40, newly_seated=8, completed_departures=3, capacity=150) == 45
    buckets = build_horizon_buckets(
        now_utc=datetime(2027, 1, 9, 14, 0, tzinfo=UTC),
        horizon_minutes=90,
        interval_minutes=15,
        booked_by_bucket=[4, 4, 0, 0, 0, 0],
        walkin_by_bucket=[1, 1, 1, 1, 1, 1],
        occupancy=OccupancyState(48, 14, 2, 0, 24, 102, 40, 150),
        expected_departures_by_bucket=[0, 0, 0, 0, 0, 0],
        dining_minutes=75,
        reset_minutes=10,
    )
    assert buckets[0]["occupied_covers"] >= 48
    assert buckets[1]["occupied_covers"] >= buckets[0]["occupied_covers"] - 0


@pytest.mark.asyncio
async def test_floor_and_recommendation_share_current_wait(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host = await _login(client, "BLR-03", "host")
    floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    meera = next(q for q in floor["queue"] if q["reference_code"] == "Q03-MKR4")
    rec = (
        await client.get(
            f"/v1/outlets/{BLR03_ID}/recommendations",
            params={"queue_entry_id": meera["id"]},
            headers=host,
        )
    ).json()
    assert meera["quoted_wait_low_minutes"] == 15
    assert meera["quoted_wait_high_minutes"] == 25
    assert rec["range_minutes"] == [meera["wait_low_minutes"], meera["wait_high_minutes"]] or (
        rec["action"] == "SEAT_NOW" and meera["wait_low_minutes"] == 0
    )
    if meera["current_status"] == "READY_NOW":
        assert rec["action"] == "SEAT_NOW"
    else:
        assert rec["action"] != "SEAT_NOW" or meera["wait_low_minutes"] == 0


@pytest.mark.asyncio
async def test_quoted_wait_survives_recompute(client: AsyncClient) -> None:
    q = await client.post(
        "/v1/public/blr-01/queue",
        headers={"Idempotency-Key": f"r7-q-{uuid4()}"},
        json={"guest_display_name": "Quoted Guest", "party_size": 4},
    )
    assert q.status_code == 201
    body = q.json()
    assert body["wait_low_minutes"] == 15
    host = await _login(client, "BLR-01", "host")
    floor = (await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host)).json()
    row = next(item for item in floor["queue"] if item["id"] == body["id"])
    assert row["quoted_wait_low_minutes"] == 15
    assert row["quoted_wait_high_minutes"] == 25


@pytest.mark.asyncio
async def test_password_login_and_deactivation(client: AsyncClient, test_engine: AsyncEngine) -> None:
    login = await client.post(
        "/v1/auth/login",
        json={"outlet_code": "BLR-01", "user_id": "blr01-host", "password": "tablepilot-demo"},
    )
    assert login.status_code == 200, login.text
    client.cookies.clear()
    mgr = await _login(client, "BLR-01", "manager")
    invited = await client.post(
        f"/v1/outlets/{BLR01_ID}/staff/invitations",
        headers=mgr,
        json={
            "email": "new.host@example.test",
            "display_name": "New Host",
            "role": "host",
        },
    )
    assert invited.status_code == 200, invited.text
    token = invited.json()["invitation_token"]
    accepted = await client.post(
        "/v1/auth/invitations/accept",
        json={"token": token, "user_id": "blr01-host-new", "password": "tablepilot-demo"},
    )
    assert accepted.status_code == 200, accepted.text
    deact = await client.post(
        f"/v1/outlets/{BLR01_ID}/staff/deactivate",
        headers=mgr,
        json={"user_id": "blr01-host-new"},
    )
    assert deact.status_code == 200, deact.text
    denied = await client.post(
        "/v1/auth/login",
        json={"outlet_code": "BLR-01", "user_id": "blr01-host-new", "password": "tablepilot-demo"},
    )
    assert denied.status_code == 401


@pytest.mark.asyncio
async def test_captain_can_read_floor_but_not_publish(client: AsyncClient) -> None:
    captain = await _login(client, "BLR-03", "captain", "blr03-captain")
    floor = await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=captain)
    assert floor.status_code == 200
    denied = await client.post(
        f"/v1/outlets/{BLR03_ID}/publish",
        headers={**captain, "Idempotency-Key": f"r7-cap-pub-{uuid4()}"},
        json={},
    )
    assert denied.status_code == 403, denied.text
    staff = await client.get(f"/v1/outlets/{BLR03_ID}/staff", headers=captain)
    assert staff.status_code == 403


@pytest.mark.asyncio
async def test_clock_advance_recomputes_without_queue_write(
    client: AsyncClient, test_engine: AsyncEngine, set_outlet_clock
) -> None:
    host = await _login(client, "BLR-03", "host")
    before = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    meera = next(q for q in before["queue"] if q["reference_code"] == "Q03-MKR4")
    quoted = (meera["quoted_wait_low_minutes"], meera["quoted_wait_high_minutes"])
    await set_outlet_clock(BLR03_ID, datetime(2027, 1, 9, 16, 0, tzinfo=UTC))
    after = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    meera_after = next(q for q in after["queue"] if q["reference_code"] == "Q03-MKR4")
    assert (meera_after["quoted_wait_low_minutes"], meera_after["quoted_wait_high_minutes"]) == quoted
    rec = (
        await client.get(
            f"/v1/outlets/{BLR03_ID}/recommendations",
            params={"queue_entry_id": meera_after["id"]},
            headers=host,
        )
    ).json()
    if meera_after["current_status"] == "READY_NOW":
        assert rec["action"] == "SEAT_NOW"
    else:
        assert rec["action"] != "SEAT_NOW" or meera_after["wait_low_minutes"] == 0


@pytest.mark.asyncio
async def test_forecast_carries_current_occupancy(client: AsyncClient) -> None:
    owner = await _login(client, "BLR-03", "owner")
    fc = await client.get(
        f"/v1/outlets/{BLR03_ID}/forecast",
        params={"date": "2027-01-09"},
        headers=owner,
    )
    assert fc.status_code == 200, fc.text
    body = fc.json()
    assert body["current_occupancy"]["occupied_covers"] > 0
    assert body["buckets_90m"][0]["occupied_covers"] >= body["current_occupancy"]["occupied_covers"] - 5
    assert "forecast_mode" in body


@pytest.mark.asyncio
async def test_onboarding_blocks_activation_until_ready(client: AsyncClient) -> None:
    started = await client.post(
        "/v1/onboarding/start",
        json={
            "restaurant_name": "Pilot Kitchen",
            "outlet_name": "Indiranagar Pilot",
            "address": "100 Feet Road",
            "timezone": "Asia/Kolkata",
            "owner_user_id": "pilot-owner",
            "owner_display_name": "Pilot Owner",
            "password": "tablepilot-demo",
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["accepts_live_reservations"] is False
    blocked = await client.post(
        f"/v1/public/{started.json()['slug']}/queue",
        headers={"Idempotency-Key": f"r7-onb-{uuid4()}"},
        json={"guest_display_name": "Too Early", "party_size": 2},
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "ONBOARDING_INCOMPLETE"


def _combo_snapshot() -> OutletSnapshot:
    t1 = uuid4()
    t2 = uuid4()
    now = datetime(2027, 1, 9, 14, 0, tzinfo=UTC)
    tables = (
        TableSpec(t1, "M8", "MAIN", 4, frozenset(), frozenset({"indoor"})),
        TableSpec(t2, "M9", "MAIN", 4, frozenset(), frozenset({"indoor"})),
        TableSpec(uuid4(), "M2", "MAIN", 2, frozenset({"step_free"}), frozenset()),
    )
    return OutletSnapshot(
        uuid4(),
        "BLR-03",
        "Asia/Kolkata",
        12,
        now,
        PolicySpec(1),
        (ServiceWindowSpec(now.date(), "Dinner", now.replace(hour=12), now.replace(hour=18)),),
        tables,
        (CombinationSpec(uuid4(), "M8+M9", 6, (t1, t2), frozenset(), frozenset({"indoor"})),),
        (),
        (),
        (),
    )


def test_later_small_party_cannot_break_earlier_combination() -> None:
    snap = _combo_snapshot()
    earlier = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=6,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=snap.as_of_utc - timedelta(minutes=20),
    )
    later = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=2,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=snap.as_of_utc - timedelta(minutes=5),
    )
    decisions = compute_queue_decisions(snap, [earlier, later], now=snap.as_of_utc)
    later_dec = decisions[str(later.party_id)]
    # The 2-top may use the leftover 2-seat table, but must not take M8 or M9.
    if later_dec.status == "READY_NOW":
        assert "M8" not in later_dec.recommended_table_labels
        assert "M9" not in later_dec.recommended_table_labels
    earlier_dec = decisions[str(earlier.party_id)]
    assert earlier_dec.status == "READY_NOW"
    assert set(earlier_dec.recommended_table_labels) == {"M8", "M9"} or earlier_dec.recommended_table_labels == (
        "M8+M9",
    )


def test_accessible_table_is_preserved_when_standard_alternative_exists() -> None:
    now = datetime(2027, 1, 9, 14, 0, tzinfo=UTC)
    access = uuid4()
    standard = uuid4()
    snap = OutletSnapshot(
        uuid4(),
        "BLR-03",
        "Asia/Kolkata",
        3,
        now,
        PolicySpec(1),
        (ServiceWindowSpec(now.date(), "Dinner", now.replace(hour=12), now.replace(hour=18)),),
        (
            TableSpec(access, "M6", "MAIN", 4, frozenset({"step_free"}), frozenset()),
            TableSpec(standard, "M10", "MAIN", 4, frozenset(), frozenset()),
        ),
        (),
        (),
        (),
        (),
    )
    earlier = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=4,
        required_features=("step_free",),
        optional_preferences=(),
        state="WAITING",
        joined_at=now - timedelta(minutes=15),
    )
    later = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=4,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=now - timedelta(minutes=2),
    )
    decisions = compute_queue_decisions(snap, [earlier, later], now=now)
    assert decisions[str(earlier.party_id)].status == "READY_NOW"
    assert decisions[str(earlier.party_id)].recommended_table_labels == ("M6",)
    later_dec = decisions[str(later.party_id)]
    if later_dec.status == "READY_NOW":
        assert later_dec.recommended_table_labels == ("M10",)


def test_equal_parties_keep_fifo() -> None:
    snap = dinner()
    earlier = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=2,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=snap.as_of_utc - timedelta(minutes=30),
    )
    later = OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=2,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=snap.as_of_utc - timedelta(minutes=5),
    )
    decisions = compute_queue_decisions(snap, [earlier, later], now=snap.as_of_utc)
    assert decisions[str(earlier.party_id)].queue_rank == 1
    assert decisions[str(later.party_id)].status != "READY_NOW"


@pytest.mark.asyncio
async def test_later_compatible_offer_records_eligible_skip(client: AsyncClient) -> None:
    host = await _login(client, "BLR-01", "host")
    first = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-a-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Party A"}},
    )
    assert first.status_code == 201, first.text
    clk = await client.post(
        f"/v1/outlets/{BLR01_ID}/demo-clock",
        headers=host,
        json={"advance_minutes": 1},
    )
    assert clk.status_code == 200, clk.text
    second = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-b-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Party B"}},
    )
    assert second.status_code == 201, second.text
    offer_denied = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-offb-deny-{uuid4()}"},
        json={
            "action": "issue_offer",
            "payload": {"queue_entry_id": second.json()["id"], "table_id": str(__import__("app.scripts.seed_demo", fromlist=["BLR01_TABLES"]).BLR01_TABLES["T1"])},
        },
    )
    assert offer_denied.status_code == 409, offer_denied.text
    assert offer_denied.json()["error"]["code"] == "QUEUE_PRIORITY_VIOLATION"
    mgr = await _login(client, "BLR-01", "manager")
    offer = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**mgr, "Idempotency-Key": f"r7-offb-{uuid4()}"},
        json={
            "action": "issue_offer",
            "payload": {
                "queue_entry_id": second.json()["id"],
                "table_id": str(__import__("app.scripts.seed_demo", fromlist=["BLR01_TABLES"]).BLR01_TABLES["T1"]),
                "override_priority": True,
                "override_reason": "Party A stepped away briefly",
            },
        },
    )
    assert offer.status_code == 201, offer.text
    floor = (await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host)).json()
    party_a = next(q for q in floor["queue"] if q["id"] == first.json()["id"])
    assert party_a["skip_count"] == 1


@pytest.mark.asyncio
async def test_override_cannot_bypass_capacity(client: AsyncClient) -> None:
    host = await _login(client, "BLR-01", "host")
    mgr = await _login(client, "BLR-01", "manager")
    joined = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-ov-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 6, "guest_display_name": "Six Top"}},
    )
    denied = await client.post(
        f"/v1/outlets/{BLR01_ID}/queue/priority-override",
        headers=mgr,
        json={
            "queue_entry_id": joined.json()["id"],
            "reason": "Seat this party immediately on T1",
            "table_id": str(__import__("app.scripts.seed_demo", fromlist=["BLR01_TABLES"]).BLR01_TABLES["T1"]),
        },
    )
    assert denied.status_code == 409
    host_denied = await client.post(
        f"/v1/outlets/{BLR01_ID}/queue/priority-override",
        headers=host,
        json={"queue_entry_id": joined.json()["id"], "reason": "Host should not override"},
    )
    assert host_denied.status_code == 403


@pytest.mark.asyncio
async def test_deactivated_password_session_cannot_read_floor(client: AsyncClient) -> None:
    login = await client.post(
        "/v1/auth/login",
        json={"outlet_code": "BLR-01", "user_id": "blr01-host", "password": "tablepilot-demo"},
    )
    assert login.status_code == 200, login.text
    client.cookies.clear()
    token = {"Authorization": f"Bearer {login.json()['session_token']}"}
    mgr = await _login(client, "BLR-01", "manager")
    deact = await client.post(
        f"/v1/outlets/{BLR01_ID}/staff/deactivate",
        headers=mgr,
        json={"user_id": "blr01-host"},
    )
    assert deact.status_code == 200, deact.text
    floor = await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=token)
    assert floor.status_code in {401, 403}


@pytest.mark.asyncio
async def test_recommendation_invalid_after_table_taken(client: AsyncClient) -> None:
    host_a = await _login(client, "BLR-01", "host")
    joined = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_a, "Idempotency-Key": f"r7-ta-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "Taken Guest"}},
    )
    rec = await client.get(
        f"/v1/outlets/{BLR01_ID}/recommendations",
        params={"queue_entry_id": joined.json()["id"]},
        headers=host_a,
    )
    table_id = (rec.json().get("candidate_table_ids") or rec.json().get("compatible_table_ids") or [None])[0]
    assert table_id
    mgr = await _login(client, "BLR-01", "manager")
    seated = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**mgr, "Idempotency-Key": f"r7-seat-{uuid4()}"},
        json={
            "action": "seat_walkin",
            "payload": {
                "table_id": table_id,
                "party_size": 2,
                "guest_display_name": "Walk-in first",
                "override_priority": True,
                "override_reason": "Immediate priority walk-in",
            },
        },
    )
    assert seated.status_code == 201, seated.text
    stale = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host_a, "Idempotency-Key": f"r7-stale-seat-{uuid4()}"},
        json={"action": "seat_queue", "payload": {"queue_entry_id": joined.json()["id"], "table_id": table_id}},
    )
    assert stale.status_code == 409


@pytest.mark.asyncio
async def test_walkin_preview_recommendation_matches_party_size(client: AsyncClient) -> None:
    host = await _login(client, "BLR-03", "host")
    preview = await client.get(
        f"/v1/outlets/{BLR03_ID}/walkin-preview",
        params={"party_size": 4},
        headers=host,
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["party_size"] == 4
    assert data["compatible_tables"]
    chosen = next(item for item in data["compatible_tables"] if item["recommended"])
    assert chosen["effective_seats"] >= 4
    assert chosen["label"] in (data["queue_decision"]["recommended_table_labels"] or [chosen["label"]])
    assert "Ready now" in data["wait_estimate"]["explanation"] or data["queue_allows_immediate"] is False
    assert data["wait_estimate"]["explanation"].count("Ready now") <= 1


@pytest.mark.asyncio
async def test_offered_party_keeps_offer_table_and_does_not_claim_ready_now(client: AsyncClient) -> None:
    host = await _login(client, "BLR-03", "host")
    floor = (await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host)).json()
    kavya = next(q for q in floor["queue"] if q["reference_code"] == "Q03-KVI4")
    assert kavya["state"] == "OFFERED"
    assert kavya["current_status"] == "OFFERED"
    assert kavya["recommended_table_labels"] == ["G5"]
    assert "G5" in (kavya["explanation"] or "")
    assert "Ready now" not in (kavya["explanation"] or "")
    rec = (
        await client.get(
            f"/v1/outlets/{BLR03_ID}/recommendations",
            params={"queue_entry_id": kavya["id"]},
            headers=host,
        )
    ).json()
    assert rec["action"] != "SEAT_NOW"
    assert rec["candidate_labels"] == ["G5"]
    forecast_owner = await _login(client, "BLR-03", "owner")
    forecast = (
        await client.get(
            f"/v1/outlets/{BLR03_ID}/forecast",
            params={"date": "2027-01-09"},
            headers=forecast_owner,
        )
    ).json()
    occupied = [t for t in floor["tables"] if t["physical_state"] == "OCCUPIED"]
    visits: dict[str, int] = {}
    for table in floor["tables"]:
        session = table.get("session")
        if not session or session.get("departed_at") or session.get("meal_stage") == "CLEANING":
            continue
        visits[session.get("visit_id") or session["id"]] = int(session["party_size"])
    assert forecast["current_occupancy"]["occupied_tables"] == len(occupied)
    assert forecast["current_occupancy"]["occupied_covers"] == sum(visits.values())


@pytest.mark.asyncio
async def test_integration_health_never_marks_simulated_connected(client: AsyncClient) -> None:
    mgr = await _login(client, "BLR-01", "manager")
    health = await client.get(f"/v1/outlets/{BLR01_ID}/integrations/health", headers=mgr)
    assert health.status_code == 200, health.text
    by_name = {item["name"]: item for item in health.json()["integrations"]}
    for name in ("WhatsApp", "Swiggy Dineout", "Zomato", "District"):
        assert by_name[name]["state"] != "CONNECTED"
    assert by_name["Gemini"]["state"] in {"CONFIGURATION_REQUIRED", "DEGRADED", "CONNECTED"}
    if by_name["Gemini"]["mode"] != "live-verified":
        assert by_name["Gemini"]["state"] != "CONNECTED"


@pytest.mark.asyncio
async def test_staff_booking_missing_start_returns_validation_error(client: AsyncClient) -> None:
    host = await _login(client, "BLR-03", "host")
    response = await client.post(
        f"/v1/outlets/{BLR03_ID}/actions",
        headers={**host, "Idempotency-Key": f"r7-book-missing-{uuid4()}"},
        json={
            "action": "staff_booking",
            "payload": {
                "source": "PHONE",
                "guest_display_name": "Missing Start",
                "party_size": 2,
            },
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_password_lockout_persists_failed_attempts(client: AsyncClient) -> None:
    mgr = await _login(client, "BLR-01", "manager")
    uid = f"lockout-{uuid4().hex[:8]}"
    invited = await client.post(
        f"/v1/outlets/{BLR01_ID}/staff/invitations",
        headers=mgr,
        json={"email": f"{uid}@example.com", "display_name": "Lockout Test", "role": "host"},
    )
    assert invited.status_code == 200, invited.text
    accepted = await client.post(
        "/v1/auth/invitations/accept",
        json={"token": invited.json()["invitation_token"], "user_id": uid, "password": "correct-password-1"},
    )
    assert accepted.status_code == 200, accepted.text

    for attempt in range(8):
        bad = await client.post(
            "/v1/auth/login",
            json={"outlet_code": "BLR-01", "user_id": uid, "password": f"wrong-pass-{attempt}"},
        )
        assert bad.status_code == 401, f"attempt {attempt + 1}: {bad.status_code} {bad.text}"

    locked = await client.post(
        "/v1/auth/login",
        json={"outlet_code": "BLR-01", "user_id": uid, "password": "correct-password-1"},
    )
    assert locked.status_code == 423, locked.text
    assert locked.json()["error"]["code"] == "ACCOUNT_LOCKED"


@pytest.mark.asyncio
async def test_auth_me_rejects_stale_session_version(client: AsyncClient) -> None:
    from app.core.security import sign_session

    mgr = await _login(client, "BLR-01", "manager")
    uid = f"rev-{uuid4().hex[:8]}"
    invited = await client.post(
        f"/v1/outlets/{BLR01_ID}/staff/invitations",
        headers=mgr,
        json={"email": f"{uid}@example.com", "display_name": "Revoke Test", "role": "host"},
    )
    assert invited.status_code == 200, invited.text
    accepted = await client.post(
        "/v1/auth/invitations/accept",
        json={"token": invited.json()["invitation_token"], "user_id": uid, "password": "correct-password-1"},
    )
    assert accepted.status_code == 200, accepted.text

    stale_token = sign_session(
        {
            "kind": "staff",
            "user_id": uid,
            "role": "host",
            "outlet_id": str(BLR01_ID),
            "outlet_code": "BLR-01",
            "outlet_slug": "blr-01",
            "section_scope": None,
            "session_version": 999,
        }
    )
    res = await client.get("/v1/auth/me", headers={"Authorization": f"Bearer staff.{stale_token}"})
    assert res.status_code == 401, res.text
    assert res.json()["error"]["code"] == "SESSION_REVOKED"


@pytest.mark.asyncio
async def test_cookie_auth_write_requires_origin_or_referer(client: AsyncClient) -> None:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"})
    assert r.status_code == 200, r.text
    # No Authorization header, no Origin, no Referer -> must be rejected by CSRF check
    blocked = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={"Idempotency-Key": f"csrf-test-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 2, "guest_display_name": "CSRF"}},
    )
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["error"]["code"] == "CSRF_REJECTED"
    client.cookies.clear()


@pytest.mark.asyncio
async def test_priority_override_elevates_queue_rank(client: AsyncClient) -> None:
    host = await _login(client, "BLR-01", "host")
    mgr = await _login(client, "BLR-01", "manager")

    first_q = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"ovr-q1-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 4, "guest_display_name": "Earlier Guest"}},
    )
    assert first_q.status_code == 201, first_q.text
    q1_id = first_q.json()["id"]

    second_q = await client.post(
        f"/v1/outlets/{BLR01_ID}/actions",
        headers={**host, "Idempotency-Key": f"ovr-q2-{uuid4()}"},
        json={"action": "staff_join_queue", "payload": {"party_size": 4, "guest_display_name": "VIP Later Guest"}},
    )
    assert second_q.status_code == 201, second_q.text
    q2_id = second_q.json()["id"]

    ovr = await client.post(
        f"/v1/outlets/{BLR01_ID}/queue/priority-override",
        headers=mgr,
        json={"queue_entry_id": q2_id, "reason": "Confirmed accessibility VIP escalation"},
    )
    assert ovr.status_code == 200, ovr.text

    rec1 = (
        await client.get(f"/v1/outlets/{BLR01_ID}/recommendations", params={"queue_entry_id": q1_id}, headers=host)
    ).json()
    rec2 = (
        await client.get(f"/v1/outlets/{BLR01_ID}/recommendations", params={"queue_entry_id": q2_id}, headers=host)
    ).json()
    assert rec2["decision"]["priority_class"] == "MANAGER_PRIORITY_OVERRIDE"
    assert rec2["decision"]["queue_rank"] < rec1["decision"]["queue_rank"]


def test_forecast_engine_units_unmet_and_cleaning_decay() -> None:
    occ = OccupancyState(
        occupied_covers=12,
        occupied_tables=3,
        cleaning_tables=1,
        closed_tables=0,
        available_tables=1,
        available_seats=8,
        total_tables=5,
        total_seats=20,
    )
    # avg_seats_per_table = 20/5 = 4 -> 1 cleaning table blocks 4 seats (NOT 1 seat!)
    # free_seats in bucket 0 = 20 - 12 - 4 = 4
    # arrivals = 6 -> unmet_demand MUST be 6 - 4 = 2.0 (computed BEFORE mutating occupied)
    buckets = build_horizon_buckets(
        now_utc=datetime(2027, 1, 9, 14, 0, tzinfo=UTC),
        horizon_minutes=60,
        interval_minutes=15,
        booked_by_bucket=[6, 0, 0, 0],
        walkin_by_bucket=[0.0, 0.0, 0.0, 0.0],
        occupancy=occ,
        expected_departures_by_bucket=[0, 0, 0, 0],
        dining_minutes=75,
        reset_minutes=15,
    )
    b0, b1 = buckets[0], buckets[1]
    assert b0["available_operational_capacity"] == 0
    assert b0["newly_seated"] == 4
    assert b0["unmet_demand"] == 2.0
    assert b0["tables_undergoing_reset"] == 1
    # After reset_minutes=15 (1 bucket), cleaning table MUST decay to 0 (not accumulate monotonically!)
    assert b1["tables_undergoing_reset"] == 0
    assert b1["available_operational_capacity"] == 4


def test_forecast_cleaning_queue_decays_after_departures() -> None:
    occ = OccupancyState(
        occupied_covers=8,
        occupied_tables=2,
        cleaning_tables=0,
        closed_tables=0,
        available_tables=3,
        available_seats=12,
        total_tables=5,
        total_seats=20,
    )
    buckets = build_horizon_buckets(
        now_utc=datetime(2027, 1, 9, 14, 0, tzinfo=UTC),
        horizon_minutes=75,
        interval_minutes=15,
        booked_by_bucket=[0, 0, 0, 0, 0],
        walkin_by_bucket=[0.0, 0.0, 0.0, 0.0, 0.0],
        occupancy=occ,
        expected_departures_by_bucket=[8, 0, 0, 0, 0],
        dining_minutes=75,
        reset_minutes=15,
    )
    assert buckets[0]["tables_undergoing_reset"] == 0
    assert buckets[1]["tables_undergoing_reset"] == 2
    assert buckets[2]["tables_undergoing_reset"] == 0
