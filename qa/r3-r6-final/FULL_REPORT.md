# TablePilot AI — Independent Integration Audit (R1–R6)

- **Audit branch:** `integration/r1-r6-final`
- **Base commit before this audit:** `03fe9f4` (`feat: implement mobile server workspace and live staff coordination`)
- **Audit date:** 2026-12-27
- **Repository:** `Codingbysid/Tablepilot`
- **Production merge to `main`:** not performed
- **Staging deploy:** requested after this audit; see the conversation result for live URLs and revision IDs

## 1. Branch reconciliation

Linear history inspected with `git log --oneline --decorate` and `git branch -vv`:

| Branch | Tip | Role |
| --- | --- | --- |
| `main` | `1a6c29b` | R1/R2 P0 restaurant fixes |
| `feature/r3-restaurant-workspace` | `4059516` | R3 workspace + BLR-03 40-table fixture |
| `feature/r4-restaurant-operations` | `c87162e` | R4 walk-ins, waitlist, reservations |
| `feature/r5-floor-plan-builder` | `2d3c762` | R5 floor-plan builder + `007` |
| `feature/r6-server-workspace` | `03fe9f4` | R6 server workspace + `008` |
| `integration/r1-r6-audit` | `bccda5b` | Earlier R1–R5 audit; incorrectly reported that no R6 branch existed |
| `integration/r1-r6-final` | created from `03fe9f4` | This independent R1–R6 integration |

The R6 work is a descendant of R5. No merge conflicts were present. No feature-branch commits were discarded. The dedicated integration branch was created from the latest verified R6 tip and then received the defect fixes listed in `BUG_REPORT.md`.

The previous `qa/r3-r6-final` reports described an R1–R5 pass and are superseded by this document.

## 2. Executive results

| Area | Result | Evidence |
| --- | --- | --- |
| API `ruff check .` | PASS | 0 errors |
| API `mypy app` | PASS | 53 source files |
| Backend pytest | **55 / 55 PASS** | 69.89s against PostgreSQL 16 `tablepilot_test` |
| BLR-03 18:00–23:00 dinner simulation | **PASS** | `rev=56`, `events=56`, 0 overlaps, 0 duplicate live sessions, 0 stale claims, 0 RLS leaks |
| Frontend lint / typecheck / `next build` | PASS | ESLint 0 warnings, `tsc` 0 errors, Next.js 15.5.31 |
| Playwright Chromium | **11 / 11 PASS** | 1.3m, including R6 and the 12-screenshot audit spec |
| Migrations `001`–`008` | PASS | Fresh DB upgrade reached `008_r6_server_workspace`; GiST exclusion present |
| Seed idempotency | PASS | `seed_demo` twice after fixture reset |
| Isolated dump/restore | PASS | 164,471 byte dump, 0 overlapping claims, GiST intact |
| A11 load | PASS | 300 reads / 75 writes / 0 errors |
| Worker `--once` | PASS | 3 outlets recomputed |

## 3. Defects fixed on this branch

See `BUG_REPORT.md`. Confirmed critical/high items fixed in this pass:

1. Cleaner role ranked equal to server, allowing meal-stage and non-cleaning actions.
2. BLR-01/BLR-02 missing cleaner demo accounts.
3. Default BLR-03 server login was non-deterministic.
4. Floor-plan autosave raced manual save into `409 DRAFT_CONFLICT`.
5. Demo reset left DRAFT floors, so later builder clicks hit moved/overlapping tables.
6. Guest waitlist status could stay stale after a ready offer when SSE refresh was missed and polling was 10s.
7. Host visits to manager-only editor/staff/owner routes displayed manager/owner chrome and, on staff, leftover action controls.
8. Homepage omitted BLR-03 guest and staff entry points.

## 4. Independently executed vs simulated vs unverified

### Independently executed

- Alembic upgrade `001` → `008` on a fresh local database, plus `alembic current` on `tablepilot` and `tablepilot_test`.
- `seed_demo` twice; `demo-reset` for BLR-01/02/03.
- Full pytest suite, including auth, concurrency, tenant isolation, R6 permissions, and the dinner simulation.
- `ruff`, `mypy`, ESLint, TypeScript, production `next build`.
- Full Playwright Chromium suite against local Next `/api/v1` proxy and Uvicorn.
- Isolated `pg_dump` / `pg_restore` into `tablepilot_recovery_test`.
- Local load benchmark against `127.0.0.1:8000`.
- Browser walkthrough of login, BLR-03 host floor, search, reservations filters, waitlist join/leave, Ask TablePilot, and host visits to manager-only routes.
- Visual inspection of the 12 required screenshots.

### Simulated

- BLR-03 dinner shift using `outlet_state.demo_clock_utc` (18:00–23:00 IST on 2027-01-09).
- WhatsApp and aggregator adapters in `fake` mode.
- Connection-recovery screenshot via Playwright 503 interception of `/floor`.
- Ask TablePilot used the configured Gemini key in this local environment; the reply was live model output over redacted floor tools, not a hardcoded fixture. The suggested question “Which customers have waited the longest?” cannot be answered with names because the staff tools redact guest identity.

### Unverified

- Live Meta WhatsApp delivery and production webhook signatures.
- Live Swiggy / Zomato / District partner credentials.
- Physical iPad/Android devices, Safari/WebKit, VoiceOver/NVDA.
- Multi-replica Cloud Run SSE fan-out.
- Captain role: schema and rank exist, but no captain membership is seeded and login has no captain option.
- Combination seating during the dinner simulation: `combo_seated=0` because no approved combination was fully open at 19:30.
- Cleaning-task completion counter in the simulation stayed `0`; the integrity assertion still confirmed no open cleaning tasks remained on reset tables.

## 5. Required screenshots

Captured by `apps/web/e2e/r1_r6_final_audit.spec.ts` into `qa/r3-r6-final/SCREENSHOTS/`:

1. `01-restaurant-login.png`
2. `02-host-dashboard.png`
3. `03-live-40-table-floor.png`
4. `04-walkin-creation.png`
5. `05-reservation-management.png`
6. `06-waitlist.png`
7. `07-reservation-timeline.png`
8. `08-floor-plan-editor.png`
9. `09-server-mobile-workspace.png`
10. `10-manager-staffing-dashboard.png`
11. `11-alert-management.png`
12. `12-connection-recovery.png`
