# TablePilot AI — Repository Map

Inventory generated from `/Users/siddharthgupta/Downloads/Documents/Tablepilot-restaurant-guards` on 2026-12-27 (excluding `node_modules`, `.next`, `.venv`, `__pycache__`, `.git`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `dist`, `build`, `playwright-report`, `test-results`, `.deploy-secrets`, `.DS_Store`, `.env`, `.env.deploy`).

## Summary Counts

- **Total first-party files:** **330** *(inventory script also saw `.git` worktree pointer file = 331 raw entries; excluded here)*
- **Non-binary text/code files:** **260**
- **Binary files (QA screenshots):** **70**

| Category | Files | Lines | Key Paths |
| --- | ---: | ---: | --- |
| Backend (non-migration `apps/api/`) | 56 | ~18,461 | `app/main.py`, `app/core/`, `app/adapters/`, `app/api/v1/`, `app/services/`, `app/scripts/` |
| Migrations (`apps/api/migrations/`) | 11 | ~1,707 | `env.py`, `script.py.mako`, `versions/001`–`009` |
| Domain (`apps/api/app/domain/`) | 8 | 2,075 | `planner.py`, `wait_estimator.py`, `operational_decisions.py`, `forecast_engine.py`, `forecasting.py`, `evaluation.py`, `reporting.py` |
| Worker (`apps/api/app/worker/`) | 4 | 485 | `__main__.py`, `runner.py`, `retention.py` |
| Frontend (`apps/web/`, excl. `e2e/`) | 75 | 23,279 | `src/app/`, `src/components/`, `src/lib/` *(includes 6,454L `package-lock.json`)* |
| Tests (`tests/`) | 25 | 6,227 | `test_m1`–`m5`, `test_r1_r6_integration_audit.py`, `test_r3`–`r7`, `tests/load/`, `tests/benchmarks/` |
| Tests E2E (`apps/web/e2e/`) | 12 | 1,181 | `reference_demo.spec.ts`, `r3`–`r7`, `r1_r6_final_audit.spec.ts`, `restaurant_guard.spec.ts` |
| Infra | 6 | 194 | `docker-compose.yml`, `Makefile`, `infra/init-db.sql`, `infra/test_recovery.sh`, `.env.example`, `.gitignore` |
| Docs | 13 | 1,041 | `README.md`, `PRD.md`, `ARCHITECTURE.md`, `CODING_AND_SECURITY_RULES.md`, `TablePilot-Restaurant-Audit.md`, `docs/*` |
| QA Evidence (`qa/` reports & CSVs) | 111 | 1,350 | `qa/2026-12-26/`, `qa/r3/`, `qa/r3-r6-final/`, `qa/r4/`, `qa/r5/`, `qa/r6/`, `qa/r7/` *(includes 70 PNGs)* |
| Benchmarks / Simulations (`qa/r7/`) | 9 | 2,190 | `BENCHMARKS/*.json` (7), `SIMULATIONS/r7_workflow_audit.py`, `SIMULATIONS/workflow_audit.json` |

*(Raw script bucket notes: `apps/api/migrations/` was initially counted under `Backend` (67 files, 20,168L); split out above for clarity. Binary screenshot distribution: `qa/r3/SCREENSHOTS` 7, `qa/r3-r6-final/SCREENSHOTS` 12, `qa/r4/SCREENSHOTS` 3, `qa/r5/SCREENSHOTS` 4, `qa/r6/SCREENSHOTS` 6, `qa/r7/SCREENSHOTS` 34, `qa/restaurant-shift-guards/SCREENSHOTS` 4.)*

## Module Ownership Map

### Backend (`apps/api/`)
- **`app/core/`:** `config.py` (env settings), `clock.py` (injectable + demo clock guard), `errors.py` (`AppError`), `passwords.py` (PBKDF2-SHA256 200k), `rate_limit.py` (in-memory sliding window), `security.py` (HMAC session cookies, tokens, payload fingerprints, `ROLE_RANK`).
- **`app/adapters/`:** `db.py` (SQLAlchemy asyncpg engine + `set_tenant_context` / `set_system_bypass`), `sse.py` (in-process broker + Postgres `LISTEN/NOTIFY`), `providers.py` (fake messaging), `channels.py` (normalized aggregator/WhatsApp Pydantic schemas), `whatsapp.py` (Meta signature check, fake/live sender, consent & usage cap), `gemini_assistant.py` (read-only Google GenAI `Interactions API` wrapper).
- **`app/domain/`:** Pure, DB-free algorithms (`planner.py`, `wait_estimator.py`, `operational_decisions.py`, `forecast_engine.py`, `forecasting.py`, `evaluation.py`, `reporting.py`).
- **`app/services/`:**
  - `tx.py`: Single capacity writer (`execute_capacity_command`), `load_outlet_snapshot`, `sweep_due_holds_and_offers`, `record_event`, `enqueue_outbox`.
  - `booking_service.py`: Availability, guest hold/confirm/edit/cancel, `verify_staff_membership`, `resolve_guest_grant`.
  - `operations_service.py`: QR queue join/status/action, `get_floor_snapshot`, `get_recommendations`.
  - `actions_service.py`: Dispatcher (`execute_team_action`) + 25 handlers covering bookings, check-in, no-show, offers, seating, meal stage, notes ack, departure, reset, move, queue skip/requeue/close, emergency closure, exception.
  - `r4_actions.py` & `r4_queries.py`: Walk-in preview, reservations + 15-min timeline, `staff_join_queue`, `queue_update`, `queue_acknowledge`, `queue_escalate`, `seat_combination`, `modify_staff_booking`, `cancel_staff_booking`, `reopen_closure`.
  - `floor_editor_service.py`: Draft CRUD, optimistic locking (`draft_revision`), publish preview stranding checks, version restore, publish.
  - `r6_coordination.py`: `service_tasks` CRUD/actions + claim-based live staff coordination & transfers.
  - `decision_service.py` & `queue_fairness.py`: R7 shared decision overlay, eligible skip accounting, manager priority override audit.
  - `intelligence_service.py`: Shift report (O01), CSV/manual bill import (O02), demand baseline & heatmap (O03), staffing recommendations (O04).
  - `staff_auth_service.py`, `onboarding_service.py`, `integrity_service.py`: Password auth, invitations, deactivation, 6-step onboarding gate, read-only integrity report + dry-run repair preview.
  - `aggregator_service.py` & `whatsapp_agent.py`: Swiggy/Zomato/District webhooks & reconciliation; WhatsApp conversational bot & opt-out.
- **`app/api/v1/`:** 11 FastAPI routers mounted under `/v1` in `app/main.py` (`auth`, `bookings`, `queue`, `operations`, `events`, `demo`, `intelligence`, `assistant`, `whatsapp`, `aggregators`, `staff_admin`) + `schemas.py`.
- **`app/worker/`:** `__main__.py` (`--once` / loop), `runner.py` (sweep + wait recompute + outbox), `retention.py` (unscheduled purge logic).
- **`app/scripts/`:** `seed_demo.py` (`BLR-01`, `BLR-02`), `seed_blr03.py` (`BLR-03` 40-table fixture).

### Frontend (`apps/web/src/`)
- **API Proxy:** `app/api/v1/[...path]/route.ts` (same-origin Next.js proxy forwarding `Set-Cookie` and unbuffered SSE).
- **Guest Routes:** `/` (`app/page.tsx`), `/book/[slug]`, `/manage/[token]`, `/queue/[slug]`, `/queue/status/[token]`.
- **Staff Routes:** `/staff/login`, `/staff/onboarding`, `/staff/[outletId]/floor`, `/reservations`, `/waitlist`, `/server`, `/editor`, `/staff`, `/owner`, `/integrations`.
- **Components:** `components/ui/` (10 primitives), `components/workspace/` (17 shell/host components), `components/floor-builder/` (5 editor modules), `components/server/` (4 server PWA cards/panels), plus `AssistantPanel.tsx`, `WhatsAppDrawer.tsx`, `AggregatorReconciliationPanel.tsx`.
- **Libs:** `lib/api.ts`, `lib/workspaceTypes.ts`, `lib/i18n.ts` (`en`/`hi`/`kn`), `lib/featureFlags.ts`.
