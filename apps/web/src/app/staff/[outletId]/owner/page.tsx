"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ApiError, apiFetch, formatInrFromPaise } from "@/lib/api";

interface MetricBox {
  value: number | null;
  numerator: number | null;
  denominator: number | null;
  count: number;
  status: "COMPLETE" | "PARTIAL" | "UNAVAILABLE";
  unit: string;
  period_local: string;
  as_of_utc: string;
}

interface ReportResponse {
  outlet: { id: string; code: string; name: string; currency: string };
  service_date: string;
  shift: string;
  period_local: string;
  as_of_utc: string;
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
  historical_observations: number;
  buckets_90m: ForecastBucket[];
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

function StatusBadge({ status }: { status: string }) {
  const cls =
    status === "COMPLETE"
      ? "bg-brand-100 text-brand-800"
      : status === "PARTIAL"
        ? "bg-amber-100 text-amber-900"
        : "bg-stone-200 text-stone-700";
  return (
    <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${cls}`}>
      {status}
    </span>
  );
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

  const [tab, setTab] = useState<"metrics" | "bills" | "forecast" | "staffing">("metrics");
  const [serviceDate, setServiceDate] = useState("2027-01-09");
  const [sectionFilter, setSectionFilter] = useState("");

  const [report, setReport] = useState<ReportResponse | null>(null);
  const [forecast, setForecast] = useState<ForecastResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const [csvText, setCsvText] = useState(
    "outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized\nBLR-01,BLR01-V-T3,pos,BILL-101,1,100000,0,true"
  );
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [decisionReason, setDecisionReason] = useState("Shift manager reviewed peak load");

  const loadData = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ date: serviceDate, shift: "Dinner" });
      if (sectionFilter) qs.set("section", sectionFilter);
      const [rep, fc] = await Promise.all([
        apiFetch<ReportResponse>(`/outlets/${outletId}/reports?${qs}`),
        apiFetch<ForecastResponse>(`/outlets/${outletId}/forecast?date=${serviceDate}`),
      ]);
      setReport(rep.data);
      setForecast(fc.data);
      setErrorMsg(null);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load owner dashboard.");
    }
  }, [outletId, serviceDate, sectionFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleImport = async (mode: "PREVIEW" | "COMMIT") => {
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const res = await apiFetch<ImportResult>(`/outlets/${outletId}/imports`, {
        method: "POST",
        body: JSON.stringify({ mode, csv_text: csvText }),
      });
      setImportResult(res.data);
      if (mode === "COMMIT") {
        setInfoMsg(`Import committed: ${res.data.applied_count} applied, ${res.data.noop_count} unchanged, ${res.data.rejected_count} rejected.`);
        await loadData();
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Import failed.");
    }
  };

  const handleStaffDecision = async (decision: "ACCEPTED" | "DISMISSED") => {
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/staffing-decisions`, {
        method: "POST",
        body: JSON.stringify({
          service_date: serviceDate,
          decision,
          reason: decisionReason.trim() || decision,
          recommendation_summary: forecast?.staffing || {},
        }),
      });
      setInfoMsg(`Staffing decision logged: ${decision}`);
      await loadData();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not log decision.");
    }
  };

  const METRIC_LABELS: [string, string][] = [
    ["booked_covers", "Booked covers"],
    ["walkin_covers", "Walk-in covers"],
    ["on_time_seating_pct", "On-time seating %"],
    ["walkin_wait_median_min", "Walk-in wait (median)"],
    ["walkin_wait_p90_min", "Walk-in wait (p90)"],
    ["reservation_delay_median_min", "Reservation delay (median)"],
    ["seat_utilization", "Seat utilization"],
    ["bill_coverage_pct", "Bill coverage"],
    ["net_sales_paise", "Net sales (matched)"],
    ["avg_per_matched_cover_paise", "Avg per matched cover"],
    ["sales_per_available_seat_hour_paise", "Sales / avail. seat-hr"],
    ["abandoned_waits", "Abandoned waits"],
    ["cancellations", "Cancellations"],
    ["no_shows", "No-shows"],
  ];

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-6">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 pb-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-brand-700">
            {report?.outlet.code || "..."} · Owner &amp; Manager Intelligence
          </p>
          <h1 className="text-2xl font-bold text-stone-900">
            {report?.outlet.name || "Operations Dashboard"}
          </h1>
          <p className="text-xs text-stone-600">{report?.period_local || ""}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="flex items-center gap-1">
            <span>Date:</span>
            <input
              type="date"
              value={serviceDate}
              onChange={(e) => setServiceDate(e.target.value)}
              className="rounded border border-stone-300 bg-white px-2 py-1.5"
            />
          </label>
          <select
            aria-label="Filter by section"
            value={sectionFilter}
            onChange={(e) => setSectionFilter(e.target.value)}
            className="rounded border border-stone-300 bg-white px-2 py-1.5"
          >
            <option value="">All sections</option>
            <option value="MAIN">Main Dining</option>
            <option value="ROOFTOP">Rooftop</option>
          </select>
          <Link href={`/staff/${outletId}/floor`} className="rounded border border-stone-300 bg-white px-3 py-1.5 font-medium">
            Floor View
          </Link>
        </div>
      </header>

      <nav role="tablist" aria-label="Owner dashboard sections" className="flex flex-wrap gap-2">
        {[
          ["metrics", "Shift Metrics (O01)"],
          ["bills", "Bill Reconciliation (O02)"],
          ["forecast", "Demand Baseline (O03)"],
          ["staffing", "Workload & Staffing (O04)"],
        ].map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id as typeof tab)}
            className={`min-h-[40px] rounded-lg px-4 text-xs font-semibold ${
              tab === id
                ? "bg-brand-700 text-white"
                : "border border-stone-300 bg-white text-stone-800 hover:bg-stone-50"
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      {errorMsg && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          {errorMsg}
        </div>
      )}
      {infoMsg && (
        <div role="status" className="rounded-lg border border-brand-200 bg-brand-50 p-3 text-sm text-brand-900">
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
                <article key={key} className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-xs font-semibold text-stone-600">{label}</h2>
                    <StatusBadge status={m.status} />
                  </div>
                  <p className="mt-2 text-2xl font-bold text-stone-900">
                    {formatMetricValue(key, m)}
                  </p>
                  <p className="mt-1 text-[11px] text-stone-500">
                    Count: {m.count}
                    {m.denominator !== null ? ` · Denom: ${m.denominator}` : ""}
                    {m.numerator !== null ? ` · Num: ${m.numerator}` : ""}
                  </p>
                </article>
              );
            })}
          </div>

          <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-stone-900">Channel Breakdown</h2>
            {!report.channel_breakdown || Object.keys(report.channel_breakdown).length === 0 ? (
              <p className="mt-1 text-xs text-stone-500">No seated visits for this period.</p>
            ) : (
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-stone-200 text-stone-600">
                      <th className="py-1.5 pr-3">Channel</th>
                      <th className="py-1.5 pr-3">Visits</th>
                      <th className="py-1.5 pr-3">Covers</th>
                      <th className="py-1.5 pr-3">Matched Bills</th>
                      <th className="py-1.5">Net Sales</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {Object.entries(report.channel_breakdown).map(([ch, stats]) => (
                      <tr key={ch}>
                        <td className="py-1.5 pr-3 font-semibold">{ch}</td>
                        <td className="py-1.5 pr-3">{stats.visits}</td>
                        <td className="py-1.5 pr-3">{stats.covers}</td>
                        <td className="py-1.5 pr-3">{stats.matched_visits}</td>
                        <td className="py-1.5">{formatInrFromPaise(stats.net_sales_paise)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-stone-900">
              Missing Events Drill-Down ({report.missing_events.length})
            </h2>
            {report.missing_events.length === 0 ? (
              <p className="mt-1 text-xs text-stone-500">No missing events flagged.</p>
            ) : (
              <ul className="mt-2 space-y-1 text-xs text-stone-700">
                {report.missing_events.map((ev, i) => (
                  <li key={i}>
                    <strong>[{ev.type}]</strong> {ev.detail}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      {tab === "bills" && (
        <section className="space-y-4 rounded-xl border border-stone-200 bg-white p-5 shadow-sm">
          <div>
            <h2 className="text-base font-bold text-stone-900">CSV Bill Reconciliation</h2>
            <p className="text-xs text-stone-600">
              Format: <code>outlet_code,visit_ref,source,bill_id,revision,net_paise,refund_paise,finalized</code>.
              Repeated identical revisions are no-ops. Newer revisions/refunds update totals.
            </p>
          </div>
          <label htmlFor="csv-input" className="sr-only">CSV bill import text</label>
          <textarea
            id="csv-input"
            rows={5}
            value={csvText}
            onChange={(e) => setCsvText(e.target.value)}
            className="w-full rounded-lg border border-stone-300 p-3 font-mono text-xs"
          />
          <div className="flex gap-2">
            <button type="button" onClick={() => handleImport("PREVIEW")} className="min-h-[40px] rounded-lg border border-stone-300 bg-white px-4 text-xs font-semibold">
              Preview CSV
            </button>
            <button type="button" onClick={() => handleImport("COMMIT")} className="min-h-[40px] rounded-lg bg-brand-700 px-4 text-xs font-semibold text-white">
              Commit Import
            </button>
          </div>
          {importResult && (
            <div className="rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs">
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
        <section className="space-y-4 rounded-xl border border-stone-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-stone-900">90-Minute Demand Baseline</h2>
              <p className="text-xs text-stone-600">
                Mode: <strong>{forecast.mode}</strong> · Historical comparable weekday shifts:{" "}
                {forecast.historical_observations} (minimum 4 required for walk-in baseline)
              </p>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-stone-200 text-stone-600">
                  <th className="py-2 pr-3">Bucket (IST)</th>
                  <th className="py-2 pr-3">Booked</th>
                  <th className="py-2 pr-3">Est. Walk-in</th>
                  <th className="py-2 pr-3">Predicted Demand</th>
                  <th className="py-2 pr-3">Projected Seated</th>
                  <th className="py-2">Unmet Demand</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {forecast.buckets_90m.map((b) => (
                  <tr key={b.bucket_start_utc}>
                    <td className="py-2 pr-3 font-mono">{b.local_label}</td>
                    <td className="py-2 pr-3">{b.booked_covers}</td>
                    <td className="py-2 pr-3">{b.expected_walkin_covers}</td>
                    <td className="py-2 pr-3 font-semibold">{b.predicted_demand}</td>
                    <td className="py-2 pr-3">{b.projected_seated_covers}</td>
                    <td className={`py-2 font-semibold ${b.unmet_demand > 0 ? "text-red-700" : "text-stone-500"}`}>
                      {b.unmet_demand}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {tab === "staffing" && forecast && (
        <section className="space-y-4 rounded-xl border border-stone-200 bg-white p-5 shadow-sm">
          <div>
            <h2 className="text-base font-bold text-stone-900">
              Section Workload &amp; Staffing Recommendations
            </h2>
            <p className="text-xs text-stone-600">
              Budget: {forecast.staffing.points_per_server} workload points per server ·
              Uncovered positions: <strong>{forecast.staffing.total_uncovered}</strong>
            </p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {forecast.staffing.sections.map((s) => (
              <div key={s.section_code} className="rounded-lg border border-stone-200 p-3 text-xs">
                <p className="font-bold text-stone-900">{s.section_code}</p>
                <p>Workload: {s.workload_points} pts · Required: {s.required_servers} servers</p>
                <p>Projected assigned: {s.projected_assigned} (min {s.min_coverage})</p>
              </div>
            ))}
          </div>
          <div className="space-y-2 text-xs">
            <h3 className="font-bold text-stone-800">Proposed Moves</h3>
            {forecast.staffing.proposed_moves.length === 0 ? (
              <p className="text-stone-500">No moves proposed.</p>
            ) : (
              forecast.staffing.proposed_moves.map((m, i) => (
                <p key={i} className="rounded border border-brand-200 bg-brand-50 p-2">
                  Move {m.count} server: <strong>{m.from_section} → {m.to_section}</strong>. {m.reason}
                </p>
              ))
            )}
          </div>
          <div className="space-y-2 border-t border-stone-100 pt-3">
            <label htmlFor="dec-reason" className="block text-xs font-semibold text-stone-700">
              Decision reason
            </label>
            <input
              id="dec-reason"
              value={decisionReason}
              onChange={(e) => setDecisionReason(e.target.value)}
              className="min-h-[40px] w-full rounded-lg border border-stone-300 px-3 text-xs"
            />
            <div className="flex gap-2">
              <button type="button" onClick={() => handleStaffDecision("ACCEPTED")} className="min-h-[40px] rounded-lg bg-brand-700 px-4 text-xs font-semibold text-white">
                Accept Recommendation
              </button>
              <button type="button" onClick={() => handleStaffDecision("DISMISSED")} className="min-h-[40px] rounded-lg border border-stone-300 bg-white px-4 text-xs font-semibold">
                Dismiss Recommendation
              </button>
            </div>
          </div>
        </section>
      )}
    </main>
  );
}
