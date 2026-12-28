# TablePilot AI — Project Context

> **Authoritative Takeover Baseline** · Audited 2026-12-27 against actual code in `/Users/siddharthgupta/Downloads/Documents/Tablepilot-restaurant-guards`.

## Repository Snapshot

| Field | Value |
| --- | --- |
| **Worktree** | `/Users/siddharthgupta/Downloads/Documents/Tablepilot-restaurant-guards` |
| **Branch** | `feature/r7-restaurant-intelligence` |
| **HEAD SHA** | `44b0c2061bd92b4ea4128c4d89b199b78149e61f` |
| **R6.1 Checkpoint** | `9dca798a1226270ee4f77caf494fd880f050ca51` |
| **Migration Head** | `009_r7_restaurant_intelligence` (verified live via `alembic current`) |
| **Pre-existing Untracked** | `qa/restaurant-shift-guards/` (left untouched) |
| **Current Verdict** | **`R7_PARTIAL`** |

## Product Summary

TablePilot AI is a multi-tenant restaurant floor, reservation, waitlist, and staffing operations platform designed for busy Indian dining rooms (synthetic Bengaluru pilot: `BLR-01`, `BLR-02`, `BLR-03` 40-table / 150-seat fixture). It replaces fragmented phone/QR/aggregator booking handling with **one PostgreSQL-backed transactional protocol** (`execute_capacity_command` in `apps/api/app/services/tx.py`) shared across all channels.

## Core Non-Negotiable Invariants

1. **Zero double allocations:** PostgreSQL GiST exclusion constraint on `claims (outlet_id WITH =, table_id WITH =, window_utc WITH &&) WHERE (active)` + partial unique index `one_live_session_per_table ON table_sessions (outlet_id, table_id) WHERE reset_at IS NULL`.
2. **One capacity writer:** Every booking, hold, offer, seating, move, closure, floor publish, and aggregator ingestion runs inside `execute_capacity_command()` with `SELECT ... FROM outlet_state ... FOR UPDATE OF s`, idempotency fingerprint check, savepoint rollback, and sweep persistence.
3. **Tenant isolation (RLS):** Every outlet-owned table enables `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` using `app.current_outlet_id` under the non-superuser role `tablepilot_runtime` (`NOBYPASSRLS`). Composite `(outlet_id, id)` foreign keys block cross-outlet joins.
4. **Verified features override preferences:** Mandatory accessibility features (`step_free`, `high_chair`, `accessible_restroom`) are never relaxed; unknown requirements escalate to staff review (`evaluate_candidates` in `apps/api/app/domain/planner.py`).
5. **Single current decision vs. historical quote:** R7 computes current wait/seating status via `operational_decisions.py` + `decision_service.py` while preserving `queue_entries.quoted_wait_*_minutes`.
6. **Payment never releases a table:** Only explicit `mark_departed` enters `CLEANING`, and only `reset_table` closes the session (`422 DEPARTURE_REQUIRED` / `409 TABLE_STILL_OCCUPIED`).

## Independent Verification Summary (Executed 2026-12-27)

| Check | Result | Notes |
| --- | --- | --- |
| `apps/api/.venv/bin/ruff check .` | PASS | 0 errors |
| `apps/api/.venv/bin/mypy app` | PASS | 62 source files, 0 issues |
| `apps/web npm run lint -- --max-warnings=0` | PASS | 0 errors, 0 warnings |
| `apps/web npm run typecheck` | PASS | `tsc --noEmit`, 0 errors |
| `apps/api/.venv/bin/pytest -q ../../tests` | PASS | **103 passed in 107.50s** against PostgreSQL 16.16 |
| `apps/api/.venv/bin/alembic current` | PASS | `009_r7_restaurant_intelligence (head)` |

*(Playwright E2E, `next build`, 15-min load test, multi-instance SSE, and workflow audit were NOT re-run in this read-only audit; their recorded results live in `qa/r7/TEST_RESULTS.csv` and `qa/r7/BENCHMARKS/`.)*

## Reproduction Commands

```bash
# Start local PostgreSQL 16 (port 5433 in local .env)
make up

# Verify migration head & static checks
cd apps/api && .venv/bin/alembic current && .venv/bin/ruff check . && .venv/bin/mypy app

# Full backend test suite (requires reachable tablepilot_test DB)
cd apps/api && .venv/bin/pytest -q ../../tests

# Frontend lint & typecheck
cd apps/web && npm run lint -- --max-warnings=0 && npm run typecheck
```

## Key Open Risks

- **Security / Correctness (new in audit):** Password lockout update rolls back on 401 (`staff_auth_service.py:98-112`); combination reset leaks active `VISIT` claims (`r4_actions.py:524` vs `actions_service.py:1561`); onboarding UI Step 2 gets 401 because `/onboarding/start` sets no session cookie (`onboarding/page.tsx`, `staff_admin.py`).
- **Performance:** 15-min load run missed pilot p95 targets (`read 665.16ms > 500ms`, `write 1195.5ms > 1000ms`) due to unpooled `asyncpg.connect()` on every write in `sse.py`, duplicate snapshot loads in `get_floor_snapshot`, and synchronous `recompute_outlet_wait_estimates` under the outlet lock.
- **Pilot Blockers:** Live IdP, physical device testing, live WhatsApp/aggregator sandboxes, forecast MAE/WAPE (cold start `observations=1`), and scheduled `worker/retention.py` execution.

## Navigation

See [REPOSITORY_MAP.md](REPOSITORY_MAP.md), [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md), [DATABASE_MAP.md](DATABASE_MAP.md), [KNOWN_ISSUES.md](KNOWN_ISSUES.md), and [NEXT_SESSION_HANDOFF.md](NEXT_SESSION_HANDOFF.md).
