from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.scripts.seed_demo import BLR01_ID, BLR02_ID

BLR03_ID = "20000000-0000-0000-0000-000000000003"


async def _password_login(client: AsyncClient, outlet_code: str, user_id: str) -> None:
    client.headers["Origin"] = "http://localhost:3000"
    response = await client.post(
        "/v1/auth/login",
        json={"outlet_code": outlet_code, "user_id": user_id, "password": "tablepilot-demo"},
    )
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_staff_id_lists_only_its_own_outlet_until_granted_another(
    client: AsyncClient,
) -> None:
    await _password_login(client, "BLR-01", "blr01-host")
    me = await client.get("/v1/auth/me")
    assert me.status_code == 200, me.text
    assert [item["code"] for item in me.json()["member_outlets"]] == ["BLR-01"]

    denied = await client.post("/v1/auth/switch-outlet", json={"outlet_id": str(BLR02_ID)})
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "OUTLET_SWITCH_DENIED"


@pytest.mark.asyncio
async def test_shared_staff_id_switches_restaurant_and_opens_that_floor(
    client: AsyncClient, test_engine: AsyncEngine
) -> None:
    try:
        async with test_engine.begin() as conn:
            password_hash = (
                await conn.execute(
                    text(
                        """
                        SELECT password_hash FROM staff_credentials
                        WHERE outlet_id = :oid AND user_id = 'blr01-host'
                        """
                    ),
                    {"oid": BLR01_ID},
                )
            ).scalar_one()
            for outlet_id in (BLR02_ID, BLR03_ID):
                await conn.execute(
                    text(
                        """
                        INSERT INTO memberships (id, outlet_id, user_id, display_name, role, active, session_version)
                        VALUES (:id, :oid, 'blr01-host', 'BLR-01 Host', 'host', true, 1)
                        """
                    ),
                    {"id": uuid4(), "oid": outlet_id},
                )
                await conn.execute(
                    text(
                        """
                        INSERT INTO staff_credentials (id, outlet_id, user_id, password_hash)
                        VALUES (:id, :oid, 'blr01-host', :ph)
                        """
                    ),
                    {"id": uuid4(), "oid": outlet_id, "ph": password_hash},
                )

        await _password_login(client, "BLR-01", "blr01-host")
        me = await client.get("/v1/auth/me")
        assert [item["code"] for item in me.json()["member_outlets"]] == [
            "BLR-01",
            "BLR-02",
            "BLR-03",
        ]

        switched = await client.post("/v1/auth/switch-outlet", json={"outlet_id": str(BLR02_ID)})
        assert switched.status_code == 200, switched.text
        assert switched.json()["outlet_code"] == "BLR-02"
        assert switched.json()["role"] == "host"

        me_after = await client.get("/v1/auth/me")
        assert me_after.status_code == 200, me_after.text
        assert me_after.json()["outlet_code"] == "BLR-02"

        floor = await client.get(f"/v1/outlets/{BLR02_ID}/floor")
        assert floor.status_code == 200, floor.text
        assert floor.json()["outlet"]["code"] == "BLR-02"
    finally:
        async with test_engine.begin() as conn:
            for outlet_id in (BLR02_ID, BLR03_ID):
                await conn.execute(
                    text(
                        """
                        DELETE FROM staff_credentials
                        WHERE outlet_id = :oid AND user_id = 'blr01-host'
                        """
                    ),
                    {"oid": outlet_id},
                )
                await conn.execute(
                    text(
                        """
                        DELETE FROM memberships
                        WHERE outlet_id = :oid AND user_id = 'blr01-host'
                        """
                    ),
                    {"oid": outlet_id},
                )
