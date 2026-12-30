"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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

type QueueFilter =
  | "ALL"
  | "WAITING"
  | "READY"
  | "OFFERED"
  | "ACKNOWLEDGED"
  | "REVIEW"
  | "LONGEST"
  | "OVER_QUOTE";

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

  const loadSeq = useRef(0);
  const load = useCallback(async () => {
    const seq = ++loadSeq.current;
    try {
      const res = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/context?include_queue=true`);
      if (seq !== loadSeq.current) return;
      setSnapshot(res.data);
      setAuthRequired(false);
      setErrorMsg(null);
      setLastSyncedAt(new Date().toISOString());
      setSyncState("live");
    } catch (err) {
      if (seq !== loadSeq.current) return;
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
    if (authRequired) return;
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(timer);
  }, [load, authRequired]);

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
  };

  const entryId = selectedEntry?.id;
  const revision = snapshot?.revision;
  const currentEntry = snapshot?.queue.find(q => q.id === entryId);
  const changed = selectedEntry && (!currentEntry || currentEntry.version !== selectedEntry.version ||
    currentEntry.state !== selectedEntry.state || currentEntry.offer?.id !== selectedEntry.offer?.id);
  const dirty = selectedEntry && (editSize !== selectedEntry.party_size ||
    editStepFree !== (selectedEntry.required_features || []).includes("step_free") ||
    editName !== selectedEntry.guest_display_name || editNotes !== (selectedEntry.service_notes || ""));
  const choices = (entryRec?.compatible_table_ids || []).flatMap(id => {
    const item = entryRec?.table_guidance?.find(t => t.table_id === id && t.status === "COMPATIBLE");
    return item && snapshot?.tables.some(t => t.id === id && t.label === item.label) ? [item] : [];
  });
  useEffect(() => {
    if (!entryId || revision === undefined) return;
    const controller = new AbortController();
    void apiFetch<Recommendation>(
      `/outlets/${outletId}/recommendations?queue_entry_id=${entryId}`,
      { signal: controller.signal }
    ).then(({data}) => {
      if (!controller.signal.aborted) setEntryRec(data.revision === revision ? data : null);
    }).catch(() => {
      if (!controller.signal.aborted) setEntryRec(null);
    });
    return () => controller.abort();
  }, [entryId, outletId, revision]);

  const saveEntryEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedEntry || changed || busy || syncState === "stale") return;
    setBusy(true);
    setEditErr(null);
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: editIdemKey,
        ifMatch: selectedEntry.version,
        body: JSON.stringify({
          action: "queue_update",
          payload: {
            queue_entry_id: selectedEntry.id,
            guest_display_name: editName.trim() || selectedEntry.guest_display_name,
            party_size: editSize,
            required_features: [
              ...(selectedEntry.required_features || []).filter(f => f !== "step_free"),
              ...(editStepFree ? ["step_free"] : []),
            ],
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
      return items.filter((q) => q.current_status === "READY_NOW" || q.state === "OFFERED");
    }
    if (filter === "OFFERED") return items.filter((q) => q.state === "OFFERED");
    if (filter === "ACKNOWLEDGED") {
      return items.filter((q) => q.offer?.status === "ACKNOWLEDGED");
    }
    if (filter === "REVIEW") return items.filter((q) => q.state === "REVIEW");
    if (filter === "LONGEST") {
      return items.sort(
        (a, b) => (b.elapsed_wait_minutes ?? 0) - (a.elapsed_wait_minutes ?? 0)
      );
    }
    if (filter === "OVER_QUOTE") {
      return items.filter((q) => {
        const quoted = q.quoted_wait_high_minutes;
        return quoted != null && (q.elapsed_wait_minutes ?? 0) > quoted;
      });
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
                Check arrival order and table requirements before making an offer.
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
                ["ACKNOWLEDGED", "Acknowledged"],
                ["REVIEW", "Needs review"],
                ["LONGEST", "Longest waiting"],
                ["OVER_QUOTE", "Over quoted wait"],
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
                    ? "bg-[#a3ff52] text-[#090c10] font-semibold"
                    : "border border-tp-border bg-[#0f141b] text-tp-muted hover:text-[#090c10] font-semibold"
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
                    className={`flex flex-col gap-3 rounded-panel border bg-[#0f141b] p-3.5 shadow-subtle sm:flex-row sm:items-center sm:justify-between ${
                      longWait || repeatedSkip ? "border-amber-400/45" : "border-tp-border"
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
                        <p className="inline-flex items-center gap-1 px-1 text-[11px] font-semibold text-amber-300">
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
            {changed ? (
              <p role="alert" className="text-sm">This entry changed. Close and reopen it before continuing.</p>
            ) : selectedEntry && (
              <div className="space-y-4">
                {dirty && <p role="status" className="text-sm">Save changes before offering a table.</p>}
                {selectedEntry && (
                  <div className="rounded-lg border border-tp-border bg-[#141b24]/80 p-3 text-xs text-tp-ink">
                    <p>
                      Current status:{" "}
                      <strong>
                        {selectedEntry.current_status === "READY_NOW"
                          ? "Ready now"
                          : selectedEntry.state === "OFFERED"
                            ? "Offered"
                            : selectedEntry.wait_low_minutes != null && selectedEntry.wait_high_minutes != null
                              ? `Wait ${selectedEntry.wait_low_minutes}–${selectedEntry.wait_high_minutes} min`
                              : "Checking"}
                      </strong>
                    </p>
                    {selectedEntry.quoted_wait_low_minutes != null &&
                      selectedEntry.quoted_wait_high_minutes != null && (
                        <p className="mt-1 text-tp-muted">
                          Originally quoted {selectedEntry.quoted_wait_low_minutes}–
                          {selectedEntry.quoted_wait_high_minutes} min
                        </p>
                      )}
                    {selectedEntry.elapsed_wait_minutes != null && (
                      <p className="mt-1 text-tp-muted">Waiting for {selectedEntry.elapsed_wait_minutes} min</p>
                    )}
                    {selectedEntry.priority_explanation && (
                      <p className="mt-1 text-tp-muted">{selectedEntry.priority_explanation}</p>
                    )}
                    {(selectedEntry.recommended_table_labels || []).length > 0 && (
                      <p className="mt-1">
                        Recommended table: {selectedEntry.recommended_table_labels?.join(" + ")}
                      </p>
                    )}
                  </div>
                )}
                {!dirty && entryRec && entryRec.revision === revision && (
                  <div className="rounded-lg border border-[#a3ff52]/30 bg-brand-50/70 p-3 text-xs">
                    <p className="font-semibold text-[#a3ff52]">Compatible table guidance</p>
                    <p className="mt-1 text-tp-ink">
                      {entryRec.explanation || entryRec.plain_summary}
                    </p>
                    {(entryRec.compatible_table_ids?.length || 0) > 0 &&
                      selectedEntry.state === "WAITING" && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {choices
                            .slice(0, 4).map(({ table_id: tid, label: lbl }) => {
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

                {selectedEntry.state === "OFFERED" ? (
                  <ActionButton disabled={busy || syncState === "stale"} onClick={async () => {
                    await act("queue_escalate", {queue_entry_id: selectedEntry.id, reason: "Withdraw for review"});
                    setSelectedEntry(null);
                  }}>Withdraw offer for review</ActionButton>
                ) : <form onSubmit={(e) => void saveEntryEdit(e)} className="space-y-3">
                  {editErr && (
                    <div role="alert" className="rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-xs text-rose-200">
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
                  <label className="flex min-h-[40px] items-center gap-2 rounded-lg border border-tp-border bg-[#141b24]/70 px-3 text-xs font-medium text-tp-ink">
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
                </form>}
              </div>
            )}
          </BottomSheet>
        </div>
      )}
    </ApplicationShell>
  );
}
