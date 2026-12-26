"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { UserPlus } from "lucide-react";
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

export default function WaitlistPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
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

  const queue = snapshot?.queue || [];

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
        <div className="mx-auto max-w-4xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">Waitlist ({queue.length})</h1>
              <p className="text-xs text-tp-muted">
                Walk-in parties ordered fairly by arrival time and compatible capacity.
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

          {errorMsg && <ErrorState title="Update failed" description={errorMsg} />}

          {queue.length === 0 ? (
            <EmptyState
              title="No parties waiting"
              description="Add a walk-in party without requiring a QR scan."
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
              {queue.map((q) => (
                <div
                  key={q.id}
                  className="flex flex-col gap-3 rounded-panel border border-tp-border bg-white p-3 shadow-subtle sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1">
                    <PartyCard kind="queue" queueEntry={q} onSelect={() => undefined} />
                    {q.explanation && (
                      <p className="mt-2 px-1 text-xs text-tp-muted">{q.explanation}</p>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-2">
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
              ))}
            </div>
          )}

          {snapshot && (
            <AddWalkInSheet
              open={walkInOpen}
              onClose={() => setWalkInOpen(false)}
              outletSlug={snapshot.outlet.slug}
              onCreated={() => void load()}
            />
          )}
        </div>
      )}
    </ApplicationShell>
  );
}
