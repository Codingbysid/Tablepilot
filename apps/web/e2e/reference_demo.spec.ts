import { expect, test } from "@playwright/test";

const BLR01_ID = "20000000-0000-0000-0000-000000000001";
const BLR02_ID = "20000000-0000-0000-0000-000000000002";

test.describe("BLR-01 Reference Demo (Two Browsers) & BLR-02 Isolation", () => {
  test("Branch 1: 19:30 join → 15–25m wait → reset/offer/ack/seat → 22m wait, 0m delay", async ({
    browser,
  }) => {
    const hostCtx = await browser.newContext();
    const guestCtx = await browser.newContext();
    const hostPage = await hostCtx.newPage();
    const guestPage = await guestCtx.newPage();

    // Host signs into BLR-01 and resets fixture to 19:30 IST
    await hostPage.goto("/staff/login");
    await hostPage.getByLabel("Outlet").selectOption("BLR-01");
    await hostPage.getByLabel("Role").selectOption("host");
    await hostPage.getByRole("button", { name: /Sign in/i }).click();
    await hostPage.waitForURL(`**/staff/${BLR01_ID}/floor`);
    await hostPage.getByRole("button", { name: /Reset Fixture/i }).click();
    await expect(hostPage.getByText(/Demo fixture reset to 19:30 IST/i)).toBeVisible();

    // Confirm T2 shows Ready now · protected at 8 pm
    await expect(hostPage.getByText(/Ready now · protected at 8 pm/i).first()).toBeVisible();

    // Guest joins QR waitlist as party of 4
    await guestPage.goto("/queue/blr-01");
    await guestPage.getByLabel("Your name").fill("Demo Walkin 4");
    await guestPage.getByLabel("Party size").selectOption("4");
    await guestPage.getByRole("button", { name: "Join Waitlist" }).click();
    await guestPage.waitForURL("**/queue/status/**");
    await expect(guestPage.getByTestId("queue-state-badge")).toHaveText("Wait 15–25 min");

    // Host refreshes and verifies recommendation explains T2 protected / T3 occupied
    await hostPage.reload();
    await expect(hostPage.getByText("T2_PROTECTED")).toBeVisible();
    await expect(hostPage.getByText("T3_OCCUPIED")).toBeVisible();

    // Advance to 19:40 (+10m), select T3, mark departed
    await hostPage.getByRole("button", { name: "+10 min" }).click();
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:40 pm IST");
    await hostPage.getByRole("button", { name: /T3 · 4 seats/i }).click();
    await hostPage.getByRole("button", { name: /Guests left \(T3\)/i }).click();
    await expect(hostPage.getByText(/CLEANING/i).first()).toBeVisible();

    // Advance to 19:45 (+5m), seat T4 booking
    await hostPage.getByRole("button", { name: "+5 min" }).click();
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:45 pm IST");
    await hostPage.getByRole("button", { name: /Check In \(BLR01-ROOF6\)/i }).click();
    await hostPage.getByRole("button", { name: /Seat \(BLR01-ROOF6\)/i }).click();

    // Advance to 19:50 (+5m), reset T3 and issue offer
    await hostPage.getByRole("button", { name: "+5 min" }).click();
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:50 pm IST");
    await hostPage.getByRole("button", { name: /T3 · 4 seats/i }).click();
    await hostPage.getByRole("button", { name: /Table ready \(T3\)/i }).click();
    await hostPage.getByRole("button", { name: /T3 · 4 seats/i }).click();
    await hostPage.getByRole("button", { name: /Offer T3/i }).click();

    // Guest sees ready offer and acknowledges (does NOT auto-seat)
    await expect(guestPage.getByRole("button", { name: /Acknowledge Ready Offer/i })).toBeVisible();
    await guestPage.getByRole("button", { name: /Acknowledge Ready Offer/i }).click();
    await expect(guestPage.getByText(/Offer acknowledged/i)).toBeVisible();

    // Advance to 19:52 (+2m), seat walk-in
    await hostPage.getByRole("button", { name: "+2 min" }).click();
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:52 pm IST");
    await hostPage.getByRole("button", { name: /Seat Offered Party/i }).click();
    await expect(guestPage.getByTestId("queue-state-badge")).toHaveText("You are seated");

    await hostCtx.close();
    await guestCtx.close();
  });

  test("Branch 2 & BLR-02 isolation: T3 overrun at 19:55 → Host checking; BLR-02 isolated", async ({
    browser,
  }) => {
    const hostCtx = await browser.newContext();
    const guestCtx = await browser.newContext();
    const hostPage = await hostCtx.newPage();
    const guestPage = await guestCtx.newPage();

    await hostPage.goto("/staff/login");
    await hostPage.getByLabel("Outlet").selectOption("BLR-01");
    await hostPage.getByLabel("Role").selectOption("host");
    await hostPage.getByRole("button", { name: /Sign in/i }).click();
    await hostPage.waitForURL(`**/staff/${BLR01_ID}/floor`);
    await hostPage.getByRole("button", { name: /Reset Fixture/i }).click();
    await expect(hostPage.getByText(/Demo fixture reset to 19:30 IST/i)).toBeVisible();

    await guestPage.goto("/queue/blr-01");
    await guestPage.getByLabel("Your name").fill("Branch2 Guest");
    await guestPage.getByLabel("Party size").selectOption("4");
    await guestPage.getByRole("button", { name: "Join Waitlist" }).click();
    await guestPage.waitForURL("**/queue/status/**");
    await expect(guestPage.getByTestId("queue-state-badge")).toHaveText("Wait 15–25 min");

    // Advance 25 min -> 19:55 IST with T3 still occupied
    await hostPage.getByRole("button", { name: "+10 min" }).click();
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:40 pm IST");
    await hostPage.getByRole("button", { name: "+10 min" }).click();
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:50 pm IST");
    await hostPage.getByRole("button", { name: "+5 min" }).click();
    await expect(hostPage.getByTestId("outlet-clock")).toHaveText("07:55 pm IST");

    await expect(hostPage.getByText(/OVERRUN/i).first()).toBeVisible();
    await expect(guestPage.getByText(/Host checking/i).first()).toBeVisible();

    // BLR-02 Isolation: switch to BLR-02 host and verify zero BLR-01 data
    await hostPage.goto("/staff/login");
    await hostPage.getByLabel("Outlet").selectOption("BLR-02");
    await hostPage.getByLabel("Role").selectOption("host");
    await hostPage.getByRole("button", { name: /Sign in/i }).click();
    await hostPage.waitForURL(`**/staff/${BLR02_ID}/floor`);
    await expect(hostPage.getByText("BLR-02").first()).toBeVisible();
    await expect(hostPage.getByText("Ananya Rao")).toHaveCount(0);
    await expect(hostPage.getByText("Branch2 Guest")).toHaveCount(0);

    await hostCtx.close();
    await guestCtx.close();
  });
});
