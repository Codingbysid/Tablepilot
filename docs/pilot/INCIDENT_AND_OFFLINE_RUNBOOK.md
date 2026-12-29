# TablePilot AI — Incident & Offline Runbook

1. **Wi-Fi / Internet Drop:**
   - Floor/Reservations screens pause writes when offline and display **Offline or stale sync**.
   - Switch host tablet to venue 4G/5G hotspot and tap **Retry sync**.
   - If outage exceeds 5 minutes, switch to the printed pre-shift reservation sheet and log arrivals/walk-ins with exact times for post-recovery entry.
2. **Stale Screen / `409 RESERVATION_VERSION_CONFLICT`:**
   - Another staff member updated the booking first. Review the refreshed field diff shown in the banner/dialog before re-submitting.
3. **API / Worker Outage:**
   - Check Cloud Run revisions & logs (`tablepilot-api`, `tablepilot-worker`, region `asia-south1`).
   - Roll back traffic to the previous healthy Cloud Run revision if a deploy regression occurs.
4. **Suspected Double-Allocation:**
   - PostgreSQL `claims` GiST exclusion mathematically prevents overlapping active claims on any physical table. If staff report a physical conflict, check `GET /v1/outlets/{id}/integrity-repair` (dry-run) and inspect `events` audit trail for manual overrides.
5. **Security / Credential Leak:**
   - Revoke compromised staff session immediately (bumps `session_version`), reset password, and notify engineering. Never share `.env` or secret values in chat.
