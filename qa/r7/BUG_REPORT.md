# R7 bug report

Canonical test status: [TEST_RESULTS.csv](TEST_RESULTS.csv).

## Resolved in this R7 work

| ID | Severity | Summary | Resolution |
| --- | --- | --- | --- |
| R7-B01 | High | Waitlist quote and selected-party Ready now disagreed | Shared operational decision overlay |
| R7-B02 | High | Offered Kavya recommended M7 and said Ready now | Offered parties keep offer table G5 |
| R7-B03 | Medium | Walk-in/waitlist duplicated Ready-now copy | Prefer decision explanation |
| R7-B04 | Medium | Gemini shown as Connected from a configured key | Health state DEGRADED / configured-unverified |
| R7-B05 | Medium | Missing `start_utc` on staff booking returned 500 | 422 `VALIDATION_ERROR` |
| R7-B06 | Medium | Combination seating panel hid M8+M9 identity | Combined seating label |
| R7-B07 | Medium | Table click did not replace party selection | `selectTable` clears party |
| R7-B08 | Medium | 40-table map letterboxed by SVG aspect-ratio | SVG fills container; geometry preserved |
| R7-B09 | Low | Session-expiry screenshot did not clear HttpOnly cookie | Playwright `context.clearCookies()` |

## Open

| ID | Severity | Summary |
| --- | --- | --- |
| R7-O01 | High | 15-minute load p95 missed read/write targets |
| R7-O02 | Medium | Forecast accuracy metrics unavailable on cold-start demo data |
| R7-O03 | Medium | Integrity repair is dry-run only |
| R7-O04 | Medium | Mobile host layout is stacked; 100-table live host floor not screenshot-tested |
| R7-O05 | Low | Local audit onboarding outlets remain in the demo outlet list |
| R7-O06 | Low | Dinner-end capture still shows waiting parties and late reservations |
| R7-O07 | Low | Last sync timestamp uses browser clock, not service clock |
