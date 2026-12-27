# TablePilot AI — Mobile & Responsive Audit Report (`integration/r1-r6-audit`)

## 1. Overflow Matrix (Automated Playwright Chromium Verification)
Verified `document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1` across every route tested:

| Route | `360×800` | `390×844` | `768×1024` | `1024×768` | `1440×900` | Spec |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `/book/[slug]` (guest) | PASS | — | — | — | — | `m3_operations_and_a10.spec.ts` |
| `/staff/login` | — | — | — | — | PASS | `r1_r6_final_audit.spec.ts` |
| `/staff/[outletId]/floor` | PASS | PASS | PASS | PASS | PASS | `r3_workspace.spec.ts`, `r1_r6_final_audit.spec.ts` |
| `/staff/[outletId]/reservations` | PASS | PASS | — | — | PASS | `r1_r6_final_audit.spec.ts` |
| `/staff/[outletId]/waitlist` | PASS | PASS | — | — | PASS | `r1_r6_final_audit.spec.ts` |
| `/staff/[outletId]/editor` | PASS | PASS | PASS | PASS | PASS | `r5_floor_builder.spec.ts`, `r1_r6_final_audit.spec.ts` |
| `/staff/[outletId]/staff` | PASS | PASS | — | — | PASS | `r1_r6_final_audit.spec.ts` |
| `/staff/[outletId]/owner` | PASS | PASS | — | — | PASS | `r1_r6_final_audit.spec.ts` |
| `/staff/[outletId]/server` | PASS | PASS | — | — | PASS | `r1_r6_final_audit.spec.ts` |

*(Additional `r3_workspace.spec.ts` check confirmed zero horizontal overflow on `/floor` across all 9 breakpoints: `1920×1080`, `1440×900`, `1366×768`, `1280×800`, `1024×768`, `820×1180`, `768×1024`, `390×844`, `360×800`.)*

## 2. Touch & Mobile UX Observations
- **Server mobile workspace (`09-server-mobile-workspace.png`, `390×844`):** Clean single-column table cards, large `Guests left` / `Acknowledge Note` touch buttons (`min-h-[44px]`), stage chips (`Seated`..`Finishing`), bottom navigation (`Service` / `Sign out`), zero guest contact directory leaked.
- **Floor-plan builder on tablet (`1024×768`):** Switched 3-column breakpoint from `lg:` to `xl:` in R5 so `1024×768` tablets show a full-width canvas with tab switchers (`Canvas`, `List`, `Library`, `Props`).
- **Touch guard:** On touch pointers in `BuilderCanvas.tsx`, dragging requires selecting a table first to prevent accidental table displacement during scroll/pan.
- **Unverified:** Real physical iOS Safari (WebKit) pinch-zoom, Android Chrome software keyboard overlap inside drawers, and VoiceOver/TalkBack gestures remain to be tested on real devices before pilot launch.
