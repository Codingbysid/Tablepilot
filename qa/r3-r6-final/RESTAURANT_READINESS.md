# TablePilot AI — Restaurant Readiness (`integration/r1-r6-final`)

## Verdict: CONDITIONAL GO for a controlled staging pilot. Not a production restaurant cutover.

R1–R6 now form one linear implementation on `integration/r1-r6-final`. Local PostgreSQL, pytest, Playwright, and a BLR-03 dinner simulation support host, waitlist, reservation, builder, server, cleaner, and manager workflows. Production restaurant use still needs real staff auth, live partner credentials, device QA, and capacity tuning.

## Ready on local/staging demo data

- 40-table / 150-seat BLR-03 live floor, walk-in calculator, waitlist offer/ack, reservation list and 15-minute timeline.
- Table lifecycle: occupied reset blocked; guests left → cleaning → ready; cleaner can reset.
- Floor-plan builder with draft save, publish preview, and reset restoring the published layout.
- Server mobile workspace scoped to MAIN for the default BLR-03 server login.
- Manager staff transfer persisted and visible to the transferred server.
- Tenant isolation across BLR-01 / BLR-02 / BLR-03, including RLS.
- Connection loss disables writes and recovers on retry.

## Must complete before live restaurant production

1. Replace demo login with real staff authentication. Production already disables demo login/clock.
2. Verify live WhatsApp, Gemini, and aggregator credentials outside fake adapters.
3. Run physical tablet/phone and screen-reader QA.
4. Load-test multi-instance Cloud Run + managed Postgres; local p95 is still above 250 ms.
5. Seed or intentionally omit captain accounts; the role is implemented but not demo-loginable.
6. Keep the background worker running so holds/offers expire without a demo-clock advance.

## Evidence boundary

Independently executed: local migrations, pytest, Playwright, browser walkthrough, load, recovery, dinner simulation.  
Simulated: demo clock dinner service, fake WhatsApp/aggregators, Playwright 503 recovery.  
Unverified: live partner networks, physical devices, multi-replica SSE, production traffic.
