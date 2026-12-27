# Staffing validation

Independent audit:

- Coordination snapshot 200 with one proposed move PRIVATE→MAIN.
- Reason used computed coverage: `MAIN needs 3 servers (16 pts / 6 budget); PRIVATE retains safe coverage.`
- Manager `approve_transfer` returned 200.
- Analytics planning decisions remain distinct from live roster transfer.

Tests cover live transfer and section-order independence from R6, plus the R7 audit apply path.

Server receipt of the new assignment after transfer was not independently re-logged in this pass (workflow step 31 UNVERIFIED).

Status: PARTIAL.
