# Performance report

Canonical numbers: [TEST_RESULTS.csv](TEST_RESULTS.csv). Isolated local API, not a public deployment.

## Before (R6.1 recorded)

15-second smoke: 300 reads / 75 writes, read p95 526.7 ms, write p95 641.63 ms.

## After (R7)

90-second open-loop smoke (`pilot_load_smoke_90s.json`): scheduled 1800/450, dropped 0, read p95 413.18 ms, write p95 553.94 ms.

15-minute acceptance (`pilot_load_15m.json`):

| Metric | Result | Target |
| --- | --- | --- |
| Scheduled reads/writes | 17900 / 4475 | 18000 / 4500 |
| Completed | 17900 / 4475 | all scheduled |
| Dropped / timeouts / server failures | 0 / 0 / 0 | 0 unreported drops |
| Successful writes | 3263 | report separately |
| Expected conflicts | 1212 | report separately |
| Read p50 / p95 / p99 / max | 301.46 / 665.16 / 1174.17 / 3501.54 ms | p95 < 500 |
| Write p50 / p95 / p99 / max | 441.9 / 1195.5 / 3143.66 / 6688.58 ms | p95 < 1000 |

The 15-minute run is complete and honest, and it **misses** the p95 targets. An earlier failed queue-growth run is archived as `pilot_load_15m_failed_queue_growth.json`.

Status: PARTIAL.
