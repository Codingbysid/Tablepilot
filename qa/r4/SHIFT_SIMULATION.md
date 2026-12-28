# TablePilot AI — R4 Busy Dinner Shift Simulation

**Test:** `tests/test_r4_operations.py::test_r4_busy_dinner_shift_simulation_and_concurrency`  
**Fixture:** `BLR-03 — The Garden Social` (40 tables, 150 seats, 4 sections, Saturday `2027-01-09` Dinner)

## Simulated Events
- **2 concurrent hosts** racing to seat the exact same open table `M5` → strictly `1 × 201` and `1 × 409`.
- **30 walk-in parties** added via `staff_join_queue` across sizes `2`, `4`, `6` (no QR required).
- **10 additional phone bookings** (20 total bookings on `BLR-03` for Saturday dinner) inside dinner service hours.
- **3 emergency closures** (`G3`, `G4`, `P2`) by manager.
- **Approved combination test** (`test_r4_combination_seating_and_component_lifecycle`): verifies `P3+P4` blocked while `P4` occupied, `M8+M9` seats both components atomically, single-component walk-in overlap blocked (`409`), resetting 1st component keeps visit `SEATED`, resetting 2nd completes visit (`COMPLETED`).
- **Atomic booking edit & cancel test**: out-of-hours edit rejected (`409`) preserving original; valid edit updates party size; double cancel returns `already_cancelled: true`.
- **Closure & reopen test**: manager closes `M5` (`201`) and reopens `M5` (`200`).

## Invariant Checks (PostgreSQL)
- **Overlapping active claims:** `0`
- **Double seating:** `0`
- **Direct occupied-to-ready resets:** `0` (blocked by `409 TABLE_STILL_OCCUPIED`)
- **Lost confirmed reservations:** `0`
