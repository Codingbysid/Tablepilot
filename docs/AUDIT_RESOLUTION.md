# Restaurant audit resolution · 26 December 2026

Source audit: `TablePilot-Restaurant-Audit.md` at commit `2e99de1b`. This pass implements R1 and R2 only.

| ID | Status | What changed |
| --- | --- | --- |
| 01 | Fixed | Browser calls same-origin `/api/v1`. A Next.js route handler proxies to Cloud Run and forwards `Set-Cookie`. Staff cookies stay HttpOnly + SameSite=Lax. Login now requires `/auth/me` before routing. |
| 02 | Fixed | Reset is rejected unless the session has departed / is CLEANING. Host and server UIs show Guests left vs Table ready. |
| 03 | Fixed | Reset/depart complete a visit only when no other dining session still shares that visit. |
| 04 | Fixed | Wait estimates and new seating/offer commands enforce service hours and closure overlap. |
| 05 | Partial | Floor snapshot no longer depends on recommendations. 401 clears invented zeros and asks the host to sign in again. SSE handlers release DB connections before streaming. Demo clock buttons disable while a write is in flight. Full stale-form audit remains. |
| 06–18 | Open | Restaurant UI redesign, walk-in entry, editor, forecasting and staffing attribution are deferred until R1/R2 are live-verified. |

## Local verification · 26 December 2026

- Domain audit tests: 6/6 passed (`tests/test_tablepilot_floor.py`).
- Pytest: 40/40 passed, including `tests/test_restaurant_p0_lifecycle.py`.
- Playwright: 5/5 passed against local Next `/api/v1` proxy.
- Browser: BLR-01 host login on `http://localhost:3000` loaded a populated floor (4 tables, 2 bookings, 1 waiting party). Occupied T3 showed **Guests left** and hid **Table ready**.
## Live verification · 26 December 2026

Deployed API revision `tablepilot-api-00004-85l` and Vercel production alias `https://tablepilot-web.vercel.app`.

- `GET /api/v1/health` through the Vercel proxy returned staging `ok`.
- BLR-01 host login set a first-party `tp_staff_session` cookie (`HttpOnly`, `SameSite=Lax`, `Secure`).
- `/auth/me` and `/floor` succeeded with that cookie; unauthenticated floor returned 401.
- Live floor loaded 4 tables, 2 upcoming bookings, 1 waiting party, and a **Live** sync badge.
- Reset of occupied T3 returned `409 TABLE_STILL_OCCUPIED`. The host UI showed **Guests left (T3)** and hid **Table ready**.
- Server list and owner dashboard loaded on the same deployment. Missing owner metrics rendered as Unavailable.

P1 restaurant redesign items 06–18 remain open.
