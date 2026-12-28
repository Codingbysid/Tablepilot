# TablePilot AI — Auth & Permissions

## Identity Mechanisms
1. **Staff Password Auth (`POST /v1/auth/login`):** PBKDF2-SHA256 (`200,000` iterations, 16-byte random salt, `hmac.compare_digest`) in `apps/api/app/core/passwords.py`. Backed by `staff_credentials`.
   - **HIGH Defect:** `staff_auth_service.py:98-112` updates `failed_attempts`/`locked_until` inside `async with db.begin():` (`auth.py:194-200`) and then raises `AppError(401)`, rolling back the transaction. **Account lockout never persists.**
2. **Demo Role Selector (`POST /v1/auth/demo-login`):** Passwordless sign-in strictly returning `404` when `APP_ENV=production` or `DEMO_CLOCK_ENABLED=false`.
3. **Signed Session Cookies (`core/security.py`):** HMAC-SHA256 over base64url JSON payload + `exp` (24h staff, 7d guest). Cookies: `tp_staff_session` and `tp_guest_session` (`HttpOnly`, `SameSite=Lax`, `Secure` when `APP_ENV not in {'local', 'test'}`). Also accepts `Authorization: Bearer staff.<tok>` / `guest.<tok>`.
4. **Guest Grants (`guest_grants`):** High-entropy `secrets.token_urlsafe(32)`, stored as SHA-256 `token_digest`, scoped to one `(resource_type, resource_id)` (`BOOKING` or `QUEUE_ENTRY`). Raw tokens never cached in `commands`.

## Role Hierarchy & Permission Matrix

Defined in `core/security.py:ROLE_RANK` and `services/staff_auth_service.py:PERMISSION_MATRIX`.

| Role | Rank | Permissions | Key Restrictions |
| --- | ---: | --- | --- |
| `guest` | 0 | Single booking/queue grant | No directory, floor, or other parties' data. |
| `cleaner` | 1 | `floor.read`, `cleaning.complete` | Strictly restricted to `reset_table` action & cleaning/assigned tasks (`actions_service.py:2131`). |
| `server` | 2 | `floor.read.section`, `service.update` | Section-scoped floor & tasks; no bookings directory, revenue, or manager controls. |
| `captain` | 3 | `floor.read`, `queue.manage`, `reservations.manage`, `service.update` | Same numeric rank as `host` (3). Cannot publish floors or manage staff/analytics. |
| `host` | 3 | `floor.read`, `queue.manage`, `reservations.manage` | Cannot create/reopen closures, manage staff, publish floors, or override priority. |
| `manager` | 4 | `floor.read`, `queue.manage`, `reservations.manage`, `staff.manage`, `layout.publish`, `analytics.read`, `integrations.read` | Cannot assign `owner` role (`403`). |
| `owner` | 5 | Manager rights + `integrations.manage`, `onboarding.manage` | Full outlet authority. |

## Security Controls & Verified Gaps

| Control | Status | Details |
| --- | --- | --- |
| **PostgreSQL RLS** | **PASS** | `FORCE ROW LEVEL SECURITY` on all 36 tenant tables; `tablepilot_runtime` is `NOBYPASSRLS`. |
| **CORS & Security Headers** | **PASS** | Strict origin allowlist (`PUBLIC_APP_URL` only in prod); `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `X-Correlation-ID`. |
| **Webhook Signatures** | **PASS** | HMAC-SHA256 verification on aggregators & live WhatsApp; malformed JSON or missing `outlet_slug` returns `422`. |
| **Rate Limiting** | **PARTIAL** | In-memory per-process sliding window (`core/rate_limit.py`) — resets on restart and does not coordinate across replicas. **Missing** on `POST /v1/onboarding/start` and `POST /v1/auth/invitations/accept`. |
| **Session Revocation (`session_version`)** | **PARTIAL** | Enforced in `verify_staff_membership()`, **NOT checked** in `GET /v1/auth/me` (`auth.py:276-297`) or inside running SSE loops (`events.py:26-57`). |
| **CSRF Origin Check** | **PARTIAL** | `main.py:77-94` validates `Origin`/`Referer` on cookie-auth writes, **but skips the check if both headers are absent**. |
| **Invitation Acceptance Race** | **GAP** | `staff_auth_service.py:194-240` queries `staff_invitations` without `FOR UPDATE`, allowing concurrent acceptance attempts before status flips to `ACCEPTED`. |
| **Onboarding Cookie Gap** | **HIGH GAP** | `POST /v1/onboarding/start` does not issue `tp_staff_session`, causing Step 2 in browser UI to return `401`. |
| **Secret Boundary** | **PASS** | No secrets in `apps/web/` or `NEXT_PUBLIC_*`; `.env` values not exposed. |
| **Live IdP / Recovery** | **BLOCKED** | No external identity provider or password-reset email flow configured. |
