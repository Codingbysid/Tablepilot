import { expect, test } from "@playwright/test";

const BLR01 = "20000000-0000-0000-0000-000000000001";

async function signIn(page: import("@playwright/test").Page, outlet: string, role: string) {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outlet);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(/\/staff\/[0-9a-f-]{36}\//);
}

test("R8: Mobile reservation cards at 360px/390px, tablet check, and End-of-Service modal", async ({
  page,
}) => {
  await signIn(page, "BLR-01", "manager");

  // Desktop: End-of-Service modal opens and shows open items
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/staff/${BLR01}/floor`);
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });
  await page.getByRole("button", { name: /End of Service/i }).click();
  await expect(page.getByTestId("end-of-service-modal")).toBeVisible();
  await expect(page.getByTestId("end-of-service-modal")).toContainText(/Unresolved reservations|Open reservations/i);
  await page.keyboard.press("Escape");

  // Mobile 360x800: Reservation Cards with ZERO horizontal overflow
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(`/staff/${BLR01}/reservations`);
  await expect(page.getByTestId("mobile-reservation-card").first()).toBeVisible({ timeout: 15000 });
  const overflow360 = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth
  );
  expect(overflow360).toBeLessThanOrEqual(1);

  // Mobile 390x844
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow390 = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth
  );
  expect(overflow390).toBeLessThanOrEqual(1);

  // Tablet 768x1024 and 1024x768
  await page.setViewportSize({ width: 768, height: 1024 });
  await expect(page.getByRole("heading", { name: /^Reservations$/i })).toBeVisible();
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto(`/staff/${BLR01}/floor`);
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });
});
