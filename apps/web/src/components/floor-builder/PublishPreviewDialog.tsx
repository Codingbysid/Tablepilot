"use client";

import React from "react";
import { AlertTriangle, CheckCircle2, History, RotateCcw, X, XCircle } from "lucide-react";
import type { FloorVersionItem, PublishPreviewData } from "@/components/floor-builder/builderTypes";
import { ActionButton } from "@/components/ui/ActionButton";

export function PublishPreviewDialog({
  open,
  preview,
  dirty,
  busy,
  onClose,
  onConfirmPublish,
}: {
  open: boolean;
  preview: PublishPreviewData | null;
  dirty: boolean;
  busy: boolean;
  onClose: () => void;
  onConfirmPublish: () => void;
}) {
  if (!open || !preview) return null;

  const canPublish = preview.can_publish && !dirty && !busy;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Publish floor layout preview"
      data-testid="publish-preview-dialog"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
    >
      <div className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-panel border border-tp-border bg-[#0f141b] shadow-panel">
        <div className="flex items-center justify-between border-b border-tp-border px-5 py-3.5">
          <div>
            <h2 className="text-base font-bold text-tp-ink">
              Publish Preview — Version {preview.version_number}
            </h2>
            <p className="text-xs text-tp-muted">
              Replacing live version {preview.published_version_number} · Draft rev {preview.draft_revision}
            </p>
          </div>
          <button
            type="button"
            aria-label="Close publish preview"
            onClick={onClose}
            className="rounded-lg p-1.5 text-tp-muted hover:bg-tp-surface2 hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-xs">
          {/* Capacity summary */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-tp-border bg-tp-bg p-2.5">
              <div className="text-[10px] font-medium uppercase text-tp-muted">Seats Before</div>
              <div className="mt-0.5 text-lg font-bold text-tp-ink">{preview.total_seats_before}</div>
            </div>
            <div className="rounded-lg border border-tp-border bg-tp-bg p-2.5">
              <div className="text-[10px] font-medium uppercase text-tp-muted">Seats After</div>
              <div className="mt-0.5 text-lg font-bold text-[#a3ff52]">{preview.total_seats_after}</div>
            </div>
            <div className="rounded-lg border border-tp-border bg-tp-bg p-2.5">
              <div className="text-[10px] font-medium uppercase text-tp-muted">Added</div>
              <div className="mt-0.5 text-lg font-bold text-emerald-300">+{preview.tables_added.length}</div>
            </div>
            <div className="rounded-lg border border-tp-border bg-tp-bg p-2.5">
              <div className="text-[10px] font-medium uppercase text-tp-muted">Removed</div>
              <div className="mt-0.5 text-lg font-bold text-rose-300">-{preview.tables_removed.length}</div>
            </div>
          </div>

          {dirty && (
            <div className="flex items-start gap-2 rounded-lg border border-amber-400/35 bg-amber-500/12 p-3 text-amber-200">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>Save your latest unsaved changes before publishing this layout.</span>
            </div>
          )}

          {preview.blocking_errors.length > 0 && (
            <div className="space-y-1.5 rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-rose-200">
              <div className="flex items-center gap-1.5 font-semibold">
                <XCircle className="h-4 w-4" aria-hidden="true" />
                Blocking Issues ({preview.blocking_errors.length})
              </div>
              <ul className="list-disc pl-5">
                {preview.blocking_errors.map((err, i) => (
                  <li key={i}>{err}</li>
                ))}
              </ul>
            </div>
          )}

          {preview.blocking_errors.length === 0 && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-400/35 bg-emerald-500/12 p-3 font-medium text-emerald-200">
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              All protected reservations and active dining sessions remain valid.
            </div>
          )}

          {preview.warnings.length > 0 && (
            <div className="space-y-1 rounded-lg border border-amber-400/35 bg-amber-500/12 p-3 text-amber-200">
              <div className="font-semibold">Warnings</div>
              <ul className="list-disc pl-5">
                {preview.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {preview.tables_added.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold text-tp-ink">Tables Added</h3>
              <div className="flex flex-wrap gap-1.5">
                {preview.tables_added.map((t) => (
                  <span key={t.label} className="rounded bg-emerald-500/12 px-2 py-0.5 font-medium text-emerald-300">
                    {t.label} ({t.seats}p · {t.section_code})
                  </span>
                ))}
              </div>
            </div>
          )}

          {preview.tables_removed.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold text-tp-ink">Tables Removed</h3>
              <div className="flex flex-wrap gap-1.5">
                {preview.tables_removed.map((t) => (
                  <span key={t.label} className="rounded bg-rose-500/12 px-2 py-0.5 font-medium text-rose-300">
                    {t.label} ({t.seats}p · {t.section_code})
                  </span>
                ))}
              </div>
            </div>
          )}

          {preview.capacity_changes.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold text-tp-ink">Capacity Changes</h3>
              <div className="space-y-1">
                {preview.capacity_changes.map((c) => (
                  <div key={c.label} className="text-tp-muted">
                    <span className="font-semibold text-tp-ink">{c.label}:</span> {c.from_seats} → {c.to_seats} seats
                  </div>
                ))}
              </div>
            </div>
          )}

          {preview.affected_bookings.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold text-tp-ink">
                Protected Future Bookings Verified ({preview.affected_bookings.length})
              </h3>
              <div className="max-h-32 divide-y divide-tp-border overflow-y-auto rounded-lg border border-tp-border">
                {preview.affected_bookings.map((b, i) => (
                  <div key={`${b.reference_code}-${i}`} className="flex items-center justify-between px-3 py-1.5">
                    <span>
                      <span className="font-semibold text-tp-ink">{b.reference_code}</span> · {b.guest_display_name} ({b.party_size}p)
                    </span>
                    <span className="rounded bg-violet-500/12 px-1.5 py-0.5 font-medium text-violet-300">
                      {b.table_label}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-tp-border bg-tp-bg px-5 py-3">
          <ActionButton variant="secondary" onClick={onClose}>
            Cancel
          </ActionButton>
          <ActionButton
            variant="primary"
            disabled={!canPublish}
            onClick={onConfirmPublish}
            data-testid="confirm-publish-btn"
          >
            {busy ? "Publishing…" : "Confirm & Publish"}
          </ActionButton>
        </div>
      </div>
    </div>
  );
}

export function VersionHistoryDialog({
  open,
  versions,
  busy,
  onClose,
  onRestore,
}: {
  open: boolean;
  versions: FloorVersionItem[];
  busy: boolean;
  onClose: () => void;
  onRestore: (versionId: string) => void;
}) {
  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Floor version history"
      data-testid="version-history-dialog"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
    >
      <div className="flex max-h-[82vh] w-full max-w-xl flex-col overflow-hidden rounded-panel border border-tp-border bg-[#0f141b] shadow-panel">
        <div className="flex items-center justify-between border-b border-tp-border px-5 py-3.5">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-tp-muted" aria-hidden="true" />
            <h2 className="text-base font-bold text-tp-ink">Version History</h2>
          </div>
          <button
            type="button"
            aria-label="Close version history"
            onClick={onClose}
            className="rounded-lg p-1.5 text-tp-muted hover:bg-tp-surface2 hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <div className="flex-1 divide-y divide-tp-border overflow-y-auto px-5 py-2">
          {versions.length === 0 && (
            <p className="py-6 text-center text-xs text-tp-muted">No saved floor versions yet.</p>
          )}
          {versions.map((v) => (
            <div key={v.id} className="flex items-center justify-between gap-3 py-3 text-xs">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-bold text-tp-ink">Version {v.version_number}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      v.status === "PUBLISHED"
                        ? "bg-emerald-500/12 text-emerald-300"
                        : v.status === "DRAFT"
                          ? "bg-amber-500/12 text-amber-300"
                          : "bg-[#1a2330] text-slate-300"
                    }`}
                  >
                    {v.status}
                  </span>
                </div>
                <div className="mt-0.5 text-tp-muted">
                  {v.tables_count} tables · {v.seats_count} seats · rev {v.draft_revision}
                  {v.notes ? ` · ${v.notes}` : ""}
                </div>
              </div>
              {v.status !== "DRAFT" && (
                <ActionButton
                  size="sm"
                  variant="secondary"
                  disabled={busy}
                  icon={<RotateCcw className="h-3 w-3" aria-hidden="true" />}
                  onClick={() => onRestore(v.id)}
                >
                  Restore
                </ActionButton>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
