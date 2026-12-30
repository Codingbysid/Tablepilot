"use client";

import React from "react";
import { Bell, Search, Sparkles, Wrench } from "lucide-react";
import { formatIstTime } from "@/lib/api";
import type { MemberOutlet, StaffRole } from "@/lib/workspaceTypes";
import { ConnectionStatus, type SyncState } from "@/components/workspace/ConnectionStatus";
import { OutletSwitcher } from "@/components/workspace/OutletSwitcher";
import { ShiftSelector } from "@/components/workspace/ShiftSelector";

export function TopNavigation({
  outletId,
  outletCode,
  outletName,
  organizationName,
  employeeName,
  role,
  localTimeIso,
  shiftName,
  offsetMinutes = 0,
  onOffsetChange,
  syncState,
  lastSyncedAt,
  onRetry,
  alertCount,
  onOpenAlerts,
  onOpenSearch,
  onOpenAssistant,
  demoFeaturesEnabled,
  onOpenDevTools,
  memberOutlets,
}: {
  outletId: string;
  outletCode: string;
  outletName: string;
  organizationName?: string;
  employeeName: string;
  role: StaffRole;
  localTimeIso: string | null;
  shiftName: string;
  offsetMinutes?: number;
  onOffsetChange?: (offset: number) => void;
  syncState: SyncState;
  lastSyncedAt: string | null;
  onRetry?: () => void;
  alertCount: number;
  onOpenAlerts: () => void;
  onOpenSearch?: () => void;
  onOpenAssistant: () => void;
  demoFeaturesEnabled: boolean;
  onOpenDevTools?: () => void;
  memberOutlets?: MemberOutlet[];
}) {
  const roleLabel = role.charAt(0).toUpperCase() + role.slice(1);

  return (
    <header className="sticky top-0 z-30 flex min-h-[56px] flex-wrap items-center justify-between gap-2 border-b border-white/10 bg-[#0f141b]/95 px-3 py-2 backdrop-blur sm:px-4">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <div className="min-w-0">
          {organizationName && (
            <p className="hidden truncate text-[10px] font-medium uppercase tracking-wide text-slate-400 lg:block">
              {organizationName}
            </p>
          )}
          <OutletSwitcher
            currentOutletId={outletId}
            currentOutletCode={outletCode}
            currentOutletName={outletName}
            role={role}
            demoFeaturesEnabled={demoFeaturesEnabled}
            memberOutlets={memberOutlets}
          />
        </div>

        <span className="hidden h-5 w-px bg-white/10 sm:block" aria-hidden="true" />

        <ShiftSelector
          shiftName={shiftName}
          offsetMinutes={offsetMinutes}
          onOffsetChange={onOffsetChange}
        />

        <span
          data-testid="outlet-clock"
          className="tp-mono-num hidden rounded-md border border-white/10 bg-[#141b24] px-2 py-1 text-[11px] font-semibold text-slate-200 lg:inline"
        >
          {localTimeIso ? `${formatIstTime(localTimeIso)} IST` : "—"}
        </span>
      </div>

      <div className="flex items-center gap-1.5 sm:gap-2">
        <ConnectionStatus syncState={syncState} lastSyncedAt={lastSyncedAt} onRetry={onRetry} />

        {onOpenSearch && (
          <button
            type="button"
            onClick={onOpenSearch}
            aria-label="Search guests, reservations, and tables"
            className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-white/10 bg-[#141b24] px-2.5 text-xs font-medium text-slate-300 hover:border-white/20 hover:bg-[#1a2330] hover:text-white"
          >
            <Search className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden xl:inline">Search</span>
          </button>
        )}

        <button
          type="button"
          onClick={onOpenAssistant}
          data-testid="ask-tablepilot-toggle"
          className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-[#a3ff52]/30 bg-[#a3ff52]/10 px-2.5 text-xs font-semibold text-[#a3ff52] hover:bg-[#a3ff52]/20"
        >
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          <span className="hidden sm:inline">Ask TablePilot</span>
        </button>

        <button
          type="button"
          onClick={onOpenAlerts}
          aria-label={`Open alerts (${alertCount})`}
          className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 bg-[#141b24] text-slate-200 hover:bg-[#1a2330]"
        >
          <Bell className="h-4 w-4" aria-hidden="true" />
          {alertCount > 0 && (
            <span className="tp-mono-num absolute -right-1 -top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-bold text-white">
              {alertCount}
            </span>
          )}
        </button>

        {demoFeaturesEnabled && onOpenDevTools && (
          <button
            type="button"
            onClick={onOpenDevTools}
            data-testid="dev-tools-toggle"
            aria-label="Open testing tools"
            title="Non-production testing workspace"
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-amber-400/35 bg-amber-500/12 text-amber-300 hover:bg-amber-500/20"
          >
            <Wrench className="h-4 w-4" aria-hidden="true" />
          </button>
        )}

        <div className="hidden items-center gap-2 border-l border-white/10 pl-2 xl:flex">
          <div className="text-right leading-tight">
            <p className="max-w-[120px] truncate text-xs font-semibold text-slate-100">
              {employeeName}
            </p>
            <p className="text-[10px] font-medium text-slate-400">{roleLabel}</p>
          </div>
        </div>
      </div>
    </header>
  );
}
