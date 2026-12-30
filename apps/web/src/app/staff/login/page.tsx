"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Building2, ChevronDown, ShieldCheck } from "lucide-react";
import { ApiError, apiFetch } from "@/lib/api";
import { defaultRouteForRole, type MemberOutlet, type StaffRole } from "@/lib/workspaceTypes";
import { ActionButton } from "@/components/ui/ActionButton";

interface LoginResponse {
  outlet_id: string;
  outlet_code: string;
  role: StaffRole;
  display_name: string;
}

interface MeResponse {
  outlet_id: string;
  role: StaffRole;
}

const FALLBACK_OUTLETS: MemberOutlet[] = [
  { id: "blr01", code: "BLR-01", slug: "blr-01", name: "Banyan Courtyard (Indiranagar)" },
  { id: "blr02", code: "BLR-02", slug: "blr-02", name: "Kaveri Veranda (Koramangala)" },
  { id: "blr03", code: "BLR-03", slug: "blr-03", name: "The Garden Social" },
];

function missingCredentialMessage(staffId: string, password: string): string | null {
  if (!staffId && !password) return "Enter your staff ID and password.";
  if (!staffId) return "Enter your staff ID.";
  if (!password) return "Enter your password.";
  if (staffId.length < 2) return "Staff ID must be at least 2 characters.";
  if (password.length < 8) return "Password must be at least 8 characters.";
  return null;
}

function signInErrorMessage(err: unknown, outletCode: string): string {
  if (!(err instanceof ApiError)) return "Sign-in failed. Check your connection and try again.";
  if (err.code === "INVALID_CREDENTIALS") {
    return `Staff ID or password is incorrect for ${outletCode}.`;
  }
  if (err.status === 422) return "Check your staff ID and password, then try again.";
  return err.message;
}

function StaffLoginInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const outletParam = searchParams.get("outlet")?.trim().toUpperCase() || "";

  const [outlets, setOutlets] = useState<MemberOutlet[]>(FALLBACK_OUTLETS);
  const [outletCode, setOutletCode] = useState<string>(outletParam || "BLR-01");
  const [role, setRole] = useState<StaffRole>("host");
  const [userId, setUserId] = useState("");
  const [password, setPassword] = useState("");
  const [usePassword, setUsePassword] = useState(true);
  const [demoEnabled, setDemoEnabled] = useState(false);
  const [healthLoaded, setHealthLoaded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ demo_features_enabled?: boolean }>("/health")
      .then((res) => {
        const enabled = Boolean(res.data.demo_features_enabled);
        setDemoEnabled(enabled);
        setHealthLoaded(true);
        if (!enabled) {
          setUsePassword(true);
          if (outletParam) {
            setOutletCode(outletParam);
          } else {
            try {
              const saved = window.localStorage.getItem("tp_last_outlet_code");
              if (saved) setOutletCode(saved.toUpperCase());
              else setOutletCode("");
            } catch {
              setOutletCode("");
            }
          }
          return;
        }
        setUsePassword(false);
        return apiFetch<{ outlets: MemberOutlet[] }>("/auth/demo-outlets").then((outletsRes) => {
          const list = outletsRes.data.outlets || [];
          if (list.length) {
            setOutlets(list);
          }
          if (outletParam) {
            setOutletCode(outletParam);
          }
        });
      })
      .catch(() => {
        setDemoEnabled(false);
        setHealthLoaded(true);
        setUsePassword(true);
        if (outletParam) {
          setOutletCode(outletParam);
        } else {
          try {
            const saved = window.localStorage.getItem("tp_last_outlet_code");
            setOutletCode(saved ? saved.toUpperCase() : "");
          } catch {
            setOutletCode("");
          }
        }
      });
  }, [outletParam]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    const normalizedOutlet = outletCode.trim().toUpperCase();
    if (!normalizedOutlet) {
      setErrorMsg("Enter your restaurant outlet code.");
      return;
    }
    const staffId = userId.trim();
    const missing = usePassword ? missingCredentialMessage(staffId, password) : null;
    if (missing) {
      setErrorMsg(missing);
      return;
    }
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = usePassword
        ? await apiFetch<LoginResponse>("/auth/login", {
            method: "POST",
            body: JSON.stringify({ outlet_code: normalizedOutlet, user_id: staffId, password }),
          })
        : await apiFetch<LoginResponse>("/auth/demo-login", {
            method: "POST",
            body: JSON.stringify({ outlet_code: normalizedOutlet, role }),
          });
      try {
        window.localStorage.setItem("tp_last_outlet_code", normalizedOutlet);
      } catch {
        // ignore storage errors
      }
      const me = await apiFetch<MeResponse>("/auth/me");
      if (me.data.outlet_id !== res.data.outlet_id || (!usePassword && me.data.role !== role)) {
        throw new ApiError(
          401,
          "SESSION_NOT_ESTABLISHED",
          "Sign-in succeeded but the staff session could not be verified."
        );
      }
      router.push(defaultRouteForRole(me.data.role, me.data.outlet_id));
    } catch (err) {
      setErrorMsg(signInErrorMessage(err, normalizedOutlet));
    } finally {
      setLoading(false);
    }
  };

  const showOutletInput = healthLoaded && !demoEnabled;

  return (
    <main className="tp-dark-shell flex min-h-screen items-center justify-center bg-[#090c10] px-4 py-10">
      <div className="w-full max-w-md space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#a3ff52] text-xs font-bold text-[#090c10]">
              TP
            </span>
            <div>
              <p className="text-sm font-bold text-slate-100">
                TablePilot <span className="text-[#a3ff52]">AI</span>
              </p>
              <p className="text-[11px] text-slate-400">Restaurant Operations</p>
            </div>
          </div>
          <Link href="/" className="text-xs font-medium text-[#a3ff52] hover:underline">
            Guest booking
          </Link>
        </div>

        <div className="rounded-panel border border-white/10 bg-[#0f141b] p-6 shadow-popover">
          {demoEnabled && !usePassword && (
            <div className="inline-flex items-center gap-1.5 rounded-full border border-amber-400/35 bg-amber-500/12 px-2.5 py-0.5 text-[11px] font-semibold text-amber-300">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Demo workspace sign-in</span>
            </div>
          )}
          <h1 className="mt-3 text-xl font-bold text-slate-100">Team Sign-In</h1>
          <p className="mt-1 text-xs text-slate-400">
            {demoEnabled && !usePassword
              ? "Select your restaurant outlet and shift workspace to sign in."
              : "Sign in with your restaurant outlet code, Staff ID, and password."}
          </p>

          {errorMsg && (
            <div
              role="alert"
              className="mt-4 rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-xs text-rose-200"
            >
              {errorMsg}
            </div>
          )}

          <form onSubmit={(e) => void handleLogin(e)} className="mt-5 space-y-4">
            <div>
              <label htmlFor="outlet-code" className="block text-xs font-semibold text-slate-200">
                {showOutletInput ? "Outlet code" : "Outlet"}
              </label>
              <div className="relative mt-1">
                <Building2
                  className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
                  aria-hidden="true"
                />
                {showOutletInput ? (
                  <input
                    id="outlet-code"
                    type="text"
                    aria-label="Outlet code"
                    placeholder="e.g. NEW-D96C"
                    value={outletCode}
                    onChange={(e) => setOutletCode(e.target.value.toUpperCase())}
                    required
                    className="min-h-[44px] w-full rounded-lg border border-white/15 bg-[#090c10] pl-9 pr-3 text-sm uppercase text-slate-100 placeholder:text-slate-500"
                  />
                ) : (
                  <>
                    <select
                      id="outlet-code"
                      value={outletCode}
                      onChange={(e) => setOutletCode(e.target.value)}
                      className="min-h-[44px] w-full appearance-none rounded-lg border border-white/15 bg-[#090c10] pl-9 pr-9 text-sm text-slate-100"
                    >
                      {outlets.map((o) => (
                        <option key={o.code} value={o.code} className="bg-[#0f141b] text-slate-100">
                          {o.code} · {o.name}
                        </option>
                      ))}
                    </select>
                    <ChevronDown
                      className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
                      aria-hidden="true"
                    />
                  </>
                )}
              </div>
            </div>

            {demoEnabled && (
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={usePassword}
                  onChange={(e) => setUsePassword(e.target.checked)}
                />
                Sign in with staff ID and password
              </label>
            )}

            {usePassword ? (
              <>
                <div>
                  <label htmlFor="staff-user" className="block text-xs font-semibold text-slate-200">
                    Staff ID
                  </label>
                  <input
                    id="staff-user"
                    value={userId}
                    onChange={(e) => setUserId(e.target.value)}
                    className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 bg-[#090c10] px-3 text-sm text-slate-100 placeholder:text-slate-500"
                    autoComplete="username"
                  />
                </div>
                <div>
                  <label htmlFor="staff-password" className="block text-xs font-semibold text-slate-200">
                    Password
                  </label>
                  <input
                    id="staff-password"
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 bg-[#090c10] px-3 text-sm text-slate-100 placeholder:text-slate-500"
                    autoComplete="current-password"
                  />
                </div>
              </>
            ) : (
              <div>
                <label htmlFor="staff-role" className="block text-xs font-semibold text-slate-200">
                  Role
                </label>
                <select
                  id="staff-role"
                  value={role}
                  onChange={(e) => setRole(e.target.value as StaffRole)}
                  className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 bg-[#090c10] px-3 text-sm text-slate-100"
                >
                  <option value="host" className="bg-[#0f141b]">Host — Live floor, arrivals, waitlist &amp; seating</option>
                  <option value="server" className="bg-[#0f141b]">Server — Assigned section &amp; table service</option>
                  <option value="cleaner" className="bg-[#0f141b]">Cleaning Staff — Table turnover &amp; cleaning tasks</option>
                  <option value="manager" className="bg-[#0f141b]">Manager — Floor layout, staff &amp; operations</option>
                  <option value="captain" className="bg-[#0f141b]">Captain — Floor, queue &amp; service coordination</option>
                  <option value="owner" className="bg-[#0f141b]">Owner — Analytics, billing &amp; outlet oversight</option>
                </select>
              </div>
            )}

            <ActionButton
              type="submit"
              variant="primary"
              size="touch"
              loading={loading}
              className="w-full"
            >
              {usePassword
                ? outletCode.trim()
                  ? `Sign in (${outletCode.trim().toUpperCase()})`
                  : "Sign in"
                : `Sign in as ${role} (${outletCode})`}
            </ActionButton>
          </form>
        </div>
      </div>
    </main>
  );
}

export default function StaffLoginPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-tp-bg px-4 py-10 text-sm text-tp-muted">
          Loading sign-in…
        </main>
      }
    >
      <StaffLoginInner />
    </Suspense>
  );
}
