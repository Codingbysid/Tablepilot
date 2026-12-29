import { expect, test } from "@playwright/test";

test("password sign-in explains missing and incorrect credentials", async ({ page }) => {
  const bodies: Array<{ user_id: string }> = [];
  await page.route("**/api/v1/health", (route) =>
    route.fulfill({ json: { status: "ok", demo_features_enabled: false } })
  );
  await page.route("**/api/v1/auth/login", (route) => {
    bodies.push(route.request().postDataJSON());
    return route.fulfill({
      status: 401,
      json: { error: { code: "INVALID_CREDENTIALS", message: "Staff sign-in failed." } },
    });
  });
  const healthLoaded = page.waitForResponse("**/api/v1/health");
  await page.goto("/staff/login");
  await healthLoaded;

  await page.getByLabel("Outlet code").fill("BLR-01");
  const submit = page.getByRole("button", { name: "Sign in (BLR-01)" });
  const alert = page.locator("main").getByRole("alert");
  await submit.click();
  await expect(alert).toHaveText("Enter your staff ID and password.");

  await page.getByLabel("Staff ID", { exact: true }).fill(" blr01-host ");
  await submit.click();
  await expect(alert).toHaveText("Enter your password.");

  await page.getByLabel("Password", { exact: true }).fill("short");
  await submit.click();
  await expect(alert).toHaveText("Password must be at least 8 characters.");
  expect(bodies).toHaveLength(0);

  await page.getByLabel("Password", { exact: true }).fill("wrong-password");
  await submit.click();
  await expect(alert).toHaveText("Staff ID or password is incorrect for BLR-01.");
  expect(bodies.map((b) => b.user_id)).toEqual(["blr01-host"]);

  await expect(page.getByLabel("Outlet code")).toHaveValue("BLR-01");
});
