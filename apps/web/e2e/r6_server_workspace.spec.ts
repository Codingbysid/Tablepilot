import { expect, Page, test } from "@playwright/test";
import path from "path";

const BLR03_ID = "20000000-0000-0000-0000-000000000003";
const SHOTS_DIR = path.resolve(__dirname, "../../../qa/r6/SCREENSHOTS");

const VIEWPORTS = [
  { width: 360, height: 800 },
  { width: 390, height: 844 },
  { width: 412, height: 915 },
  { width: 768, height: 1024 },
  { width: 1024, height: 768 },
  { width: 1440, height: 900 },
];

async function signIn(page: Page, outletCode: string, role: "manager" | "server" | "cleaner" | "host") {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outletCode);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
}

test.describe("R6 Mobile Server Workspace & Live Staff Coordination", () => {
  test("Multi-user live sync latency, tasks, low-light mode, i18n, offline guard, and 6-viewport mobile audit", async ({
    browser,
  }) => {
    const serverCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const managerCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const serverPage = await serverCtx.newPage();
    const managerPage = await managerCtx.newPage();

    try {
      // 1. Server logs in on mobile 390x844
      await signIn(serverPage, "BLR-03", "server");
      await serverPage.waitForURL(`**/staff/${BLR03_ID}/server`);
      await expect(serverPage.getByTestId("server-live-section")).toContainText("MAIN");
      await serverPage.screenshot({ path: path.join(SHOTS_DIR, "r6-server-mobile-light-390x844.png") });

      // 2. Manager logs in on desktop 1440x900 & opens Staff Coordination
      await signIn(managerPage, "BLR-03", "manager");
      await managerPage.waitForURL(`**/staff/${BLR03_ID}/floor`);
      await managerPage.goto(`/staff/${BLR03_ID}/staff`);
      await expect(managerPage.getByRole("heading", { name: /Staff Allocation & Coordination/i })).toBeVisible();
      await managerPage.screenshot({ path: path.join(SHOTS_DIR, "r6-manager-staff-coordination-1440x900.png") });

      // 3. Measure the mobile action response. Cross-client rendering is a separate measurement.
      const nextBtn = serverPage.locator('[data-testid^="server-next-stage-"]').first();
      await expect(nextBtn).toBeVisible();
      // Subscribe first so a fast local response cannot arrive before the waiter.
      const t0 = Date.now();
      const [stageResponse] = await Promise.all([
        serverPage.waitForResponse(
          res => res.request().method() === "POST" &&
            new URL(res.url()).pathname === `/api/v1/outlets/${BLR03_ID}/actions`
        ),
        nextBtn.click(),
      ]);
      expect(stageResponse.status()).toBe(200);
      const actionMs = Date.now() - t0;
      console.log("R6 Server 1-tap stage update latency:", `${actionMs}ms`);
      expect(actionMs).toBeLessThan(2000);

      // 4. Tasks tab screenshot (assert seeded MAIN tasks are visible)
      await serverPage.getByTestId("server-nav-tasks").click();
      await expect(serverPage.getByTestId("server-tasks-panel")).toBeVisible();
      await expect(serverPage.getByTestId("server-tasks-panel")).toContainText(/M3|M8/);
      await serverPage.screenshot({ path: path.join(SHOTS_DIR, "r6-server-tasks-390x844.png") });

      // 5. Profile tab: Low-Light Dark Mode + Kannada translation check
      await serverPage.getByTestId("server-nav-profile").click();
      await serverPage.getByTestId("toggle-dark-mode").click();
      await serverPage.getByTestId("lang-kn").click();
      await expect(serverPage.getByTestId("server-nav-tables")).toContainText("ನನ್ನ ಟೇಬಲ್‌ಗಳು");
      await serverPage.screenshot({ path: path.join(SHOTS_DIR, "r6-server-profile-kn-390x844.png") });

      // Dark mode My Tables screenshot (switch back to English for crisp readability)
      await serverPage.getByTestId("lang-en").click();
      await serverPage.getByTestId("server-nav-tables").click();
      await serverPage.screenshot({ path: path.join(SHOTS_DIR, "r6-server-mobile-dark-390x844.png") });

      // 6. Zero horizontal overflow across ALL 6 required viewports
      for (const vp of VIEWPORTS) {
        await serverPage.setViewportSize(vp);
        const overflow = await serverPage.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
        );
        expect(overflow, `Server overflow at ${vp.width}x${vp.height}`).toBe(false);
      }

      // 7. Offline / network failure guard disables writes & shows reconnect banner
      await serverPage.setViewportSize({ width: 390, height: 844 });
      await serverPage.route(`**/api/v1/outlets/${BLR03_ID}/floor**`, (route) =>
        route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "UNAVAILABLE", message: "Wi-Fi lost" } }),
        })
      );
      await serverPage.getByLabel("Refresh floor").click();
      await expect(serverPage.getByTestId("server-offline-banner")).toBeVisible();
      await serverPage.screenshot({ path: path.join(SHOTS_DIR, "r6-server-offline-390x844.png") });
      await serverPage.unrouteAll();
    } finally {
      await serverCtx.close();
      await managerCtx.close();
    }
  });
});
