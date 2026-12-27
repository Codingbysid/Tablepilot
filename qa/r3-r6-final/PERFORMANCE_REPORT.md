# TablePilot AI — Performance Report (`integration/r1-r6-audit`)

## 1. API Load Benchmark (A11 — `tests/load/load_test.py`)
Environment: Local single-process Uvicorn (`127.0.0.1:8001`) backed by Docker PostgreSQL 16 (`localhost:5433`), `RATE_LIMIT_PUBLIC_PER_MINUTE=5000`, `RATE_LIMIT_AUTH_PER_MINUTE=1000`.
- **Duration:** `15s`
- **Target mix:** `20 reads/s` (`GET /outlets/{id}/floor` across `BLR-01` & `BLR-02`) + `5 writes/s` (`POST /public/{slug}/holds`)

| Operation | Count | Errors | Capacity `409`s | p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reads (`/floor`) | 300 | **0** | — | 350.03 ms | 698.34 ms | 716.46 ms |
| Writes (`/holds`) | 75 | **0** | 61 | 425.39 ms | 785.62 ms | 868.49 ms |

*Observation:* Zero unexpected 5xx/timeout errors. Single-worker local Python latency sits around 350–425 ms median under simultaneous 25 req/s bursts; for multi-outlet production Cloud Run traffic, run multiple Uvicorn workers + pooled PgBouncer/Cloud SQL connections and cache read-only layout metadata per `(outlet_id, floor_version_number)` if p95 < 250 ms is targeted.

## 2. Interactive 100-Table Floor-Plan Builder (`1024×768` Tablet Viewport)
Measured inside Chromium Playwright (`apps/web/e2e/r5_floor_builder.spec.ts`):
- **SVG table nodes rendered:** `100` (40 `BLR-03` + 60 appended non-overlapping `B1–B60`)
- **Pointer-drag frames sampled:** `20`
- **Average `pointermove` update time:** **`0.07 ms`**
- **Max `pointermove` update time:** **`0.20 ms`**
- **Network requests during `pointermove`:** **`0`** (mutations commit only on `pointerup` / save)

## 3. Next.js 15.5.31 Production Bundle Sizes
Shared First Load JS: **`103 kB`**

| Route | Route JS | First Load JS |
| --- | ---: | ---: |
| `/staff/login` | 5.71 kB | 112 kB |
| `/staff/[outletId]/floor` | 14.1 kB | 140 kB |
| `/staff/[outletId]/reservations` | 5.38 kB | 131 kB |
| `/staff/[outletId]/waitlist` | 4.53 kB | 130 kB |
| `/staff/[outletId]/server` | 3.09 kB | 124 kB |
| `/staff/[outletId]/staff` | 2.06 kB | 123 kB |
| `/staff/[outletId]/owner` | 4.92 kB | 126 kB |
| `/staff/[outletId]/editor` | 22.8 kB | 144 kB |
| `/book/[slug]` | 5.79 kB | 112 kB |
| `/queue/[slug]` | 2.57 kB | 109 kB |
