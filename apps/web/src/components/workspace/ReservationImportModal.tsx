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
        <p className="text-tp-muted">
          Upload or paste CSV rows. Conflicts and unsupported requirements are never silently confirmed
          or dropped — they route to <strong>Needs Review</strong>.
        </p>

        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="csv-upload-input" className="font-semibold text-tp-ink">
              CSV File or Paste
            </label>
            <input
              id="csv-upload-input"
              type="file"
              accept=".csv,text/csv"
              onChange={handleFile}
              className="text-[11px]"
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
            className="w-full rounded-lg border border-tp-border p-2 font-mono text-[11px]"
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

        {err && <p className="rounded-lg border border-red-200 bg-red-50 p-2 text-red-800">{err}</p>}
        {doneMsg && (
          <p
            data-testid="csv-import-result"
            className="rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-emerald-900"
          >
            {doneMsg}
          </p>
        )}

        {preview && (
          <div data-testid="csv-import-preview" className="space-y-2 rounded-lg border border-tp-border bg-tp-subtle/40 p-3">
            <div className="flex flex-wrap gap-3 font-semibold">
              <span className="text-emerald-800">Valid: {preview.counts.valid}</span>
              <span className="text-amber-800">Conflict (Needs Review): {preview.counts.conflict}</span>
              <span className="text-tp-muted">Duplicate: {preview.counts.duplicate}</span>
              <span className="text-red-700">Invalid: {preview.counts.invalid}</span>
            </div>
            <div className="max-h-48 overflow-y-auto rounded border border-tp-border bg-white">
              <table className="w-full text-left text-[11px]">
                <thead className="border-b border-tp-border bg-tp-subtle">
                  <tr>
                    <th className="px-2 py-1">#</th>
                    <th className="px-2 py-1">Guest</th>
                    <th className="px-2 py-1">Outcome</th>
                    <th className="px-2 py-1">Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-tp-border">
                  {preview.rows.map((r) => (
                    <tr key={r.row_number}>
                      <td className="px-2 py-1">{r.row_number}</td>
                      <td className="px-2 py-1">{r.guest_display_name || "—"}</td>
                      <td className="px-2 py-1 font-semibold">
                        {r.outcome === "PREVIEW_VALID"
                          ? "Valid"
                          : r.outcome === "PREVIEW_CONFLICT"
                          ? "Needs Review"
                          : r.outcome}
                      </td>
                      <td className="px-2 py-1 text-tp-muted">{r.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {history.length > 0 && (
          <div className="space-y-1 border-t border-tp-border pt-3">
            <p className="font-semibold text-tp-ink">Recent Imports</p>
            <ul className="divide-y divide-tp-border rounded-lg border border-tp-border bg-white text-[11px]">
              {history.slice(0, 5).map((h) => (
                <li key={h.id} className="flex items-center justify-between px-2.5 py-1.5">
                  <span className="truncate font-medium">
                    {h.source_filename || "CSV import"} · {h.status}
                  </span>
                  <span className="shrink-0 text-tp-muted">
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
