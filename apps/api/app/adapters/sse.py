from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from uuid import UUID

logger = logging.getLogger("tablepilot.sse")


class OutletEventBroker:
    """In-process tenant-scoped SSE broker. Sends revision hints ONLY (never raw PII)."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)

    def _channel(self, outlet_id: UUID | str) -> str:
        return f"outlet:{UUID(str(outlet_id))}"

    def subscribe(self, outlet_id: UUID | str) -> asyncio.Queue[str]:
        ch = self._channel(outlet_id)
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._subscribers[ch].add(q)
        return q

    def unsubscribe(self, outlet_id: UUID | str, q: asyncio.Queue[str]) -> None:
        ch = self._channel(outlet_id)
        self._subscribers[ch].discard(q)
        if not self._subscribers[ch]:
            self._subscribers.pop(ch, None)

    async def publish_revision(self, outlet_id: UUID | str, revision: int, kind: str = "state_changed") -> None:
        ch = self._channel(outlet_id)
        payload = json.dumps({"type": kind, "revision": revision})
        dead: list[asyncio.Queue[str]] = []
        for q in list(self._subscribers.get(ch, set())):
            try:
                if q.full():
                    _ = q.get_nowait()
                q.put_nowait(payload)
            except Exception:
                dead.append(q)
        for q in dead:
            self.unsubscribe(outlet_id, q)


broker = OutletEventBroker()


async def notify_outlet_revision(outlet_id: UUID, revision: int) -> None:
    await broker.publish_revision(outlet_id, revision)
