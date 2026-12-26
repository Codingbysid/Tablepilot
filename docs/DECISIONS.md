# TablePilot AI — Architecture & Engineering Decisions

Dated log of assumptions, environment adaptations, trade-offs, and unresolved pilot questions.

## 2026-12-26 · Local Docker Postgres Port Override (`5433`)
- **Context**: Host machine already runs Homebrew `postgresql@17` (PID 829) listening on `localhost:5432`.
- **Decision**: Keep `.env.example` defaulted to port `5432` to match the repository specification, parameterize `docker-compose.yml` with `"${POSTGRES_PORT:-5432}:5432"`, and set `POSTGRES_PORT=5433` in local gitignored `.env`.
- **Impact**: Avoids disturbing the user's host Postgres installation while running real PostgreSQL 16 + `btree_gist` in Docker.
- **Affected IDs**: Local dev infrastructure.

## 2026-12-26 · Docker Compose CLI Fallback in `Makefile`
- **Context**: `docker-compose` standalone binary is installed at `/opt/homebrew/bin/docker-compose`, while `docker compose` plugin is not registered.
- **Decision**: Detect `docker compose` vs `docker-compose` automatically via `COMPOSE` variable in `Makefile`.
- **Affected IDs**: Local dev infrastructure.

## 2026-12-26 · Non-Superuser Runtime Role & Forced Tenant RLS
- **Context**: `ARCHITECTURE.md` requires tenant-scoped policies with a restricted runtime role and transaction-local context, tested with pooled connections alternating tenants.
- **Decision**: Provision `tablepilot_runtime` (`LOGIN NOSUPERUSER NOBYPASSRLS`) in `infra/init-db.sql` and idempotently in migration `001_m1_core.py`. Every tenant transaction runs `SET LOCAL ROLE tablepilot_runtime` and `set_config('app.current_outlet_id', :oid, true)` inside the transaction. Migrations enforce `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` on all outlet-scoped tables.
- **Affected IDs**: A09, all P0 requirements.

## 2026-12-26 · Single-Statement DDL in Alembic Migrations for `asyncpg`
- **Context**: `asyncpg` rejects multi-statement prepared queries (`cannot insert multiple commands into a prepared statement`).
- **Decision**: Execute each DDL statement individually via `_exec_many()` in Alembic migrations.
- **Affected IDs**: Database migrations.

## 2026-12-26 · `max_connections=200` on Local PostgreSQL Container
- **Context**: A01 races 50 concurrent DB connections simultaneously alongside test harnesses and pooled sessions.
- **Decision**: Set `command: ["postgres", "-c", "max_connections=200"]` in `docker-compose.yml`.
- **Affected IDs**: A01, A11.

## 2026-12-26 · Open Pilot Decisions (Carried from `PRD.md`)
- Confirm each outlet's booking sources and sync access.
- Confirm dining times by party size and actual reset practices.
- Confirm section workload limits, languages, support contact, bill definitions, and willingness to pay.
- No live messaging, POS, or voice integrations are enabled in P0 (`PROVIDER_MODE=fake`).
