# TablePilot AI — Traceability Matrix

Tracks every PRD acceptance ID to implementation paths, automated tests, status, and evidence.
Updated at each milestone gate.

| PRD ID | Requirement Summary | Implementation Paths | Tests / Audit Checks | Status | Evidence |
| --- | --- | --- | --- | --- | --- |
| C01 | Local opening hours, party size, required features vs optional preferences, alternatives | `apps/api/app/domain/planner.py`, `apps/api/app/services/booking_service.py`, `apps/web/src/app/book/[slug]/page.tsx` | `tests/test_m1_booking_integrity.py::test_c01_c05_availability_requirements_vs_preferences` | PASS (M1) | Verified on PostgreSQL 16 (5/5 M1 tests pass) |
| C02 | 3-minute hold, countdown, confirmation, private management link, race protection | `apps/api/app/services/tx.py`, `apps/api/app/services/booking_service.py`, `apps/api/app/api/v1/bookings.py`, `apps/web/src/app/book/[slug]/page.tsx` | `tests/test_m1_booking_integrity.py::test_a01_race_50_concurrent_holds_idempotency_and_expiry` (A01) | PASS (M1) | 50 concurrent holds → 1×201, 49×409; replay & KEY_REUSED & expiry verified |
| C03 | Atomic guest edit and idempotent cancel before check-in | `apps/api/app/services/booking_service.py`, `apps/web/src/app/manage/[token]/page.tsx` | `tests/test_m1_booking_integrity.py::test_a02_atomic_booking_edit_and_idempotent_cancel` (A02) | PASS (M1) | Failed edit preserves original; valid edit swaps allocation atomically; double cancel idempotent |
| C04 | QR walk-in waitlist, wait range, acknowledge offer, leave | Pending M2 | Pending M2 (A03) | PENDING | — |
| C05 | Separate access needs, preferences, allergy notes with acknowledgement | `apps/api/app/domain/planner.py`, `apps/web/src/app/book/[slug]/page.tsx` (booking portion); M2 server ack | `tests/test_m1_booking_integrity.py::test_c01_c05_availability_requirements_vs_preferences` (booking portion) | PARTIAL (M1) | Step-free wins over rooftop; unknown feature escalates; server ack in M2 |
| F01 | Manager floor editor with draft/publish and claim validation | Pending M2 | Pending M2 (A04) | PENDING | — |
| F02 | Interactive SVG floor + keyboard-accessible list + 90m read-only slider | Pending M2 | Pending M2 (A05) | PENDING | — |
| F03 | Unified capacity rules for web, phone, walk-in, external conflicts | Pending M2 | Pending M2 (A05) | PENDING | — |
| F04 | Protected seating recommendations with reason codes | Pending M2 | Pending M2 (A03, A05) | PENDING | — |
| F05 | Check-in, seat, meal stage, depart, cleaning, reset, safe move | Pending M2 | Pending M2 (A05) | PENDING | — |
| F06 | Alerts for late arrivals, overruns, stale sync, expiring offers | Pending M2 | Pending M2 (A06) | PENDING | — |
| F07 | Manager review, queue exceptions, emergency closures | Pending M2 | Pending M2 (A06) | PENDING | — |
| F08 | Server section-filtered view with note acknowledgement | Pending M2 | Pending M2 (A04, A06) | PENDING | — |
| O01 | Shift metrics with denominators, freshness, missing-event drill-down | Pending M3 | Pending M3 (A07) | PENDING | — |
| O02 | Bill reconciliation (manual + CSV), coverage %, partial sales | Pending M3 | Pending M3 (A07) | PENDING | — |
| O03 | 15-min demand baseline forecast (8 prior weekdays, booked-only fallback) | Pending M3 | Pending M3 (A08) | PENDING | — |
| O04 | Workload points and staffing move recommendations | Pending M3 | Pending M3 (A08) | PENDING | — |
| I01 | Voice assistant intake (optional P2) | Disabled in P0 | N/A | DEFERRED | Optional post-pilot |
| I02 | Opt-in WhatsApp notifications (optional P1) | Fake adapter only (`apps/api/app/adapters/providers.py`) | Simulated only | DEFERRED | `PROVIDER_MODE=fake` |
| I03 | Learned turn-time & arrival models (optional P1) | Disabled in P0 | N/A | DEFERRED | Baseline only in P0 |
