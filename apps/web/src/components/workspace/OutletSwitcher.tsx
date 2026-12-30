"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, ChevronDown } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { defaultRouteForRole, type MemberOutlet, type StaffRole } from "@/lib/workspaceTypes";
import { useToast } from "@/components/ui/ToastProvider";

const EMPTY_OUTLETS: MemberOutlet[] = [];

export function OutletSwitcher({
  currentOutletId,
  currentOutletCode,
  currentOutletName,
  role,
  demoFeaturesEnabled,
  memberOutlets = EMPTY_OUTLETS,
}: {
  currentOutletId: string;
  currentOutletCode: string;
  currentOutletName: string;
  role: StaffRole;
  demoFeaturesEnabled: boolean;
  memberOutlets?: MemberOutlet[];
}) {
  const router = useRouter();
  const { pushToast } = useToast();
  const [options, setOptions] = useState<MemberOutlet[]>(memberOutlets);
  const [switching, setSwitching] = useState(false);

  const memberOutletsKey = memberOutlets.map((o) => o.id).join(",");

  useEffect(() => {
    let cancelled = false;
    if (!demoFeaturesEnabled) {
      setOptions((prev) => {
        const prevKey = prev.map((o) => o.id).join(",");
        return prevKey === memberOutletsKey ? prev : memberOutlets;
      });
      return;
    }
    apiFetch<{ outlets: MemberOutlet[] }>("/auth/demo-outlets")
      .then((res) => {
        if (!cancelled && res.data.outlets?.length) {
          setOptions(res.data.outlets);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setOptions((prev) => {
            const prevKey = prev.map((o) => o.id).join(",");
            return prevKey === memberOutletsKey ? prev : memberOutlets;
          });
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [demoFeaturesEnabled, memberOutletsKey]);

  const handleChange = async (nextOutletId: string) => {
    const target = options.find((o) => o.id === nextOutletId);
    if (!target || target.id === currentOutletId) return;
    setSwitching(true);
    try {
      if (demoFeaturesEnabled) {
        const res = await apiFetch<{ outlet_id: string }>("/auth/demo-login", {
          method: "POST",
          body: JSON.stringify({ outlet_code: target.code, role }),
        });
        const me = await apiFetch<{ outlet_id: string; role: StaffRole }>("/auth/me");
        if (me.data.outlet_id !== res.data.outlet_id) {
          throw new Error("Could not establish session for selected outlet.");
        }
        router.push(defaultRouteForRole(me.data.role, me.data.outlet_id));
      } else {
        const res = await apiFetch<{ outlet_id: string; role: StaffRole }>("/auth/switch-outlet", {
          method: "POST",
          body: JSON.stringify({ outlet_id: target.id }),
        });
        const me = await apiFetch<{ outlet_id: string; role: StaffRole }>("/auth/me");
        if (me.data.outlet_id !== res.data.outlet_id) {
          throw new Error("Could not establish session for selected outlet.");
        }
        router.push(defaultRouteForRole(me.data.role, me.data.outlet_id));
      }
    } catch {
      pushToast("error", "Could not switch outlet", "Please sign in again.");
    } finally {
      setSwitching(false);
    }
  };

  if (options.length <= 1) {
    return (
      <div className="flex min-w-0 items-center gap-2">
        <Building2 className="h-4 w-4 shrink-0 text-[#a3ff52]" aria-hidden="true" />
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-slate-100">{currentOutletName || currentOutletCode}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="relative flex min-w-0 items-center">
      <Building2 className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-[#a3ff52]" aria-hidden="true" />
      <select
        aria-label="Switch outlet"
        data-testid="outlet-switcher"
        value={currentOutletId}
        disabled={switching}
        onChange={(e) => void handleChange(e.target.value)}
        className="min-h-[36px] max-w-[190px] sm:max-w-[230px] appearance-none truncate rounded-lg border border-white/10 bg-[#141b24] pl-8 pr-7 text-xs font-semibold text-slate-100 hover:border-white/20 hover:bg-[#1a2330] disabled:opacity-60"
      >
        {options.map((o) => (
          <option key={o.id} value={o.id} className="bg-[#0f141b] text-slate-100">
            {o.code} · {o.name}
          </option>
        ))}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
    </div>
  );
}
