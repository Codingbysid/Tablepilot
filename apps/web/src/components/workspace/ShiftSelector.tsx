"use client";

import React from "react";
import { CalendarClock, RotateCcw } from "lucide-react";

const OFFSETS = [0, 15, 30, 45, 60, 75, 90];

export function ShiftSelector({
  shiftName,
  offsetMinutes,
  onOffsetChange,
}: {
  shiftName: string;
  offsetMinutes: number;
  onOffsetChange?: (next: number) => void;
}) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="hidden items-center gap-1 rounded-lg border border-white/10 bg-[#141b24] px-2.5 py-1 text-xs font-medium text-slate-200 sm:inline-flex">
        <CalendarClock className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
        <span>{shiftName || "Dinner"}</span>
      </span>
      {onOffsetChange && (
        <div className="flex items-center gap-1">
          <select
            aria-label="Upcoming commitments preview"
            data-testid="commitments-offset-select"
            value={offsetMinutes}
            onChange={(e) => onOffsetChange(Number(e.target.value))}
            className={`min-h-[34px] rounded-lg border px-2 text-xs font-medium ${
              offsetMinutes > 0
                ? "border-violet-400/40 bg-violet-500/15 text-violet-200"
                : "border-white/10 bg-[#141b24] text-slate-300"
            }`}
          >
            {OFFSETS.map((m) => (
              <option key={m} value={m} className="bg-[#0f141b] text-slate-100">
                {m === 0 ? "Now (Live)" : `Commitments +${m}m`}
              </option>
            ))}
          </select>
          {offsetMinutes > 0 && (
            <button
              type="button"
              onClick={() => onOffsetChange(0)}
              className="inline-flex min-h-[34px] items-center gap-1 rounded-lg border border-[#a3ff52]/35 bg-[#a3ff52]/12 px-2.5 text-xs font-semibold text-[#a3ff52] hover:bg-[#a3ff52]/20"
            >
              <RotateCcw className="h-3 w-3" aria-hidden="true" />
              Back to Live
            </button>
          )}
        </div>
      )}
    </div>
  );
}
