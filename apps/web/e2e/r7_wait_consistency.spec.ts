import { expect, test } from "@playwright/test";

const BLR03 = "20000000-0000-0000-0000-000000000003";

test("Meera waitlist card and recommendation share the current operational status", async ({ page }) => {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-03");
  await page.getByLabel("Role").selectOption("host");
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(`**/staff/${BLR03}/floor`);
  await page.getByRole("tab", { name: /Waiting/i }).click();
  await page.getByTestId("party-card-Q03-MKR4").click();
  const card = page.getByTestId("party-card-Q03-MKR4");
  const cardText = await card.innerText();
  const panel = page.getByTestId("context-panel-queue");
  await expect(panel).toBeVisible();
  const panelText = await panel.innerText();
  if (/Ready now/i.test(cardText)) {
    expect(panelText).toMatch(/Ready now|Offer M7|Seat/i);
    expect(panelText).not.toMatch(/Wait 15/);
  } else {
    expect(cardText).toMatch(/Now \d+–\d+m|Checking|Ready now/);
    expect(panelText).not.toMatch(/Ready now — M7 available/);
  }
  if (!/Now 15–25m/.test(cardText)) {
    await expect(card.getByText(/Quoted 15–25m/)).toBeVisible();
  }

  await page.getByTestId("party-card-Q03-KVI4").click();
  await expect(page.getByTestId("context-panel-queue")).toContainText(/Offered|G5/i);
  await expect(page.getByTestId("context-panel-queue")).not.toContainText(/Ready now: M7/i);
});
