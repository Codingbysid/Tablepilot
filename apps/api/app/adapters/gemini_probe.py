from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any

from app.adapters.gemini_assistant import _create_genai_client
from app.core.config import get_settings

_PROBE_TTL_SECONDS = 60.0
_PROBE_TIMEOUT_SECONDS = 8.0
_cache: dict[str, Any] = {"at": 0.0, "key_fingerprint": "", "result": None}


def _key_fingerprint(api_key: str | None) -> str:
    if not api_key:
        return ""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def _probe_sync() -> dict[str, Any]:
    settings = get_settings()
    if not settings.gemini_configured:
        return {
            "ok": False,
            "configured": False,
            "state": "CONFIGURATION_REQUIRED",
            "mode": "fake-or-unset",
        }

    client = _create_genai_client()
    # Listing models is a lightweight authenticated round-trip and does not send guest data.
    listed = 0
    for _ in client.models.list():
        listed += 1
        if listed >= 1:
            break
    if listed < 1:
        return {
            "ok": False,
            "configured": True,
            "state": "DEGRADED",
            "mode": "configured-unverified",
        }
    return {
        "ok": True,
        "configured": True,
        "state": "CONNECTED",
        "mode": "live-verified",
    }


async def probe_gemini_connection(*, force: bool = False) -> dict[str, Any]:
    """Return CONNECTED only after a real Gemini API probe succeeds."""
    settings = get_settings()
    fingerprint = _key_fingerprint(settings.GEMINI_API_KEY)
    now = time.monotonic()
    cached = _cache.get("result")
    if (
        not force
        and cached is not None
        and _cache.get("key_fingerprint") == fingerprint
        and now - float(_cache.get("at") or 0) < _PROBE_TTL_SECONDS
    ):
        return dict(cached)

    if not settings.gemini_configured:
        result = {
            "ok": False,
            "configured": False,
            "state": "CONFIGURATION_REQUIRED",
            "mode": "fake-or-unset",
        }
        _cache.update({"at": now, "key_fingerprint": fingerprint, "result": result})
        return dict(result)

    try:
        result = await asyncio.wait_for(asyncio.to_thread(_probe_sync), timeout=_PROBE_TIMEOUT_SECONDS)
    except Exception:
        result = {
            "ok": False,
            "configured": True,
            "state": "DEGRADED",
            "mode": "configured-unverified",
        }
    _cache.update({"at": now, "key_fingerprint": fingerprint, "result": result})
    return dict(result)


def clear_gemini_probe_cache() -> None:
    _cache.update({"at": 0.0, "key_fingerprint": "", "result": None})
