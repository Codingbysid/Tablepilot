# TablePilot AI — Performance Report (`integration/r1-r6-final`)

## 1. API load benchmark (A11)

Environment: local single-process Uvicorn `127.0.0.1:8000`, PostgreSQL 16 on `localhost:5433`. Independently executed on 2026-12-27 after fixture reset.

Command: `python ../../tests/load/load_test.py --base-url http://127.0.0.1:8000 --duration 15 --reads-per-s 20 --writes-per-s 5`

| Operation | Count | Errors | Capacity 409s | p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reads (`GET /floor`) | 300 | 0 | — | 261.91 ms | 526.7 ms | 655.33 ms |
| Writes (`POST /holds`) | 75 | 0 | 59 | 340.98 ms | 641.63 ms | 802.11 ms |

The script reached the full 20/5 rps target. An earlier attempt during a concurrent Next production compile produced high latency and incomplete counts; that run is discarded. This recorded run is the independent result.

## 2. Floor-plan builder drag

From the passing `r5_floor_builder.spec.ts` run on this audit:

- 100 SVG tables at 1024×768
- 20 pointer-move samples
- average `0.06 ms`, max `0.2 ms`
- zero `/api/v1/` requests during pointermove

## 3. Server stage update

From the passing `r6_server_workspace.spec.ts` run: 1-tap stage update latency **133 ms**.

## 4. Observations

Local p95 remains above a 250 ms target. Staging Cloud Run concurrency, connection pooling, and multi-instance SSE were not load-tested in this pass.
