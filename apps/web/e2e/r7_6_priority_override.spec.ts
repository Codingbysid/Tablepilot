import { expect, test } from "@playwright/test";
import crypto from "crypto";

const BLR01 = "20000000-0000-0000-0000-000000000001";

async function apiLogin(
  request: import("@playwright/test").APIRequestContext,
  role: string
) {
  const res = await request.post("/api/v1/auth/demo-login", {
    data: { outlet_code: "BLR-01", role },
  });
  expect(res.ok()).toBeTruthy();
  const body = (await res.json()) as { session_token: string };
  return { Authorization: `Bearer ${body.session_token}` };
}

test("R7.6: host is blocked without override button; manager authorises override via modal", async ({
  page,
  request,
}) => {
  // Seed BLR-01 with Older Two (14:00Z) and Newer Two (14:01Z)
  const hostHdr = await apiLogin(request, "host");
  const rst = await request.post(`/api/v1/outlets/${BLR01}/demo-reset`, {
    headers: hostHdr,
  });
  expect(rst.ok()).toBeTruthy();

  const older = await request.post(`/api/v1/outlets/${BLR01}/actions`, {
    headers: { ...hostHdr, "Idempotency-Key": `e2e-old-${crypto.randomUUID()}` },
    data: {
      action: "staff_join_queue",
      payload: { party_size: 2, guest_display_name: "Older Two" },
    },
  });
  expect(older.status()).toBe(201);

  const clk = await request.post(`/api/v1/outlets/${BLR01}/demo-clock`, {
    headers: hostHdr,
    data: { set_time_utc: "2027-01-09T14:01:00Z" },
  });
  expect(clk.ok()).toBeTruthy();

  const newer = await request.post(`/api/v1/outlets/${BLR01}/actions`, {
    headers: { ...hostHdr, "Idempotency-Key": `e2e-new-${crypto.randomUUID()}` },
    data: {
      action: "staff_join_queue",
      payload: { party_size: 2, guest_display_name: "Newer Two" },
    },
  });
  expect(newer.status()).toBe(201);

  await page.setViewportSize({ width: 1440, height: 900 });

  // 1. Host tries to offer T1 to Newer Two -> blocked inline, NO override dialog
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-01");
  await page.getByLabel("Role").selectOption("host");
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(`**/staff/${BLR01}/floor`);
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });

  await page.getByRole("tab", { name: /Waiting/i }).click();
  await page.getByText("Newer Two").first().click();
  await expect(page.getByTestId("context-panel-queue")).toBeVisible();
  await page.getByRole("button", { name: /^T1 \(2\)$/i }).click();
  await page.getByRole("button", { name: /^Offer T1$/i }).click();

  await expect(page.getByTestId("priority-override-dialog")).toHaveCount(0);
  const blocked = page.getByTestId("priority-blocked-alert");
  await expect(blocked).toBeVisible();
  await expect(blocked).toContainText("Older Two");
  await expect(blocked).toContainText(/manager or captain override/i);

  // 2. Manager tries to seat Newer Two on T1 -> override dialog opens, requires reason, completes seating
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption("BLR-01");
  await page.getByLabel("Role").selectOption("manager");
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(`**/staff/${BLR01}/floor`);
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });

  await page.getByRole("tab", { name: /Waiting/i }).click();
  await page.getByText("Newer Two").first().click();
  await expect(page.getByTestId("context-panel-queue")).toBeVisible();
  await page.getByRole("button", { name: /^T1 \(2\)$/i }).click();
  await page.getByRole("button", { name: /^Seat at T1$/i }).click();

  const dialog = page.getByTestId("priority-override-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("T1");
  await expect(dialog).toContainText("Older Two");
  await expect(dialog).toContainText(/cannot bypass occupied tables/i);

  const confirmBtn = dialog.getByRole("button", { name: /Confirm override/i });
  await expect(confirmBtn).toBeDisabled();
  await page.getByTestId("priority-override-reason").fill("Older party stepped away briefly");
  await expect(confirmBtn).toBeEnabled();
  await confirmBtn.click();

  await expect(dialog).toHaveCount(0);
  await expect(page.getByText(/Completed: seat queue/i)).toBeVisible({ timeout: 15000 });
});
