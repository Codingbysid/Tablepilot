import { test, expect } from "@playwright/test";

test("R7.4: Two hosts converge on reservation edit and stale cancel is blocked", async ({ browser }) => {
  const ctxA = await browser.newContext({ viewport: { width: 1340, height: 860 } });
  const ctxB = await browser.newContext({ viewport: { width: 1340, height: 860 } });
  const a = await ctxA.newPage();
  const b = await ctxB.newPage();

  const row = (p: typeof a) => p.getByRole("row").filter({ hasText: "BLR01-STEP4" });

  for (const p of [a, b]) {
    await p.goto("/staff/login");
    await p.getByLabel("Role").selectOption("host");
    await p.getByRole("button", { name: /Sign in/i }).click();
    await p.waitForURL("**/floor");
    await p.goto(p.url().replace(/floor$/, "reservations"));
    await expect(row(p)).toBeVisible();
  }

  // Host B opens Cancel dialog BEFORE Host A edits
  await row(b).getByText("Cancel", { exact: true }).click();
  await expect(b.getByRole("button", { name: "Cancel booking" })).toBeVisible();

  // Host A edits party size 4 -> 3
  await row(a).getByText("Edit", { exact: true }).click();
  await a.getByLabel("Party size").fill("3");
  await a.getByRole("button", { name: /Save change/ }).click();
  await expect(row(a).locator("td").nth(2)).toHaveText("3");

  // Host B converges via SSE within 4s AND its open Cancel dialog shows conflict & blocks cancel
  await expect(row(b).locator("td").nth(2)).toHaveText("3", { timeout: 4000 });
  await expect(b.getByTestId("cancel-conflict-banner")).toBeVisible({ timeout: 4000 });
  await expect(b.getByRole("button", { name: "Review latest first" })).toBeDisabled();

  // Verify reservation remains CONFIRMED with 3 guests on T2 after reload
  await a.reload();
  await expect(row(a).locator("td").nth(2)).toHaveText("3");
  await expect(row(a)).toContainText("T2");
  await expect(row(a)).toContainText("CONFIRMED");

  await ctxA.close();
  await ctxB.close();
});
