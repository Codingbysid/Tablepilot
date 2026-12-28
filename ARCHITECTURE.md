# TablePilot AI · Architecture and engineering contracts

**Draft 0.1 · Proposed system · 26 December 2026 · R7 migration head `009_r7_restaurant_intelligence`**  
Read the [PRD](PRD.md) for policy and [README](README.md) for implementation order. This design prioritizes one correctness property. Every channel must consult the same committed outlet inventory before making a promise.

## 1. System boundaries

Use a modular monolith, one shared relational database and a background worker from the same codebase. Keep the pilot runnable locally. Separate tenants logically. Start with managed infrastructure only when deploying.

R7 keeps that architecture. Operational wait and seating decisions are computed by `operational_decisions` / `decision_service` and reused by floor, waitlist, walk-in preview and recommendations. Forecast buckets carry current occupancy forward. Staff password credentials, invitations and onboarding progress live in migration `009`. SSE remains database-backed with LISTEN/NOTIFY; Redis was not added.

```mermaid
flowchart TD
  Guest["Mobile booking and queue"] --> API["FastAPI command and query API"]
  Team["Floor and owner web app"] --> API
  Channel["Optional voice and chat adapters"] --> API
  API --> Plan["Capacity and seating rules"]
  Plan --> DB[("PostgreSQL")]
  API --> DB
  DB --> Jobs["Outbox and forecast worker"]
  Jobs --> Notify["Optional delivery providers"]
  Jobs --> Stream["Outlet and guest updates"]
  Stream --> Team
  Stream --> Guest
```

| Layer | Proposed choice | Boundary |
| --- | --- | --- |
| Web | Next.js, TypeScript, responsive components, SVG floor and semantic list | Same state for map and list. No client-side authority over slots. |
| API | Python, FastAPI, typed request/response models, SQLAlchemy and Alembic | Authenticate, authorize, validate, call domain service, commit, then respond. |
| Store | PostgreSQL, locally via Compose and optionally Supabase in production | Own inventory, visits, audit events, idempotency, reports and durable jobs. |
| Live view | Server-sent events (SSE) with snapshot recovery and polling fallback | Send revision hints. Fetch authorized data. Redis is optional for fan-out at scale. |
| Intelligence | Pure Python baseline, optional OR-Tools and later learned predictors | Produce candidate assignments, explanations and estimates. All writes pass through the same rules. |
| Hosting | Containerized API and worker, optional Cloud Run and scheduled jobs, static assets via CDN | Choose nearby regions after measuring latency. Use a continuously running worker or reliable scheduler for due jobs. |

No direct browser writes to operational tables. No mandatory model, vector database, Kubernetes cluster, message broker or paid telephony for P0. One outlet can run normal service when every optional adapter is disabled.

## 2. Proposed repository layout

| Path | Responsibility |
| --- | --- |
| `apps/web/` | Guest, floor, server, editor and owner routes. Shared accessibility primitives and generated API types. |
| `apps/api/app/domain/` | Pure time, capacity, queue, workload, forecast and reporting rules with an injectable clock. |
| `apps/api/app/services/` | Transactional commands, queries, authorization, conflict handling and idempotency. |
| `apps/api/app/adapters/` | Database, identity, CSV, event stream, external provider interfaces and fakes. |
| `apps/api/app/worker/` | Expiry, outbox delivery, reconciliation, forecasts and aggregates. |
| `apps/api/migrations/` | Schema, constraints, indexes, row policies and reversible migration notes. |
| `tests/` | Shared fixtures, database races, browser flows, simulations, load profiles and evidence. |
| `infra/` | Local Compose, deployment definitions, health checks, restore and rollback procedures. |

## 3. Data model

Use opaque IDs. Every outlet-owned row carries an outlet ID. Use composite foreign keys on outlet ID and local ID so cross-outlet joins cannot create relationships. Resolve organization access via the outlet. Store money as integer paise plus currency, timestamps as UTC instants and service dates in the outlet's time zone. Boundaries are half-open intervals [start, end). Represent overnight service by its opening date. Use server time in production and a controllable clock only in test/demo builds.

| Relation group | Essential fields and constraints |
| --- | --- |
| organizations, outlets, memberships | Organization, outlet, timezone, currency, member, role, optional section scope, active status. Unique active membership per user and outlet. |
| policies, services, floor_versions | Effective date, hours, grace, reset, meal duration, limits, publication status, policy snapshot and immutable version. |
| sections, tables, combination_members | Stable physical IDs, floor version, coordinates, capacity, section, verified feature flags and approved member sets with effective capacity. |
| bookings | Source, unique external reference per outlet and provider where present, party size, scheduled time, status, hold expiry, required features, preferences, policy snapshot, private contact reference, version. |
| queue_entries, offers | Join time, party size, constraints, state, skip reasons, estimated range and as-of time, offer expiry and acknowledgement. One live offer per entry. |
| claims | One planned time range per physical table per hold, booking, offer, walk-in plan or closure. Group all components under one allocation ID. |
| visits, table_sessions | One visit per seated booking or queue entry, actual covers, section at seating, meal stage, actual arrival, seated and departure timestamps. Each physical table session records occupation through reset. |
| roster, workload_snapshots | Per-section shift assignment, minimum coverage, calibrated workload budget, expected arrivals, proposed moves and decisions. |
| checks, imports | Visit ID, source and bill ID, finalized net amount, revision, refunded amount, service date, status and import result. Unique source bill per outlet. |
| contacts, guest_grants | Restricted contact data separate from operations, token digest, scope, expiry and revocation. |
| outlet_state, commands, events, outbox | Revision counter, idempotency result, durable audit trail, deduplicated delivery jobs, attempts and next run. |
| predictions, recommendations | Input cutoff and revision, model/rule version, range, candidates, explanation codes, selected action, override reason and eventual outcome. |

### Two independent forms of availability

A planned claim reserves capacity for a bounded interval. A physical session records actual use. They answer different questions. An overrun can coexist with an upcoming reservation in these separate records. It must never result in two physically seated parties on one table.

Illustrative PostgreSQL constraints for the migration. Install `btree_gist` in the target database first or provision it through the database administrator.

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE claims (
    outlet_id uuid NOT NULL,
    allocation_id uuid NOT NULL,
    table_id uuid NOT NULL,
    window_utc tstzrange NOT NULL,
    active boolean NOT NULL DEFAULT true,
    PRIMARY KEY (outlet_id, allocation_id, table_id),
    CHECK (NOT isempty(window_utc) AND lower_inc(window_utc)
           AND NOT upper_inc(window_utc)
           AND NOT lower_inf(window_utc) AND NOT upper_inf(window_utc)),
    EXCLUDE USING gist (
        outlet_id WITH =, table_id WITH =, window_utc WITH &&
    ) WHERE (active)
);

CREATE UNIQUE INDEX one_live_session_per_table
ON table_sessions (outlet_id, table_id)
WHERE reset_at IS NULL;
```

The example assumes `table_sessions` already exists. Add composite references to the stable table registry and allocation owner in the full migration. Keep one live allocation per demand item. Create a new allocation ID when reassigning. End the previous one inside the same transaction. Never rely on an expiry timestamp alone to deactivate a row in a constraint.

## 4. Lifecycle and transaction rules

| Entity | Allowed paths | Guard |
| --- | --- | --- |
| Booking | HELD → CONFIRMED → CHECKED_IN → SEATED → COMPLETED | HELD can expire or be released. CONFIRMED can be cancelled or marked NO_SHOW after grace by staff. CHECKED_IN can leave unseated with reason. No background no-show release. |
| Queue | WAITING → OFFERED → SEATED → COMPLETED | Store acknowledgement separately. Expiry moves to REVIEW. Host requeues with original timestamp or closes as LEFT. Guests can leave before seating. |
| Physical table | READY → OCCUPIED → CLEANING → READY | Payment updates meal stage only. Reset closes the session. Switching tables leaves the original cleaning. A planned closure is an overlay. |
| External commitment | RECEIVED → MATCHED or NEEDS_REVIEW | Unmatched conflicts alert staff and pause new confirmations for the affected interval until resolved. |

**All capacity writers follow one transaction protocol**, including workers, floor publication, provider events and manager actions.

1. Validate the authenticated actor or guest grant and scope. Require an idempotency key on commands. Normalize payload and compute a fingerprint including outlet, actor scope, operation, target and expected entity version.
2. Begin a database transaction. Set transaction-local tenant context. Lock the outlet state row with `SELECT ... FOR UPDATE`. This intentionally serializes short inventory writes per outlet while independent outlets proceed concurrently. Recheck authorization and read the server clock after the lock.
3. Replay the stored result for a matching key and fingerprint. A changed payload with the same key returns `409 KEY_REUSED`. Scope uniqueness to outlet, actor and operation. Do not cache raw bearer links or personal data in the command table. A replay must still check access.
4. Sweep due holds and offers for this outlet and release associated claims. A periodic worker also performs this sweep. Treat equality with the deadline as expired. Persist expiry events even when the requested action is rejected. Use a savepoint around the requested mutation so rolling it back preserves the sweep.
5. Re-read affected records and enforce expected versions. Check service hours, features, combinations, conflicts, closures, unresolved cases and physical state. A stale recommendation triggers fresh evaluation. Reject stale edits with updated options.
6. Write every affected claim, session, demand state and audit event atomically. On conflict roll back the attempted change to the savepoint, keep the original booking, return a typed conflict and commit any sweep. Increment the outlet revision on each changed transaction. Save the command result and outbox work alongside the change.
7. Commit before returning success. Perform provider calls, model inference and long searches outside the lock. Retry transient serialization failures with a bounded budget and the same key. After an ambiguous timeout, query the committed result before retrying.

**Special cases**

- Changing a booking replaces claims only after finding a feasible candidate excluding the booking's own claims. If replacement fails, the original remains protected. Never implement edits as cancel followed by create.
- A queue offer protects the entire possible occupancy from now through the offer deadline plus dining and reset. On seating, replace the offer with the actual planned interval. A scheduled party arriving late needs revalidation for the shifted end time. Early seating must cover the earlier start.
- At departure retain protection through cleaning. On early reset release the remaining visit claim. On overrun keep the session open, flag conflicting future reservations and exclude the table from near-term sale pending a reliable resolution. Never shorten another party's booking to fit.
- Physical seat and move commands require READY destination tables. For moves lock and validate both sets, preserve source cleaning records and assign the new set together. Queue skips and overrides require reason codes.
- A future closure must pass the same overlap checks. For an emergency outage record the physical hazard immediately, block sale, flag impacted claims and require explicit reassignment or guest contact. Never erase existing promises.

## 5. Capacity and intelligence

### P0 planner

Build a pure function over a revisioned snapshot. The same inputs and clock must yield the same ordered choices.

```text
For each single table and each manager-approved combination
  Reject if capacity, verified requirements or service hours fail
  Reject if a component is closed, blocked or overlaps a protected claim
  For immediate seating, require every component physically ready
  For future use, reject unresolved overruns and respect planned reset buffers
  Rank feasible sets by preference misses, unused seats, number of joins,
    projected section overload, then stable table IDs
Return feasible choices, rejection reasons and the source revision
```

First select the eligible party in PRD order, then rank their table options. The queue engine never ranks guests by profitability. If a manager approves a different safe choice, record why. P1 may use bounded search to move future internal assignments as a group while preserving every time and requirement. On timeout use the deterministic result. If it finds no feasible plan, return alternatives or review.

For BLR-01 at 19:30, a new walk-in needs [19:30, 20:55). T1 is too small. T2 and T4 overlap protected claims. T3 is occupied. Forecasts can suggest waiting for T3 but cannot issue an offer. At 19:50 a five-minute offer needs protection until 21:20. Seating at 19:52 sets the planned end to 21:17.

### Wait estimates

Start with the venue's duration and reset assumptions. For each occupied table estimate earliest and latest plausible ready times from elapsed time and observed stage. Simulate two timelines, reserving known bookings first and placing earlier eligible queue entries into compatible windows. Return a range only if both scenarios produce feasible times. If a stage estimate passes without progress, flag uncertainty and request a host update. Never display negative waits or treat a bill as a reset. Recompute on events and at least once a minute during service. Seed the BLR-01 stage estimate explicitly for reproducibility.

### Forecasting and staffing

For each 15-minute bucket, count upcoming confirmed covers once, excluding checked-in parties already counted on the floor. Add median walk-in covers from the last eight comparable prior weekdays for the same section and bucket. Require at least four complete observations. Otherwise label the view booked-only. Project departures, carry occupied tables forward and simulate seating under capacity. Show unmet demand separately. Record prediction time and forecast horizon.

Use configurable workload points. For the initial fixture count 3 per newly seated or arriving party, 2 per ordering party and 1 per dining, finishing or resetting party. Assign one stage per party per bucket. Divide by a configurable points-per-server budget, round up and enforce minimum staffing. Offer moves only from surplus sections with eligible staff on shift. Recalculate the source after each proposed move. For example, 24 points at 6 points per server requires 4 servers. With 2 present and 1 donor, advise one move and show one uncovered position.

Evaluate learned turn-time and arrival models on later shifts using only features available at prediction time. Track median absolute error, interval coverage, sample size and worst section. Compare with the baseline and prior saved predictions. Never allow estimates to relax a protected claim. Keep the baseline available through a feature flag.

### Reporting definitions

- Use the service opening date and the actual seated section for visit attribution. Count a moved party once. For section occupancy, split physical session time across sections and clip at shift boundaries.
- Available seat-hours equal physical seat count times open hours less actual closures. Count joined tables once each. Utilization equals occupied guest-hours divided by available seat-hours. Cleaning and unused seats stay out of the numerator. Flag inconsistent records instead of silently clamping metrics.
- Sum finalized sales after discounts, excluding tax and tips, less recorded refunds. Keep one current revision per source bill. Correct older shifts when a refund arrives. Require all bills for a visit to be finalized before counting it as matched. Average spend uses matched covers only.
- CSV fields are `outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized`. Preview rejects unknown visits, mismatched outlets, invalid amounts and conflicting duplicate revisions. A repeated identical revision is a no-op. Recompute totals from canonical checks. Missing data is unavailable. A partial numerator is labelled partial. Zero denominators show unavailable.

## 6. HTTP and event contract

Prefix routes with `/v1`. Public outlet slugs resolve to server-owned IDs. Use JSON, ISO 8601 instants with offsets, stable error codes, correlation IDs and explicit pagination. Use private guest sessions scoped to one resource after exchanging the management link. Require `Idempotency-Key` on business commands and `If-Match` on versioned edits.

| Surface | Method and path | Contract |
| --- | --- | --- |
| Guest | GET /public/{slug}/availability | Local date, party size, requirements and preferences in. Return candidate times and expiry policy, no internal table IDs. |
| Guest | POST /public/{slug}/holds | Revalidate, claim capacity and establish private session. Return hold ID, expiry, local summary and version. |
| Guest | POST /holds/{id}/confirm | Check ownership, contact and still-active hold. Return reference and management access only after commit. |
| Guest | GET or PATCH /bookings/{id}, POST /bookings/{id}/cancel | Read, atomic change or cancel under guest grant or staff authorization. |
| Guest | POST /public/{slug}/queue, GET /queue/{id}, POST /queue/{id}/actions | Join, read range or acknowledge/leave. No other party details. |
| Team | GET /outlets/{id}/floor, GET /outlets/{id}/recommendations | Snapshot, revision, risks, candidates, explanations and projected timeline. |
| Team | POST /outlets/{id}/actions | Typed actions for staff booking, check-in, no-show, offer, seat, move, stage, departure, reset, queue review and exception. |
| Manager | PUT /outlets/{id}/floor-draft, POST /outlets/{id}/publish | Validate topology and policy changes against outstanding claims. |
| Owner or manager | GET /outlets/{id}/reports, GET /outlets/{id}/forecast | Authorized metrics, coverage, workload and as-of times. |
| Manager | POST /outlets/{id}/imports, POST /outlets/{id}/roster | Preview or commit validated bills and update staffing. |
| Live | GET /outlets/{id}/events or GET /guest/events | Authenticated, scoped SSE. Re-fetch after a gap, restart or permission change. |

Example recommendation at the reference instant, before T3 resets.

```json
{
  "outlet": "BLR-01",
  "revision": 41,
  "as_of": "2027-01-09T19:30:00+05:30",
  "action": "WAIT",
  "range_minutes": [15, 25],
  "reasons": ["T1_TOO_SMALL", "T2_PROTECTED", "T3_OCCUPIED", "T4_PROTECTED"],
  "next_review_at": "2027-01-09T19:31:00+05:30"
}
```

Staff-only example. Guest responses omit table identifiers. Use 401 for missing identity, 403 for a forbidden action, 404 for inaccessible resources, 409 for inventory or version conflicts, 410 for expired holds, 422 for invalid data, 429 for rate limits and 503 for unavailable authoritative state. A failure never implies success.

## 7. Operational controls and failure recovery

- Verify membership and object scope on every query, stream, export and job. Use tenant-scoped database policies with a restricted runtime role and transaction-local context. Test pooled connections with alternating tenants. Keep administrative database credentials outside the web app.
- Issue high-entropy, expiring management grants. Exchange them using a server endpoint, remove link secrets from navigation and logs, use secure session cookies and enforce origin checks on mutations. Rate-limit holds and grant attempts. Revoke obsolete grants and require verified recovery. Never place contact details in analytics, model prompts by default or stream payloads.
- Separate contact records and service notes. Proposed pilot defaults are deletion of service notes after service and contact removal 30 days after completion unless needed for a documented purpose. Configure retention and deletion jobs before live use. Limit exports and audit access. Keep synthetic data isolated.
- Record event ID, outlet, revision, actor, source, action, entity, time and redacted reason. Stream only hints after commit. Deliver outbox jobs at least once with unique delivery keys, bounded retries and a review queue. Recheck current state before sending an old reminder. Reconcile ambiguous provider responses before resending.
- The AI adapter can call only typed availability and command tools under the caller's scope. Treat model outputs as untrusted. Require explicit read-back confirmation, grant checks and normal inventory validation. The provider cannot use arbitrary SQL, issue staff overrides or fabricate references.
- On lost live connection poll every 10 seconds, show freshness and disable inventory changes when authoritative state is unavailable. When offline use the PRD manual process. After reconnect fetch a fresh snapshot and resolve ambiguous commands by key. Do not replay offline seats blindly.

## 8. Deployment, performance and verification

Use separate local, staging and pilot databases, identities and provider accounts. Apply migrations in staging against both an empty database and a prior schema with active promises. Test restoring a backup before inviting guests. Roll back application versions using backward-compatible migrations. Pause new sales per outlet during inventory incidents. Restore and reconcile external promises before reopening.

**Proposed pilot targets.** On a local or staging reference profile of 3 outlets, 40 tables each, 12 active staff sessions and 100 guest sessions total, sustain 20 reads/s and 5 writes/s for 15 minutes. Target p95 reads under 500 ms, p95 writes under 1 second and p95 committed-to-visible floor changes under 2 seconds while connected. Capture environment, data size, errors and percentiles. Separately race 50 requests for one slot with distinct keys. Exactly one hold may succeed. Measure contention before changing lock granularity.

**Scale experiment, not a launch claim.** Seed 1,000 isolated outlets, replay staggered and synchronized dinner peaks, include hot outlets and reconnect storms, and report database lock wait, connections, fan-out lag, queue age, egress, provider minutes and cost per outlet. Keep forecasts, imports and expensive solvers off the transaction path. Introduce sharding or dedicated fan-out infrastructure only after measuring a bottleneck.

**Operational signals.** Alert on any inconsistent session, overlap attempt escaping validation, unresolved external booking, excessive outbox age, backup failure or unusual override volume. Correlate requests by non-personal IDs. Capture evidence using the [audit checklist](README.md). No production readiness claim follows from passing a synthetic demo.
