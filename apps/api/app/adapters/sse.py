from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from uuid import UUID

import asyncpg

from app.core.config import get_settings

logger = logging.getLogger("tablepilot.sse")

NOTIFY_CHANNEL = "tablepilot_revisions"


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
_listener_task: asyncio.Task[None] | None = None
_listener_conn: asyncpg.Connection | None = None


def _asyncpg_dsn() -> str:
    url = get_settings().DATABASE_URL
    return url.replace("postgresql+asyncpg://", "postgresql://")


async def notify_outlet_revision(outlet_id: UUID, revision: int) -> None:
    await broker.publish_revision(outlet_id, revision)
    try:
        conn = await asyncpg.connect(_asyncpg_dsn())
        try:
            await conn.execute(
                "SELECT pg_notify($1, $2)",
                NOTIFY_CHANNEL,
                json.dumps({"outlet_id": str(outlet_id), "revision": revision}),
            )
        finally:
            await conn.close()
    except Exception:
        logger.exception("Failed to publish cross-instance revision notification")


async def _listen_loop() -> None:
    global _listener_conn
    while True:
        try:
            _listener_conn = await asyncpg.connect(_asyncpg_dsn())

            def _on_notify(
                _conn: asyncpg.Connection, _pid: int, _channel: str, payload: str
            ) -> None:
                try:
                    data = json.loads(payload)
                    outlet_id = data["outlet_id"]
                    revision = int(data["revision"])
                except Exception:
                    return
                asyncio.create_task(broker.publish_revision(outlet_id, revision))

            await _listener_conn.add_listener(NOTIFY_CHANNEL, _on_notify)
            while True:
                await asyncio.sleep(30)
                await _listener_conn.execute("SELECT 1")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Revision listener disconnected; retrying")
            await asyncio.sleep(1)
        finally:
            if _listener_conn is not None:
                await _listener_conn.close()
                _listener_conn = None


async def start_revision_listener() -> None:
    global _listener_task
    if _listener_task is None or _listener_task.done():
        _listener_task = asyncio.create_task(_listen_loop())


async def stop_revision_listener() -> None:
    global _listener_task
    if _listener_task is not None:
        _listener_task.cancel()
        try:
            await _listener_task
        except asyncio.CancelledError:
            pass
        _listener_task = None
