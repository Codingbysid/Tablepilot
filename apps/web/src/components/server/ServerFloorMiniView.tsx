"use client";

import React from "react";
import { deriveTableVisualState, type FloorTable } from "@/lib/workspaceTypes";
import type { TranslationDict } from "@/lib/i18n";

export function ServerFloorMiniView({
  tables,
  t,
  darkMode,
}: {
  tables: FloorTable[];
  t: TranslationDict;
  darkMode: boolean;
}) {
  return (
    <div className="space-y-3" data-testid="server-floor-view">
      <p className={`text-xs ${darkMode ? "text-slate-400" : "text-tp-muted"}`}>
        Read-only section overview. Guest contact details stay hidden.
      </p>
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 md:grid-cols-4">
        {tables.map((tb) => {
          const v = deriveTableVisualState(tb);
          const color =
            v === "OVERRUNNING"
              ? darkMode
                ? "border-red-700 bg-red-950/60 text-red-100"
                : "border-rose-400/45 bg-rose-500/12 text-rose-200"
              : v === "CLEANING"
                ? darkMode
                  ? "border-amber-700 bg-amber-950/60 text-amber-100"
                  : "border-amber-400/45 bg-amber-500/12 text-amber-200"
                : v === "OCCUPIED"
                  ? darkMode
                    ? "border-blue-700 bg-blue-950/60 text-blue-100"
                    : "border-sky-400/45 bg-sky-500/12 text-sky-200"
                  : v === "RESERVED"
                    ? darkMode
                      ? "border-violet-700 bg-violet-950/60 text-violet-100"
                      : "border-violet-400/45 bg-violet-500/12 text-violet-200"
                    : darkMode
                      ? "border-emerald-700 bg-emerald-950/60 text-emerald-100"
                      : "border-emerald-400/45 bg-emerald-500/12 text-emerald-200";
          return (
            <div key={tb.id} className={`rounded-xl border p-3 text-xs ${color}`}>
              <div className="flex items-center justify-between font-bold">
                <span className="text-base">{tb.label}</span>
                <span>{tb.seats}p</span>
              </div>
              <div className="mt-1 font-medium">
                {tb.session ? t.stages[tb.session.meal_stage] || tb.session.meal_stage : v}
              </div>
              {tb.next_commitment && (
                <div className="mt-0.5 text-[10px] opacity-85">
                  Next {tb.next_commitment.local_start_label}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
