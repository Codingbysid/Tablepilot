from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.core.config import get_settings


@dataclass(frozen=True)
class DeliveryResult:
    delivered: bool
    provider: str
    external_id: str | None = None
    reason: str | None = None


class MessagingAdapter(Protocol):
    async def send(self, *, delivery_key: str, channel: str, event_type: str, recipient: str | None, payload: dict[str, object]) -> DeliveryResult: ...


class FakeMessagingAdapter:
    """Fake local adapter. Records attempts without ever contacting external services."""

    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send(
        self,
        *,
        delivery_key: str,
        channel: str,
        event_type: str,
        recipient: str | None,
        payload: dict[str, object],
    ) -> DeliveryResult:
        self.sent.append(
            {
                "delivery_key": delivery_key,
                "channel": channel,
                "event_type": event_type,
                "payload": payload,
            }
        )
        return DeliveryResult(
            delivered=False,
            provider="fake",
            external_id=f"fake-{delivery_key[:16]}",
            reason="SIMULATED_LOCAL_ONLY",
        )


_fake_adapter = FakeMessagingAdapter()


def get_messaging_adapter() -> MessagingAdapter:
    settings = get_settings()
    if settings.PROVIDER_MODE != "fake":
        raise RuntimeError(f"Unsupported PROVIDER_MODE={settings.PROVIDER_MODE}; only 'fake' is enabled in P0")
    return _fake_adapter
