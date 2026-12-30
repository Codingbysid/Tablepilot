"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { CalendarPlus, ClipboardCheck, GanttChartSquare, List, Search, Upload } from "lucide-react";
import { API_BASE, ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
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
import { ReservationImportModal } from "@/components/workspace/ReservationImportModal";
import { EndOfServiceModal } from "@/components/workspace/EndOfServiceModal";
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
  late_grace_minutes?: number;
  window_start_utc: string;
  window_end_utc: string;
  now_utc: string;
  slots: TimelineSlot[];
  reservations: ReservationItem[];
  timeline: TimelineRow[];
}

function describeReservationDiff(prev: ReservationItem, next: ReservationItem): string[] {
  const diffs: string[] = [];
  if (prev.party_size !== next.party_size) {
    diffs.push(`Party size changed from ${prev.party_size} to ${next.party_size}.`);
  }
  if (prev.local_time_label !== next.local_time_label) {
    diffs.push(`Time changed from ${prev.local_time_label} to ${next.local_time_label}.`);
  }
  if (prev.status !== next.status) {
    diffs.push(`Status changed from ${prev.status.replaceAll("_", " ")} to ${next.status.replaceAll("_", " ")}.`);
  }
  const prevTables = prev.assigned_table_labels.join(" + ") || "Unassigned";
  const nextTables = next.assigned_table_labels.join(" + ") || "Unassigned";
  if (prevTables !== nextTables) {
    diffs.push(`Assigned table changed from ${prevTables} to ${nextTables}.`);
  }
  if (diffs.length === 0 && prev.version !== next.version) {
    diffs.push(`Reservation updated to version ${next.version}.`);
  }
  return diffs;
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
  const [importOpen, setImportOpen] = useState(false);
  const [eosOpen, setEosOpen] = useState(false);
  const [mobileMoreTarget, setMobileMoreTarget] = useState<ReservationItem | null>(null);

  const [editing, setEditing] = useState<ReservationItem | null>(null);
  const [editSize, setEditSize] = useState(2);
  const [editDate, setEditDate] = useState("");
  const [editTime, setEditTime] = useState("20:00");
  const [editNotes, setEditNotes] = useState("");
  const [editErr, setEditErr] = useState<string | null>(null);
  const [editIdemKey, setEditIdemKey] = useState(() => newIdempotencyKey("mod-bk"));
  const [cancelTarget, setCancelTarget] = useState<ReservationItem | null>(null);
  const [noShowTarget, setNoShowTarget] = useState<ReservationItem | null>(null);

  const reqSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const transportOpen = useRef(false);

  const load = useCallback(async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++reqSeqRef.current;
    try {
      const fl = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/context`, {
        signal: controller.signal,
      });
      if (seq !== reqSeqRef.current || controller.signal.aborted) return;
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
      const res = await apiFetch<ReservationsResponse>(`/outlets/${outletId}/reservations?${qs}`, {
        signal: controller.signal,
      });
      if (seq !== reqSeqRef.current || controller.signal.aborted) return;
      setData(res.data);
      setAuthRequired(false);
      setErrorMsg(null);
      setLastSyncedAt(res.data.now_utc || fl.data.as_of_utc || null);
      setSyncState(transportOpen.current ? "live" : "polling");
    } catch (err) {
      if (controller.signal.aborted || seq !== reqSeqRef.current) return;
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
    return () => abortRef.current?.abort();
  }, [load]);

  // Continuous SSE synchronization + 10s polling fallback + online/focus revalidation
  useEffect(() => {
    if (authRequired) return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_BASE}/outlets/${outletId}/events`, {
        withCredentials: true,
      });
      es.onopen = () => {
        transportOpen.current = true;
        void load();
      };
      es.onmessage = () => {
        transportOpen.current = true;
        void load();
      };
      es.onerror = () => {
        transportOpen.current = false;
        setSyncState((prev) => (prev === "stale" ? "stale" : "polling"));
      };
    } catch {
      setSyncState("polling");
    }
    const poll = window.setInterval(() => {
      void load();
    }, 10000);
    const onOffline = () => {
      transportOpen.current = false;
      setSyncState("stale");
    };
    const onOnline = () => void load();
    const onFocus = () => void load();
    window.addEventListener("offline", onOffline);
    window.addEventListener("online", onOnline);
    window.addEventListener("focus", onFocus);
    return () => {
      transportOpen.current = false;
      if (es) es.close();
      window.clearInterval(poll);
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("focus", onFocus);
    };
  }, [outletId, load, authRequired]);

  const writesDisabled = busy || syncState === "stale" || authRequired;
  const lateGraceMinutes = data?.late_grace_minutes ?? snapshot?.policy?.late_grace_minutes ?? 10;

  const latestEditing = useMemo(
    () => (editing && data ? data.reservations.find((r) => r.id === editing.id) ?? null : null),
    [editing, data]
  );
  const editingConflictDiffs = useMemo(
    () =>
      editing && latestEditing && latestEditing.version !== editing.version
        ? describeReservationDiff(editing, latestEditing)
        : [],
    [editing, latestEditing]
  );

  const latestCancel = useMemo(
    () => (cancelTarget && data ? data.reservations.find((r) => r.id === cancelTarget.id) ?? null : null),
    [cancelTarget, data]
  );
  const cancelConflictDiffs = useMemo(
    () =>
      cancelTarget && latestCancel && latestCancel.version !== cancelTarget.version
        ? describeReservationDiff(cancelTarget, latestCancel)
        : [],
    [cancelTarget, latestCancel]
  );

  const latestNoShow = useMemo(
    () => (noShowTarget && data ? data.reservations.find((r) => r.id === noShowTarget.id) ?? null : null),
    [noShowTarget, data]
  );
  const noShowConflictDiffs = useMemo(
    () =>
      noShowTarget && latestNoShow && latestNoShow.version !== noShowTarget.version
        ? describeReservationDiff(noShowTarget, latestNoShow)
        : [],
    [noShowTarget, latestNoShow]
  );

  const act = async (action: string, payload: Record<string, unknown>, ifMatch?: number) => {
    if (writesDisabled) return false;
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
      if (err instanceof ApiError && err.code === "RESERVATION_VERSION_CONFLICT") {
        setErrorMsg("This reservation was updated by another staff member. Refreshing latest details.");
        await load();
        return false;
      }
      setErrorMsg(err instanceof ApiError ? err.message : "Action failed.");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const openEdit = (b: ReservationItem) => {
    setEditing(b);
    setEditSize(b.party_size);
    setEditDate(data?.service_date || new Date(b.scheduled_start_utc).toISOString().slice(0, 10));
    setEditNotes(b.service_notes || "");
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
    if (!editing || !data || editingConflictDiffs.length > 0 || writesDisabled) return;
    setBusy(true);
    setEditErr(null);
    const targetDate = editDate || data.service_date;
    const iso = new Date(`${targetDate}T${editTime}:00+05:30`).toISOString();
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
            service_notes: editNotes.trim() || null,
          },
        }),
      });
      setEditing(null);
      setEditIdemKey(newIdempotencyKey("mod-bk"));
      await load();
    } catch (err) {
      if (err instanceof ApiError && err.code === "RESERVATION_VERSION_CONFLICT") {
        setEditErr("This reservation changed on another device. Review the latest details before saving.");
        await load();
      } else {
        setEditErr(err instanceof ApiError ? err.message : "Modification rejected; original preserved.");
      }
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
      localTimeIso={data?.now_utc || snapshot?.as_of_utc || null}
      shiftName={data?.shift_name || snapshot?.current_shift?.name || "Dinner"}
      syncState={syncState}
      lastSyncedAt={lastSyncedAt}
      onRetry={() => void load()}
      alerts={snapshot?.alerts || []}
      demoFeaturesEnabled={Boolean(snapshot?.demo_features_enabled)}
      pilotMode={snapshot?.outlet.pilot_mode}
      authRequired={authRequired}
      onDataChanged={() => void load()}
    >
      {!data && !errorMsg ? (
        <LoadingState label="Loading reservations…" />
      ) : (
        <div className="mx-auto w-full min-w-0 max-w-6xl space-y-4">
          <div className="flex w-full min-w-0 max-w-full flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <h1 className="text-xl font-bold text-tp-ink">Reservations</h1>
              <p className="text-xs text-tp-muted">
                {data?.service_date} · {data?.shift_name} · Manage bookings, reschedules, and timeline
              </p>
            </div>
            <div className="flex w-full min-w-0 max-w-full flex-wrap items-center gap-2">
              <div className="inline-flex max-w-full rounded-lg border border-tp-border bg-[#0f141b] p-0.5">
                <button
                  type="button"
                  onClick={() => setViewMode("list")}
                  aria-pressed={viewMode === "list"}
                  className={`inline-flex min-h-[34px] items-center gap-1 rounded-md px-2.5 py-2 text-xs font-semibold ${
                    viewMode === "list" ? "bg-[#a3ff52] text-[#090c10] font-semibold" : "text-tp-muted"
                  }`}
                >
                  <List className="h-3.5 w-3.5" aria-hidden="true" />
                  List
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("timeline")}
                  aria-pressed={viewMode === "timeline"}
                  className={`inline-flex min-h-[34px] items-center gap-1 rounded-md px-2.5 py-2 text-xs font-semibold ${
                    viewMode === "timeline" ? "bg-[#a3ff52] text-[#090c10] font-semibold" : "text-tp-muted"
                  }`}
                >
                  <GanttChartSquare className="h-3.5 w-3.5" aria-hidden="true" />
                  Timeline
                </button>
              </div>
              <ActionButton
                variant="secondary"
                className="max-w-full px-2.5 py-2 text-xs"
                icon={<Upload className="h-4 w-4" />}
                disabled={!snapshot || writesDisabled}
                onClick={() => setImportOpen(true)}
              >
                Import CSV
              </ActionButton>
              <ActionButton
                variant="secondary"
                className="max-w-full px-2.5 py-2 text-xs"
                icon={<ClipboardCheck className="h-4 w-4" />}
                disabled={!snapshot || authRequired}
                onClick={() => setEosOpen(true)}
              >
                End of Service
              </ActionButton>
              <ActionButton
                variant="primary"
                className="max-w-full px-2.5 py-2 text-xs"
                icon={<CalendarPlus className="h-4 w-4" />}
                disabled={!snapshot || writesDisabled}
                onClick={() => setNewOpen(true)}
              >
                New Reservation
              </ActionButton>
            </div>
          </div>

          <div className="flex w-full min-w-0 max-w-full flex-wrap items-center gap-2 rounded-card border border-tp-border bg-[#0f141b] p-3">
            <div className="relative min-w-0 w-full flex-1 sm:min-w-[180px]">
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
              className="min-h-[38px] w-full min-w-0 max-w-full rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-xs sm:w-auto"
            />
            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="min-h-[38px] w-full min-w-0 max-w-full rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-xs font-medium sm:w-auto"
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
              className="min-h-[38px] w-full min-w-0 max-w-full rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-xs font-medium sm:w-auto"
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
              className="min-h-[38px] w-full min-w-0 max-w-full rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-xs font-medium sm:w-auto"
            >
              <option value="">All sections</option>
              {(snapshot?.sections || []).map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>

          {syncState === "stale" && (
            <ErrorState
              title="Offline or stale sync"
              description="Reservations could not be refreshed. Actions are paused until connection returns."
              action={
                <ActionButton variant="secondary" size="sm" onClick={() => void load()}>
                  Retry sync
                </ActionButton>
              }
            />
          )}

          {errorMsg && syncState !== "stale" && (
            <ErrorState title="Could not update reservation" description={errorMsg} />
          )}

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
            <>
              {/* R8.3 Mobile Reservation Cards (<768px, zero horizontal scroll at 360px/390px) */}
              <div className="space-y-2.5 md:hidden">
                {rows.map((b) => {
                  const isLate = b.late_minutes >= lateGraceMinutes && b.status === "CONFIRMED";
                  const primaryLabel =
                    b.status === "CONFIRMED"
                      ? "Check In"
                      : b.status === "CHECKED_IN"
                        ? "Seat"
                        : b.status === "NEEDS_REVIEW"
                          ? "Edit"
                          : null;
                  return (
                    <div
                      key={b.id}
                      data-testid="mobile-reservation-card"
                      className="rounded-panel border border-tp-border bg-[#0f141b] p-3.5 shadow-subtle"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="truncate text-sm font-bold text-tp-ink">{b.guest_display_name}</p>
                          <p className="text-[11px] text-tp-muted">
                            {b.reference_code} · {b.party_size} guests · {b.local_time_label}
                          </p>
                          <p className="mt-0.5 text-[11px] font-medium text-tp-ink">
                            Table: {b.assigned_table_labels.join(" + ") || "Unassigned"} · {formatSourceLabel(b.source)}
                          </p>
                        </div>
                        <StatusBadge
                          tone={
                            b.status === "CHECKED_IN" || b.status === "COMPLETED"
                              ? "SUCCESS"
                              : b.status === "NEEDS_REVIEW"
                                ? "WARNING"
                                : b.status === "CANCELLED" || b.status === "NO_SHOW"
                                  ? "NEUTRAL"
                                  : isLate
                                    ? "DANGER"
                                    : "PURPLE"
                          }
                          label={isLate ? `Late (${b.late_minutes}m)` : b.status.replaceAll("_", " ")}
                          compact
                        />
                      </div>
                      <div className="mt-3 flex items-center gap-2">
                        {primaryLabel && (
                          <button
                            type="button"
                            disabled={writesDisabled}
                            onClick={() => {
                              if (b.status === "CONFIRMED") {
                                void act("check_in", { booking_id: b.id }, b.version);
                              } else if (b.status === "CHECKED_IN") {
                                void act("seat_booking", { booking_id: b.id }, b.version);
                              } else {
                                openEdit(b);
                              }
                            }}
                            className="inline-flex min-h-[44px] flex-1 items-center justify-center rounded-lg bg-[#a3ff52] px-3 text-xs font-semibold text-[#090c10] font-semibold disabled:opacity-50"
                          >
                            {primaryLabel}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setMobileMoreTarget(b)}
                          className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-tp-border bg-[#0f141b] px-4 text-xs font-semibold text-tp-ink"
                        >
                          More
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Desktop / Tablet Table (>=768px) */}
              <div className="hidden overflow-x-auto rounded-panel border border-tp-border bg-[#0f141b] shadow-subtle md:block">
                <table className="w-full text-left text-xs">
                <thead className="border-b border-tp-border bg-[#141b24]/80 text-tp-muted">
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
                                  : b.late_minutes >= lateGraceMinutes && b.status === "CONFIRMED"
                                    ? "DANGER"
                                    : "PURPLE"
                          }
                          label={
                            b.late_minutes >= lateGraceMinutes && b.status === "CONFIRMED"
                              ? `Late (${b.late_minutes}m)`
                              : b.status.replaceAll("_", " ")
                          }
                          compact
                        />
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          {(b.status === "CONFIRMED" || b.status === "NEEDS_REVIEW") && (
                            <ActionButton size="sm" disabled={writesDisabled} onClick={() => openEdit(b)}>
                              Edit
                            </ActionButton>
                          )}
                          {b.status === "CONFIRMED" && (
                            <ActionButton
                              size="sm"
                              disabled={writesDisabled}
                              onClick={() => void act("check_in", { booking_id: b.id }, b.version)}
                            >
                              Check In
                            </ActionButton>
                          )}
                          {(b.status === "CHECKED_IN" || b.status === "CONFIRMED") && (
                            <ActionButton
                              size="sm"
                              variant="primary"
                              disabled={writesDisabled}
                              onClick={() => void act("seat_booking", { booking_id: b.id }, b.version)}
                            >
                              Seat
                            </ActionButton>
                          )}
                          {b.status === "CONFIRMED" && b.late_minutes >= lateGraceMinutes && (
                            <ActionButton
                              size="sm"
                              variant="danger"
                              disabled={writesDisabled}
                              onClick={() => setNoShowTarget(b)}
                            >
                              Mark no-show
                            </ActionButton>
                          )}
                          {(b.status === "CONFIRMED" || b.status === "CHECKED_IN") && (
                            <ActionButton
                              size="sm"
                              variant="secondary"
                              className="text-rose-300"
                              disabled={writesDisabled}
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
            </>
          )}

          <BottomSheet
            open={Boolean(mobileMoreTarget)}
            title={mobileMoreTarget ? `${mobileMoreTarget.guest_display_name} · ${mobileMoreTarget.reference_code}` : "Actions"}
            onClose={() => setMobileMoreTarget(null)}
          >
            {mobileMoreTarget && (
              <div className="space-y-2 text-xs">
                <p className="text-tp-muted">
                  {mobileMoreTarget.party_size} guests · {mobileMoreTarget.local_time_label} · Table{" "}
                  {mobileMoreTarget.assigned_table_labels.join(" + ") || "Unassigned"} · v{mobileMoreTarget.version}
                </p>
                <div className="grid gap-2">
                  {(mobileMoreTarget.status === "CONFIRMED" || mobileMoreTarget.status === "NEEDS_REVIEW") && (
                    <ActionButton
                      className="min-h-[44px] w-full"
                      disabled={writesDisabled}
                      onClick={() => {
                        const target = mobileMoreTarget;
                        setMobileMoreTarget(null);
                        openEdit(target);
                      }}
                    >
                      Edit / Reschedule
                    </ActionButton>
                  )}
                  {(mobileMoreTarget.status === "CONFIRMED" || mobileMoreTarget.status === "CHECKED_IN") && (
                    <ActionButton
                      variant="primary"
                      className="min-h-[44px] w-full"
                      disabled={writesDisabled}
                      onClick={() => {
                        const target = mobileMoreTarget;
                        setMobileMoreTarget(null);
                        void act("seat_booking", { booking_id: target.id }, target.version);
                      }}
                    >
                      Seat Guest
                    </ActionButton>
                  )}
                  {mobileMoreTarget.status === "CHECKED_IN" && (
                    <ActionButton
                      variant="danger"
                      className="min-h-[44px] w-full"
                      disabled={writesDisabled}
                      onClick={() => {
                        const target = mobileMoreTarget;
                        setMobileMoreTarget(null);
                        void act("mark_arrived_left", { booking_id: target.id }, target.version);
                      }}
                    >
                      Mark Arrived &amp; Left
                    </ActionButton>
                  )}
                  {mobileMoreTarget.status === "CONFIRMED" && mobileMoreTarget.late_minutes >= lateGraceMinutes && (
                    <ActionButton
                      variant="danger"
                      className="min-h-[44px] w-full"
                      disabled={writesDisabled}
                      onClick={() => {
                        const target = mobileMoreTarget;
                        setMobileMoreTarget(null);
                        setNoShowTarget(target);
                      }}
                    >
                      Mark No-Show
                    </ActionButton>
                  )}
                  {(mobileMoreTarget.status === "CONFIRMED" || mobileMoreTarget.status === "CHECKED_IN") && (
                    <ActionButton
                      variant="secondary"
                      className="min-h-[44px] w-full text-rose-300"
                      disabled={writesDisabled}
                      onClick={() => {
                        const target = mobileMoreTarget;
                        setMobileMoreTarget(null);
                        setCancelTarget(target);
                      }}
                    >
                      Cancel Reservation
                    </ActionButton>
                  )}
                </div>
              </div>
            )}
          </BottomSheet>

          <ReservationImportModal
            open={importOpen}
            onClose={() => setImportOpen(false)}
            outletId={outletId}
            onImported={() => void load()}
          />
          <EndOfServiceModal
            open={eosOpen}
            onClose={() => setEosOpen(false)}
            outletId={outletId}
            role={snapshot?.actor_role}
            onClosed={() => void load()}
          />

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
                {editingConflictDiffs.length > 0 && (
                  <div
                    role="alert"
                    data-testid="reservation-conflict-banner"
                    className="space-y-2 rounded-lg border border-amber-400/45 bg-amber-500/12 p-3 text-xs text-amber-100"
                  >
                    <p className="font-semibold">This reservation changed on another device.</p>
                    <ul className="list-disc pl-4">
                      {editingConflictDiffs.map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                    <p>Review the latest details before continuing.</p>
                    {latestEditing && (
                      <ActionButton
                        size="sm"
                        variant="secondary"
                        onClick={() => openEdit(latestEditing)}
                      >
                        Review latest
                      </ActionButton>
                    )}
                  </div>
                )}
                {editErr && (
                  <div role="alert" className="rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-xs text-rose-200">
                    {editErr}
                  </div>
                )}
                <p className="text-xs text-tp-muted">
                  Reference: <strong>{editing.reference_code}</strong>. If the new time is unavailable, the original reservation is preserved.
                </p>
                <div className="grid grid-cols-3 gap-3">
                  <label className="block text-xs font-semibold text-tp-ink">
                    Date
                    <input
                      type="date"
                      value={editDate}
                      onChange={(e) => setEditDate(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-tp-border px-2.5 text-sm"
                    />
                  </label>
                  <label className="block text-xs font-semibold text-tp-ink">
                    Time (IST)
                    <input
                      type="time"
                      value={editTime}
                      onChange={(e) => setEditTime(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-tp-border px-2.5 text-sm"
                    />
                  </label>
                  <label className="block text-xs font-semibold text-tp-ink">
                    Party size
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={editSize}
                      onChange={(e) => setEditSize(Number(e.target.value))}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-tp-border px-2.5 text-sm"
                    />
                  </label>
                </div>
                <label className="block text-xs font-semibold text-tp-ink">
                  Service notes
                  <input
                    type="text"
                    value={editNotes}
                    onChange={(e) => setEditNotes(e.target.value)}
                    placeholder="Allergies, celebration, seating notes…"
                    className="mt-1 min-h-[40px] w-full rounded-lg border border-tp-border px-3 text-sm"
                  />
                </label>
                <div className="flex gap-2">
                  <ActionButton variant="secondary" className="flex-1" onClick={() => setEditing(null)}>
                    Keep original
                  </ActionButton>
                  <ActionButton
                    type="submit"
                    variant="primary"
                    className="flex-1"
                    disabled={writesDisabled || editingConflictDiffs.length > 0}
                    loading={busy}
                  >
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
            confirmLabel={cancelConflictDiffs.length > 0 ? "Review latest first" : "Cancel booking"}
            tone="danger"
            loading={busy || cancelConflictDiffs.length > 0}
            onConfirm={async () => {
              if (!cancelTarget || cancelConflictDiffs.length > 0) return;
              const ok = await act(
                "cancel_staff_booking",
                { booking_id: cancelTarget.id },
                cancelTarget.version
              );
              if (ok) setCancelTarget(null);
            }}
            onCancel={() => setCancelTarget(null)}
          >
            {cancelConflictDiffs.length > 0 && (
              <div
                role="alert"
                data-testid="cancel-conflict-banner"
                className="space-y-2 rounded-lg border border-amber-400/45 bg-amber-500/12 p-3 text-xs text-amber-100"
              >
                <p className="font-semibold">This reservation changed on another device.</p>
                <ul className="list-disc pl-4">
                  {cancelConflictDiffs.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
                {latestCancel && (
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    onClick={() => setCancelTarget(latestCancel)}
                  >
                    Review latest
                  </ActionButton>
                )}
              </div>
            )}
          </ConfirmationDialog>

          <ConfirmationDialog
            open={Boolean(noShowTarget)}
            title="Mark reservation as no-show?"
            description={
              noShowTarget
                ? `Release the protected table for ${noShowTarget.guest_display_name} (${noShowTarget.reference_code}) after ${noShowTarget.late_minutes} min late.`
                : ""
            }
            confirmLabel={noShowConflictDiffs.length > 0 ? "Review latest first" : "Confirm no-show"}
            tone="danger"
            loading={busy || noShowConflictDiffs.length > 0}
            onConfirm={async () => {
              if (!noShowTarget || noShowConflictDiffs.length > 0) return;
              const ok = await act(
                "mark_no_show",
                { booking_id: noShowTarget.id, reason: "Grace period elapsed" },
                noShowTarget.version
              );
              if (ok) setNoShowTarget(null);
            }}
            onCancel={() => setNoShowTarget(null)}
          >
            {noShowConflictDiffs.length > 0 && (
              <div
                role="alert"
                data-testid="noshow-conflict-banner"
                className="space-y-2 rounded-lg border border-amber-400/45 bg-amber-500/12 p-3 text-xs text-amber-100"
              >
                <p className="font-semibold">This reservation changed on another device.</p>
                <ul className="list-disc pl-4">
                  {noShowConflictDiffs.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
                {latestNoShow && (
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    onClick={() => setNoShowTarget(latestNoShow)}
                  >
                    Review latest
                  </ActionButton>
                )}
              </div>
            )}
          </ConfirmationDialog>
        </div>
      )}
    </ApplicationShell>
  );
}
