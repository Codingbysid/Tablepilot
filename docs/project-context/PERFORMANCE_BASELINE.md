# TablePilot AI — Performance Baseline

Evidence reconciled from `qa/r7/BENCHMARKS/*.json`, `qa/r7/PERFORMANCE_REPORT.md`, and **Phase 2 (2026-12-27)** Pass B runs executed against `/Users/siddharthgupta/Downloads/Documents/Tablepilot-restaurant-guards`.

## Measured Load Results (Before vs. After Phase 2)

| Run | Duration / Warmup | Reads (sched / done) | Writes (sched / done) | Read p50 / p95 / p99 / max | Write p50 / p95 / p99 / max | Status |
| --- | --- | --- | --- | --- | --- | --- |
| R6.1 smoke (recorded) | 15s | 300 / 300 | 75 / 75 | — / `526.70ms` / — / — | — / `641.63ms` / — / — | Reference |
| R7 smoke (`pilot_load_smoke_90s.json`) | 90s / 10s | 1,800 / 1,800 | 450 / 450 | 278.02 / `413.18` / 499.45 / 608.53 ms | 407.22 / `553.94` / 601.89 / 658.95 ms | PASS |
| R7 15m failed (`pilot_load_15m_failed_queue_growth.json`) | 900s / 30s | 17,660 / 605 | 4,415 / 28 | 3,231 / 14,516 / 15,541 / 15,625 ms | 7,086 / 9,993 / 10,477 / 10,608 ms | FAIL (21,433 timeouts, 9 5xx) |
| R7 15m baseline (`pilot_load_15m.json`) | 900s / 30s | 17,900 / 17,900 | 4,475 / 4,475 | 301.46 / **`665.16`** / 1,174.17 / 3,501.54 ms | 441.90 / **`1,195.50`** / 3,143.66 / 6,688.58 ms | **MISS p95** (0 drops, 0 timeouts, 0 5xx) |
| Phase 2 smoke (30s / 5s) | 30s / 5s | 600 / 600 | 150 / 150 | 174.86 / `390.15` / 620.28 / 760.23 ms | 242.88 / `417.36` / 767.59 / 828.06 ms | **PASS** (0 missed ticks) |
| **Phase 2 15m open-loop** | **900s / 30s** | **18,000 / 18,000** | **4,500 / 4,500** | **120.66 / `256.82` / 436.72 / 3,763.52 ms** | **151.17 / `321.25` / 563.53 / 3,935.24 ms** | **PASS** (0 missed, 0 drops, 0 timeouts, 0 5xx) |

*Pilot Targets (`ARCHITECTURE.md` §8):* Read p95 `< 500ms`, Write p95 `< 1,000ms`, committed-to-visible `< 2,000ms`.
- Phase 2 15m run artifact: `pilot_load_15m_phase2.json` (in conversation scratch directory).
- Phase 2 15m write split: `3,439` succeeded (`200`/`201`) + `1,061` expected `409` conflicts, `0` unexpected conflicts, `0` auth failures, `0` rate-limited, `0` timeouts, `0` 5xx, `0` dropped, `0` missed ticks.
- Phase 2 `pytest -q ../../tests` also improved from **110.94s** (Pass A) to **95.09s** (**-14.3%**, 107/107 passed).

## Improvements Implemented in Phase 2

1. **Pooled `pg_notify` publisher (`apps/api/app/adapters/sse.py`):** Replaced per-write `asyncpg.connect()` with a lazily initialized, loop-aware, auto-reconnecting `asyncpg.Pool` (`min_size=1, max_size=4`).
2. **Single-round-trip RLS context (`apps/api/app/adapters/db.py`):** Combined `set_tenant_context()` into one `SELECT set_config('role', ...), set_config('app.bypass_rls', ...), set_config('app.current_outlet_id', ...)` query (and combined `set_system_bypass()` similarly).
3. **Cached settings (`apps/api/app/core/config.py`):** Added `@lru_cache(maxsize=8)` keyed by env overrides with `get_settings.cache_clear()` hook.
4. **Eliminated duplicate floor snapshot & N+1 queries (`tx.py`, `operations_service.py`):**
   - Batched `combination_members` loading with `ANY(:cids)` in both `load_outlet_snapshot()` and `get_floor_snapshot()`.
   - Bounded `services` query when `service_dates=None` to `local_today - 1 day .. local_today + 2 days`.
   - Removed hot-path `to_regclass('public.offers')`, `to_regclass('public.whatsapp_threads')`, and `to_regclass('public.external_commitments')`.
   - Built `OutletSnapshot` in memory inside `get_floor_snapshot()` from already-fetched rows (eliminating the duplicate `load_outlet_snapshot()` + `load_queue_party_rows()` calls).
5. **Async coalesced wait recomputation (`worker/runner.py`, `actions_service.py`, `r4_actions.py`):** Moved `recompute_outlet_wait_estimates()` out of the `outlet_state FOR UPDATE` lock on write actions into `schedule_wait_recompute(outlet_id)` after commit with `flag_overruns=False` (so background recomputes never bump `table_sessions.version` behind a host's `If-Match`). Periodic worker & demo clock advance retain `flag_overruns=True`.
6. **Lightweight context endpoint & idle polling trim (`api/v1/operations.py`, `operations_service.py`, frontend):** Added `GET /v1/outlets/{id}/context` (`include_queue=true` for Waitlist, returning minimal table IDs/labels), switched Waitlist, Owner, Staff, and Integrations pages off `/floor`, and removed the 5s idle `decisionTick` poll in `floor/page.tsx`.
7. **Fixed-deadline load harness (`tests/load/pilot_acceptance.py`):** Replaced relative sleep + blocking 5-tick reconciles with fixed-deadline open-loop scheduling, background non-blocking queue reconciliation, `httpx.Limits(max_connections=200, max_keepalive_connections=100)`, honest `guest_sessions: 0`, and `missed_ticks` tracking. Result: exact **18,000 reads / 4,500 writes** (`0` missed ticks).

## Multi-Instance SSE Measurement (Before vs. After Phase 2)

Source: `tests/load/multi_instance_sse.py --a http://127.0.0.1:8010 --b http://127.0.0.1:8011`.

| Metric | R7 Baseline | Phase 2 | Notes |
| --- | ---: | ---: | --- |
| `target_table` | fallback `tables[0]` | **`T1`** (`physical_state == "READY"`) | Fixed `"AVAILABLE"` → `"READY"` bug |
| `commit_ms` | — | **272.10 ms** | Cold notify pool creation on first write |
| `pg_notify_arrival_ms` | clamped `0.0 ms` | **270.27 ms** | Write start to SSE receipt on Instance B |
| `sse_after_commit_ms` | `0.0 ms` | **0.00 ms** | Arrived 1.83 ms before Instance A returned `201` |
| `second_client_floor_fetch_ms` | 57.45 ms | **31.85 ms** | **-44.6%** (HTTP poll on Instance B, not browser DOM paint) |
| `cross_outlet_status` | `403` | **`403`** | Tenant isolation preserved |

## Remaining Profiling / Scaling Notes
- `read_max_ms` (`3,763.52ms`) and `write_max_ms` (`3,935.24ms`) show occasional tail spikes during 15m sustained writes; likely candidates for 100–1,000 outlet scale are single-worker Python CPU bursts, GC pauses, or `commands`/`events` table growth (no partitioning/retention yet).
- Actual rendered browser DOM paint latency over multi-instance SSE remains unmeasured in CI.
