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
      className={`flex min-h-[44px] w-full flex-col gap-1.5 rounded-card border bg-white p-3 text-left transition-all duration-150 hover:border-brand-300 hover:shadow-subtle ${
        selected
          ? "border-brand-700 ring-2 ring-brand-700/20"
          : recommended
            ? "border-brand-500 ring-2 ring-brand-500/25"
            : "border-tp-border"
      } ${dimmed ? "opacity-50" : ""}`}
    >
      <div className="flex w-full items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-sm font-bold text-tp-ink">{table.label}</span>
          <span className="inline-flex items-center gap-1 text-xs text-tp-muted">
            <Users className="h-3 w-3" aria-hidden="true" />
            {table.seats} seats
          </span>
          <span className="text-[11px] text-tp-muted">· {table.section_name}</span>
          {isStepFree && (
            <span className="inline-flex items-center gap-0.5 rounded bg-brand-50 px-1.5 py-0.5 text-[10px] font-semibold text-brand-800">
              <Accessibility className="h-3 w-3" aria-hidden="true" />
              Step-free
            </span>
          )}
        </div>
        <StatusBadge tone={vstate} compact />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-tp-muted">
        <span>
          {table.session ? (
            <>
              Party of <strong className="text-tp-ink">{table.session.party_size}</strong> ·{" "}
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
          <span className="inline-flex items-center gap-1 font-medium text-violet-800">
            <Clock className="h-3 w-3" aria-hidden="true" />
            {table.upcoming_protect_label || `Protected ${table.next_commitment.local_start_label}`}
          </span>
        )}
      </div>
    </button>
  );
}
