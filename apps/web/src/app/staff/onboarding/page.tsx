"use client";

import { useState } from "react";
import Link from "next/link";
import { Check, Copy } from "lucide-react";
import { ApiError, apiFetch } from "@/lib/api";
import { ActionButton } from "@/components/ui/ActionButton";

const STEPS = [
  "Restaurant details",
  "Operating hours",
  "Floor and tables",
  "Service policy",
  "Staff invitations",
  "Review and activate",
];

type DayShift = { name: string; open_time: string; close_time: string };
type DaySchedule = {
  day: string;
  weekday: number; // 0=Mon .. 6=Sun
  is_closed: boolean;
  shifts: DayShift[];
};

const DEFAULT_SCHEDULE: DaySchedule[] = [
  ["Mon", 0],
  ["Tue", 1],
  ["Wed", 2],
  ["Thu", 3],
  ["Fri", 4],
  ["Sat", 5],
  ["Sun", 6],
].map(([day, weekday]) => ({
  day: String(day),
  weekday: Number(weekday),
  is_closed: false,
  shifts: [
    { name: "Lunch", open_time: "12:00", close_time: "15:00" },
    { name: "Dinner", open_time: "18:00", close_time: "23:00" },
  ],
}));

const SHIFT_NAME_POOL = ["Lunch", "Dinner", "Brunch", "Breakfast", "Late Night"];

function nextShiftName(existing: DayShift[]): string {
  const used = new Set(existing.map((s) => s.name.trim().toLowerCase()));
  const fromPool = SHIFT_NAME_POOL.find((n) => !used.has(n.toLowerCase()));
  if (fromPool) return fromPool;
  let n = existing.length + 1;
  while (used.has(`shift ${n}`)) n += 1;
  return `Shift ${n}`;
}

function shiftNameIssue(d: DaySchedule): string | null {
  if (d.is_closed) return null;
  const seen = new Set<string>();
  for (const s of d.shifts) {
    const key = s.name.trim().toLowerCase();
    if (!key) return `${d.day}: every shift needs a name.`;
    if (seen.has(key)) return `${d.day}: duplicate shift name "${s.name.trim()}".`;
    seen.add(key);
  }
  return null;
}

export default function OnboardingPage() {
  const [step, setStep] = useState(1);
  const [outletId, setOutletId] = useState<string | null>(null);
  const [outletCode, setOutletCode] = useState<string | null>(null);
  const [activated, setActivated] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [schedule, setSchedule] = useState<DaySchedule[]>(DEFAULT_SCHEDULE);
  const [form, setForm] = useState({
    restaurant_name: "",
    outlet_name: "",
    address: "",
    timezone: "Asia/Kolkata",
    owner_user_id: "",
    owner_display_name: "",
    password: "",
    dining_minutes: 75,
    reset_minutes: 10,
    late_grace_minutes: 10,
    max_party_size: 8,
  });

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<{ outlet_id: string; outlet_code: string }>("/onboarding/start", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setOutletId(res.data.outlet_id);
      setOutletCode(res.data.outlet_code);
      setStep(2);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start onboarding.");
    } finally {
      setBusy(false);
    }
  };

  const saveStep = async (next: number, data: Record<string, unknown>) => {
    if (!outletId) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/outlets/${outletId}/onboarding/step`, {
        method: "POST",
        body: JSON.stringify({ step: next - 1, data }),
      });
      setStep(next);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save this step.");
    } finally {
      setBusy(false);
    }
  };

  const signInHref = outletCode ? `/staff/login?outlet=${encodeURIComponent(outletCode)}` : "/staff/login";

  const copySignInLink = async () => {
    if (!outletCode) return;
    try {
      await navigator.clipboard.writeText(`${window.location.origin}${signInHref}`);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore clipboard restrictions
    }
  };

  const copyMondayToOpenDays = () => {
    const monday = schedule[0];
    if (!monday) return;
    setSchedule((prev) =>
      prev.map((d, idx) =>
        idx === 0 || d.is_closed
          ? d
          : { ...d, shifts: monday.shifts.map((s) => ({ ...s })) }
      )
    );
  };

  return (
    <main className="mx-auto max-w-2xl space-y-4 px-4 py-8">
      <h1 className="text-xl font-bold text-tp-ink">Restaurant onboarding</h1>
      <p className="text-sm text-tp-muted">
        {activated
          ? "Setup complete. Your outlet starts in SHADOW mode until you promote it."
          : `Step ${step} of 6 · ${STEPS[step - 1]}. Live reservations stay blocked until activation.`}
      </p>

      {outletCode && (
        <div
          data-testid="onboarding-outlet-banner"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-violet-400/35 bg-violet-500/12 px-3.5 py-2.5 text-xs text-violet-100"
        >
          <div className="space-y-0.5">
            <p className="font-semibold">
              Restaurant Outlet Code:{" "}
              <code
                data-testid="onboarding-outlet-code"
                className="rounded bg-[#0f141b] px-1.5 py-0.5 font-mono font-bold text-violet-200"
              >
                {outletCode}
              </code>
            </p>
            <p className="text-[11px] text-indigo-900/80">
              Sign-in link:{" "}
              <Link href={signInHref} className="underline">
                {signInHref}
              </Link>
            </p>
          </div>
          <button
            type="button"
            onClick={() => void copySignInLink()}
            className="inline-flex items-center gap-1 rounded-md border border-violet-400/45 bg-[#0f141b] px-2.5 py-1 text-[11px] font-semibold text-violet-200"
          >
            {copied ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
            {copied ? "Copied" : "Copy link"}
          </button>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {activated && outletId ? (
        <div className="space-y-3 rounded-panel border border-emerald-400/35 bg-emerald-500/12 p-5 text-sm text-emerald-100">
          <p className="font-bold">Outlet activated in SHADOW mode</p>
          <p className="text-xs">
            Save your outlet code <strong>{outletCode}</strong> for staff sign-in. You can open your
            live workspace now or sign in on another device.
          </p>
          <div className="flex flex-wrap gap-2">
            <Link
              href={`/staff/${outletId}/floor`}
              className="inline-flex min-h-[44px] items-center justify-center rounded-lg bg-[#a3ff52] px-4 text-sm font-semibold text-[#090c10] font-semibold hover:bg-[#b6ff75]"
            >
              Open Workspace
            </Link>
            <Link
              href={signInHref}
              className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-tp-border bg-[#0f141b] px-4 text-sm font-semibold text-tp-ink hover:bg-[#1a2330]"
            >
              Staff Sign-In
            </Link>
          </div>
        </div>
      ) : (
        <>
          {step === 1 && (
            <form
              className="space-y-3 rounded-panel border border-tp-border bg-[#0f141b] p-4"
              onSubmit={(e) => {
                e.preventDefault();
                void start();
              }}
            >
              {(
                [
                  ["restaurant_name", "Restaurant name"],
                  ["outlet_name", "Outlet name"],
                  ["address", "Address"],
                  ["timezone", "Timezone"],
                  ["owner_user_id", "Owner staff ID"],
                  ["owner_display_name", "Owner name"],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="block text-xs font-semibold text-tp-ink">
                  {label}
                  <input
                    className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
                    value={form[key]}
                    onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
                    required={key !== "address"}
                  />
                </label>
              ))}
              <label className="block text-xs font-semibold text-tp-ink">
                Owner password
                <input
                  type="password"
                  className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
                  value={form.password}
                  onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))}
                  required
                  minLength={8}
                />
              </label>
              <ActionButton type="submit" variant="primary" loading={busy}>
                Save and continue
              </ActionButton>
            </form>
          )}
          {step === 2 && (
            <div className="space-y-3 rounded-panel border border-tp-border bg-[#0f141b] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm font-semibold text-tp-ink">
                  Weekly service calendar ({form.timezone})
                </p>
                <button
                  type="button"
                  onClick={copyMondayToOpenDays}
                  className="rounded-md border border-tp-border bg-tp-subtle px-2.5 py-1 text-xs font-medium text-tp-ink hover:bg-[#1a2330]"
                >
                  Copy Monday to all open days
                </button>
              </div>
              <div className="divide-y divide-tp-border rounded-lg border border-tp-border">
                {schedule.map((d, dIdx) => (
                  <div key={d.weekday} className="space-y-2 p-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="w-12 font-bold text-tp-ink">{d.day}</span>
                      <label className="flex items-center gap-1.5 text-tp-ink">
                        <input
                          type="checkbox"
                          data-testid={`day-closed-${d.weekday}`}
                          checked={d.is_closed}
                          onChange={(e) => {
                            const closed = e.target.checked;
                            setSchedule((prev) =>
                              prev.map((item, idx) =>
                                idx === dIdx ? { ...item, is_closed: closed } : item
                              )
                            );
                          }}
                        />
                        Closed
                      </label>
                      {!d.is_closed && (
                        <button
                          type="button"
                          onClick={() =>
                            setSchedule((prev) =>
                              prev.map((item, idx) =>
                                idx === dIdx
                                  ? {
                                      ...item,
                                      shifts: [
                                        ...item.shifts,
                                        { name: nextShiftName(item.shifts), open_time: "18:00", close_time: "22:00" },
                                      ],
                                    }
                                  : item
                              )
                            )
                          }
                          className="rounded border border-tp-border px-2 py-0.5 text-[11px] font-medium text-[#a3ff52]"
                        >
                          + Add shift
                        </button>
                      )}
                    </div>
                    {!d.is_closed && (
                      <div className="space-y-1.5 pl-2">
                        {d.shifts.map((sh, sIdx) => (
                          <div key={sIdx} className="flex flex-wrap items-center gap-2">
                            <input
                              type="text"
                              aria-label={`${d.day} shift ${sIdx + 1} name`}
                              value={sh.name}
                              onChange={(e) =>
                                setSchedule((prev) =>
                                  prev.map((item, idx) =>
                                    idx === dIdx
                                      ? {
                                          ...item,
                                          shifts: item.shifts.map((s, j) =>
                                            j === sIdx ? { ...s, name: e.target.value } : s
                                          ),
                                        }
                                      : item
                                  )
                                )
                              }
                              className="w-24 rounded border border-tp-border px-2 py-1 text-xs"
                            />
                            <input
                              type="time"
                              aria-label={`${d.day} ${sh.name} open`}
                              value={sh.open_time}
                              onChange={(e) =>
                                setSchedule((prev) =>
                                  prev.map((item, idx) =>
                                    idx === dIdx
                                      ? {
                                          ...item,
                                          shifts: item.shifts.map((s, j) =>
                                            j === sIdx ? { ...s, open_time: e.target.value } : s
                                          ),
                                        }
                                      : item
                                  )
                                )
                              }
                              className="rounded border border-tp-border px-2 py-1 text-xs"
                            />
                            <span>to</span>
                            <input
                              type="time"
                              aria-label={`${d.day} ${sh.name} close`}
                              value={sh.close_time}
                              onChange={(e) =>
                                setSchedule((prev) =>
                                  prev.map((item, idx) =>
                                    idx === dIdx
                                      ? {
                                          ...item,
                                          shifts: item.shifts.map((s, j) =>
                                            j === sIdx ? { ...s, close_time: e.target.value } : s
                                          ),
                                        }
                                      : item
                                  )
                                )
                              }
                              className="rounded border border-tp-border px-2 py-1 text-xs"
                            />
                            {d.shifts.length > 1 && (
                              <button
                                type="button"
                                onClick={() =>
                                  setSchedule((prev) =>
                                    prev.map((item, idx) =>
                                      idx === dIdx
                                        ? {
                                            ...item,
                                            shifts: item.shifts.filter((_, j) => j !== sIdx),
                                          }
                                        : item
                                    )
                                  )
                                }
                                className="text-[11px] font-medium text-rose-300"
                              >
                                Remove
                              </button>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                    {shiftNameIssue(d) && (
                      <p role="alert" data-testid={`shift-name-error-${d.weekday}`} className="pl-2 text-[11px] font-medium text-rose-300">
                        {shiftNameIssue(d)}
                      </p>
                    )}
                  </div>
                ))}
              </div>
              <ActionButton
                variant="primary"
                loading={busy}
                disabled={schedule.some((d) => shiftNameIssue(d) !== null)}
                onClick={() =>
                  void saveStep(3, {
                    operating_days: schedule.filter((d) => !d.is_closed).map((d) => d.weekday),
                    weekly_schedule: schedule.map((d) => ({
                      weekday: d.weekday,
                      is_closed: d.is_closed,
                      shifts: d.shifts,
                    })),
                  })
                }
              >
                Save hours
              </ActionButton>
            </div>
          )}
          {step === 3 && (
            <div className="space-y-3 rounded-panel border border-tp-border bg-[#0f141b] p-4">
              <p className="text-sm text-tp-ink">
                Create the first published floor. You can refine geometry later in the floor editor.
              </p>
              <label className="block text-xs font-semibold text-tp-ink">
                Main dining tables
                <input
                  type="number"
                  min={1}
                  max={40}
                  className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
                  defaultValue={8}
                  id="onboard-table-count"
                />
              </label>
              <ActionButton
                variant="primary"
                loading={busy}
                onClick={() => {
                  const count = Number(
                    (document.getElementById("onboard-table-count") as HTMLInputElement | null)?.value || 8
                  );
                  void saveStep(4, {
                    sections: [{ code: "MAIN", name: "Main Dining", min_coverage: 1 }],
                    tables: Array.from({ length: Math.max(1, count) }, (_, idx) => ({
                      label: `T${idx + 1}`,
                      seats: 4,
                      section: "MAIN",
                      x: 40 + (idx % 4) * 120,
                      y: 50 + Math.floor(idx / 4) * 110,
                    })),
                  });
                }}
              >
                Create floor and continue
              </ActionButton>
            </div>
          )}
          {step === 4 && (
            <div className="space-y-3 rounded-panel border border-tp-border bg-[#0f141b] p-4">
              <ActionButton
                variant="primary"
                loading={busy}
                onClick={() =>
                  void saveStep(5, {
                    dining_minutes: form.dining_minutes,
                    reset_minutes: form.reset_minutes,
                    late_grace_minutes: form.late_grace_minutes,
                    max_party_size: form.max_party_size,
                  })
                }
              >
                Save policy defaults
              </ActionButton>
            </div>
          )}
          {step === 5 && (
            <div className="space-y-3 rounded-panel border border-tp-border bg-[#0f141b] p-4">
              <p className="text-sm text-tp-ink">Invite hosts, captains, servers and cleaners from Staff after sign-in.</p>
              <ActionButton variant="primary" loading={busy} onClick={() => void saveStep(6, { staff_pending: true })}>
                Review setup
              </ActionButton>
            </div>
          )}
          {step === 6 && (
            <div className="space-y-3 rounded-panel border border-tp-border bg-[#0f141b] p-4">
              <p className="text-sm text-tp-ink">
                Activation checks hours, policy, staff and a published table. Incomplete outlets cannot take live reservations.
              </p>
              <ul data-testid="onboarding-hours-summary" className="space-y-0.5 rounded-lg border border-tp-border bg-[#141b24]/60 p-3 text-xs text-tp-ink">
                {schedule.map((d) => (
                  <li key={d.weekday}>
                    <span className="inline-block w-10 font-semibold">{d.day}</span>
                    {d.is_closed
                      ? "Closed"
                      : d.shifts.map((s) => `${s.name.trim()} ${s.open_time}–${s.close_time}`).join(", ")}
                  </li>
                ))}
              </ul>
              <ActionButton
                variant="primary"
                loading={busy}
                onClick={async () => {
                  if (!outletId) return;
                  setBusy(true);
                  try {
                    await apiFetch(`/outlets/${outletId}/onboarding/activate`, { method: "POST" });
                    setActivated(true);
                  } catch (err) {
                    setError(err instanceof ApiError ? err.message : "Activation blocked until setup is complete.");
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Activate restaurant
              </ActionButton>
            </div>
          )}
        </>
      )}
    </main>
  );
}
