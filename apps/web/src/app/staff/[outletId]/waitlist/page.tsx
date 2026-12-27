"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { AlertTriangle, UserPlus } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import type { FloorQueue, FloorSnapshot, Recommendation } from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { PartyCard } from "@/components/workspace/PartyCard";
import { AddWalkInSheet } from "@/components/workspace/QuickEntryModals";
import { ActionButton } from "@/components/ui/ActionButton";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

type QueueFilter = "ALL" | "WAITING" | "READY" | "OFFERED" | "REVIEW" | "LONGEST";

export default function WaitlistPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [filter, setFilter] = useState<QueueFilter>("ALL");
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [walkInOpen, setWalkInOpen] = useState(false);
  const [selectedEntry, setSelectedEntry] = useState<FloorQueue | null>(null);
  const [entryRec, setEntryRec] = useState<Recommendation | null>(null);
  const [editName, setEditName] = useState("");
  const [editSize, setEditSize] = useState(2);
  const [editStepFree, setEditStepFree] = useState(false);
  const [editNotes, setEditNotes] = useState("");
  const [editErr, setEditErr] = useState<string | null>(null);
  const [editIdemKey, setEditIdemKey] = useState(() => newIdempotencyKey("q-edit"));

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor`);
      setSnapshot(res.data);
      setAuthRequired(false);
      setErrorMsg(null);
      setLastSyncedAt(new Date().toISOString());
      setSyncState("live");
    } catch (err) {
      setSyncState("stale");
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setSnapshot(null);
        return;
      }
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load waitlist.");
    }
  }, [outletId]);

  useEffect(() => {
    void load();
  }, [load]);

  const act = async (action: string, payload: Record<string, unknown>) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(action),
        body: JSON.stringify({ action, payload }),
      });
      await load();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  const openEntryDetail = async (q: FloorQueue) => {
    setSelectedEntry(q);
    setEditName(q.guest_display_name);
    setEditSize(q.party_size);
    setEditStepFree((q.required_features || []).includes("step_free"));
    setEditNotes(q.service_notes || "");
    setEditErr(null);
    setEditIdemKey(newIdempotencyKey("q-edit"));
    setEntryRec(null);
    try {
      const rc = await apiFetch<Recommendation>(
        `/outlets/${outletId}/recommendations?queue_entry_id=${q.id}`
      );
      setEntryRec(rc.data);
    } catch {
      setEntryRec(null);
    }
  };

  const saveEntryEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedEntry) return;
    setBusy(true);
    setEditErr(null);
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: editIdemKey,
        body: JSON.stringify({
          action: "queue_update",
          payload: {
            queue_entry_id: selectedEntry.id,
            guest_display_name: editName.trim() || selectedEntry.guest_display_name,
            party_size: editSize,
            required_features: editStepFree ? ["step_free"] : [],
            service_notes: editNotes.trim() || null,
          },
        }),
      });
      setSelectedEntry(null);
      await load();
    } catch (err) {
      setEditErr(err instanceof ApiError ? err.message : "Could not update waitlist entry.");
    } finally {
      setBusy(false);
    }
  };

  const queue = useMemo(() => {
    const items = [...(snapshot?.queue || [])];
    if (filter === "WAITING") return items.filter((q) => q.state === "WAITING");
    if (filter === "READY") {
      return items.filter(
        (q) =>
          q.state === "OFFERED" ||
          (q.state === "WAITING" && q.wait_low_minutes === 0 && q.wait_high_minutes === 0)
      );
    }
    if (filter === "OFFERED") return items.filter((q) => q.state === "OFFERED");
    if (filter === "REVIEW") return items.filter((q) => q.state === "REVIEW");
    if (filter === "LONGEST") {
      return items.sort(
        (a, b) => (b.elapsed_wait_minutes ?? 0) - (a.elapsed_wait_minutes ?? 0)
      );
    }
    return items;
  }, [snapshot?.queue, filter]);

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Waitlist"}
      organizationName={snapshot?.organization_name}
      role={snapshot?.actor_role}
      localTimeIso={snapshot?.as_of_utc || null}
      shiftName={snapshot?.current_shift?.name || "Dinner"}
      syncState={syncState}
      lastSyncedAt={lastSyncedAt}
      onRetry={() => void load()}
      alerts={snapshot?.alerts || []}
      demoFeaturesEnabled={Boolean(snapshot?.demo_features_enabled)}
      authRequired={authRequired}
      onDataChanged={() => void load()}
    >
      {!snapshot && !errorMsg ? (
        <LoadingState label="Loading waitlist…" />
      ) : (
        <div className="mx-auto max-w-5xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">
                Waitlist ({snapshot?.queue.length ?? 0})
              </h1>
              <p className="text-xs text-tp-muted">
                Backend-enforced queue fairness based on arrival time and compatible capacity.
              </p>
            </div>
            <ActionButton
              variant="primary"
              icon={<UserPlus className="h-4 w-4" />}
              disabled={!snapshot || syncState === "stale"}
              onClick={() => setWalkInOpen(true)}
            >
              Add Walk-in
            </ActionButton>
          </div>

          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Waitlist filters">
            {(
              [
                ["ALL", "All"],
                ["WAITING", "Waiting"],
                ["READY", "Ready / Offered"],
                ["OFFERED", "Offered"],
                ["REVIEW", "Needs review"],
                ["LONGEST", "Longest waiting"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                type="button"
                aria-selected={filter === key}
                onClick={() => setFilter(key)}
                className={`min-h-[36px] rounded-full px-3 text-xs font-semibold transition ${
                  filter === key
                    ? "bg-tp-sidebar text-white"
                    : "border border-tp-border bg-white text-tp-muted hover:text-tp-ink"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {errorMsg && <ErrorState title="Update failed" description={errorMsg} />}

          {queue.length === 0 ? (
            <EmptyState
              title="No matching parties"
              description="Add a walk-in party directly without requiring a QR scan."
              action={
                <ActionButton
                  variant="primary"
                  size="sm"
                  disabled={!snapshot || syncState === "stale"}
                  onClick={() => setWalkInOpen(true)}
                >
                  Add Walk-in
                </ActionButton>
              }
            />
          ) : (
            <div className="space-y-3">
              {queue.map((q) => {
                const longWait = (q.elapsed_wait_minutes ?? 0) >= 30;
                const repeatedSkip = q.skip_count >= 2;
                return (
                  <div
                    key={q.id}
                    className={`flex flex-col gap-3 rounded-panel border bg-white p-3.5 shadow-subtle sm:flex-row sm:items-center sm:justify-between ${
                      longWait || repeatedSkip ? "border-amber-300" : "border-tp-border"
                    }`}
                  >
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <PartyCard
                        kind="queue"
                        queueEntry={q}
                        selected={selectedEntry?.id === q.id}
                        onSelect={() => void openEntryDetail(q)}
                      />
                      {(longWait || repeatedSkip) && (
                        <p className="inline-flex items-center gap-1 px-1 text-[11px] font-semibold text-amber-800">
                          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                          {longWait ? `Waited ${q.elapsed_wait_minutes}m` : ""}
                          {longWait && repeatedSkip ? " · " : ""}
                          {repeatedSkip ? `Skipped ${q.skip_count}×` : ""}
                        </p>
                      )}
                      {q.explanation && (
                        <p className="px-1 text-xs text-tp-muted">{q.explanation}</p>
                      )}
                    </div>
                    <div className="flex shrink-0 flex-wrap gap-1.5">
                      {q.state === "OFFERED" && !q.offer?.acknowledged_at && (
                        <ActionButton
                          size="sm"
                          variant="secondary"
                          disabled={busy || syncState === "stale"}
                          onClick={() => void act("queue_acknowledge", { queue_entry_id: q.id })}
                        >
                          Mark arrived
                        </ActionButton>
                      )}
                      {q.state === "OFFERED" && (
                        <ActionButton
                          size="sm"
                          variant="primary"
                          disabled={busy || syncState === "stale"}
                          onClick={() => void act("seat_queue", { queue_entry_id: q.id })}
                        >
                          Seat Offered Party
                        </ActionButton>
                      )}
                      {q.state === "REVIEW" && (
                        <ActionButton
                          size="sm"
                          variant="primary"
                          disabled={busy || syncState === "stale"}
                          onClick={() => void act("queue_requeue", { queue_entry_id: q.id })}
                        >
                          Requeue
                        </ActionButton>
                      )}
                      {q.state === "WAITING" && (
                        <ActionButton
                          size="sm"
                          variant="secondary"
                          disabled={busy || syncState === "stale"}
                          onClick={() =>
                            void act("queue_escalate", {
                              queue_entry_id: q.id,
                              reason: "Escalated from waitlist desk",
                            })
                          }
                        >
                          Escalate
                        </ActionButton>
                      )}
                      <ActionButton
                        size="sm"
                        variant="secondary"
                        disabled={busy || syncState === "stale"}
                        onClick={() => void act("queue_close_left", { queue_entry_id: q.id })}
                      >
                        Mark left
                      </ActionButton>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {snapshot && (
            <AddWalkInSheet
              open={walkInOpen}
              onClose={() => setWalkInOpen(false)}
              outletId={outletId}
              outletSlug={snapshot.outlet.slug}
              sections={snapshot.sections}
              onCreated={() => void load()}
            />
          )}

          <BottomSheet
            open={Boolean(selectedEntry)}
            title={selectedEntry ? `Waitlist · ${selectedEntry.guest_display_name}` : "Waitlist party"}
            onClose={() => setSelectedEntry(null)}
          >
            {selectedEntry && (
              <div className="space-y-4">
                {entryRec && (
                  <div className="rounded-lg border border-brand-200 bg-brand-50/70 p-3 text-xs">
                    <p className="font-semibold text-brand-900">Compatible table guidance</p>
                    <p className="mt-1 text-tp-ink">
                      {entryRec.plain_summary || entryRec.explanation}
                    </p>
                    {(entryRec.compatible_table_ids?.length || 0) > 0 &&
                      selectedEntry.state === "WAITING" && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {(entryRec.compatible_table_labels || []).slice(0, 4).map((lbl, idx) => {
                            const tid = entryRec.compatible_table_ids?.[idx];
                            if (!tid) return null;
                            return (
                              <div key={tid} className="flex gap-1">
                                <ActionButton
                                  size="sm"
                                  variant="primary"
                                  disabled={busy || syncState === "stale"}
                                  onClick={async () => {
                                    await act("issue_offer", {
                                      queue_entry_id: selectedEntry.id,
                                      table_id: tid,
                                    });
                                    setSelectedEntry(null);
                                  }}
                                >
                                  Offer {lbl}
                                </ActionButton>
                                <ActionButton
                                  size="sm"
                                  variant="secondary"
                                  disabled={busy || syncState === "stale"}
                                  onClick={async () => {
                                    await act("seat_queue", {
                                      queue_entry_id: selectedEntry.id,
                                      table_id: tid,
                                    });
                                    setSelectedEntry(null);
                                  }}
                                >
                                  Seat {lbl}
                                </ActionButton>
                              </div>
                            );
                          })}
                        </div>
                      )}
                  </div>
                )}

                <form onSubmit={(e) => void saveEntryEdit(e)} className="space-y-3">
                  {editErr && (
                    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900">
                      {editErr}
                    </div>
                  )}
                  <label className="block text-xs font-semibold text-tp-ink">
                    Guest name
                    <input
                      type="text"
                      value={editName}
                      onChange={(e) => setEditName(e.target.value)}
                      className="mt-1 min-h-[40px] w-full rounded-lg border border-tp-border px-3 text-sm"
                    />
                  </label>
                  <label className="block text-xs font-semibold text-tp-ink">
                    Party size
                    <input
                      type="number"
                      min={1}
                      max={30}
                      value={editSize}
                      onChange={(e) => setEditSize(Math.max(1, Number(e.target.value) || 1))}
                      className="mt-1 min-h-[40px] w-full rounded-lg border border-tp-border px-3 text-sm"
                    />
                  </label>
                  <label className="flex min-h-[40px] items-center gap-2 rounded-lg border border-tp-border bg-tp-subtle/50 px-3 text-xs font-medium text-tp-ink">
                    <input
                      type="checkbox"
                      checked={editStepFree}
                      onChange={(e) => setEditStepFree(e.target.checked)}
                      className="h-4 w-4 accent-brand-700"
                    />
                    <span>Step-free access required</span>
                  </label>
                  <label className="block text-xs font-semibold text-tp-ink">
                    Service notes
                    <textarea
                      rows={2}
                      value={editNotes}
                      onChange={(e) => setEditNotes(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-tp-border px-3 py-2 text-xs"
                    />
                  </label>
                  <div className="flex gap-2 pt-1">
                    <ActionButton
                      variant="secondary"
                      className="flex-1"
                      onClick={() => setSelectedEntry(null)}
                    >
                      Close
                    </ActionButton>
                    <ActionButton
                      type="submit"
                      variant="primary"
                      className="flex-1"
                      loading={busy}
                      disabled={syncState === "stale"}
                    >
                      Save changes
                    </ActionButton>
                  </div>
                </form>
              </div>
            )}
          </BottomSheet>
        </div>
      )}
    </ApplicationShell>
  );
}
