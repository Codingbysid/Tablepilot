from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.gemini_assistant import run_guest_assistant, run_staff_assistant
from app.core.errors import AppError
from app.scripts.seed_demo import BLR01_ID, BLR02_ID
from app.services.tx import Actor


class _FakeInteractions:
    def __init__(self, script: list[SimpleNamespace]) -> None:
        self._script = script
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return self._script.pop(0)


class _FakeClient:
    def __init__(self, script: list[SimpleNamespace]) -> None:
        self.interactions = _FakeInteractions(script)


@pytest.mark.asyncio
async def test_guest_assistant_tool_scoped_no_table_ids(
    reset_db: AsyncEngine,
) -> None:
    fake_client = _FakeClient(
        [
            SimpleNamespace(
                id="int_1",
                status="requires_action",
                steps=[
                    SimpleNamespace(
                        type="function_call",
                        id="fc_1",
                        name="check_availability",
                        arguments={
                            "service_date": "2027-01-09",
                            "party_size": 4,
                            "required_features": ["step_free"],
                            "optional_preferences": ["rooftop"],
                        },
                    )
                ],
                output_text=None,
            ),
            SimpleNamespace(
                id="int_2",
                status="completed",
                steps=[],
                output_text="On 2027-01-09 at BLR-01 for 4 guests requiring step_free, 21:30 IST is available.",
            ),
        ]
    )
    async with AsyncSession(reset_db) as s:
        res = await run_guest_assistant(
            s,
            slug="blr-01",
            message="Need step-free for 4 on 2027-01-09",
            client_override=fake_client,
        )
    assert res["read_only"] is True
    assert res["tools_used"] == ["check_availability"]
    # Confirm tool result sent to Gemini never leaked internal table IDs or labels
    tool_turn = fake_client.interactions.calls[1]
    tool_result_str = str(tool_turn["input"])
    assert "23000000-" not in tool_result_str
    assert "'T2'" not in tool_result_str
    assert "step_free" in tool_result_str


@pytest.mark.asyncio
async def test_staff_assistant_redacts_pii_and_blocks_cross_outlet(
    reset_db: AsyncEngine,
) -> None:
    fake_client = _FakeClient(
        [
            SimpleNamespace(
                id="int_s1",
                status="requires_action",
                steps=[
                    SimpleNamespace(
                        type="function_call",
                        id="fc_s1",
                        name="get_floor_summary",
                        arguments={"at_offset_minutes": 0},
                    ),
                    SimpleNamespace(
                        type="function_call",
                        id="fc_s2",
                        name="get_recommendations",
                        arguments={"party_size": 4},
                    ),
                ],
                output_text=None,
            ),
            SimpleNamespace(
                id="int_s2",
                status="completed",
                steps=[],
                output_text="Wait 15–25 min. T2_PROTECTED, T3_OCCUPIED.",
            ),
        ]
    )
    b1_host = Actor(user_id="blr01-host", role="host", outlet_id=BLR01_ID)
    async with AsyncSession(reset_db) as s:
        res = await run_staff_assistant(
            s,
            outlet_id=BLR01_ID,
            actor=b1_host,
            message="Why wait for 4?",
            client_override=fake_client,
        )
    assert set(res["tools_used"]) == {"get_floor_summary", "get_recommendations"}
    sent_payload = str(fake_client.interactions.calls[1]["input"])
    # Guest contact PII and names must NEVER be sent to Gemini
    assert "Ananya Rao" not in sent_payload
    assert "90000 10002" not in sent_payload
    assert "T2_PROTECTED" in sent_payload

    # BLR-02 host cannot invoke staff assistant for BLR-01
    b2_host = Actor(user_id="blr02-host", role="host", outlet_id=BLR02_ID)
    async with AsyncSession(reset_db) as s:
        with pytest.raises(AppError) as exc:
            await run_staff_assistant(
                s,
                outlet_id=BLR01_ID,
                actor=b2_host,
                message="Show BLR-01 floor",
                client_override=fake_client,
            )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_assistant_unconfigured_returns_503_without_breaking_health(
    client: AsyncClient,
) -> None:
    with patch("app.core.config.Settings.gemini_configured", False):
        r_health = await client.get("/v1/health")
        assert r_health.status_code == 200
        assert r_health.json()["gemini_configured"] is False

        r_ai = await client.post(
            "/v1/public/blr-01/assistant",
            json={"message": "Any slots?"},
        )
        assert r_ai.status_code == 503
        assert r_ai.json()["error"]["code"] == "AI_ASSISTANT_UNCONFIGURED"
