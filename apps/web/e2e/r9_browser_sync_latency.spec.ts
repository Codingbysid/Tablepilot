import { expect, test } from "@playwright/test";

const BLR01 = "20000000-0000-0000-0000-000000000001";

async function signIn(page: import("@playwright/test").Page, outlet: string, role: string) {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outlet);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(/\/staff\/[0-9a-f-]{36}\//);
}

function pct(values: number[], p: number): number {
  const s = [...values].sort((a, b) => a - b);
  const idx = Math.min(s.length - 1, Math.max(0, Math.ceil((p / 100) * s.length) - 1));
  return Math.round(s[idx]);
}

test("R9: Two-browser DOM-rendered sync latency across 10 mutations (p95 < 2000ms)", async ({
  browser,
}) => {
  test.setTimeout(120000);
  const ctxA = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const ctxB = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const hostA = await ctxA.newPage();
  const hostB = await ctxB.newPage();

  await signIn(hostA, "BLR-01", "host");
  await signIn(hostB, "BLR-01", "host");
  await hostA.goto(`/staff/${BLR01}/floor`);
  await hostB.goto(`/staff/${BLR01}/floor`);
  await expect(hostA.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });
  await expect(hostB.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });
  await hostB.getByRole("tab", { name: /Waiting/i }).click();

  const latenciesMs: number[] = [];
  const tag = Date.now().toString(36).slice(-4);
  for (let i = 1; i <= 10; i++) {
    const guestName = `SyncProbe-${tag}-${i}`;
    const t0 = Date.now();
    const res = await hostA.request.post(`/api/v1/outlets/${BLR01}/actions`, {
      headers: {
        Origin: "http://localhost:3000",
        "Idempotency-Key": `r9-sync-${tag}-${i}-${Math.random()}`,
      },
      data: {
        action: "staff_join_queue",
        payload: { party_size: 2, guest_display_name: guestName },
      },
    });
    expect(res.ok(), `mutation ${i} failed: ${await res.text()}`).toBeTruthy();
    await expect(hostB.getByText(guestName)).toBeVisible({ timeout: 10000 });
    latenciesMs.push(Date.now() - t0);
  }

  const p50 = pct(latenciesMs, 50);
  const p95 = pct(latenciesMs, 95);
  const max = Math.max(...latenciesMs);
  console.log(`[R9 Browser Sync Latency] samples=${latenciesMs.length} p50=${p50}ms p95=${p95}ms max=${max}ms raw=${JSON.stringify(latenciesMs)}`);
  expect(p95).toBeLessThan(2000);

  await ctxA.close();
  await ctxB.close();
});
