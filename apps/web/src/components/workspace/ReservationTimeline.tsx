"use client";

import React from "react";

export interface TimelineSlot {
  start_utc: string;
  label: string;
}

export interface TimelineBlock {
  type: string;
  owner_id: string;
  label: string;
  reference_code: string | null;
  start_utc: string;
  end_utc: string;
  start_label: string;
  end_label: string;
}

export interface TimelineRow {
  table_id: string;
  label: string;
  seats: number;
  section_code: string;
  section_name: string;
  blocks: TimelineBlock[];
}

const BLOCK_STYLES: Record<string, string> = {
  BOOKING: "bg-violet-100 border-violet-300 text-violet-900",
  HOLD: "bg-violet-50 border-dashed border-violet-300 text-violet-800",
  VISIT: "bg-blue-100 border-blue-300 text-blue-900",
  CLEANING: "bg-amber-100 border-amber-300 text-amber-900",
  CLOSURE: "bg-slate-200 border-slate-400 text-slate-800",
  OFFER: "bg-emerald-100 border-emerald-300 text-emerald-900",
};

export function ReservationTimeline({
  windowStartUtc,
  windowEndUtc,
  nowUtc,
  slots,
  rows,
  onSelectBookingId,
}: {
  windowStartUtc: string;
  windowEndUtc: string;
  nowUtc: string;
  slots: TimelineSlot[];
  rows: TimelineRow[];
  onSelectBookingId?: (bookingId: string) => void;
}) {
  const startMs = new Date(windowStartUtc).getTime();
  const endMs = new Date(windowEndUtc).getTime();
  const totalMs = Math.max(1, endMs - startMs);
  const nowPct = Math.max(0, Math.min(100, ((new Date(nowUtc).getTime() - startMs) / totalMs) * 100));

  return (
    <div
      data-testid="reservation-timeline"
      className="overflow-x-auto rounded-panel border border-tp-border bg-white shadow-subtle"
    >
      <div className="min-w-[900px]">
        {/* Header row */}
        <div className="sticky top-0 z-20 flex border-b border-tp-border bg-tp-subtle/60 text-[10px] font-semibold text-tp-muted">
          <div className="sticky left-0 z-10 w-32 shrink-0 border-r border-tp-border bg-tp-subtle px-3 py-2">
            Table
          </div>
          <div className="relative flex flex-1">
            {slots.map((s) => (
              <div
                key={s.start_utc}
                className="flex-1 border-r border-tp-border/60 px-1 py-2 text-center tabular-nums"
              >
                {s.label.replace(":00 ", " ").replace(":30 ", ":30")}
              </div>
            ))}
          </div>
        </div>

        {/* Table rows */}
        <div className="divide-y divide-tp-border">
          {rows.map((row) => (
            <div key={row.table_id} className="flex items-stretch text-xs">
              <div className="sticky left-0 z-10 flex w-32 shrink-0 flex-col justify-center border-r border-tp-border bg-white px-3 py-2">
                <span className="font-bold text-tp-ink">
                  {row.label}{" "}
                  <span className="font-normal text-tp-muted">({row.seats}p)</span>
                </span>
                <span className="truncate text-[10px] text-tp-muted">{row.section_name}</span>
              </div>
              <div className="relative h-12 flex-1 bg-tp-bg/40">
                {/* Current time indicator */}
                {nowPct > 0 && nowPct < 100 && (
                  <div
                    aria-hidden="true"
                    style={{ left: `${nowPct}%` }}
                    className="pointer-events-none absolute inset-y-0 z-10 w-0.5 bg-red-600/70"
                  />
                )}
                {/* Gridlines */}
                <div className="absolute inset-0 flex">
                  {slots.map((s) => (
                    <div key={s.start_utc} className="flex-1 border-r border-tp-border/40" />
                  ))}
                </div>
                {/* Blocks */}
                {row.blocks.map((b, i) => {
                  const bStart = Math.max(startMs, new Date(b.start_utc).getTime());
                  const bEnd = Math.min(endMs, new Date(b.end_utc).getTime());
                  if (bEnd <= bStart) return null;
                  const leftPct = ((bStart - startMs) / totalMs) * 100;
                  const widthPct = Math.max(3, ((bEnd - bStart) / totalMs) * 100);
                  const cls = BLOCK_STYLES[b.type] || "bg-slate-100 border-slate-300 text-slate-800";
                  return (
                    <button
                      key={`${b.owner_id}-${i}`}
                      type="button"
                      title={`${b.label} (${b.start_label}–${b.end_label})`}
                      onClick={() => {
                        if (b.type === "BOOKING" && onSelectBookingId) {
                          onSelectBookingId(b.owner_id);
                        }
                      }}
                      style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                      className={`absolute top-1.5 bottom-1.5 z-20 truncate rounded-md border px-1.5 text-left text-[10px] font-semibold transition hover:brightness-95 ${cls}`}
                    >
                      {b.label}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
