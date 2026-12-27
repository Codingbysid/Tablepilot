# Forecast validation

Source: `qa/r7/BENCHMARKS/forecast_validation.json`.

- Observations: 1
- Mode: COLD_START
- MAE / WAPE / bias / P50–P90 calibration: not mathematically supportable

Live seeded BLR-03 heatmap: BOOKED_ONLY, actual occupied covers 48 across 14 tables. First 19:30 bucket projects 52 seated covers because 4 booked arrivals are added to the carried 48.

Occupancy carry is implemented and tested. Cold-start honesty is implemented. Field accuracy is UNVERIFIED. Demo fixture results are not real-world forecast evidence.
