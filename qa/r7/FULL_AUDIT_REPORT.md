# R7 full audit report

Independent local audit of `feature/r7-restaurant-intelligence` against the running API on `127.0.0.1:8000`, Next production on `localhost:3000`, and disposable PostgreSQL 16.

## Method

1. Reseed BLR-03.
2. Sign in as host/manager/owner/server/cleaner/captain.
3. Execute `qa/r7/SIMULATIONS/r7_workflow_audit.py`.
4. Re-open the host floor and waitlist in a real browser.
5. Re-run backend, Playwright, dinner simulation, and previously recorded load/SSE artifacts.

Measured results live only in [TEST_RESULTS.csv](TEST_RESULTS.csv).

## Findings

- Host floor after reseed: 40 tables, 14 occupied, 48 seated covers.
- Meera: Ready now, recommended M7, originally quoted 15–25, waiting 24 min.
- Kavya: Offered G5, explanation does not say Ready now.
- Combination M8+M9 seated as one visit; panel shows `Combined seating · M8+M9 · 6 seats together`.
- Incomplete onboarding returns 409 `ONBOARDING_INCOMPLETE` for live queue joins.
- Cleaner cannot seat; captain cannot publish layout.
- Password login for `blr03-host` succeeded locally.
- Manager applied PRIVATE→MAIN transfer.
- Integration health: WhatsApp/aggregators SIMULATED; Gemini DEGRADED / configured-unverified.
- Integrity report: zero overlapping claims and duplicate live sessions.

## Defects found during this audit pass

| ID | Severity | Status | Detail |
| --- | --- | --- | --- |
| AUD-01 | High | Fixed | Audit `staff_booking` omitted `start_utc` and the API returned 500 `KeyError`. Handler now returns 422. |
| AUD-02 | Medium | Fixed in audit | Default server is MAIN-scoped; meal-stage on G2 returned 403. Audit now uses a MAIN occupied table. |
| AUD-03 | Medium | Fixed | Selecting a table while a party was selected left the party panel in place. Table selection now clears the party. |
| AUD-04 | Medium | Fixed | 40-table SVG used an intrinsic aspect ratio that letterboxed the published geometry. |
| AUD-05 | Low | Open | Demo login lists leftover onboarding outlets created by local audits. |
| AUD-06 | Low | Open | Last successful sync uses browser wall clock while the service clock is the demo clock. |

## Verdict

R7_PARTIAL. See [RESTAURANT_PILOT_READINESS.md](RESTAURANT_PILOT_READINESS.md).
