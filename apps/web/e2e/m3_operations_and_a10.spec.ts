import { expect, test } from "@playwright/test";

const BLR01_ID = "20000000-0000-0000-0000-000000000001";

test.describe("M3 Owner Dashboard & A10 Accessibility Checks", () => {
  test("A10: 360px guest booking flow has zero horizontal overflow and labeled controls", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 360, height: 780 });
    await page.goto("/book/blr-01");
    await expect(page.getByRole("heading", { name: /Banyan Courtyard/i })).toBeVisible();
    await expect(page.getByLabel("Date")).toBeVisible();
    await expect(page.getByLabel("Party size")).toBeVisible();
    await expect(page.getByLabel(/Step-free access/i)).toBeVisible();
    await expect(page.getByText(/cannot guarantee food safety/i)).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth
    );
    expect(overflow).toBe(false);
  });

  test("Owner dashboard loads metrics, bill CSV preview, forecast, and staffing tabs", async ({
    page,
  }) => {
    await page.goto("/staff/login");
    await page.getByLabel("Outlet").selectOption("BLR-01");
    await page.getByLabel("Role").selectOption("owner");
    await page.getByRole("button", { name: /Sign in/i }).click();
    await page.waitForURL(`**/staff/${BLR01_ID}/owner`);

    await expect(page.getByRole("heading", { name: /Analytics & Operations/i })).toBeVisible();
    await expect(page.getByTestId("outlet-switcher")).toHaveValue(BLR01_ID);
    await expect(page.getByText(/Bill coverage/i)).toBeVisible();

    await page.getByRole("tab", { name: /Bill Reconciliation/i }).click();
    await page
      .getByLabel("CSV bill import text")
      .fill(
        "outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized\nBLR-01,BLR01-V-T3,pos,BILL-101,1,100000,0,true"
      );
    await page.getByRole("button", { name: "Preview CSV" }).click();
    await expect(page.getByText(/PREVIEW:/i)).toBeVisible();

    await page.getByRole("tab", { name: /Demand Baseline/i }).click();
    await expect(page.getByText(/90-Minute Demand Baseline/i)).toBeVisible();

    await page.getByRole("tab", { name: /Workload & Staffing/i }).click();
    await page.getByRole("button", { name: "Record planning decision" }).click();
    await expect(page.getByText(/Staffing decision logged: ACCEPTED/i)).toBeVisible();
  });
});
