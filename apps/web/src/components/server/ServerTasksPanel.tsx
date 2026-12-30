"use client";

import React, { useState } from "react";
import { AlertTriangle, CheckCircle2, Plus } from "lucide-react";
import type { FloorTable, ServiceTask } from "@/lib/workspaceTypes";
import type { TranslationDict } from "@/lib/i18n";
import { ActionButton } from "@/components/ui/ActionButton";
import { BottomSheet } from "@/components/ui/BottomSheet";

const TASK_TYPES = [
  "WATER_REQUESTED",
  "HIGH_CHAIR_REQUIRED",
  "SERVICE_ASSISTANCE",
  "BIRTHDAY_ARRANGEMENT",
  "ACCESSIBILITY_ASSISTANCE",
  "BILL_REQUESTED",
  "TABLE_CLEANING",
  "MANAGER_ASSISTANCE",
] as const;

export function ServerTasksPanel({
  tasks,
  tables,
  defaultSection,
  t,
  darkMode,
  busy,
  offline,
  onTaskAction,
  onCreateTask,
}: {
  tasks: ServiceTask[];
  tables: FloorTable[];
  defaultSection: string;
  t: TranslationDict;
  darkMode: boolean;
  busy: boolean;
  offline: boolean;
  onTaskAction: (taskId: string, action: string, version: number, reason?: string) => Promise<void>;
  onCreateTask: (payload: {
    section_code: string;
    task_type: string;
    title: string;
    table_id?: string;
    priority: string;
    notes?: string;
  }) => Promise<void>;
}) {
  const [newOpen, setNewOpen] = useState(false);
  const [taskType, setTaskType] = useState<string>("WATER_REQUESTED");
  const [tableId, setTableId] = useState<string>("");
  const [priority, setPriority] = useState<string>("NORMAL");
  const [notes, setNotes] = useState<string>("");

  const cardCls = darkMode
    ? "border-slate-700 bg-[#141b24] text-slate-100"
    : "border-tp-border bg-[#0f141b] text-tp-ink";
  const mutedCls = darkMode ? "text-slate-400" : "text-tp-muted";

  const submitNew = async (e: React.FormEvent) => {
    e.preventDefault();
    const tbl = tables.find((x) => x.id === tableId);
    await onCreateTask({
      section_code: tbl?.section_code || defaultSection || "MAIN",
      task_type: taskType,
      title: `${t.taskTypes[taskType] || taskType}${tbl ? ` · ${tbl.label}` : ""}`,
      table_id: tableId || undefined,
      priority,
      notes: notes.trim() || undefined,
    });
    setNotes("");
    setNewOpen(false);
  };

  return (
    <div className="space-y-3" data-testid="server-tasks-panel">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-bold">{t.tasks} ({tasks.length})</h2>
        <ActionButton
          variant="primary"
          size="md"
          disabled={offline || busy}
          icon={<Plus className="h-4 w-4" aria-hidden="true" />}
          onClick={() => setNewOpen(true)}
        >
          New task
        </ActionButton>
      </div>

      {tasks.length === 0 ? (
        <div className={`rounded-2xl border p-6 text-center text-sm ${cardCls}`}>
          <CheckCircle2 className="mx-auto mb-2 h-6 w-6 text-emerald-500" aria-hidden="true" />
          <p>{t.noTasks}</p>
        </div>
      ) : (
        <div className="space-y-3">
          {tasks.map((tk) => (
            <article key={tk.id} className={`rounded-2xl border p-4 shadow-subtle ${cardCls}`}>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-sm font-bold">{tk.title}</span>
                    {tk.table_label && (
                      <span className="rounded-md bg-brand-700/15 px-2 py-0.5 text-[11px] font-bold text-[#a3ff52]">
                        {tk.table_label}
                      </span>
                    )}
                  </div>
                  <p className={`mt-0.5 text-xs ${mutedCls}`}>
                    {tk.section_code} · {tk.priority} · {tk.status}
                    {tk.assigned_to_name ? ` · ${tk.assigned_to_name}` : ""}
                  </p>
                </div>
                {(tk.priority === "URGENT" || tk.status === "ESCALATED") && (
                  <AlertTriangle className="h-5 w-5 shrink-0 text-red-500" aria-hidden="true" />
                )}
              </div>
              {tk.notes && <p className={`mt-2 text-xs ${mutedCls}`}>{tk.notes}</p>}
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {tk.status === "OPEN" && (
                  <button
                    type="button"
                    disabled={busy || offline}
                    onClick={() => void onTaskAction(tk.id, "accept", tk.version)}
                    className="min-h-[44px] rounded-xl border border-[#a3ff52]/60 bg-[#a3ff52]/10 px-3 text-xs font-bold text-[#a3ff52] disabled:opacity-50"
                  >
                    {t.accept}
                  </button>
                )}
                {(tk.status === "OPEN" || tk.status === "ACKNOWLEDGED") && (
                  <button
                    type="button"
                    disabled={busy || offline}
                    onClick={() => void onTaskAction(tk.id, "start", tk.version)}
                    className="min-h-[44px] rounded-xl border border-blue-600 bg-sky-500/12 px-3 text-xs font-bold text-sky-200 disabled:opacity-50"
                  >
                    {t.start}
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy || offline}
                  onClick={() => void onTaskAction(tk.id, "complete", tk.version)}
                  className="min-h-[44px] rounded-xl bg-emerald-700 px-3 text-xs font-bold text-white disabled:opacity-50"
                >
                  {t.complete}
                </button>
                {tk.status !== "ESCALATED" && (
                  <button
                    type="button"
                    disabled={busy || offline}
                    onClick={() => void onTaskAction(tk.id, "escalate", tk.version, "Needs manager attention")}
                    className="min-h-[44px] rounded-xl border border-rose-400/45 bg-rose-500/12 px-3 text-xs font-bold text-rose-200 disabled:opacity-50"
                  >
                    {t.escalate}
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}

      <BottomSheet open={newOpen} title="Create Service Task" onClose={() => setNewOpen(false)}>
        <form onSubmit={(e) => void submitNew(e)} className="space-y-3">
          <label className="block text-xs font-semibold text-tp-ink">
            Task type
            <select
              value={taskType}
              onChange={(e) => setTaskType(e.target.value)}
              className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border bg-[#0f141b] px-3 text-sm"
            >
              {TASK_TYPES.map((tt) => (
                <option key={tt} value={tt}>
                  {t.taskTypes[tt] || tt}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-semibold text-tp-ink">
            Table (optional)
            <select
              value={tableId}
              onChange={(e) => setTableId(e.target.value)}
              className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border bg-[#0f141b] px-3 text-sm"
            >
              <option value="">Section-wide task</option>
              {tables.map((tb) => (
                <option key={tb.id} value={tb.id}>
                  {tb.label} ({tb.section_name})
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-semibold text-tp-ink">
            Priority
            <select
              value={priority}
              onChange={(e) => setPriority(e.target.value)}
              className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border bg-[#0f141b] px-3 text-sm"
            >
              <option value="LOW">Low</option>
              <option value="NORMAL">Normal</option>
              <option value="HIGH">High</option>
              <option value="URGENT">Urgent</option>
            </select>
          </label>
          <label className="block text-xs font-semibold text-tp-ink">
            Notes (optional)
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="mt-1 w-full rounded-lg border border-tp-border px-3 py-2 text-sm"
            />
          </label>
          <ActionButton type="submit" variant="primary" size="touch" className="w-full" loading={busy}>
            Create task
          </ActionButton>
        </form>
      </BottomSheet>
    </div>
  );
}
