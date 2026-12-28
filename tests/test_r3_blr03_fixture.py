from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.scripts.seed_blr03 import BLR03_ID
from app.scripts.seed_demo import BLR01_ID, BLR02_ID, seed_demo_data


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    client.cookies.clear()
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_blr03_seed_exact_configuration_and_idempotency(
    test_engine: AsyncEngine,
) -> None:
    # Seed twice to verify strict idempotency
    async with AsyncSession(test_engine) as session:
        await seed_demo_data(session, reset=True, target_outlet_id=BLR03_ID)
    async with AsyncSession(test_engine) as session:
        await seed_demo_data(session, reset=False, target_outlet_id=BLR03_ID)

    async with AsyncSession(test_engine) as session:
        async with session.begin():
            await set_system_bypass(session)
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT sec.code, count(t.id) AS tables, sum(t.seats) AS seats
                        FROM sections sec
                        JOIN tables t ON t.outlet_id = sec.outlet_id AND t.section_id = sec.id
                        JOIN floor_versions fv
                          ON fv.outlet_id = t.outlet_id
                         AND fv.id = t.floor_version_id
                         AND fv.status = 'PUBLISHED'
                        WHERE sec.outlet_id = :oid
                        GROUP BY sec.code, sec.sort_order
                        ORDER BY sec.sort_order
                        """
                    ),
                    {"oid": BLR03_ID},
                )
            ).mappings().all()
            by_code = {r["code"]: (int(r["tables"]), int(r["seats"])) for r in rows}
            assert by_code == {
                "MAIN": (14, 52),
                "ROOFTOP": (10, 40),
                "GARDEN": (10, 34),
                "PRIVATE": (6, 24),
            }
            assert sum(t for t, _ in by_code.values()) == 40
            assert sum(s for _, s in by_code.values()) == 150

            overlaps = await session.scalar(
                text(
                    """
                    SELECT count(*) FROM claims a
                    JOIN claims b
                      ON a.outlet_id = b.outlet_id
                     AND a.table_id = b.table_id
                     AND a.allocation_id < b.allocation_id
                     AND a.active AND b.active
                     AND a.window_utc && b.window_utc
                    WHERE a.outlet_id = :oid
                    """
                ),
                {"oid": BLR03_ID},
            )
            assert overlaps == 0

            combos = await session.scalar(
                text("SELECT count(*) FROM combinations WHERE outlet_id = :oid AND approved = true"),
                {"oid": BLR03_ID},
            )
            assert combos == 5


@pytest.mark.asyncio
async def test_blr03_api_enrichment_isolation_and_plain_recommendations(
    client: AsyncClient,
) -> None:
    host03 = await _login(client, "BLR-03", "host")
    fl = await client.get(f"/v1/outlets/{BLR03_ID}/floor", headers=host03)
    assert fl.status_code == 200, fl.text
    data = fl.json()
    assert data["outlet"]["code"] == "BLR-03"
    assert data["outlet"]["name"] == "The Garden Social"
    assert data["current_shift"]["name"] == "Dinner"
    assert data["demo_features_enabled"] is True
    assert len(data["tables"]) == 40
    assert len(data["bookings"]) == 10
    assert len(data["queue"]) == 4

    # Protected table exposes readable label
    m6 = next(t for t in data["tables"] if t["label"] == "M6")
    assert m6["upcoming_protect_label"] is not None
    assert "Protected" in m6["upcoming_protect_label"]

    # Overrunning table triggers alert with human title & recommended action
    overrun_alerts = [a for a in data["alerts"] if a["type"] == "OVERRUN"]
    assert len(overrun_alerts) == 2
    assert overrun_alerts[0].get("title")
    assert overrun_alerts[0].get("recommended_action")

    # Party-bound recommendation returns plain summary & table guidance
    waiting = next(q for q in data["queue"] if q["reference_code"] == "Q03-MKR4")
    rec = await client.get(
        f"/v1/outlets/{BLR03_ID}/recommendations",
        params={"queue_entry_id": waiting["id"]},
        headers=host03,
    )
    assert rec.status_code == 200, rec.text
    rdata = rec.json()
    assert rdata["has_active_target"] is True
    assert rdata["plain_summary"]
    assert len(rdata["table_guidance"]) == 40

    # Strict cross-outlet isolation: BLR-03 host cannot read BLR-01 or BLR-02
    assert (await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=host03)).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR02_ID}/floor", headers=host03)).status_code == 403

    # Demo outlets endpoint returns BLR-01, BLR-02, BLR-03
    outlets_res = await client.get("/v1/auth/demo-outlets")
    assert outlets_res.status_code == 200
    codes = [o["code"] for o in outlets_res.json()["outlets"]]
    assert {"BLR-01", "BLR-02", "BLR-03"}.issubset(set(codes))


@pytest.mark.asyncio
async def test_demo_outlets_disabled_in_production(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    res = await client.get("/v1/auth/demo-outlets")
    assert res.status_code == 404
