"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Lock } from "lucide-react";
import { ApiError, apiFetch } from "@/lib/api";
import type { FloorAlert, PilotMode, StaffIdentity, StaffRole } from "@/lib/workspaceTypes";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { Sidebar } from "@/components/workspace/Sidebar";
import { TopNavigation } from "@/components/workspace/TopNavigation";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { NotificationCenter } from "@/components/workspace/NotificationCenter";
import { AskTablePilotDrawer } from "@/components/workspace/AskTablePilotDrawer";
import { DevToolsDrawer } from "@/components/workspace/DevToolsDrawer";

export function ApplicationShell({
  outletId,
  outletCode,
  outletName,
  organizationName,
  role,
  localTimeIso,
  shiftName = "Dinner",
  offsetMinutes = 0,
  onOffsetChange,
  syncState = "live",
  lastSyncedAt = null,
  onRetry,
  alerts = [],
  demoFeaturesEnabled = false,
  pilotMode,
  authRequired = false,
  onOpenSearch,
  onDataChanged,
  fullBleed = false,
  children,
}: {
  outletId: string;
  outletCode: string;
  outletName: string;
  organizationName?: string;
  role?: StaffRole;
  localTimeIso?: string | null;
  shiftName?: string;
  offsetMinutes?: number;
  onOffsetChange?: (offset: number) => void;
  syncState?: SyncState;
  lastSyncedAt?: string | null;
  onRetry?: () => void;
  alerts?: FloorAlert[];
  demoFeaturesEnabled?: boolean;
  pilotMode?: PilotMode;
  authRequired?: boolean;
  onOpenSearch?: () => void;
  onDataChanged?: () => void;
  fullBleed?: boolean;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [devToolsOpen, setDevToolsOpen] = useState(false);
  const [identity, setIdentity] = useState<StaffIdentity | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);

  const loadMe = useCallback(async () => {
    try {
      const res = await apiFetch<StaffIdentity>("/auth/me");
      setIdentity(res.data);
      setSessionExpired(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setIdentity(null);
        setSessionExpired(true);
      }
    }
  }, []);

  useEffect(() => {
    void loadMe();
  }, [loadMe, outletId]);

  const handleSignOut = async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // Proceed to sign-in even if logout request fails
    }
    router.push("/staff/login");
  };

  const effectiveRole: StaffRole = role || identity?.role || "host";
  const effectiveDemo =
    demoFeaturesEnabled && (identity ? Boolean(identity.demo_features_enabled ?? true) : true);
  const showAuthLock = authRequired || sessionExpired;

  return (
    <ToastProvider>
      <div className="tp-dark-shell flex min-h-screen w-full bg-[#090c10] text-slate-100">
        <Sidebar
          outletId={outletId}
          role={effectiveRole}
          employeeName={identity?.display_name || "Staff"}
          pilotMode={pilotMode}
          collapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
          alertCount={alerts.length}
          onOpenAlerts={() => setAlertsOpen(true)}
          onSignOut={() => void handleSignOut()}
        />

        <div className="flex min-w-0 flex-1 flex-col pb-20 md:pb-0">
          <TopNavigation
            outletId={outletId}
            outletCode={outletCode || identity?.outlet_code || ""}
            outletName={outletName || identity?.outlet_name || ""}
            organizationName={organizationName || identity?.organization_name}
            employeeName={identity?.display_name || "Staff"}
            role={effectiveRole}
            localTimeIso={localTimeIso ?? null}
            shiftName={shiftName}
            offsetMinutes={offsetMinutes}
            onOffsetChange={onOffsetChange}
            syncState={syncState}
            lastSyncedAt={lastSyncedAt}
            onRetry={onRetry}
            alertCount={alerts.length}
            onOpenAlerts={() => setAlertsOpen(true)}
            onOpenSearch={onOpenSearch}
            onOpenAssistant={() => setAssistantOpen(true)}
            demoFeaturesEnabled={effectiveDemo}
            onOpenDevTools={effectiveDemo ? () => setDevToolsOpen(true) : undefined}
            memberOutlets={identity?.member_outlets}
          />

          {(pilotMode === "SHADOW" || pilotMode === "DEMO") && !showAuthLock && (
            <div
              data-testid="pilot-mode-banner"
              className={`flex items-center justify-center gap-2 border-b px-3 py-1 text-[11px] font-semibold ${
                pilotMode === "SHADOW"
                  ? "border-amber-400/25 bg-amber-500/10 text-amber-200"
                  : "border-violet-400/25 bg-violet-500/10 text-violet-200"
              }`}
            >
              <span>
                {pilotMode === "SHADOW"
                  ? "SHADOW MODE · Recommendations logged only — live mutations & guest messages suppressed"
                  : "DEMO MODE · Synthetic outlet data"}
              </span>
            </div>
          )}

          {showAuthLock ? (
            <main className="flex flex-1 items-center justify-center p-6">
              <div
                role="alert"
                className="w-full max-w-md rounded-panel border border-white/15 bg-[#0f141b] p-6 text-center shadow-popover"
              >
                <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-full border border-rose-400/35 bg-rose-500/15 text-rose-300">
                  <Lock className="h-5 w-5" aria-hidden="true" />
                </div>
                <h1 className="text-lg font-semibold text-slate-100">Staff sign-in required</h1>
                <p className="mt-1 text-sm text-slate-400">
                  Your session has expired or is unavailable. Sign in again to view live outlet
                  data.
                </p>
                <Link
                  href="/staff/login"
                  className="tp-btn-lime mt-4 inline-flex min-h-[44px] w-full items-center justify-center rounded-lg px-4 text-sm"
                >
                  Sign in again
                </Link>
              </div>
            </main>
          ) : (
            <main className={`min-w-0 flex-1 ${fullBleed ? "flex flex-col" : "p-4 sm:p-5"}`}>
              {children}
            </main>
          )}
        </div>

        <NotificationCenter
          open={alertsOpen}
          onClose={() => setAlertsOpen(false)}
          alerts={alerts}
        />

        <AskTablePilotDrawer
          open={assistantOpen}
          onClose={() => setAssistantOpen(false)}
          outletId={outletId}
        />

        {effectiveDemo && (
          <DevToolsDrawer
            open={devToolsOpen}
            onClose={() => setDevToolsOpen(false)}
            outletId={outletId}
            outletCode={outletCode || identity?.outlet_code || ""}
            onChanged={() => {
              if (onDataChanged) onDataChanged();
            }}
          />
        )}
      </div>
    </ToastProvider>
  );
}
