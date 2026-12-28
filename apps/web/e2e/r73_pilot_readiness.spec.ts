import { expect, Page, test } from "@playwright/test";

const BLR03 = "20000000-0000-0000-0000-000000000003";

async function signIn(page: Page, role: "host" | "manager" | "server") {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-03");
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
}

async function resetFixture(page: Page) {
  await page.getByTestId("dev-tools-toggle").click();
  await page.getByRole("button", { name: /Reset Fixture/i }).click();
  await page
    .getByRole("dialog", { name: /Reset demo fixture/i })
    .getByRole("button", { name: "Reset Fixture" })
    .click();
  await expect(page.getByText(/Demo fixture reset to 19:30 IST/i)).toBeVisible();
}

test.describe("R7.3 pilot readiness", () => {
  test("mobile host tabs switch Floor, Queue, and Alerts without horizontal overflow", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signIn(page, "host");
    await page.waitForURL(`**/staff/${BLR03}/floor`);

    await expect(page.getByTestId("host-mobile-tabs")).toBeVisible();
    await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();
    await expect(page.getByTestId("connection-status")).toContainText(/07:30|7:30/i);

    await page.getByTestId("host-mobile-tab-queue").click();
    await expect(page.getByRole("tab", { name: /Waiting/i })).toBeVisible();
    await page.getByRole("tab", { name: /Waiting/i }).click();
    await expect(page.getByTestId("party-card-Q03-MKR4")).toBeVisible();
    await expect(page.getByTestId("floor-canvas-svg")).toHaveCount(0);
    await expect(page.getByRole("navigation", { name: "Mobile navigation" })).toBeVisible();

    await page.getByTestId("host-mobile-tab-alerts").click();
    await expect(page.getByText(/Needs attention|All clear|running over|Unacknowledged/i).first()).toBeVisible();

    await page.getByTestId("host-mobile-tab-floor").click();
    await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
    );
    expect(overflow).toBe(false);
  });

  test("server last sync uses the server snapshot clock", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signIn(page, "server");
    await page.waitForURL(`**/staff/${BLR03}/server`);
    await expect(page.getByText(/Synced:|सिंक:|ಸಿಂಕ್:/i)).toBeVisible();
    await expect(page.locator("header")).toContainText(/7:30:00|07:30:00|7:30/i);
  });

  test("100-table host floor canvas renders without overlapping labels or overflow", async ({
    page,
  }) => {
    test.setTimeout(120000);
    await page.setViewportSize({ width: 1440, height: 900 });
    await signIn(page, "manager");
    await page.waitForURL(`**/staff/${BLR03}/floor`);
    await resetFixture(page);

    await page.goto(`/staff/${BLR03}/editor`);
    await expect(page.getByTestId("builder-canvas-svg")).toBeVisible();
    await page.getByRole("button", { name: "Import" }).click();
    await page.getByTestId("btn-fill-100-tables").click();
    await expect(page.getByTestId("builder-total-tables")).toContainText("100 tables");
    await page.getByTestId("save-draft-btn").click();
    await expect(page.getByTestId("builder-save-status")).toContainText(/Saved/i);
    await page.getByTestId("preview-publish-btn").click();
    await expect(page.getByTestId("publish-preview-dialog")).toBeVisible();
    await page.getByRole("button", { name: "Confirm & Publish" }).click();
    await expect(page.getByText(/Published floor version/i)).toBeVisible();

    await page.goto(`/staff/${BLR03}/floor`);
    const svg = page.getByTestId("floor-canvas-svg");
    await expect(svg).toBeVisible();
    await expect(svg.locator('[data-table-node="true"]')).toHaveCount(100);

    const geometry = await page.evaluate(() => {
      const nodes = Array.from(document.querySelectorAll('[data-table-node="true"]'));
      const boxes = nodes.map((node) => {
        const label = node.querySelector("text");
        const rect = (label ?? node).getBoundingClientRect();
        return { x: rect.x, y: rect.y, w: rect.width, h: rect.height, label: label?.textContent || "" };
      });
      let overlaps = 0;
      for (let i = 0; i < boxes.length; i += 1) {
        for (let j = i + 1; j < boxes.length; j += 1) {
          const a = boxes[i];
          const b = boxes[j];
          const separated =
            a.x + a.w <= b.x + 1 || b.x + b.w <= a.x + 1 || a.y + a.h <= b.y + 1 || b.y + b.h <= a.y + 1;
          if (!separated && a.w > 0 && b.w > 0) overlaps += 1;
        }
      }
      return {
        count: boxes.length,
        overlaps,
        overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
      };
    });
    expect(geometry.count).toBe(100);
    expect(geometry.overlaps).toBe(0);
    expect(geometry.overflow).toBe(false);

    await resetFixture(page);
    await expect(page.getByTestId("floor-canvas-svg").locator('[data-table-node="true"]')).toHaveCount(40);
  });
});
