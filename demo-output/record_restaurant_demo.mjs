import { createRequire } from "node:module";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require(path.resolve("apps/web/node_modules/playwright"));

const BASE_URL = process.env.DEMO_BASE_URL || "http://localhost:3000";
const BLR01 = "20000000-0000-0000-0000-000000000001";
const BLR01_BOOKING_T2_ID = "25000000-0000-0000-0000-000000000102";
const RAW_DIR = path.resolve("demo-output/raw");

fs.rmSync(RAW_DIR, { recursive: true, force: true });
fs.mkdirSync(RAW_DIR, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function apiJson(urlPath, opts = {}) {
  const res = await fetch(`${BASE_URL}/api/v1${urlPath}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(opts.headers || {}),
    },
  });
  const text = await res.text();
  let data = null;
  try {
    data = JSON.parse(text);
  } catch {
    data = text;
  }
  return { ok: res.ok, status: res.status, data };
}

async function apiLogin(role) {
  const res = await apiJson("/auth/demo-login", {
    method: "POST",
    body: JSON.stringify({ outlet_code: "BLR-01", role }),
  });
  if (!res.ok) throw new Error(`demo-login ${role} failed: ${res.status} ${JSON.stringify(res.data)}`);
  return { Authorization: `Bearer ${res.data.session_token}` };
}

async function setCaption(page, chapter, text) {
  await page.evaluate(
    ([ch, txt]) => {
      if (typeof window.__tpSetCaption === "function") {
        window.__tpSetCaption(ch, txt);
      }
    },
    [chapter, text]
  );
}

async function smoothClick(page, locator, pauseAfter = 600) {
  await locator.scrollIntoViewIfNeeded().catch(() => {});
  const box = await locator.boundingBox();
  if (box) {
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    await page.mouse.move(x, y, { steps: 14 });
    await sleep(160);
    await page.mouse.click(x, y);
  } else {
    await locator.click();
  }
  if (pauseAfter > 0) await sleep(pauseAfter);
}

async function main() {
  const startedAt = Date.now();
  console.log("[demo] Resetting BLR-01 to clean deterministic dinner state...");
  const mgrHdr = await apiLogin("manager");
  const hostHdr = await apiLogin("host");
  const rst = await apiJson(`/outlets/${BLR01}/demo-reset`, {
    method: "POST",
    headers: mgrHdr,
  });
  if (!rst.ok) throw new Error(`demo-reset failed: ${rst.status} ${JSON.stringify(rst.data)}`);

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    recordVideo: { dir: RAW_DIR, size: { width: 1440, height: 900 } },
  });

  // Inject sleek bottom-center Obsidian + Electric-Lime caption pill & cursor ripple
  await context.addInitScript(() => {
    const state = { chapter: "", text: "" };
    const ensureUi = () => {
      if (!document.body) return;
      if (!document.getElementById("tp-demo-style")) {
        const st = document.createElement("style");
        st.id = "tp-demo-style";
        st.textContent = `
          #tp-demo-caption {
            position: fixed;
            left: 50%;
            bottom: 20px;
            transform: translateX(-50%);
            z-index: 2147483647;
            display: flex;
            align-items: center;
            gap: 10px;
            max-width: min(92vw, 960px);
            padding: 9px 18px 9px 10px;
            border-radius: 9999px;
            background: rgba(9, 12, 16, 0.92);
            border: 1px solid rgba(163, 255, 82, 0.45);
            box-shadow: 0 12px 32px rgba(0, 0, 0, 0.65);
            backdrop-filter: blur(8px);
            font-family: Inter, ui-sans-serif, system-ui, sans-serif;
            pointer-events: none;
            transition: opacity 220ms ease;
          }
          #tp-demo-badge {
            flex-shrink: 0;
            padding: 3px 10px;
            border-radius: 9999px;
            background: #A3FF52;
            color: #090C10;
            font-size: 11px;
            font-weight: 800;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            white-space: nowrap;
          }
          #tp-demo-text {
            color: #F1F5F9;
            font-size: 13px;
            font-weight: 500;
            line-height: 1.3;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
          }
          #tp-demo-cursor {
            position: fixed;
            top: -40px;
            left: -40px;
            width: 14px;
            height: 14px;
            margin-left: -7px;
            margin-top: -7px;
            border-radius: 9999px;
            background: rgba(163, 255, 82, 0.92);
            border: 2px solid #090C10;
            box-shadow: 0 0 12px rgba(163, 255, 82, 0.85);
            z-index: 2147483646;
            pointer-events: none;
          }
          .tp-demo-ripple {
            position: fixed;
            width: 16px;
            height: 16px;
            margin-left: -8px;
            margin-top: -8px;
            border-radius: 9999px;
            border: 2.5px solid #A3FF52;
            background: rgba(163, 255, 82, 0.22);
            z-index: 2147483645;
            pointer-events: none;
            animation: tpRipple 580ms ease-out forwards;
          }
          @keyframes tpRipple {
            0% { transform: scale(0.7); opacity: 0.95; }
            100% { transform: scale(3.4); opacity: 0; }
          }
        `;
        document.head.appendChild(st);
      }
      if (!document.getElementById("tp-demo-caption")) {
        const cap = document.createElement("div");
        cap.id = "tp-demo-caption";
        const badge = document.createElement("span");
        badge.id = "tp-demo-badge";
        badge.textContent = state.chapter || "TablePilot AI";
        const text = document.createElement("span");
        text.id = "tp-demo-text";
        text.textContent = state.text || "Live Restaurant Operations Demo";
        cap.appendChild(badge);
        cap.appendChild(text);
        cap.style.opacity = state.text ? "1" : "0";
        document.body.appendChild(cap);
      }
      if (!document.getElementById("tp-demo-cursor")) {
        const cur = document.createElement("div");
        cur.id = "tp-demo-cursor";
        document.body.appendChild(cur);
      }
    };

    window.__tpSetCaption = (chapter, text) => {
      state.chapter = chapter;
      state.text = text;
      ensureUi();
      const badge = document.getElementById("tp-demo-badge");
      const txt = document.getElementById("tp-demo-text");
      const cap = document.getElementById("tp-demo-caption");
      if (badge) badge.textContent = chapter;
      if (txt) txt.textContent = text;
      if (cap) cap.style.opacity = "1";
    };

    document.addEventListener("DOMContentLoaded", ensureUi);
    window.addEventListener("load", ensureUi);
    setInterval(ensureUi, 300);

    document.addEventListener(
      "mousemove",
      (e) => {
        ensureUi();
        const cur = document.getElementById("tp-demo-cursor");
        if (cur) {
          cur.style.left = `${e.clientX}px`;
          cur.style.top = `${e.clientY}px`;
        }
      },
      true
    );

    document.addEventListener(
      "pointerdown",
      (e) => {
        ensureUi();
        const r = document.createElement("div");
        r.className = "tp-demo-ripple";
        r.style.left = `${e.clientX}px`;
        r.style.top = `${e.clientY}px`;
        document.body.appendChild(r);
        setTimeout(() => r.remove(), 650);
      },
      true
    );
  });

  const page = await context.newPage();

  // =========================================================================
  // CHAPTER 1 — Live Floor Command Centre (~28s)
  // =========================================================================
  console.log("[demo] Chapter 1: Live Floor Command Centre");
  await page.goto(`${BASE_URL}/staff/login`, { waitUntil: "networkidle" });
  await setCaption(page, "1 · Live Floor", "TablePilot AI — Obsidian dark-floor command centre for restaurant teams");
  await sleep(3000);

  await smoothClick(page, page.getByLabel("Outlet"), 400);
  await page.getByLabel("Outlet").selectOption("BLR-01");
  await page.getByLabel("Role").selectOption("manager");
  await setCaption(page, "1 · Live Floor", "Signing in as Manager at Banyan Courtyard (BLR-01)");
  await sleep(1600);
  await smoothClick(page, page.getByRole("button", { name: /Sign in/i }), 800);

  await page.waitForURL(`**/staff/${BLR01}/floor`, { timeout: 20000 });
  await page.getByTestId("floor-canvas-svg").waitFor({ state: "visible", timeout: 20000 });
  await setCaption(page, "1 · Live Floor", "Live SSE sync, separated service clock & 5-card operational KPI strip");
  await sleep(6500);

  await setCaption(page, "1 · Live Floor", "Interactive SVG map: protected T2, occupied T3, ready tables & verified access");
  await smoothClick(page, page.getByTestId("floor-table-T2"), 5500);

  await setCaption(page, "1 · Live Floor", "Switch to List view for rich section-grouped TableFloorCard operational tiles");
  await smoothClick(page, page.getByRole("button", { name: "List", exact: true }), 7500);

  await setCaption(page, "1 · Live Floor", "Back to interactive Map view — real-time PostgreSQL source of truth");
  await smoothClick(page, page.getByRole("button", { name: "Map", exact: true }), 4000);

  // =========================================================================
  // CHAPTER 2 — Reservations, Timeline & CSV Import (~35s)
  // =========================================================================
  console.log("[demo] Chapter 2: Reservations, Timeline & CSV Import");
  await smoothClick(page, page.getByRole("link", { name: /Reservations/i }).first(), 600);
  await page.waitForURL(`**/staff/${BLR01}/reservations`, { timeout: 15000 });
  await sleep(1200);
  await setCaption(page, "2 · Reservations", "In-service & upcoming bookings with channel pills, tables & requirements");
  await sleep(5000);

  await setCaption(page, "2 · Reservations", "15-minute Reservation Timeline — naturally sorted tables with live lime marker");
  await smoothClick(page, page.getByRole("button", { name: /Timeline/i }), 6000);

  await setCaption(page, "2 · Reservations", "Back to List view to import existing reservations safely via CSV");
  await smoothClick(page, page.getByRole("button", { name: /^List$/i }), 1500);

  await smoothClick(page, page.getByRole("button", { name: /Import CSV/i }), 800);
  await page.getByTestId("reservation-import-modal").waitFor({ state: "visible" });
  const suffix = Date.now().toString(36).slice(-4);
  const csv = [
    "external_ref,source,guest_display_name,contact_value,date,time,party_size,status,section_preference,required_features,service_notes,table_label",
    `DEMO-OK-${suffix},PHONE,Ananya Rao,+919845001122,2027-01-09,21:00,2,CONFIRMED,,,,`,
    `DEMO-REV-${suffix},ZOMATO,Kabir Nair,,2027-01-09,21:00,4,CONFIRMED,,unknown_req,,`,
  ].join("\n");
  await page.getByTestId("csv-import-textarea").fill(csv);
  await setCaption(page, "2 · CSV Import", "Preview checks service hours, capacity & unsupported features before commit");
  await sleep(2200);
  await smoothClick(page, page.getByRole("button", { name: /Preview Import/i }), 1000);
  await page.getByTestId("csv-import-preview").waitFor({ state: "visible" });
  await setCaption(page, "2 · CSV Import", "1 Valid · 1 Conflict routed to Needs Review (never silently confirmed)");
  await sleep(7000);

  await smoothClick(page, page.getByRole("button", { name: /Confirm & Import/i }), 1200);
  await page.getByTestId("csv-import-result").waitFor({ state: "visible" });
  await setCaption(page, "2 · CSV Import", "Committed idempotently: 1 confirmed, 1 routed to Needs Review");
  await sleep(5000);
  await page.keyboard.press("Escape");
  await sleep(1200);

  // =========================================================================
  // CHAPTER 3 — Multi-Host Conflict Protection (~32s)
  // =========================================================================
  console.log("[demo] Chapter 3: Multi-Host Conflict Protection");
  await setCaption(page, "3 · Conflict Guard", "Host B opens Cancel dialog on reservation BLR01-STEP4 (4 guests on T2)");
  const step4Row = page.getByRole("row").filter({ hasText: "BLR01-STEP4" });
  await step4Row.waitFor({ state: "visible", timeout: 10000 });
  await sleep(2000);
  await smoothClick(page, step4Row.getByText("Cancel", { exact: true }), 900);
  await sleep(3000);

  await setCaption(page, "3 · Conflict Guard", "Meanwhile, Host A edits BLR01-STEP4 party size from 4 → 3 in another terminal…");
  await sleep(1800);
  const editRes = await apiJson(`/outlets/${BLR01}/actions`, {
    method: "POST",
    headers: {
      ...hostHdr,
      "Idempotency-Key": `demo-edit-${crypto.randomUUID()}`,
      "If-Match": '"1"',
    },
    body: JSON.stringify({
      action: "modify_staff_booking",
      payload: { booking_id: BLR01_BOOKING_T2_ID, party_size: 3 },
    }),
  });
  if (!editRes.ok) throw new Error(`Host A edit failed: ${editRes.status} ${JSON.stringify(editRes.data)}`);

  await page.getByTestId("cancel-conflict-banner").waitFor({ state: "visible", timeout: 8000 });
  await setCaption(page, "3 · Conflict Guard", "Live SSE diff banner: Party size 4 → 3 — stale Cancel button locked out!");
  await sleep(8000);

  // Close cancel dialog cleanly
  await smoothClick(page, page.getByRole("button", { name: "Close dialog" }).or(page.getByRole("button", { name: /^Cancel$/i }).first()), 1200).catch(async () => {
    await page.keyboard.press("Escape");
    await sleep(1000);
  });
  await sleep(2000);

  // =========================================================================
  // CHAPTER 4 — Waitlist Fairness & Manager Override (~35s)
  // =========================================================================
  console.log("[demo] Chapter 4: Waitlist Fairness & Manager Override");
  const j1 = await apiJson(`/outlets/${BLR01}/actions`, {
    method: "POST",
    headers: { ...hostHdr, "Idempotency-Key": `demo-q1-${crypto.randomUUID()}` },
    body: JSON.stringify({
      action: "staff_join_queue",
      payload: { party_size: 2, guest_display_name: "Priya Sharma" },
    }),
  });
  if (!j1.ok) throw new Error(`join Priya failed: ${j1.status} ${JSON.stringify(j1.data)}`);

  const clk = await apiJson(`/outlets/${BLR01}/demo-clock`, {
    method: "POST",
    headers: hostHdr,
    body: JSON.stringify({ set_time_utc: "2027-01-09T14:01:00Z" }),
  });
  if (!clk.ok) throw new Error(`demo-clock failed: ${clk.status} ${JSON.stringify(clk.data)}`);

  const j2 = await apiJson(`/outlets/${BLR01}/actions`, {
    method: "POST",
    headers: { ...hostHdr, "Idempotency-Key": `demo-q2-${crypto.randomUUID()}` },
    body: JSON.stringify({
      action: "staff_join_queue",
      payload: { party_size: 2, guest_display_name: "Rohan Mehta" },
    }),
  });
  if (!j2.ok) throw new Error(`join Rohan failed: ${j2.status} ${JSON.stringify(j2.data)}`);

  await smoothClick(page, page.getByRole("link", { name: /Waitlist/i }).first(), 600);
  await page.waitForURL(`**/staff/${BLR01}/waitlist`, { timeout: 15000 });
  await setCaption(page, "4 · Queue Fairness", "Compatible-FIFO waitlist: Priya Sharma (1st) joined before Rohan Mehta (2nd)");
  await sleep(6000);

  await smoothClick(page, page.getByRole("link", { name: /Live Floor/i }).first(), 600);
  await page.waitForURL(`**/staff/${BLR01}/floor`, { timeout: 15000 });
  await page.getByTestId("floor-canvas-svg").waitFor({ state: "visible", timeout: 15000 });

  await smoothClick(page, page.getByRole("tab", { name: /Waiting/i }), 700);
  await setCaption(page, "4 · Queue Fairness", "Attempting to seat later party (Rohan Mehta) ahead of Priya Sharma on T1…");
  await smoothClick(page, page.getByText("Rohan Mehta").first(), 1000);
  await page.getByTestId("context-panel-queue").waitFor({ state: "visible" });
  await smoothClick(page, page.getByRole("button", { name: /^T1 \(2\)$/i }), 800);
  await smoothClick(page, page.getByRole("button", { name: /^Seat at T1$/i }), 900);

  const overrideDialog = page.getByTestId("priority-override-dialog");
  await overrideDialog.waitFor({ state: "visible", timeout: 10000 });
  await setCaption(page, "4 · Queue Override", "Blocked! Managers must enter an audited reason (hosts cannot self-override)");
  await sleep(5000);

  await page.getByTestId("priority-override-reason").fill("Earlier party stepped outside for 10 min");
  await sleep(2200);
  await smoothClick(page, overrideDialog.getByRole("button", { name: /Confirm override/i }), 1500);
  await setCaption(page, "4 · Queue Override", "Override audited & Rohan Mehta seated atomically at T1");
  await sleep(4500);

  // =========================================================================
  // CHAPTER 5 — Predictive Risk & Reassignment (~30s)
  // =========================================================================
  console.log("[demo] Chapter 5: Predictive Risk & Reassignment");
  // Close T4 temporarily so BLR01_BOOKING_T4 becomes BLOCKED and triggers a real reassignment proposal
  const clsRes = await apiJson(`/outlets/${BLR01}/actions`, {
    method: "POST",
    headers: { ...mgrHdr, "Idempotency-Key": `demo-close-t4-${crypto.randomUUID()}` },
    body: JSON.stringify({
      action: "emergency_closure",
      payload: {
        table_label: "T4",
        reason: "AC leak above table",
        duration_minutes: 120,
      },
    }),
  });
  console.log("[demo] emergency_closure T4:", clsRes.status, clsRes.ok ? "ok" : JSON.stringify(clsRes.data));

  const evalRes = await apiJson(`/outlets/${BLR01}/reassignments/evaluate?horizon_minutes=120`, {
    method: "POST",
    headers: mgrHdr,
  });
  console.log("[demo] reassignments/evaluate:", evalRes.status, JSON.stringify(evalRes.data).slice(0, 220));

  await setCaption(page, "5 · Risk & Recovery", "T4 closed unexpectedly (AC leak) — evaluating bounded reassignment solver…");
  await smoothClick(page, page.getByRole("tab", { name: /Issues/i }), 1200);
  await sleep(2500);

  const proposals = page.getByTestId("reassignment-proposals-list");
  const hasProposal = await proposals.isVisible().catch(() => false);
  if (hasProposal) {
    await setCaption(page, "5 · Risk & Recovery", "Real recovery proposal generated (hard constraints & delay reduction shown)");
    await sleep(7500);
    const approveBtn = proposals.getByRole("button", { name: /Approve Reassignment/i }).first();
    if (await approveBtn.isEnabled().catch(() => false)) {
      await setCaption(page, "5 · Risk & Recovery", "Approving move — executes all-or-nothing inside a single PostgreSQL tx");
      await smoothClick(page, approveBtn, 2000);
      await sleep(5000);
    }
  } else {
    // Reload floor once in case SSE hadn't flushed yet
    await page.reload({ waitUntil: "networkidle" });
    await page.getByTestId("floor-canvas-svg").waitFor({ state: "visible", timeout: 15000 });
    await smoothClick(page, page.getByRole("tab", { name: /Issues/i }), 1500);
    const hasAfterReload = await proposals.isVisible().catch(() => false);
    if (hasAfterReload) {
      await setCaption(page, "5 · Risk & Recovery", "Real recovery proposal generated — human-in-the-loop atomic approval");
      await sleep(7000);
      const approveBtn = proposals.getByRole("button", { name: /Approve Reassignment/i }).first();
      if (await approveBtn.isEnabled().catch(() => false)) {
        await smoothClick(page, approveBtn, 2000);
        await sleep(4500);
      }
    } else {
      await setCaption(page, "5 · Risk & Recovery", "Smart Alerts track active issues — acknowledge/snooze never hides risk");
      await sleep(9000);
    }
  }
  await sleep(3000);

  // =========================================================================
  // CHAPTER 6 — Table Lifecycle & Shift Closeout (~25s)
  // =========================================================================
  console.log("[demo] Chapter 6: Table Lifecycle & Shift Closeout");
  await setCaption(page, "6 · Table Lifecycle", "Select occupied T3 to update meal stage, depart guests & reset cleanly");
  await smoothClick(page, page.getByTestId("floor-table-T3"), 2000);

  const billBtn = page.getByRole("button", { name: /Bill requested/i });
  if (await billBtn.isVisible().catch(() => false)) {
    await smoothClick(page, billBtn, 2200);
  }
  await setCaption(page, "6 · Table Lifecycle", "Guests depart — T3 transitions to Cleaning with active claim held");
  const leftBtn = page.getByRole("button", { name: /Guests left \(T3\)/i });
  if (await leftBtn.isVisible().catch(() => false)) {
    await smoothClick(page, leftBtn, 3200);
  }
  await setCaption(page, "6 · Table Lifecycle", "Reset complete — claims released atomically, T3 is Ready for next party");
  const readyBtn = page.getByRole("button", { name: /Table ready \(T3\)/i });
  if (await readyBtn.isVisible().catch(() => false)) {
    await smoothClick(page, readyBtn, 3000);
  }

  await setCaption(page, "6 · Shift Closeout", "End-of-Service Review logs open items without auto-cancelling guests");
  await smoothClick(page, page.getByRole("button", { name: /End of Service/i }), 1500);
  await page.getByTestId("end-of-service-modal").waitFor({ state: "visible", timeout: 10000 });
  await sleep(5500);
  await page.keyboard.press("Escape");
  await sleep(1500);

  // =========================================================================
  // CHAPTER 7 — Owner Analytics & Mobile Host View (~25s)
  // =========================================================================
  console.log("[demo] Chapter 7: Owner Analytics & Mobile Host View");
  await smoothClick(page, page.getByRole("link", { name: /Analytics/i }).first(), 800);
  await page.waitForURL(`**/staff/${BLR01}/owner`, { timeout: 15000 });
  await sleep(1500);
  await setCaption(page, "7 · Owner Analytics", "Honest KPIs: On-Time %, numerators/denominators & observed delay attribution");
  await sleep(6000);

  await smoothClick(page, page.getByRole("tab", { name: /Pilot & Readiness/i }), 1000);
  await page.getByTestId("owner-pilot-section").waitFor({ state: "visible", timeout: 10000 });
  await setCaption(page, "7 · Pilot Readiness", "Outlet sign-in badge, Pilot Mode controls & 5-check Pre-Activation Gate");
  await sleep(7500);

  // Polished centered 390x844 mobile device preview on same origin so staff session cookie loads cleanly
  await page.evaluate((iframeUrl) => {
    document.body.innerHTML = `
      <style>
        html, body {
          margin: 0 !important;
          padding: 0 !important;
          width: 100vw !important;
          height: 100vh !important;
          background: radial-gradient(circle at 50% 25%, #121922 0%, #090C10 70%) !important;
          display: flex !important;
          flex-direction: column !important;
          align-items: center !important;
          justify-content: center !important;
          font-family: Inter, ui-sans-serif, system-ui, sans-serif !important;
          overflow: hidden !important;
        }
        .tp-m-label {
          position: fixed; left: 64px; top: 50%; transform: translateY(-50%);
          max-width: 340px; color: #F1F5F9;
        }
        .tp-m-eyebrow {
          display: inline-block; padding: 4px 10px; border-radius: 9999px;
          background: rgba(163, 255, 82, 0.14); border: 1px solid rgba(163, 255, 82, 0.35);
          color: #A3FF52; font-size: 11px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;
        }
        .tp-m-label h2 { margin: 14px 0 8px; font-size: 28px; line-height: 1.15; letter-spacing: -0.02em; }
        .tp-m-label p { margin: 0; color: #94A3B8; font-size: 14px; line-height: 1.55; }
        .tp-m-stats {
          position: fixed; right: 64px; top: 50%; transform: translateY(-50%);
          max-width: 300px; display: grid; gap: 12px;
        }
        .tp-m-stat {
          padding: 14px 18px; border-radius: 12px;
          background: #0F141B; border: 1px solid rgba(255,255,255,0.10);
        }
        .tp-m-stat b { display: block; color: #A3FF52; font-size: 16px; }
        .tp-m-stat span { color: #94A3B8; font-size: 12px; }
        .tp-m-phone {
          width: 390px; height: 760px; border-radius: 40px;
          border: 8px solid #1E293B;
          box-shadow: 0 30px 90px rgba(0, 0, 0, 0.75), 0 0 0 1px rgba(163,255,82,0.22);
          overflow: hidden; background: #090C10; margin-bottom: 42px;
        }
        .tp-m-phone iframe { width: 390px; height: 760px; border: 0; background: #090C10; }
      </style>
      <div class="tp-m-label">
        <span class="tp-m-eyebrow">Mobile Host View · 390×844</span>
        <h2>Built for live floor tablets &amp; phones</h2>
        <p>Zero horizontal overflow, 44px touch targets, and instant SSE updates across every host device.</p>
      </div>
      <div class="tp-m-phone">
        <iframe src="${iframeUrl}" title="Mobile Reservations Preview"></iframe>
      </div>
      <div class="tp-m-stats">
        <div class="tp-m-stat"><b>0 px</b><span>Horizontal overflow at 360px &amp; 390px</span></div>
        <div class="tp-m-stat"><b>~206 ms</b><span>Median two-browser live sync latency</span></div>
        <div class="tp-m-stat"><b>PostgreSQL 16</b><span>Atomic GiST exclusion &amp; FORCE RLS</span></div>
      </div>
    `;
  }, `${BASE_URL}/staff/${BLR01}/reservations`);
  await setCaption(page, "7 · Mobile Host View", "390×844 mobile Reservations view — zero overflow & 44px touch targets");
  await sleep(6000);
  await setCaption(page, "TablePilot AI", "Obsidian dark-floor UI · Real-time integrity · Ready for dinner service");
  await sleep(6500);

  const elapsedSec = ((Date.now() - startedAt) / 1000).toFixed(1);
  console.log(`[demo] Finished walkthrough in ${elapsedSec}s — flushing video...`);
  const video = page.video();
  await context.close();
  await browser.close();
  const videoPath = await video.path();
  console.log(`[demo] RAW_WEBM=${videoPath}`);
  console.log(`[demo] ELAPSED_SEC=${elapsedSec}`);
}

main().catch((err) => {
  console.error("[demo] FAILED:", err);
  process.exit(1);
});
