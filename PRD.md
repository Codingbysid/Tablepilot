# TablePilot AI · Product requirements

**Draft 0.1 · 26 December 2026 · Bengaluru pilot · R7 local verification PARTIAL on 27 December 2026**  
TablePilot AI is a working name. This document defines proposed behaviour and success criteria. No customer results or deployed features are implied. [Architecture](ARCHITECTURE.md) defines implementation constraints. [README](README.md) gives the build order and audit procedure.

## 1. The decision that matters

At 7:30 pm a party of four walks in. A four-seat table is empty, but it is the only suitable table for an 8 pm booking. The host has seconds to decide. Show what can be seated safely, what must be protected, when the next option is likely, and why. If the forecast changes, update the party before they have to ask again.

R7 operational rule: every host, waitlist and guest status surface must show the same current decision for a party at the same snapshot. The original quoted wait remains historical. A free table is not Ready now unless queue priority, size, accessibility, holds, reservations, hours, cleaning and closures all allow seating.

**Pilot hypothesis.** Restaurants can reduce waits for guests who booked ahead without serving fewer diners per available seat-hour. The buyer is the outlet owner or general manager. The daily operator is the host. Guests should be able to use the service on a phone without installing an app.

Start with three proposed Bengaluru outlets that mix reservations and walk-ins. Choose venues where hosts can record arrivals and table resets reliably. First observe how bookings arrive and whether the manager honours confirmed bookings ahead of walk-ins. Record the venue's actual policy and distinguish discount vouchers from confirmed reservations.

## 2. Scope and release order

| Release | Customer | Staff | Owner |
| --- | --- | --- | --- |
| P0 · Supervised pilot | Direct web bookings, change/cancel, QR waitlist, live status | Floor editor and service view, manual phone entries, protected seating, wait ranges and alerts | Measured waits, covers, sales coverage, simple demand and section staffing outlook |
| P1 · After data collection | WhatsApp notifications and conversational booking | Learned turn times, richer wait predictions, approved POS integration | Forecast evaluation, scenario comparison and historical trends |
| P2 · Optional expansion | English, Kannada and Hindi calls with staff handoff | Channel reconciliation and assisted exceptions | Multi-outlet comparisons and shift planning |

P0 uses rule-based recommendations and historical baselines. No paid AI, messaging, marketplace or POS credentials are required for the demo. Staff can enter externally accepted bookings. Automated imports require a verified integration. The pilot excludes payments, deposits, menu ordering, payroll, staff surveillance, facial recognition and deliberate overbooking.

## 3. Who can do what

| Role | Rights within assigned outlet |
| --- | --- |
| Guest | Search public availability. Use a private link to view or act on one booking or queue entry. No guest directory or full floor access. |
| Server | View assigned section and active service instructions, update meal stage, mark departed or reset. No guest contact list or sales exports. |
| Host | Manage bookings, check in parties, run the queue, seat and move parties, enter phone bookings and request manager help. |
| Manager | Host rights plus floor configuration, closures, service policy, staffing assignments, exceptions and sales reconciliation. |
| Owner | Manager rights plus team access, outlet reports, exports and integration settings for authorized outlets. |

## 4. Product requirements and acceptance criteria

Each ID is stable. Link tests and evidence to these IDs even if the screen names change.

### Customer journey

| ID | Requirement | Acceptance example |
| --- | --- | --- |
| C01 | Show local opening hours, party size, date, time, required features, optional preferences and nearby alternatives. | Closed hours and blocked tables disappear. A requirement with no verified match offers staff help. A preference may be relaxed with clear disclosure. |
| C02 | Let a guest select a slot, review the details and confirm online. Collect a display name and one contact method. Show the hold countdown and service policy. | Two guests race for the final table. Only one can confirm. The other sees fresh alternatives. A success screen contains local time, party size, reference and a private management link. |
| C03 | Let the guest change party size, time or requirements and cancel before check-in. | A failed change keeps the original booking intact. Successful changes replace it once. A second cancellation is harmless. After check-in, direct changes to the host. |
| C04 | Let a walk-in scan an outlet QR, join remotely while nearby, view their range and last refresh, leave or acknowledge a ready table. | A guest sees only their own status. If capacity changes, the estimate updates. Acknowledgement does not mark the party seated. No table is promised before an offer. |
| C05 | Present access needs, seating preferences and service notes separately. | A verified step-free route is mandatory when requested. A rooftop preference never overrides it. Allergy notes require staff acknowledgement and the app never guarantees food safety. |

In the pilot, show a saveable private link immediately. Explain that the page must remain available for live updates if notifications are off. Do not claim a message was delivered unless the provider confirms it. Provide a staffed contact option for link loss or exceptional requests.

### Host and floor operations

| ID | Requirement | Acceptance example |
| --- | --- | --- |
| F01 | Managers configure sections, coordinates, seats, verified features, approved combinations, closures, server assignments and service hours. Draft changes require publication. | The editor rejects duplicate labels within a floor, invalid combinations and publication that would strand a future booking. Tables can also be edited via a keyboard-accessible list. |
| F02 | Show an interactive floor and equivalent list with occupancy, stage, elapsed time, next commitment and last sync. Include a time slider for the next 90 minutes. | The same empty table can read “Ready now · protected at 8 pm”. Selecting it explains which actions are safe. Forecast views are labelled and read-only. |
| F03 | Accept web, staff-entered phone and walk-in parties through the same capacity rules. | A phone request cannot bypass an active web hold. An already-promised external booking that conflicts becomes a visible reconciliation case, never a silent second confirmation. |
| F04 | Recommend a compatible table or a wait with a short reason and a safe alternative. | A four-person walk-in cannot consume a protected table. When a different table resets, the next eligible party can be offered that table. The host must confirm physical seating. |
| F05 | Record check-in, seating, meal stage, departure, cleaning and reset with minimal taps. Allow safe moves. | Payment alone never makes a table ready. Moving a party claims its new table and leaves the old one cleaning. A second host immediately sees the change. |
| F06 | Surface late arrivals, likely overruns, stale recommendations, expiring offers, unresolved requirements and lost sync. | Alerts identify the affected table, deadline and next action. A delay prompts reassignment or guest contact. It never evicts diners or silently cancels a reservation. |
| F07 | Support manager review, alternative safe assignments, queue exceptions with reasons and manual service during outages. | An exception records actor, reason, prior recommendation and result. No override bypasses capacity, access requirements or another active commitment. |
| F08 | Give a server a section list with arrivals, active service notes and meal-stage controls. | The server sees a pending service acknowledgement and can complete it. Another outlet's parties never appear in any view. |

### Owner and manager intelligence

| ID | Requirement | Acceptance example |
| --- | --- | --- |
| O01 | Filter by outlet, service date, shift and section. Show booked vs walk-in covers, cancellations, no-shows, abandoned waits, seat utilization and wait distribution. | Every tile shows its denominator or count, local reporting period and data freshness. Drill-down identifies missing events. |
| O02 | Accept finalized bill totals manually or by validated CSV in P0. Show net sales, average per matched cover and sales per available seat-hour with coverage. | A repeated import cannot double revenue. Seven matched visits out of ten show 70% coverage and partial sales. A missing feed shows unavailable, never zero sales. |
| O03 | Forecast arrivals and occupancy by section in 15-minute buckets for the next 90 minutes and provide a next-shift preview. | Distinguish booked demand from expected walk-ins. Sparse history shows a booked-only view. Predicted demand can exceed capacity, while projected seated covers cannot. |
| O04 | Recommend staff movement using workload, meal stage, expected arrivals, minimum section coverage and available staff. | If the rooftop needs two servers and only one can leave another section, propose one move and flag one uncovered position. The manager decides. Log acceptance or dismissal. |

### Later channel requirements

**I01** · A conversational assistant must read back venue, local date, time, size and requirements before committing. Attach the same confirmation reference across channels. On unclear speech, unavailable capacity, sensitive requests or a request for a person, hand off with the captured context. Do not invent availability.

**I02** · Support opt-in WhatsApp confirmations, changes, reminders, ready notices and delay updates. Deduplicate callbacks and respect opt-outs. Set per-outlet usage caps for messages and voice. If exhausted, preserve web booking and manual phone handling.

**I03** · Measure predicted intervals against actual reset and seating times. Promote a learned model only after forward evaluation against the baseline. Revert automatically to the baseline when inputs are stale.

## 5. Operating rules

The following defaults are configurable pilot assumptions. Store the applied policy on each commitment. Changes affect new promises only.

| Decision | Default |
| --- | --- |
| Local time | Asia/Kolkata, INR, 15-minute online slots. Display the calendar date explicitly across midnight. |
| Capacity | One party per table or approved combination. No splitting across unrelated tables. No intentional overbooking. |
| Planning window | 75 minutes dining plus 10 minutes for reset, including walk-ins. Require the entire interval to fit inside service hours. |
| Online hold | 3 minutes from selection. Confirmation at or after expiry requires a fresh availability check and hold. |
| Arrival | Allow check-in 15 minutes early. After 10 minutes late flag for review. Only staff may explicitly release a no-show after grace. |
| Queue offer | Reserve compatible capacity for 5 minutes. Acknowledgement keeps the same deadline. At expiry release the offer and flag for host review before requeue or departure. |
| Booking window | Up to 30 days ahead. Unconfigured hours are closed. Oversized groups go to staff review. |

1. **Protect promises.** Reserve an actual feasible table set internally for every hold and confirmed booking. Show the guest a section or feature commitment only when guaranteed. Permit atomic reassignment to an equivalent set.
2. **Prioritize arrivals.** Among checked-in reservations due now, sort by promised time then check-in time. Then consider compatible walk-ins in join order. Early reservations may be seated early only if no due party or queued compatible party loses its place. Protect all future intervals throughout.
3. **Explain skips.** A smaller party can pass a larger one only when the larger party cannot use the available set. Show why. Alert the host after two skips or 30 minutes. Never use spend, demographics or predicted tips for priority.
4. **Separate prediction from permission.** A forecast may generate a warning or wait range. Only verified availability can support a booking. Only a physically ready table can be seated. Unknown reset time means “Host checking”, with a refresh timestamp.
5. **Handle overruns.** Keep the current party physically seated. Flag the next commitment at risk, stop further conflicting allocations, look for an equivalent alternative and prompt staff to update affected guests. Record actual delay.
6. **Handle outages.** Clearly mark stale views, disable uncertain writes, and show the last sync. Staff may keep a paper log. A manager reconciles it against the latest floor before normal service resumes.

## 6. Reference service for the demo and audit

Use synthetic fixture **BLR-01**, Saturday 9 January 2027, service 18:00–23:00 IST. At 19:30 a walk-in party of four joins. No combinations are approved.

| Table | Seats | Floor state at 19:30 | Commitment or estimate |
| --- | ---: | --- | --- |
| T1 | 2 | Ready | None |
| T2 | 4 | Ready, verified step-free | Confirmed step-free party of four at 20:00 |
| T3 | 4 | Occupied, dessert | Expected ready 19:50, range 19:45–19:55 |
| T4 | 6 | Ready | Confirmed party of six at 19:45 |

The host sees “Wait 15–25 min. T2 is needed at 20:00, T4 at 19:45. T3 is finishing dessert.” At 19:40 record departure from T3. At 19:50 mark it ready and have the host issue an offer. Seat the walk-in at 19:52. Check in and seat the step-free reservation at 20:00. Verify the walk-in wait is 22 minutes and the reservation delay is zero. Repeat with T3 still occupied at 19:55. The guest must see a revised estimate or host review, never a ready notice.

## 7. Pilot measurement and release criteria

Collect two comparable weeks of baseline service, then two weeks of assisted service. Pair by outlet, weekday and shift. Report sample sizes, missing records, holidays and large events. Extend observation when volumes are low. These are proposed targets, not evidence of impact.

| Measure | Definition | Proposed decision threshold |
| --- | --- | --- |
| On-time seating | Checked-in confirmed parties arriving by grace seated within 10 minutes of the later of scheduled time and check-in, divided by all such arrivals. Include unseated departures as failures. | At least 90% |
| Reservation delay | Nonnegative minutes from that later time to seating for eligible seated parties. Report median and p90. | Reduce p90 by 25% where baseline is positive |
| Throughput | Total covers seated divided by available seat-hours for the shift | No decline against comparable baseline |
| Walk-in abandonment | Unseated walk-in departures divided by joined walk-ins, excluding test records and duplicate entries | No increase |
| Safety and trust | Confirmed double allocations, cross-outlet exposure, unmet mandatory seating features | Zero. Stop automated confirmations on a capacity fault. |
| Adoption | Track suggestion acceptance, overrides and reasons. Interview hosts after each weekend. | Two outlets agree to continue on paid terms before expanding |

**Before real guests.** Complete every P0 scenario in the README, rehearse downtime and recovery, check venue details with the manager and confirm data retention, permissions and guest notices. Test the booking and floor flows with keyboard navigation, screen reader labels, text alongside colours, large touch controls and mobile widths down to 360 px. Do not launch a channel that has only been simulated.

**Open pilot decisions.** Confirm each outlet's booking sources and sync access, expected dining times by party size, actual reset practice, section workload limits, languages, support contact, bill definitions and willingness to pay. Record the answer and date before replacing a default.
