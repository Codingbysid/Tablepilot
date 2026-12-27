"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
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

export default function OnboardingPage() {
  const router = useRouter();
  const [step, setStep] = useState(1);
  const [outletId, setOutletId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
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

  return (
    <main className="mx-auto max-w-2xl space-y-4 px-4 py-8">
      <h1 className="text-xl font-bold text-tp-ink">Restaurant onboarding</h1>
      <p className="text-sm text-tp-muted">
        Step {step} of 6 · {STEPS[step - 1]}. Live reservations stay blocked until activation.
      </p>
      {error && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          {error}
        </div>
      )}
      {step === 1 && (
        <form
          className="space-y-3 rounded-panel border border-tp-border bg-white p-4"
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
        <div className="space-y-3 rounded-panel border border-tp-border bg-white p-4">
          <p className="text-sm text-tp-ink">Lunch 12:00–15:00 and dinner 18:00–23:00, all week, Asia/Kolkata.</p>
          <ActionButton
            variant="primary"
            loading={busy}
            onClick={() =>
              void saveStep(3, {
                operating_days: [0, 1, 2, 3, 4, 5, 6],
                lunch: { opens: "12:00", closes: "15:00" },
                dinner: { opens: "18:00", closes: "23:00" },
              })
            }
          >
            Save hours
          </ActionButton>
        </div>
      )}
      {step === 3 && (
        <div className="space-y-3 rounded-panel border border-tp-border bg-white p-4">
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
        <div className="space-y-3 rounded-panel border border-tp-border bg-white p-4">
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
        <div className="space-y-3 rounded-panel border border-tp-border bg-white p-4">
          <p className="text-sm text-tp-ink">Invite hosts, captains, servers and cleaners from Staff after sign-in.</p>
          <ActionButton variant="primary" loading={busy} onClick={() => void saveStep(6, { staff_pending: true })}>
            Review setup
          </ActionButton>
        </div>
      )}
      {step === 6 && (
        <div className="space-y-3 rounded-panel border border-tp-border bg-white p-4">
          <p className="text-sm text-tp-ink">
            Activation checks hours, policy, staff and a published table. Incomplete outlets cannot take live reservations.
          </p>
          <ActionButton
            variant="primary"
            loading={busy}
            onClick={async () => {
              if (!outletId) return;
              setBusy(true);
              try {
                await apiFetch(`/outlets/${outletId}/onboarding/activate`, { method: "POST" });
                router.push("/staff/login");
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
    </main>
  );
}
