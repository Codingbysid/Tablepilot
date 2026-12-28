# UI/UX audit

Live browser checks used BLR-03 at 19:30 IST on the production Next build.

## Verified

- Host desktop three-region layout at 1440×900.
- 40-table overview is legible with ID plus non-colour status markers and a persistent legend.
- Selected Meera panel shows current status, original quote, elapsed wait, recommended M7, explanation, alternatives and Offer/Seat actions.
- Waitlist cards match the floor: Kavya Offered G5; Meera Ready now quoted 15–25.
- Combination seating names M8+M9.
- Walk-in, reservation conflict, manager transfer, heatmap, integration health, offline, reconnect and session expiry screenshots are genuine captures.
- Manager staff screen uses **Apply staff transfer**; analytics remains a planning view.

## Remaining UX gaps

- Mobile host is a stacked single column, not three regions.
- Full-page mobile screenshots paint the fixed bottom nav over mid-page content; viewport checks still need physical devices.
- 100-table live host floor was not captured; the editor 100-table path remains the scale check.
- Dinner-end still lists waiting parties and late reservations after tables are reset.
- Last sync label uses browser time.

Screenshots: `qa/r7/SCREENSHOTS/`.
