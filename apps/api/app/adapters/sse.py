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

    async def publish_revocation_check(self, outlet_id: UUID | str, user_id: str) -> None:
        """Broadcast an immediate revocation-check sentinel to an outlet's SSE subscribers (R9.1 M-03)."""
        ch = self._channel(outlet_id)
        payload = json.dumps({"type": "revocation_check", "user_id": user_id})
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

_notify_pool: asyncpg.Pool | None = None
_notify_pool_loop: asyncio.AbstractEventLoop | None = None
_notify_pool_dsn: str | None = None
_notify_pool_lock: asyncio.Lock | None = None
_notify_pool_lock_loop: asyncio.AbstractEventLoop | None = None


def _asyncpg_dsn() -> str:
    url = get_settings().DATABASE_URL
    return url.replace("postgresql+asyncpg://", "postgresql://")


def _get_pool_lock() -> asyncio.Lock:
    global _notify_pool_lock, _notify_pool_lock_loop
    loop = asyncio.get_running_loop()
    if _notify_pool_lock is None or _notify_pool_lock_loop is not loop:
        _notify_pool_lock = asyncio.Lock()
        _notify_pool_lock_loop = loop
    return _notify_pool_lock


async def _get_notify_pool() -> asyncpg.Pool:
    global _notify_pool, _notify_pool_loop, _notify_pool_dsn
    loop = asyncio.get_running_loop()
    dsn = _asyncpg_dsn()
    if (
        _notify_pool is not None
        and _notify_pool_loop is loop
        and _notify_pool_dsn == dsn
        and not _notify_pool._closed  # noqa: SLF001
    ):
        return _notify_pool

    async with _get_pool_lock():
        if (
            _notify_pool is not None
            and _notify_pool_loop is loop
            and _notify_pool_dsn == dsn
            and not _notify_pool._closed  # noqa: SLF001
        ):
            return _notify_pool
        if _notify_pool is not None and _notify_pool_loop is loop:
            try:
                await _notify_pool.close()
            except Exception:
                pass
        _notify_pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
        _notify_pool_loop = loop
        _notify_pool_dsn = dsn
        return _notify_pool


async def close_notify_pool() -> None:
    global _notify_pool, _notify_pool_loop, _notify_pool_dsn
    pool = _notify_pool
    pool_loop = _notify_pool_loop
    _notify_pool = None
    _notify_pool_loop = None
    _notify_pool_dsn = None
    if pool is None:
        return
    try:
        current = asyncio.get_running_loop()
        if pool_loop is current:
            await pool.close()
    except Exception:
        pass


async def _reset_notify_pool() -> None:
    global _notify_pool, _notify_pool_loop, _notify_pool_dsn
    async with _get_pool_lock():
        pool = _notify_pool
        pool_loop = _notify_pool_loop
        _notify_pool = None
        _notify_pool_loop = None
        _notify_pool_dsn = None
    if pool is not None:
        try:
            current = asyncio.get_running_loop()
            if pool_loop is current:
                await pool.close()
        except Exception:
            pass


async def notify_outlet_revision(outlet_id: UUID, revision: int) -> None:
    await broker.publish_revision(outlet_id, revision)
    payload = json.dumps({"outlet_id": str(outlet_id), "revision": revision})
    for attempt in range(2):
        try:
            pool = await _get_notify_pool()
            async with pool.acquire() as conn:
                await conn.execute("SELECT pg_notify($1, $2)", NOTIFY_CHANNEL, payload)
            return
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as exc:
            await _reset_notify_pool()
            if attempt == 0:
                logger.warning("Retrying cross-instance revision notify after reconnect: %s", exc)
                continue
            logger.exception("Failed to publish cross-instance revision notification")
        except Exception:
            logger.exception("Failed to publish cross-instance revision notification")
            return


async def notify_staff_revocation(outlet_id: UUID, user_id: str) -> None:
    """Publish immediate staff revocation check locally and over Postgres NOTIFY (R9.1 M-03)."""
    await broker.publish_revocation_check(outlet_id, user_id)
    payload = f"revoke:{outlet_id}:{user_id}"
    for attempt in range(2):
        try:
            pool = await _get_notify_pool()
            async with pool.acquire() as conn:
                await conn.execute("SELECT pg_notify($1, $2)", NOTIFY_CHANNEL, payload)
            return
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as exc:
            await _reset_notify_pool()
            if attempt == 0:
                logger.warning("Retrying cross-instance revocation notify after reconnect: %s", exc)
                continue
            logger.exception("Failed to publish cross-instance revocation notification")
        except Exception:
            logger.exception("Failed to publish cross-instance revocation notification")
            return


async def _listen_loop() -> None:
    global _listener_conn
    while True:
        try:
            _listener_conn = await asyncpg.connect(_asyncpg_dsn())

            def _on_notify(
                _conn: asyncpg.Connection, _pid: int, _channel: str, payload: str
            ) -> None:
                if payload.startswith("revoke:"):
                    parts = payload.split(":", 2)
                    if len(parts) == 3:
                        _, oid_str, uid_str = parts
                        asyncio.create_task(broker.publish_revocation_check(oid_str, uid_str))
                    return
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
    await close_notify_pool()
