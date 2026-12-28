# Accessibility report

## Executed

- Existing Playwright A10: 360px guest booking flow, labelled controls, no horizontal overflow. PASS on Chromium, Firefox and WebKit.
- Floor tables expose keyboard-focusable `role="button"` names with ID, seats, section and status text.
- Status is not colour-only: overview uses ○ ● ◇ ◌ ! × ★ plus a legend.
- Dialogs/sheets used by existing R3–R6 tests remain reachable.

## Not executed

- Dedicated axe/Lighthouse run across the nine required viewports.
- Manual screen-reader walkthrough.
- Native review of Hindi/Kannada safety-sensitive strings.

Status: PARTIAL.
