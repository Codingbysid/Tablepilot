"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { AlertTriangle, UserPlus } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import type { FloorSnapshot } from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { PartyCard } from "@/components/workspace/PartyCard";
import { AddWalkInSheet } from "@/components/workspace/QuickEntryModals";
import { ActionButton } from "@/components/ui/ActionButton";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

type QueueFilter = "ALL" | "WAITING" | "OFFERED" | "REVIEW" | "LONGEST";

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

  const queue = useMemo(() => {
    const items = [...(snapshot?.queue || [])];
    if (filter === "WAITING") return items.filter((q) => q.state === "WAITING");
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
                      <PartyCard kind="queue" queueEntry={q} onSelect={() => undefined} />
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
              onCreated={() => void load()}
            />
          )}
        </div>
      )}
    </ApplicationShell>
  );
}
