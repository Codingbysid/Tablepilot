# TablePilot AI · R6 Performance Report

Measured on local macOS dev host (`Python 3.13.9`, `PostgreSQL 16` container on `localhost:5433`, `Next.js 15.5.31`, Playwright Chromium).

## 1. Operational Action & Live Sync Latency

| Metric | Target | Measured | Status |
| --- | --- | --- | --- |
| R6 Server 1-tap meal-stage update (click → `POST /actions` `200`) | `< 2000 ms` | **`186 ms`** (initial run: `89 ms`) | PASS |
| R5 100-table tablet drag (`20` pointermove samples, regression) | `< 16 ms` avg | **`0.07 ms` avg / `0.30 ms` max** | PASS |
| Full Pytest suite (`53` tests incl. 50-conn race & full shift sim) | Pass | **`61.88 s`** | PASS |
| Full Playwright E2E suite (`11` specs) | Pass | **`2.2 m`** | PASS |

## 2. Next.js Production Build Bundle Sizes (`next build`)

| Route | Route Size | First Load JS |
| --- | --- | --- |
| `/staff/[outletId]/server` | `13.3 kB` | **`119 kB`** |
| `/staff/[outletId]/staff` | `5.42 kB` | **`126 kB`** |
| `/staff/[outletId]/floor` | `15.6 kB` | `140 kB` |
| `/staff/[outletId]/editor` | `23.8 kB` | `144 kB` |
| `/staff/[outletId]/reservations` | `7.04 kB` | `131 kB` |
| `/staff/[outletId]/waitlist` | `6.25 kB` | `130 kB` |
| `/staff/[outletId]/owner` | `6.46 kB` | `127 kB` |
| Shared JS (all routes) | — | `103 kB` |

The mobile server workspace stays lightweight at **`13.3 kB`** route JS (**`119 kB`** total first load) — 21 kB smaller than the host floor view and 25 kB smaller than the editor — ensuring fast initial loads over unstable restaurant Wi-Fi or cellular data.

## 3. Database & Concurrency Characteristics

- **Task deduplication:** Partial unique index `uq_service_tasks_active_dedup` on `(outlet_id, dedup_key)` WHERE `status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')` guarantees O(log n) duplicate suppression without extra round-trips.
- **Locking:** All stage updates, task mutations, and roster transfers execute through `execute_capacity_command` (`SELECT ... FROM outlet_state FOR UPDATE` + `Idempotency-Key` + `If-Match` version guard + post-commit SSE revision notification).
- **Workload attribution:** `get_staff_coordination_snapshot` uses one pass over active `claims`, `table_sessions`, and `bookings` keyed by real `physical_tables` section references; visits shared across combined tables are deduplicated by `visit_id`.
- **No service-worker overhead or PII leaks:** PWA manifest enables installability with zero offline background cache storing guest records.
