# TablePilot AI — R9 Staging & Pre-Pilot Verification Checklist

- [ ] **Database Backup:** Confirm automated Supabase daily backup + manual pre-migration snapshot taken before running Alembic DDL.
- [ ] **Migrations `012` & `013`:** Verify `alembic current` reads `013_r9_pilot_readiness (head)`. Confirm `ENABLE` + `FORCE ROW LEVEL SECURITY` on `reassignment_recommendations`, `alert_states`, `service_reconciliations`, `reservation_imports`, `reservation_import_rows`, `pilot_periods`, `shadow_observations`.
- [ ] **Restoration Rehearsal:** Restore snapshot to an isolated scratch DB and verify `bookings`, `claims` GiST exclusion constraint, and `tablepilot_runtime` RLS isolation.
- [ ] **API & Worker Deploy:** Verify `tablepilot-api` and `tablepilot-worker` run matching image tags in `asia-south1`, with zero startup tracebacks, `APP_ENV=production`, `DEMO_CLOCK_ENABLED=false`, `WHATSAPP_MODE=fake` (until Meta approval).
- [ ] **Frontend Deploy:** Verify `tablepilot-web.vercel.app` `/` shows no demo role-switching copy, `/staff/login` returns `200`, and `/api/v1/health` returns `200` with `demo_features_enabled: false`.
- [ ] **Auth & Security:** Verify password login issues `HttpOnly; SameSite=Lax; Secure` cookie, CSRF rejects untrusted `Origin`, and `tablepilot_runtime` blocks cross-outlet access (`403`).
- [ ] **Two-Host Live Sync:** Open two independent browsers/tablets on the same outlet; verify edit, check-in, and reassignment converge cleanly and stale actions return `409 RESERVATION_VERSION_CONFLICT`.
- [ ] **Mobile & Tablet Check:** Verify `360×800`, `390×844` mobile reservation cards have zero horizontal overflow, plus `768×1024` / `1024×768` physical tablet test on venue Wi-Fi & 4G fallback.
- [ ] **Monitoring & Alerting:** Verify Cloud Run request latency/5xx alerts, worker tick health, and Supabase connection pooler utilization.
- [ ] **Rollback Plan:** Pin prior Cloud Run revision (`tablepilot-api` / `tablepilot-worker`), prior Vercel deployment URL, and keep `012`/`013` downgrade scripts tested (`tablepilot_test` round-trip verified).
