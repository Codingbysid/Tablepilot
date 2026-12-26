"""Reproducible A11 load script for TablePilot AI pilot profile.

Profile (ARCHITECTURE.md Section 8):
- 3 outlets (uses seeded BLR-01, BLR-02 plus synthetic API traffic)
- Target mix: 20 reads/s + 5 writes/s for configurable duration (default 20s for fast local CI)
- Reports p50, p95, p99 latencies and error counts.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import time
from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx

IST = ZoneInfo("Asia/Kolkata")


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = (len(s) - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(s[lo], 2)
    return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 2)


async def run_load(base_url: str, duration_s: int, reads_per_s: int, writes_per_s: int) -> None:
    read_lat_ms: list[float] = []
    write_lat_ms: list[float] = []
    read_errors = 0
    write_errors = 0
    write_conflicts = 0

    end_time = time.monotonic() + duration_s
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        # Obtain host tokens for BLR-01 and BLR-02
        r1 = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"})
        r2 = await client.post("/v1/auth/demo-login", json={"outlet_code": "BLR-02", "role": "host"})
        r1.raise_for_status()
        r2.raise_for_status()
        client.cookies.clear()
        b1_id = r1.json()["outlet_id"]
        b2_id = r2.json()["outlet_id"]
        b1_hdr = {"Authorization": f"Bearer {r1.json()['session_token']}"}
        b2_hdr = {"Authorization": f"Bearer {r2.json()['session_token']}"}

        async def do_read(i: int) -> None:
            nonlocal read_errors
            t0 = time.perf_counter()
            try:
                if i % 2 == 0:
                    resp = await client.get(f"/v1/outlets/{b1_id}/floor", headers=b1_hdr, cookies={})
                else:
                    resp = await client.get(f"/v1/outlets/{b2_id}/floor", headers=b2_hdr, cookies={})
                if resp.status_code != 200:
                    read_errors += 1
            except Exception:
                read_errors += 1
            finally:
                read_lat_ms.append((time.perf_counter() - t0) * 1000.0)

        async def do_write(i: int) -> None:
            nonlocal write_errors, write_conflicts
            t0 = time.perf_counter()
            try:
                slug = "blr-01" if i % 2 == 0 else "blr-02"
                start_utc = datetime(2027, 1, 11, 18 + (i % 3), (i % 4) * 15, tzinfo=IST).astimezone(UTC).isoformat()
                resp = await client.post(
                    f"/v1/public/{slug}/holds",
                    headers={"Idempotency-Key": f"load-{uuid4()}"},
                    json={"start_utc": start_utc, "party_size": 2},
                )
                if resp.status_code in (201, 409):
                    if resp.status_code == 409:
                        write_conflicts += 1
                else:
                    write_errors += 1
            except Exception:
                write_errors += 1
            finally:
                write_lat_ms.append((time.perf_counter() - t0) * 1000.0)

        tick = 0
        while time.monotonic() < end_time:
            t_tick = time.monotonic()
            tasks = [do_read(tick * reads_per_s + i) for i in range(reads_per_s)]
            tasks += [do_write(tick * writes_per_s + i) for i in range(writes_per_s)]
            await asyncio.gather(*tasks)
            tick += 1
            sleep_for = max(0.0, 1.0 - (time.monotonic() - t_tick))
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)

    print("=== TablePilot AI Load Test Results (A11) ===")
    print(f"Duration: {duration_s}s | Target: {reads_per_s} reads/s, {writes_per_s} writes/s")
    print(
        f"Reads:  count={len(read_lat_ms)} errors={read_errors} "
        f"p50={_pct(read_lat_ms, 0.50)}ms p95={_pct(read_lat_ms, 0.95)}ms p99={_pct(read_lat_ms, 0.99)}ms"
    )
    print(
        f"Writes: count={len(write_lat_ms)} errors={write_errors} capacity_409={write_conflicts} "
        f"p50={_pct(write_lat_ms, 0.50)}ms p95={_pct(write_lat_ms, 0.95)}ms p99={_pct(write_lat_ms, 0.99)}ms"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--duration", type=int, default=15)
    parser.add_argument("--reads-per-s", type=int, default=20)
    parser.add_argument("--writes-per-s", type=int, default=5)
    args = parser.parse_args()
    asyncio.run(run_load(args.base_url, args.duration, args.reads_per_s, args.writes_per_s))


if __name__ == "__main__":
    main()
