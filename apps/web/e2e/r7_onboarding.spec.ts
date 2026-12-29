import { expect, test } from "@playwright/test";

test("AUD-H03 onboarding completes steps 1 through 6 without 401", async ({ page }) => {
  const unique = Date.now().toString(36);
  const ownerId = `onb-owner-${unique}`;

  await page.goto("/staff/onboarding");
  await expect(page.getByRole("heading", { name: "Restaurant onboarding" })).toBeVisible();
  await expect(page.getByText("Step 1 of 6")).toBeVisible();

  // Step 1: Restaurant details
  await page.getByLabel("Restaurant name").fill(`TablePilot E2E ${unique}`);
  await page.getByLabel("Outlet name").fill(`E2E Bistro ${unique}`);
  await page.getByLabel("Address").fill("100 Indiranagar Road, Bengaluru");
  await page.getByLabel("Timezone").fill("Asia/Kolkata");
  await page.getByLabel("Owner staff ID").fill(ownerId);
  await page.getByLabel("Owner name").fill("E2E Owner");
  await page.getByLabel("Owner password").fill("strong-onb-pass-1");
  await page.getByRole("button", { name: "Save and continue" }).click();

  // Step 2: Operating hours (requires authenticated cookie issued by /onboarding/start)
  await expect(page.getByText("Step 2 of 6")).toBeVisible();
  await page.getByRole("button", { name: "Save hours" }).click();

  // Step 3: Floor and tables
  await expect(page.getByText("Step 3 of 6")).toBeVisible();
  await page.getByLabel("Main dining tables").fill("4");
  await page.getByRole("button", { name: "Create floor and continue" }).click();

  // Step 4: Service policy
  await expect(page.getByText("Step 4 of 6")).toBeVisible();
  await page.getByRole("button", { name: "Save policy defaults" }).click();

  // Step 5: Staff invitations
  await expect(page.getByText("Step 5 of 6")).toBeVisible();
  await page.getByRole("button", { name: "Review setup" }).click();

  // Step 6: Review and activate
  await expect(page.getByText("Step 6 of 6")).toBeVisible();
  await page.getByRole("button", { name: "Activate restaurant" }).click();

  await expect(page.getByText(/Outlet activated in SHADOW mode/i)).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId("onboarding-outlet-code")).toBeVisible();
  await page.getByRole("link", { name: "Staff Sign-In" }).click();
  await expect(page).toHaveURL(/\/staff\/login/, { timeout: 15000 });
});
