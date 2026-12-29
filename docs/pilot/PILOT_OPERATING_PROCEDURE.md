# TablePilot AI — Pilot Operating Procedure

## Phase Progression
1. **`SHADOW` Mode (Days 1–3):** Staff run existing workflow alongside TablePilot. Reassignment applies and outbound WhatsApp messages are strictly **blocked** by backend guards (`SUPPRESSED_SHADOW_MODE` / `403 SHADOW_MODE_BLOCKED`). Log comparison observations via `shadow_observations`.
2. **`ASSISTED` Mode (Days 4–10):** Hosts/managers use TablePilot for live floor management, queue fairness, check-ins, and human-approved reassignment proposals. WhatsApp stays in `fake`/simulated mode until Meta template approval.
3. **`LIVE` Mode (Go-Live):** Enabled by Owner only after all 5 Pre-Activation Gate checks pass (`published_floor`, `configured_services`, `timezone_and_policy`, `manager_credentials`, `onboarding_complete`).

## Daily Pilot Checklist
- **Pre-shift (30m before doors):** Verify tablet charge, Wi-Fi + 4G backup, print shift backup sheet, resolve all `NEEDS_REVIEW` bookings, and confirm open service shifts.
- **During service:** Enforce Check-In on arrival, acknowledge/act on smart alerts without hiding unresolved issues, approve safe reassignments promptly, and keep server meal stages updated.
- **End of service:** Open **End of Service Review**, explicitly resolve waiting/late/open entries where known, and record shift closeout notes.
