"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { CalendarPlus, GanttChartSquare, List, Search } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import {
  formatSourceLabel,
  type FloorSnapshot,
} from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ActionButton } from "@/components/ui/ActionButton";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ConfirmationDialog } from "@/components/ui/ConfirmationDialog";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { NewReservationSheet } from "@/components/workspace/QuickEntryModals";
import {
  ReservationTimeline,
  type TimelineRow,
  type TimelineSlot,
} from "@/components/workspace/ReservationTimeline";

interface ReservationItem {
  id: string;
  reference_code: string;
  guest_display_name: string;
  party_size: number;
  source: string;
  status: string;
  scheduled_start_utc: string;
  scheduled_end_utc: string;
  local_time_label: string;
  required_features: string[];
  service_notes: string | null;
  contact_value: string | null;
  assigned_table_labels: string[];
  late_minutes: number;
  version: number;
}

interface ReservationsResponse {
  outlet_code: string;
  service_date: string;
  shift_name: string;
  window_start_utc: string;
  window_end_utc: string;
  now_utc: string;
  slots: TimelineSlot[];
  reservations: ReservationItem[];
  timeline: TimelineRow[];
}

export default function ReservationsPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [data, setData] = useState<ReservationsResponse | null>(null);
  const [viewMode, setViewMode] = useState<"list" | "timeline">("list");
  const [serviceDate, setServiceDate] = useState<string>("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [sourceFilter, setSourceFilter] = useState("ALL");
  const [sectionFilter, setSectionFilter] = useState("");
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [newOpen, setNewOpen] = useState(false);

  const [editing, setEditing] = useState<ReservationItem | null>(null);
  const [editSize, setEditSize] = useState(2);
  const [editTime, setEditTime] = useState("20:00");
  const [editErr, setEditErr] = useState<string | null>(null);
  const [editIdemKey, setEditIdemKey] = useState(() => newIdempotencyKey("mod-bk"));
  const [cancelTarget, setCancelTarget] = useState<ReservationItem | null>(null);
  const [noShowTarget, setNoShowTarget] = useState<ReservationItem | null>(null);

  const load = useCallback(async () => {
    try {
      const fl = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor`);
      setSnapshot(fl.data);
      const effectiveDate =
        serviceDate || fl.data.current_shift?.service_date || new Date().toISOString().slice(0, 10);
      if (!serviceDate && fl.data.current_shift?.service_date) {
        setServiceDate(fl.data.current_shift.service_date);
      }
      const qs = new URLSearchParams({ date: effectiveDate });
      if (statusFilter !== "ALL") qs.set("status", statusFilter);
      if (sourceFilter !== "ALL") qs.set("source", sourceFilter);
      if (sectionFilter) qs.set("section", sectionFilter);
      const res = await apiFetch<ReservationsResponse>(`/outlets/${outletId}/reservations?${qs}`);
      setData(res.data);
      setAuthRequired(false);
      setErrorMsg(null);
      setLastSyncedAt(new Date().toISOString());
      setSyncState("live");
    } catch (err) {
      setSyncState("stale");
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setSnapshot(null);
        setData(null);
        return;
      }
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load reservations.");
    }
  }, [outletId, serviceDate, statusFilter, sourceFilter, sectionFilter]);

  useEffect(() => {
    void load();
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
      return true;
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Action failed.");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const openEdit = (b: ReservationItem) => {
    setEditing(b);
    setEditSize(b.party_size);
    setEditErr(null);
    setEditIdemKey(newIdempotencyKey("mod-bk"));
    const localDt = new Date(b.scheduled_start_utc).toLocaleTimeString("en-GB", {
      timeZone: snapshot?.outlet.timezone || "Asia/Kolkata",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    setEditTime(localDt);
  };

  const saveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing || !data) return;
    setBusy(true);
    setEditErr(null);
    const iso = new Date(`${data.service_date}T${editTime}:00+05:30`).toISOString();
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: editIdemKey,
        ifMatch: editing.version,
        body: JSON.stringify({
          action: "modify_staff_booking",
          payload: {
            booking_id: editing.id,
            party_size: editSize,
            start_utc: iso,
          },
        }),
      });
      setEditing(null);
      setEditIdemKey(newIdempotencyKey("mod-bk"));
      await load();
    } catch (err) {
      setEditErr(err instanceof ApiError ? err.message : "Modification rejected; original preserved.");
    } finally {
      setBusy(false);
    }
  };

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data?.reservations || []).filter((b) => {
      if (!q) return true;
      return (
        b.guest_display_name.toLowerCase().includes(q) ||
        b.reference_code.toLowerCase().includes(q) ||
        b.assigned_table_labels.some((l) => l.toLowerCase().includes(q))
      );
    });
  }, [data?.reservations, query]);

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Reservations"}
      organizationName={snapshot?.organization_name}
      role={snapshot?.actor_role}
      localTimeIso={snapshot?.as_of_utc || null}
      shiftName={data?.shift_name || snapshot?.current_shift?.name || "Dinner"}
      syncState={syncState}
      lastSyncedAt={lastSyncedAt}
      onRetry={() => void load()}
      alerts={snapshot?.alerts || []}
      demoFeaturesEnabled={Boolean(snapshot?.demo_features_enabled)}
      authRequired={authRequired}
      onDataChanged={() => void load()}
    >
      {!data && !errorMsg ? (
        <LoadingState label="Loading reservations…" />
      ) : (
        <div className="mx-auto max-w-6xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">Reservations</h1>
              <p className="text-xs text-tp-muted">
                {data?.service_date} · {data?.shift_name} · Manage bookings, reschedules, and timeline
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-lg border border-tp-border bg-white p-0.5">
                <button
                  type="button"
                  onClick={() => setViewMode("list")}
                  aria-pressed={viewMode === "list"}
                  className={`inline-flex min-h-[34px] items-center gap-1 rounded-md px-3 text-xs font-semibold ${
                    viewMode === "list" ? "bg-tp-sidebar text-white" : "text-tp-muted"
                  }`}
                >
                  <List className="h-3.5 w-3.5" aria-hidden="true" />
                  List
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("timeline")}
                  aria-pressed={viewMode === "timeline"}
                  className={`inline-flex min-h-[34px] items-center gap-1 rounded-md px-3 text-xs font-semibold ${
                    viewMode === "timeline" ? "bg-tp-sidebar text-white" : "text-tp-muted"
                  }`}
                >
                  <GanttChartSquare className="h-3.5 w-3.5" aria-hidden="true" />
                  Timeline
                </button>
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
          </div>

          <div className="flex flex-wrap items-center gap-2 rounded-card border border-tp-border bg-white p-3">
            <div className="relative min-w-[180px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-tp-muted" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search guest, ref, or table…"
                className="min-h-[38px] w-full rounded-lg border border-tp-border pl-9 pr-3 text-xs"
              />
            </div>
            <input
              type="date"
              aria-label="Service date"
              value={serviceDate || data?.service_date || ""}
              onChange={(e) => setServiceDate(e.target.value)}
              className="min-h-[38px] rounded-lg border border-tp-border bg-white px-2.5 text-xs"
            />
            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="min-h-[38px] rounded-lg border border-tp-border bg-white px-2.5 text-xs font-medium"
            >
              <option value="ALL">All statuses</option>
              <option value="CONFIRMED">Confirmed</option>
              <option value="CHECKED_IN">Checked in</option>
              <option value="SEATED">Seated</option>
              <option value="COMPLETED">Completed</option>
              <option value="CANCELLED">Cancelled</option>
              <option value="NO_SHOW">No-show</option>
              <option value="NEEDS_REVIEW">Needs review</option>
            </select>
            <select
              aria-label="Filter by source"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="min-h-[38px] rounded-lg border border-tp-border bg-white px-2.5 text-xs font-medium"
            >
              <option value="ALL">All sources</option>
              <option value="WEB">Direct Web</option>
              <option value="PHONE">Phone</option>
              <option value="WHATSAPP">WhatsApp</option>
              <option value="SWIGGY_DINEOUT">Swiggy Dineout</option>
              <option value="ZOMATO">Zomato</option>
              <option value="DISTRICT">District</option>
            </select>
            <select
              aria-label="Filter by section"
              value={sectionFilter}
              onChange={(e) => setSectionFilter(e.target.value)}
              className="min-h-[38px] rounded-lg border border-tp-border bg-white px-2.5 text-xs font-medium"
            >
              <option value="">All sections</option>
              {(snapshot?.sections || []).map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>

          {errorMsg && <ErrorState title="Could not update reservation" description={errorMsg} />}

          {viewMode === "timeline" && data ? (
            <ReservationTimeline
              windowStartUtc={data.window_start_utc}
              windowEndUtc={data.window_end_utc}
              nowUtc={data.now_utc}
              slots={data.slots}
              rows={data.timeline}
              onSelectBookingId={(bid) => {
                const found = data.reservations.find((r) => r.id === bid);
                if (found) openEdit(found);
              }}
            />
          ) : rows.length === 0 ? (
            <EmptyState
              title="No matching reservations"
              description="Try adjusting your date or filters."
            />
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
                        <p className="text-[11px] text-tp-muted">
                          {b.reference_code}
                          {b.contact_value ? ` · ${b.contact_value}` : ""}
                        </p>
                      </td>
                      <td className="px-4 py-3 tabular-nums font-medium">{b.local_time_label}</td>
                      <td className="px-4 py-3">{b.party_size}</td>
                      <td className="px-4 py-3 font-medium">
                        {b.assigned_table_labels.join(" + ") || "—"}
                      </td>
                      <td className="px-4 py-3">{formatSourceLabel(b.source)}</td>
                      <td className="px-4 py-3">
                        <StatusBadge
                          tone={
                            b.status === "CHECKED_IN" || b.status === "COMPLETED"
                              ? "SUCCESS"
                              : b.status === "NEEDS_REVIEW"
                                ? "WARNING"
                                : b.status === "CANCELLED" || b.status === "NO_SHOW"
                                  ? "NEUTRAL"
                                  : b.late_minutes >= 10 && b.status === "CONFIRMED"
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
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          {(b.status === "CONFIRMED" || b.status === "NEEDS_REVIEW") && (
                            <ActionButton size="sm" onClick={() => openEdit(b)}>
                              Edit
                            </ActionButton>
                          )}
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
                          {b.status === "CONFIRMED" && b.late_minutes >= 10 && (
                            <ActionButton
                              size="sm"
                              variant="danger"
                              disabled={busy || syncState === "stale"}
                              onClick={() => setNoShowTarget(b)}
                            >
                              Mark no-show
                            </ActionButton>
                          )}
                          {(b.status === "CONFIRMED" || b.status === "CHECKED_IN") && (
                            <ActionButton
                              size="sm"
                              variant="secondary"
                              className="text-red-700"
                              disabled={busy || syncState === "stale"}
                              onClick={() => setCancelTarget(b)}
                            >
                              Cancel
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
              defaultDate={data?.service_date || snapshot.current_shift?.service_date || new Date().toISOString().slice(0, 10)}
              onCreated={() => void load()}
            />
          )}

          <BottomSheet
            open={Boolean(editing)}
            title={editing ? `Reschedule · ${editing.guest_display_name}` : "Edit reservation"}
            onClose={() => setEditing(null)}
          >
            {editing && (
              <form onSubmit={(e) => void saveEdit(e)} className="space-y-4">
                {editErr && (
                  <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900">
                    {editErr}
                  </div>
                )}
                <p className="text-xs text-tp-muted">
                  Reference: <strong>{editing.reference_code}</strong>. If the new time is unavailable, the original reservation is preserved.
                </p>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block text-xs font-semibold text-tp-ink">
                    Party size
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={editSize}
                      onChange={(e) => setEditSize(Number(e.target.value))}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-tp-border px-3 text-sm"
                    />
                  </label>
                  <label className="block text-xs font-semibold text-tp-ink">
                    Time (IST)
                    <input
                      type="time"
                      value={editTime}
                      onChange={(e) => setEditTime(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-tp-border px-3 text-sm"
                    />
                  </label>
                </div>
                <div className="flex gap-2">
                  <ActionButton variant="secondary" className="flex-1" onClick={() => setEditing(null)}>
                    Keep original
                  </ActionButton>
                  <ActionButton type="submit" variant="primary" className="flex-1" loading={busy}>
                    Save change
                  </ActionButton>
                </div>
              </form>
            )}
          </BottomSheet>

          <ConfirmationDialog
            open={Boolean(cancelTarget)}
            title="Cancel reservation?"
            description={
              cancelTarget
                ? `Cancel ${cancelTarget.guest_display_name} (${cancelTarget.reference_code}) and release their protected table?`
                : ""
            }
            confirmLabel="Cancel booking"
            tone="danger"
            loading={busy}
            onConfirm={async () => {
              if (!cancelTarget) return;
              const ok = await act("cancel_staff_booking", { booking_id: cancelTarget.id });
              if (ok) setCancelTarget(null);
            }}
            onCancel={() => setCancelTarget(null)}
          />

          <ConfirmationDialog
            open={Boolean(noShowTarget)}
            title="Mark reservation as no-show?"
            description={
              noShowTarget
                ? `Release the protected table for ${noShowTarget.guest_display_name} (${noShowTarget.reference_code}) after ${noShowTarget.late_minutes} min late.`
                : ""
            }
            confirmLabel="Confirm no-show"
            tone="danger"
            loading={busy}
            onConfirm={async () => {
              if (!noShowTarget) return;
              const ok = await act("mark_no_show", {
                booking_id: noShowTarget.id,
                reason: "Grace period elapsed",
              });
              if (ok) setNoShowTarget(null);
            }}
            onCancel={() => setNoShowTarget(null)}
          />
        </div>
      )}
    </ApplicationShell>
  );
}
