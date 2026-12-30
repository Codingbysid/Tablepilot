"use client";

import React from "react";
import { RefreshCw, Wifi, WifiOff } from "lucide-react";
import { formatIstTime } from "@/lib/api";

export type SyncState = "live" | "polling" | "stale";

export function ConnectionStatus({
  syncState,
  lastSyncedAt,
  onRetry,
}: {
  syncState: SyncState;
  lastSyncedAt: string | null;
  onRetry?: () => void;
}) {
  const label =
    syncState === "live"
      ? "Live"
      : syncState === "polling"
        ? "Syncing"
        : "Offline / stale";
  const cls =
    syncState === "live"
      ? "border-emerald-400/35 bg-emerald-500/12 text-emerald-300"
      : syncState === "polling"
        ? "border-amber-400/35 bg-amber-500/12 text-amber-300"
        : "border-rose-400/40 bg-rose-500/14 text-rose-300";

  const Icon = syncState === "stale" ? WifiOff : Wifi;

  return (
    <div className="flex items-center gap-1.5" data-testid="connection-status">
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${cls}`}
        title={lastSyncedAt ? `Last synced ${formatIstTime(lastSyncedAt)} IST` : "Awaiting first sync"}
      >
        <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>{label}</span>
        {lastSyncedAt && (
          <span className="tp-mono-num font-normal opacity-80">
            · {formatIstTime(lastSyncedAt)}
          </span>
        )}
      </span>
      {syncState === "stale" && onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex min-h-[30px] items-center gap-1 rounded-lg border border-rose-400/40 bg-rose-500/15 px-2 text-[11px] font-semibold text-rose-200 hover:bg-rose-500/25"
        >
          <RefreshCw className="h-3 w-3" aria-hidden="true" />
          Retry
        </button>
      )}
    </div>
  );
}
