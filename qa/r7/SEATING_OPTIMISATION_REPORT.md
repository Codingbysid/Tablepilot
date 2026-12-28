# Seating optimisation report

Recommendations reuse the existing planner and add ranked feasible options, reservation protection and explanations.

Fixture comparison `qa/r7/BENCHMARKS/allocation_comparison.json`, seed 7:

| Policy | Ready now count |
| --- | ---: |
| R6.1 immediately feasible | 3 |
| Compatible FIFO | 1 |
| R7 ready now | 1 |
| R7 runtime | 0.475 ms |

This fixture shows R7 is stricter than immediate feasibility. It is **not** evidence that R7 seats more covers or reduces wait in a live restaurant.

A predicted departure never marks a table physically available.

Status: PARTIAL — recommendation behaviour verified; full dinner-service comparison of parties seated, P90/P95 wait and unused seat-minutes was not run.
