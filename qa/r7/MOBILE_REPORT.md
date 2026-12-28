# Mobile report

Playwright emulation only. This is not physical-device verification.

| Viewport | Evidence | Status |
| --- | --- | --- |
| 360×800 | A10 guest flow | PASS |
| 390×844 | Screenshots 17–19, 31; R6 server spec | PASS emulation |
| 1024×768 | Screenshot 32; R5 100-table editor | PASS emulation |
| 1440×900 | Host floor screenshots 03–06 | PASS |

Server low-light, tasks, offline guard and i18n remain covered by `r6_server_workspace.spec.ts` on Chromium/Firefox/WebKit.

Remaining: physical Android/iPhone/tablet checks listed in [DEVICE_TEST_CHECKLIST.md](DEVICE_TEST_CHECKLIST.md).
