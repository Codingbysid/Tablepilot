"use client";

import React from "react";
import { Accessibility, Clock, Users } from "lucide-react";
import {
  deriveTableVisualState,
  formatStageLabel,
  type FloorTable,
} from "@/lib/workspaceTypes";
import { StatusBadge } from "@/components/ui/StatusBadge";

export function TableCard({
  table,
  selected = false,
  recommended = false,
  dimmed = false,
  onSelect,
}: {
  table: FloorTable;
  selected?: boolean;
  recommended?: boolean;
  dimmed?: boolean;
  onSelect: (tableId: string) => void;
}) {
  const vstate = deriveTableVisualState(table);
  const isStepFree = table.verified_features.includes("step_free");

  return (
    <button
      type="button"
      onClick={() => onSelect(table.id)}
      data-testid={`table-card-${table.label}`}
      aria-pressed={selected}
      className={`flex min-h-[44px] w-full flex-col gap-1.5 rounded-card border bg-[#0f141b] p-3 text-left transition-all duration-150 hover:border-white/25 hover:bg-[#141b24] ${
        selected
          ? "border-[#a3ff52]/65 ring-2 ring-[#a3ff52]/30"
          : recommended
            ? "border-[#a3ff52]/50 ring-1 ring-[#a3ff52]/25"
            : "border-white/10"
      } ${dimmed ? "opacity-45" : ""}`}
    >
      <div className="flex w-full items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-bold text-slate-100">{table.label}</span>
          <span className="tp-mono-num inline-flex items-center gap-1 text-xs text-slate-400">
            <Users className="h-3 w-3" aria-hidden="true" />
            {table.seats} seats
          </span>
          <span className="text-[11px] text-slate-500">· {table.section_name}</span>
          {isStepFree && (
            <span className="inline-flex items-center gap-0.5 rounded border border-sky-400/35 bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-200">
              <Accessibility className="h-3 w-3" aria-hidden="true" />
              Step-free
            </span>
          )}
        </div>
        <StatusBadge tone={vstate} compact />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
        <span>
          {table.session ? (
            <>
              Party of <strong className="text-slate-100">{table.session.party_size}</strong> ·{" "}
              {formatStageLabel(table.session.meal_stage)}
              {table.session.elapsed_minutes !== null && ` (${table.session.elapsed_minutes}m)`}
            </>
          ) : table.closure_reason ? (
            table.closure_reason
          ) : (
            table.status_label
          )}
        </span>
        {table.next_commitment && (
          <span className="inline-flex items-center gap-1 font-medium text-violet-300">
            <Clock className="h-3 w-3" aria-hidden="true" />
            {table.upcoming_protect_label || `Protected ${table.next_commitment.local_start_label}`}
          </span>
        )}
      </div>
    </button>
  );
}
