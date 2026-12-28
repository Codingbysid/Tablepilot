import { expect, test } from "@playwright/test";

const BLR01_ID = "20000000-0000-0000-0000-000000000001";

test("M5: Conflicting District booking triggers reconciliation banner and resolves live", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-01");
  await page.getByLabel("Role").selectOption("host");
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(`**/staff/${BLR01_ID}/floor`);

  // Open non-production testing workspace to reset fixture & simulate conflict
  await page.getByTestId("dev-tools-toggle").click();
  const devDialog = page.getByRole("dialog", { name: /Testing Workspace/i });
  await expect(devDialog).toBeVisible();

  await devDialog.getByRole("button", { name: /Reset Fixture/i }).click();
  const confirm = page.getByRole("dialog", { name: /Reset demo fixture/i });
  await expect(confirm).toBeVisible();
  await confirm.getByRole("button", { name: "Reset Fixture" }).click();
  await expect(page.getByText(/Demo fixture reset to 19:30 IST/i)).toBeVisible();

  await devDialog.getByRole("button", { name: /Simulate Conflicting District Booking/i }).click();
  await page.getByRole("button", { name: "Close panel" }).click();

  const banner = page.getByTestId("external-conflicts-banner");
  await expect(banner).toBeVisible();
  await expect(banner).toContainText("District");

  await banner.getByRole("button", { name: "Resolve Conflict" }).first().click();
  await expect(page.getByText(/interval pause lifted/i)).toBeVisible();
  await expect(banner).toHaveCount(0);
});
