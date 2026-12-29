import { expect, test } from "@playwright/test";
import path from "path";

const BLR03 = "20000000-0000-0000-0000-000000000003";
const SHOTS = path.resolve(__dirname, "../../../qa/r7/SCREENSHOTS");

async function signIn(page: import("@playwright/test").Page, outlet: string, role: string) {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outlet);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(/\/staff\/[0-9a-f-]{36}\//);
}

async function waitForFloor(page: import("@playwright/test").Page) {
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });
  await expect(page.getByText(/14 \/ 40|Occupied/i).first()).toBeVisible();
}

async function resetBlr03(request: import("@playwright/test").APIRequestContext) {
  const login = await request.post("/api/v1/auth/demo-login", {
    data: { outlet_code: "BLR-03", role: "manager" },
  });
  expect(login.ok()).toBeTruthy();
  const { session_token } = (await login.json()) as { session_token: string };
  const rst = await request.post(`/api/v1/outlets/${BLR03}/demo-reset`, {
    headers: { Authorization: `Bearer ${session_token}` },
  });
  expect(rst.ok()).toBeTruthy();
}

test("capture R7 restaurant operations screenshots", async ({ page, context, request }) => {
  test.setTimeout(300000);
  await resetBlr03(request);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/staff/login");
  await expect(page.getByRole("heading", { name: /Team Sign-In/i })).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "01-restaurant-login.png"), fullPage: true });

  await page.goto("/staff/onboarding");
  await expect(page.getByRole("heading", { name: /Restaurant onboarding/i })).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "02-restaurant-onboarding.png"), fullPage: true });

  await signIn(page, "BLR-03", "host");
  await page.waitForURL(`**/staff/${BLR03}/floor`);
  await waitForFloor(page);
  await page.screenshot({ path: path.join(SHOTS, "03-host-live-floor.png"), fullPage: true });
  await page.screenshot({ path: path.join(SHOTS, "04-host-40-table-overview.png"), fullPage: true });

  await page.getByRole("tab", { name: /Waiting/i }).click();
  await page.getByTestId("party-card-Q03-MKR4").click();
  await expect(page.getByTestId("context-panel-queue")).toBeVisible();
  await expect(
    page.getByTestId("context-panel-queue").getByText(/Recommended table: M7/i)
  ).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "05-host-selected-party.png"), fullPage: true });
  await page.screenshot({ path: path.join(SHOTS, "06-host-recommendation-explanation.png"), fullPage: true });

  await page.getByRole("button", { name: /Add Walk-in/i }).click();
  await expect(page.getByRole("heading", { name: /Add Walk-in/i })).toBeVisible();
  await expect(page.getByTestId("walkin-live-preview")).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "07-walk-in-entry.png"), fullPage: true });
  await page.getByRole("button", { name: /^4$/ }).click();
  await expect(page.getByTestId("walkin-live-preview")).toContainText(/4 seats|party of 4|P3|M7|G7/i);
  await expect(page.locator("#walkin-table-choice")).toContainText(/4 seats|6 seats/);
  await page.screenshot({ path: path.join(SHOTS, "08-walk-in-recommendation.png"), fullPage: true });
  await page.keyboard.press("Escape");

  await page.goto(`/staff/${BLR03}/waitlist`);
  await expect(page.getByRole("heading", { name: /Waitlist/i })).toBeVisible();
  await expect(page.getByTestId("party-card-Q03-MKR4")).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "09-waitlist.png"), fullPage: true });
  await page.getByTestId("party-card-Q03-MKR4").click();
  await expect(page.getByText(/Queue rank/i)).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "10-queue-priority.png"), fullPage: true });
  await expect(page.getByRole("button", { name: /Offer M7/i })).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "11-waitlist-offer.png"), fullPage: true });
  await page.keyboard.press("Escape");

  await page.goto(`/staff/${BLR03}/reservations`);
  await expect(page.getByRole("heading", { name: /^Reservations$/i })).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "12-reservation-list.png"), fullPage: true });
  await page.getByRole("button", { name: /Timeline/i }).click();
  await expect(page.getByTestId("reservation-timeline")).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "13-reservation-timeline.png"), fullPage: true });

  await page.getByRole("button", { name: /New Reservation/i }).click();
  await page.getByLabel("Guest name *").fill("Conflict Check Guest");
  await page.getByLabel("Party size *").fill("20");
  await page.getByLabel("Time (IST) *").fill("19:30");
  await page.getByRole("button", { name: /Save Reservation/i }).click();
  await expect(page.getByText(/no compatible table available/i)).toBeVisible({ timeout: 15000 });
  await page.screenshot({ path: path.join(SHOTS, "14-reservation-conflict.png"), fullPage: true });
  await page.keyboard.press("Escape");

  await signIn(page, "BLR-03", "manager");
  await page.goto(`/staff/${BLR03}/floor`);
  await waitForFloor(page);
  // BLR-03 starts with M8 occupied; depart and reset M8 so the M8+M9 combination is genuinely free.
  await page.getByTestId("floor-table-M8").click();
  const guestsLeftM8 = page.getByRole("button", { name: /Guests left \(M8\)/i });
  if (await guestsLeftM8.isVisible({ timeout: 2000 }).catch(() => false)) {
    await guestsLeftM8.click();
    await expect(page.getByTestId("context-panel-table")).toContainText(/Cleaning/i, { timeout: 15000 });
  }
  const tableReadyM8 = page.getByRole("button", { name: /Table ready \(M8\)/i });
  if (await tableReadyM8.isVisible({ timeout: 2000 }).catch(() => false)) {
    await tableReadyM8.click();
    await expect(page.getByTestId("context-panel-table")).toContainText(/Available/i, { timeout: 15000 });
  }
  await page.getByRole("button", { name: /Clear selection/i }).click().catch(() => undefined);
  await page.getByRole("button", { name: /Add Walk-in/i }).click();
  await page.getByRole("button", { name: /^6$/ }).click();
  const comboChoice = page.locator("#walkin-table-choice");
  await expect(comboChoice).toBeVisible({ timeout: 15000 });
  const comboOption = comboChoice.locator("option").filter({ hasText: /M8\s*\+\s*M9/i }).first();
  await expect(comboOption).toHaveCount(1, { timeout: 15000 });
  const value = await comboOption.getAttribute("value");
  expect(value).toBeTruthy();
  await comboChoice.selectOption(value!);
  const seatBtn = page.getByRole("button", { name: /Seat now|Seat walk-in|Confirm seating/i }).first();
  await expect(seatBtn).toBeVisible({ timeout: 15000 });
  await seatBtn.click();
  const overrideDialog = page.getByTestId("priority-override-dialog");
  if (await overrideDialog.isVisible({ timeout: 2000 }).catch(() => false)) {
    await page.getByTestId("priority-override-reason").fill("Screenshot combination seating verification");
    await overrideDialog.getByRole("button", { name: /Confirm override/i }).click();
    await expect(overrideDialog).toHaveCount(0);
  }
  await page.keyboard.press("Escape").catch(() => undefined);
  await page.getByTestId("floor-table-M8").click();
  await expect(page.getByTestId("combination-seating-label")).toContainText(/M8\+M9|M8/);
  await page.screenshot({ path: path.join(SHOTS, "16-combination-seating.png"), fullPage: true });
  await resetBlr03(request);

  await signIn(page, "BLR-03", "manager");
  await page.goto(`/staff/${BLR03}/editor`);
  await expect(page.getByText(/Loading floor-plan builder/i)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Publish/i }).first()).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "15-floor-plan-editor.png"), fullPage: true });
  await page.goto(`/staff/${BLR03}/staff`);
  await expect(page.getByRole("heading", { name: /Staff Allocation/i })).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "22-manager-dashboard.png"), fullPage: true });
  await expect(page.getByText(/Recommendations & Shortages|Move 1 server/i).first()).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "24-staffing-recommendation.png"), fullPage: true });
  const reviewTransfer = page.getByRole("button", { name: /Review live transfer/i }).first();
  if (await reviewTransfer.count()) {
    await reviewTransfer.click();
    await expect(page.getByTestId("staff-transfer-confirm")).toBeVisible();
  }
  await page.screenshot({ path: path.join(SHOTS, "25-staff-transfer.png"), fullPage: true });
  await page.goto(`/staff/${BLR03}/integrations`);
  await expect(page.getByRole("heading", { name: /Integration health/i })).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "30-integration-health.png"), fullPage: true });

  await signIn(page, "BLR-03", "owner");
  await page.goto(`/staff/${BLR03}/owner`);
  await page.getByRole("tab", { name: /Demand Baseline/i }).click();
  await expect(page.getByText(/Forecast mode/i)).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "23-demand-heatmap.png"), fullPage: true });
  await page.getByRole("tab", { name: /Shift Metrics/i }).click();
  await expect(page.getByText(/Occupied|covers|Shift/i).first()).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "26-owner-analytics.png"), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "BLR-03", "server");
  await page.goto(`/staff/${BLR03}/server`);
  await expect(page.getByTestId("server-live-section")).toBeVisible();
  await expect(page.getByText(/Synced:/)).not.toContainText("—", { timeout: 20000 });
  await expect(page.getByText(/M\d+|G\d+|R\d+|P\d+/).first()).toBeVisible({ timeout: 20000 });
  await page.screenshot({ path: path.join(SHOTS, "17-server-mobile.png"), fullPage: true });
  await page.getByRole("button", { name: /Toggle low-light dark theme/i }).click();
  await page.screenshot({ path: path.join(SHOTS, "18-server-dark-mode.png"), fullPage: true });
  await page.getByRole("button", { name: /Tasks/i }).click();
  await page.screenshot({ path: path.join(SHOTS, "19-server-tasks.png"), fullPage: true });

  await page.setViewportSize({ width: 1440, height: 900 });
  await signIn(page, "BLR-03", "cleaner");
  await page.goto(`/staff/${BLR03}/server`);
  await expect(page.getByTestId("server-live-section")).toBeVisible();
  await expect(page.getByText(/Synced:/)).not.toContainText("—", { timeout: 20000 });
  await page.screenshot({ path: path.join(SHOTS, "20-cleaner-workspace.png"), fullPage: true });

  await signIn(page, "BLR-03", "captain");
  await page.goto(`/staff/${BLR03}/floor`);
  await waitForFloor(page);
  await page.screenshot({ path: path.join(SHOTS, "21-captain-workspace.png"), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "BLR-03", "host");
  await page.goto(`/staff/${BLR03}/floor`);
  await expect(page.getByText("14 / 40")).toBeVisible({ timeout: 20000 });
  await page.screenshot({ path: path.join(SHOTS, "31-mobile-host-view.png"), fullPage: true });

  await page.setViewportSize({ width: 1024, height: 768 });
  await waitForFloor(page);
  await page.screenshot({ path: path.join(SHOTS, "32-tablet-host-view.png"), fullPage: true });

  await page.setViewportSize({ width: 1440, height: 900 });
  await waitForFloor(page);
  await page.screenshot({ path: path.join(SHOTS, "33-large-floor-performance.png"), fullPage: true });

  // 1. Automatic offline -> online recovery
  await context.setOffline(true);
  await expect(page.getByText("Offline or stale sync")).toBeVisible({ timeout: 15000 });
  await page.screenshot({ path: path.join(SHOTS, "27-offline-state.png"), fullPage: true });
  await context.setOffline(false);
  await expect(page.getByText("Offline or stale sync")).toHaveCount(0, { timeout: 20000 });
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();
  await expect(page.getByText(/14 \/ 40/)).toBeVisible({ timeout: 20000 });
  await page.screenshot({ path: path.join(SHOTS, "28-reconnection.png"), fullPage: true });

  // 2. Manual Retry sync recovery with deterministic network abort
  const floorPattern = `**/api/v1/outlets/${BLR03}/floor*`;
  await page.route(floorPattern, (route) => route.abort("failed"));
  await page.goto(`/staff/${BLR03}/floor`);
  await expect(page.getByText("Offline or stale sync")).toBeVisible({ timeout: 15000 });
  await page.unroute(floorPattern);
  await page.getByRole("button", { name: /Retry sync/i }).click();
  await expect(page.getByText("Offline or stale sync")).toHaveCount(0, { timeout: 20000 });
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();

  await context.clearCookies();
  await page.goto(`/staff/${BLR03}/floor`);
  await expect(page.getByText(/Staff sign-in required/i)).toBeVisible({ timeout: 15000 });
  await page.screenshot({ path: path.join(SHOTS, "29-session-expiry.png"), fullPage: true });

  // 34-dinner-end-state.png is captured separately after service close so this
  // live-floor pass does not overwrite the genuine dinner-end evidence.
});
