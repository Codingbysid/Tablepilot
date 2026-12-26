"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { CalendarPlus, Search } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import {
  formatSourceLabel,
  type FloorSnapshot,
} from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ActionButton } from "@/components/ui/ActionButton";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { NewReservationSheet } from "@/components/workspace/QuickEntryModals";

export default function ReservationsPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [newOpen, setNewOpen] = useState(false);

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
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load reservations.");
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

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (snapshot?.bookings || []).filter((b) => {
      if (statusFilter !== "ALL" && b.status !== statusFilter) return false;
      if (!q) return true;
      return (
        b.guest_display_name.toLowerCase().includes(q) ||
        b.reference_code.toLowerCase().includes(q)
      );
    });
  }, [snapshot?.bookings, query, statusFilter]);

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Reservations"}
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
        <LoadingState label="Loading reservations…" />
      ) : (
        <div className="mx-auto max-w-6xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">Reservations</h1>
              <p className="text-xs text-tp-muted">
                {snapshot?.current_shift?.service_date || "Current shift"} · Manage check-ins and seating
              </p>
            </div>
            <ActionButton
              variant="primary"
              icon={<CalendarPlus className="h-4 w-4" />}
              disabled={!snapshot || syncState === "stale"}
              onClick={() => setNewOpen(true)}
            >
              New Reservation
            </ActionButton>
          </div>

          <div className="flex flex-wrap items-center gap-2 rounded-card border border-tp-border bg-white p-3">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-tp-muted" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search guest name or reference…"
                className="min-h-[40px] w-full rounded-lg border border-tp-border pl-9 pr-3 text-xs"
              />
            </div>
            <select
              aria-label="Filter by reservation status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="min-h-[40px] rounded-lg border border-tp-border bg-white px-3 text-xs font-medium"
            >
              <option value="ALL">All statuses</option>
              <option value="CONFIRMED">Confirmed</option>
              <option value="CHECKED_IN">Checked in</option>
              <option value="NEEDS_REVIEW">Needs review</option>
            </select>
          </div>

          {errorMsg && <ErrorState title="Could not update reservation" description={errorMsg} />}

          {rows.length === 0 ? (
            <EmptyState title="No matching reservations" description="Try clearing your search or status filter." />
          ) : (
            <div className="overflow-x-auto rounded-panel border border-tp-border bg-white shadow-subtle">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-tp-border bg-tp-subtle/60 text-tp-muted">
                  <tr>
                    <th className="px-4 py-3 font-semibold">Guest</th>
                    <th className="px-4 py-3 font-semibold">Time</th>
                    <th className="px-4 py-3 font-semibold">Party</th>
                    <th className="px-4 py-3 font-semibold">Table</th>
                    <th className="px-4 py-3 font-semibold">Source</th>
                    <th className="px-4 py-3 font-semibold">Status</th>
                    <th className="px-4 py-3 text-right font-semibold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-tp-border">
                  {rows.map((b) => (
                    <tr key={b.id} className="hover:bg-tp-subtle/30">
                      <td className="px-4 py-3">
                        <p className="font-semibold text-tp-ink">{b.guest_display_name}</p>
                        <p className="text-[11px] text-tp-muted">{b.reference_code}</p>
                      </td>
                      <td className="px-4 py-3 tabular-nums font-medium">{b.local_time_label}</td>
                      <td className="px-4 py-3">{b.party_size}</td>
                      <td className="px-4 py-3 font-medium">
                        {b.assigned_table_labels?.join(" + ") || "—"}
                      </td>
                      <td className="px-4 py-3">{formatSourceLabel(b.source)}</td>
                      <td className="px-4 py-3">
                        <StatusBadge
                          tone={
                            b.status === "CHECKED_IN"
                              ? "SUCCESS"
                              : b.status === "NEEDS_REVIEW"
                                ? "WARNING"
                                : b.late_minutes >= 10
                                  ? "DANGER"
                                  : "PURPLE"
                          }
                          label={
                            b.late_minutes >= 10 && b.status === "CONFIRMED"
                              ? `Late (${b.late_minutes}m)`
                              : b.status.replaceAll("_", " ")
                          }
                          compact
                        />
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex gap-1.5">
                          {b.status === "CONFIRMED" && (
                            <ActionButton
                              size="sm"
                              disabled={busy || syncState === "stale"}
                              onClick={() => void act("check_in", { booking_id: b.id })}
                            >
                              Check In
                            </ActionButton>
                          )}
                          {(b.status === "CHECKED_IN" || b.status === "CONFIRMED") && (
                            <ActionButton
                              size="sm"
                              variant="primary"
                              disabled={busy || syncState === "stale"}
                              onClick={() => void act("seat_booking", { booking_id: b.id })}
                            >
                              Seat
                            </ActionButton>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {snapshot && (
            <NewReservationSheet
              open={newOpen}
              onClose={() => setNewOpen(false)}
              outletId={outletId}
              defaultDate={snapshot.current_shift?.service_date || new Date().toISOString().slice(0, 10)}
              onCreated={() => void load()}
            />
          )}
        </div>
      )}
    </ApplicationShell>
  );
}
