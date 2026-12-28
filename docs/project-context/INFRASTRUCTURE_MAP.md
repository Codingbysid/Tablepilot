# TablePilot AI — Infrastructure Map

## Local Development (`docker-compose.yml`, `Makefile`, `infra/`)
- **Database:** `postgres:16-alpine` (`container_name: tablepilot-postgres`), `max_connections=200`, host port parameterized via `${POSTGRES_PORT:-5432}:5432` (overridden to `5433` in local `.env` to avoid Homebrew Postgres 17 on `5432`).
- **Bootstrap (`infra/init-db.sql`):** Installs `btree_gist`, creates `tablepilot_runtime` (`LOGIN NOSUPERUSER NOBYPASSRLS`), grants schema privileges, and creates `tablepilot_test`.
- **Recovery Drill (`infra/test_recovery.sh`):** Takes `pg_dump -Fc`, restores to isolated `tablepilot_recovery_test`, verifies zero overlapping active claims and intact GiST exclusion constraint.
- **API & Worker Containers (`apps/api/Dockerfile`):** `python:3.12-slim`, non-root `appuser` (UID 10001), `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'`. Single uvicorn worker per container.
- **Frontend (`apps/web/`):** Next.js `15.5.31` deployed to Vercel (production alias `https://tablepilot-web.vercel.app` documented in `README.md`; `.vercel/project.json` present).

## Documented Staging Topology (Per `README.md` — Not Independently Re-probed)
- **Web:** Vercel Production (`NEXT_PUBLIC_API_URL=/api/v1`, server-only `API_PROXY_TARGET`).
- **API:** Cloud Run (`asia-south1`, 1 vCPU / 1 GiB assumed in `INFRASTRUCTURE_COST_MODEL.md`).
- **Worker:** Cloud Run worker pool `tablepilot-worker` (`asia-south1`).
- **Database:** Managed PostgreSQL (Supabase, Mumbai) — hence migration `006_runtime_role_set_grant.py`.
- **CI/CD:** GitHub Actions workflow deferred pending `workflow` OAuth scope (no `.github/workflows/` in repo).

## Required Environment Keys (Redacted — `.env.example`)
- Core: `APP_ENV`, `DATABASE_URL`, `TEST_DATABASE_URL`, `PUBLIC_APP_URL`, `NEXT_PUBLIC_API_URL`, `API_PROXY_TARGET`, `SESSION_SECRET`, `PROVIDER_MODE`, `LOG_LEVEL`, `DEMO_CLOCK_ENABLED`.
- Optional AI: `GEMINI_API_KEY`, `GEMINI_MODEL` (`gemini-helium`).
- WhatsApp: `WHATSAPP_MODE` (`fake`), `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`.
- Aggregators: `AGGREGATOR_WEBHOOK_SECRET_SWIGGY`, `AGGREGATOR_WEBHOOK_SECRET_ZOMATO`, `AGGREGATOR_WEBHOOK_SECRET_DISTRICT`.
- Rate Limits (code defaults in `core/config.py`): `RATE_LIMIT_ENABLED`, `RATE_LIMIT_PUBLIC_PER_MINUTE=120`, `RATE_LIMIT_AUTH_PER_MINUTE=60`, `RATE_LIMIT_ASSISTANT_PER_MINUTE=30`, `RATE_LIMIT_WEBHOOK_PER_MINUTE=180`.

## Operational & Scale Gaps
- **No Redis:** Rate limiter (`core/rate_limit.py`) is in-memory per instance; SSE fan-out uses unpooled `asyncpg.connect()` + `pg_notify` per write.
- **No retention scheduler:** `worker/retention.py` is dead code unless invoked externally.
- **No observability stack:** Basic `logging.basicConfig()` stdout logs only; no OpenTelemetry, Prometheus metrics, or structured JSON log shipping.
- **No staging/prod migration proof for `009`:** Only local demo DB confirmed at `009_r7_restaurant_intelligence`.
- **Scale projections unverified:** `qa/r7/INFRASTRUCTURE_COST_MODEL.md` explicitly notes 100/500/1,000-outlet numbers are extrapolations, and local 3-outlet 15-min p95 already misses targets.
