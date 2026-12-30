"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { ApiError, apiFetch, formatInrFromPaise, newIdempotencyKey } from "@/lib/api";
import type { FloorSnapshot, PilotMode, StaffRole } from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ActionButton } from "@/components/ui/ActionButton";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

interface MetricBox {
  value: number | null;
  numerator: number | null;
  denominator: number | null;
  count: number;
  included_count?: number;
  excluded_count?: number;
  status: "COMPLETE" | "PARTIAL" | "UNAVAILABLE";
  completeness?: "COMPLETE" | "PARTIAL" | "UNAVAILABLE";
  unit: string;
  period_local: string;
  service_period?: string;
  timezone?: string | null;
  as_of_utc: string;
}

interface ReservationOutcomes {
  confirmed_reservations: number;
  actual_arrivals: number;
  on_time_arrivals: number;
  late_arrivals: number;
  no_shows: number;
  guest_cancellations: number;
  arrived_but_left: number;
  unable_to_honour: number;
  unknown_arrival_seats: number;
}

interface ReportResponse {
  outlet: { id: string; code: string; name: string; currency: string };
  service_date: string;
  shift: string;
  period_local: string;
  service_period?: string;
  timezone?: string;
  as_of_utc: string;
  reservation_outcomes?: ReservationOutcomes;
  metrics: Record<string, MetricBox>;
  channel_breakdown?: Record<
    string,
    { visits: number; covers: number; matched_visits: number; net_sales_paise: number }
  >;
  missing_events: { type: string; detail: string }[];
}

interface ForecastBucket {
  bucket_start_utc: string;
  local_label: string;
  booked_covers: number;
  expected_walkin_covers: number;
  predicted_demand: number;
  projected_seated_covers: number;
  unmet_demand: number;
  capacity: number;
}

interface ForecastResponse {
  outlet_code: string;
  service_date: string;
  mode: string;
  forecast_mode?: string;
  confidence?: string;
  historical_observations: number;
  current_occupancy?: { occupied_covers: number; occupied_tables: number };
  buckets_90m: ForecastBucket[];
  heatmap?: {
    rows: {
      section_code: string;
      capacity: number;
      cells: {
        local_label: string;
        projected_occupied_covers: number;
        utilisation: number;
        actual_occupied_covers?: number;
      }[];
    }[];
  };
  staffing: {
    points_per_server: number;
    sections: {
      section_code: string;
      workload_points: number;
      required_servers: number;
      projected_assigned: number;
      min_coverage: number;
    }[];
    proposed_moves: {
      from_section: string;
      to_section: string;
      count: number;
      reason: string;
    }[];
    uncovered_positions: {
      section_code: string;
      uncovered_count: number;
      reason: string;
    }[];
    total_uncovered: number;
  };
  decisions: { id: string; decision: string; reason: string; decided_by: string; decided_at: string }[];
}

interface ImportResult {
  mode: string;
  applied_count: number;
  noop_count: number;
  rejected_count: number;
  rows: { row: number; status: string; bill_id?: string; error?: string }[];
}

function formatMetricValue(key: string, m: MetricBox): string {
  if (m.status === "UNAVAILABLE" || m.value === null) return "Unavailable";
  if (key.endsWith("_paise")) return formatInrFromPaise(m.value);
  if (m.unit === "%") return `${m.value}%`;
  if (m.unit === "ratio") return `${(m.value * 100).toFixed(1)}%`;
  if (m.unit === "min") return `${m.value} min`;
  return String(m.value);
}

export default function OwnerDashboardPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [tab, setTab] = useState<"metrics" | "bills" | "forecast" | "staffing" | "pilot">("metrics");
  const [pilotStatus, setPilotStatus] = useState<{
    pilot_mode: PilotMode;
    is_synthetic: boolean;
    shadow_observation_count: number;
    activation_gate: {
      ready_for_live: boolean;
      missing_items: string[];
      checks: { key: string; label: string; passed: boolean; detail: string }[];
    };
  } | null>(null);
  const [pilotMetrics, setPilotMetrics] = useState<{
    is_synthetic: boolean;
    excluded_from_real_rollups: boolean;
    baseline: { start_date: string; end_date: string; metrics: Record<string, { label: string; value: number | null; numerator: number | null; denominator: number | null; unit: string; completeness: string }> } | null;
    assisted: { start_date: string; end_date: string; metrics: Record<string, { label: string; value: number | null; numerator: number | null; denominator: number | null; unit: string; completeness: string }> } | null;
    deltas: Record<string, number | null>;
  } | null>(null);
  const [serviceDate, setServiceDate] = useState("");
  const [sectionFilter, setSectionFilter] = useState("");
  const [role, setRole] = useState<StaffRole | undefined>(undefined);
  const [demoEnabled, setDemoEnabled] = useState(false);

  const [floorSnapshot, setFloorSnapshot] = useState<FloorSnapshot | null>(null);
  const [report, setReport] = useState<ReportResponse | null>(null);
  const [forecast, setForecast] = useState<ForecastResponse | null>(null);
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const [csvText, setCsvText] = useState("");
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [decisionReason, setDecisionReason] = useState("Shift manager reviewed peak load");

  const loadData = useCallback(async () => {
    try {
      const fl = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/context`);
      setFloorSnapshot(fl.data);
      setRole(fl.data.actor_role);
      setDemoEnabled(Boolean(fl.data.demo_features_enabled));
      const effectiveDate =
        serviceDate || fl.data.current_shift?.service_date || new Date().toISOString().slice(0, 10);
      if (!serviceDate && fl.data.current_shift?.service_date) {
        setServiceDate(fl.data.current_shift.service_date);
      }
      const qs = new URLSearchParams({ date: effectiveDate, shift: "Dinner" });
      if (sectionFilter) qs.set("section", sectionFilter);
      const [rep, fc] = await Promise.all([
        apiFetch<ReportResponse>(`/outlets/${outletId}/reports?${qs}`),
        apiFetch<ForecastResponse>(`/outlets/${outletId}/forecast?date=${effectiveDate}`),
      ]);
      setReport(rep.data);
      setForecast(fc.data);
      try {
        const [ps, pm] = await Promise.all([
          apiFetch<NonNullable<typeof pilotStatus>>(`/outlets/${outletId}/pilot/status`),
          apiFetch<NonNullable<typeof pilotMetrics>>(`/outlets/${outletId}/pilot/metrics`),
        ]);
        setPilotStatus(ps.data);
        setPilotMetrics(pm.data);
      } catch {
        // pilot endpoints optional if role is restricted
      }
      setAuthRequired(false);
      setLastSyncedAt(new Date().toISOString());
      setSyncState("live");
      setErrorMsg(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSyncState("stale");
        setAuthRequired(true);
        setFloorSnapshot(null);
        setReport(null);
        setForecast(null);
        return;
      }
      if (err instanceof ApiError && err.status === 403) {
        setErrorMsg(err.message);
        return;
      }
      setSyncState("stale");
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load analytics.");
    }
  }, [outletId, serviceDate, sectionFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleImport = async (mode: "PREVIEW" | "COMMIT") => {
    setBusy(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const res = await apiFetch<ImportResult>(`/outlets/${outletId}/imports`, {
        method: "POST",
        body: JSON.stringify({ mode, csv_text: csvText }),
      });
      setImportResult(res.data);
      if (mode === "COMMIT") {
        setInfoMsg(
          `Import committed: ${res.data.applied_count} applied, ${res.data.noop_count} unchanged, ${res.data.rejected_count} rejected.`
        );
        await loadData();
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Import failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleStaffDecision = async (decision: "ACCEPTED" | "DISMISSED") => {
    setBusy(true);
    setErrorMsg(null);
    const effectiveDate =
      serviceDate || report?.service_date || floorSnapshot?.current_shift?.service_date || new Date().toISOString().slice(0, 10);
    try {
      await apiFetch(`/outlets/${outletId}/staffing-decisions`, {
        method: "POST",
        body: JSON.stringify({
          service_date: effectiveDate,
          decision,
          reason: decisionReason.trim() || decision,
          recommendation_summary: forecast?.staffing || {},
        }),
      });
      setInfoMsg(`Staffing decision logged: ${decision}`);
      await loadData();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not log decision.");
    } finally {
      setBusy(false);
    }
  };

  const METRIC_LABELS: [string, string][] = [
    ["booked_covers", "Booked covers"],
    ["walkin_covers", "Walk-in covers"],
    ["on_time_seating_pct", "On-time seating %"],
    ["reservation_delay_median_min", "Restaurant delay (median)"],
    ["reservation_delay_p90_min", "Restaurant delay (p90)"],
    ["reservation_delay_p95_min", "Restaurant delay (p95)"],
    ["schedule_lateness_median_min", "Schedule lateness (median)"],
    ["schedule_lateness_p90_min", "Schedule lateness (p90)"],
    ["walkin_wait_median_min", "Walk-in wait (median)"],
    ["walkin_wait_p90_min", "Walk-in wait (p90)"],
    ["seat_utilization", "Seat utilization"],
    ["bill_coverage_pct", "Bill coverage"],
    ["net_sales_paise", "Net sales (matched)"],
    ["avg_per_matched_cover_paise", "Avg per matched cover"],
    ["sales_per_available_seat_hour_paise", "Sales / avail. seat-hr"],
    ["abandoned_waits", "Abandoned waits"],
    ["guest_cancellations", "Guest cancellations"],
    ["no_shows", "No-shows"],
    ["arrived_but_left", "Arrived but left"],
    ["unknown_arrival_seats", "Unknown-arrival seats"],
  ];

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={report?.outlet.code || floorSnapshot?.outlet.code || ""}
      outletName={report?.outlet.name || floorSnapshot?.outlet.name || "Analytics"}
      organizationName={floorSnapshot?.organization_name}
      role={role}
      localTimeIso={report?.as_of_utc || floorSnapshot?.as_of_utc || null}
      shiftName={floorSnapshot?.current_shift?.name || "Dinner"}
      syncState={syncState}
      lastSyncedAt={lastSyncedAt}
      alerts={floorSnapshot?.alerts || []}
      onRetry={() => void loadData()}
      demoFeaturesEnabled={demoEnabled}
      pilotMode={pilotStatus?.pilot_mode || floorSnapshot?.outlet.pilot_mode}
      authRequired={authRequired}
      onDataChanged={() => void loadData()}
    >
      {(report?.outlet.code || floorSnapshot?.outlet.code) && (
        <div className="mx-auto mb-3 flex max-w-6xl items-center gap-2 text-xs text-tp-muted">
          <span>Staff sign-in outlet code:</span>
          <code
            data-testid="outlet-code-badge"
            className="rounded border border-violet-400/35 bg-violet-500/12 px-1.5 py-0.5 font-mono font-bold text-violet-200"
          >
            {report?.outlet.code || floorSnapshot?.outlet.code}
          </code>
        </div>
      )}
      {!report && !errorMsg ? (
        <LoadingState label="Loading analytics…" />
      ) : !report && errorMsg ? (
        <div className="p-6">
          <ErrorState title="Could not load data" description={errorMsg} />
        </div>
      ) : (
        <div className="mx-auto max-w-6xl space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">Analytics &amp; Operations</h1>
              <p className="text-xs text-tp-muted">{report?.period_local || ""}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <label className="flex items-center gap-1.5 text-tp-muted">
                <span>Date:</span>
                <input
                  type="date"
                  aria-label="Service date"
                  value={serviceDate || report?.service_date || ""}
                  onChange={(e) => setServiceDate(e.target.value)}
                  className="min-h-[36px] rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-tp-ink"
                />
              </label>
              <select
                aria-label="Filter by section"
                value={sectionFilter}
                onChange={(e) => setSectionFilter(e.target.value)}
                className="min-h-[36px] rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-tp-ink"
              >
                <option value="">All sections</option>
                {(floorSnapshot?.sections || []).map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <nav role="tablist" aria-label="Analytics sections" className="flex flex-wrap gap-2">
            {[
              ["metrics", "Shift Metrics"],
              ["bills", "Bill Reconciliation"],
              ["forecast", "Demand Baseline"],
              ["staffing", "Workload & Staffing"],
              ["pilot", "Pilot & Readiness"],
            ].map(([id, label]) => (
              <button
                key={id}
                role="tab"
                type="button"
                aria-selected={tab === id}
                onClick={() => setTab(id as typeof tab)}
                className={`min-h-[40px] rounded-lg px-4 text-xs font-semibold transition ${
                  tab === id
                    ? "bg-[#a3ff52] text-[#090c10] font-semibold"
                    : "border border-tp-border bg-[#0f141b] text-tp-ink hover:bg-[#1a2330]"
                }`}
              >
                {label}
              </button>
            ))}
          </nav>

          {errorMsg && <ErrorState title="Could not load data" description={errorMsg} />}
          {infoMsg && (
            <div role="status" className="rounded-lg border border-[#a3ff52]/30 bg-[#a3ff52]/10 p-3 text-xs font-medium text-[#a3ff52]">
              {infoMsg}
            </div>
          )}

          {tab === "metrics" && report && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {METRIC_LABELS.map(([key, label]) => {
                  const m = report.metrics[key];
                  if (!m) return null;
                  return (
                    <article key={key} className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle">
                      <div className="flex items-center justify-between gap-2">
                        <h2 className="text-xs font-medium text-tp-muted">{label}</h2>
                        <StatusBadge
                          tone={
                            m.status === "COMPLETE"
                              ? "SUCCESS"
                              : m.status === "PARTIAL"
                                ? "WARNING"
                                : "NEUTRAL"
                          }
                          label={m.status}
                          compact
                        />
                      </div>
                      <p className="mt-2 tabular-nums text-2xl font-bold text-tp-ink">
                        {formatMetricValue(key, m)}
                      </p>
                      <p className="mt-1 text-[11px] text-tp-muted">
                        Included: {m.included_count ?? m.count}
                        {m.excluded_count ? ` · Excluded: ${m.excluded_count}` : ""}
                        {m.numerator !== null && m.denominator !== null
                          ? ` · ${m.numerator} / ${m.denominator}`
                          : m.denominator !== null
                            ? ` · Denom: ${m.denominator}`
                            : m.numerator !== null
                              ? ` · Num: ${m.numerator}`
                              : ""}
                      </p>
                    </article>
                  );
                })}
              </div>

              {report.reservation_outcomes && (
                <section
                  data-testid="reservation-outcomes-section"
                  className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle"
                >
                  <h2 className="text-sm font-semibold text-tp-ink">Reservation Outcomes &amp; Coverage</h2>
                  <p className="mt-0.5 text-[11px] text-tp-muted">
                    Restaurant delay and on-time % include only observed check-in arrivals. Unknown-arrival direct seats are tracked separately.
                  </p>
                  <div className="mt-3 grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-3 lg:grid-cols-5">
                    {[
                      ["Confirmed", report.reservation_outcomes.confirmed_reservations],
                      ["Actual arrivals", report.reservation_outcomes.actual_arrivals],
                      ["On-time arrivals", report.reservation_outcomes.on_time_arrivals],
                      ["Late arrivals", report.reservation_outcomes.late_arrivals],
                      ["No-shows", report.reservation_outcomes.no_shows],
                      ["Guest cancels", report.reservation_outcomes.guest_cancellations],
                      ["Arrived but left", report.reservation_outcomes.arrived_but_left],
                      ["Unable to honour", report.reservation_outcomes.unable_to_honour],
                      ["Unknown arrival seats", report.reservation_outcomes.unknown_arrival_seats],
                    ].map(([lbl, val]) => (
                      <div key={String(lbl)} className="rounded-lg border border-tp-border bg-[#141b24]/60 p-2.5">
                        <p className="text-[11px] text-tp-muted">{lbl}</p>
                        <p className="mt-1 tabular-nums text-lg font-bold text-tp-ink">{val}</p>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              <section className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle">
                <h2 className="text-sm font-semibold text-tp-ink">Channel Breakdown</h2>
                {!report.channel_breakdown || Object.keys(report.channel_breakdown).length === 0 ? (
                  <p className="mt-1 text-xs text-tp-muted">No seated visits for this period.</p>
                ) : (
                  <div className="mt-2 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-tp-border text-tp-muted">
                          <th className="py-2 pr-3">Channel</th>
                          <th className="py-2 pr-3">Visits</th>
                          <th className="py-2 pr-3">Covers</th>
                          <th className="py-2 pr-3">Matched Bills</th>
                          <th className="py-2">Net Sales</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-tp-border">
                        {Object.entries(report.channel_breakdown).map(([ch, stats]) => (
                          <tr key={ch}>
                            <td className="py-2 pr-3 font-semibold">{ch}</td>
                            <td className="py-2 pr-3">{stats.visits}</td>
                            <td className="py-2 pr-3">{stats.covers}</td>
                            <td className="py-2 pr-3">{stats.matched_visits}</td>
                            <td className="py-2 tabular-nums">{formatInrFromPaise(stats.net_sales_paise)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>
          )}

          {tab === "bills" && (
            <section className="space-y-4 rounded-panel border border-tp-border bg-[#0f141b] p-5 shadow-subtle">
              <div>
                <h2 className="text-base font-semibold text-tp-ink">CSV Bill Reconciliation</h2>
                <p className="text-xs text-tp-muted">
                  Format: <code>outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized</code>.
                </p>
              </div>
              <label htmlFor="csv-input" className="sr-only">CSV bill import text</label>
              <textarea
                id="csv-input"
                rows={5}
                value={csvText}
                placeholder="outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized"
                onChange={(e) => {
                  setCsvText(e.target.value);
                }}
                className="w-full rounded-lg border border-tp-border p-3 font-mono text-xs"
              />
              <div className="flex gap-2">
                <ActionButton
                  variant="secondary"
                  disabled={busy || syncState === "stale"}
                  loading={busy}
                  onClick={() => void handleImport("PREVIEW")}
                >
                  Preview CSV
                </ActionButton>
                <ActionButton
                  variant="primary"
                  disabled={busy || syncState === "stale"}
                  loading={busy}
                  onClick={() => void handleImport("COMMIT")}
                >
                  Commit Import
                </ActionButton>
              </div>
              {importResult && (
                <div className="rounded-lg border border-tp-border bg-[#141b24]/80 p-3 text-xs">
                  <p className="font-semibold">
                    {importResult.mode}: {importResult.applied_count} applied, {importResult.noop_count} no-op, {importResult.rejected_count} rejected
                  </p>
                  <ul className="mt-2 space-y-1">
                    {importResult.rows.map((r) => (
                      <li key={r.row}>
                        Row {r.row}: <strong>{r.status}</strong> {r.bill_id || ""} {r.error || ""}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}

          {tab === "forecast" && forecast && (
            <section className="space-y-4 rounded-panel border border-tp-border bg-[#0f141b] p-5 shadow-subtle">
              <div>
                <h2 className="text-base font-semibold text-tp-ink">90-Minute Demand Baseline</h2>
                <p className="text-xs text-tp-muted">
                  Forecast mode: <strong>{forecast.forecast_mode || forecast.mode}</strong> · Confidence:{" "}
                  {forecast.confidence || "LOW"} · Historical comparable weekday shifts:{" "}
                  {forecast.historical_observations} (minimum 4 required for walk-in baseline)
                </p>
                {forecast.current_occupancy && (
                  <p className="text-xs text-tp-ink">
                    Actual occupied covers now: {forecast.current_occupancy.occupied_covers} across{" "}
                    {forecast.current_occupancy.occupied_tables} tables. Occupancy is carried into later
                    intervals until predicted departures and reset complete.
                  </p>
                )}
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-tp-border text-tp-muted">
                      <th className="py-2 pr-3">Bucket (IST)</th>
                      <th className="py-2 pr-3">Booked</th>
                      <th className="py-2 pr-3">Est. Walk-in</th>
                      <th className="py-2 pr-3">Predicted Demand</th>
                      <th className="py-2 pr-3">Projected Seated</th>
                      <th className="py-2">Unmet Demand</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-tp-border">
                    {forecast.buckets_90m.map((b) => (
                      <tr key={b.bucket_start_utc}>
                        <td className="py-2 pr-3 tabular-nums font-medium">{b.local_label}</td>
                        <td className="py-2 pr-3">{b.booked_covers}</td>
                        <td className="py-2 pr-3">{b.expected_walkin_covers}</td>
                        <td className="py-2 pr-3 font-semibold">{b.predicted_demand}</td>
                        <td className="py-2 pr-3">{b.projected_seated_covers}</td>
                        <td className={`py-2 font-semibold ${b.unmet_demand > 0 ? "text-rose-300" : "text-tp-muted"}`}>
                          {b.unmet_demand}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {forecast.heatmap && (
                <div className="overflow-x-auto">
                  <h3 className="mb-2 text-sm font-semibold text-tp-ink">Section demand heatmap</h3>
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-tp-border text-tp-muted">
                        <th className="py-2 pr-3">Section</th>
                        {forecast.heatmap.rows[0]?.cells.map((cell) => (
                          <th key={cell.local_label} className="py-2 pr-2 tabular-nums">
                            {cell.local_label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {forecast.heatmap.rows.map((row) => (
                        <tr key={row.section_code} className="border-b border-tp-border">
                          <td className="py-2 pr-3 font-medium">
                            {row.section_code} · {row.capacity} seats
                          </td>
                          {row.cells.map((cell) => (
                            <td key={cell.local_label} className="py-2 pr-2 tabular-nums">
                              predicted {cell.projected_occupied_covers} · {Math.round(cell.utilisation * 100)}%
                              {cell.actual_occupied_covers != null && (
                                <span className="block text-[10px] text-tp-muted">
                                  actual now {cell.actual_occupied_covers}
                                </span>
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          {tab === "staffing" && forecast && (
            <section className="space-y-4 rounded-panel border border-tp-border bg-[#0f141b] p-5 shadow-subtle">
              <div>
                <h2 className="text-base font-semibold text-tp-ink">
                  Section Workload &amp; Staffing Recommendations
                </h2>
                <p className="text-xs text-tp-muted">
                  Budget: {forecast.staffing.points_per_server} workload points per server ·
                  Uncovered positions: <strong>{forecast.staffing.total_uncovered}</strong>
                </p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {forecast.staffing.sections.map((s) => (
                  <div key={s.section_code} className="rounded-lg border border-tp-border p-3 text-xs">
                    <p className="font-bold text-tp-ink">{s.section_code}</p>
                    <p>Workload: {s.workload_points} pts · Required: {s.required_servers} servers</p>
                    <p>Projected assigned: {s.projected_assigned} (min {s.min_coverage})</p>
                  </div>
                ))}
              </div>
              {forecast.staffing.proposed_moves.length > 0 && (
                <div className="space-y-2 border-t border-tp-border pt-3">
                  <h3 className="text-xs font-semibold text-tp-ink">Proposed Reallocations</h3>
                  {forecast.staffing.proposed_moves.map((m, i) => (
                    <div key={i} className="rounded-lg border border-[#a3ff52]/30 bg-[#a3ff52]/10 p-2.5 text-xs text-[#a3ff52]">
                      Move {m.count} server: <strong>{m.from_section} → {m.to_section}</strong>. {m.reason}
                    </div>
                  ))}
                </div>
              )}
              {forecast.staffing.uncovered_positions.length > 0 && (
                <div className="space-y-2 border-t border-tp-border pt-3">
                  <h3 className="text-xs font-semibold text-rose-200">Uncovered Positions</h3>
                  {forecast.staffing.uncovered_positions.map((u, i) => (
                    <div key={i} className="rounded-lg border border-rose-400/35 bg-rose-500/12 p-2.5 text-xs text-rose-200">
                      <strong>{u.section_code}</strong>: {u.uncovered_count} uncovered — {u.reason}
                    </div>
                  ))}
                </div>
              )}
              <div className="space-y-2 border-t border-tp-border pt-3">
                <label htmlFor="dec-reason" className="block text-xs font-semibold text-tp-ink">
                  Decision reason
                </label>
                <input
                  id="dec-reason"
                  value={decisionReason}
                  onChange={(e) => setDecisionReason(e.target.value)}
                  className="min-h-[40px] w-full rounded-lg border border-tp-border px-3 text-xs"
                />
                <div className="flex gap-2">
                  <ActionButton
                    variant="primary"
                    disabled={busy || syncState === "stale"}
                    loading={busy}
                    onClick={() => void handleStaffDecision("ACCEPTED")}
                  >
                    Record planning decision
                  </ActionButton>
                  <ActionButton
                    variant="secondary"
                    disabled={busy || syncState === "stale"}
                    loading={busy}
                    onClick={() => void handleStaffDecision("DISMISSED")}
                  >
                    Dismiss suggestion
                  </ActionButton>
                </div>
              </div>
              {forecast.decisions && forecast.decisions.length > 0 && (
                <div className="space-y-1.5 border-t border-tp-border pt-3">
                  <h3 className="text-xs font-semibold text-tp-ink">Recent Staffing Decisions</h3>
                  <ul className="space-y-1 text-xs text-tp-muted">
                    {forecast.decisions.slice(0, 5).map((d) => (
                      <li key={d.id}>
                        <strong className="text-tp-ink">{d.decision}</strong> — {d.reason} ({d.decided_by})
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}

          {tab === "pilot" && (
            <section data-testid="owner-pilot-section" className="space-y-5">
              <div className="rounded-panel border border-tp-border bg-[#0f141b] p-5 shadow-subtle space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-base font-semibold text-tp-ink">Pilot Mode &amp; Pre-Activation Gate</h2>
                    <p className="text-xs text-tp-muted">
                      Control shadow / assisted / live operations. Switching to LIVE requires all checklist gates.
                    </p>
                  </div>
                  {pilotStatus && (
                    <span
                      data-testid="owner-pilot-mode-badge"
                      className="rounded-full bg-violet-500/20 px-3 py-1 text-xs font-bold text-violet-200"
                    >
                      {pilotStatus.pilot_mode}
                      {pilotStatus.is_synthetic ? " · Synthetic" : ""}
                    </span>
                  )}
                </div>

                {pilotStatus && (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      {(["SHADOW", "ASSISTED", "LIVE"] as PilotMode[]).map((m) => (
                        <ActionButton
                          key={m}
                          size="sm"
                          variant={pilotStatus.pilot_mode === m ? "primary" : "secondary"}
                          disabled={busy || role !== "owner"}
                          onClick={async () => {
                            setBusy(true);
                            setErrorMsg(null);
                            try {
                              await apiFetch(`/outlets/${outletId}/pilot/mode`, {
                                method: "PUT",
                                idempotencyKey: newIdempotencyKey("pilot-mode"),
                                body: JSON.stringify({ mode: m, reason: `Owner updated mode to ${m}` }),
                              });
                              setInfoMsg(`Pilot mode changed to ${m}.`);
                              await loadData();
                            } catch (e) {
                              setErrorMsg(e instanceof ApiError ? e.message : "Could not change pilot mode.");
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          Set {m}
                        </ActionButton>
                      ))}
                      <span className="text-[11px] text-tp-muted">
                        Shadow observations logged: {pilotStatus.shadow_observation_count}
                      </span>
                    </div>

                    <div className="grid gap-2 sm:grid-cols-2">
                      {pilotStatus.activation_gate.checks.map((c) => (
                        <div
                          key={c.key}
                          className={`rounded-lg border p-3 text-xs ${
                            c.passed
                              ? "border-emerald-400/35 bg-emerald-500/12 text-emerald-200"
                              : "border-rose-400/35 bg-rose-500/12 text-rose-200"
                          }`}
                        >
                          <p className="font-semibold">
                            {c.passed ? "PASS" : "BLOCKED"} · {c.label}
                          </p>
                          <p className="mt-0.5 opacity-80">{c.detail}</p>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </div>

              <div className="rounded-panel border border-tp-border bg-[#0f141b] p-5 shadow-subtle space-y-3">
                <h2 className="text-base font-semibold text-tp-ink">Baseline vs. Assisted Pilot Metrics</h2>
                {pilotMetrics?.excluded_from_real_rollups && (
                  <p className="text-[11px] font-medium text-amber-300">
                    Synthetic demo outlet — excluded from real restaurant rollups.
                  </p>
                )}
                {!pilotMetrics || (!pilotMetrics.baseline && !pilotMetrics.assisted) ? (
                  <p className="text-xs text-tp-muted">
                    Unavailable — no Baseline or Assisted pilot periods have been configured yet for this outlet.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-tp-border text-tp-muted">
                        <tr>
                          <th className="py-2 pr-3">Metric</th>
                          <th className="py-2 pr-3">Baseline</th>
                          <th className="py-2 pr-3">Assisted</th>
                          <th className="py-2">Delta</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-tp-border">
                        {Object.keys(pilotMetrics.baseline?.metrics || pilotMetrics.assisted?.metrics || {}).map((k) => {
                          const bm = pilotMetrics.baseline?.metrics[k];
                          const am = pilotMetrics.assisted?.metrics[k];
                          const dl = pilotMetrics.deltas[k];
                          return (
                            <tr key={k}>
                              <td className="py-2 pr-3 font-medium text-tp-ink">{bm?.label || am?.label || k}</td>
                              <td className="py-2 pr-3 tabular-nums">
                                {!bm || bm.completeness === "UNAVAILABLE" || bm.value === null
                                  ? "Unavailable"
                                  : `${bm.value}${bm.unit === "%" ? "%" : bm.unit ? ` ${bm.unit}` : ""}`}
                                {bm?.denominator !== null && bm?.denominator !== undefined && (
                                  <span className="block text-[10px] text-tp-muted">
                                    {bm.numerator !== null ? `${bm.numerator}/${bm.denominator}` : `n=${bm.denominator}`}
                                  </span>
                                )}
                              </td>
                              <td className="py-2 pr-3 tabular-nums">
                                {!am || am.completeness === "UNAVAILABLE" || am.value === null
                                  ? "Unavailable"
                                  : `${am.value}${am.unit === "%" ? "%" : am.unit ? ` ${am.unit}` : ""}`}
                                {am?.denominator !== null && am?.denominator !== undefined && (
                                  <span className="block text-[10px] text-tp-muted">
                                    {am.numerator !== null ? `${am.numerator}/${am.denominator}` : `n=${am.denominator}`}
                                  </span>
                                )}
                              </td>
                              <td className="py-2 tabular-nums text-tp-muted">
                                {dl === null || dl === undefined ? "—" : `${dl > 0 ? "+" : ""}${dl}`}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </section>
          )}
        </div>
      )}
    </ApplicationShell>
  );
}
