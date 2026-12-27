"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { ApiError, apiFetch } from "@/lib/api";
import type { FloorSnapshot } from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { ActionButton } from "@/components/ui/ActionButton";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

interface ForecastStaffing {
  service_date: string;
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
  decisions?: { id: string; decision: string; reason: string; decided_by: string; decided_at: string }[];
}

export default function StaffWorkloadPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [staffingData, setStaffingData] = useState<ForecastStaffing | null>(null);
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const fl = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor`);
      setSnapshot(fl.data);
      setAuthRequired(false);
      setSyncState("live");
      const sdate = fl.data.current_shift?.service_date || new Date().toISOString().slice(0, 10);
      const fc = await apiFetch<ForecastStaffing>(`/outlets/${outletId}/forecast?date=${sdate}`);
      setStaffingData(fc.data);
      setLastSyncedAt(new Date().toISOString());
      setErrorMsg(null);
    } catch (err) {
      setSyncState("stale");
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        return;
      }
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load staffing data.");
    }
  }, [outletId]);

  useEffect(() => {
    void load();
  }, [load]);

  const recordDecision = async (decision: "ACCEPTED" | "DISMISSED") => {
    if (!staffingData) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/staffing-decisions`, {
        method: "POST",
        body: JSON.stringify({
          service_date: staffingData.service_date,
          decision,
          reason: `Reviewed on Staff workspace (${decision.toLowerCase()})`,
          recommendation_summary: staffingData.staffing,
        }),
      });
      setInfoMsg(`Decision recorded: ${decision}`);
      await load();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not record decision.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Staff"}
      organizationName={snapshot?.organization_name}
      role={snapshot?.actor_role || "manager"}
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
        <LoadingState label="Loading staff coverage…" />
      ) : (
        <div className="mx-auto max-w-5xl space-y-4">
          <div>
            <h1 className="text-xl font-bold text-tp-ink">Staff &amp; Section Coverage</h1>
            <p className="text-xs text-tp-muted">
              Workload budget: {staffingData?.staffing.points_per_server ?? "—"} points per server ·
              Uncovered positions: <strong>{staffingData?.staffing.total_uncovered ?? "—"}</strong>
            </p>
          </div>

          {errorMsg && <ErrorState title="Unable to load staffing" description={errorMsg} />}
          {infoMsg && (
            <div role="status" className="rounded-lg border border-brand-200 bg-brand-50 p-3 text-xs font-medium text-brand-900">
              {infoMsg}
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {staffingData?.staffing.sections.map((s) => (
              <div key={s.section_code} className="rounded-panel border border-tp-border bg-white p-4 shadow-subtle">
                <p className="text-sm font-bold text-tp-ink">{s.section_code}</p>
                <p className="mt-1 text-xs text-tp-muted">
                  Workload: <strong className="text-tp-ink">{s.workload_points} pts</strong>
                </p>
                <p className="text-xs text-tp-muted">
                  Required: <strong className="text-tp-ink">{s.required_servers}</strong> · Assigned:{" "}
                  <strong className="text-tp-ink">{s.projected_assigned}</strong> (min {s.min_coverage})
                </p>
              </div>
            ))}
          </div>

          <section className="rounded-panel border border-tp-border bg-white p-4 shadow-subtle space-y-3">
            <h2 className="text-sm font-semibold text-tp-ink">Proposed Reallocations</h2>
            {(staffingData?.staffing.proposed_moves.length || 0) === 0 ? (
              <p className="text-xs text-tp-muted">No staff moves currently recommended.</p>
            ) : (
              staffingData?.staffing.proposed_moves.map((m, i) => (
                <div key={i} className="rounded-lg border border-brand-200 bg-brand-50 p-3 text-xs text-brand-900">
                  Move {m.count} server: <strong>{m.from_section} → {m.to_section}</strong>. {m.reason}
                </div>
              ))
            )}
            {(staffingData?.staffing.uncovered_positions?.length || 0) > 0 && (
              <div className="space-y-2 border-t border-tp-border pt-3">
                <h3 className="text-xs font-semibold text-red-900">Uncovered Positions</h3>
                {staffingData?.staffing.uncovered_positions.map((u, i) => (
                  <div key={i} className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900">
                    <strong>{u.section_code}</strong>: {u.uncovered_count} uncovered — {u.reason}
                  </div>
                ))}
              </div>
            )}
            <div className="flex gap-2 pt-1">
              <ActionButton
                variant="primary"
                size="sm"
                disabled={busy || syncState === "stale"}
                loading={busy}
                onClick={() => void recordDecision("ACCEPTED")}
              >
                Accept Recommendation
              </ActionButton>
              <ActionButton
                variant="secondary"
                size="sm"
                disabled={busy || syncState === "stale"}
                loading={busy}
                onClick={() => void recordDecision("DISMISSED")}
              >
                Dismiss Recommendation
              </ActionButton>
            </div>
            {(staffingData?.decisions?.length || 0) > 0 && (
              <div className="space-y-1 border-t border-tp-border pt-3">
                <h3 className="text-xs font-semibold text-tp-ink">Recent Decisions</h3>
                <ul className="space-y-1 text-xs text-tp-muted">
                  {staffingData?.decisions?.slice(0, 5).map((d) => (
                    <li key={d.id}>
                      <strong className="text-tp-ink">{d.decision}</strong> — {d.reason} ({d.decided_by})
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        </div>
      )}
    </ApplicationShell>
  );
}
