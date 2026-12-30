import { test, expect } from "@playwright/test";

test("R9.1 P0-01/M-04/L-01/L-02: Onboard with custom weekly hours, clear cookies, and sign back in", async ({
  browser,
}) => {
  const ctx = await browser.newContext({ viewport: { width: 1340, height: 860 } });
  const page = await ctx.newPage();

  const suffix = Math.random().toString(36).slice(2, 7);
  const userId = `owner_${suffix}`;
  const password = "StrongPassword123!";

  // 1. Verify queue page has no "optional for demo" wording (L-01)
  await page.goto("/queue/blr-01");
  await expect(page.locator("body")).not.toContainText(/optional for demo/i);

  // 2. Complete onboarding with Monday closed (M-04) and capture generated outlet code (P0-01)
  await page.goto("/staff/onboarding");
  await page.getByLabel("Restaurant name").fill(`Bistro ${suffix}`);
  await page.getByLabel("Outlet name").fill(`Indiranagar ${suffix}`);
  await page.getByLabel("Address").fill("100 Feet Road, Indiranagar");
  await page.getByLabel("Owner staff ID").fill(userId);
  await page.getByLabel("Owner name").fill(`Owner ${suffix}`);
  await page.getByLabel("Owner password").fill(password);
  await page.getByRole("button", { name: /Save and continue/i }).click();

  const codeEl = page.getByTestId("onboarding-outlet-code");
  await expect(codeEl).toBeVisible({ timeout: 10000 });
  const outletCode = (await codeEl.innerText()).trim();
  expect(outletCode.length).toBeGreaterThanOrEqual(4);

  // Mark Monday closed (weekday 0) in editable weekly calendar
  const monClosed = page.getByTestId("day-closed-0");
  await expect(monClosed).toBeVisible();
  await monClosed.check();
  await page.getByRole("button", { name: /Save hours/i }).click();

  // Complete remaining steps (Floor -> Policies -> Staff -> Activate)
  await page.getByRole("button", { name: /Create floor and continue/i }).click();
  await page.getByRole("button", { name: /Save policy defaults/i }).click();
  await page.getByRole("button", { name: /Review setup/i }).click();
  await page.getByRole("button", { name: /Activate restaurant/i }).click();
  await expect(page.getByText(/Outlet activated in SHADOW mode/i)).toBeVisible({ timeout: 10000 });

  // 3. Fresh browser session (zero cookies) -> sign back in with generated outlet code
  await ctx.close();
  const freshCtx = await browser.newContext({ viewport: { width: 1340, height: 860 } });
  const freshPage = await freshCtx.newPage();

  const healthPromise = freshPage.waitForResponse((r) => r.url().includes("/health"));
  await freshPage.goto(`/staff/login?outlet=${encodeURIComponent(outletCode)}`);
  const healthRes = await healthPromise;
  const healthJson = (await healthRes.json().catch(() => ({}))) as {
    demo_features_enabled?: boolean;
    data?: { demo_features_enabled?: boolean };
  };
  const isDemo = Boolean(healthJson.demo_features_enabled ?? healthJson.data?.demo_features_enabled);
  const pwToggle = freshPage.getByLabel(/Sign in with staff ID and password/i);
  if (isDemo) {
    await expect(pwToggle).toBeVisible({ timeout: 10000 });
    await pwToggle.check();
  }
  const outletControl = freshPage.locator("#outlet-code");
  await expect(outletControl).toBeVisible({ timeout: 10000 });
  if ((await outletControl.evaluate((el) => el.tagName)) === "INPUT") {
    await outletControl.fill(outletCode);
    await expect(freshPage.locator("body")).not.toContainText(/select.*role/i);
  } else {
    await expect(outletControl).toHaveValue(outletCode, { timeout: 10000 });
  }
  await freshPage.getByLabel(/^Staff ID$/i).fill(userId);
  await freshPage.getByLabel(/^Password$/i).fill(password);
  await freshPage.getByRole("button", { name: /^Sign in/i }).click();
  await freshPage.waitForURL(/\/staff\/[^/]+\/owner/, { timeout: 10000 });
  await expect(freshPage.getByTestId("outlet-code-badge")).toHaveText(outletCode, { timeout: 10000 });
  await expect(freshPage.locator("body")).toContainText(`Indiranagar ${suffix}`);

  // Navigate via UI to the live floor and confirm it loads the onboarded tables
  await freshPage.getByRole("link", { name: /Live Floor/i }).first().click();
  await freshPage.waitForURL(/\/staff\/[^/]+\/floor/, { timeout: 10000 });
  await expect(freshPage.getByText("T1", { exact: true }).first()).toBeVisible({ timeout: 10000 });

  await freshCtx.close();
});
