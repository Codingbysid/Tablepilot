import { expect, test } from "@playwright/test";

const BLR01 = "20000000-0000-0000-0000-000000000001";

async function signIn(page: import("@playwright/test").Page, outlet: string, role: string) {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outlet);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(/\/staff\/[0-9a-f-]{36}\//);
}

test("R9: CSV import preview/commit (NEEDS_REVIEW), Owner Pilot & Readiness panel", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await signIn(page, "BLR-01", "owner");

  // CSV Import flow on Reservations page
  await page.goto(`/staff/${BLR01}/reservations`);
  await page.getByRole("button", { name: /Import CSV/i }).click();
  await expect(page.getByTestId("reservation-import-modal")).toBeVisible();
  const suffix = Date.now().toString(36);
  const csv = [
    "external_ref,source,guest_display_name,contact_value,date,time,party_size,status,section_preference,required_features,service_notes,table_label",
    `E2E-OK-${suffix},PHONE,E2E Valid Guest,+919845001122,2027-01-09,21:00,2,CONFIRMED,,,,`,
    `E2E-REV-${suffix},ZOMATO,E2E Review Guest,,2027-01-09,21:00,4,CONFIRMED,,unknown_req,,`,
  ].join("\n");
  await page.getByTestId("csv-import-textarea").fill(csv);
  await page.getByRole("button", { name: /Preview Import/i }).click();
  await expect(page.getByTestId("csv-import-preview")).toContainText(/Valid:\s*1/i);
  await expect(page.getByTestId("csv-import-preview")).toContainText(/Conflict.*:\s*1/i);
  await page.getByRole("button", { name: /Confirm & Import/i }).click();
  await expect(page.getByTestId("csv-import-result")).toContainText(/1 confirmed, 1 routed to Needs Review/i);
  await page.keyboard.press("Escape");

  // Owner Pilot & Readiness tab
  await page.goto(`/staff/${BLR01}/owner`);
  await page.getByRole("tab", { name: /Pilot & Readiness/i }).click();
  await expect(page.getByTestId("owner-pilot-section")).toBeVisible();
  await expect(page.getByTestId("owner-pilot-mode-badge")).toBeVisible();
  await expect(page.getByTestId("owner-pilot-section")).toContainText(/Pre-Activation Gate/i);
});
