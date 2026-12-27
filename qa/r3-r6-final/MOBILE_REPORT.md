# TablePilot AI — Mobile and Responsive Report (`integration/r1-r6-final`)

## Automated overflow checks

Playwright Chromium asserted `scrollWidth <= clientWidth + 1`. Final suite: **11/11 passed**.

| Route | 360×800 | 390×844 | 768×1024 | 1024×768 | 1440×900 | Spec |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `/book/blr-01` | PASS | — | — | — | — | `m3_operations_and_a10.spec.ts` |
| `/staff/login` | — | — | — | — | PASS | `r1_r6_final_audit.spec.ts` |
| `/staff/[BLR-03]/floor` | PASS | PASS | PASS | PASS | PASS | `r3`, `r1_r6` |
| `/staff/[BLR-03]/reservations` | PASS | PASS | — | — | PASS | `r1_r6` |
| `/staff/[BLR-03]/waitlist` | PASS | PASS | — | — | PASS | `r1_r6` |
| `/staff/[BLR-03]/editor` | PASS | PASS | PASS | PASS | PASS | `r5`, `r1_r6` |
| `/staff/[BLR-03]/staff` | PASS | PASS | — | — | PASS | `r1_r6` |
| `/staff/[BLR-03]/owner` | PASS | PASS | — | — | PASS | `r1_r6` |
| `/staff/[BLR-03]/server` | PASS | PASS | PASS | PASS | PASS | `r6` 6-viewport audit, `r1_r6` |

## Screenshot evidence

- `09-server-mobile-workspace.png` — BLR-03 MAIN server at 390×844 after default login fix. Cards show meal stage, allergy note, overrun, and bottom nav.
- `r1_r6_final_audit.spec.ts` also walked 360×800 and 390×844 on all seven staff routes with zero horizontal overflow.

## Not verified

Physical devices, iOS Safari, Android Chrome touch gestures, and screen readers were not used. Mobile results are Chromium viewport emulation only.
