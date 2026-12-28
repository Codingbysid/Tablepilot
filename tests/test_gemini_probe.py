from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.adapters.gemini_probe import clear_gemini_probe_cache, probe_gemini_connection
from app.scripts.seed_demo import BLR01_ID


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    res = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert res.status_code == 200, res.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {res.json()['session_token']}"}


@pytest.mark.asyncio
async def test_gemini_probe_unconfigured_is_not_connected() -> None:
    clear_gemini_probe_cache()
    with patch("app.adapters.gemini_probe.get_settings") as settings_factory:
        settings_factory.return_value.gemini_configured = False
        settings_factory.return_value.GEMINI_API_KEY = None
        result = await probe_gemini_connection(force=True)
    assert result["state"] == "CONFIGURATION_REQUIRED"
    assert result["ok"] is False


@pytest.mark.asyncio
async def test_gemini_probe_failure_is_degraded() -> None:
    clear_gemini_probe_cache()
    with (
        patch("app.adapters.gemini_probe.get_settings") as settings_factory,
        patch("app.adapters.gemini_probe._probe_sync", side_effect=RuntimeError("probe failed")),
    ):
        settings_factory.return_value.gemini_configured = True
        settings_factory.return_value.GEMINI_API_KEY = "test-key-not-real"
        result = await probe_gemini_connection(force=True)
    assert result["state"] == "DEGRADED"
    assert result["ok"] is False


@pytest.mark.asyncio
async def test_gemini_probe_success_is_connected() -> None:
    clear_gemini_probe_cache()

    def _ok() -> dict[str, Any]:
        return {
            "ok": True,
            "configured": True,
            "state": "CONNECTED",
            "mode": "live-verified",
        }

    with (
        patch("app.adapters.gemini_probe.get_settings") as settings_factory,
        patch("app.adapters.gemini_probe._probe_sync", side_effect=_ok),
    ):
        settings_factory.return_value.gemini_configured = True
        settings_factory.return_value.GEMINI_API_KEY = "test-key-not-real"
        result = await probe_gemini_connection(force=True)
    assert result["state"] == "CONNECTED"
    assert result["mode"] == "live-verified"


@pytest.mark.asyncio
async def test_integration_health_marks_gemini_connected_only_after_probe(
    client: AsyncClient,
) -> None:
    mgr = await _login(client, "BLR-01", "manager")
    with patch(
        "app.api.v1.staff_admin.probe_gemini_connection",
        new=AsyncMock(
            return_value={
                "ok": True,
                "configured": True,
                "state": "CONNECTED",
                "mode": "live-verified",
            }
        ),
    ):
        health = await client.get(f"/v1/outlets/{BLR01_ID}/integrations/health", headers=mgr)
    assert health.status_code == 200, health.text
    gemini = next(item for item in health.json()["integrations"] if item["name"] == "Gemini")
    assert gemini["state"] == "CONNECTED"

    with patch(
        "app.api.v1.staff_admin.probe_gemini_connection",
        new=AsyncMock(
            return_value={
                "ok": False,
                "configured": True,
                "state": "DEGRADED",
                "mode": "configured-unverified",
            }
        ),
    ):
        health = await client.get(f"/v1/outlets/{BLR01_ID}/integrations/health", headers=mgr)
    gemini = next(item for item in health.json()["integrations"] if item["name"] == "Gemini")
    assert gemini["state"] == "DEGRADED"
    whatsapp = next(item for item in health.json()["integrations"] if item["name"] == "WhatsApp")
    assert whatsapp["state"] != "CONNECTED"
