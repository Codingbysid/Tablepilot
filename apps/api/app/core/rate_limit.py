from __future__ import annotations

import math
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AppError

WINDOW_SECONDS = 60.0


class SlidingWindowRateLimiter:
    """In-memory per-(bucket, client_ip) sliding-window rate limiter.

    Keeps local/single-instance deployments simple with zero external Redis dependency.
    For multi-worker production deployments, replace this backing store with Redis.
    """

    def __init__(self, window_seconds: float = WINDOW_SECONDS) -> None:
        self._window_seconds = window_seconds
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, *, bucket: str, client_key: str, limit: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self._window_seconds
        key = (bucket, client_key)
        timestamps = self._events[key]
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()
        if len(timestamps) >= limit:
            retry_after = max(1, math.ceil(self._window_seconds - (now - timestamps[0])))
            return False, retry_after
        timestamps.append(now)
        return True, 0

    def reset(self) -> None:
        self._events.clear()


rate_limiter = SlidingWindowRateLimiter()


def reset_rate_limiter() -> None:
    rate_limiter.reset()


def rate_limit_dependency(
    bucket: str,
    limit_getter: Callable[[], int],
) -> Callable[[Request], Awaitable[None]]:
    async def _enforce(request: Request) -> None:
        settings = get_settings()
        if not settings.RATE_LIMIT_ENABLED:
            return
        limit = limit_getter()
        if limit <= 0:
            return
        client_host = request.client.host if request.client else "unknown"
        allowed, retry_after = rate_limiter.check(
            bucket=bucket,
            client_key=client_host,
            limit=limit,
        )
        if not allowed:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Too many requests. Please retry shortly.",
                details={"retry_after_seconds": retry_after, "bucket": bucket},
            )

    return _enforce
