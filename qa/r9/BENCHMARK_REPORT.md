# TablePilot AI — R9 Reconciled Benchmark Report

**Date:** 2026-12-29  
**Branch:** `main`  
**Migration Head:** `013_r9_pilot_readiness`  
**Environment:** macOS local PostgreSQL 16 (`tablepilot-postgres`, Docker, port 5433) + local FastAPI/uvicorn + Chromium Playwright (single host; multi-region/WAN latencies will differ in production).

## 1. Reconciliation of 15-Minute Load Baselines

| Benchmark Run | Scope / Status | Read Requests | Write Requests | Read p95 | Write p95 | Missed / Errors |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `qa/r7/BENCHMARKS/pilot_load_15m.json` | **SUPERSEDED** (pre-optimization R7 baseline) | 17,900 (expected 18,000) | 4,475 (expected 4,500) | 665.16 ms *(missed <500ms)* | 1,195.50 ms *(missed <1,000ms)* | 5-tick drift; per-write unpooled `pg_notify` + duplicate snapshot load |
| Phase 2 Open-Loop Hardened (`pilot_acceptance.py`) | **CURRENT** (post-optimization baseline) | **18,000** | **4,500** | **256.82 ms** *(PASS)* | **321.25 ms** *(PASS)* | **0 missed, 0 dropped, 0 timeouts, 0 5xx** |

**What changed between R7 and Phase 2:**
- Replaced per-write `asyncpg.connect()` `pg_notify` with a pooled auto-reconnecting publisher (`adapters/sse.py`).
- Eliminated duplicate `load_outlet_snapshot()` inside `get_floor_snapshot()`, batched `combination_members`, bounded `services` date queries, and removed hot-path `to_regclass()`.
- Moved `recompute_outlet_wait_estimates()` out of the `outlet_state FOR UPDATE` write lock into a coalesced post-commit background task (`worker/runner.py`).
- Combined `set_tenant_context()` into a single SQL round trip and cached `get_settings()`.
- Upgraded `pilot_acceptance.py` to fixed-deadline open-loop scheduling with raised `httpx.Limits`.

> The older `qa/r7/BENCHMARKS/pilot_load_15m.json` artifact is retained strictly for audit history and is **superseded** by the Phase 2 open-loop run above.

## 2. R8.2 Bounded Reassignment Solver Benchmark

Measured via `tests/test_r8_2_reassignment.py::test_r8_2_solver_benchmark_10_40_75_100_tables` (`budget_ms=25.0`, target `< 50ms`):

| Tables | Bookings / Overruns | Solver Runtime | Proposals Generated | Target | Status |
| ---: | --- | ---: | ---: | ---: | --- |
| 10 | 5 bookings / 2 overruns | **0.05 ms** | 2 | < 50 ms | PASS |
| 40 | 20 bookings / 4 overruns | **0.15 ms** | 2 | < 50 ms | PASS |
| 75 | 37 bookings / 7 overruns | **0.47 ms** | 4 | < 50 ms | PASS |
| 100 | 50 bookings / 10 overruns | **0.65 ms** | 4 | < 50 ms | PASS |

## 3. R9 Two-Browser DOM-Rendered Sync Latency

Measured via `apps/web/e2e/r9_browser_sync_latency.spec.ts` across **10 consecutive `staff_join_queue` mutations** from Host A to Host B's rendered DOM in Chromium (SSE live channel, target p95 `< 2000ms`):

- **Samples:** 10 (full-suite run: `[160, 190, 163, 153, 141, 156, 139, 156, 185, 169]` ms; standalone run: `[234, 311, 145, 157, 170, 163, 155, 174, 176, 173]` ms)
- **p50:** **156 ms** (standalone: `170 ms`)
- **p95:** **190 ms** (standalone: `311 ms`) *(PASS — >10× faster than 2,000 ms budget)*
- **max:** **190 ms** (standalone: `311 ms`)

## 4. Multi-Instance SSE Backend Arrival (Phase 2 Reference)

- `pg_notify_arrival_ms`: `270.27 ms`
- `second_client_floor_fetch_ms`: `31.85 ms`
- Cross-outlet SSE subscription: `403 Forbidden` (tenant isolation verified)

## 5. Limitations
- Local single-host loopback latency does not include cellular/Wi-Fi jitter inside a real dining room or Supabase cross-AZ TLS latency.
- Physical iPad/Android tablet thermal/network drop testing remains an external pilot gate (`qa/r9/STAGING_VERIFICATION_CHECKLIST.md`).
