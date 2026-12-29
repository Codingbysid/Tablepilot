"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ApiError, apiFetch } from "@/lib/api";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ActionButton } from "@/components/ui/ActionButton";
import type { StaffRole } from "@/lib/workspaceTypes";

interface EndOfServiceData {
  service_date: string;
  shift_name: string;
  as_of_utc: string;
  ready_to_close: boolean;
  counts: {
    waiting_parties: number;
    unresolved_reservations: number;
    late_arrivals: number;
    active_offers: number;
    occupied_tables: number;
    cleaning_tables: number;
    external_conflicts: number;
  };
  items: {
    waiting_parties: { id: string; reference_code: string; guest_display_name: string; party_size: number; state: string }[];
    unresolved_reservations: { id: string; reference_code: string; guest_display_name: string; party_size: number; status: string; scheduled_label: string; is_late: boolean }[];
    occupied_tables: { table_label: string; party_size: number; meal_stage: string }[];
    cleaning_tables: { table_label: string }[];
  };
  recent_reconciliations: { id: string; service_date: string; shift_name: string; closed_by: string; closed_at: string; notes: string | null }[];
}

export function EndOfServiceModal({
  open,
  onClose,
  outletId,
  role,
  onClosed,
}: {
  open: boolean;
  onClose: () => void;
  outletId: string;
  role?: StaffRole;
  onClosed?: () => void;
}) {
  const [data, setData] = useState<EndOfServiceData | null>(null);
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await apiFetch<EndOfServiceData>(`/outlets/${outletId}/end-of-service`);
      setData(res.data);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Could not load end-of-service review.");
    } finally {
      setLoading(false);
    }
  }, [outletId]);

  useEffect(() => {
    if (open) {
      setMsg(null);
      void load();
    }
  }, [open, load]);

  const canClose = role === "manager" || role === "owner" || role === "captain";

  const handleCloseout = async () => {
    setSaving(true);
    setErr(null);
    try {
      await apiFetch(`/outlets/${outletId}/end-of-service/close`, {
        method: "POST",
        body: JSON.stringify({ notes }),
      });
      setMsg("Shift closeout recorded without auto-cancelling or auto-marking guests.");
      setNotes("");
      await load();
      onClosed?.();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Could not record shift closeout.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <BottomSheet open={open} onClose={onClose} title="End-of-Service Review">
      <div data-testid="end-of-service-modal" className="space-y-4 text-xs">
        {loading && !data && <p className="text-tp-muted">Loading shift status…</p>}
        {err && <p className="rounded-lg border border-red-200 bg-red-50 p-2 text-red-800">{err}</p>}
        {msg && <p className="rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-emerald-900">{msg}</p>}
        {data && (
          <>
            <div className="rounded-lg border border-tp-border bg-tp-subtle/50 p-3">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-tp-ink">
                  {data.service_date} · {data.shift_name}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                    data.ready_to_close
                      ? "bg-emerald-100 text-emerald-900"
                      : "bg-amber-100 text-amber-900"
                  }`}
                >
                  {data.ready_to_close ? "All clear" : "Open items remain"}
                </span>
              </div>
              <p className="mt-1 text-[11px] text-tp-muted">
                Recording closeout logs an audited snapshot and never auto-cancels reservations or marks guests as no-shows.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[
                ["Waiting parties", data.counts.waiting_parties],
                ["Open reservations", data.counts.unresolved_reservations],
                ["Late arrivals", data.counts.late_arrivals],
                ["Active offers", data.counts.active_offers],
                ["Occupied tables", data.counts.occupied_tables],
                ["Cleaning tables", data.counts.cleaning_tables],
                ["External conflicts", data.counts.external_conflicts],
              ].map(([lbl, cnt]) => (
                <div key={String(lbl)} className="rounded-lg border border-tp-border bg-white p-2.5">
                  <p className="text-[10px] text-tp-muted">{lbl}</p>
                  <p className="text-base font-bold text-tp-ink tabular-nums">{cnt}</p>
                </div>
              ))}
            </div>

            {data.items.waiting_parties.length > 0 && (
              <div className="space-y-1">
                <p className="font-semibold text-tp-ink">Unclosed waiting parties</p>
                <ul className="divide-y divide-tp-border rounded-lg border border-tp-border bg-white">
                  {data.items.waiting_parties.map((w) => (
                    <li key={w.id} className="flex items-center justify-between px-3 py-1.5">
                      <span>
                        {w.guest_display_name} ({w.party_size}p · {w.reference_code})
                      </span>
                      <span className="text-[10px] font-semibold text-amber-800">{w.state}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {data.items.unresolved_reservations.length > 0 && (
              <div className="space-y-1">
                <p className="font-semibold text-tp-ink">Unresolved reservations</p>
                <ul className="max-h-40 divide-y divide-tp-border overflow-y-auto rounded-lg border border-tp-border bg-white">
                  {data.items.unresolved_reservations.map((r) => (
                    <li key={r.id} className="flex items-center justify-between px-3 py-1.5">
                      <span>
                        {r.guest_display_name} ({r.party_size}p · {r.scheduled_label})
                      </span>
                      <span className={`text-[10px] font-semibold ${r.is_late ? "text-red-700" : "text-tp-muted"}`}>
                        {r.is_late ? "LATE · " : ""}
                        {r.status}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {canClose && (
              <div className="space-y-2 border-t border-tp-border pt-3">
                <label className="block font-semibold text-tp-ink" htmlFor="eos-notes">
                  Closeout notes
                </label>
                <textarea
                  id="eos-notes"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  rows={2}
                  placeholder="Handover notes, unresolved guests, or follow-ups…"
                  className="w-full rounded-lg border border-tp-border p-2 text-xs"
                />
                <div className="flex justify-end gap-2">
                  <ActionButton variant="secondary" onClick={onClose}>
                    Close
                  </ActionButton>
                  <ActionButton variant="primary" loading={saving} onClick={() => void handleCloseout()}>
                    Record Shift Closeout
                  </ActionButton>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </BottomSheet>
  );
}
