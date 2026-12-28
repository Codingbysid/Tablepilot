import { expect, Page, test } from "@playwright/test";

const BLR01_ID = "20000000-0000-0000-0000-000000000001";
const BLR02_ID = "20000000-0000-0000-0000-000000000002";

async function openDevTools(page: Page) {
  const dialog = page.getByRole("dialog", { name: /Testing Workspace/i });
  if (!(await dialog.isVisible().catch(() => false))) {
    await page.getByTestId("dev-tools-toggle").click();
    await expect(dialog).toBeVisible();
  }
  return dialog;
}

async function closeDevTools(page: Page) {
  const dialog = page.getByRole("dialog", { name: /Testing Workspace/i });
  if (await dialog.isVisible().catch(() => false)) {
    await page.getByRole("button", { name: "Close panel" }).click();
    await expect(dialog).toHaveCount(0);
  }
}

async function resetViaDevTools(page: Page) {
  const dialog = await openDevTools(page);
  await dialog.getByRole("button", { name: /Reset Fixture/i }).click();
  const confirm = page.getByRole("dialog", { name: /Reset demo fixture/i });
  await expect(confirm).toBeVisible();
  await confirm.getByRole("button", { name: "Reset Fixture" }).click();
  await expect(page.getByText(/Demo fixture reset to 19:30 IST/i)).toBeVisible();
  await closeDevTools(page);
}

async function advanceViaDevTools(page: Page, label: "+2 min" | "+5 min" | "+10 min") {
  const dialog = await openDevTools(page);
  await dialog.getByRole("button", { name: label }).click();
  await closeDevTools(page);
}

test.describe("BLR-01 Reference Demo (Two Browsers) & BLR-02 Isolation", () => {
  test("Branch 1: 19:30 join → 15–25m wait → reset/offer/ack/seat → 22m wait, 0m delay", async ({
    browser,
  }) => {
    const hostCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const guestCtx = await browser.newContext();
    const hostPage = await hostCtx.newPage();
    const guestPage = await guestCtx.newPage();

    await hostPage.goto("/staff/login");
    await hostPage.getByLabel("Outlet").selectOption("BLR-01");
    await hostPage.getByLabel("Role").selectOption("host");
    await hostPage.getByRole("button", { name: /Sign in/i }).click();
    await hostPage.waitForURL(`**/staff/${BLR01_ID}/floor`);
    await resetViaDevTools(hostPage);

    // T2 visibly shows protected reservation time on the floor
    await expect(hostPage.getByTestId("floor-table-T2")).toContainText(/Protected/i);

    // Guest joins QR waitlist as party of 4
    await guestPage.goto("/queue/blr-01");
    await guestPage.getByLabel("Your name").fill("Demo Walkin 4");
    await guestPage.getByLabel("Party size").selectOption("4");
    await guestPage.getByRole("button", { name: "Join Waitlist" }).click();
    await guestPage.waitForURL("**/queue/status/**");
    await expect(guestPage.getByTestId("queue-state-badge")).toHaveText("Wait 15–25 min");

    // Host reloads, switches to Waiting tab, selects party & verifies plain-language status
    await hostPage.reload();
    await hostPage.getByRole("tab", { name: /Waiting/i }).click();
    await expect(hostPage.getByText("Demo Walkin 4")).toBeVisible();
    await hostPage.getByText("Demo Walkin 4").click();
    await expect(hostPage.getByTestId("context-panel-queue")).toBeVisible();

    // Advance to 19:40 (+10m), select T3, mark departed
    await advanceViaDevTools(hostPage, "+10 min");
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:40 pm IST");
    await hostPage.getByText("Demo Walkin 4").isVisible().catch(() => undefined);
    await hostPage.getByRole("button", { name: "Clear selection" }).click().catch(() => undefined);
    await hostPage.getByTestId("floor-table-T3").click();
    await hostPage.getByRole("button", { name: /Guests left \(T3\)/i }).click();
    await expect(hostPage.getByTestId("context-panel-table")).toContainText(/Cleaning/i);

    // Advance to 19:45 (+5m), seat T4 booking
    await advanceViaDevTools(hostPage, "+5 min");
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:45 pm IST");
    await hostPage.getByRole("tab", { name: /Arrivals/i }).click();
    await hostPage.getByTestId("party-card-BLR01-ROOF6").click();
    await hostPage.getByRole("button", { name: /Check In \(BLR01-ROOF6\)/i }).click();
    await hostPage.getByRole("button", { name: /Seat \(BLR01-ROOF6\)/i }).click();

    // Advance to 19:50 (+5m), mark T3 ready and offer to waiting party
    await advanceViaDevTools(hostPage, "+5 min");
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:50 pm IST");
    await hostPage.getByRole("button", { name: "Clear selection" }).click().catch(() => undefined);
    await hostPage.getByTestId("floor-table-T3").click();
    await hostPage.getByRole("button", { name: /Table ready \(T3\)/i }).click();
    await expect(hostPage.getByText(/Completed: reset table/i)).toBeVisible();
    await expect(hostPage.getByTestId("floor-table-T3")).toHaveAttribute(
      "aria-label",
      /Available|Ready/i
    );
    await hostPage.getByRole("tab", { name: /Waiting/i }).click();
    await hostPage.getByText("Demo Walkin 4").click();
    await hostPage.getByTestId("floor-table-T3").click();
    await hostPage.getByRole("button", { name: /Offer T3/i }).click();

    // Guest sees ready offer and acknowledges (does NOT auto-seat)
    await expect(guestPage.getByRole("button", { name: /Acknowledge Ready Offer/i })).toBeVisible();
    await guestPage.getByRole("button", { name: /Acknowledge Ready Offer/i }).click();
    await expect(guestPage.getByText(/Offer acknowledged/i)).toBeVisible();

    // Advance to 19:52 (+2m), seat walk-in
    await advanceViaDevTools(hostPage, "+2 min");
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:52 pm IST");
    await hostPage.getByRole("button", { name: /Seat Offered Party/i }).click();
    await expect(guestPage.getByTestId("queue-state-badge")).toHaveText("You are seated");

    await hostCtx.close();
    await guestCtx.close();
  });

  test("Branch 2 & BLR-02 isolation: T3 overrun at 19:55 → Host checking; BLR-02 isolated", async ({
    browser,
  }) => {
    const hostCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const guestCtx = await browser.newContext();
    const hostPage = await hostCtx.newPage();
    const guestPage = await guestCtx.newPage();

    await hostPage.goto("/staff/login");
    await hostPage.getByLabel("Outlet").selectOption("BLR-01");
    await hostPage.getByLabel("Role").selectOption("host");
    await hostPage.getByRole("button", { name: /Sign in/i }).click();
    await hostPage.waitForURL(`**/staff/${BLR01_ID}/floor`);
    await resetViaDevTools(hostPage);

    await guestPage.goto("/queue/blr-01");
    await guestPage.getByLabel("Your name").fill("Branch2 Guest");
    await guestPage.getByLabel("Party size").selectOption("4");
    await guestPage.getByRole("button", { name: "Join Waitlist" }).click();
    await guestPage.waitForURL("**/queue/status/**");
    await expect(guestPage.getByTestId("queue-state-badge")).toHaveText("Wait 15–25 min");

    await advanceViaDevTools(hostPage, "+10 min");
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:40 pm IST");
    await advanceViaDevTools(hostPage, "+10 min");
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:50 pm IST");
    await advanceViaDevTools(hostPage, "+5 min");
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:55 pm IST");

    await expect(hostPage.getByTestId("floor-table-T3")).toContainText(/Overrun/i);
    await expect(guestPage.getByText(/Host checking/i).first()).toBeVisible();

    // BLR-02 Isolation
    await hostPage.goto("/staff/login");
    await hostPage.getByLabel("Outlet").selectOption("BLR-02");
    await hostPage.getByLabel("Role").selectOption("host");
    await hostPage.getByRole("button", { name: /Sign in/i }).click();
    await hostPage.waitForURL(`**/staff/${BLR02_ID}/floor`);
    await expect(hostPage.getByTestId("outlet-switcher")).toHaveValue(BLR02_ID);
    await expect(hostPage.getByText("Ananya Rao")).toHaveCount(0);
    await expect(hostPage.getByText("Branch2 Guest")).toHaveCount(0);

    await hostCtx.close();
    await guestCtx.close();
  });
});
