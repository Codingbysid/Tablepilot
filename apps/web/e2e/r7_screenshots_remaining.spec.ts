import { expect, test } from "@playwright/test";
import path from "path";

const BLR03 = "20000000-0000-0000-0000-000000000003";
const SHOTS = path.resolve(__dirname, "../../../qa/r7/SCREENSHOTS");

async function signIn(page: import("@playwright/test").Page, role: string) {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-03");
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(/\/staff\/[0-9a-f-]{36}\//);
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

test("capture remaining R7 operational screenshots", async ({ page, context, request }) => {
  test.setTimeout(180000);
  await resetBlr03(request);
  await page.setViewportSize({ width: 1440, height: 900 });
  await signIn(page, "host");
  await page.goto(`/staff/${BLR03}/reservations`);
  await expect(page.getByRole("heading", { name: /^Reservations$/i })).toBeVisible();
  await page.getByRole("button", { name: /New Reservation/i }).click();
  await page.getByLabel("Guest name *").fill("Conflict Check Guest");
  await page.getByLabel("Party size *").fill("20");
  await page.getByLabel("Time (IST) *").fill("19:30");
  await page.getByRole("button", { name: /Save Reservation/i }).click();
  await expect(page.getByText(/no compatible table available/i)).toBeVisible({ timeout: 15000 });
  await page.screenshot({ path: path.join(SHOTS, "14-reservation-conflict.png"), fullPage: true });
  await page.keyboard.press("Escape");

  await page.goto(`/staff/${BLR03}/floor`);
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();
  // 1. Automatic offline -> online recovery
  await context.setOffline(true);
  await expect(page.getByText("Offline or stale sync")).toBeVisible({ timeout: 15000 });
  await page.screenshot({ path: path.join(SHOTS, "27-offline-state.png"), fullPage: true });
  await context.setOffline(false);
  await expect(page.getByText("Offline or stale sync")).toHaveCount(0, { timeout: 20000 });
  await expect(page.getByText("14 / 40")).toBeVisible();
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

  await signIn(page, "owner");
  await page.goto(`/staff/${BLR03}/owner`);
  await page.goto(`/staff/${BLR03}/floor`);
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });
  await page.screenshot({ path: path.join(SHOTS, "34-dinner-end-state.png"), fullPage: true });
});
