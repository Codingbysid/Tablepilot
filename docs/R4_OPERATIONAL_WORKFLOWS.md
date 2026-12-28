# TablePilot AI — R4 Operational Workflows

**Branch:** `feature/r4-restaurant-operations` (branched from `feature/r3-restaurant-workspace` @ `4059516`)

## 1. Walk-in Creation (`AddWalkInSheet` + `GET /v1/outlets/{id}/walkin-preview`)
- Accessible from Live Floor (`W` keyboard shortcut or button) and Waitlist.
- Quick party-size selectors `1`–`8`, `9+` plus manual numeric input (`1`–`30`).
- Live preview evaluates physical capacity, verified features (`step_free`), optional preferences (`high_chair`, section), upcoming reservations, active offers, closures, service hours, and approved combinations.
- Three explicit actions: **Seat Now** (enabled only when backend confirms `can_seat_now`), **Waitlist** (`staff_join_queue` without QR scan), and **Cancel**.
- Readable temporary party label (`Walk-in · Party of N`) generated when no name is supplied.

## 2. Approved Combination Seating (`seat_combination`)
- Evaluates approved combinations via the deterministic planner (`evaluate_candidates`).
- Creates active `VISIT` claims on **every component table** and linked `table_sessions` sharing a single `visit_id`.
- Resetting one component leaves the visit `SEATED` until the final component table resets.

## 3. Interactive Waitlist & Fairness Engine (`wait_estimator.py`, `worker/runner.py`)
- Two-timeline simulation (optimistic low / conservative high) across physical tables AND approved combinations.
- Earlier waiting parties greedily reserve only compatible tables/combinations they can physically use — a waiting 6-top never inflates wait estimates for an open 2-top.
- Writes initial and recomputed wait predictions into `predictions` (`model_version = 'baseline-v2'`).
- Dedicated `/staff/[outletId]/waitlist` page with filters (`All`, `Waiting`, `Offered`, `Needs review`, `Longest waiting`), alerts (`>=30m` wait, `>=2` skips), and actions (`Mark arrived`, `Seat Offered Party`, `Requeue`, `Escalate`, `Mark left`).

## 4. Reservations & 15-Minute Horizontal Timeline (`GET /v1/outlets/{id}/reservations`)
- Full staff reservations workspace with `List` and `Timeline` views.
- Filters: date, status, source, section, search by guest/reference/table.
- 15-minute horizontal table utilization timeline grouped by section displaying bookings, holds, active visits, cleaning windows, closures, and current-time indicator.
- Atomic modification (`modify_staff_booking`) preserves the original reservation on conflict or version mismatch; cancellation (`cancel_staff_booking`) is idempotent.

## 5. Contextual Table Transfers & Closures
- `move_party` transfers an occupied party atomically to a compatible open destination while leaving the source table in `CLEANING`.
- Managers/owners can close a table (`emergency_closure`, preserving bookings) and reopen it (`reopen_closure`).
