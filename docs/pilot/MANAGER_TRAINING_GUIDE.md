# TablePilot AI — Manager Training Guide

- **Queue Priority Overrides:** When a host cannot bypass an earlier waiting party, review the displaced party list and enter a clear, honest `override_reason`. Overrides never bypass occupied, cleaning, closed, accessibility, or protected reservations.
- **Atomic Reassignment Swaps:** Review 2-booking swap proposals in the Command Centre **Issues** tab. Approving executes both moves atomically inside one transaction; any concurrent edit cancels the swap cleanly (`409 RESERVATION_VERSION_CONFLICT`).
- **CSV Reservation Imports:** Use **Import CSV** on `/reservations` to import spreadsheets or aggregator exports. Conflicting rows never silently confirm—they land in `NEEDS_REVIEW` for manual resolution.
- **End-of-Service Review:** Click **End of Service** at shift close to review every unresolved reservation, waiting party, active offer, and cleaning table. Recording closeout logs an audited snapshot without auto-cancelling guests.
- **Analytics & Pilot Readiness (`/staff/[outletId]/owner`):** Monitor **On-time seating %** (with exact numerator/denominator), **Restaurant delay** vs **Schedule lateness**, and **Baseline vs. Assisted Pilot Metrics**. `Unavailable` means insufficient observed data—never `0%`.
