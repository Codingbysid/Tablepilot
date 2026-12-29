# TablePilot AI — Restaurant Onboarding Guide

1. **Create Outlet & Owner Account (`/staff/onboarding`):** Complete Steps 1–6 (venue details, timezone, shifts, floor layout, seating policy, and owner credentials). Never share owner passwords across staff.
2. **Verify Floor Layout (`/staff/[outletId]/editor`):** Add every physical table with exact seat count, section, and verified accessibility features (`step_free`, `high_chair`). Define approved combinations only (e.g., `M8+M9`). Publish the floor.
3. **Configure Service Shifts & Policies:** Set accurate `dining_minutes`, `reset_minutes`, `early_checkin_minutes`, and `late_grace_minutes`.
4. **Invite Staff Accounts (`/staff/[outletId]/staff`):** Create individual accounts for `host`, `captain`, `server`, `cleaner`, and `manager` roles.
5. **Import Existing Reservations (`/staff/[outletId]/reservations` → Import CSV):** Paste or upload existing reservations. Always click **Preview Import** first and resolve any `Needs Review` conflicts before opening doors.
6. **Pre-Activation Readiness Gate (`/staff/[outletId]/owner` → Pilot & Readiness):** Confirm all 5 checks read `PASS` before moving from `SHADOW` or `ASSISTED` to `LIVE`.
