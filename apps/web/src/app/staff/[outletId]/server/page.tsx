"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import {
  deriveTableVisualState,
  formatStageLabel,
  type FloorSnapshot,
} from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ActionButton } from "@/components/ui/ActionButton";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

const STAGES = ["NEWLY_SEATED", "ORDERING", "DINING", "DESSERT", "PAYMENT", "FINISHING"];

export default function ServerSectionPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [data, setData] = useState<FloorSnapshot | null>(null);
  const [tab, setTab] = useState<"section" | "active" | "tasks">("section");
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor`);
      setData(res.data);
      setAuthRequired(false);
      setErrorMsg(null);
      setLastSyncedAt(new Date().toISOString());
      setSyncState("live");
    } catch (err) {
      setSyncState("stale");
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setData(null);
        return;
      }
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load section view.");
    }
  }, [outletId]);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(id);
  }, [load]);

  const act = async (action: string, payload: Record<string, unknown>, ifMatch?: number) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(action),
        ifMatch,
        body: JSON.stringify({ action, payload }),
      });
      await load();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  const tables = data?.tables || [];
  const activeTables = tables.filter((t) => t.session !== null);
  const taskTables = tables.filter(
    (t) =>
      t.physical_state === "CLEANING" ||
      Boolean(t.session?.service_notes && !t.session.notes_acknowledged) ||
      Boolean(t.session?.overrun_flagged)
  );
  const shown = tab === "active" ? activeTables : tab === "tasks" ? taskTables : tables;

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={data?.outlet.code || ""}
      outletName={data?.outlet.name || "Section Service"}
      organizationName={data?.organization_name}
      role={data?.actor_role || "server"}
      localTimeIso={data?.as_of_utc || null}
      shiftName={data?.current_shift?.name || "Dinner"}
      syncState={syncState}
      lastSyncedAt={lastSyncedAt}
      onRetry={() => void load()}
      alerts={data?.alerts || []}
      demoFeaturesEnabled={Boolean(data?.demo_features_enabled)}
      authRequired={authRequired}
      onDataChanged={() => void load()}
    >
      {!data && !errorMsg ? (
        <LoadingState label="Loading section tables…" rows={4} />
      ) : (
        <div className="mx-auto max-w-4xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">
                Section Service · {data?.section_scope || "All Sections"}
              </h1>
              <p className="text-xs text-tp-muted">
                Assigned tables and active service notes only. Guest contact details stay hidden.
              </p>
            </div>
            <div role="tablist" aria-label="Server views" className="flex gap-1 rounded-lg border border-tp-border bg-white p-1">
              {(
                [
                  ["section", `My Section (${tables.length})`],
                  ["active", `Active (${activeTables.length})`],
                  ["tasks", `Tasks (${taskTables.length})`],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  role="tab"
                  type="button"
                  aria-selected={tab === id}
                  onClick={() => setTab(id)}
                  className={`min-h-[36px] rounded-md px-3 text-xs font-semibold transition ${
                    tab === id ? "bg-tp-sidebar text-white" : "text-tp-muted hover:text-tp-ink"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {errorMsg && <ErrorState title="Update failed" description={errorMsg} />}

          {shown.length === 0 ? (
            <EmptyState
              icon={<CheckCircle2 className="h-5 w-5 text-emerald-600" />}
              title="No tables in this view"
              description="All tasks in this filter are complete."
            />
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {shown.map((t) => {
                const vstate = deriveTableVisualState(t);
                const s = t.session;
                return (
                  <article
                    key={t.id}
                    className="flex flex-col gap-3 rounded-panel border border-tp-border bg-white p-4 shadow-subtle"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h2 className="text-base font-bold text-tp-ink">
                          {t.label} · {t.seats} seats
                        </h2>
                        <p className="text-xs text-tp-muted">{t.section_name}</p>
                      </div>
                      <StatusBadge tone={vstate} compact />
                    </div>

                    {s ? (
                      <>
                        <p className="text-xs text-tp-muted">
                          Party of <strong className="text-tp-ink">{s.party_size}</strong> · Stage:{" "}
                          <strong className="text-tp-ink">{formatStageLabel(s.meal_stage)}</strong> ·{" "}
                          <span className="tabular-nums">{s.elapsed_minutes ?? 0}m elapsed</span>
                        </p>

                        {s.service_notes && (
                          <div
                            className={`rounded-lg border p-3 text-xs ${
                              s.notes_acknowledged
                                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                                : "border-amber-300 bg-amber-50 text-amber-950"
                            }`}
                          >
                            <div className="flex items-center gap-1.5 font-semibold">
                              {!s.notes_acknowledged && (
                                <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                              )}
                              <span>
                                {s.notes_acknowledged
                                  ? "Service / allergy note acknowledged"
                                  : "Acknowledgement required"}
                              </span>
                            </div>
                            <p className="mt-1">{s.service_notes}</p>
                            {!s.notes_acknowledged && (
                              <ActionButton
                                variant="warning"
                                size="touch"
                                className="mt-2 w-full sm:w-auto"
                                disabled={busy || syncState === "stale"}
                                onClick={() => void act("acknowledge_notes", { session_id: s.id })}
                              >
                                Acknowledge Note
                              </ActionButton>
                            )}
                          </div>
                        )}

                        {t.physical_state === "OCCUPIED" && (
                          <div className="flex flex-wrap gap-1.5">
                            {STAGES.map((stage) => (
                              <button
                                key={stage}
                                type="button"
                                disabled={busy || syncState === "stale" || s.meal_stage === stage}
                                onClick={() =>
                                  void act(
                                    "update_meal_stage",
                                    { session_id: s.id, meal_stage: stage },
                                    s.version
                                  )
                                }
                                className={`min-h-[40px] rounded-lg border px-2.5 text-xs font-medium transition ${
                                  s.meal_stage === stage
                                    ? "border-brand-700 bg-brand-700 text-white"
                                    : "border-tp-border bg-white text-tp-ink hover:bg-tp-subtle"
                                }`}
                              >
                                {formatStageLabel(stage)}
                              </button>
                            ))}
                          </div>
                        )}

                        <div className="mt-auto border-t border-tp-border pt-2.5">
                          {t.physical_state !== "CLEANING" ? (
                            <ActionButton
                              variant="warning"
                              size="touch"
                              className="w-full"
                              disabled={busy || syncState === "stale"}
                              onClick={() => void act("mark_departed", { session_id: s.id })}
                            >
                              Guests left
                            </ActionButton>
                          ) : (
                            <ActionButton
                              variant="primary"
                              size="touch"
                              className="w-full"
                              disabled={busy || syncState === "stale"}
                              onClick={() => void act("reset_table", { session_id: s.id })}
                            >
                              Table ready
                            </ActionButton>
                          )}
                        </div>
                      </>
                    ) : (
                      <p className="text-xs text-tp-muted">{t.status_label}</p>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </div>
      )}
    </ApplicationShell>
  );
}
