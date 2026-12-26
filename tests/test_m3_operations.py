from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.domain.forecasting import SectionStaffState, compute_staffing_recommendations
from app.scripts.seed_demo import (
    BLR01_BOOKING_T2_ID,
    BLR01_BOOKING_T4_ID,
    BLR01_ID,
    BLR01_SESSION_T3_ID,
    BLR01_TABLES,
    BLR02_ID,
    SERVICE_DATE,
)
from app.worker.retention import run_retention_job

IST = ZoneInfo("Asia/Kolkata")


def _ist_iso(hour: int, minute: int, d: date = SERVICE_DATE) -> str:
    return datetime(d.year, d.month, d.day, hour, minute, 0, tzinfo=IST).astimezone(UTC).isoformat()


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_a07_bill_reconciliation_coverage_idempotency_and_refund(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    """A07: 10 visits, 7 finalized Rs 1,000 bills -> 70% partial, Rs 7,000 idempotent, Rs 6,800 after Rs 200 refund."""
    owner_hdr = await _login(client, "BLR-01", "owner")

    # Seed 10 completed visits on 2027-01-10 in BLR-01
    vdate = date(2027, 1, 10)
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            for i in range(1, 11):
                await s.execute(
                    text(
                        """
                        INSERT INTO visits (
                            id, outlet_id, visit_ref, source, party_size, service_date,
                            section_code, arrived_at, seated_at, departed_at, completed_at, status, wait_minutes
                        ) VALUES (
                            :id, :oid, :vref, 'WALK_IN', 2, :sdate,
                            'MAIN', :arr, :arr, :dep, :dep, 'COMPLETED', 10
                        )
                        """
                    ),
                    {
                        "id": uuid4(),
                        "oid": BLR01_ID,
                        "vref": f"A07-V{i:02d}",
                        "sdate": vdate,
                        "arr": datetime(2027, 1, 10, 19, 0, tzinfo=IST).astimezone(UTC),
                        "dep": datetime(2027, 1, 10, 20, 0, tzinfo=IST).astimezone(UTC),
                    },
                )

    # Before any bills: net sales MUST be UNAVAILABLE (never 0!)
    rep0 = await client.get(f"/v1/outlets/{BLR01_ID}/reports", params={"date": vdate.isoformat()}, headers=owner_hdr)
    assert rep0.status_code == 200
    assert rep0.json()["metrics"]["net_sales_paise"]["status"] == "UNAVAILABLE"
    assert rep0.json()["metrics"]["net_sales_paise"]["value"] is None

    # CSV with 7 finalized bills of Rs 1,000 (100000 paise)
    lines = ["outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized"]
    for i in range(1, 8):
        lines.append(f"BLR-01,A07-V{i:02d},pos,B-{i:02d},1,100000,0,true")
    csv1 = "\n".join(lines)

    prev = await client.post(
        f"/v1/outlets/{BLR01_ID}/imports",
        headers=owner_hdr,
        json={"mode": "PREVIEW", "csv_text": csv1},
    )
    assert prev.status_code == 200
    assert prev.json()["applied_count"] == 7
    assert prev.json()["rejected_count"] == 0

    com1 = await client.post(
        f"/v1/outlets/{BLR01_ID}/imports",
        headers=owner_hdr,
        json={"mode": "COMMIT", "csv_text": csv1},
    )
    assert com1.status_code == 200
    assert com1.json()["applied_count"] == 7

    rep1 = await client.get(f"/v1/outlets/{BLR01_ID}/reports", params={"date": vdate.isoformat()}, headers=owner_hdr)
    m1 = rep1.json()["metrics"]
    assert m1["bill_coverage_pct"]["value"] == 70.0
    assert m1["bill_coverage_pct"]["status"] == "PARTIAL"
    assert m1["net_sales_paise"]["value"] == 700000  # Rs 7,000

    # Re-import identical CSV -> idempotent no-op, Rs 7,000 unchanged
    com2 = await client.post(
        f"/v1/outlets/{BLR01_ID}/imports",
        headers=owner_hdr,
        json={"mode": "COMMIT", "csv_text": csv1},
    )
    assert com2.status_code == 200
    assert com2.json()["applied_count"] == 0
    assert com2.json()["noop_count"] == 7

    # Revise bill B-01 with Rs 200 (20000 paise) refund
    csv_ref = "outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized\nBLR-01,A07-V01,pos,B-01,2,100000,20000,true"
    com3 = await client.post(
        f"/v1/outlets/{BLR01_ID}/imports",
        headers=owner_hdr,
        json={"mode": "COMMIT", "csv_text": csv_ref},
    )
    assert com3.status_code == 200
    assert com3.json()["applied_count"] == 1

    rep2 = await client.get(f"/v1/outlets/{BLR01_ID}/reports", params={"date": vdate.isoformat()}, headers=owner_hdr)
    assert rep2.json()["metrics"]["net_sales_paise"]["value"] == 680000  # Rs 6,800

    # Cross-outlet bill import rejected (BLR-02 code submitted to BLR-01 endpoint)
    bad_csv = "outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized\nBLR-02,A07-V01,pos,B-99,1,100000,0,true"
    bad_imp = await client.post(
        f"/v1/outlets/{BLR01_ID}/imports",
        headers=owner_hdr,
        json={"mode": "PREVIEW", "csv_text": bad_csv},
    )
    assert bad_imp.status_code == 200
    assert bad_imp.json()["rejected_count"] == 1


@pytest.mark.asyncio
async def test_a08_forecast_sparse_leakage_and_staffing_move(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    """A08: sparse history -> booked-only; >=4 prior weekdays without future leakage; 24 pts / budget 6."""
    owner_hdr = await _login(client, "BLR-01", "owner")

    # Sparse history -> booked-only
    fc_sparse = await client.get(
        f"/v1/outlets/{BLR01_ID}/forecast",
        params={"date": "2027-01-09"},
        headers=owner_hdr,
    )
    assert fc_sparse.status_code == 200
    assert fc_sparse.json()["mode"] == "booked-only"

    # Seed 4 prior Saturdays (< 2027-01-09) AND 1 future Saturday (must NOT leak!)
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            for wk_offset in [1, 2, 3, 4]:
                hd = SERVICE_DATE - timedelta(days=7 * wk_offset)
                await s.execute(
                    text(
                        """
                        INSERT INTO visits (
                            id, outlet_id, visit_ref, source, party_size, service_date,
                            section_code, arrived_at, seated_at, status
                        ) VALUES (:id, :oid, :vref, 'WALK_IN', 20, :d, 'MAIN', now(), now(), 'COMPLETED')
                        """
                    ),
                    {"id": uuid4(), "oid": BLR01_ID, "vref": f"HIST-S{wk_offset}", "d": hd},
                )
            # Future Saturday with massive outlier (999) — must be ignored!
            fd = SERVICE_DATE + timedelta(days=7)
            await s.execute(
                text(
                    """
                    INSERT INTO visits (
                        id, outlet_id, visit_ref, source, party_size, service_date,
                        section_code, arrived_at, seated_at, status
                    ) VALUES (:id, :oid, 'FUTURE-LEAK', 'WALK_IN', 999, :d, 'MAIN', now(), now(), 'COMPLETED')
                    """
                ),
                {"id": uuid4(), "oid": BLR01_ID, "d": fd},
            )

    fc_hist = await client.get(
        f"/v1/outlets/{BLR01_ID}/forecast",
        params={"date": "2027-01-09"},
        headers=owner_hdr,
    )
    assert fc_hist.status_code == 200
    assert fc_hist.json()["mode"] == "booked+walkin-baseline"
    assert fc_hist.json()["historical_observations"] == 4
    # Expected walk-ins per 15-min bucket = median(20) / 20 = 1.0 (NOT influenced by 999 future leak!)
    assert fc_hist.json()["buckets_90m"][0]["expected_walkin_covers"] == 1.0

    # Staffing math: 24 workload pts, budget 6 -> needs 4 servers; 2 assigned, 1 donor -> 1 move + 1 uncovered
    res = compute_staffing_recommendations(
        [
            SectionStaffState(section_code="ROOFTOP", workload_points=24, assigned_servers=2, eligible_donors=0, min_coverage=1),
            SectionStaffState(section_code="MAIN", workload_points=6, assigned_servers=2, eligible_donors=1, min_coverage=1),
        ],
        points_per_server=6,
    )
    assert len(res["proposed_moves"]) == 1
    assert res["proposed_moves"][0]["from_section"] == "MAIN"
    assert res["proposed_moves"][0]["to_section"] == "ROOFTOP"
    assert res["total_uncovered"] == 1
    assert res["uncovered_positions"][0]["section_code"] == "ROOFTOP"

    # Log accept decision via API
    dec = await client.post(
        f"/v1/outlets/{BLR01_ID}/staffing-decisions",
        headers=owner_hdr,
        json={"service_date": "2027-01-09", "decision": "ACCEPTED", "reason": "Confirmed rooftop rush"},
    )
    assert dec.status_code == 200
    assert dec.json()["decision"] == "ACCEPTED"


@pytest.mark.asyncio
async def test_m3_blr01_report_22m_wait_0m_delay_and_retention(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    host_hdr = await _login(client, "BLR-01", "host")
    owner_hdr = await _login(client, "BLR-01", "owner")

    # Run BLR-01 Branch 1 and check report metrics directly
    q = (
        await client.post(
            "/v1/public/blr-01/queue",
            headers={"Idempotency-Key": f"m3-q-{uuid4()}"},
            json={"guest_display_name": "Report Walkin", "party_size": 4},
        )
    ).json()
    await client.post(f"/v1/outlets/{BLR01_ID}/demo-clock", headers=host_hdr, json={"set_time_utc": _ist_iso(19, 40)})
    await client.post(f"/v1/outlets/{BLR01_ID}/actions", headers={**host_hdr, "Idempotency-Key": f"d-{uuid4()}"}, json={"action": "mark_departed", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}})
    await client.post(f"/v1/outlets/{BLR01_ID}/demo-clock", headers=host_hdr, json={"set_time_utc": _ist_iso(19, 45)})
    await client.post(f"/v1/outlets/{BLR01_ID}/actions", headers={**host_hdr, "Idempotency-Key": f"s4-{uuid4()}"}, json={"action": "seat_booking", "payload": {"booking_id": str(BLR01_BOOKING_T4_ID)}})
    await client.post(f"/v1/outlets/{BLR01_ID}/demo-clock", headers=host_hdr, json={"set_time_utc": _ist_iso(19, 50)})
    await client.post(f"/v1/outlets/{BLR01_ID}/actions", headers={**host_hdr, "Idempotency-Key": f"r3-{uuid4()}"}, json={"action": "reset_table", "payload": {"session_id": str(BLR01_SESSION_T3_ID)}})
    await client.post(f"/v1/outlets/{BLR01_ID}/actions", headers={**host_hdr, "Idempotency-Key": f"o3-{uuid4()}"}, json={"action": "issue_offer", "payload": {"queue_entry_id": q["id"], "table_id": str(BLR01_TABLES["T3"])}})
    await client.post(f"/v1/outlets/{BLR01_ID}/demo-clock", headers=host_hdr, json={"set_time_utc": _ist_iso(19, 52)})
    await client.post(f"/v1/outlets/{BLR01_ID}/actions", headers={**host_hdr, "Idempotency-Key": f"sq-{uuid4()}"}, json={"action": "seat_queue", "payload": {"queue_entry_id": q["id"]}})
    await client.post(f"/v1/outlets/{BLR01_ID}/demo-clock", headers=host_hdr, json={"set_time_utc": _ist_iso(20, 0)})
    await client.post(f"/v1/outlets/{BLR01_ID}/actions", headers={**host_hdr, "Idempotency-Key": f"c2-{uuid4()}"}, json={"action": "check_in", "payload": {"booking_id": str(BLR01_BOOKING_T2_ID)}})
    await client.post(f"/v1/outlets/{BLR01_ID}/actions", headers={**host_hdr, "Idempotency-Key": f"s2-{uuid4()}"}, json={"action": "seat_booking", "payload": {"booking_id": str(BLR01_BOOKING_T2_ID)}})

    rep = await client.get(f"/v1/outlets/{BLR01_ID}/reports", params={"date": "2027-01-09"}, headers=owner_hdr)
    assert rep.status_code == 200
    m = rep.json()["metrics"]
    assert m["walkin_wait_median_min"]["value"] == 22.0
    assert m["reservation_delay_median_min"]["value"] == 0.0
    assert m["on_time_seating_pct"]["value"] == 100.0

    # Verify BLR-02 report does not include BLR-01 data
    b2_owner = await _login(client, "BLR-02", "owner")
    b2_rep = await client.get(f"/v1/outlets/{BLR02_ID}/reports", params={"date": "2027-01-09"}, headers=b2_owner)
    assert b2_rep.status_code == 200
    assert b2_rep.json()["metrics"]["booked_covers"]["value"] == 0

    # Retention job deletes notes on reset sessions and purges contacts > 30 days old
    async with AsyncSession(test_engine) as s:
        async with s.begin():
            await set_system_bypass(s)
            old_cid = uuid4()
            await s.execute(
                text(
                    """
                    INSERT INTO contacts (id, outlet_id, display_name, contact_method, contact_value, created_at)
                    VALUES (:id, :oid, 'Old Guest', 'phone', '+91 99999 00000', now() - interval '45 days')
                    """
                ),
                {"id": old_cid, "oid": BLR01_ID},
            )
    async with AsyncSession(test_engine) as s:
        ret = await run_retention_job(s, contact_retention_days=30)
        assert ret["notes_deleted"] >= 1
        assert ret["contacts_purged"] >= 1
