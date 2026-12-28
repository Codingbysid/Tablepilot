# TablePilot AI — Session Bootstrap (`GEMINI.md`)

**Active Repo Baseline (audited 2026-12-27):**
- Branch: `feature/r7-restaurant-intelligence` @ `44b0c2061bd92b4ea4128c4d89b199b78149e61f`
- Migration Head: `009_r7_restaurant_intelligence` (PostgreSQL 16 + `btree_gist` + `FORCE ROW LEVEL SECURITY`)
- Verdict: **`R7_PARTIAL`** (`103/103` pytest PASS, lint/mypy/tsc PASS, 15-min load p95 MISSED)

## Read First
Start in `docs/project-context/`:
1. [PROJECT_CONTEXT.md](docs/project-context/PROJECT_CONTEXT.md) — invariants, commands, verified status
2. [NEXT_SESSION_HANDOFF.md](docs/project-context/NEXT_SESSION_HANDOFF.md) — immediate priorities
3. [KNOWN_ISSUES.md](docs/project-context/KNOWN_ISSUES.md) — audit findings (`AUD-H01..H05`, `R7-O01..O12`)
4. [SYSTEM_ARCHITECTURE.md](docs/project-context/SYSTEM_ARCHITECTURE.md) & [DATABASE_MAP.md](docs/project-context/DATABASE_MAP.md)
5. [BACKEND_MAP.md](docs/project-context/BACKEND_MAP.md), [API_CATALOG.md](docs/project-context/API_CATALOG.md), [FRONTEND_MAP.md](docs/project-context/FRONTEND_MAP.md)
6. [ALGORITHM_REFERENCE.md](docs/project-context/ALGORITHM_REFERENCE.md), [PERFORMANCE_BASELINE.md](docs/project-context/PERFORMANCE_BASELINE.md), [TEST_COVERAGE_MATRIX.md](docs/project-context/TEST_COVERAGE_MATRIX.md)

## Non-Negotiable Engineering Rules
- **Single capacity writer:** Route all inventory mutations through `apps/api/app/services/tx.py:execute_capacity_command()`.
- **Database safety:** Keep `claims` GiST exclusion constraint, composite `(outlet_id, id)` FKs, `FORCE RLS`, and non-superuser `tablepilot_runtime`.
- **Honesty:** Never claim a check passed without running it. Never mark simulated partners `CONNECTED`. Never expose `.env` secrets or commit them.
- **Keep knowledge base current:** Update `docs/project-context/` whenever schema, APIs, invariants, or benchmark baselines change.
- **Guardrails:** Follow [CODING_AND_SECURITY_RULES.md](CODING_AND_SECURITY_RULES.md).
