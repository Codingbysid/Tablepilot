import { expect, test } from "@playwright/test";

test("BLR-03 waitlist sends the displayed table and pauses offers during edits", async ({ page }) => {
  const outlet = "20000000-0000-0000-0000-000000000003";
  const root = `/api/v1/outlets/${outlet}`;
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-03");
  await page.getByLabel("Role").selectOption("host");
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(`**/staff/${outlet}/floor`);
  const nextFloor = page.waitForResponse(
    (r) => new URL(r.url()).pathname === root + "/context" && r.ok()
  );
  await page.goto(`/staff/${outlet}/waitlist`);
  const floor = await (await nextFloor).json();
  await page.getByTestId("party-card-Q03-MKR4").click();
  const offers = page.getByRole("button", { name: /^Offer [A-Z]+[0-9]+$/ });
  await expect(offers.first()).toBeVisible();
  const size = page.getByRole("spinbutton", { name: "Party size" });
  await size.fill("6");
  await expect(page.getByText("Save changes before offering a table.")).toBeVisible();
  await expect(offers).toHaveCount(0);
  await size.fill("4");
  const label = (await offers.first().innerText()).replace(/^Offer /, "");
  const row = floor.tables.find((t: { label: string }) => t.label === label);
  expect(row).toBeDefined();
  // Capture the real browser's request without changing the shared dinner fixture.
  await page.route("**" + root + "/actions", route => route.fulfill({
    status: 409,
    json: { error: { code: "TABLE_NOT_SAFE_FOR_OFFER", message: "Table just taken" } },
  }));
  const outbound = page.waitForRequest(r => r.method() === "POST" && r.url().endsWith(root + "/actions"));
  await offers.first().click();
  expect((await outbound).postDataJSON()).toMatchObject({
    action: "issue_offer", payload: { table_id: row.id },
  });
  await expect(page.getByText("Table just taken", { exact: true })).toBeVisible();
});
