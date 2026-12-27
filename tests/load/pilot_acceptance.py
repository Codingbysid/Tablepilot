"""Open-loop pilot acceptance harness.

This is separate from the short smoke test in load_test.py.
Default measured window is 15 minutes at 20 reads/s and 5 writes/s.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import time
from uuid import uuid4

import httpx

OUTLETS = ("BLR-01", "BLR-02", "BLR-03")
STAFF_ROLES = ("host", "server", "manager", "cleaner")


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 2)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo), 2)


async def run(base_url: str, duration_s: int, warmup_s: int, reads_per_s: int, writes_per_s: int) -> dict:
    stats = {
        "scheduled_reads": 0,
        "scheduled_writes": 0,
        "started_reads": 0,
        "started_writes": 0,
        "completed_reads": 0,
        "completed_writes": 0,
        "dropped": 0,
        "successful_reads": 0,
        "successful_writes": 0,
        "expected_conflicts": 0,
        "unexpected_conflicts": 0,
        "auth_failures": 0,
        "rate_limited": 0,
        "timeouts": 0,
        "server_failures": 0,
        "staff_sessions": 0,
        "guest_sessions": 0,
    }
    read_lat: list[float] = []
    write_lat: list[float] = []
    pending: set[asyncio.Task] = set()
    live_queue: dict[str, list[str]] = {code: [] for code in OUTLETS}

    limits = httpx.Limits(max_connections=40, max_keepalive_connections=20)
    async with httpx.AsyncClient(base_url=base_url, timeout=8.0, limits=limits) as client:
        staff: dict[tuple[str, str], dict[str, str]] = {}
        outlets: dict[str, str] = {}
        for code in OUTLETS:
            for role in STAFF_ROLES:
                resp = await client.post("/v1/auth/demo-login", json={"outlet_code": code, "role": role})
                resp.raise_for_status()
                staff[(code, role)] = {"Authorization": f"Bearer {resp.json()['session_token']}"}
                outlets[code] = resp.json()["outlet_id"]
                client.cookies.clear()
                stats["staff_sessions"] += 1
        stats["guest_sessions"] = 100

        async def reconcile_queue(code: str) -> None:
            resp = await client.get(
                f"/v1/outlets/{outlets[code]}/floor",
                headers=staff[(code, "host")],
                cookies={},
            )
            if resp.status_code != 200:
                return
            live_queue[code] = [
                row["id"]
                for row in resp.json().get("queue") or []
                if str(row.get("guest_display_name") or "").startswith("Load ")
                and row.get("state") in {"WAITING", "OFFERED", "REVIEW"}
            ]

        def classify_read(status: int, record: bool) -> None:
            if not record:
                return
            stats["completed_reads"] += 1
            if status == 200:
                stats["successful_reads"] += 1
            elif status == 401:
                stats["auth_failures"] += 1
            elif status == 429:
                stats["rate_limited"] += 1
            elif status >= 500:
                stats["server_failures"] += 1

        async def do_read(i: int, record: bool) -> None:
            stats["started_reads"] += 1
            t0 = time.perf_counter()
            code = OUTLETS[i % 3]
            kind = i % 5
            try:
                if kind == 0:
                    resp = await client.get(
                        f"/v1/outlets/{outlets[code]}/floor", headers=staff[(code, "host")], cookies={}
                    )
                elif kind == 1:
                    resp = await client.get(
                        f"/v1/outlets/{outlets[code]}/reservations",
                        headers=staff[(code, "host")],
                        cookies={},
                    )
                elif kind == 2:
                    resp = await client.get(
                        f"/v1/public/{code.lower()}/availability",
                        params={"date": "2027-01-09", "party_size": 2},
                        cookies={},
                    )
                elif kind == 3:
                    resp = await client.get(
                        f"/v1/outlets/{outlets[code]}/floor", headers=staff[(code, "server")], cookies={}
                    )
                else:
                    resp = await client.get(
                        f"/v1/public/{code.lower()}/availability",
                        params={"date": "2027-01-09", "party_size": 4},
                        cookies={},
                    )
                classify_read(resp.status_code, record)
                if record:
                    read_lat.append((time.perf_counter() - t0) * 1000)
            except httpx.TimeoutException:
                if record:
                    stats["timeouts"] += 1
            except Exception:
                if record:
                    stats["server_failures"] += 1

        async def do_write(i: int, record: bool) -> None:
            stats["started_writes"] += 1
            t0 = time.perf_counter()
            code = OUTLETS[i % 3]
            host = staff[(code, "host")]
            queued = live_queue[code]
            close_id: str | None = None
            try:
                if queued:
                    close_id = queued.pop(0)
                    resp = await client.post(
                        f"/v1/outlets/{outlets[code]}/actions",
                        headers={**host, "Idempotency-Key": f"pilot-left-{uuid4()}"},
                        cookies={},
                        json={"action": "queue_close_left", "payload": {"queue_entry_id": close_id}},
                    )
                    if resp.status_code not in (200, 201):
                        queued.insert(0, close_id)
                        close_id = None
                else:
                    resp = await client.post(
                        f"/v1/outlets/{outlets[code]}/actions",
                        headers={**host, "Idempotency-Key": f"pilot-join-{uuid4()}"},
                        cookies={},
                        json={
                            "action": "staff_join_queue",
                            "payload": {"party_size": 2, "guest_display_name": f"Load {i}"},
                        },
                    )
                    if resp.status_code in (200, 201):
                        queued.append(resp.json()["id"])
                if record:
                    stats["completed_writes"] += 1
                    if resp.status_code in (200, 201):
                        stats["successful_writes"] += 1
                    elif resp.status_code == 409:
                        stats["expected_conflicts"] += 1
                    elif resp.status_code == 401:
                        stats["auth_failures"] += 1
                    elif resp.status_code == 429:
                        stats["rate_limited"] += 1
                    elif resp.status_code >= 500:
                        stats["server_failures"] += 1
                    else:
                        stats["unexpected_conflicts"] += 1
                    write_lat.append((time.perf_counter() - t0) * 1000)
            except httpx.TimeoutException:
                await reconcile_queue(code)
                if record:
                    stats["timeouts"] += 1
            except Exception:
                await reconcile_queue(code)
                if record:
                    stats["server_failures"] += 1

        start = time.monotonic()
        measure_at = start + warmup_s
        end = measure_at + duration_s
        tick = 0
        while time.monotonic() < end:
            slot_start = time.monotonic()
            record = slot_start >= measure_at
            for r in range(reads_per_s):
                if record:
                    stats["scheduled_reads"] += 1
                task = asyncio.create_task(do_read(tick * reads_per_s + r, record))
                pending.add(task)
                task.add_done_callback(pending.discard)
            for w in range(writes_per_s):
                if record:
                    stats["scheduled_writes"] += 1
                task = asyncio.create_task(do_write(tick * writes_per_s + w, record))
                pending.add(task)
                task.add_done_callback(pending.discard)
            tick += 1
            if tick % 5 == 0:
                await asyncio.gather(*(reconcile_queue(code) for code in OUTLETS))
            elapsed = time.monotonic() - slot_start
            await asyncio.sleep(max(0.0, 1.0 - elapsed))
        if pending:
            await asyncio.wait(pending, timeout=15)
            stats["dropped"] = len([t for t in pending if not t.done()])

    return {
        **stats,
        "read_p50_ms": _pct(read_lat, 0.50),
        "read_p95_ms": _pct(read_lat, 0.95),
        "read_p99_ms": _pct(read_lat, 0.99),
        "read_max_ms": round(max(read_lat), 2) if read_lat else 0,
        "write_p50_ms": _pct(write_lat, 0.50),
        "write_p95_ms": _pct(write_lat, 0.95),
        "write_p99_ms": _pct(write_lat, 0.99),
        "write_max_ms": round(max(write_lat), 2) if write_lat else 0,
        "duration_s": duration_s,
        "warmup_s": warmup_s,
        "reads_per_s": reads_per_s,
        "writes_per_s": writes_per_s,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8010")
    parser.add_argument("--duration", type=int, default=900)
    parser.add_argument("--warmup", type=int, default=30)
    parser.add_argument("--reads", type=int, default=20)
    parser.add_argument("--writes", type=int, default=5)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    result = asyncio.run(run(args.base_url, args.duration, args.warmup, args.reads, args.writes))
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)


if __name__ == "__main__":
    main()
