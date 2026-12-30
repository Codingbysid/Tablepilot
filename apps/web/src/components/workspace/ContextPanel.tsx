"use client";

import React, { useState } from "react";
import {
  Accessibility,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import type { ApiError } from "@/lib/api";
import {
  deriveTableVisualState,
  formatFeatureLabel,
  formatSourceLabel,
  formatStageLabel,
  type FloorAlert,
  type FloorCombination,
  type FloorTable,
  type PriorityViolationState,
  type Recommendation,
  type SelectedParty,
  type StaffRole,
} from "@/lib/workspaceTypes";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ActionButton } from "@/components/ui/ActionButton";
import { ConfirmationDialog } from "@/components/ui/ConfirmationDialog";

const MEAL_STAGE_ORDER = [
  "NEWLY_SEATED",
  "ORDERING",
  "DINING",
  "DESSERT",
  "PAYMENT",
  "FINISHING",
];

export function ContextPanel({
  selectedTable,
  selectedParty,
  tables,
  combinations = [],
  alerts,
  recommendation,
  role,
  writesDisabled,
  busy,
  lateGraceMinutes = 10,
  priorityBlocked,
  onClearSelection,
  onSelectTable,
  onRunAction,
}: {
  selectedTable: FloorTable | null;
  selectedParty: SelectedParty | null;
  tables: FloorTable[];
  combinations?: FloorCombination[];
  alerts: FloorAlert[];
  recommendation: Recommendation | null;
  role: StaffRole;
  writesDisabled: boolean;
  busy: boolean;
  lateGraceMinutes?: number;
  priorityBlocked?: PriorityViolationState | null;
  onClearSelection: () => void;
  onSelectTable: (tableId: string) => void;
  onRunAction: (
    action: string,
    payload: Record<string, unknown>,
    ifMatch?: number
  ) => Promise<{ ok: boolean; error?: ApiError }>;
}) {
  const [confirmCloseOpen, setConfirmCloseOpen] = useState(false);
  const [closeReason, setCloseReason] = useState("Spill / maintenance");
  const [confirmNoShowOpen, setConfirmNoShowOpen] = useState(false);
  const [moveDestId, setMoveDestId] = useState("");
  const canManageClosures = role === "manager" || role === "owner";

  // 1. Party selected view
  if (selectedParty) {
    if (selectedParty.kind === "booking") {
      const b = selectedParty.item;
      const isLate = b.status === "CONFIRMED" && b.late_minutes >= lateGraceMinutes;
      return (
        <div className="flex h-full flex-col gap-4" data-testid="context-panel-booking">
          <div className="flex items-start justify-between gap-2 border-b border-tp-border pb-3">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wide text-violet-300">
                Reservation
              </p>
              <h2 className="text-base font-bold text-tp-ink">{b.guest_display_name}</h2>
              <p className="text-xs text-tp-muted">
                {b.reference_code} · {formatSourceLabel(b.source)}
              </p>
            </div>
            <button
              type="button"
              onClick={onClearSelection}
              aria-label="Clear selection"
              className="rounded-lg p-1.5 text-tp-muted hover:bg-[#1a2330] hover:text-white"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="rounded-lg bg-tp-subtle p-2.5">
              <p className="text-[11px] text-tp-muted">Party size</p>
              <p className="mt-0.5 font-semibold text-tp-ink">{b.party_size} guests</p>
            </div>
            <div className="rounded-lg bg-tp-subtle p-2.5">
              <p className="text-[11px] text-tp-muted">Scheduled</p>
              <p className="mt-0.5 font-semibold text-tp-ink">{b.local_time_label}</p>
            </div>
          </div>

          {b.assigned_table_labels && b.assigned_table_labels.length > 0 && (
            <div className="rounded-lg border border-violet-400/35 bg-violet-500/12 p-2.5 text-xs text-violet-200">
              Protected table: <strong>{b.assigned_table_labels.join(" + ")}</strong>
            </div>
          )}

          {b.required_features.length > 0 && (
            <div className="space-y-1">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
                Verified requirements
              </p>
              <div className="flex flex-wrap gap-1.5">
                {b.required_features.map((f) => (
                  <span
                    key={f}
                    className="inline-flex items-center gap-1 rounded-full border border-[#a3ff52]/30 bg-[#a3ff52]/10 px-2.5 py-0.5 text-xs font-semibold text-[#a3ff52]"
                  >
                    {f === "step_free" && <Accessibility className="h-3 w-3" aria-hidden="true" />}
                    {formatFeatureLabel(f)}
                  </span>
                ))}
              </div>
            </div>
          )}

          {b.service_notes && (
            <div className="rounded-lg border border-amber-400/35 bg-amber-500/12 p-2.5 text-xs text-amber-100">
              <p className="font-semibold">Guest note</p>
              <p className="mt-0.5">{b.service_notes}</p>
            </div>
          )}

          {recommendation && (
            <div className="rounded-lg border border-tp-border bg-[#141b24]/80 p-3 text-xs">
              <p className="font-semibold text-tp-ink">Table guidance</p>
              <p className="mt-1 text-tp-muted">{recommendation.plain_summary || recommendation.explanation}</p>
            </div>
          )}

          <div className="mt-auto space-y-2 border-t border-tp-border pt-3">
            {b.status === "CONFIRMED" && (
              <ActionButton
                variant="secondary"
                size="touch"
                className="w-full"
                disabled={writesDisabled}
                loading={busy}
                onClick={() => void onRunAction("check_in", { booking_id: b.id }, b.version)}
              >
                Check In ({b.reference_code})
              </ActionButton>
            )}
            {(b.status === "CHECKED_IN" || b.status === "CONFIRMED") && (
              <ActionButton
                variant="primary"
                size="touch"
                className="w-full"
                disabled={writesDisabled}
                loading={busy}
                onClick={() => void onRunAction("seat_booking", { booking_id: b.id }, b.version)}
              >
                Seat ({b.reference_code})
              </ActionButton>
            )}
            {isLate && (
              <ActionButton
                variant="danger"
                size="md"
                className="w-full"
                disabled={writesDisabled}
                onClick={() => setConfirmNoShowOpen(true)}
              >
                Mark no-show
              </ActionButton>
            )}
          </div>

          <ConfirmationDialog
            open={confirmNoShowOpen}
            title="Mark reservation as no-show?"
            description={`This releases the protected table for ${b.guest_display_name} (${b.reference_code}). Late grace period has elapsed (${b.late_minutes} min).`}
            confirmLabel="Confirm no-show"
            tone="danger"
            loading={busy}
            onConfirm={async () => {
              const res = await onRunAction(
                "mark_no_show",
                {
                  booking_id: b.id,
                  reason: "Grace period elapsed",
                },
                b.version
              );
              if (res.ok) setConfirmNoShowOpen(false);
            }}
            onCancel={() => setConfirmNoShowOpen(false)}
          />
        </div>
      );
    }

    // Queue entry selected
    const q = selectedParty.item;
    const isOffered = q.state === "OFFERED";
    const isReview = q.state === "REVIEW";
    const compatibleIds = recommendation?.compatible_table_ids || [];
    const compatibleTables = compatibleIds
      .map(id => tables.find(t => t.id === id))
      .filter((t): t is FloorTable => Boolean(t));
    const suggested = recommendation?.candidate_table_ids ?? [];
    // Do not silently substitute another table or one member of a combination.
    const target = selectedTable
      ? compatibleTables.find(t => t.id === selectedTable.id)
      : suggested.length === 1 ? compatibleTables.find(t => t.id === suggested[0]) : undefined;
    const actionTableId = target?.id;
    const actionTableLabel = target?.label;
    const wait = recommendation?.range_minutes;
    const summary = isOffered ? q.explanation :
      isReview ? q.review_reason : recommendation?.plain_summary || recommendation?.explanation;

    return (
      <div className="flex h-full flex-col gap-4" data-testid="context-panel-queue">
        <div className="flex items-start justify-between gap-2 border-b border-tp-border pb-3">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-300">
              Waitlist Party
            </p>
            <h2 className="text-base font-bold text-tp-ink">{q.guest_display_name}</h2>
            <p className="text-xs text-tp-muted">
              {q.reference_code} · Joined {q.joined_local} ({q.elapsed_wait_minutes ?? 0}m ago)
            </p>
          </div>
          <button
            type="button"
            onClick={onClearSelection}
            aria-label="Clear selection"
            className="rounded-lg p-1.5 text-tp-muted hover:bg-[#1a2330] hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-2 text-xs">
          <div className="rounded-lg bg-tp-subtle p-2.5">
            <p className="text-[11px] text-tp-muted">Party size</p>
            <p className="mt-0.5 font-semibold text-tp-ink">{q.party_size} guests</p>
          </div>
          <div className="rounded-lg bg-tp-subtle p-2.5">
            <p className="text-[11px] text-tp-muted">Current status</p>
            <p className="mt-0.5 font-semibold text-tp-ink">
              {isOffered ? "Offered" : isReview ? "Needs review" :
                q.current_status === "READY_NOW" ? "Ready now" :
                wait ? `${wait[0]}–${wait[1]} min` : "Checking"}
            </p>
            {q.quoted_wait_low_minutes != null && q.quoted_wait_high_minutes != null && (
              <p className="mt-1 text-[11px] text-tp-muted">
                Originally quoted {q.quoted_wait_low_minutes}–{q.quoted_wait_high_minutes} min
              </p>
            )}
            {q.elapsed_wait_minutes != null && (
              <p className="mt-1 text-[11px] text-tp-muted">Waiting for {q.elapsed_wait_minutes} min</p>
            )}
            {(q.recommended_table_labels || []).length > 0 && (
              <p className="mt-1 text-[11px] font-semibold text-tp-ink">
                Recommended table: {q.recommended_table_labels?.join(" + ")}
              </p>
            )}
            {q.priority_explanation && (
              <p className="mt-1 text-[11px] text-tp-muted">{q.priority_explanation}</p>
            )}
          </div>
        </div>

        {summary && (
          <div className="rounded-lg border border-tp-border bg-[#141b24]/80 p-3 text-xs text-tp-ink">
            {summary}
          </div>
        )}

        {(q.required_features || []).length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {(q.required_features || []).map((f) => (
              <span
                key={f}
                className="inline-flex items-center gap-1 rounded-full border border-[#a3ff52]/30 bg-[#a3ff52]/10 px-2.5 py-0.5 text-xs font-semibold text-[#a3ff52]"
              >
                {f === "step_free" && <Accessibility className="h-3 w-3" aria-hidden="true" />}
                {formatFeatureLabel(f)}
              </span>
            ))}
          </div>
        )}

        {q.state === "WAITING" && compatibleTables.length > 0 && (
          <div className="space-y-1.5">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
              Compatible open tables
            </p>
            <div className="flex flex-wrap gap-1.5">
              {compatibleTables.map((match) => {
                return (
                  <button
                    key={match.id}
                    type="button"
                    onClick={() => onSelectTable(match.id)}
                    className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
                      selectedTable?.id === match.id
                        ? "border-[#a3ff52]/70 bg-[#a3ff52] text-[#090c10] font-semibold"
                        : "border-[#a3ff52]/30 bg-[#a3ff52]/10 text-[#a3ff52] hover:bg-[#a3ff52]/20"
                    }`}
                  >
                    {match.label} ({match.seats})
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div className="mt-auto space-y-2 border-t border-tp-border pt-3">
          {priorityBlocked && (
            <div
              role="alert"
              data-testid="priority-blocked-alert"
              className="rounded-lg border border-amber-400/45 bg-amber-500/12 p-3 text-xs text-amber-100"
            >
              <p className="font-semibold">Earlier waiting party has priority</p>
              <ul className="mt-1 list-disc pl-4 space-y-0.5">
                {priorityBlocked.displacedParties.map((p) => (
                  <li key={p.queue_entry_id}>
                    <strong>{p.guest_display_name}</strong> ({p.party_size}p, {p.reference_code})
                  </li>
                ))}
              </ul>
              <p className="mt-1.5">
                Seat the earlier party first or request a manager or captain override.
              </p>
            </div>
          )}
          {isOffered && (
            <ActionButton
              variant="primary"
              size="touch"
              className="w-full"
              disabled={writesDisabled}
              loading={busy}
              onClick={() => void onRunAction("seat_queue", { queue_entry_id: q.id })}
            >
              Seat Offered Party
            </ActionButton>
          )}
          {q.state === "WAITING" && selectedTable && !target && recommendation && (
            <p role="status" className="text-sm text-amber-200">
              {selectedTable.label} is unavailable for this party. Select a compatible table.
            </p>
          )}
          {q.state === "WAITING" && actionTableId && (
            <>
              <ActionButton
                variant="primary"
                size="touch"
                className="w-full"
                disabled={writesDisabled}
                loading={busy}
                onClick={() =>
                  void onRunAction("issue_offer", {
                    queue_entry_id: q.id,
                    table_id: actionTableId,
                  })
                }
              >
                Offer {actionTableLabel}
              </ActionButton>
              <ActionButton
                variant="secondary"
                size="md"
                className="w-full"
                disabled={writesDisabled}
                loading={busy}
                onClick={() =>
                  void onRunAction("seat_queue", {
                    queue_entry_id: q.id,
                    table_id: actionTableId,
                  })
                }
              >
                Seat at {actionTableLabel}
              </ActionButton>
            </>
          )}
          {isReview && (
            <ActionButton
              variant="primary"
              size="touch"
              className="w-full"
              disabled={writesDisabled}
              loading={busy}
              onClick={() => void onRunAction("queue_requeue", { queue_entry_id: q.id })}
            >
              Requeue party
            </ActionButton>
          )}
          {(q.state === "WAITING" || isOffered) && (
            <ActionButton
              variant="secondary"
              size="sm"
              className="w-full text-rose-300 hover:bg-rose-500/20"
              disabled={writesDisabled}
              loading={busy}
              onClick={() => void onRunAction("queue_close_left", { queue_entry_id: q.id })}
            >
              Mark left
            </ActionButton>
          )}
        </div>
      </div>
    );
  }

  // 2. Table selected view
  if (selectedTable) {
    const vstate = deriveTableVisualState(selectedTable);
    const s = selectedTable.session;
    const isStepFree = selectedTable.verified_features.includes("step_free");
    const activeCombo = combinations.find((combo) => {
      if (!combo.member_table_ids.includes(selectedTable.id) || !s?.visit_id) return false;
      const members = tables.filter((table) => combo.member_table_ids.includes(table.id));
      return members.some(
        (table) => table.session?.visit_id === s.visit_id && table.id !== selectedTable.id
      );
    });
    const comboLabel = activeCombo
      ? activeCombo.label ||
        tables
          .filter((table) => activeCombo.member_table_ids.includes(table.id))
          .map((table) => table.label)
          .join("+")
      : null;

    return (
      <div className="flex h-full flex-col gap-4" data-testid="context-panel-table">
        <div className="flex items-start justify-between gap-2 border-b border-tp-border pb-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-tp-ink">{selectedTable.label}</h2>
              <StatusBadge tone={vstate} compact />
            </div>
            <p className="mt-0.5 text-xs text-tp-muted">
              {selectedTable.seats} seats · {selectedTable.section_name}
              {isStepFree ? " · Verified step-free" : ""}
            </p>
            {comboLabel && (
              <p className="mt-1 text-xs font-semibold text-tp-ink" data-testid="combination-seating-label">
                Combined seating · {comboLabel}
                {activeCombo ? ` · ${activeCombo.effective_seats} seats together` : ""}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClearSelection}
            aria-label="Clear selection"
            className="rounded-lg p-1.5 text-tp-muted hover:bg-[#1a2330] hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {selectedTable.next_commitment && (
          <div className="rounded-lg border border-violet-400/35 bg-violet-500/12 p-3 text-xs text-violet-200">
            <div className="flex items-center gap-1.5 font-semibold">
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{selectedTable.upcoming_protect_label || "Protected reservation"}</span>
            </div>
            <p className="mt-1">
              {selectedTable.next_commitment.guest_display_name
                ? `${selectedTable.next_commitment.guest_display_name} · `
                : ""}
              {selectedTable.next_commitment.party_size ?? "—"} guests at{" "}
              {selectedTable.next_commitment.local_start_label}
            </p>
          </div>
        )}

        {selectedTable.closure_reason && (
          <div className="rounded-lg border border-white/15 bg-[#1a2330] p-3 text-xs text-slate-200">
            <p className="font-semibold">Temporarily closed</p>
            <p className="mt-0.5">{selectedTable.closure_reason}</p>
          </div>
        )}

        {s ? (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded-lg bg-tp-subtle p-2.5">
                <p className="text-[11px] text-tp-muted">Current party</p>
                <p className="mt-0.5 inline-flex items-center gap-1 font-semibold text-tp-ink">
                  <Users className="h-3.5 w-3.5" aria-hidden="true" />
                  {s.party_size} guests
                </p>
              </div>
              <div className="rounded-lg bg-tp-subtle p-2.5">
                <p className="text-[11px] text-tp-muted">Elapsed</p>
                <p className="mt-0.5 tabular-nums font-semibold text-tp-ink">
                  {s.elapsed_minutes ?? 0} min
                </p>
              </div>
            </div>

            {s.service_notes && (
              <div
                className={`rounded-lg border p-3 text-xs ${
                  s.notes_acknowledged
                    ? "border-emerald-400/35 bg-emerald-500/12 text-emerald-200"
                    : "border-amber-400/45 bg-amber-500/12 text-amber-100"
                }`}
              >
                <p className="font-semibold">
                  {s.notes_acknowledged ? "Note acknowledged" : "Action required: service note"}
                </p>
                <p className="mt-0.5">{s.service_notes}</p>
                {!s.notes_acknowledged && (
                  <ActionButton
                    variant="warning"
                    size="sm"
                    className="mt-2"
                    disabled={writesDisabled}
                    loading={busy}
                    onClick={() => void onRunAction("acknowledge_notes", { session_id: s.id })}
                  >
                    Acknowledge note
                  </ActionButton>
                )}
              </div>
            )}

            {selectedTable.physical_state === "OCCUPIED" && (
              <div className="space-y-1.5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
                  Meal stage
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {MEAL_STAGE_ORDER.map((stage) => (
                    <button
                      key={stage}
                      type="button"
                      disabled={writesDisabled || s.meal_stage === stage}
                      onClick={() =>
                        void onRunAction(
                          "update_meal_stage",
                          { session_id: s.id, meal_stage: stage },
                          s.version
                        )
                      }
                      className={`min-h-[34px] rounded-lg border px-2.5 text-xs font-medium transition ${
                        s.meal_stage === stage
                          ? "border-[#a3ff52]/70 bg-[#a3ff52] text-[#090c10] font-semibold"
                          : "border-tp-border bg-[#0f141b] text-tp-ink hover:bg-[#1a2330]"
                      } disabled:opacity-60`}
                    >
                      {formatStageLabel(stage)}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {selectedTable.physical_state === "OCCUPIED" && (
              <div className="space-y-1.5 border-t border-tp-border pt-2.5">
                <label htmlFor="move-dest" className="block text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
                  Move party to open table
                </label>
                <div className="flex gap-1.5">
                  <select
                    id="move-dest"
                    value={moveDestId}
                    onChange={(e) => setMoveDestId(e.target.value)}
                    className="min-h-[36px] flex-1 rounded-lg border border-tp-border bg-[#0f141b] px-2 text-xs"
                  >
                    <option value="">Choose destination…</option>
                    {tables
                      .filter(
                        (t) =>
                          t.id !== selectedTable.id &&
                          t.physical_state === "READY" &&
                          t.seats >= s.party_size
                      )
                      .map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.label} ({t.seats} seats · {t.section_name})
                        </option>
                      ))}
                  </select>
                  <ActionButton
                    variant="secondary"
                    size="sm"
                    disabled={writesDisabled || !moveDestId}
                    loading={busy}
                    onClick={async () => {
                      const res = await onRunAction(
                        "move_party",
                        { session_id: s.id, destination_table_id: moveDestId },
                        s.version
                      );
                      if (res.ok) setMoveDestId("");
                    }}
                  >
                    Move
                  </ActionButton>
                </div>
              </div>
            )}

            <div className="space-y-2 border-t border-tp-border pt-3">
              {selectedTable.physical_state !== "CLEANING" ? (
                <ActionButton
                  variant="warning"
                  size="touch"
                  className="w-full"
                  disabled={writesDisabled}
                  loading={busy}
                  onClick={() => void onRunAction("mark_departed", { session_id: s.id })}
                >
                  Guests left ({comboLabel || selectedTable.label})
                </ActionButton>
              ) : (
                <ActionButton
                  variant="primary"
                  size="touch"
                  className="w-full"
                  disabled={writesDisabled}
                  loading={busy}
                  onClick={() => void onRunAction("reset_table", { session_id: s.id })}
                >
                  Table ready ({selectedTable.label})
                </ActionButton>
              )}
            </div>
          </div>
        ) : (
          <div className="rounded-lg border border-tp-border bg-[#141b24]/70 p-3 text-xs text-tp-muted">
            {selectedTable.status_label}
          </div>
        )}

        {canManageClosures && selectedTable.physical_state === "CLOSED" && (
          <div className="mt-auto border-t border-tp-border pt-3">
            <ActionButton
              variant="primary"
              size="md"
              className="w-full"
              disabled={writesDisabled}
              loading={busy}
              onClick={() =>
                void onRunAction("reopen_closure", {
                  table_id: selectedTable.id,
                  reason: "Issue resolved",
                })
              }
            >
              Reopen {selectedTable.label}
            </ActionButton>
          </div>
        )}

        {canManageClosures && selectedTable.physical_state !== "CLOSED" && (
          <div className="mt-auto border-t border-tp-border pt-3">
            <ActionButton
              variant="secondary"
              size="sm"
              className="w-full text-rose-300 hover:bg-rose-500/20"
              disabled={writesDisabled}
              onClick={() => setConfirmCloseOpen(true)}
            >
              Close table temporarily
            </ActionButton>
          </div>
        )}

        <ConfirmationDialog
          open={confirmCloseOpen}
          title={`Temporarily close ${selectedTable.label}?`}
          description="Closing this table blocks new walk-ins and bookings. Existing confirmed reservations are preserved and flagged for reassignment."
          confirmLabel="Close table"
          tone="danger"
          loading={busy}
          onConfirm={async () => {
            const res = await onRunAction("emergency_closure", {
              table_id: selectedTable.id,
              reason: closeReason.trim() || "Maintenance",
            });
            if (res.ok) setConfirmCloseOpen(false);
          }}
          onCancel={() => setConfirmCloseOpen(false)}
        >
          <label className="block text-xs font-medium text-tp-ink">
            Reason
            <input
              type="text"
              value={closeReason}
              onChange={(e) => setCloseReason(e.target.value)}
              className="mt-1 min-h-[40px] w-full rounded-lg border border-tp-border px-3 text-sm"
            />
          </label>
        </ConfirmationDialog>
      </div>
    );
  }

  // 3. Default overview (nothing selected)
  const nearingReset = tables
    .filter(
      (t) =>
        t.physical_state === "CLEANING" ||
        (t.session && ["DESSERT", "PAYMENT", "FINISHING"].includes(t.session.meal_stage))
    )
    .slice(0, 5);

  return (
    <div className="space-y-4" data-testid="context-panel-overview">
      <div>
        <h2 className="text-sm font-bold text-tp-ink">Shift Overview</h2>
        <p className="mt-0.5 text-xs text-tp-muted">
          Select a guest or table to see compatible options and permitted actions.
        </p>
      </div>

      {alerts.length > 0 && (
        <section className="space-y-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
            Needs attention ({alerts.length})
          </p>
          <ul className="space-y-1.5">
            {alerts.slice(0, 4).map((a, idx) => (
              <li
                key={idx}
                className={`rounded-lg border p-2.5 text-xs ${
                  a.severity === "high"
                    ? "border-rose-400/40 bg-rose-500/15 text-rose-100"
                    : "border-amber-400/35 bg-amber-500/15 text-amber-100"
                }`}
              >
                <div className="flex items-start gap-1.5">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <div>
                    <p className="font-semibold">{a.title || a.table_label || "Alert"}</p>
                    <p className={`mt-0.5 ${a.severity === "high" ? "text-rose-200/90" : "text-amber-200/90"}`}>
                      {a.recommended_action || a.message}
                    </p>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {recommendation && recommendation.has_active_target && (
        <section className="rounded-card border border-[#a3ff52]/35 bg-[#141b24] p-3 text-xs">
          <div className="flex items-center gap-1.5 font-semibold text-[#a3ff52]">
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Next seating guidance</span>
          </div>
          <p className="mt-1 font-semibold text-slate-100">
            {recommendation.action === "SEAT_NOW" || recommendation.decision?.status === "READY_NOW"
              ? "Ready to seat now"
              : recommendation.range_minutes
                ? `Wait ${recommendation.range_minutes[0]}–${recommendation.range_minutes[1]} min`
                : "Host checking"}
          </p>
          <p className="mt-1 text-slate-300">{recommendation.plain_summary || recommendation.explanation}</p>
        </section>
      )}

      <section className="space-y-2">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
          Tables nearing reset
        </p>
        {nearingReset.length === 0 ? (
          <div className="flex items-center gap-2 rounded-lg border border-tp-border bg-[#141b24]/70 p-3 text-xs text-tp-muted">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />
            <span>No tables currently cleaning or finishing.</span>
          </div>
        ) : (
          <ul className="space-y-1.5">
            {nearingReset.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => onSelectTable(t.id)}
                  className="flex w-full items-center justify-between rounded-lg border border-tp-border bg-[#0f141b] px-3 py-2 text-left text-xs hover:border-[#a3ff52]/45 hover:bg-tp-subtle/50"
                >
                  <span className="font-semibold text-tp-ink">
                    {t.label}{" "}
                    <span className="font-normal text-tp-muted">· {t.seats} seats</span>
                  </span>
                  <StatusBadge
                    tone={t.physical_state === "CLEANING" ? "CLEANING" : "INFO"}
                    label={
                      t.physical_state === "CLEANING"
                        ? "Cleaning"
                        : formatStageLabel(t.session?.meal_stage || "")
                    }
                    compact
                  />
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
