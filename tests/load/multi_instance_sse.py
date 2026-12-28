"""Measure cross-instance SSE propagation against two local API processes."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from uuid import uuid4

import httpx


async def wait_revision(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    min_revision: int,
    timeout: float,
) -> tuple[float, int]:
    started = time.perf_counter()
    last = 0
    while time.perf_counter() - started < timeout:
        resp = await client.get(url, headers=headers)
        if resp.status_code == 200:
            last = int(resp.json()["revision"])
            if last >= min_revision:
                return (time.perf_counter() - started) * 1000, last
        await asyncio.sleep(0.05)
    return (time.perf_counter() - started) * 1000, last


async def run(instance_a: str, instance_b: str) -> dict:
    async with httpx.AsyncClient(timeout=10.0) as client:
        login_a = await client.post(f"{instance_a}/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"})
        login_a.raise_for_status()
        token_a = login_a.json()["session_token"]
        outlet = login_a.json()["outlet_id"]
        client.cookies.clear()
        login_b = await client.post(f"{instance_b}/v1/auth/demo-login", json={"outlet_code": "BLR-01", "role": "host"})
        login_b.raise_for_status()
        token_b = login_b.json()["session_token"]
        client.cookies.clear()
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        before = (await client.get(f"{instance_b}/v1/outlets/{outlet}/floor", headers=headers_b)).json()
        sse_revision = None
        commit_at = {"t": 0.0}
        event_at = {"t": 0.0}

        async def listen() -> None:
            nonlocal sse_revision
            async with client.stream(
                "GET",
                f"{instance_b}/v1/outlets/{outlet}/events",
                headers=headers_b,
                timeout=8.0,
            ) as stream:
                async for line in stream.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = json.loads(line[5:].strip() or "{}")
                    if int(payload.get("revision") or 0) > int(before["revision"]):
                        event_at["t"] = time.perf_counter()
                        sse_revision = int(payload["revision"])
                        return

        listener = asyncio.create_task(listen())
        await asyncio.sleep(0.3)
        free = next(
            (t for t in before["tables"] if t.get("physical_state") == "READY" and not t.get("session")),
            before["tables"][0],
        )
        t0 = time.perf_counter()
        seated = await client.post(
            f"{instance_a}/v1/outlets/{outlet}/actions",
            headers={**headers_a, "Idempotency-Key": f"sse-{uuid4()}"},
            json={
                "action": "seat_walkin",
                "payload": {"table_id": free["id"], "party_size": 2, "guest_display_name": "SSE Guest"},
            },
        )
        commit_at["t"] = time.perf_counter()
        commit_ms = (commit_at["t"] - t0) * 1000
        floor_fetch_ms, rev = await wait_revision(
            client,
            f"{instance_b}/v1/outlets/{outlet}/floor",
            headers_b,
            int(before["revision"]) + 1,
            5.0,
        )
        try:
            await asyncio.wait_for(listener, timeout=5.0)
        except Exception:
            listener.cancel()

        pg_notify_arrival_ms = (
            round((event_at["t"] - t0) * 1000, 2) if event_at["t"] else None
        )
        sse_after_commit_ms = (
            round(max(0.0, (event_at["t"] - commit_at["t"]) * 1000), 2)
            if event_at["t"] and commit_at["t"]
            else None
        )
        other = await client.post(f"{instance_b}/v1/auth/demo-login", json={"outlet_code": "BLR-02", "role": "host"})
        other_headers = {"Authorization": f"Bearer {other.json()['session_token']}"}
        client.cookies.clear()
        leak = await client.get(f"{instance_b}/v1/outlets/{outlet}/floor", headers=other_headers)
        return {
            "seat_status": seated.status_code,
            "target_table": free["label"],
            "commit_ms": round(commit_ms, 2),
            "pg_notify_arrival_ms": pg_notify_arrival_ms,
            "sse_after_commit_ms": sse_after_commit_ms,
            "second_client_floor_fetch_ms": round(floor_fetch_ms, 2),
            "sse_revision": sse_revision,
            "before_revision": before["revision"],
            "after_revision": rev,
            "cross_outlet_status": leak.status_code,
            "note": (
                "pg_notify_arrival_ms measures write start to SSE event receipt on instance B; "
                "second_client_floor_fetch_ms measures HTTP poll of instance B /floor after commit "
                "(not rendered browser DOM paint latency)."
            ),
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--a", default="http://127.0.0.1:8000")
    parser.add_argument("--b", default="http://127.0.0.1:8001")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    result = asyncio.run(run(args.a, args.b))
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)


if __name__ == "__main__":
    main()
