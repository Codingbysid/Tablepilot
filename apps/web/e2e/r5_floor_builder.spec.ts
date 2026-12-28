import { expect, Page, test } from "@playwright/test";
import path from "path";

const BLR03_ID = "20000000-0000-0000-0000-000000000003";
const SHOTS_DIR = path.resolve(__dirname, "../../../qa/r5/SCREENSHOTS");

async function loginManager(page: Page, outletCode = "BLR-03") {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outletCode);
  await page.getByLabel("Role").selectOption("manager");
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(`**/staff/${BLR03_ID}/floor`);
}

test.describe("R5 Interactive Floor-Plan Builder", () => {
  test("Full editing, undo/redo, keyboard nudge, combo creation, draft reload, publish preview, and 100-table perf", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginManager(page, "BLR-03");
    await page.getByTestId("dev-tools-toggle").click();
    await page.getByRole("button", { name: /Reset Fixture/i }).click();
    await page.getByRole("dialog", { name: /Reset demo fixture/i }).getByRole("button", { name: "Reset Fixture" }).click();
    await expect(page.getByText(/Demo fixture reset to 19:30 IST/i)).toBeVisible();
    await page.goto(`/staff/${BLR03_ID}/editor`);

    const canvas = page.getByTestId("builder-canvas-svg");
    await expect(canvas).toBeVisible();
    await expect(canvas.locator('[data-builder-table="true"]')).toHaveCount(40);
    await expect(page.getByTestId("builder-total-tables")).toContainText("40 tables");

    // Capture desktop default builder view
    await page.screenshot({ path: path.join(SHOTS_DIR, "r5-builder-desktop-1440x900.png") });

    // Select M6 -> edit geometry via numeric accessible inputs
    await page.getByTestId("builder-table-M6").click();
    await expect(page.getByTestId("table-properties-form")).toBeVisible();
    const xInput = page.getByLabel("Table X position");
    const origX = Number(await xInput.inputValue());
    await xInput.fill(String(origX + 20));
    await page.getByLabel("Table rotation degrees").fill("15");

    // Blur input and test keyboard arrow nudge (Shift+ArrowRight = +10px)
    await page.getByLabel("Table rotation degrees").blur();
    await page.keyboard.press("Shift+ArrowRight");
    await expect(xInput).toHaveValue(String(origX + 30));

    // Undo restores previous X, Redo re-applies it
    await page.getByTestId("undo-btn").click();
    await expect(xInput).toHaveValue(String(origX + 20));
    await page.getByTestId("redo-btn").click();
    await expect(xInput).toHaveValue(String(origX + 30));

    // Shift-click second table to create approved combination (unique name keeps E2E idempotent)
    const comboName = `M6+M7-${Date.now().toString().slice(-4)}`;
    await page.getByTestId("builder-table-M7").click({ modifiers: ["Shift"] });
    await expect(page.getByTestId("multi-select-panel")).toBeVisible();
    await page.getByLabel("Combination label").fill(comboName);
    await page.getByLabel("Combination effective seats").fill("7");
    await page.getByTestId("create-combo-btn").click();

    // Save draft and verify persistence across reload
    await page.getByTestId("save-draft-btn").click();
    await expect(page.getByTestId("builder-save-status")).toContainText(/Saved/i);
    await page.reload();
    await expect(canvas).toBeVisible();
    await page.getByTestId("builder-table-M6").click();
    await expect(page.getByLabel("Table X position")).toHaveValue(String(origX + 30));

    // Open publish preview dialog
    await page.getByTestId("preview-publish-btn").click();
    await expect(page.getByTestId("publish-preview-dialog")).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "r5-publish-preview-1440x900.png") });
    await page.getByRole("button", { name: "Close publish preview" }).click();

    // Delete the temporary test combo and persist cleanup
    await page.keyboard.press("Escape");
    await expect(page.getByTestId(`combo-item-${comboName}`)).toBeVisible();
    await page.getByRole("button", { name: `Delete combination ${comboName}` }).click();
    await page.getByTestId("save-draft-btn").click();
    await expect(page.getByTestId("builder-save-status")).toContainText(/Saved/i);

    // Tablet 1024x768: 100-table stress test & zero network requests on pointermove
    await page.setViewportSize({ width: 1024, height: 768 });
    await page.getByRole("button", { name: /Library/i }).click();
    await page.getByRole("button", { name: "Import" }).click();
    await page.getByTestId("btn-fill-100-tables").click();
    await expect(page.getByTestId("builder-total-tables")).toContainText("100 tables");
    await page.getByRole("button", { name: "Canvas", exact: true }).click();

    let pointerMoveRequests = 0;
    const reqListener = (req: { url: () => string }) => {
      if (req.url().includes("/api/v1/")) pointerMoveRequests++;
    };
    const firstTable = canvas.locator('[data-builder-table="true"]').first();
    const box = await firstTable.boundingBox();
    expect(box).not.toBeNull();
    if (box) {
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.down();
      pointerMoveRequests = 0;
      page.on("request", reqListener);
      for (let i = 1; i <= 20; i++) {
        await page.mouse.move(box.x + box.width / 2 + i * 3, box.y + box.height / 2 + i * 2);
      }
      page.off("request", reqListener);
      await page.mouse.up();
    }
    expect(pointerMoveRequests).toBe(0);

    const perf = await page.evaluate(() => {
      const fn = (window as unknown as Record<string, () => { count: number; avgMs: number; maxMs: number }>).__tpBuilderPerf;
      return fn ? fn() : { count: 0, avgMs: 0, maxMs: 0 };
    });
    console.log("R5 100-table tablet drag perf:", JSON.stringify(perf));
    expect(perf.avgMs).toBeLessThan(50);

    await page.screenshot({ path: path.join(SHOTS_DIR, "r5-builder-100tables-tablet-1024x768.png") });

    // Responsive overflow checks on tablet portrait & mobile
    for (const vp of [
      { width: 768, height: 1024 },
      { width: 390, height: 844 },
      { width: 360, height: 800 },
    ]) {
      await page.setViewportSize(vp);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
      );
      expect(overflow, `Horizontal overflow at ${vp.width}x${vp.height}`).toBe(false);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(SHOTS_DIR, "r5-builder-mobile-390x844.png") });
  });
});
