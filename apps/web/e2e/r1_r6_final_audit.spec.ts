import { expect, Page, test } from "@playwright/test";
import path from "path";

const BLR03_ID = "20000000-0000-0000-0000-000000000003";
const SHOTS_DIR = path.resolve(__dirname, "../../../qa/r3-r6-final/SCREENSHOTS");

async function signIn(page: Page, outletCode: string, role: "host" | "server" | "manager" | "owner") {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outletCode);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
}

test.describe("R1–R6 Final Integration Audit & 12 Required Screenshots", () => {
  test("Capture all 12 screens, audit interactive controls, filters, permissions, and mobile overflow", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    test.setTimeout(180000);
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    // 1. Restaurant Login
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/staff/login");
    await expect(page.getByRole("heading", { name: "Team Sign-In" })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "01-restaurant-login.png") });

    // 2. Host Dashboard (BLR-03)
    await signIn(page, "BLR-03", "host");
    await page.waitForURL(`**/staff/${BLR03_ID}/floor`);
    const svg = page.getByTestId("floor-canvas-svg");
    await expect(svg).toBeVisible();
    await expect(svg.locator('[data-table-node="true"]')).toHaveCount(40);
    await page.screenshot({ path: path.join(SHOTS_DIR, "02-host-dashboard.png") });

    // 3. Live 40-table floor with waiting party selected & compatible tables highlighted
    await page.getByRole("tab", { name: /Waiting/i }).click();
    await page.getByTestId("party-card-Q03-MKR4").click();
    await expect(page.getByTestId("context-panel-queue")).toBeVisible();
    await expect(page.getByRole("button", { name: "Mark left" })).toBeVisible(); // BUG-06 fix check
    await page.screenshot({ path: path.join(SHOTS_DIR, "03-live-40-table-floor.png") });

    // 11. Alert Management (NotificationCenter drawer)
    await page.getByRole("button", { name: /Open alerts/i }).click();
    await expect(page.getByRole("heading", { name: /Operational Alerts/i })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "11-alert-management.png") });
    await page.getByRole("button", { name: /Close/i }).first().click();

    // 4. Walk-in Creation Sheet with dynamic sections (BUG-05 fix check)
    await page.getByRole("button", { name: "Add Walk-in" }).click();
    await expect(page.getByTestId("walkin-live-preview")).toBeVisible();
    await expect(page.getByLabel("Preferred section")).toContainText("Outdoor Garden");
    await page.screenshot({ path: path.join(SHOTS_DIR, "04-walkin-creation.png") });
    await page.getByRole("button", { name: "Cancel" }).click();

    // 5. Reservation Management (List view + search + late no-show button BUG-03 fix check)
    await page.goto(`/staff/${BLR03_ID}/reservations`);
    await expect(page.getByRole("heading", { name: "Reservations" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Mark no-show" }).first()).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "05-reservation-management.png") });

    // 7. Reservation Timeline (15-min horizontal view)
    await page.getByRole("button", { name: "Timeline" }).click();
    await expect(page.getByTestId("reservation-timeline")).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "07-reservation-timeline.png") });

    // 6. Waitlist (interactive PartyCard drawer BUG-02 fix check + Ready / Offered tab)
    await page.goto(`/staff/${BLR03_ID}/waitlist`);
    await expect(page.getByRole("heading", { name: /Waitlist/i })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Ready / Offered" })).toBeVisible();
    await page.getByTestId("party-card-Q03-MKR4").click();
    await expect(page.getByText("Compatible table guidance")).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "06-waitlist.png") });
    await page.getByRole("button", { name: "Close", exact: true }).click();

    // 12. Connection Recovery (simulate 503 on /floor, verify disabled writes & recovery)
    let failFloor = true;
    await page.route(`**/api/v1/outlets/${BLR03_ID}/floor**`, (route) => {
      if (failFloor) {
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "UNAVAILABLE", message: "Backend down" } }),
        });
      }
      return route.continue();
    });
    await page.goto(`/staff/${BLR03_ID}/floor`);
    await expect(page.getByTestId("connection-status")).toContainText(/Offline \/ stale/i);
    await expect(page.getByRole("button", { name: "Add Walk-in" })).toBeDisabled();
    await page.screenshot({ path: path.join(SHOTS_DIR, "12-connection-recovery.png") });
    failFloor = false;
    await page.getByRole("button", { name: "Retry sync" }).click();
    await expect(page.getByRole("button", { name: "Add Walk-in" })).toBeEnabled();
    await page.unrouteAll();

    // 8. Floor-Plan Editor (Manager role)
    await signIn(page, "BLR-03", "manager");
    await page.waitForURL(`**/staff/${BLR03_ID}/floor`);
    await page.goto(`/staff/${BLR03_ID}/editor`);
    await expect(page.getByTestId("builder-canvas-svg")).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "08-floor-plan-editor.png") });

    // 10. Manager Staffing Dashboard (BUG-01 / BUG-04 dynamic sections & uncovered/decisions)
    await page.goto(`/staff/${BLR03_ID}/owner`);
    await expect(page.getByRole("heading", { name: /Analytics & Operations/i })).toBeVisible();
    await expect(page.getByLabel("Filter by section")).toContainText("Outdoor Garden");
    await page.getByRole("tab", { name: /Workload & Staffing/i }).click();
    await expect(page.getByText(/Section Workload & Staffing Recommendations/i)).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "10-manager-staffing-dashboard.png") });

    // Mobile responsiveness check across ALL staff routes at 390x844 and 360x800
    const managerRoutes = [
      `/staff/${BLR03_ID}/floor`,
      `/staff/${BLR03_ID}/reservations`,
      `/staff/${BLR03_ID}/waitlist`,
      `/staff/${BLR03_ID}/editor`,
      `/staff/${BLR03_ID}/staff`,
      `/staff/${BLR03_ID}/owner`,
      `/staff/${BLR03_ID}/server`,
    ];
    for (const vp of [
      { width: 390, height: 844 },
      { width: 360, height: 800 },
    ]) {
      await page.setViewportSize(vp);
      for (const route of managerRoutes) {
        await page.goto(route, { waitUntil: "domcontentloaded" });
        await page.waitForTimeout(250);
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
        );
        expect(overflow, `Horizontal overflow on ${route} at ${vp.width}x${vp.height}`).toBe(false);
      }
    }

    // 9. Server Mobile Workspace (390x844)
    await page.setViewportSize({ width: 390, height: 844 });
    await signIn(page, "BLR-03", "server");
    await page.waitForURL(`**/staff/${BLR03_ID}/server`);
    await expect(page.getByTestId("server-live-section")).toContainText("MAIN");
    await expect(page.locator('[data-testid^="server-card-"]').first()).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "09-server-mobile-workspace.png") });

    // Log console errors count (filter benign aborted SSE / simulated 503 messages)
    const unexpectedErrors = consoleErrors.filter(
      (e) =>
        !e.includes("503") &&
        !e.includes("EventSource") &&
        !e.includes("ERR_FAILED") &&
        !e.includes("Failed to fetch RSC payload")
    );
    expect(unexpectedErrors, `Unexpected console errors: ${unexpectedErrors.join(" | ")}`).toHaveLength(0);
  });
});
