# TablePilot AI — Coding & Security Guardrails

Apply these rules to every file you create or edit in `apps/api/` (Python/FastAPI/SQLAlchemy) and `apps/web/` (Next.js/TypeScript).

## 1. Readability & Structure
- **Clear naming & style:** Use descriptive names that reflect domain intent. Follow PEP 8 (`ruff` + `mypy`) for Python and ESLint/TypeScript strict mode for Next.js.
- **Small, single-responsibility units:** Keep functions, React components, and diffs focused and reviewable. Do not bury security or transaction logic inside massive functions.
- **Earned abstractions only:** Avoid premature wrappers or over-engineering. Introduce shared helpers only for real duplication or clear testability/adapter boundaries.
- **Comment the "why," not the "what":** Let clean code show mechanics. Use comments/docstrings only to explain invariants, trade-offs, lock ordering, or security constraints.

## 2. Correctness & Input Safety
- **Externalize all config:** Never hardcode secrets, URLs, ports, or environment-specific paths. Read from validated config/environment variables only.
- **Fail loudly & validate on the server:** Validate every API input with Pydantic (backend) and Zod/TypeScript types (frontend). Use guard clauses; never swallow exceptions or rely on hidden global state.
- **Parameterized queries only:** Never concatenate user input into raw SQL strings. Use SQLAlchemy ORM/bound parameters exclusively.
- **XSS prevention:** Never use `dangerouslySetInnerHTML` or unescaped HTML rendering.

## 3. Secrets & Access Control
- **Strict secret boundary:** Never expose API keys (`GEMINI_API_KEY`, `WHATSAPP_ACCESS_TOKEN`, webhook secrets, `SESSION_SECRET`, DB URLs) in `apps/web/`, `NEXT_PUBLIC_*` env vars, client bundles, logs, or error responses.
- **Server-side auth & IDOR protection:** Never rely on hiding UI buttons. Enforce authentication, role checks, and `(outlet_id, resource_id)` ownership on every backend route, SSE stream, and export.
- **Database isolation:** Maintain PostgreSQL Row-Level Security (RLS) and composite `(outlet_id, id)` foreign keys on every new table.
- **Vetted dependencies only:** Never invent or guess package names. Only add well-maintained, verified PyPI/npm packages and pin them in lockfiles.

## 4. Infrastructure & Workflow
- **Tight CORS & rate limits:** Never use wildcard CORS (`*`) in non-local environments. Enforce rate limits and per-outlet usage caps on auth routes, public booking/queue endpoints, and any LLM/WhatsApp/webhook endpoint.
- **Small, verifiable changes:** Before finishing any task, explain any security-sensitive changes (auth, RLS, webhooks, `tx.py`, or external adapters) and run `make check`. Treat all generated code as untrusted until tests pass.
