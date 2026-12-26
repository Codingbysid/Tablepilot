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
      <span className="hidden items-center gap-1 rounded-lg border border-tp-border bg-white px-2.5 py-1 text-xs font-medium text-tp-ink sm:inline-flex">
        <CalendarClock className="h-3.5 w-3.5 text-tp-muted" aria-hidden="true" />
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
                ? "border-violet-300 bg-violet-50 text-violet-900"
                : "border-tp-border bg-white text-tp-muted"
            }`}
          >
            {OFFSETS.map((m) => (
              <option key={m} value={m}>
                {m === 0 ? "Now (Live)" : `Commitments +${m}m`}
              </option>
            ))}
          </select>
          {offsetMinutes > 0 && (
            <button
              type="button"
              onClick={() => onOffsetChange(0)}
              className="inline-flex min-h-[34px] items-center gap-1 rounded-lg border border-brand-200 bg-brand-50 px-2.5 text-xs font-semibold text-brand-800 hover:bg-brand-100"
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
