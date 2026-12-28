# Multi-instance SSE report

Source: `qa/r7/BENCHMARKS/multi_instance_sse.json`.

Two local API instances shared one disposable PostgreSQL database.

| Check | Result |
| --- | --- |
| Seat on instance A | 201 |
| Commit | 241.89 ms |
| Second client floor visibility on instance B | 57.45 ms |
| SSE revision observed | 1, from revision 0 |
| Cross-outlet floor | 403 |

`sse_event_ms` was 0.0 because the SSE revision arrived before the HTTP response returned. Visibility was therefore measured by polling the second instance floor after commit, not by treating HTTP 200 as rendered proof.

Polling fallback, duplicate events and reconnect were not separately timed in this probe. Status: PARTIAL.
