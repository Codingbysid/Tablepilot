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
      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
      : syncState === "polling"
        ? "border-amber-200 bg-amber-50 text-amber-900"
        : "border-red-200 bg-red-50 text-red-800";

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
          <span className="hidden tabular-nums font-normal opacity-80 xl:inline">
            · {formatIstTime(lastSyncedAt)}
          </span>
        )}
      </span>
      {syncState === "stale" && onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex min-h-[30px] items-center gap-1 rounded-lg border border-red-200 bg-white px-2 text-[11px] font-semibold text-red-800 hover:bg-red-50"
        >
          <RefreshCw className="h-3 w-3" aria-hidden="true" />
          Retry
        </button>
      )}
    </div>
  );
}
