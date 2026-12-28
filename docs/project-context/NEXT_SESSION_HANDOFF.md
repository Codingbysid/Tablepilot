# TablePilot AI — Next Session Handoff

Quick-start context for the next engineering session. Read this plus [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) and [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Current State
- **Worktree:** `/Users/siddharthgupta/Downloads/Documents/Tablepilot-restaurant-guards`
- **Branch:** `feature/r7-restaurant-intelligence` @ `44b0c2061bd92b4ea4128c4d89b199b78149e61f`
- **Migration head:** `009_r7_restaurant_intelligence`
- **Status:** **`R7_PARTIAL`** (103/103 pytest PASS, static checks clean, 15m load p95 missed, 3 newly discovered High correctness/security bugs).
- **Note:** `/Users/siddharthgupta/Downloads/Documents/Tablepilot` holds `integration/r1-r6-final` (`ed4865e`) — leave it untouched.

## First Priorities (Next Sprint)
1. Fix **AUD-H01** (password lockout rollback in `staff_auth_service.py` / `auth.py`), **AUD-H02** (combination reset `VISIT` claim leak in `r4_actions.py` / `actions_service.py`), and **AUD-H03** (onboarding Step 2 `401` cookie + rate limit in `staff_admin.py`).
2. Fix **R7-O01** (15-min load p95): remove unpooled `asyncpg.connect()` per write in `adapters/sse.py`, remove double snapshot load in `operations_service.py:1173`, batch `combination_members` & `set_tenant_context`, decouple wait recompute from the `outlet_state` lock, and cache `get_settings()`.
3. Fix `pilot_acceptance.py` fixed-deadline scheduling and `multi_instance_sse.py` `"READY"` check; re-run 15-min load & real browser SSE latency tests.
4. Fix **AUD-H04** (mobile manager nav), **AUD-H05** (`high_chair` as required feature), **AUD-M03** (schedule `worker/retention.py`), and **AUD-M06** (captain `/publish` URL test).

## Guardrails Reminder
- Preserve `claims` GiST exclusion constraint, `FORCE ROW LEVEL SECURITY` on all tenant tables, and single-writer `execute_capacity_command()`.
- Never weaken tests to match bugs; never mark simulated integrations `CONNECTED`.
- Update `docs/project-context/` (`CODE_REVIEW_PROGRESS.md`, `KNOWN_ISSUES.md`, `TEST_COVERAGE_MATRIX.md`, `PERFORMANCE_BASELINE.md`) after code changes.
