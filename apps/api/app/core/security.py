from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from app.core.config import get_settings

STAFF_COOKIE_NAME = "tp_staff_session"
GUEST_COOKIE_NAME = "tp_guest_session"

ROLE_RANK: dict[str, int] = {
    "guest": 0,
    "cleaner": 1,
    "server": 1,
    "captain": 2,
    "host": 2,
    "manager": 3,
    "owner": 4,
}


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_reference_code(outlet_code: str) -> str:
    prefix = outlet_code.replace("-", "").upper()[:5]
    suffix = secrets.token_hex(3).upper()
    return f"{prefix}-{suffix}"


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def sign_session(payload: dict[str, Any], ttl_seconds: int = 86400) -> str:
    settings = get_settings()
    body = dict(payload)
    body["exp"] = int(time.time()) + ttl_seconds
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    encoded = _b64encode(raw)
    sig = hmac.new(
        settings.SESSION_SECRET.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{encoded}.{_b64encode(sig)}"


def verify_session(token: str) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    encoded, sig_b64 = token.split(".", 1)
    settings = get_settings()
    expected = hmac.new(
        settings.SESSION_SECRET.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
    ).digest()
    try:
        actual = _b64decode(sig_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected, actual):
        return None
    try:
        data: dict[str, Any] = json.loads(_b64decode(encoded).decode("utf-8"))
    except Exception:
        return None
    if int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


def compute_payload_fingerprint(
    *,
    outlet_id: str,
    actor_scope: str,
    operation: str,
    target_id: str | None,
    expected_version: int | None,
    payload: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "outlet_id": outlet_id,
            "actor_scope": actor_scope,
            "operation": operation,
            "target_id": target_id,
            "expected_version": expected_version,
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_if_match(header_value: str | None) -> int | None:
    if header_value is None:
        return None
    cleaned = header_value.strip().strip('"').removeprefix("W/").strip('"')
    if cleaned.startswith("v"):
        cleaned = cleaned[1:]
    try:
        return int(cleaned)
    except ValueError:
        return None
