"use client";

import React, { useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, HelpCircle, MessageSquareWarning, SlidersHorizontal } from "lucide-react";
import { deriveTableVisualState, type FloorTable, type ServiceTask, type StaffRole } from "@/lib/workspaceTypes";
import type { TranslationDict } from "@/lib/i18n";
import { formatIstTime } from "@/lib/api";
import { ConfirmationDialog } from "@/components/ui/ConfirmationDialog";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ActionButton } from "@/components/ui/ActionButton";

const ORDERED_STAGES = [
  "NEWLY_SEATED",
  "MENU_PROVIDED",
  "ORDER_TAKEN",
  "STARTERS_SERVED",
  "MAIN_SERVED",
  "DESSERT_SERVED",
  "BILL_REQUESTED",
  "PAYMENT_COMPLETED",
] as const;

const NEXT_STAGE_MAP: Record<string, string | null> = {
  NEWLY_SEATED: "MENU_PROVIDED",
  MENU_PROVIDED: "ORDER_TAKEN",
  ORDERING: "ORDER_TAKEN",
  ORDER_TAKEN: "STARTERS_SERVED",
  STARTERS_SERVED: "MAIN_SERVED",
  DINING: "DESSERT_SERVED",
  MAIN_SERVED: "DESSERT_SERVED",
  DESSERT: "BILL_REQUESTED",
  DESSERT_SERVED: "BILL_REQUESTED",
  BILL_REQUESTED: "PAYMENT_COMPLETED",
  PAYMENT: "PAYMENT_COMPLETED",
  PAYMENT_COMPLETED: null,
  FINISHING: null,
  CLEANING: null,
};

function minutesSince(iso?: string | null, refIso?: string | null): number | null {
  if (!iso || !refIso) return null;
  const diff = Math.floor((new Date(refIso).getTime() - new Date(iso).getTime()) / 60000);
  return Math.max(0, diff);
}

export function ServerTableCard({
  table,
  tasks,
  nowUtcIso,
  role,
  t,
  darkMode,
  busy,
  offline,
  onAction,
  onQuickTask,
}: {
  table: FloorTable;
  tasks: ServiceTask[];
  nowUtcIso: string | null;
  role: StaffRole;
  t: TranslationDict;
  darkMode: boolean;
  busy: boolean;
  offline: boolean;
  onAction: (action: string, payload: Record<string, unknown>, ifMatch?: number) => Promise<void>;
  onQuickTask: (table: FloorTable, taskType: string) => Promise<void>;
}) {
  const [stageSheetOpen, setStageSheetOpen] = useState(false);
  const [helpSheetOpen, setHelpSheetOpen] = useState(false);
  const [correctionReason, setCorrectionReason] = useState("");
  const [confirmDepart, setConfirmDepart] = useState(false);
  const [confirmReady, setConfirmReady] = useState(false);

  const vstate = deriveTableVisualState(table);
  const s = table.session;
  const isCleaner = role === "cleaner";
  const nextStage = s && table.physical_state === "OCCUPIED" ? NEXT_STAGE_MAP[s.meal_stage] : null;
  const updatedMin = minutesSince(s?.stage_updated_at || s?.seated_at, nowUtcIso);
  const pendingTasks = tasks.filter(
    (tk) => tk.table_id === table.id && ["OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "ESCALATED"].includes(tk.status)
  );

  const cardCls = darkMode
    ? "border-slate-700 bg-[#141b24] text-slate-100"
    : "border-tp-border bg-[#0f141b] text-tp-ink";
  const mutedCls = darkMode ? "text-slate-400" : "text-tp-muted";

  const stateBadgeCls =
    vstate === "OVERRUNNING"
      ? darkMode
        ? "bg-red-950 text-red-200 border-red-800"
        : "bg-rose-500/12 text-rose-300 border-rose-400/35"
      : vstate === "CLEANING"
        ? darkMode
          ? "bg-amber-950 text-amber-200 border-amber-800"
          : "bg-amber-500/12 text-amber-200 border-amber-400/35"
        : vstate === "OCCUPIED"
          ? darkMode
            ? "bg-blue-950 text-blue-200 border-blue-800"
            : "bg-sky-500/12 text-sky-300 border-sky-400/35"
          : vstate === "RESERVED"
            ? darkMode
              ? "bg-violet-950 text-violet-200 border-violet-800"
              : "bg-violet-500/12 text-violet-300 border-violet-400/35"
            : darkMode
              ? "bg-emerald-950 text-emerald-200 border-emerald-800"
              : "bg-emerald-500/12 text-emerald-300 border-emerald-400/35";

  return (
    <article
      data-testid={`server-card-${table.label}`}
      className={`flex flex-col gap-3 rounded-2xl border p-4 shadow-subtle ${cardCls}`}
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-baseline gap-2">
            <h2 className="text-2xl font-extrabold tracking-tight">{table.label}</h2>
            <span className={`text-sm font-medium ${mutedCls}`}>
              {s ? `· ${s.party_size} guests` : `· ${table.seats} seats`}
            </span>
          </div>
          <p className={`text-xs ${mutedCls}`}>
            {table.section_name}
            {table.verified_features.includes("step_free") ? " · Step-free (mandatory)" : ""}
          </p>
        </div>
        <div className="flex flex-col items-end gap-1">
          <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${stateBadgeCls}`}>
            {vstate}
          </span>
          {pendingTasks.length > 0 && (
            <span className="rounded-full bg-amber-600 px-2 py-0.5 text-[10px] font-bold text-white">
              {pendingTasks.length} task{pendingTasks.length > 1 ? "s" : ""}
            </span>
          )}
        </div>
      </div>

      {/* Upcoming reservation risk */}
      {table.next_commitment && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs font-medium ${
            darkMode
              ? "border-violet-800 bg-violet-950/60 text-violet-200"
              : "border-violet-400/35 bg-violet-500/12 text-violet-200"
          }`}
        >
          <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Next reservation {table.next_commitment.local_start_label}</span>
        </div>
      )}

      {s ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span>
              Seated <strong className="tabular-nums">{formatIstTime(s.seated_at)}</strong> ({s.elapsed_minutes ?? 0}m ago)
            </span>
            {updatedMin !== null && (
              <span className={mutedCls}>Updated {updatedMin}m ago</span>
            )}
          </div>

          <div
            className={`rounded-xl px-3 py-2 text-sm font-semibold ${
              darkMode ? "bg-slate-800 text-white" : "bg-tp-subtle text-tp-ink"
            }`}
          >
            {t.stages[s.meal_stage] || s.meal_stage.replaceAll("_", " ")}
          </div>

          {/* Service notes & allergy review disclaimer */}
          {s.service_notes && (
            <div
              className={`rounded-xl border p-3 text-xs ${
                s.notes_acknowledged
                  ? darkMode
                    ? "border-emerald-800 bg-emerald-950/50 text-emerald-200"
                    : "border-emerald-400/35 bg-emerald-500/12 text-emerald-200"
                  : darkMode
                    ? "border-amber-700 bg-amber-950/60 text-amber-100"
                    : "border-amber-400/45 bg-amber-500/12 text-amber-100"
              }`}
            >
              <div className="flex items-center gap-1.5 font-semibold">
                {s.notes_acknowledged ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                ) : (
                  <MessageSquareWarning className="h-4 w-4 shrink-0" aria-hidden="true" />
                )}
                <span>{s.notes_acknowledged ? "Reviewed note" : "Action required · note"}</span>
              </div>
              <p className="mt-1 text-sm font-medium">{s.service_notes}</p>
              <p className="mt-1 text-[10px] opacity-80">{t.noteReviewedOnly}</p>
              {!s.notes_acknowledged && !isCleaner && (
                <button
                  type="button"
                  disabled={busy || offline}
                  onClick={() => void onAction("acknowledge_notes", { session_id: s.id })}
                  className="mt-2 inline-flex min-h-[48px] w-full items-center justify-center rounded-xl bg-amber-600 px-4 text-sm font-bold text-white hover:bg-amber-700 disabled:opacity-50"
                >
                  {t.acknowledgeNote}
                </button>
              )}
            </div>
          )}

          {/* Primary >= 48px touch action */}
          {table.physical_state === "CLEANING" ? (
            <button
              type="button"
              disabled={busy || offline}
              onClick={() => setConfirmReady(true)}
              data-testid={`server-ready-${table.label}`}
              className="inline-flex min-h-[52px] w-full items-center justify-center rounded-xl bg-emerald-700 px-4 text-base font-bold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              {t.tableReady}
            </button>
          ) : !isCleaner ? (
            <div className="space-y-2">
              {nextStage ? (
                <button
                  type="button"
                  disabled={busy || offline}
                  data-testid={`server-next-stage-${table.label}`}
                  onClick={() =>
                    void onAction(
                      "update_meal_stage",
                      { session_id: s.id, meal_stage: nextStage },
                      s.version
                    )
                  }
                  className="inline-flex min-h-[52px] w-full items-center justify-center rounded-xl bg-[#a3ff52] px-4 text-base font-bold text-[#090c10] font-semibold hover:bg-[#b6ff75] disabled:opacity-50"
                >
                  {t.stages[nextStage] || nextStage}
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy || offline}
                  data-testid={`server-depart-${table.label}`}
                  onClick={() => setConfirmDepart(true)}
                  className="inline-flex min-h-[52px] w-full items-center justify-center rounded-xl bg-amber-600 px-4 text-base font-bold text-white hover:bg-amber-700 disabled:opacity-50"
                >
                  {t.guestsLeft}
                </button>
              )}

              {/* Secondary large touch actions */}
              <div className="grid grid-cols-3 gap-2">
                <button
                  type="button"
                  disabled={busy || offline}
                  onClick={() => setStageSheetOpen(true)}
                  className={`inline-flex min-h-[44px] items-center justify-center gap-1 rounded-xl border px-2 text-xs font-semibold ${
                    darkMode
                      ? "border-slate-700 bg-slate-800 text-slate-100"
                      : "border-tp-border bg-[#0f141b] text-tp-ink hover:bg-[#1a2330]"
                  } disabled:opacity-50`}
                >
                  <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Stage</span>
                </button>
                <button
                  type="button"
                  disabled={busy || offline}
                  onClick={() => setHelpSheetOpen(true)}
                  className={`inline-flex min-h-[44px] items-center justify-center gap-1 rounded-xl border px-2 text-xs font-semibold ${
                    darkMode
                      ? "border-slate-700 bg-slate-800 text-slate-100"
                      : "border-tp-border bg-[#0f141b] text-tp-ink hover:bg-[#1a2330]"
                  } disabled:opacity-50`}
                >
                  <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Help</span>
                </button>
                <button
                  type="button"
                  disabled={busy || offline}
                  onClick={() => setConfirmDepart(true)}
                  className={`inline-flex min-h-[44px] items-center justify-center gap-1 rounded-xl border px-2 text-xs font-semibold ${
                    darkMode
                      ? "border-amber-800 bg-amber-950/60 text-amber-200"
                      : "border-amber-400/45 bg-amber-500/12 text-amber-200"
                  } disabled:opacity-50`}
                >
                  <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Left</span>
                </button>
              </div>
            </div>
          ) : null}
        </>
      ) : (
        <p className={`text-xs ${mutedCls}`}>{table.status_label}</p>
      )}

      {/* Stage skip / audited correction sheet */}
      <BottomSheet
        open={stageSheetOpen}
        title={`${table.label} — ${t.updateStage}`}
        onClose={() => setStageSheetOpen(false)}
      >
        {s && (
          <div className="space-y-3">
            <p className="text-xs text-tp-muted">
              Legitimate stage skipping is allowed. Payment never releases a table automatically.
            </p>
            <label className="block text-xs font-semibold text-tp-ink">
              Correction reason (optional)
              <input
                type="text"
                value={correctionReason}
                onChange={(e) => setCorrectionReason(e.target.value)}
                placeholder="e.g. Tapped wrong stage by mistake"
                className="mt-1 min-h-[42px] w-full rounded-lg border border-tp-border px-3 text-sm"
              />
            </label>
            <div className="grid grid-cols-1 gap-2">
              {ORDERED_STAGES.map((st) => (
                <button
                  key={st}
                  type="button"
                  disabled={busy || offline}
                  onClick={async () => {
                    await onAction(
                      "update_meal_stage",
                      {
                        session_id: s.id,
                        meal_stage: st,
                        correction_reason: correctionReason.trim() || undefined,
                      },
                      s.version
                    );
                    setCorrectionReason("");
                    setStageSheetOpen(false);
                  }}
                  className={`min-h-[48px] rounded-xl border px-4 text-left text-sm font-semibold ${
                    s.meal_stage === st
                      ? "border-[#a3ff52]/70 bg-[#a3ff52] text-[#090c10] font-semibold"
                      : "border-tp-border bg-[#0f141b] text-tp-ink hover:bg-[#1a2330]"
                  }`}
                >
                  {t.stages[st] || st}
                </button>
              ))}
            </div>
          </div>
        )}
      </BottomSheet>

      {/* Quick assistance task sheet */}
      <BottomSheet
        open={helpSheetOpen}
        title={`${table.label} — ${t.requestAssistance}`}
        onClose={() => setHelpSheetOpen(false)}
      >
        <div className="grid grid-cols-1 gap-2">
          {(
            [
              "WATER_REQUESTED",
              "HIGH_CHAIR_REQUIRED",
              "SERVICE_ASSISTANCE",
              "BIRTHDAY_ARRANGEMENT",
              "ACCESSIBILITY_ASSISTANCE",
              "BILL_REQUESTED",
              "MANAGER_ASSISTANCE",
            ] as const
          ).map((tt) => (
            <ActionButton
              key={tt}
              variant="secondary"
              size="touch"
              className="w-full justify-start"
              disabled={busy || offline}
              onClick={async () => {
                await onQuickTask(table, tt);
                setHelpSheetOpen(false);
              }}
            >
              {t.taskTypes[tt] || tt}
            </ActionButton>
          ))}
        </div>
      </BottomSheet>

      <ConfirmationDialog
        open={confirmDepart}
        title={`Guests departed from ${table.label}?`}
        description="This moves the table into CLEANING and creates one cleaning task. It will not become available until cleaning is confirmed ready."
        confirmLabel={t.guestsLeft}
        tone="primary"
        loading={busy}
        onConfirm={async () => {
          if (!s) return;
          await onAction("mark_departed", { session_id: s.id });
          setConfirmDepart(false);
        }}
        onCancel={() => setConfirmDepart(false)}
      />

      <ConfirmationDialog
        open={confirmReady}
        title={`Mark ${table.label} clean and ready?`}
        description="Confirm the table has been physically cleaned and reset for the next party."
        confirmLabel={t.tableReady}
        tone="primary"
        loading={busy}
        onConfirm={async () => {
          if (!s) return;
          await onAction("reset_table", { session_id: s.id });
          setConfirmReady(false);
        }}
        onCancel={() => setConfirmReady(false)}
      />
    </article>
  );
}
