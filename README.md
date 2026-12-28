# TablePilot AI

An AI-assisted restaurant floor manager for busy dining rooms. It helps guests reserve and track a table, hosts protect upcoming reservations while seating walk-ins, and owners plan staffing using demand and sales data.

**Status · Milestones M1–M5 (Revised) + R1–R6 Complete · R7 restaurant intelligence local verification PARTIAL · Draft 0.1 · 27 December 2026**  
TablePilot AI is a working name. Milestones M1–M3 (core booking integrity, live floor, QR waitlist, owner intelligence, P0 audit), M4 (WhatsApp Cloud API + Gemini receptionist + I03 evaluation gate), M5 Revised (Swiggy Dineout, Zomato, District ingestion & conflict reconciliation), R3 (workspace redesign + `BLR-03` 40-table fixture), R4 (walk-ins, waitlist & 15-min timeline), R5 (interactive SVG floor-plan builder, migration `007_r5_floor_builder`), and R6 (mobile-first server PWA, deduplicated `service_tasks`, extended meal stages, low-light dark theme, `en`/`hi`/`kn` i18n, live manager staff coordination & claim-based section-order-independent workload attribution, migration `008_r6_server_workspace`) remain the verified R6.1 baseline. R7 adds shared operational wait/seating decisions, compatible FIFO, occupancy-carrying forecasts, staff password auth/onboarding and migration `009_r7_restaurant_intelligence`. Local R7 evidence is **PARTIAL**: see [qa/r7/EXECUTIVE_SUMMARY.md](qa/r7/EXECUTIVE_SUMMARY.md) and canonical counts in [qa/r7/TEST_RESULTS.csv](qa/r7/TEST_RESULTS.csv). GitHub Actions workflow is deferred pending `workflow` OAuth scope; voice remains deferred; live Meta Cloud / partner aggregator APIs remain simulated/unverified until real partner credentials are connected.

## Live staging URLs

| Surface | URL |
| --- | --- |
| Web (Vercel Production) | https://tablepilot-web.vercel.app |
| API (Cloud Run, `asia-south1`) | https://tablepilot-api-r3v7dzt2ja-el.a.run.app |
| API health | https://tablepilot-api-r3v7dzt2ja-el.a.run.app/v1/health |
| Worker | Cloud Run worker pool `tablepilot-worker` (`asia-south1`) |

Staging uses Supabase Postgres in Mumbai, `APP_ENV=staging`, and seeded `BLR-01` / `BLR-02` demo fixtures. Server secrets stay on Cloud Run. The browser talks to same-origin `/api/v1`; Vercel proxies that path to Cloud Run with server-only `API_PROXY_TARGET`. `NEXT_PUBLIC_API_URL` is `/api/v1` so staff cookies stay first-party.

## Start here

Put all three files side by side at the repository root. Attach them together when starting a Gemini session.

| File | Use |
| --- | --- |
| [PRD.md](PRD.md) | User journeys, scope, priority rules, operating defaults, pilot metrics and stable acceptance IDs |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Data model, transactions, capacity checks, forecasting, APIs and recovery |
| [README.md](README.md) | Build sequence, prompts, demo fixture and audit evidence |

Product behaviour comes from the PRD. Technical implementation follows the architecture. The defaults are proposed decisions for a Bengaluru pilot. If documents disagree, identify the specific conflict, protect existing bookings and tenant isolation, and document the resolution in the same change. Never quietly weaken a test to match a bug.

## First prompt for Gemini

Copy the following block after attaching the three files or opening the repository.

```text
You are the lead engineer for TablePilot AI. Read README.md, PRD.md and ARCHITECTURE.md in full. Inspect the existing repository and preserve unrelated work. Summarize the product, the capacity invariants and the current implementation in at most 10 bullets.

Implement milestone M1 end to end now. If you have repository access, create and edit the files and run the checks. If this is a chat-only session, supply complete files with exact paths, ordered commands and tests, and explicitly mark checks you could not execute. Do not stop at a plan or UI mockup.

Use the proposed stack unless the repository already has a compatible equivalent. Build a real PostgreSQL-backed vertical slice with a synthetic outlet, staff authorization, a guest availability and hold flow, booking confirmation, private management, atomic change and cancellation, and the second-outlet isolation tests. Demonstrate the final-table race using concurrent database connections. Use fake external adapters and an injectable demo clock. Keep the local path independent of paid keys. Do not send messages, deploy, contact restaurants or modify production data.

Keep the PRD acceptance IDs stable. Never let a model, cached result or frontend decide inventory. Use one transaction protocol across channels. Maintain docs/TRACEABILITY.md and docs/DECISIONS.md. Update this README with exact verified setup commands and implementation status while preserving the audit checklist and handoff prompts.

At the end, report the changed paths, commands executed, pass/fail counts, remaining gaps and next milestone. Distinguish completed, simulated, untested and blocked work. Do not claim a gate passed without evidence. Stop after M1 with a runnable, reviewable increment.
```

## Milestones and exit criteria

| Step | Deliverable | Gate to advance |
| --- | --- | --- |
| M1 · Booking integrity | Local web, API, Postgres, migrations, roles, two outlets, synthetic seed, direct booking and management | C01–C03 and booking portion of C05. Concurrent holds, expiry, idempotency, failed edits and tenant tests pass on PostgreSQL. |
| M2 · Live dinner service | Floor editor, service view, server list, phone bookings, QR waitlist, live updates, protected seating and incident handling | C04, remaining C05 and F01–F08. Run both BLR-01 branches below in two browsers. |
| M3 · Operations and pilot | Shift metrics, bill import, demand baseline, workload recommendations, accessibility, recovery and performance checks | O01–O04 and all P0 checks. Produce the pilot readiness report before real guests. |
| M4 · Optional channels | Consent-aware messaging, POS adapter, stored predictions, model evaluation and cost controls | I02–I03. Test provider retries, stale forecasts and fallback. Validate each live adapter separately before enabling it. |
| M5 · Optional voice | Multilingual call intake, explicit read-back and human handoff | I01. Demonstrate ambiguous dates, interruptions, caller changes, capacity races, transfer failure and usage limits. |

M1 seeds the bookings and table identities. M2 adds occupied sessions, queue controls and the demo clock. Run steps 1–7 at M2 using recorded events for the wait checks, then repeat at M3 using the owner report. The supervised pilot requires M3. M4 and M5 can remain disabled. A simulated provider is not evidence of a live integration.

## Local development contract

M1 should introduce the following targets or document verified equivalents. **These commands do not exist in the specification-only handoff.** Use one lockfile per dependency ecosystem, a pinned runtime manifest, a redacted example environment file and a reproducible database seed.

| Proposed command | Expected outcome |
| --- | --- |
| `make setup` | Check prerequisites, install locked dependencies and prepare a local environment without real secrets. |
| `make up` | Start PostgreSQL, API, worker and web app with health checks. |
| `make migrate` | Apply pending migrations against the selected local database. |
| `make seed-demo` | Seed BLR-01 and BLR-02 idempotently. Refuse production targets. |
| `make test` | Run domain, API, real database integration, race and isolation tests. |
| `make e2e` | Run browser flows and retain failure traces with synthetic data. |
| `make check` | Run formatting, linting, type checks, tests and production build. |
| `make down` | Stop local services without dropping volumes. |

Suggested environment keys are `APP_ENV`, `DATABASE_URL`, `TEST_DATABASE_URL`, `PUBLIC_APP_URL`, `SESSION_SECRET`, `PROVIDER_MODE` and `LOG_LEVEL`. Keep server secrets out of client bundles. Use fake providers locally. Derive user roles from verified server identity. Demo authentication and time controls must be unavailable in production builds.

## The reference demo

Use two browser sessions, one guest and one host. Use an owner session for the report. Freeze the demo clock at **19:30 IST on Saturday 9 January 2027**. Seed exactly the [PRD reference service](PRD.md) and a second isolated outlet BLR-02 with the same table labels. Use independent fixture resets for each branch.

1. Show T1 with two seats, T2 ready but reserved for a step-free party at 20:00, T3 occupied and T4 reserved for six at 19:45. T2 is the only verified step-free table.
2. Scan the outlet QR as a party of four. Verify a 15–25 minute range, the host's explanation and no ready notification. Attempt to seat the party at T2. Verify rejection and unchanged inventory.
3. At 19:40 record T3 departure. Check that it remains unavailable during cleaning. At 19:45 check in and seat the T4 booking.
4. At 19:50 reset T3 and issue a five-minute offer. Acknowledge it as the guest. At 19:52 seat the party. Verify both views update and the offer cannot be reused.
5. At 20:00 check in and seat the T2 booking. In the report verify 22 minutes of walk-in waiting and zero delay for the step-free booking.
6. Replay from the original fixture with T3 still occupied at 19:55. Verify updated uncertainty, the host alert and the protected T2 booking. No offer should have been issued.
7. In BLR-02 verify no BLR-01 names, events, floor changes, reports or queue entries appear. Attempt direct access by ID as well as navigation.

## Audit checklist

Each row needs an automated test, a reproducible manual procedure or both. Save the test path, run command, result and evidence next to its PRD ID. These are planned checks. None has been run against an application yet.

| Check | Reproduction | Required outcome |
| --- | --- | --- |
| A01 · C01–C02 | Race 50 distinct requests for one compatible slot. Retry the winner with its original key, then change party size using that key. | One active hold, same result on replay, changed payload rejected. Expired confirmation fails and the slot is reclaimable. |
| A02 · C03 | Move a confirmed party to an unavailable time. Then perform a valid change and repeat the cancellation. | Original survives failed edit. Exactly one replacement claim group and one effective cancellation. |
| A03 · C04, F04 | Offer the same table from two host sessions, acknowledge once, advance five minutes without seating. | One live offer at most. Expiry frees claims and sets review. No automatic seating or lost queue history. |
| A04 · C05, F01 | Request step-free access with a conflicting preference. Try an unknown feature and a floor edit removing a protected table. | Required features win, unknowns go to staff, invalid publication fails. Service notes reach assigned staff only. |
| A05 · F02–F05 | Run the reference demo, race a phone entry with a web hold, try combined tables against a component booking and attempt a stale move. | No component overlap, stale write or premature reset. Explain every rejection. |
| A06 · F06–F08 | Overrun a planned reset, record late arrival, test no-show grace, disconnect and reconnect a host and revoke a server role. | The guest remains seated, future risk is visible, stale writes fail and unauthorized updates cease. |
| A07 · O01–O02 | Separate fixture with 10 visits and 7 finalized matched bills of ₹1,000 each. Reimport, then revise one bill with a ₹200 refund. | 70% partial coverage. ₹7,000 remains unchanged on retry, then becomes ₹6,800. Missing data never becomes zero. |
| A08 · O03–O04 | Test sparse history, then sufficient prior shifts. Set 24 workload points, budget 6, two assigned servers and one eligible donor. | Sparse view says booked-only. No future data leakage. Recommend one move and identify one remaining vacancy. |
| A09 · All P0 | Swap outlet IDs, links, stream scopes and export filters. Reuse a pooled connection under another tenant. | No data or metadata leaks. Rejected writes have no inventory effect. |
| A10 · All P0 | Test a 360 px guest screen, tablet floor, keyboard-only navigation, zoom and a screen reader. | Every critical action is reachable, labelled and understandable without relying on colour or dragging. |
| A11 · All P0 | Restart after commit before notification, restore a backup in isolation and run the architecture load profile. | No duplicate promises, verified recovery, recorded latency and error percentiles, no hidden failed checks. |
| A12 · I01–I03 | Replay a provider callback, block an opt-out, exhaust a usage cap, simulate uncertain speech and stale forecasts. | No duplicate delivery or invented reference. Staff handoff and baseline fallback remain available. |

### Evidence to keep for the final review

- `docs/TRACEABILITY.md` with one row per PRD ID, implementation paths, test IDs, status and evidence.
- `docs/DECISIONS.md` with dated assumptions, alternatives, affected IDs, rationale and unresolved questions.
- `qa/<date>/REPORT.md` with commit SHA, environment, migrations, checks, failures, reproducible steps, severity, known limitations and a go/no-go decision.
- Redacted test output, screenshots of the three roles, a short recording of both demo branches, load results and recovery notes. Never commit secrets, guest records or live contact information.

Treat double allocation, tenant exposure, silent booking loss and bypassed mandatory requirements as release blockers. An unavailable real provider may stay disabled. Label that integration unverified.

## Prompt for subsequent iterations

```text
Read the three root documents and the current traceability and decision logs. Inspect the latest commit and working tree. Reproduce the previous milestone's checks before changing behaviour. Continue with the next incomplete milestone, fixing any earlier failed gate first. Preserve the documented invariants and existing user changes. Add regression tests for every bug. Update evidence and mark skipped checks explicitly. Report the exact revision, what is working end to end, what remains simulated or blocked, and the next highest-risk test.
```

## Returning for audit

Provide the repository URL or source archive, exact branch and commit, local setup instructions, synthetic fixtures, evidence directory and optional staging URL. Provide demo access through a secure channel if needed. The audit should compare the implementation to the requirements, independently rerun important checks and separate product gaps from infrastructure or provider limitations.
