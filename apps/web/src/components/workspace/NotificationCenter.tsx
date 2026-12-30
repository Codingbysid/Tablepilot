"use client";

import React from "react";
import { AlertTriangle, Bell, CheckCircle2 } from "lucide-react";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { EmptyState } from "@/components/ui/EmptyState";
import type { FloorAlert } from "@/lib/workspaceTypes";

export function NotificationCenter({
  open,
  onClose,
  alerts,
}: {
  open: boolean;
  onClose: () => void;
  alerts: FloorAlert[];
}) {
  return (
    <BottomSheet open={open} title={`Operational Alerts (${alerts.length})`} onClose={onClose}>
      {alerts.length === 0 ? (
        <EmptyState
          icon={<CheckCircle2 className="h-5 w-5 text-emerald-600" />}
          title="All clear"
          description="No active operational alerts require your attention right now."
        />
      ) : (
        <ul className="space-y-2.5">
          {alerts.map((a, idx) => {
            const isHigh = a.severity === "high";
            return (
              <li
                key={idx}
                className={`rounded-card border p-3 text-xs ${
                  isHigh
                    ? "border-rose-400/35 bg-rose-500/12"
                    : "border-amber-400/35 bg-amber-500/12"
                }`}
              >
                <div className="flex items-start gap-2">
                  {isHigh ? (
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
                  ) : (
                    <Bell className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold text-slate-100">
                      {a.title || a.table_label || "Attention needed"}
                    </p>
                    <p className="mt-0.5 text-slate-300">{a.message}</p>
                    {a.recommended_action && (
                      <p className="mt-1 font-medium text-[#a3ff52]">
                        Next step: {a.recommended_action}
                      </p>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </BottomSheet>
  );
}
