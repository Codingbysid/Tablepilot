"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ApiError, apiFetch } from "@/lib/api";

interface LoginResponse {
  outlet_id: string;
  outlet_code: string;
  role: "owner" | "manager" | "host" | "server";
  display_name: string;
}

interface MeResponse {
  outlet_id: string;
  role: "owner" | "manager" | "host" | "server";
}

export default function StaffLoginPage() {
  const router = useRouter();
  const [outletCode, setOutletCode] = useState<"BLR-01" | "BLR-02">("BLR-01");
  const [role, setRole] = useState<"owner" | "manager" | "host" | "server">("host");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch<LoginResponse>("/auth/demo-login", {
        method: "POST",
        body: JSON.stringify({ outlet_code: outletCode, role }),
      });
      const me = await apiFetch<MeResponse>("/auth/me");
      if (me.data.outlet_id !== res.data.outlet_id || me.data.role !== role) {
        throw new ApiError(401, "SESSION_NOT_ESTABLISHED", "Sign-in succeeded but the staff session was not stored.");
      }
      const oid = me.data.outlet_id;
      if (me.data.role === "server") {
        router.push(`/staff/${oid}/server`);
      } else if (me.data.role === "owner") {
        router.push(`/staff/${oid}/owner`);
      } else {
        router.push(`/staff/${oid}/floor`);
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Sign-in failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="mx-auto max-w-md px-4 py-10">
      <Link href="/" className="text-xs font-medium text-brand-700 hover:underline">
        ← Home
      </Link>
      <div className="mt-4 rounded-xl border border-stone-200 bg-white p-6 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-wide text-amber-800">
          Non-Production Demo Auth Only
        </p>
        <h1 className="mt-1 text-2xl font-bold text-stone-900">Team Sign-In</h1>
        <p className="mt-1 text-xs text-stone-600">
          Choose an outlet and role. Disabled automatically when APP_ENV=production.
        </p>

        {errorMsg && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900"
          >
            {errorMsg}
          </div>
        )}

        <form onSubmit={handleLogin} className="mt-5 space-y-4">
          <div>
            <label htmlFor="outlet-code" className="block text-sm font-medium text-stone-800">
              Outlet
            </label>
            <select
              id="outlet-code"
              value={outletCode}
              onChange={(e) => setOutletCode(e.target.value as "BLR-01" | "BLR-02")}
              className="mt-1 min-h-[44px] w-full rounded-lg border border-stone-300 bg-white px-3 text-sm"
            >
              <option value="BLR-01">BLR-01 · Banyan Courtyard (Indiranagar)</option>
              <option value="BLR-02">BLR-02 · Kaveri Veranda (Koramangala)</option>
            </select>
          </div>

          <div>
            <label htmlFor="staff-role" className="block text-sm font-medium text-stone-800">
              Role
            </label>
            <select
              id="staff-role"
              value={role}
              onChange={(e) =>
                setRole(e.target.value as "owner" | "manager" | "host" | "server")
              }
              className="mt-1 min-h-[44px] w-full rounded-lg border border-stone-300 bg-white px-3 text-sm"
            >
              <option value="host">Host — Floor, waitlist, check-in, seating</option>
              <option value="server">Server — Assigned section &amp; meal stages</option>
              <option value="manager">Manager — Floor editor, closures, operations</option>
              <option value="owner">Owner — Reports, bills, forecast, staffing</option>
            </select>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="min-h-[44px] w-full rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
          >
            {loading ? "Signing in..." : `Sign in as ${role} (${outletCode})`}
          </button>
        </form>
      </div>
    </main>
  );
}
