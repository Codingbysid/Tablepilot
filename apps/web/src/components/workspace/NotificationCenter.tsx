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
                    ? "border-red-200 bg-red-50/70"
                    : "border-amber-200 bg-amber-50/70"
                }`}
              >
                <div className="flex items-start gap-2">
                  {isHigh ? (
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />
                  ) : (
                    <Bell className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold text-tp-ink">
                      {a.title || a.table_label || "Attention needed"}
                    </p>
                    <p className="mt-0.5 text-tp-muted">{a.message}</p>
                    {a.recommended_action && (
                      <p className="mt-1 font-medium text-tp-ink">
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
