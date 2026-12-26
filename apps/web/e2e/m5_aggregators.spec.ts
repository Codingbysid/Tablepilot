import { expect, test } from "@playwright/test";

const BLR01_ID = "20000000-0000-0000-0000-000000000001";

test("M5: Conflicting District booking triggers reconciliation banner and resolves live", async ({
  page,
}) => {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-01");
  await page.getByLabel("Role").selectOption("host");
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(`**/staff/${BLR01_ID}/floor`);

  await page.getByRole("button", { name: /Reset Fixture/i }).click();
  await expect(page.getByText(/Demo fixture reset to 19:30 IST/i)).toBeVisible();

  // Trigger simulated conflicting District booking at 20:00 IST step-free
  await page.getByRole("button", { name: /Simulate Conflicting District Booking/i }).click();
  const banner = page.getByTestId("external-conflicts-banner");
  await expect(banner).toBeVisible();
  await expect(banner).toContainText("District");

  // Resolve conflict live and verify banner clears
  await banner.getByRole("button", { name: "Resolve Conflict" }).first().click();
  await expect(page.getByText(/interval pause lifted/i)).toBeVisible();
  await expect(banner).toHaveCount(0);
});
