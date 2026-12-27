# R7 executive summary

**Verdict: R7_PARTIAL**

TablePilot R7 restaurant intelligence is implemented and locally verified on `feature/r7-restaurant-intelligence`. It is not a staging or controlled-pilot candidate: the 15-minute load test missed p95 targets, forecast accuracy is unverified, live identity/partner/physical-device checks are blocked, and several R7.4/R7.7/R7.10 items remain incomplete.

## What is verified

- R6.1 checkpoint `9dca798a1226270ee4f77caf494fd880f050ca51` was preserved.
- Shared operational decisions make Meera Ready now / M7 with original quote 15–25, and Kavya Offered on G5.
- Compatible FIFO seated a later 2-top while an earlier 6-top remained waiting.
- Backend `103/103` pytest, Chromium/Firefox/WebKit Playwright regression, production Next build.
- BLR-03 dinner simulation: revision 71, combo seated, skips and cleaning tasks exercised, zero overlapping claims / duplicate live sessions / stale claims / tested cross-outlet leaks.
- Independent API workflow audit `26/26`.
- Multi-instance seating visibility 57.45 ms; cross-outlet SSE/floor 403.
- 50-way hold race: exactly one winner.

## What is not verified or failed the target

- 15-minute load: 0 dropped requests, but read p95 665.16 ms (target <500) and write p95 1195.5 ms (target <1000).
- Forecast MAE/WAPE/calibration: only one cold-start observation.
- Allocation benchmark is a fixture comparison, not evidence of live-restaurant improvement.
- Physical Android/iPhone/iPad checks, live IdP, live WhatsApp/aggregator sandboxes, staging deploy.

Canonical numbers: [TEST_RESULTS.csv](TEST_RESULTS.csv). Remaining work: [REMAINING_ISSUES.md](REMAINING_ISSUES.md).
