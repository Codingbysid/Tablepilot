# TablePilot AI — Frontend Map

`apps/web/` is a Next.js `15.5.31` (App Router, React 19, TypeScript 5.7, Tailwind CSS 3.4) application with zero heavy canvas/state libraries.

## Proxy & Client API Layer
- **`src/app/api/v1/[...path]/route.ts`:** Node runtime dynamic route handler forwarding `/api/v1/*` → `${API_PROXY_TARGET}/v1/*`, forwarding multi-value `Set-Cookie`, stripping compression for SSE streams, and returning `499` on client abort.
- **`next.config.ts`:** Has no `/api/v1` rewrite (removed in R7.4). `app/api/v1/[...path]/route.ts` proxies all API and SSE traffic to `API_PROXY_TARGET`.
- **`src/lib/api.ts`:** `apiFetch<T>()` with `credentials: "include"`, `cache: "no-store"`, `Idempotency-Key`, `If-Match`, typed `ApiError`, `formatIstTime`, `formatIstDateTime`, `formatInrFromPaise`.
- **`src/lib/workspaceTypes.ts`:** Shared DTOs, `deriveTableVisualState()`, `canAccessNav()`, `defaultRouteForRole()`, label formatters.
- **`src/lib/i18n.ts`:** `en` / `hi` / `kn` translation dictionary for server PWA (`hi`/`kn` partially complete, missing some task/stage safety review strings).
- **`src/lib/featureFlags.ts`:** `settings: false`, `help: false`, `aiFloorRecognition: false`.

## Route Inventory

| Route | Auth / Role | Key API Calls | Real-time / Offline Handling |
| --- | --- | --- | --- |
| `/` (`app/page.tsx`) | Public | None (static demo launcher links) | N/A |
| `/book/[slug]` | Public | `GET /public/{slug}/availability`, `POST /holds`, `POST /holds/{id}/confirm`, `POST /public/{slug}/assistant` | Hold countdown uses `hold_expires_at` (`Date.now()`); resets to TTL seconds display for demo clock compatibility |
| `/manage/[token]` | Guest token | `POST /guest/sessions/exchange`, `GET`/`PATCH /bookings/{id}`, `POST /bookings/{id}/cancel` | Strips token via `history.replaceState` |
| `/queue/[slug]` | Public | `POST /public/{slug}/queue` | Redirects to `/queue/status/{token}` |
| `/queue/status/[token]` | Guest token | `POST /guest/sessions/exchange`, `GET /queue/{id}`, `POST /queue/{id}/actions` | SSE `/guest/events` + 3s poll fallback; strips token from URL |
| `/staff/login` | Public | `GET /health`, `GET /auth/demo-outlets`, `POST /auth/demo-login` or `/auth/login`, `GET /auth/me` | Verifies `/auth/me` before routing |
| `/staff/onboarding` | Public start → `manager+` | `POST /onboarding/start`, `POST /outlets/{id}/onboarding/step`, `POST .../activate` | **Broken at Step 2 (401)** because `/start` sets no cookie |
| `/staff/[outletId]/floor` | `host`/`captain`/`manager`/`owner` | `GET /floor`, `GET /recommendations`, `GET /walkin-preview`, `POST /actions`, `GET /aggregators/commitments` | SSE `/events` + 10s poll + **5s `decisionTick`**; pauses writes when `stale` or `offsetMin !== 0` |
| `/staff/[outletId]/waitlist` | `host+` | `GET /floor`, `GET /recommendations`, `POST /actions` | 10s poll (no SSE); stale check before edits |
| `/staff/[outletId]/reservations` | `host+` | `GET /floor`, `GET /reservations`, `POST /actions` | Manual refresh / post-action reload |
| `/staff/[outletId]/server` | `cleaner`/`server`/`manager`/`owner` | `GET /auth/me`, `GET /floor`, `GET /tasks`, `POST /actions`, `POST /tasks*` | SSE `/events` + 10s poll *(Bug: opens SSE even when `authRequired=true`)* |
| `/staff/[outletId]/editor` | `manager`/`owner` | `GET /floor`, `GET`/`PUT /floor-draft`, `POST /floor-draft/preview`, `GET /floor-versions`, `POST .../restore`, `POST /publish` | 2.5s debounced autosave, 0 network calls on `pointermove` |
| `/staff/[outletId]/staff` | `manager`/`owner` | `GET /floor`, `GET /staff-coordination`, `GET /tasks`, `GET /staff`, `POST /staff-coordination/actions`, `POST /staff/invitations`, `POST /staff/deactivate` | 10s poll (no SSE) |
| `/staff/[outletId]/owner` | `manager`/`owner` | `GET /floor`, `GET /reports`, `GET /forecast`, `POST /imports`, `POST /staffing-decisions` | Fetches on date/section change |
| `/staff/[outletId]/integrations` | `manager`/`owner` | `GET /floor`, `GET /integrations/health` | Manual/mount fetch |

## Key Shared Workspace Components
- **`ApplicationShell.tsx`:** Checks `/auth/me` on mount/outlet change, renders `Sidebar`, `TopNavigation`, `NotificationCenter`, `AskTablePilotDrawer`, non-prod `DevToolsDrawer`, and locks screen on `401`.
- **`FloorCanvas.tsx`:** Auto-fit SVG from published geometry (`preserveAspectRatio="xMidYMid meet"`), switches to compact ID+symbol overview when `>18` tables and `zoom < 1.45`, non-color symbols (`○ ● ◇ ◌ ! × ★`) + persistent legend, synced keyboard-accessible List mode.
- **`ContextPanel.tsx`:** 3-state right panel (Overview, Party selected, Table selected with `M8+M9` combined seating label and manager-only table closure).
- **`QuickEntryModals.tsx`:** `AddWalkInSheet` (live calculator, rotating idempotency keys) and `NewReservationSheet` (preserves drafts on error).
- **`PartyCard.tsx`:** Shows current status (`Ready now`, `Offered · G5`, `Now X–Ym`, `Checking`) alongside historical `Quoted X–Ym` when changed.
