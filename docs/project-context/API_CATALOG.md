# TablePilot AI — API Catalog

All endpoints are mounted under `/v1` in `apps/api/app/main.py` (proxied from browser via same-origin `/api/v1`). Error envelope: `{"error": {"code", "message", "details", "correlation_id"}}`.

## Auth, Health & Staff Admin (`auth.py`, `staff_admin.py`)
| Method | Path | Auth / RL | Notes |
| --- | --- | --- | --- |
| `GET` | `/v1/health` | Public | DB `SELECT 1`, returns `app_env`, `provider_mode`, `demo_features_enabled`, `gemini_configured`. |
| `POST` | `/v1/auth/demo-login` | Public (RL auth 60/m) | Returns `404` when `is_production` or `!demo_features_enabled`. Sets `tp_staff_session`. |
| `POST` | `/v1/auth/login` | Public (RL auth 60/m) | Password login (`PBKDF2-SHA256`). *(Bug: lockout rolls back on 401.)* |
| `POST` | `/v1/auth/logout` | Public | Clears staff & guest cookies. |
| `GET` | `/v1/auth/demo-outlets` | Public | Disabled in prod. *(Lists leftover `NEW-*` onboarding outlets.)* |
| `GET` | `/v1/auth/me` | Staff cookie/bearer | Checks `memberships.active` *(missing `session_version` check)*. |
| `POST` | `/v1/guest/sessions/exchange` | Public (RL auth 60/m) | Exchanges raw token digest → `tp_guest_session` cookie (7d TTL). |
| `GET` | `/v1/staff/permission-matrix` | Public | Returns `PERMISSION_MATRIX`. |
| `GET` | `/v1/outlets/{outlet_id}/staff` | `manager+` | Lists memberships, invitations, permission matrix. |
| `POST` | `/v1/outlets/{outlet_id}/staff/invitations` | `manager+` | Creates 7-day invite; returns raw `invitation_token` once. |
| `POST` | `/v1/auth/invitations/accept` | Public *(no RL)* | Creates active membership + credential, marks invite accepted. |
| `POST` | `/v1/outlets/{outlet_id}/staff/deactivate` | `manager+` | Sets `active=false`, bumps `session_version`. |
| `POST` | `/v1/outlets/{outlet_id}/staff/role` | `manager+` (`owner` for owner) | Updates role/section, bumps `session_version`. |
| `POST` | `/v1/onboarding/start` | Public *(no RL, no cookie)* | Creates org, outlet, policy v1, owner membership/credential, `onboarding_progress`. |
| `GET`/`POST` | `/v1/outlets/{outlet_id}/onboarding`, `.../step`, `.../activate` | `manager+` | 6-step setup; activation requires steps 1–5 + ≥1 published table. |
| `GET` | `/v1/outlets/{outlet_id}/integrity-report` | `manager+` | Read-only check: overlaps, dup sessions, stranded offers, stale claims. |
| `GET` | `/v1/outlets/{outlet_id}/integrity-repair` | `manager+` | Dry-run preview only (`mutated: false`). |
| `GET` | `/v1/outlets/{outlet_id}/integrations/health` | `manager+` | WhatsApp/aggregators `SIMULATED`; Gemini `DEGRADED` when configured-unverified. |
| `POST` | `/v1/outlets/{outlet_id}/queue/priority-override` | `manager+` | Validates hard constraints, logs `queue_priority_overrides` *(not read by planner)*. |

## Guest Bookings & Queue (`bookings.py`, `queue.py`)
| Method | Path | Auth / RL | Headers / Notes |
| --- | --- | --- | --- |
| `GET` | `/v1/public/{slug}/availability` | Public (RL 120/m) | Query: `date`, `party_size`, `required_features[]`, `optional_preferences[]`. No table IDs leaked. |
| `POST` | `/v1/public/{slug}/holds` | Public (RL 120/m) | `Idempotency-Key` required. 3-min hold; sets `tp_guest_session`. |
| `POST` | `/v1/holds/{hold_id}/confirm` | Guest/Staff (RL 120/m) | `Idempotency-Key`. Returns `410 HOLD_EXPIRED` if due. |
| `GET` | `/v1/bookings/{booking_id}` | Guest grant / `host+` | Returns `ETag: "<version>"`. |
| `PATCH` | `/v1/bookings/{booking_id}` | Guest grant / `host+` | `Idempotency-Key` + `If-Match` (`428` if missing). Atomic replace. |
| `POST` | `/v1/bookings/{booking_id}/cancel` | Guest grant / `host+` | `Idempotency-Key`. Idempotent double cancel. |
| `POST` | `/v1/public/{slug}/queue` | Public (RL 120/m) | `Idempotency-Key`. Blocks `409 ONBOARDING_INCOMPLETE`. |
| `GET` | `/v1/queue/{queue_id}` | Guest grant / `host+` | Live decision overlay + historical quote. |
| `POST` | `/v1/queue/{queue_id}/actions` | Guest grant / `host+` | `Idempotency-Key`. `action`: `acknowledge` or `leave`. |

## Operations, Floor Editor, Tasks & Coordination (`operations.py`, `events.py`)
| Method | Path | Auth | Notes |
| --- | --- | --- | --- |
| `GET` | `/v1/outlets/{outlet_id}/floor` | `cleaner+` | `at_offset_minutes` 0..90. Servers section-scoped; no bookings/queue for servers/cleaners. |
| `GET` | `/v1/outlets/{outlet_id}/recommendations` | `host+` | Query: `party_size`, `required_features[]`, `queue_entry_id`, `booking_id`. |
| `GET` | `/v1/outlets/{outlet_id}/walkin-preview` | `host+` | Live Seat Now / Waitlist preview incl. combinations & queue priority. |
| `GET` | `/v1/outlets/{outlet_id}/reservations` | `host+` | List + 15-min timeline. |
| `POST` | `/v1/outlets/{outlet_id}/actions` | Role-gated (`cleaner`/`server`/`host`/`manager`) | `Idempotency-Key`, optional `If-Match` or payload `expected_version` (`409 RESERVATION_VERSION_CONFLICT` if stale). Staff bookings in an elapsed window return `422 ELAPSED_BOOKING_WINDOW`. 25 typed actions. |
| `GET`/`PUT` | `/v1/outlets/{outlet_id}/floor-draft` | `manager+` | `PUT` requires `Idempotency-Key`; optimistic `expected_draft_revision`. |
| `POST` | `/v1/outlets/{outlet_id}/floor-draft/preview` | `manager+` | Non-mutating diff + stranding checks. |
| `GET` | `/v1/outlets/{outlet_id}/floor-versions` | `manager+` | Lists `DRAFT`, `PUBLISHED`, `ARCHIVED`. |
| `POST` | `/v1/outlets/{outlet_id}/floor-versions/{vid}/restore` | `manager+` | Copies version to `DRAFT` (`Idempotency-Key`). |
| `POST` | `/v1/outlets/{outlet_id}/publish` | `manager+` | `Idempotency-Key`. *(Note: `/floor-draft/publish` does NOT exist!)* |
| `GET`/`POST` | `/v1/outlets/{outlet_id}/tasks` | `cleaner+` | Deduplicated `service_tasks`. |
| `POST` | `/v1/outlets/{outlet_id}/tasks/{tid}/actions` | `cleaner+` (`manager+` for reassign/cancel) | `accept`, `start`, `complete`, `cancel`, `reassign`, `escalate`. |
| `GET` | `/v1/outlets/{outlet_id}/staff-coordination` | `manager+` | Section load, roster, proposed moves, shortages, `unassigned_future_demand`. |
| `POST` | `/v1/outlets/{outlet_id}/staff-coordination/actions` | `manager+` | Live transfers update both `roster` and `memberships.section_scope`. |
| `GET` | `/v1/outlets/{outlet_id}/events` | `cleaner+` | SSE revision hints (`15s` keepalive). |
| `GET` | `/v1/guest/events` | Guest grant / staff | SSE generic `refresh` revision hints. |

## Intelligence, Channels, Assistant & Demo (`intelligence.py`, `aggregators.py`, `whatsapp.py`, `assistant.py`, `demo.py`)
| Method | Path | Auth / RL | Notes |
| --- | --- | --- | --- |
| `GET` | `/v1/outlets/{outlet_id}/reports` | `manager+` | O01/O02 metrics, denominators, coverage, missing events. |
| `POST` | `/v1/outlets/{outlet_id}/imports` | `manager+` | `PREVIEW`, `COMMIT`, `MANUAL` CSV bill import. |
| `GET` | `/v1/outlets/{outlet_id}/forecast` | `manager+` | O03 90m/180m occupancy-carrying forecast + heatmap + O04 staffing. |
| `POST` | `/v1/outlets/{outlet_id}/roster` | `manager+` | Replace shift roster rows. |
| `POST` | `/v1/outlets/{outlet_id}/staffing-decisions` | `manager+` | Log `ACCEPTED` / `DISMISSED` planning decision. |
| `POST` | `/v1/webhooks/aggregators/{source}` | HMAC-SHA256 (RL 180/m) | `swiggy_dineout`, `zomato`, `district`. |
| `GET` | `/v1/outlets/{outlet_id}/aggregators/commitments` | `host+` | Lists external commitments & `needs_review_count`. |
| `POST` | `/v1/outlets/{outlet_id}/aggregators/parse-import` | `host+` | Deterministic regex parser (`PREVIEW`/`COMMIT`). |
| `POST` | `/v1/outlets/{outlet_id}/aggregators/commitments/{cid}/resolve` | `host+` | Resolves conflict & lifts interval pause. |
| `POST` | `/v1/outlets/{outlet_id}/aggregators/simulate` | `host+` (non-prod) | `404` in production. |
| `GET`/`POST` | `/v1/webhooks/whatsapp` | Verify token / Meta sig (RL 180/m) | Rejects missing `outlet_slug` (`422`). |
| `GET` | `/v1/outlets/{outlet_id}/whatsapp` | `host+` | Usage cap, consents, escalated threads, messages. |
| `POST` | `/v1/outlets/{outlet_id}/whatsapp/simulate` | `host+` (non-prod) | `404` in production. |
| `POST` | `/v1/public/{slug}/assistant` | Public (RL 30/m) | Read-only Gemini `check_availability` tool. |
| `POST` | `/v1/outlets/{outlet_id}/assistant` | Staff (RL 30/m) | Read-only Gemini `get_floor_summary` / `get_recommendations`. |
| `POST` | `/v1/outlets/{outlet_id}/demo-clock`, `.../demo-reset` | `host+` (non-prod) | `404` in production. |

## R8 Command Centre, Reassignment, Alerts & End-of-Service (`operations.py`)
| Method | Path | Auth | Notes |
| --- | --- | --- | --- |
| `GET` | `/v1/outlets/{outlet_id}/command-centre` | `server+` | R8.1 risk assessments, pending R8.2 proposals, deduplicated smart alerts joined with `alert_states`, non-double-counted priority buckets, end-of-service readiness flags. |
| `POST` | `/v1/outlets/{outlet_id}/reassignments/evaluate` | `host+` | Runs R8.1 + R8.2 (`budget_ms=25.0`), supersedes stale pending proposals, persists fresh `PENDING` (TTL 5m). |
| `POST` | `/v1/outlets/{outlet_id}/reassignments/{rec_id}/apply` | `host+` (single) / `manager+` (swap) | `Idempotency-Key` required. Inside `execute_capacity_command`; blocked in `SHADOW` mode (`403 SHADOW_MODE_BLOCKED`), checks expiry (`410`), checks `assert_booking_version` for every affected booking, single `SAVEPOINT` atomic swap. |
| `POST` | `/v1/outlets/{outlet_id}/reassignments/{rec_id}/dismiss` | `host+` | Marks `DISMISSED` and logs `REASSIGNMENT_DISMISSED`. |
| `POST` | `/v1/outlets/{outlet_id}/alerts/{alert_key}/state` | `host+` | `acknowledge`, `snooze`, `assign`, `resolve`, `reopen`. Never hides unresolved underlying condition. |
| `GET` | `/v1/outlets/{outlet_id}/end-of-service` | `server+` | Open waiting parties, unresolved bookings, late arrivals, active offers, occupied/cleaning tables, external conflicts, recent closeouts. |
| `POST` | `/v1/outlets/{outlet_id}/end-of-service/close` | `captain+` | Records `service_reconciliations` snapshot without auto-cancelling or auto-marking no-shows. |

## R9 Pilot Readiness & Reservation CSV Import (`pilot.py`)
| Method | Path | Auth | Notes |
| --- | --- | --- | --- |
| `GET` | `/v1/outlets/{outlet_id}/pilot/status` | `server+` | `pilot_mode`, `is_synthetic`, 5-check Pre-Activation Gate, `pilot_periods`, `shadow_observation_count`. |
| `PUT` | `/v1/outlets/{outlet_id}/pilot/mode` | `owner` | `Idempotency-Key`. Blocks incomplete `LIVE` (`409 ACTIVATION_GATE_FAILED`) and non-synthetic `DEMO` in production. |
| `POST` | `/v1/outlets/{outlet_id}/pilot/periods` | `manager+` | Defines `BASELINE` / `SHADOW` / `ASSISTED` / `LIVE` measurement windows. |
| `POST` | `/v1/outlets/{outlet_id}/pilot/shadow-observations` | `host+` | Records recommended vs actual choice during `SHADOW` mode without mutating floor state. |
| `GET` | `/v1/outlets/{outlet_id}/pilot/metrics` | `manager+` | Baseline vs Assisted comparison with exact denominators, `completeness`, `delta`, synthetic exclusion. |
| `POST` | `/v1/outlets/{outlet_id}/reservations/imports/preview` | `manager+` | Read-only CSV validation (`PREVIEW_VALID`, `PREVIEW_CONFLICT`, `DUPLICATE`, `INVALID`) + `preview_hash`. |
| `POST` | `/v1/outlets/{outlet_id}/reservations/imports/commit` | `manager+` | `Idempotency-Key`. Inside `execute_capacity_command`; conflicts route to `NEEDS_REVIEW` (`active_allocation_id=NULL`). |
| `GET` | `/v1/outlets/{outlet_id}/reservations/imports` | `host+` | Import audit history and row breakdown. |
