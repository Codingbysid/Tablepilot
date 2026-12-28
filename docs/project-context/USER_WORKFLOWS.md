# TablePilot AI — User Workflows

End-to-end operational journeys mapped directly to routes, services, and DB state transitions.

## 1. Guest Online Booking & Private Management (`C01`–`C03`, `C05`)
1. Guest opens `/book/{slug}` *(hardcoded default date `"2027-01-09"`)* → `GET /v1/public/{slug}/availability`.
2. Verified requirements (`step_free`, `high_chair`, `accessible_restroom`) are kept separate from preferences (`rooftop`, `window`, `indoor`, `quiet`); unknown requirements escalate to staff review.
3. Selecting a slot calls `POST /v1/public/{slug}/holds` (3-min TTL, `claims.owner_type='HOLD'`, sets `tp_guest_session`).
4. Confirming calls `POST /v1/holds/{id}/confirm` (inserts `contacts`, upgrades `HOLD`→`BOOKING`, enqueues `outbox`, returns `reference_code` + saveable `/manage/{token}` link).
5. Opening `/manage/{token}` exchanges the token digest via `POST /v1/guest/sessions/exchange` and calls `history.replaceState(..., "/manage/active")` to strip the secret from the URL.
6. Edits (`PATCH /bookings/{id}` with `If-Match`) swap claims atomically; failed edits keep the original booking intact. Cancellations (`POST /bookings/{id}/cancel`) are idempotent.

## 2. Guest QR Walk-in Waitlist (`C04`)
1. Guest opens `/queue/{slug}` → submits `POST /v1/public/{slug}/queue`. Blocked with `409 ONBOARDING_INCOMPLETE` until outlet activates.
2. Stores initial `quoted_wait_low_minutes` / `quoted_wait_high_minutes` / `quoted_at` alongside current wait.
3. Redirects to `/queue/status/{token}` → exchanges grant, strips URL, opens `/v1/guest/events` SSE with 3s polling fallback.
4. When host issues a 5-min offer (`ACTIVE`), guest may `acknowledge` (keeps exact expiry deadline) or `leave`. Expiry moves entry to `REVIEW` and releases `OFFER` claim.

## 3. Host Live Dinner Shift (`F02`–`F07`)
1. Host signs in at `/staff/login` (password or non-prod demo selector) → `/staff/{outletId}/floor`.
2. Left rail lists Arrivals (`bookings`), Waiting (`queue`), and Issues (`alerts`). Selecting a party triggers `GET /recommendations` and highlights compatible tables on `FloorCanvas`. Selecting a table clears party selection (`selectTable`).
3. **Walk-in (`AddWalkInSheet`):** Calls `GET /walkin-preview` live. **Seat Now** invokes `seat_walkin` or `seat_combination`; **Waitlist** invokes `staff_join_queue`. *(Bug: `high_chair` sent as `optional_preferences`.)*
4. **Offer & Seat:** `issue_offer` reserves `[now, offer_expiry + dining + reset)`; `seat_queue` converts offer to `VISIT` claim and logs eligible skips via `record_eligible_skips`.
5. **Combined seating:** `seat_combination` creates one `visits` row and N `table_sessions` sharing `visit_id`. *(Bug: `claims.owner_id=visit_id` mismatches `_handle_reset_table` releasing by `session_id`.)*
6. **Departure → Cleaning → Reset:** `mark_departed` sets `CLEANING` and spawns deduplicated `TABLE_CLEANING` task; `reset_table` closes session and completes task.

## 4. Server & Cleaner Mobile Workspace (`F08`)
1. Signs in → `/staff/{outletId}/server` (section-scoped for `server`, outlet-wide `reset_table` only for `cleaner`).
2. 4 tabs: `My Tables`, `Tasks`, `Floor`, `Profile` (low-light dark mode + `en`/`hi`/`kn` toggle).
3. One-tap meal stage advance (`update_meal_stage`), note review acknowledgement (`acknowledge_notes`), quick help task creation (`POST /tasks`), departure/ready confirmation dialogs.
4. Network/5xx failure switches to read-only offline mode; `401` clears state and prompts re-login.

## 5. Manager Floor Builder, Staff Transfer & Onboarding (`F01`, `O04`)
1. **Floor Layout (`/editor`):** Draft-only SVG canvas, snap/guides, multi-floor sections, non-bookable markers, approved combinations, `<=2 MB` PNG/JPEG trace, undo/redo, 2.5s debounced autosave, `draft_revision` conflict detection, Publish Preview stranding checks, Version History restore-to-draft.
2. **Staff Coordination (`/staff`):** Section workload cards (`GREEN`/`AMBER`/`RED`/`GREY`), claim-based attribution independent of `sections.sort_order`, live transfer confirmation dialog updating both `roster` and `memberships.section_scope`, temporary support, shift start/end, invitations/deactivation.
3. **Onboarding (`/staff/onboarding`):** 6-step setup wizard. **Currently broken in browser at Step 2** because `POST /onboarding/start` sets no staff session cookie.

## 6. Owner Analytics & Bill Reconciliation (`O01`–`O03`)
1. `/staff/{outletId}/owner` shows 4 tabs: `Shift Metrics` (14 metric boxes with explicit `COMPLETE`/`PARTIAL`/`UNAVAILABLE` status + channel breakdown), `Bill Reconciliation` (`PREVIEW`/`COMMIT` CSV), `Demand Baseline` (occupancy-carrying 90m table + section heatmap), and `Workload & Staffing` (planning decision log distinct from live transfers).
