# TablePilot AI — R3 Component Architecture

**Branch:** `feature/r3-restaurant-workspace`  
**Theme:** Warm professional light mode (`#F7F8FA` background, `#FFFFFF` surface, `#101828` sidebar/ink, `#0F766E` brand accent)

## 1. Design Tokens (`apps/web/tailwind.config.ts` & `globals.css`)
- **Canvas & Surfaces:** `tp-bg` `#F7F8FA`, `tp-surface` `#FFFFFF`, `tp-subtle` `#F1F5F9`, `tp-border` `#E2E8F0`
- **Typography:** Inter / Geist / system sans stack with `tabular-nums` for clocks, counts, wait ranges, and currency
- **Brand & Sidebar:** `brand-700` `#0F766E`, `brand-800` `#115E59`, `tp-sidebar` `#101828`
- **Semantic Status Tokens:** `success` `#15803D`, `warning` `#B45309`, `danger` `#B91C1C`, `info` `#1D4ED8`, `reserved` `#7C3AED`
- **Accessibility:** `2px solid #0F766E` `:focus-visible` outlines, `@media (prefers-reduced-motion: reduce)` support, icon + text + color on every badge, ≥44px touch targets on primary and server controls

## 2. Reusable Component Hierarchy

### UI Primitives (`apps/web/src/components/ui/`)
| Component | Responsibility |
| --- | --- |
| `ToastProvider` | Global `aria-live="polite"` toast notifications for action feedback and errors |
| `StatusBadge` | Icon + label + semantic color badge (`AVAILABLE`, `OCCUPIED`, `RESERVED`, `CLEANING`, `OVERRUNNING`, `CLOSED`) |
| `ActionButton` | Standardized button variants (`primary`, `secondary`, `danger`, `warning`, `ghost`) and `sm` / `md` / `touch` (44px) sizes |
| `MetricCard` | Compact KPI tile rendering `—` / `Unavailable` when backend data is missing |
| `AccessibleTooltip` | Focus- and hover-accessible tooltip using `aria-describedby` |
| `EmptyState` | Structured empty state with optional icon and primary CTA |
| `ErrorState` | High-contrast `role="alert"` error banner with retry action slot |
| `LoadingState` | Skeleton layout placeholders preventing layout shifts |
| `ConfirmationDialog` | Accessible `role="dialog"` modal with Escape close for destructive actions |
| `BottomSheet` | Responsive slide-over drawer (desktop/tablet) and bottom sheet (mobile) |

### Workspace Shell & Operational Components (`apps/web/src/components/workspace/`)
| Component | Responsibility |
| --- | --- |
| `ApplicationShell` | Persistent shell wrapping all `/staff/[outletId]/*` routes; checks `/auth/me`, locks screen on `401` with zero invented metrics, hosts drawers |
| `Sidebar` | Role-aware dark `#101828` collapsible left rail (desktop/tablet) and bottom tab bar (mobile `<768px`) with visible `Sign out` |
| `TopNavigation` | Outlet switcher, shift & upcoming-commitments preview selector, local IST clock, sync badge, search, `Ask TablePilot`, alerts bell, non-prod `Dev Tools` icon |
| `OutletSwitcher` | Switches between authorized outlets (or demo outlets from `/auth/demo-outlets` when `demo_features_enabled=true`) |
| `ShiftSelector` | Current shift indicator + `Upcoming commitments` preview (`Now (Live)` / `+15m..+90m`) with `Back to Live` button |
| `ConnectionStatus` | Separates live/polling/stale snapshot freshness from SSE transport; displays last sync timestamp and `Retry` |
| `SearchCommand` | `Cmd/Ctrl+K` quick finder over guests, booking/queue references, and table labels |
| `NotificationCenter` | Operational alerts drawer with human-readable titles and recommended next steps |
| `FloorCanvas` | Interactive SVG floor canvas (auto-fit bounds, zoom/pan, section & status filters, synced keyboard-accessible `TableCard` list) |
| `TableCard` | Accessible card representation of a table for List view |
| `PartyCard` | Compact arrival/waitlist card displaying channel source, requirements, wait/late badges, and offer status |
| `ContextPanel` | Right-hand contextual panel (`Shift Overview`, selected party details + compatible tables, or selected table details + valid role-gated actions) |
| `AskTablePilotDrawer` | Read-only contextual AI drawer backed by `/v1/outlets/{id}/assistant` |
| `DevToolsDrawer` | Non-production testing workspace (demo clock, reset fixture, WhatsApp/District simulators); hidden when `demo_features_enabled=false` |
| `ExternalConflictsBanner` | Surfaces only real actionable `NEEDS_REVIEW` partner conflicts during shifts |
| `QuickEntryModals` | `AddWalkInSheet` and `NewReservationSheet` (uses outlet-local service date, preserves form draft on error) |

## 3. Role-Aware Navigation Matrix
| Route | Host | Server | Manager | Owner |
| --- | :---: | :---: | :---: | :---: |
| `/staff/[outletId]/floor` (Live Floor) | ✓ | — | ✓ | ✓ |
| `/staff/[outletId]/reservations` | ✓ | — | ✓ | ✓ |
| `/staff/[outletId]/waitlist` | ✓ | — | ✓ | ✓ |
| `/staff/[outletId]/server` (My Section / Service) | — | ✓ | ✓ | ✓ |
| `/staff/[outletId]/editor` (Floor Layout) | — | — | ✓ | ✓ |
| `/staff/[outletId]/staff` (Staff & Coverage) | — | — | ✓ | ✓ |
| `/staff/[outletId]/owner` (Analytics) | — | — | ✓ | ✓ |

Unfinished destinations (`settings`, `help`, `aiFloorRecognition`) are gated behind `apps/web/src/lib/featureFlags.ts`.

## 4. `BLR-03 — The Garden Social` Fixture
Seeded in `apps/api/app/scripts/seed_blr03.py` with **40 tables, 150 seats, 4 sections** (`MAIN` 14/52, `ROOFTOP` 10/40, `GARDEN` 10/34, `PRIVATE` 6/24), 5 approved combinations, verified step-free tables, 17 sessions (12 occupied, 2 overrunning, 3 cleaning), 10 bookings (1 checked-in, 2 late, 7 upcoming), 4 queue entries (3 waiting, 1 active offer), isolated staff memberships, and zero overlapping active GiST claims.

## 5. Extension Hooks for R4 & R5
- **R4:** `AddWalkInSheet`, `NewReservationSheet`, `ContextPanel`, `/reservations`, and `/waitlist` already accept enriched recommendation/preview payloads and preserve idempotency keys & form drafts on error.
- **R5:** `/staff/[outletId]/editor` is hosted inside `ApplicationShell` and shares the `FloorSection` / `FloorTable` / `FloorCombination` geometry schema directly with `FloorCanvas`.
