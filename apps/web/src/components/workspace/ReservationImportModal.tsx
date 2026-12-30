"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ActionButton } from "@/components/ui/ActionButton";

interface PreviewRow {
  row_number: number;
  external_ref: string | null;
  source: string | null;
  guest_display_name: string | null;
  party_size?: number;
  outcome: "PREVIEW_VALID" | "PREVIEW_CONFLICT" | "DUPLICATE" | "INVALID";
  reason: string;
  suggested_tables?: string[];
}

interface PreviewResponse {
  preview_hash: string;
  timezone: string;
  total_rows: number;
  counts: { valid: number; conflict: number; duplicate: number; invalid: number };
  rows: PreviewRow[];
}

interface ImportHistoryItem {
  id: string;
  source_filename: string | null;
  status: string;
  total_rows: number;
  confirmed_count: number;
  needs_review_count: number;
  duplicate_count: number;
  invalid_count: number;
  created_by: string;
  created_at: string;
}

const SAMPLE_HEADER =
  "external_ref,source,guest_display_name,contact_value,date,time,party_size,status,section_preference,required_features,service_notes,table_label";

export function ReservationImportModal({
  open,
  onClose,
  outletId,
  onImported,
}: {
  open: boolean;
  onClose: () => void;
  outletId: string;
  onImported: () => void;
}) {
  const [csvText, setCsvText] = useState("");
  const [filename, setFilename] = useState("manual-import.csv");
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [history, setHistory] = useState<ImportHistoryItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [doneMsg, setDoneMsg] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    try {
      const res = await apiFetch<{ imports: ImportHistoryItem[] }>(
        `/outlets/${outletId}/reservations/imports`
      );
      setHistory(res.data.imports || []);
    } catch {
      // ignore
    }
  }, [outletId]);

  useEffect(() => {
    if (open) {
      setErr(null);
      setDoneMsg(null);
      void loadHistory();
    }
  }, [open, loadHistory]);

  const handleFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setFilename(f.name);
    const reader = new FileReader();
    reader.onload = () => {
      setCsvText(String(reader.result || ""));
      setPreview(null);
      setDoneMsg(null);
    };
    reader.readAsText(f);
  };

  const runPreview = async () => {
    if (!csvText.trim()) return;
    setBusy(true);
    setErr(null);
    setDoneMsg(null);
    try {
      const res = await apiFetch<PreviewResponse>(
        `/outlets/${outletId}/reservations/imports/preview`,
        {
          method: "POST",
          body: JSON.stringify({ csv_text: csvText, source_filename: filename }),
        }
      );
      setPreview(res.data);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Preview failed.");
    } finally {
      setBusy(false);
    }
  };

  const runCommit = async () => {
    if (!csvText.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await apiFetch<{
        status: string;
        counts: { confirmed: number; needs_review: number; duplicate: number; invalid: number };
      }>(`/outlets/${outletId}/reservations/imports/commit`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("csv-imp"),
        body: JSON.stringify({ csv_text: csvText, source_filename: filename }),
      });
      const c = res.data.counts;
      setDoneMsg(
        `Import ${res.data.status}: ${c.confirmed} confirmed, ${c.needs_review} routed to Needs Review, ${c.duplicate} duplicates skipped, ${c.invalid} invalid.`
      );
      setPreview(null);
      await loadHistory();
      onImported();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Import commit failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <BottomSheet open={open} onClose={onClose} title="Import Existing Reservations (CSV)">
      <div data-testid="reservation-import-modal" className="space-y-4 text-xs">
        <p className="text-slate-400">
          Upload or paste CSV rows. Conflicts and unsupported requirements are never silently confirmed
          or dropped — they route to <strong className="text-slate-100">Needs Review</strong>.
        </p>

        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="csv-upload-input" className="font-semibold text-slate-100">
              CSV File or Paste
            </label>
            <input
              id="csv-upload-input"
              type="file"
              accept=".csv,text/csv"
              onChange={handleFile}
              className="text-[11px] text-slate-300"
            />
          </div>
          <textarea
            data-testid="csv-import-textarea"
            value={csvText}
            onChange={(e) => {
              setCsvText(e.target.value);
              setPreview(null);
            }}
            rows={5}
            placeholder={`${SAMPLE_HEADER}\nEXT-1,PHONE,Priya Nair,+919845011122,2027-01-09,20:00,4,CONFIRMED,,step_free,Window if possible,`}
            className="w-full rounded-lg border border-white/15 bg-[#090c10] p-2 font-mono text-[11px] text-slate-100 placeholder:text-slate-500"
          />
          <div className="flex flex-wrap justify-end gap-2">
            <ActionButton variant="secondary" disabled={!csvText.trim()} loading={busy} onClick={() => void runPreview()}>
              Preview Import
            </ActionButton>
            {preview && (
              <ActionButton variant="primary" loading={busy} onClick={() => void runCommit()}>
                Confirm &amp; Import
              </ActionButton>
            )}
          </div>
        </div>

        {err && <p className="rounded-lg border border-rose-400/35 bg-rose-500/12 p-2 text-rose-200">{err}</p>}
        {doneMsg && (
          <p
            data-testid="csv-import-result"
            className="rounded-lg border border-emerald-400/35 bg-emerald-500/12 p-2 text-emerald-200"
          >
            {doneMsg}
          </p>
        )}

        {preview && (
          <div data-testid="csv-import-preview" className="space-y-2 rounded-lg border border-white/10 bg-[#141b24] p-3">
            <div className="flex flex-wrap gap-3 font-semibold">
              <span className="text-emerald-300">Valid: {preview.counts.valid}</span>
              <span className="text-amber-300">Conflict (Needs Review): {preview.counts.conflict}</span>
              <span className="text-slate-400">Duplicate: {preview.counts.duplicate}</span>
              <span className="text-rose-300">Invalid: {preview.counts.invalid}</span>
            </div>
            <div className="max-h-48 overflow-y-auto rounded border border-white/10 bg-[#090c10]">
              <table className="w-full text-left text-[11px] text-slate-200">
                <thead className="border-b border-white/10 bg-[#141b24] text-slate-400">
                  <tr>
                    <th className="px-2 py-1">#</th>
                    <th className="px-2 py-1">Guest</th>
                    <th className="px-2 py-1">Outcome</th>
                    <th className="px-2 py-1">Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/10">
                  {preview.rows.map((r) => (
                    <tr key={r.row_number}>
                      <td className="tp-mono-num px-2 py-1">{r.row_number}</td>
                      <td className="px-2 py-1">{r.guest_display_name || "—"}</td>
                      <td className="px-2 py-1 font-semibold">
                        {r.outcome === "PREVIEW_VALID"
                          ? "Valid"
                          : r.outcome === "PREVIEW_CONFLICT"
                          ? "Needs Review"
                          : r.outcome}
                      </td>
                      <td className="px-2 py-1 text-slate-400">{r.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {history.length > 0 && (
          <div className="space-y-1 border-t border-white/10 pt-3">
            <p className="font-semibold text-slate-100">Recent Imports</p>
            <ul className="divide-y divide-white/10 rounded-lg border border-white/10 bg-[#090c10] text-[11px] text-slate-200">
              {history.slice(0, 5).map((h) => (
                <li key={h.id} className="flex items-center justify-between px-2.5 py-1.5">
                  <span className="truncate font-medium">
                    {h.source_filename || "CSV import"} · {h.status}
                  </span>
                  <span className="shrink-0 text-slate-400">
                    {h.confirmed_count} ok / {h.needs_review_count} review / {h.duplicate_count} dup
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </BottomSheet>
  );
}
