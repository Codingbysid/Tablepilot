# TablePilot AI — Audit Bug Report (`integration/r1-r6-audit`)

## Fixed Critical & High-Priority Defects

### BUG-07 — P0 Critical: Infinite React `useEffect` Loop in `OutletSwitcher`
- **File:** `apps/web/src/components/workspace/OutletSwitcher.tsx`
- **Root Cause:** Default prop `memberOutlets = []` allocated a new array reference on every render. While `!demoFeaturesEnabled` (initial load before `/floor` resolved), `useEffect` unconditionally called `setOptions(memberOutlets)`, causing **185 `Maximum update depth exceeded` console errors** and the persistent Next.js `1 Issue` badge.
- **Fix:** Hoisted `EMPTY_OUTLETS: MemberOutlet[] = []`, keyed the effect by `memberOutletsKey` (`ids.join(",")`), and guarded `setOptions` with equality comparison against `prevKey`.
- **Verification:** `r1_r6_final_audit.spec.ts` asserts `consoleErrors.length === 0` — **PASSED** (0 errors across all 7 staff pages & 12 screenshots).

### BUG-01 — High: Owner Dashboard Hardcoded Date, Sections, CSV Sample & Missing Staffing Details
- **File:** `apps/web/src/app/staff/[outletId]/owner/page.tsx`
- **Root Cause:** Hardcoded `2027-01-09`, hardcoded `BLR-03` section options (`MAIN/ROOFTOP/GARDEN/PRIVATE`), hardcoded `BLR-01` CSV example, missing `busy` double-click guards, missing `organizationName`/`alerts`/`lastSyncedAt`, and omitted `proposed_moves`, `uncovered_positions`, and `decisions` history.
- **Fix:** Loaded `/floor` first to initialize `serviceDate` from `current_shift.service_date`, populated section `<select>` dynamically from `floorSnapshot.sections`, adapted default CSV sample to `outlet.code` until user edits, added `busy` guards on import & decision buttons, passed shell metadata, and rendered proposed moves, uncovered positions, and decision history.

### BUG-02 — High: Waitlist `PartyCard` Dead Click Handler & Missing Edit/Offer Workflow
- **File:** `apps/web/src/app/staff/[outletId]/waitlist/page.tsx`
- **Root Cause:** `PartyCard` passed `onSelect={() => undefined}` (dead click), preventing hosts from editing waiting parties or issuing table offers directly from `/waitlist`. Also missing a `Ready / Offered` filter tab.
- **Fix:** Wired `onSelect` to an interactive `BottomSheet` loading `GET /outlets/{id}/recommendations?queue_entry_id=...`, exposing **Offer** (`issue_offer`) and **Seat** (`seat_queue`) buttons per compatible table plus an edit form (`queue_update` with stable idempotency key). Added `Ready / Offered` tab.

### BUG-03 — High: Reservations Page Missing Late `Mark no-show`, Hardcoded Timezone & Non-Stable Edit Idempotency Key
- **File:** `apps/web/src/app/staff/[outletId]/reservations/page.tsx`
- **Root Cause:** No `Mark no-show` control on late bookings (`late_minutes >= 10`), hardcoded `"Asia/Kolkata"` in `openEdit`, and generated a fresh `newIdempotencyKey("mod-bk")` on every submit click instead of preserving one key per edit intent.
- **Fix:** Added `Mark no-show` button gated by `ConfirmationDialog`, used `snapshot?.outlet.timezone || "Asia/Kolkata"`, and stored `editIdemKey` in state for the lifetime of each edit dialog.

### BUG-04 — Medium-High: Staff Page Missing Double-Click Guard, Uncovered Positions & Decision History
- **File:** `apps/web/src/app/staff/[outletId]/staff/page.tsx`
- **Root Cause:** `Accept Recommendation` / `Dismiss Recommendation` buttons lacked `busy` disabled states; `lastSyncedAt` wasn't passed to `ApplicationShell`; `uncovered_positions` and `decisions` were not displayed.
- **Fix:** Added `busy` loading/disabled states, passed `lastSyncedAt`, and rendered uncovered positions & recent decisions.

### BUG-05 — High: `AddWalkInSheet` Hardcoded `BLR-03` Sections & Shared Idempotency Key Across Intents
- **Files:** `apps/web/src/components/workspace/QuickEntryModals.tsx`, `apps/web/src/app/staff/[outletId]/floor/page.tsx`, `apps/web/src/app/staff/[outletId]/waitlist/page.tsx`
- **Root Cause:** Preferred section dropdown hardcoded `BLR-03` section names (`Main Dining`, `Rooftop`, `Outdoor Garden`, `Private Dining`) regardless of outlet. Sharing a single `idemKey` between `Seat Now` and `Waitlist` risked `409 KEY_REUSED` if a host tried seating, got rejected, then clicked `Waitlist` (or modified party details).
- **Fix:** Added dynamic `sections?: FloorSection[]` prop passed from both `floor/page.tsx` and `waitlist/page.tsx`. Split `seatIdemKey` and `waitlistIdemKey` and rotated keys cleanly whenever payload fields change (same rotation added to `NewReservationSheet`).

### BUG-06 — Medium-High: `ContextPanel` Could Offer Incompatible Selected Table & Lacked `Mark left`
- **File:** `apps/web/src/components/workspace/ContextPanel.tsx`
- **Root Cause:** When a host selected a waiting party and clicked an incompatible table on the map, `Offer` / `Seat at` targeted that incompatible `selectedTable`. Also lacked a `Mark left` (`queue_close_left`) action.
- **Fix:** Constrained offer/seat target to `selectedTable` only when inside `recommendation.compatible_table_ids`, otherwise falling back to `recommendedId`. Added `Mark left` button for waiting/offered parties.

---

## Minor Open Observations (Low Priority / Copy Polish)
| ID | Severity | Location | Note |
| --- | --- | --- | --- |
| OBS-01 | Low | `floor/page.tsx` | At `1440px`, `Seated Covers` metric label slightly truncates (`Seated Cove...`) due to 6 cards + 3 buttons sharing one flex row. |
| OBS-02 | Low | `intelligence_service.py` / `owner/page.tsx` | Uncovered staffing reason surfaces raw code `NO_ELIGIBLE_SURPLUS_DONOR` instead of plain English ("No surplus server available to move"). |
| OBS-03 | Low | `book/[slug]/page.tsx` | Guest booking page still initializes default date to `2027-01-09` for demo fixtures (intentionally untouched; guest booking UI excluded from redesign scope). |
| OBS-04 | Low | `DevToolsDrawer.tsx` / `AggregatorReconciliationPanel.tsx` | Non-production simulator defaults use `2027-01-09T20:00:00+05:30` matching demo fixture clock. |
| OBS-05 | Info | Git branches | No separate `R6` branch exists locally or on `origin`. |
