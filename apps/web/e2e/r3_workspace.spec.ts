import { expect, Page, test } from "@playwright/test";
import path from "path";

const BLR01_ID = "20000000-0000-0000-0000-000000000001";
const BLR03_ID = "20000000-0000-0000-0000-000000000003";
const SHOTS_DIR = path.resolve(__dirname, "../../../qa/r3/SCREENSHOTS");

const VIEWPORTS = [
  { width: 1920, height: 1080 },
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 1280, height: 800 },
  { width: 1024, height: 768 },
  { width: 820, height: 1180 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
  { width: 360, height: 800 },
];

async function signIn(page: Page, outletCode: string, role: "host" | "server" | "manager" | "owner") {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outletCode);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
}

test.describe("R3 Restaurant Workspace Redesign", () => {
  test("Role-specific navigation, BLR-03 40-table floor, selection, filters, and screenshots", async ({
    page,
  }) => {
    test.setTimeout(120000);
    await page.setViewportSize({ width: 1440, height: 900 });
    await signIn(page, "BLR-03", "host");
    await page.waitForURL(`**/staff/${BLR03_ID}/floor`);

    // 40 tables rendered from real backend seed
    const svg = page.getByTestId("floor-canvas-svg");
    await expect(svg).toBeVisible();
    await expect(svg.locator('[data-table-node="true"]')).toHaveCount(40);

    // Host navigation excludes Floor Layout / Staff / Analytics
    const nav = page.getByRole("navigation", { name: "Restaurant navigation" });
    await expect(nav.getByRole("link", { name: "Live Floor" })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Reservations" })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Waitlist" })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Floor Layout" })).toHaveCount(0);
    await expect(nav.getByRole("link", { name: "Analytics" })).toHaveCount(0);

    // Protected reservation directly visible on M6
    await expect(page.getByTestId("floor-table-M6")).toContainText(/Protected/i);

    // Save default desktop screenshot
    await page.screenshot({ path: path.join(SHOTS_DIR, "blr03-live-floor-desktop-1440x900.png") });

    // Select a waiting party → ContextPanel updates without leaving page
    await page.getByRole("tab", { name: /Waiting/i }).click();
    await page.getByTestId("party-card-Q03-MKR4").click();
    await expect(page.getByTestId("context-panel-queue")).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "blr03-party-selected-desktop-1440x900.png") });

    // Filter by Rooftop section → 10 tables shown
    await page.getByRole("button", { name: "Rooftop (10)" }).click();
    await expect(svg.locator('[data-table-node="true"]')).toHaveCount(10);
    await page.getByRole("button", { name: /All sections \(40\)/i }).click();
    await expect(svg.locator('[data-table-node="true"]')).toHaveCount(40);

    // Switch to accessible list view + keyboard selection of M6
    await page.getByRole("button", { name: "List" }).click();
    await page.getByRole("button", { name: "Clear selection" }).click();
    const m6Card = page.getByTestId("table-card-M6");
    await m6Card.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("context-panel-table")).toContainText("M6");
    await page.getByRole("button", { name: "Map" }).click();

    // Tablet landscape (1024x768) screenshot with table selected
    await page.setViewportSize({ width: 1024, height: 768 });
    await page.getByTestId("floor-table-M6").click();
    await page.screenshot({ path: path.join(SHOTS_DIR, "blr03-table-selected-tablet-1024x768.png") });
    await page.getByRole("button", { name: "Close panel" }).click().catch(() => undefined);

    // Tablet portrait (768x1024) screenshot
    await page.setViewportSize({ width: 768, height: 1024 });
    await page.screenshot({ path: path.join(SHOTS_DIR, "blr03-live-floor-tablet-portrait-768x1024.png") });

    // Mobile (390x844) screenshot + bottom navigation visible
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole("navigation", { name: "Mobile navigation" })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "blr03-mobile-390x844.png") });

    // Zero horizontal overflow across all 9 required viewports
    for (const vp of VIEWPORTS) {
      await page.setViewportSize(vp);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
      );
      expect(overflow, `Horizontal overflow at ${vp.width}x${vp.height}`).toBe(false);
    }

    // Server view screenshot & role-specific navigation
    await page.setViewportSize({ width: 390, height: 844 });
    await signIn(page, "BLR-03", "server");
    await page.waitForURL(`**/staff/${BLR03_ID}/server`);
    await expect(page.getByTestId("server-live-section")).toContainText("MAIN");
    await expect(page.locator('[data-testid^="server-card-"]').first()).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "blr03-server-mobile-390x844.png") });

    // Owner analytics screenshot
    await page.setViewportSize({ width: 1440, height: 900 });
    await signIn(page, "BLR-01", "owner");
    await page.waitForURL(`**/staff/${BLR01_ID}/owner`);
    await expect(page.getByRole("heading", { name: /Analytics & Operations/i })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "blr03-owner-analytics-1440x900.png") });

    // Outlet switcher: BLR-01 -> BLR-03
    await page.getByTestId("outlet-switcher").selectOption(BLR03_ID);
    await page.waitForURL(`**/staff/${BLR03_ID}/owner`);
    await expect(page.getByTestId("outlet-switcher")).toHaveValue(BLR03_ID);

    // Sign out
    await page.getByTestId("sidebar-sign-out").click();
    await page.waitForURL("**/staff/login");
  });

  test("401 expiry clears zeros, stale sync disables writes & recovers on retry, no dev controls in production", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await signIn(page, "BLR-01", "host");
    await page.waitForURL(`**/staff/${BLR01_ID}/floor`);
    await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();

    // 1. Stale sync simulation (503 on /floor) -> offline state & recovery
    let failFloor = true;
    await page.route(`**/api/v1/outlets/${BLR01_ID}/floor**`, (route) => {
      if (failFloor) {
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "UNAVAILABLE", message: "Backend down" } }),
        });
      }
      return route.continue();
    });
    await page.getByRole("button", { name: "Retry sync" }).click().catch(() => undefined);
    await page.reload();
    await expect(page.getByTestId("connection-status")).toContainText(/Offline \/ stale/i);
    await expect(page.getByRole("button", { name: "Add Walk-in" })).toBeDisabled();

    // Restore and retry -> recovers
    failFloor = false;
    const retrySync = page.getByRole("button", { name: "Retry sync" });
    await expect(retrySync).toBeVisible();
    await expect(retrySync).toBeEnabled();
    await retrySync.click();
    await expect(page.getByRole("button", { name: "Add Walk-in" })).toBeEnabled();
    await page.unroute(`**/api/v1/outlets/${BLR01_ID}/floor**`);

    // 2. Production mode check: dev-tools-toggle absent when demo_features_enabled=false
    await page.route(`**/api/v1/outlets/${BLR01_ID}/floor**`, async (route) => {
      const resp = await route.fetch();
      const json = await resp.json();
      json.demo_features_enabled = false;
      await route.fulfill({ response: resp, json });
    });
    await page.route("**/api/v1/auth/me", async (route) => {
      const resp = await route.fetch();
      const json = await resp.json();
      json.demo_features_enabled = false;
      await route.fulfill({ response: resp, json });
    });
    await page.reload();
    await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();
    await expect(page.getByTestId("dev-tools-toggle")).toHaveCount(0);
    await page.unrouteAll();

    // 3. 401 session expiry -> shows Sign in again, zero invented metrics
    await page.route(`**/api/v1/outlets/${BLR01_ID}/floor**`, (route) =>
      route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "UNAUTHORIZED", message: "Expired" } }),
      })
    );
    await page.reload();
    await expect(page.getByRole("heading", { name: "Staff sign-in required" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Sign in again" })).toBeVisible();
    await expect(page.getByTestId("floor-canvas-svg")).toHaveCount(0);
  });
});
