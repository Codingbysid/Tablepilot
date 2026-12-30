import { expect, test, type Page } from "@playwright/test";

const BLR01 = "20000000-0000-0000-0000-000000000001";

type ContrastSample = {
  text: string;
  contrast: number;
};

async function signIn(page: Page, outlet: string, role: string) {
  await page.goto("/staff/login");
  await page.getByLabel("Outlet").selectOption(outlet);
  await page.getByLabel("Role").selectOption(role);
  await page.getByRole("button", { name: /Sign in/i }).click();
  await page.waitForURL(/\/staff\/[0-9a-f-]{36}\//);
}

async function measureContrast(page: Page, selector: string): Promise<ContrastSample[]> {
  return page.locator(selector).evaluateAll((elements) => {
    const lum = (r: number, g: number, b: number) => {
      const channel = (value: number) => {
        const c = value / 255;
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
    };
    const parse = (value: string) => {
      const match = value.match(/rgba?\(([^)]+)\)/);
      if (!match) return null;
      const parts = match[1].split(",").map((part) => Number.parseFloat(part.trim()));
      return { r: parts[0], g: parts[1], b: parts[2], a: parts[3] ?? 1 };
    };
    const blend = (
      fg: { r: number; g: number; b: number; a: number },
      bg: { r: number; g: number; b: number; a: number }
    ) => ({
      r: fg.r * fg.a + bg.r * (1 - fg.a),
      g: fg.g * fg.a + bg.g * (1 - fg.a),
      b: fg.b * fg.a + bg.b * (1 - fg.a),
      a: 1,
    });
    const backgroundOf = (start: Element) => {
      let node: Element | null = start;
      let acc = { r: 9, g: 12, b: 16, a: 1 };
      const stack: { r: number; g: number; b: number; a: number }[] = [];
      while (node && node !== document.documentElement) {
        const color = parse(getComputedStyle(node).backgroundColor);
        if (color && color.a > 0) stack.push(color);
        node = node.parentElement;
      }
      for (let i = stack.length - 1; i >= 0; i -= 1) acc = blend(stack[i], acc);
      return acc;
    };
    const ratio = (
      a: { r: number; g: number; b: number },
      b: { r: number; g: number; b: number }
    ) => {
      const l1 = lum(a.r, a.g, a.b);
      const l2 = lum(b.r, b.g, b.b);
      return Math.round(((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)) * 100) / 100;
    };

    return elements.flatMap((element) => {
      const text = (element.textContent || "").trim();
      if (!text) return [];
      const fg = parse(getComputedStyle(element).color);
      if (!fg) return [];
      const bg = backgroundOf(element);
      const composed = fg.a < 1 ? blend(fg, bg) : fg;
      return [{ text: text.slice(0, 80), contrast: ratio(composed, bg) }];
    });
  });
}

function expectContrast(samples: ContrastSample[], label: string) {
  expect(samples.length, `${label} should render measurable text`).toBeGreaterThan(0);
  for (const sample of samples) {
    expect(sample.contrast, `${label}: "${sample.text}" contrast ${sample.contrast}`).toBeGreaterThanOrEqual(4.5);
  }
}

test("R9.2: dark-theme contrast and 360px reservation toolbar bounds", async ({ page, request }) => {
  await page.goto("/book/blr-01");
  await expect(page.getByText(/Required access/i)).toBeVisible({ timeout: 15000 });
  expectContrast(
    await measureContrast(page, "fieldset:has-text('Required access') legend"),
    "booking legend"
  );
  expectContrast(
    await measureContrast(page, "fieldset:has-text('Required access') > p"),
    "booking helper"
  );
  expectContrast(
    await measureContrast(page, "fieldset:has-text('Required access') label"),
    "booking checkbox labels"
  );

  const managerLogin = await request.post("/api/v1/auth/demo-login", {
    data: { outlet_code: "BLR-01", role: "manager" },
  });
  expect(managerLogin.ok()).toBeTruthy();
  const managerToken = ((await managerLogin.json()) as { session_token: string }).session_token;
  const hostHeaders = { Authorization: `Bearer ${managerToken}` };
  const reset = await request.post(`/api/v1/outlets/${BLR01}/demo-reset`, { headers: hostHeaders });
  expect(reset.ok()).toBeTruthy();
  const clock = await request.post(`/api/v1/outlets/${BLR01}/demo-clock`, {
    headers: hostHeaders,
    data: { set_time_utc: "2027-01-09T14:40:00Z" },
  });
  expect(clock.ok()).toBeTruthy();
  const conflictCsv = [
    "external_ref,source,guest_display_name,contact_value,date,time,party_size,status,section_preference,required_features,service_notes,table_label",
    `R92-CONFLICT-${Date.now()},ZOMATO,Contrast Conflict Guest,,2027-01-09,21:00,4,CONFIRMED,,unknown_req,,`,
  ].join("\n");
  const imported = await request.post(`/api/v1/outlets/${BLR01}/reservations/imports/commit`, {
    headers: { ...hostHeaders, "Idempotency-Key": `r92-import-${Date.now()}` },
    data: { csv_text: conflictCsv, source_filename: "r9-2-contrast.csv" },
  });
  expect(imported.ok(), await imported.text()).toBeTruthy();
  const queued = await request.post(`/api/v1/outlets/${BLR01}/actions`, {
    headers: { ...hostHeaders, "Idempotency-Key": `r92-queue-${Date.now()}` },
    data: { action: "staff_join_queue", payload: { party_size: 2, guest_display_name: "Contrast Wait" } },
  });
  expect(queued.status()).toBe(201);

  await page.setViewportSize({ width: 1440, height: 900 });
  await signIn(page, "BLR-01", "manager");
  await page.goto(`/staff/${BLR01}/floor`);
  await expect(page.getByTestId("floor-canvas-svg")).toBeVisible({ timeout: 20000 });
  await page.getByText("Ananya Rao").first().click();
  await page.getByRole("button", { name: /Check in/i }).click();
  await page.getByRole("button", { name: /^Seat/i }).click();
  await expect(page.getByText(/Seated|Occupied/i).first()).toBeVisible({ timeout: 15000 });
  const clear = page.getByRole("button", { name: /close|clear selection/i });
  if (await clear.count()) await clear.first().click();
  else await page.keyboard.press("Escape");

  await expect(page.getByTestId("context-panel-overview")).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/Needs attention \(/i)).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/Unacknowledged note|Booking conflict/i).first()).toBeVisible();
  expectContrast(
    await measureContrast(page, "[data-testid='context-panel-overview'] li p"),
    "floor attention cards"
  );

  await expect(page.getByText("Next seating guidance")).toBeVisible({ timeout: 15000 });
  expectContrast(await measureContrast(page, "section:has-text('Next seating guidance') span"), "guidance title");
  expectContrast(
    await measureContrast(page, "section:has-text('Next seating guidance') p"),
    "guidance readout"
  );

  await page.goto(`/staff/${BLR01}/reservations`);
  await page.getByRole("button", { name: /^Timeline$/ }).click();
  await expect(page.getByTestId("reservation-timeline")).toBeVisible({ timeout: 15000 });
  expectContrast(
    await measureContrast(page, "[data-testid^='timeline-row-'] span.truncate"),
    "timeline section labels"
  );

  for (const viewport of [
    { width: 360, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto(`/staff/${BLR01}/reservations`);
    await expect(page.getByRole("heading", { name: /^Reservations$/i })).toBeVisible({ timeout: 15000 });
    for (const name of ["End of Service", "Import CSV", "List", "Timeline"]) {
      const button = page.getByRole("button", { name, exact: true });
      await expect(button).toBeVisible();
      const box = await button.boundingBox();
      expect(box, `${name} should have a box at ${viewport.width}`).toBeTruthy();
      expect(box!.x, `${name} left at ${viewport.width}`).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width, `${name} right at ${viewport.width}`).toBeLessThanOrEqual(viewport.width);
    }
    const widths = await page.evaluate(() => ({
      inner: window.innerWidth,
      document: document.documentElement.scrollWidth,
      body: document.body.scrollWidth,
    }));
    expect(widths.document, `document scrollWidth at ${viewport.width}`).toBeLessThanOrEqual(viewport.width);
    expect(widths.body, `body scrollWidth at ${viewport.width}`).toBeLessThanOrEqual(viewport.width);
  }

  const restore = await request.post(`/api/v1/outlets/${BLR01}/demo-reset`, { headers: hostHeaders });
  expect(restore.ok()).toBeTruthy();
});
