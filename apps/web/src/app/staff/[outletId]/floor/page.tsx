"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  API_BASE,
  ApiError,
  apiFetch,
  formatIstTime,
  newIdempotencyKey,
} from "@/lib/api";
import { AssistantPanel } from "@/components/AssistantPanel";
import { WhatsAppDrawer } from "@/components/WhatsAppDrawer";
import { AggregatorReconciliationPanel } from "@/components/AggregatorReconciliationPanel";

interface FloorTable {
  id: string;
  label: string;
  section_code: string;
  section_name: string;
  seats: number;
  x: number;
  y: number;
  width: number;
  height: number;
  verified_features: string[];
  optional_attributes: string[];
  physical_state: "READY" | "OCCUPIED" | "CLEANING" | "CLOSED";
  status_label: string;
  session: {
    id: string;
    party_size: number;
    meal_stage: string;
    seated_at: string;
    elapsed_minutes: number | null;
    expected_ready_high_utc: string | null;
    overrun_flagged: boolean;
    service_notes: string | null;
    notes_acknowledged: boolean;
    version: number;
  } | null;
  next_commitment: {
    owner_type: string;
    reference_code: string | null;
    guest_display_name: string | null;
    party_size: number | null;
    local_start_label: string;
  } | null;
}

interface FloorBooking {
  id: string;
  reference_code: string;
  source: string;
  party_size: number;
  status: string;
  local_time_label: string;
  required_features: string[];
  guest_display_name: string;
  needs_staff_review: boolean;
  review_reason: string | null;
  late_minutes: number;
  version: number;
}

interface FloorQueue {
  id: string;
  reference_code: string;
  guest_display_name: string;
  party_size: number;
  state: string;
  joined_local: string;
  wait_low_minutes: number | null;
  wait_high_minutes: number | null;
  estimate_status: string;
  explanation: string | null;
  reason_codes: string[];
  skip_count: number;
  review_reason: string | null;
  offer: {
    id: string;
    status: string;
    expires_at: string;
    acknowledged_at: string | null;
    table_ids: string[];
  } | null;
}

interface FloorSnapshot {
  outlet: { id: string; code: string; slug: string; name: string; timezone: string; sales_paused: boolean };
  revision: number;
  as_of_utc: string;
  local_as_of: string;
  local_view: string;
  at_offset_minutes: number;
  read_only_forecast: boolean;
  actor_role: string;
  tables: FloorTable[];
  bookings: FloorBooking[];
  queue: FloorQueue[];
  alerts: { type: string; severity: string; message: string; table_label?: string }[];
}

interface Recommendation {
  action: string;
  range_minutes: [number, number] | null;
  reasons: string[];
  explanation: string;
  candidate_labels: string[];
}

function stateFill(state: FloorTable["physical_state"], hasBooking: boolean): string {
  if (state === "CLOSED") return "#e5e7eb";
  if (state === "CLEANING") return "#fef3c7";
  if (state === "OCCUPIED") return "#fee2e2";
  if (hasBooking) return "#dbeafe";
  return "#dcfce7";
}

function stateStroke(state: FloorTable["physical_state"], hasBooking: boolean): string {
  if (state === "CLOSED") return "#6b7280";
  if (state === "CLEANING") return "#b45309";
  if (state === "OCCUPIED") return "#b91c1c";
  if (hasBooking) return "#1d4ed8";
  return "#15803d";
}

export default function HostFloorPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [rec, setRec] = useState<Recommendation | null>(null);
  const [selectedTableId, setSelectedTableId] = useState<string | null>(null);
  const [offsetMin, setOffsetMin] = useState(0);
  const [syncState, setSyncState] = useState<"live" | "polling" | "stale">("polling");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);

  const [showPhoneForm, setShowPhoneForm] = useState(false);
  const [phoneName, setPhoneName] = useState("");
  const [phoneSize, setPhoneSize] = useState(2);
  const [phoneTime, setPhoneTime] = useState("20:30");

  const loadFloor = useCallback(async () => {
    try {
      const fl = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor?at_offset_minutes=${offsetMin}`);
      setSnapshot(fl.data);
      setAuthRequired(false);
      setErrorMsg(null);
      setSyncState((prev) => (prev === "live" ? "live" : "polling"));
      setSelectedTableId((prev) => prev || fl.data.tables[0]?.id || null);
      try {
        const rc = await apiFetch<Recommendation>(`/outlets/${outletId}/recommendations`);
        setRec(rc.data);
      } catch {
        setRec(null);
      }
    } catch (err) {
      setSyncState("stale");
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setSnapshot(null);
        setRec(null);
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
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_BASE}/outlets/${outletId}/events`, {
        withCredentials: true,
      });
      es.onopen = () => {
        setSyncState((prev) => (prev === "stale" ? "polling" : prev));
      };
      es.onmessage = () => {
        setSyncState("live");
        void loadFloor();
      };
      es.onerror = () => setSyncState((prev) => (prev === "stale" ? "stale" : "polling"));
    } catch {
      setSyncState("polling");
    }
    const poll = window.setInterval(() => {
      void loadFloor();
    }, 10000);
    return () => {
      if (es) es.close();
      window.clearInterval(poll);
    };
  }, [outletId, loadFloor]);

  const runAction = async (action: string, payload: Record<string, unknown>, ifMatch?: number) => {
    setBusy(true);
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(action),
        ifMatch,
        body: JSON.stringify({ action, payload }),
      });
      setActionMsg(`Completed: ${action.replaceAll("_", " ")}`);
      await loadFloor();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Action rejected.");
    } finally {
      setBusy(false);
    }
  };

  const advanceClock = async (minutes: number) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/demo-clock`, {
        method: "POST",
        body: JSON.stringify({ advance_minutes: minutes }),
      });
      await loadFloor();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Clock update failed.");
    } finally {
      setBusy(false);
    }
  };

  const resetDemo = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/demo-reset`, { method: "POST" });
      setActionMsg("Demo fixture reset to 19:30 IST.");
      await loadFloor();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Reset failed.");
    } finally {
      setBusy(false);
    }
  };

  const submitPhoneBooking = async (e: React.FormEvent) => {
    e.preventDefault();
    const iso = new Date(`2027-01-09T${phoneTime}:00+05:30`).toISOString();
    await runAction("staff_booking", {
      source: "PHONE",
      guest_display_name: phoneName.trim(),
      party_size: phoneSize,
      start_utc: iso,
      required_features: [],
      optional_preferences: [],
    });
    setPhoneName("");
    setShowPhoneForm(false);
  };

  const selectedTable = snapshot?.tables.find((t) => t.id === selectedTableId) || null;
  const writesDisabled = busy || authRequired || syncState === "stale" || !snapshot || Boolean(snapshot.read_only_forecast);

  return (
    <main className="mx-auto max-w-7xl space-y-4 px-4 py-5 sm:px-6">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded bg-stone-900 px-2 py-0.5 text-xs font-bold text-white">
              {snapshot?.outlet.code || "..."}
            </span>
            <h1 className="text-xl font-bold text-stone-900">
              {snapshot?.outlet.name || "Host Floor"}
            </h1>
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                syncState === "live"
                  ? "bg-brand-100 text-brand-800"
                  : syncState === "polling"
                    ? "bg-amber-100 text-amber-900"
                    : "bg-red-100 text-red-900"
              }`}
            >
              {syncState === "live" ? "Live" : syncState === "polling" ? "Polling 10s" : "Stale sync"}
            </span>
          </div>
          <p className="mt-1 text-xs text-stone-600">
            Rev {snapshot?.revision ?? "—"} · Clock:{" "}
            <strong data-testid="outlet-clock">
              {snapshot ? `${formatIstTime(snapshot.as_of_utc)} IST` : "—"}
            </strong>{" "}
            {snapshot?.read_only_forecast && (
              <span className="ml-1 rounded bg-blue-100 px-2 py-0.5 font-semibold text-blue-900">
                READ-ONLY FORECAST (+{offsetMin}m)
              </span>
            )}
          </p>
        </div>

        <nav aria-label="Staff navigation" className="flex flex-wrap gap-2 text-xs font-medium">
          <Link href={`/staff/${outletId}/server`} className="rounded-lg border border-stone-300 bg-white px-3 py-2 hover:bg-stone-50">
            Server View
          </Link>
          <Link href={`/staff/${outletId}/editor`} className="rounded-lg border border-stone-300 bg-white px-3 py-2 hover:bg-stone-50">
            Floor Editor
          </Link>
          <Link href={`/staff/${outletId}/owner`} className="rounded-lg border border-stone-300 bg-white px-3 py-2 hover:bg-stone-50">
            Owner Dashboard
          </Link>
          <Link href="/staff/login" className="rounded-lg border border-stone-300 bg-white px-3 py-2 hover:bg-stone-50">
            Switch Outlet/Role
          </Link>
        </nav>
      </header>

      {/* Demo Clock Bar (non-production only) */}
      <section
        aria-label="Demo clock controls"
        className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs"
      >
        <span className="font-semibold text-amber-900">Demo Clock:</span>
        <button type="button" disabled={busy} onClick={() => advanceClock(5)} className="rounded border border-amber-400 bg-white px-2.5 py-1 font-medium text-amber-950 hover:bg-amber-100 disabled:opacity-40">
          +5 min
        </button>
        <button type="button" disabled={busy} onClick={() => advanceClock(10)} className="rounded border border-amber-400 bg-white px-2.5 py-1 font-medium text-amber-950 hover:bg-amber-100 disabled:opacity-40">
          +10 min
        </button>
        <button type="button" disabled={busy} onClick={() => advanceClock(2)} className="rounded border border-amber-400 bg-white px-2.5 py-1 font-medium text-amber-950 hover:bg-amber-100 disabled:opacity-40">
          +2 min
        </button>
        <button type="button" disabled={busy} onClick={resetDemo} className="ml-auto rounded border border-red-300 bg-white px-2.5 py-1 font-medium text-red-800 hover:bg-red-50 disabled:opacity-40">
          Reset Fixture (19:30)
        </button>
      </section>

      {syncState === "stale" && (
        <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm font-medium text-red-900">
          Stale sync — authoritative state unavailable. Writes are temporarily disabled.
        </div>
      )}
      {authRequired && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          Staff sign-in required.{" "}
          <Link href="/staff/login" className="font-semibold underline">
            Sign in again
          </Link>
        </div>
      )}
      {errorMsg && !authRequired && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          {errorMsg}
        </div>
      )}
      {actionMsg && (
        <div role="status" className="rounded-lg border border-brand-200 bg-brand-50 p-2.5 text-sm text-brand-900">
          {actionMsg}
        </div>
      )}

      {/* Alerts panel */}
      {snapshot && snapshot.alerts.length > 0 && (
        <section aria-label="Service alerts" className="space-y-1.5 rounded-xl border border-amber-300 bg-amber-50 p-3">
          <h2 className="text-xs font-bold uppercase tracking-wide text-amber-900">
            Active Alerts ({snapshot.alerts.length})
          </h2>
          {snapshot.alerts.map((a, i) => (
            <p key={i} className="text-xs text-amber-950">
              <strong>[{a.type}]</strong> {a.message}
            </p>
          ))}
        </section>
      )}

      <AssistantPanel
        endpoint={`/outlets/${outletId}/assistant`}
        title="Ask TablePilot AI (Floor Assistant)"
        placeholder="e.g. Why can't we seat a walk-in of 4 right now?"
        helperText="Tenant-scoped read-only summary with guest contact details redacted. Use floor controls for actions."
      />

      <WhatsAppDrawer outletId={outletId} onChanged={() => void loadFloor()} />

      <AggregatorReconciliationPanel outletId={outletId} onChanged={() => void loadFloor()} />

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Floor SVG + Slider + Keyboard-accessible Table List */}
        <section className="space-y-4 lg:col-span-2">
          <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-stone-900">Floor Plan (SVG)</h2>
              <label className="flex items-center gap-2 text-xs text-stone-700">
                <span>90m forecast slider:</span>
                <input
                  type="range"
                  min={0}
                  max={90}
                  step={15}
                  value={offsetMin}
                  onChange={(e) => setOffsetMin(Number(e.target.value))}
                  aria-label="Forecast time slider in minutes"
                  className="w-32"
                />
                <span className="font-mono font-semibold">+{offsetMin}m</span>
              </label>
            </div>

            <svg
              viewBox="0 0 520 270"
              role="img"
              aria-label="Restaurant floor plan showing tables T1 to T4"
              className="w-full rounded-lg border border-stone-200 bg-stone-50"
            >
              {snapshot?.tables.map((t) => {
                const isSel = t.id === selectedTableId;
                const hasBooking = Boolean(t.next_commitment);
                return (
                  <g
                    key={t.id}
                    tabIndex={0}
                    role="button"
                    aria-label={`${t.label}, ${t.seats} seats, ${t.physical_state}, ${t.status_label}`}
                    onClick={() => setSelectedTableId(t.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedTableId(t.id);
                      }
                    }}
                    style={{ cursor: "pointer" }}
                  >
                    <rect
                      x={t.x}
                      y={t.y}
                      width={t.width}
                      height={t.height}
                      rx={10}
                      fill={stateFill(t.physical_state, hasBooking)}
                      stroke={isSel ? "#1c1917" : stateStroke(t.physical_state, hasBooking)}
                      strokeWidth={isSel ? 3 : 1.5}
                    />
                    <text
                      x={t.x + t.width / 2}
                      y={t.y + 24}
                      textAnchor="middle"
                      fontSize="13"
                      fontWeight="700"
                      fill="#1c1917"
                    >
                      {t.label} ({t.seats})
                    </text>
                    <text
                      x={t.x + t.width / 2}
                      y={t.y + 42}
                      textAnchor="middle"
                      fontSize="10"
                      fill="#44403c"
                    >
                      {t.physical_state}
                    </text>
                    <text
                      x={t.x + t.width / 2}
                      y={t.y + 58}
                      textAnchor="middle"
                      fontSize="9"
                      fill="#1e3a8a"
                    >
                      {t.verified_features.includes("step_free")
                        ? "Step-free"
                        : t.section_code}
                    </text>
                  </g>
                );
              })}
            </svg>

            {/* Equivalent Keyboard-accessible Table List synced to same state */}
            <div className="mt-4">
              <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-stone-600">
                Table List (Keyboard-Accessible)
              </h3>
              <ul className="divide-y divide-stone-100 rounded-lg border border-stone-200">
                {snapshot?.tables.map((t) => (
                  <li key={t.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedTableId(t.id)}
                      className={`flex w-full flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-left text-sm transition hover:bg-stone-50 ${
                        t.id === selectedTableId ? "bg-brand-50 font-semibold" : ""
                      }`}
                    >
                      <span>
                        <strong>{t.label}</strong> · {t.seats} seats · {t.section_name}
                        {t.verified_features.includes("step_free") && (
                          <span className="ml-2 rounded bg-brand-100 px-1.5 py-0.5 text-[10px] font-semibold text-brand-800">
                            Verified Step-Free
                          </span>
                        )}
                      </span>
                      <span className="text-xs text-stone-700">
                        <strong className="mr-2 uppercase">{t.physical_state}</strong>
                        {t.status_label}
                        {t.session && ` · ${t.session.meal_stage} (${t.session.elapsed_minutes}m)`}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {/* Selected Table Detail & Actions */}
          {selectedTable && (
            <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-stone-900">
                    {selectedTable.label} · {selectedTable.seats} seats · {selectedTable.physical_state}
                  </h2>
                  <p className="text-xs text-stone-600">{selectedTable.status_label}</p>
                </div>
                <button
                  type="button"
                  disabled={writesDisabled}
                  onClick={() =>
                    runAction("emergency_closure", {
                      table_id: selectedTable.id,
                      reason: "Spill / maintenance",
                    })
                  }
                  className="rounded border border-stone-300 px-2.5 py-1 text-xs text-stone-700 hover:bg-stone-50 disabled:opacity-40"
                >
                  Emergency Close
                </button>
              </div>

              {selectedTable.session && (
                <div className="mt-3 flex flex-wrap gap-2 border-t border-stone-100 pt-3">
                  {selectedTable.session.service_notes && !selectedTable.session.notes_acknowledged && (
                    <button
                      type="button"
                      disabled={writesDisabled}
                      onClick={() => runAction("acknowledge_notes", { session_id: selectedTable.session!.id })}
                      className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-40"
                    >
                      Acknowledge Note: {selectedTable.session.service_notes}
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={writesDisabled}
                    onClick={() =>
                      runAction(
                        "update_meal_stage",
                        { session_id: selectedTable.session!.id, meal_stage: "PAYMENT" },
                        selectedTable.session!.version
                      )
                    }
                    className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium disabled:opacity-40"
                  >
                    Mark Payment
                  </button>
                  {selectedTable.physical_state !== "CLEANING" && (
                    <button
                      type="button"
                      disabled={writesDisabled}
                      onClick={() =>
                        runAction("mark_departed", { session_id: selectedTable.session!.id })
                      }
                      className="rounded-lg bg-amber-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-800 disabled:opacity-40"
                    >
                      Guests left ({selectedTable.label})
                    </button>
                  )}
                  {selectedTable.physical_state === "CLEANING" && (
                    <button
                      type="button"
                      disabled={writesDisabled}
                      onClick={() =>
                        runAction("reset_table", { session_id: selectedTable.session!.id })
                      }
                      className="rounded-lg bg-brand-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-800 disabled:opacity-40"
                    >
                      Table ready ({selectedTable.label})
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </section>

        {/* Right rail: Recommendation + Queue + Bookings */}
        <aside className="space-y-4">
          {rec && (
            <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
              <h2 className="text-xs font-bold uppercase tracking-wide text-stone-600">
                Recommendation (P0 Rules)
              </h2>
              <p className="mt-1 text-base font-bold text-stone-900">
                {rec.action}
                {rec.range_minutes ? ` · ${rec.range_minutes[0]}–${rec.range_minutes[1]} min` : ""}
              </p>
              <p className="mt-1 text-xs text-stone-700">{rec.explanation}</p>
              <div className="mt-2 flex flex-wrap gap-1">
                {rec.reasons.map((r) => (
                  <span key={r} className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-700">
                    {r}
                  </span>
                ))}
              </div>
            </section>
          )}

          {/* Queue */}
          <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-stone-900">
              Walk-in Queue ({snapshot ? snapshot.queue.length : "—"})
            </h2>
            <div className="mt-2 space-y-2.5">
              {!snapshot && (
                <p className="text-xs text-stone-500">Queue unavailable until the floor snapshot loads.</p>
              )}
              {snapshot?.queue.length === 0 && (
                <p className="text-xs text-stone-500">No parties waiting.</p>
              )}
              {snapshot?.queue.map((q) => (
                <div key={q.id} className="rounded-lg border border-stone-200 p-2.5 text-xs">
                  <div className="flex items-center justify-between font-semibold text-stone-900">
                    <span>
                      {q.guest_display_name} ({q.party_size})
                    </span>
                    <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px]">
                      {q.state}
                    </span>
                  </div>
                  <p className="mt-0.5 text-stone-600">{q.explanation}</p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {q.state === "WAITING" && selectedTable && (
                      <button
                        type="button"
                        disabled={writesDisabled}
                        onClick={() =>
                          runAction("issue_offer", {
                            queue_entry_id: q.id,
                            table_id: selectedTable.id,
                          })
                        }
                        className="rounded bg-brand-700 px-2 py-1 font-semibold text-white disabled:opacity-40"
                      >
                        Offer {selectedTable.label}
                      </button>
                    )}
                    {q.state === "OFFERED" && (
                      <button
                        type="button"
                        disabled={writesDisabled}
                        onClick={() =>
                          runAction("seat_queue", {
                            queue_entry_id: q.id,
                          })
                        }
                        className="rounded bg-brand-700 px-2 py-1 font-semibold text-white disabled:opacity-40"
                      >
                        Seat Offered Party
                      </button>
                    )}
                    {q.state === "REVIEW" && (
                      <button
                        type="button"
                        disabled={writesDisabled}
                        onClick={() => runAction("queue_requeue", { queue_entry_id: q.id })}
                        className="rounded border border-stone-300 px-2 py-1 font-medium disabled:opacity-40"
                      >
                        Requeue
                      </button>
                    )}
                    {q.state === "WAITING" && selectedTable && (
                      <button
                        type="button"
                        disabled={writesDisabled}
                        onClick={() =>
                          runAction("seat_queue", {
                            queue_entry_id: q.id,
                            table_id: selectedTable.id,
                          })
                        }
                        className="rounded border border-stone-300 px-2 py-1 font-medium disabled:opacity-40"
                      >
                        Seat at {selectedTable.label}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Bookings */}
          <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-stone-900">
                Upcoming Bookings ({snapshot ? snapshot.bookings.length : "—"})
              </h2>
              <button
                type="button"
                disabled={writesDisabled}
                onClick={() => setShowPhoneForm((v) => !v)}
                className="rounded border border-brand-600 px-2 py-1 text-[11px] font-semibold text-brand-700 disabled:opacity-40"
              >
                + Phone Booking
              </button>
            </div>

            {showPhoneForm && (
              <form onSubmit={submitPhoneBooking} className="mt-2 space-y-2 rounded-lg border border-stone-200 bg-stone-50 p-2.5 text-xs">
                <input
                  type="text"
                  required
                  placeholder="Guest name"
                  value={phoneName}
                  onChange={(e) => setPhoneName(e.target.value)}
                  className="w-full rounded border border-stone-300 bg-white px-2 py-1.5"
                />
                <div className="flex gap-2">
                  <input
                    type="number"
                    min={1}
                    max={8}
                    value={phoneSize}
                    onChange={(e) => setPhoneSize(Number(e.target.value))}
                    className="w-20 rounded border border-stone-300 bg-white px-2 py-1.5"
                  />
                  <input
                    type="time"
                    value={phoneTime}
                    onChange={(e) => setPhoneTime(e.target.value)}
                    className="flex-1 rounded border border-stone-300 bg-white px-2 py-1.5"
                  />
                </div>
                <button type="submit" disabled={busy} className="w-full rounded bg-brand-700 py-1.5 font-semibold text-white">
                  Save Phone Booking
                </button>
              </form>
            )}

            <div className="mt-2 space-y-2">
              {snapshot?.bookings.map((b) => (
                <div key={b.id} className="rounded-lg border border-stone-200 p-2.5 text-xs">
                  <div className="flex items-center justify-between font-semibold text-stone-900">
                    <span>
                      {b.guest_display_name} ({b.party_size})
                    </span>
                    <span className="font-mono text-[10px] text-stone-600">{b.local_time_label}</span>
                  </div>
                  <p className="text-[11px] text-stone-600">
                    {b.reference_code} ·{" "}
                    <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-stone-800">
                      {b.source.replace("_", " ")}
                    </span>{" "}
                    · {b.status}
                    {b.required_features.includes("step_free") && " · STEP-FREE"}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {b.status === "CONFIRMED" && (
                      <button
                        type="button"
                        disabled={writesDisabled}
                        onClick={() => runAction("check_in", { booking_id: b.id })}
                        className="rounded border border-stone-300 px-2 py-1 font-medium disabled:opacity-40"
                      >
                        Check In ({b.reference_code})
                      </button>
                    )}
                    {(b.status === "CHECKED_IN" || b.status === "CONFIRMED") && (
                      <button
                        type="button"
                        disabled={writesDisabled}
                        onClick={() => runAction("seat_booking", { booking_id: b.id })}
                        className="rounded bg-brand-700 px-2 py-1 font-semibold text-white disabled:opacity-40"
                      >
                        Seat ({b.reference_code})
                      </button>
                    )}
                    {b.status === "CONFIRMED" && b.late_minutes >= 10 && (
                      <button
                        type="button"
                        disabled={writesDisabled}
                        onClick={() =>
                          runAction("mark_no_show", { booking_id: b.id, reason: "Grace elapsed" })
                        }
                        className="rounded border border-red-300 px-2 py-1 font-medium text-red-700 disabled:opacity-40"
                      >
                        Mark No-Show
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </aside>
      </div>
    </main>
  );
}
