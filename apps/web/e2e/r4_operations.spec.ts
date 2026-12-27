import { expect, test } from "@playwright/test";
import path from "path";

const BLR03_ID = "20000000-0000-0000-0000-000000000003";
const SHOTS_DIR = path.resolve(__dirname, "../../../qa/r4/SCREENSHOTS");

test.describe("R4 Walk-ins, Waitlist & Reservations Timeline", () => {
  test("Add Walk-in live calculator, Waitlist filters, and 15-min Reservation Timeline", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/staff/login");
    await page.getByLabel("Outlet").selectOption("BLR-03");
    await page.getByLabel("Role").selectOption("host");
    await page.getByRole("button", { name: /Sign in/i }).click();
    await page.waitForURL(`**/staff/${BLR03_ID}/floor`);
    await expect(page.getByTestId("floor-canvas-svg")).toBeVisible();

    // 1. Open Add Walk-in sheet via keyboard shortcut 'W'
    await page.keyboard.press("w");
    const preview = page.getByTestId("walkin-live-preview");
    await expect(preview).toBeVisible();
    await expect(preview).toContainText(/Ready to seat now/i);
    await page.screenshot({ path: path.join(SHOTS_DIR, "r4-walkin-calculator-1440x900.png") });
    await page.getByRole("button", { name: "Close panel" }).click();

    // 2. Navigate to Waitlist & verify filters
    await page.getByRole("link", { name: "Waitlist" }).click();
    await page.waitForURL(`**/staff/${BLR03_ID}/waitlist`);
    await expect(page.getByRole("heading", { name: /Waitlist/i })).toBeVisible();
    await page.getByRole("tab", { name: "Longest waiting" }).click();
    await page.screenshot({ path: path.join(SHOTS_DIR, "r4-waitlist-1440x900.png") });

    // 3. Navigate to Reservations -> Timeline view
    await page.getByRole("link", { name: "Reservations" }).click();
    await page.waitForURL(`**/staff/${BLR03_ID}/reservations`);
    await expect(page.getByRole("heading", { name: "Reservations" })).toBeVisible();
    await page.getByRole("button", { name: "Timeline" }).click();
    await expect(page.getByTestId("reservation-timeline")).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS_DIR, "r4-reservation-timeline-1440x900.png") });
  });
});
