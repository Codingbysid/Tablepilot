"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import {
  CalendarPlus,
  ClipboardCheck,
  Plus,
  Search,
  UserPlus,
} from "lucide-react";
import { API_BASE, ApiError, apiFetch, formatIstTime, newIdempotencyKey } from "@/lib/api";
import {
  canOverrideQueuePriority,
  type CommandCentreData,
  type DisplacedParty,
  type FloorSnapshot,
  type PriorityViolationState,
  type Recommendation,
  type SelectedParty,
} from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { FloorCanvas } from "@/components/workspace/FloorCanvas";
import { PartyCard } from "@/components/workspace/PartyCard";
import { ContextPanel } from "@/components/workspace/ContextPanel";
import { ExternalConflictsBanner } from "@/components/workspace/ExternalConflictsBanner";
import { SearchCommand } from "@/components/workspace/SearchCommand";
import { EndOfServiceModal } from "@/components/workspace/EndOfServiceModal";
import {
  AddWalkInSheet,
  NewReservationSheet,
} from "@/components/workspace/QuickEntryModals";
import { KpiStatCard } from "@/components/workspace/ui/OpsPrimitives";
import { ActionButton } from "@/components/ui/ActionButton";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ConfirmationDialog } from "@/components/ui/ConfirmationDialog";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

export default function HostFloorPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [advice, setAdvice] = useState<{ key: string; data: Recommendation } | null>(null);
  const [selectedTableId, setSelectedTableId] = useState<string | null>(null);
  const [selectedPartyRef, setSelectedPartyRef] = useState<{
    kind: "booking" | "queue";
    id: string;
  } | null>(null);
  const [leftTab, setLeftTab] = useState<"arrivals" | "waiting" | "issues">("arrivals");
  const [mobileHostTab, setMobileHostTab] = useState<"floor" | "queue" | "alerts">("floor");
  const [isMobileHost, setIsMobileHost] = useState(false);
  const [railQuery, setRailQuery] = useState("");
  const [offsetMin, setOffsetMin] = useState(0);
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);

  const [searchOpen, setSearchOpen] = useState(false);
  const [walkInOpen, setWalkInOpen] = useState(false);
  const [newResOpen, setNewResOpen] = useState(false);
  const [eosOpen, setEosOpen] = useState(false);
  const [commandCentre, setCommandCentre] = useState<CommandCentreData | null>(null);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const [priorityOverride, setPriorityOverride] = useState<PriorityViolationState | null>(null);
  const [overrideReason, setOverrideReason] = useState("");
  const [priorityBlocked, setPriorityBlocked] = useState<PriorityViolationState | null>(null);

  const reqSeqRef = useRef(0);
  const snapshotRef = useRef<FloorSnapshot | null>(null);
  const selectedPartySelRef = useRef<{ kind: "booking" | "queue"; id: string } | null>(null);

  const transportOpen = useRef(false);

  const loadFloor = useCallback(async () => {
    const seq = ++reqSeqRef.current;
    try {
      const fl = await apiFetch<FloorSnapshot>(
        `/outlets/${outletId}/floor?at_offset_minutes=${offsetMin}`
      );
      if (seq !== reqSeqRef.current) return;
      snapshotRef.current = fl.data;
      setSnapshot(fl.data);
      setAuthRequired(false);
      setErrorMsg(null);
      setLastSyncedAt(fl.data.as_of_utc || null);
      setSyncState(transportOpen.current ? "live" : "polling");
      setRefreshTick((t) => t + 1);
      apiFetch<CommandCentreData>(`/outlets/${outletId}/command-centre`)
        .then((cc) => {
          if (seq === reqSeqRef.current) setCommandCentre(cc.data);
        })
        .catch(() => undefined);
    } catch (err) {
      if (seq !== reqSeqRef.current) return;
      setSyncState("stale");
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setSnapshot(null);
        setAdvice(null);
        setErrorMsg("Staff sign-in required.");
        return;
      }
      setErrorMsg(err instanceof ApiError ? err.message : "Failed to load floor snapshot.");
    }
  }, [outletId, offsetMin]);

  useEffect(() => {
    void loadFloor();
  }, [loadFloor]);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 767px)");
    const sync = () => setIsMobileHost(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    const onOffline = () => {
      setSyncState("stale");
      setErrorMsg("Connection lost. Operational writes are paused until the floor snapshot is refreshed.");
    };
    const onOnline = () => {
      void loadFloor();
    };
    window.addEventListener("offline", onOffline);
    window.addEventListener("online", onOnline);
    return () => {
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("online", onOnline);
    };
  }, [loadFloor]);

  const selectedParty: SelectedParty | null = useMemo(() => {
    if (!selectedPartyRef || !snapshot) return null;
    if (selectedPartyRef.kind === "booking") {
      const b = snapshot.bookings.find((item) => item.id === selectedPartyRef.id);
      return b ? { kind: "booking", item: b } : null;
    }
    const q = snapshot.queue.find((item) => item.id === selectedPartyRef.id);
    return q ? { kind: "queue", item: q } : null;
  }, [selectedPartyRef, snapshot]);

  // Only render advice for this selection and this exact committed snapshot.
  const partyKind = selectedParty?.kind;
  const partyId = selectedParty?.item.id;
  const revision = snapshot?.revision;
  const adviceKey = JSON.stringify([outletId, revision, partyKind, partyId, offsetMin, snapshot?.as_of_utc]);
  const recClockMs = snapshot?.as_of_utc
    ? new Date(snapshot.as_of_utc).getTime()
    : Number.NaN;
  const recExpired =
    Boolean(advice?.data.valid_until) &&
    Number.isFinite(recClockMs) &&
    new Date(advice!.data.valid_until as string).getTime() <= recClockMs;
  const rec =
    !offsetMin && syncState !== "stale" && advice?.key === adviceKey && !recExpired ? advice.data : null;
  useEffect(() => {
    if (revision === undefined || authRequired || offsetMin) return;
    const controller = new AbortController();
    const qs = new URLSearchParams();
    if (partyId && partyKind) qs.set(partyKind === "queue" ? "queue_entry_id" : "booking_id", partyId);
    const path = `/outlets/${outletId}/recommendations${qs.size ? "?" + qs : ""}`;
    void apiFetch<Recommendation>(path, { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) {
        setAdvice(data.revision === revision ? { key: adviceKey, data } : null);
      }
    }).catch(() => {
      if (!controller.signal.aborted) setAdvice(null);
    });
    return () => controller.abort();
  }, [adviceKey, authRequired, offsetMin, outletId, partyId, partyKind, revision]);

  // Keep SSE transport separate from snapshot freshness; release cleanly on unmount
  useEffect(() => {
    if (authRequired) return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_BASE}/outlets/${outletId}/events`, {
        withCredentials: true,
      });
      es.onopen = () => {
        transportOpen.current = true;
        void loadFloor();
      };
      es.onmessage = () => {
        transportOpen.current = true;
        void loadFloor();
      };
      es.onerror = () => {
        transportOpen.current = false;
        setSyncState((prev) => (prev === "stale" ? "stale" : "polling"));
      };
    } catch {
      setSyncState("polling");
    }
    const poll = window.setInterval(() => {
      void loadFloor();
    }, 10000);
    return () => {
      transportOpen.current = false;
      if (es) es.close();
      window.clearInterval(poll);
    };
  }, [outletId, loadFloor, authRequired]);

  const floorLocked = authRequired || syncState === "stale" || !snapshot ||
    offsetMin !== 0 || snapshot.read_only_forecast || snapshot.outlet.id !== outletId;
  const writesDisabled = busy || floorLocked;

  // Cmd/Ctrl+K shortcut for global search; W shortcut for Add Walk-in (ignoring form inputs)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
        return;
      }
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (!writesDisabled && !e.metaKey && !e.ctrlKey && !e.altKey && e.key.toLowerCase() === "w") {
        setWalkInOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [writesDisabled]);

  const runAction = async (
    action: string,
    payload: Record<string, unknown>,
    ifMatch?: number
  ): Promise<{ ok: boolean; error?: ApiError }> => {
    if (writesDisabled) return { ok: false };
    setBusy(true);
    setErrorMsg(null);
    setActionMsg(null);
    setPriorityBlocked(null);
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(action),
        ifMatch,
        body: JSON.stringify({ action, payload }),
      });
      setActionMsg(`Completed: ${action.replaceAll("_", " ")}`);
      await loadFloor();
      return { ok: true };
    } catch (err) {
      if (err instanceof ApiError && err.code === "QUEUE_PRIORITY_VIOLATION") {
        const displacedParties = Array.isArray(err.details?.displaced_parties)
          ? (err.details.displaced_parties as DisplacedParty[])
          : [];
        const tableLabels = Array.isArray(err.details?.table_labels)
          ? (err.details.table_labels as string[])
          : [];
        const violation: PriorityViolationState = {
          action,
          payload,
          ifMatch,
          tableLabels,
          displacedParties,
          message: err.message,
        };
        if (canOverrideQueuePriority(snapshot?.actor_role)) {
          setOverrideReason("");
          setPriorityOverride(violation);
          setPriorityBlocked(null);
        } else {
          setPriorityOverride(null);
          setPriorityBlocked(violation);
        }
        return { ok: false, error: err };
      }
      const apiErr = err instanceof ApiError ? err : undefined;
      setErrorMsg(apiErr ? apiErr.message : "Action could not be completed.");
      return { ok: false, error: apiErr };
    } finally {
      setBusy(false);
    }
  };

  // Summary metrics derived solely from authoritative snapshot (never invented zeros)
  const metrics = useMemo(() => {
    if (!snapshot) return null;
    const totalTables = snapshot.tables.length;
    const occupiedTables = snapshot.tables.filter((t) => t.physical_state === "OCCUPIED").length;
    const visits = new Map<string, number>();
    for (const { session } of snapshot.tables) {
      if (!session || session.departed_at || session.meal_stage === "CLEANING") continue;
      visits.set(session.visit_id ?? session.id, session.party_size);
    }
    const seatedCovers = [...visits.values()].reduce((sum, size) => sum + size, 0);
    const totalSeats = snapshot.tables.reduce((sum, t) => sum + t.seats, 0);
    const waitingParties = snapshot.queue.filter(
      (q) => q.state === "WAITING" || q.state === "OFFERED"
    ).length;
    const nowMs = new Date(snapshot.as_of_utc).getTime();
    const upcoming30 = snapshot.bookings.filter((b) => {
      if (b.status !== "CONFIRMED" && b.status !== "CHECKED_IN") return false;
      const diffMin = (new Date(b.scheduled_start_utc).getTime() - nowMs) / 60000;
      return diffMin >= -15 && diffMin <= 30;
    }).length;
    const needsAttention = snapshot.tables.filter(
      (t) =>
        t.physical_state === "CLEANING" ||
        t.physical_state === "CLOSED" ||
        Boolean(t.session?.overrun_flagged)
    ).length;
    const delayedReservations = snapshot.bookings.filter(
      (b) => (b.status === "CONFIRMED" || b.status === "CHECKED_IN") && (b.late_minutes ?? 0) > 0
    ).length;
    const cleaningTables = snapshot.tables.filter((t) => t.physical_state === "CLEANING").length;
    const selectedQueueWait =
      selectedParty?.kind === "queue"
        ? snapshot.queue.find((q) => q.id === selectedParty.item.id)
        : null;
    const estWait = selectedQueueWait
      ? selectedQueueWait.current_status === "READY_NOW"
        ? `Party of ${selectedQueueWait.party_size}: ready now`
        : selectedQueueWait.wait_low_minutes != null && selectedQueueWait.wait_high_minutes != null
          ? `Party of ${selectedQueueWait.party_size}: ${selectedQueueWait.wait_low_minutes}–${selectedQueueWait.wait_high_minutes}m`
          : `Party of ${selectedQueueWait.party_size}: checking`
      : "Select a party";
    return {
      totalTables,
      occupiedTables,
      seatedCovers,
      totalSeats,
      waitingParties,
      upcoming30,
      needsAttention,
      delayedReservations,
      cleaningTables,
      estWait,
    };
  }, [snapshot, selectedParty]);

  const rq = railQuery.trim().toLowerCase();
  const filteredBookings = useMemo(
    () =>
      (snapshot?.bookings || []).filter(
        (b) =>
          !rq ||
          b.guest_display_name.toLowerCase().includes(rq) ||
          b.reference_code.toLowerCase().includes(rq)
      ),
    [snapshot?.bookings, rq]
  );
  const filteredQueue = useMemo(
    () =>
      (snapshot?.queue || []).filter(
        (q) =>
          !rq ||
          q.guest_display_name.toLowerCase().includes(rq) ||
          q.reference_code.toLowerCase().includes(rq)
      ),
    [snapshot?.queue, rq]
  );

  const selectedTable = snapshot?.tables.find((t) => t.id === selectedTableId) || null;
  const selectTable = (tableId: string) => {
    const liveSnapshot = snapshotRef.current ?? snapshot;
    const livePartyRef = selectedPartySelRef.current ?? selectedPartyRef;
    const liveQueueParty =
      livePartyRef?.kind === "queue"
        ? liveSnapshot?.queue.find((item) => item.id === livePartyRef.id)
        : null;
    const keepWaitingQueue = liveQueueParty?.state === "WAITING";
    const clickedTable = liveSnapshot?.tables.find((t) => t.id === tableId);
    const isTargetable =
      clickedTable?.physical_state === "READY" && !clickedTable.session;
    const isResetting = clickedTable?.physical_state === "CLEANING";
    if (!(keepWaitingQueue && (isTargetable || isResetting))) {
      selectedPartySelRef.current = null;
      setSelectedPartyRef(null);
      setPriorityBlocked(null);
    }
    setSelectedTableId(tableId);
    if (typeof window !== "undefined" && window.innerWidth < 1280) {
      setMobileDrawerOpen(true);
    }
  };

  const selectParty = (party: SelectedParty) => {
    const nextRef = { kind: party.kind, id: party.item.id };
    selectedPartySelRef.current = nextRef;
    setSelectedPartyRef(nextRef);
    setPriorityBlocked(null);
    if (party.kind === "booking" && party.item.assigned_table_ids?.[0]) {
      setSelectedTableId(party.item.assigned_table_ids[0]);
    } else if (party.kind === "queue" && party.item.offer?.table_ids?.[0]) {
      setSelectedTableId(party.item.offer.table_ids[0]);
    } else {
      setSelectedTableId(null);
    }
    if (typeof window !== "undefined" && window.innerWidth < 1280) {
      setMobileDrawerOpen(true);
    }
  };

  const clearSelection = () => {
    selectedPartySelRef.current = null;
    setSelectedPartyRef(null);
    setSelectedTableId(null);
    setPriorityBlocked(null);
    setMobileDrawerOpen(false);
  };

  const defaultServiceDate =
    snapshot?.current_shift?.service_date || new Date().toISOString().slice(0, 10);

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Live Floor"}
      organizationName={snapshot?.organization_name}
      role={snapshot?.actor_role}
      localTimeIso={snapshot?.as_of_utc || null}
      shiftName={snapshot?.current_shift?.name || "Dinner"}
      offsetMinutes={offsetMin}
      onOffsetChange={setOffsetMin}
      syncState={syncState}
      lastSyncedAt={lastSyncedAt}
      onRetry={() => void loadFloor()}
      alerts={snapshot?.alerts || []}
      demoFeaturesEnabled={Boolean(snapshot?.demo_features_enabled)}
      pilotMode={snapshot?.outlet.pilot_mode}
      authRequired={authRequired}
      onOpenSearch={() => setSearchOpen(true)}
      onDataChanged={() => void loadFloor()}
      fullBleed
    >
      {!snapshot && !errorMsg ? (
        <LoadingState label="Loading live floor…" />
      ) : (
        <div className="flex flex-1 flex-col gap-3 p-3 sm:p-4">
          {/* Operational 5-Card KPI Strip & Primary Actions */}
          <div className="flex flex-col gap-2.5 xl:flex-row xl:items-stretch">
            <div className="grid flex-1 grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
              <KpiStatCard
                label="Occupied tables"
                value={metrics ? metrics.occupiedTables : "—"}
                denominator={metrics ? metrics.totalTables : undefined}
                sublabel={
                  metrics
                    ? `${metrics.cleaningTables} cleaning`
                    : "Loading…"
                }
                accent="occupied"
              />
              <KpiStatCard
                label="Seated covers"
                value={metrics ? metrics.seatedCovers : "—"}
                denominator={metrics ? metrics.totalSeats : undefined}
                sublabel={
                  metrics && metrics.totalSeats > 0
                    ? `${Math.round((metrics.seatedCovers / metrics.totalSeats) * 100)}% seats`
                    : "Capacity"
                }
                accent="ready"
              />
              <KpiStatCard
                label="Walk-in queue"
                value={metrics ? metrics.waitingParties : "—"}
                sublabel={metrics ? `Wait: ${metrics.estWait}` : "No selection"}
                accent={metrics && metrics.waitingParties > 0 ? "cleaning" : "neutral"}
              />
              <KpiStatCard
                label="Next 30 min"
                value={metrics ? metrics.upcoming30 : "—"}
                sublabel={
                  metrics
                    ? `${metrics.delayedReservations} delayed`
                    : "Upcoming arrivals"
                }
                accent={metrics && metrics.delayedReservations > 0 ? "protected" : "neutral"}
              />
              <KpiStatCard
                label="Needs attention"
                value={metrics ? metrics.needsAttention : "—"}
                sublabel={
                  metrics
                    ? metrics.needsAttention > 0
                      ? "Active overruns / alerts"
                      : "All clear"
                    : "Checking…"
                }
                accent={metrics && metrics.needsAttention > 0 ? "danger" : "ready"}
              />
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-2 xl:flex-col xl:items-stretch xl:justify-center">
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  variant="primary"
                  size="md"
                  disabled={writesDisabled}
                  icon={<UserPlus className="h-4 w-4" aria-hidden="true" />}
                  onClick={() => setWalkInOpen(true)}
                >
                  Add Walk-in
                </ActionButton>
                <ActionButton
                  variant="secondary"
                  size="md"
                  disabled={writesDisabled}
                  icon={<CalendarPlus className="h-4 w-4" aria-hidden="true" />}
                  onClick={() => setNewResOpen(true)}
                >
                  New Reservation
                </ActionButton>
              </div>
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  variant="secondary"
                  size="sm"
                  icon={<ClipboardCheck className="h-3.5 w-3.5" aria-hidden="true" />}
                  disabled={!snapshot || authRequired}
                  onClick={() => setEosOpen(true)}
                >
                  End of Service
                </ActionButton>
                <ActionButton
                  variant="secondary"
                  size="sm"
                  icon={<Search className="h-3.5 w-3.5" aria-hidden="true" />}
                  onClick={() => setSearchOpen(true)}
                >
                  Search
                </ActionButton>
              </div>
            </div>
          </div>

          {syncState === "stale" && (
            <ErrorState
              title="Offline or stale sync"
              description="Authoritative floor data could not be refreshed. Updates are paused until connection returns."
              action={
                <ActionButton variant="secondary" size="sm" onClick={() => void loadFloor()}>
                  Retry sync
                </ActionButton>
              }
            />
          )}

          {errorMsg && syncState !== "stale" && !authRequired && (
            <ErrorState title="Action blocked" description={errorMsg} />
          )}

          {actionMsg && (
            <div
              role="status"
              className="rounded-lg border border-[#a3ff52]/35 bg-[#a3ff52]/10 px-3 py-2 text-xs font-medium text-[#a3ff52]"
            >
              {actionMsg}
            </div>
          )}

          <ExternalConflictsBanner
            outletId={outletId}
            refreshKey={refreshTick}
            onResolved={() => void loadFloor()}
          />

          <div
            role="tablist"
            aria-label="Host workspace"
            data-testid="host-mobile-tabs"
            className="grid grid-cols-3 gap-1 rounded-panel border border-white/10 bg-[#0f141b] p-1 md:hidden"
          >
            {(
              [
                ["floor", "Floor"],
                ["queue", "Queue"],
                ["alerts", "Alerts"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                type="button"
                aria-selected={mobileHostTab === key}
                data-testid={`host-mobile-tab-${key}`}
                onClick={() => {
                  setMobileHostTab(key);
                  if (key === "alerts") setLeftTab("issues");
                  if (key === "queue") setLeftTab("waiting");
                }}
                className={`min-h-[44px] rounded-lg px-2 text-sm font-semibold ${
                  mobileHostTab === key
                    ? "bg-[#a3ff52]/15 text-[#a3ff52]"
                    : "text-slate-400 hover:bg-white/[0.05] hover:text-slate-100"
                }`}
              >
                {label}
                {key === "alerts" && snapshot ? ` (${snapshot.alerts.length})` : ""}
                {key === "queue" && snapshot ? ` (${snapshot.queue.length})` : ""}
              </button>
            ))}
          </div>

          {/* Three-Panel Operational Workspace */}
          <div className="grid flex-1 gap-3 lg:grid-cols-[290px_minmax(0,1fr)] xl:grid-cols-[300px_minmax(0,1fr)_330px]">
            {/* Left Panel: Arrivals, Waiting, Issues */}
            <aside
              aria-label="Arrivals, waitlist, and issues"
              className={`flex max-h-[calc(100vh-280px)] flex-col rounded-panel border border-white/10 bg-[#0f141b] shadow-subtle md:max-h-[420px] lg:max-h-[calc(100vh-220px)] ${
                isMobileHost && mobileHostTab === "floor" ? "hidden" : "flex"
              }`}
            >
              <div
                role="tablist"
                aria-label="Guest lists"
                className={`grid grid-cols-3 border-b border-white/10 p-1 ${
                  mobileHostTab === "alerts" ? "hidden md:grid" : "grid"
                }`}
              >
                {(
                  [
                    ["arrivals", "Arrivals", snapshot?.bookings.length ?? 0],
                    ["waiting", "Waiting", snapshot?.queue.length ?? 0],
                    ["issues", "Issues", snapshot?.alerts.length ?? 0],
                  ] as const
                ).map(([key, label, count]) => (
                  <button
                    key={key}
                    role="tab"
                    type="button"
                    aria-selected={leftTab === key}
                    onClick={() => setLeftTab(key)}
                    className={`min-h-[34px] rounded-lg px-2 text-xs font-semibold transition ${
                      leftTab === key
                        ? "bg-[#a3ff52]/15 text-[#a3ff52]"
                        : "text-slate-400 hover:bg-white/[0.05] hover:text-slate-100"
                    }`}
                  >
                    {label} ({snapshot ? count : "—"})
                  </button>
                ))}
              </div>

                {leftTab !== "issues" && mobileHostTab !== "alerts" && (
                <div className="border-b border-white/10 p-2">
                  <div className="relative">
                    <Search
                      className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
                      aria-hidden="true"
                    />
                    <input
                      type="search"
                      value={railQuery}
                      onChange={(e) => setRailQuery(e.target.value)}
                      placeholder="Filter name or ref…"
                      aria-label="Filter guest list"
                      className="min-h-[34px] w-full rounded-lg border border-white/10 bg-[#090c10] pl-8 pr-2.5 text-xs text-slate-100 placeholder:text-slate-500"
                    />
                  </div>
                </div>
              )}

              <div className="flex-1 space-y-2 overflow-y-auto p-2.5">
                {leftTab === "arrivals" &&
                  (filteredBookings.length === 0 ? (
                    <EmptyState
                      title="No reservations"
                      description="Upcoming confirmed reservations will appear here."
                    />
                  ) : (
                    filteredBookings.map((b) => (
                      <PartyCard
                        key={b.id}
                        kind="booking"
                        booking={b}
                        selected={selectedParty?.kind === "booking" && selectedParty.item.id === b.id}
                        onSelect={() => selectParty({ kind: "booking", item: b })}
                      />
                    ))
                  ))}

                {leftTab === "waiting" &&
                  (filteredQueue.length === 0 ? (
                    <EmptyState
                      title="Waitlist is clear"
                      description="No walk-in parties are waiting right now."
                      action={
                        <ActionButton
                          size="sm"
                          variant="primary"
                          icon={<Plus className="h-3.5 w-3.5" />}
                          disabled={writesDisabled}
                          onClick={() => setWalkInOpen(true)}
                        >
                          Add Walk-in
                        </ActionButton>
                      }
                    />
                  ) : (
                    filteredQueue.map((q) => (
                      <PartyCard
                        key={q.id}
                        kind="queue"
                        queueEntry={q}
                        selected={selectedParty?.kind === "queue" && selectedParty.item.id === q.id}
                        onSelect={() => selectParty({ kind: "queue", item: q })}
                      />
                    ))
                  ))}

                {leftTab === "issues" && (
                  <div className="space-y-2">
                    {commandCentre && commandCentre.recommendations.length > 0 && (
                      <div className="space-y-2" data-testid="reassignment-proposals-list">
                        <p className="text-[10px] font-bold uppercase tracking-wide text-violet-300">
                          Reassignment Proposals ({commandCentre.recommendations.length})
                        </p>
                        {commandCentre.recommendations.map((rec) => {
                          const canApprove =
                            rec.proposed_moves.length <= 1 ||
                            snapshot?.actor_role === "manager" ||
                            snapshot?.actor_role === "owner";
                          return (
                            <div
                              key={rec.id}
                              data-testid={`reassignment-card-${rec.id}`}
                              className="rounded-card border border-violet-400/35 bg-violet-500/10 p-2.5 text-xs text-slate-100"
                            >
                              <div className="flex items-center justify-between gap-1">
                                <span className="font-bold text-violet-200">
                                  {rec.risk_level} · <span className="text-[#a3ff52]">-{rec.estimated_delay_reduction_minutes}m</span>
                                </span>
                                <span className="rounded border border-white/10 bg-[#090c10] px-1.5 py-0.5 text-[9px] font-semibold text-slate-300">
                                  {rec.evidence_mode === "EMPIRICAL_SURVIVAL" ? "Empirical" : "Rules"}
                                </span>
                              </div>
                              <p className="mt-1 text-slate-300">{rec.explanation}</p>
                              <div className="mt-2 flex flex-wrap gap-1.5">
                                <ActionButton
                                  size="sm"
                                  variant="primary"
                                  disabled={writesDisabled || !canApprove}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      await apiFetch(`/outlets/${outletId}/reassignments/${rec.id}/apply`, {
                                        method: "POST",
                                        idempotencyKey: newIdempotencyKey("reassign"),
                                        body: JSON.stringify({ note: "Approved from Command Centre" }),
                                      });
                                      setActionMsg("Reassignment applied atomically.");
                                      await loadFloor();
                                    } catch (err) {
                                      setErrorMsg(err instanceof ApiError ? err.message : "Could not apply reassignment.");
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  Approve Reassignment
                                </ActionButton>
                                <ActionButton
                                  size="sm"
                                  variant="secondary"
                                  disabled={writesDisabled}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      await apiFetch(`/outlets/${outletId}/reassignments/${rec.id}/dismiss`, {
                                        method: "POST",
                                        body: JSON.stringify({ reason: "Dismissed by host/manager" }),
                                      });
                                      await loadFloor();
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  Dismiss
                                </ActionButton>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {commandCentre && commandCentre.alerts.length > 0 && (
                      <div className="space-y-2" data-testid="smart-alerts-list">
                        {commandCentre.alerts.map((sa) => (
                          <div
                            key={sa.alert_key}
                            data-testid={`smart-alert-${sa.state.toLowerCase()}`}
                            className={`rounded-card border p-2.5 text-xs ${
                              sa.severity === "critical"
                                ? "border-rose-400/35 bg-rose-500/12 text-rose-100"
                                : "border-amber-400/35 bg-amber-500/12 text-amber-100"
                            }`}
                          >
                            <div className="flex items-start justify-between gap-2">
                              <p className="font-semibold">{sa.title}</p>
                              <span className="shrink-0 rounded border border-white/15 bg-[#090c10]/70 px-1.5 py-0.5 text-[9px] font-bold">
                                {sa.state === "OPEN" ? "ACTIVE" : `${sa.state} · ACTIVE`}
                              </span>
                            </div>
                            <p className="mt-0.5 text-slate-300">{sa.message}</p>
                            {sa.state !== "OPEN" && (
                              <p className="mt-1 text-[10px] font-medium text-amber-300">
                                Issue active — not resolved
                              </p>
                            )}
                            <div className="mt-2 flex gap-1.5">
                              {sa.state !== "ACKNOWLEDGED" && (
                                <button
                                  type="button"
                                  onClick={async () => {
                                    await apiFetch(`/outlets/${outletId}/alerts/${encodeURIComponent(sa.alert_key)}/state`, {
                                      method: "POST",
                                      body: JSON.stringify({ action: "acknowledge" }),
                                    });
                                    await loadFloor();
                                  }}
                                  className="rounded border border-white/20 bg-[#090c10]/70 px-2 py-0.5 text-[10px] font-semibold text-slate-100 hover:bg-white/10"
                                >
                                  Acknowledge
                                </button>
                              )}
                              {!sa.is_snoozed && (
                                <button
                                  type="button"
                                  onClick={async () => {
                                    await apiFetch(`/outlets/${outletId}/alerts/${encodeURIComponent(sa.alert_key)}/state`, {
                                      method: "POST",
                                      body: JSON.stringify({ action: "snooze", snooze_minutes: 10 }),
                                    });
                                    await loadFloor();
                                  }}
                                  className="rounded border border-white/20 bg-[#090c10]/70 px-2 py-0.5 text-[10px] font-semibold text-slate-100 hover:bg-white/10"
                                >
                                  Snooze 10m
                                </button>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}

                    {(snapshot?.alerts.length || 0) === 0 &&
                    (commandCentre?.alerts.length || 0) === 0 &&
                    (commandCentre?.recommendations.length || 0) === 0 ? (
                      <EmptyState
                        title="All clear"
                        description="No active service issues or overruns."
                      />
                    ) : (
                      snapshot?.alerts.map((a, idx) => (
                        <div
                          key={idx}
                          className={`rounded-card border p-2.5 text-xs ${
                            a.severity === "high"
                              ? "border-rose-400/35 bg-rose-500/12 text-rose-100"
                              : "border-amber-400/35 bg-amber-500/12 text-amber-100"
                          }`}
                        >
                          <p className="font-semibold">{a.title || a.table_label || "Alert"}</p>
                          <p className="mt-0.5 text-slate-300">{a.message}</p>
                          {a.recommended_action && (
                            <p className="mt-1 font-medium text-[#a3ff52]">Next: {a.recommended_action}</p>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </aside>

            {/* Centre Panel: Interactive Floor Canvas */}
            {(!isMobileHost || mobileHostTab === "floor") && (
            <section className="min-w-0">
              <FloorCanvas
                sections={snapshot?.sections || []}
                tables={snapshot?.tables || []}
                selectedTableId={selectedTableId}
                recommendedTableIds={
                  selectedParty ? rec?.compatible_table_ids || rec?.candidate_table_ids || [] : []
                }
                dimIncompatible={Boolean(selectedParty?.kind === "queue")}
                onSelectTable={selectTable}
                readOnlyNotice={
                  snapshot?.read_only_forecast
                    ? `Previewing upcoming commitments (+${offsetMin}m). Seating actions are paused until you return to live view.`
                    : null
                }
              />
            </section>
            )}

            {/* Right Panel: Contextual Actions (Desktop XL+) */}
            <aside
              aria-label="Contextual actions"
              className="hidden flex-col rounded-panel border border-white/10 bg-[#0f141b] p-4 shadow-subtle xl:flex"
            >
              <ContextPanel
                selectedTable={selectedTable}
                selectedParty={selectedParty}
                tables={snapshot?.tables || []}
                combinations={snapshot?.combinations || []}
                alerts={snapshot?.alerts || []}
                recommendation={rec}
                role={snapshot?.actor_role || "host"}
                writesDisabled={writesDisabled}
                busy={busy}
                lateGraceMinutes={snapshot?.policy?.late_grace_minutes ?? 10}
                priorityBlocked={priorityBlocked}
                onClearSelection={clearSelection}
                onSelectTable={selectTable}
                onRunAction={runAction}
              />
            </aside>
          </div>
        </div>
      )}

      {/* Tablet / Mobile contextual drawer */}
      <div className="xl:hidden">
        <BottomSheet
          open={mobileDrawerOpen && Boolean(selectedParty || selectedTable)}
          title={
            selectedParty
              ? selectedParty.kind === "booking"
                ? selectedParty.item.guest_display_name
                : selectedParty.item.guest_display_name
              : selectedTable
                ? `Table ${selectedTable.label}`
                : "Details"
          }
          onClose={() => setMobileDrawerOpen(false)}
        >
          <ContextPanel
            selectedTable={selectedTable}
            selectedParty={selectedParty}
            tables={snapshot?.tables || []}
            combinations={snapshot?.combinations || []}
            alerts={snapshot?.alerts || []}
            recommendation={rec}
            role={snapshot?.actor_role || "host"}
            writesDisabled={writesDisabled}
            busy={busy}
            lateGraceMinutes={snapshot?.policy?.late_grace_minutes ?? 10}
            priorityBlocked={priorityBlocked}
            onClearSelection={clearSelection}
            onSelectTable={selectTable}
            onRunAction={runAction}
          />
        </BottomSheet>
      </div>

      <SearchCommand
        open={searchOpen}
        onClose={() => setSearchOpen(false)}
        tables={snapshot?.tables || []}
        bookings={snapshot?.bookings || []}
        queue={snapshot?.queue || []}
        onSelectTable={selectTable}
        onSelectBooking={(b) => selectParty({ kind: "booking", item: b })}
        onSelectQueue={(q) => selectParty({ kind: "queue", item: q })}
      />

      {snapshot && !floorLocked && (
        <>
          <AddWalkInSheet
            open={walkInOpen}
            onClose={() => setWalkInOpen(false)}
            outletId={outletId}
            outletSlug={snapshot.outlet.slug}
            sections={snapshot.sections}
            role={snapshot.actor_role}
            onPriorityViolation={(violation) => {
              setOverrideReason("");
              setPriorityOverride(violation);
            }}
            onCreated={() => void loadFloor()}
          />
          <NewReservationSheet
            open={newResOpen}
            onClose={() => setNewResOpen(false)}
            outletId={outletId}
            defaultDate={defaultServiceDate}
            onCreated={() => void loadFloor()}
          />
        </>
      )}

      <EndOfServiceModal
        open={eosOpen}
        onClose={() => setEosOpen(false)}
        outletId={outletId}
        role={snapshot?.actor_role}
        onClosed={() => void loadFloor()}
      />
      <ConfirmationDialog
        open={Boolean(priorityOverride)}
        testId="priority-override-dialog"
        title="Authorise Queue Priority Override"
        description={
          priorityOverride
            ? `Seating or offering ${priorityOverride.tableLabels.join(" + ") || "this table"} displaces an earlier compatible waiting party.`
            : ""
        }
        confirmLabel="Confirm override"
        tone="warning"
        loading={busy}
        confirmDisabled={busy || !overrideReason.trim()}
        onConfirm={async () => {
          if (!priorityOverride || !overrideReason.trim()) return;
          const prompt = priorityOverride;
          const res = await runAction(
            prompt.action,
            {
              ...prompt.payload,
              override_priority: true,
              override_reason: overrideReason.trim(),
            },
            prompt.ifMatch
          );
          if (res.ok) {
            setPriorityOverride(null);
            setOverrideReason("");
            prompt.onSuccess?.();
          }
        }}
        onCancel={() => {
          setPriorityOverride(null);
          setOverrideReason("");
        }}
      >
        {priorityOverride && (
          <div className="space-y-3 text-xs text-slate-200">
            <div className="rounded-lg border border-amber-400/35 bg-amber-500/12 p-3">
              <p className="font-semibold text-amber-200">
                Displaced earlier waiting {priorityOverride.displacedParties.length === 1 ? "party" : "parties"}
              </p>
              <ul className="mt-1.5 space-y-1 text-amber-100">
                {priorityOverride.displacedParties.map((p) => (
                  <li key={p.queue_entry_id} className="flex flex-wrap items-center justify-between gap-1">
                    <span>
                      <strong>{p.guest_display_name}</strong> ({p.party_size}p · {p.reference_code})
                    </span>
                    <span className="tp-mono-num text-[11px] opacity-80">
                      Joined {formatIstTime(p.joined_at)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
            <p className="rounded-lg border border-white/10 bg-[#141b24] p-2.5 text-[11px] text-slate-300">
              Queue priority overrides are audited and cannot bypass occupied tables, cleaning,
              closures, verified accessibility requirements, or protected reservations.
            </p>
            <label htmlFor="priority-override-reason" className="block font-semibold text-slate-100">
              Override reason (required)
              <input
                id="priority-override-reason"
                data-testid="priority-override-reason"
                aria-label="Override reason"
                type="text"
                value={overrideReason}
                onChange={(e) => setOverrideReason(e.target.value)}
                placeholder="e.g. Earlier party stepped away briefly"
                className="mt-1 min-h-[40px] w-full rounded-lg border border-white/15 bg-[#090c10] px-3 text-sm font-normal text-slate-100 placeholder:text-slate-500"
              />
            </label>
          </div>
        )}
      </ConfirmationDialog>
    </ApplicationShell>
  );
}
