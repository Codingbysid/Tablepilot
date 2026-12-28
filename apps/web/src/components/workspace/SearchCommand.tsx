"use client";

import React, { useEffect, useMemo, useState } from "react";
import { Calendar, Clock, LayoutGrid, Search, X } from "lucide-react";
import type { FloorBooking, FloorQueue, FloorTable } from "@/lib/workspaceTypes";

export function SearchCommand({
  open,
  onClose,
  tables,
  bookings,
  queue,
  onSelectTable,
  onSelectBooking,
  onSelectQueue,
}: {
  open: boolean;
  onClose: () => void;
  tables: FloorTable[];
  bookings: FloorBooking[];
  queue: FloorQueue[];
  onSelectTable: (tableId: string) => void;
  onSelectBooking: (booking: FloorBooking) => void;
  onSelectQueue: (entry: FloorQueue) => void;
}) {
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (!open) {
      setQuery("");
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const q = query.trim().toLowerCase();

  const matches = useMemo(() => {
    const matchedTables = tables
      .filter(
        (t) =>
          !q ||
          t.label.toLowerCase().includes(q) ||
          t.section_name.toLowerCase().includes(q)
      )
      .slice(0, 8);
    const matchedBookings = bookings
      .filter(
        (b) =>
          !q ||
          b.guest_display_name.toLowerCase().includes(q) ||
          b.reference_code.toLowerCase().includes(q) ||
          (b.assigned_table_labels || []).some((l) => l.toLowerCase().includes(q))
      )
      .slice(0, 8);
    const matchedQueue = queue
      .filter(
        (e) =>
          !q ||
          e.guest_display_name.toLowerCase().includes(q) ||
          e.reference_code.toLowerCase().includes(q)
      )
      .slice(0, 8);
    return { matchedTables, matchedBookings, matchedQueue };
  }, [q, tables, bookings, queue]);

  if (!open) return null;

  const hasAny =
    matches.matchedTables.length +
      matches.matchedBookings.length +
      matches.matchedQueue.length >
    0;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/40 px-4 pt-16 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="Search guests, reservations, and tables"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-panel border border-tp-border bg-white shadow-popover"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 border-b border-tp-border px-4 py-3">
          <Search className="h-4 w-4 text-tp-muted" aria-hidden="true" />
          <input
            autoFocus
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search guest name, booking reference, or table number…"
            className="w-full bg-transparent text-sm text-tp-ink placeholder:text-tp-muted focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close search"
            className="rounded p-1 text-tp-muted hover:bg-tp-subtle hover:text-tp-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-[60vh] space-y-4 overflow-y-auto p-3">
          {!hasAny && (
            <p className="py-6 text-center text-xs text-tp-muted">
              No matching guests, reservations, or tables found.
            </p>
          )}

          {matches.matchedBookings.length > 0 && (
            <div>
              <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
                Reservations
              </p>
              <ul className="space-y-0.5">
                {matches.matchedBookings.map((b) => (
                  <li key={b.id}>
                    <button
                      type="button"
                      onClick={() => {
                        onSelectBooking(b);
                        onClose();
                      }}
                      className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs hover:bg-tp-subtle"
                    >
                      <span className="flex items-center gap-2">
                        <Calendar className="h-3.5 w-3.5 text-violet-600" aria-hidden="true" />
                        <strong className="text-tp-ink">{b.guest_display_name}</strong>
                        <span className="text-tp-muted">· {b.party_size} guests</span>
                      </span>
                      <span className="tabular-nums text-tp-muted">
                        {b.local_time_label} · {b.reference_code}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {matches.matchedQueue.length > 0 && (
            <div>
              <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
                Waitlist
              </p>
              <ul className="space-y-0.5">
                {matches.matchedQueue.map((e) => (
                  <li key={e.id}>
                    <button
                      type="button"
                      onClick={() => {
                        onSelectQueue(e);
                        onClose();
                      }}
                      className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs hover:bg-tp-subtle"
                    >
                      <span className="flex items-center gap-2">
                        <Clock className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
                        <strong className="text-tp-ink">{e.guest_display_name}</strong>
                        <span className="text-tp-muted">· {e.party_size} guests</span>
                      </span>
                      <span className="tabular-nums text-tp-muted">
                        {e.elapsed_wait_minutes ?? 0}m wait · {e.reference_code}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {matches.matchedTables.length > 0 && (
            <div>
              <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
                Tables
              </p>
              <ul className="space-y-0.5">
                {matches.matchedTables.map((t) => (
                  <li key={t.id}>
                    <button
                      type="button"
                      onClick={() => {
                        onSelectTable(t.id);
                        onClose();
                      }}
                      className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs hover:bg-tp-subtle"
                    >
                      <span className="flex items-center gap-2">
                        <LayoutGrid className="h-3.5 w-3.5 text-brand-700" aria-hidden="true" />
                        <strong className="text-tp-ink">{t.label}</strong>
                        <span className="text-tp-muted">· {t.section_name}</span>
                      </span>
                      <span className="text-tp-muted">{t.seats} seats</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
