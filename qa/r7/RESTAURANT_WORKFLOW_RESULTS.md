# Restaurant workflow results

Source: `qa/r7/SIMULATIONS/workflow_audit.json` plus live browser checks. Canonical counts: [TEST_RESULTS.csv](TEST_RESULTS.csv).

The required 40-step list is mapped below. Steps without an independent execution are marked UNVERIFIED rather than inferred.

| Step | Workflow | Status | Actual |
| --- | --- | --- | --- |
| 1 | Onboard restaurant | PASS | Start 200; live queue 409 `ONBOARDING_INCOMPLETE` |
| 2 | Configure sections and tables | PARTIAL | Onboarding UI exists; full six-step activation was not completed in the API audit |
| 3 | Set operating policies | UNVERIFIED | Not independently completed end-to-end in this audit pass |
| 4 | Add staff memberships | PASS | Manager staff list 200, 15 memberships |
| 5 | Configure a shift | PARTIAL | Seeded dinner shift visible; onboarding shift write not independently completed |
| 6 | Publish a floor plan | PARTIAL | Seeded published floor loaded; onboarding publish not independently completed |
| 7 | Sign in as host | PASS | Floor 200, 40 tables, 14 occupied, 48 covers; password login 200 |
| 8 | Create a reservation | PASS | `staff_booking` 201 |
| 9 | Modify the reservation | PASS | PATCH party_size 3 |
| 10 | Add competing walk-ins | PASS | 6-top WAIT, 2-top READY_NOW |
| 11 | Confirm queue priority | PASS | 2-top explanation: Ready now P2 |
| 12 | Smaller party uses unusable capacity | PASS | six=WAIT two=READY_NOW |
| 13 | Current and quoted waits | PASS | Meera READY_NOW M7 quoted 15–25; Kavya offer G5 |
| 14 | Issue and withdraw offer | PASS | Offer 201, withdraw 200, requeue 200, M7 READY |
| 15 | Inventory release | PASS | Meera WAITING and M7 READY after withdraw/requeue |
| 16 | Protect upcoming reservation | PARTIAL | Seeded protected tables visible on floor; not separately asserted in the API audit |
| 17 | Check in arriving reservation | UNVERIFIED | Not executed in the latest API audit |
| 18 | Seat a waiting party | UNVERIFIED | Offer path exercised; seating Meera not executed in latest audit |
| 19 | Seat combined-table party | PASS | M8+M9 one visit |
| 20 | Move/depart one combination component | PASS | M9 remained occupied after M8 departure |
| 21 | Server meal stage | PASS | MAIN table M1 stage update 200 |
| 22 | Request payment | PASS | PAYMENT 200; table remained OCCUPIED |
| 23 | Mark guests departed | PASS | Included in clean/reset step |
| 24 | Clean and reset | PASS | Cleaner reset returned READY |
| 25 | Cleaner permission boundary | PASS | Cleaner seat 403 |
| 26 | Captain permissions | PASS | Floor 200; publish 404 |
| 27 | Demand surge | UNVERIFIED | Competing walk-ins added; dedicated surge profile not run |
| 28 | Demand heatmap occupancy | PASS | Forecast 200; occupancy carried into first bucket |
| 29 | Staffing recommendations | PASS | One proposed PRIVATE→MAIN move |
| 30 | Apply staff transfer | PASS | approve_transfer 200 |
| 31 | Server receives new assignment | UNVERIFIED | Transfer applied; server re-login not independently recorded |
| 32 | Competing host actions | PASS | Covered by `test_r7_concurrency.py`, not the sequential audit script |
| 33 | Internet interruption | PASS | Screenshot 27 offline/stale; Playwright 503 recovery |
| 34 | Recover disconnected browser | PASS | Screenshot 28 |
| 35 | Session revocation | PARTIAL | Deactivation test PASS; live cookie revoke not separately filmed in this pass |
| 36 | Outlet isolation | PASS | BLR-03 host reading BLR-01 floor 403 |
| 37 | Finish dinner | PARTIAL | Screenshot 34 after clock 23:00 and resets: 0/40 occupied; waiting parties and late reservations remain |
| 38 | Owner metrics | PASS | Reports 200 |
| 39 | Reconcile floor with database | PASS | Integrity report ok |
| 40 | No stale claims or duplicate visits | PASS | overlapping=[] duplicate=[] |
