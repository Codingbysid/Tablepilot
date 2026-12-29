# TablePilot AI — Release Decision Checklist (R9)

## Automated Gate Criteria
- [x] Alembic migrations `001`–`013` round-trip verified locally with `FORCE ROW LEVEL SECURITY` and `claims` GiST exclusion intact.
- [x] Backend `ruff`, `mypy` (70 source files), and full `pytest` suite passing.
- [x] Frontend `eslint --max-warnings=0`, `tsc --noEmit`, `next build`, and full Chromium Playwright E2E passing.
- [x] Two-browser DOM-rendered sync latency p95 = **311 ms** (< 2,000 ms budget).
- [x] R8.2 reassignment solver latency = **0.65 ms** at 100 tables (< 50 ms budget).
- [x] Zero secrets committed; `WHATSAPP_MODE=fake` and `DEMO_CLOCK_ENABLED=false` in production.

## Known Limitations (Honest Disclosure)
- **Empirical Forecasting Cold Start:** `EMPIRICAL_SURVIVAL` activates only after `>= 20` completed visits per bucket; new venues default transparently to `DETERMINISTIC_RULES`.
- **WhatsApp Provider:** Running in `fake`/simulated mode until live Meta WhatsApp Business API template approval.
- **Aggregator Webhooks:** Swiggy Dineout, Zomato, and District remain simulated/sandboxed (`SIMULATED`).
- **Physical Device Audit:** Venue Wi-Fi, 4G failover, and physical iPad/Android tablet testing must be completed on-site during Shadow Mode.
- **Production Fixture Dates:** Seeded demo outlets (`BLR-01..03`) remain flagged `is_synthetic = true` and excluded from real pilot rollups.

## Go / No-Go Verdict Criteria
- **`STAGING_CANDIDATE`:** All automated gates green; awaiting first real venue Shadow Mode & physical device checks.
- **`CONTROLLED_PILOT_CANDIDATE`:** Ready for a **single supervised Bengaluru venue** starting in `SHADOW` mode (3 days) followed by `ASSISTED` mode, with `WHATSAPP_MODE=fake` and printed shift backup.
