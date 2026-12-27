# Infrastructure cost model

This is an extrapolation, not a capacity claim. 1,000 restaurants were not load-tested.

## Configurable inputs

| Input | Assumed value | Notes |
| --- | --- | --- |
| Peak dinner window | 3 hours | 19:00–22:00 IST |
| Profile used for measurement | 3 outlets, 40 tables, 12 staff, 20 read/s, 5 write/s | Local only |
| API shape | 1 vCPU / 1 GiB Cloud Run instance | Matches current architecture |
| DB | Existing PostgreSQL, one primary | No Redis introduced |
| Cost inputs | Set at deploy time from the then-current Cloud Run, Cloud SQL/Supabase and Vercel invoices | Do not treat this table as a quote |

## Projection

| Restaurants | Peak concurrent outlets assumption | Request-rate extrapolation | Status |
| --- | --- | --- | --- |
| 10 | 10 | ~3.3× the measured 3-outlet profile | Extrapolated |
| 100 | 40–60 at dinner peak | Requires measured multi-outlet staging | Extrapolated |
| 500 | 150–250 | Unverified | Extrapolated |
| 1,000 | 300–500 | Unverified | Not verified capacity |

Measured local 15-minute p95 already misses the pilot target at 3 outlets. Scale-out should not be planned from the 90-second smoke alone.

Storage/event growth: one revision event per committed operational write; dinner sim produced 71 events for one outlet service. Multiply by outlets and services; do not treat that as production telemetry.
