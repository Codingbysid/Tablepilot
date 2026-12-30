"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { ApiError, apiFetch } from "@/lib/api";
import type { FloorSnapshot } from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

interface IntegrationRow {
  name: string;
  state: string;
  mode: string;
}

interface HealthResponse {
  pending_reconciliation: number;
  integrations: IntegrationRow[];
  note: string;
}

const STATE_LABEL: Record<string, string> = {
  CONNECTED: "Connected",
  SIMULATED: "Simulated",
  CONFIGURATION_REQUIRED: "Configuration required",
  DEGRADED: "Degraded",
  DISCONNECTED: "Disconnected",
};

export default function IntegrationHealthPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;
  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const fl = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/context`);
      setSnapshot(fl.data);
      const hr = await apiFetch<HealthResponse>(`/outlets/${outletId}/integrations/health`);
      setHealth(hr.data);
      setAuthRequired(false);
      setSyncState("live");
      setLastSyncedAt(new Date().toISOString());
      setErrorMsg(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setSyncState("stale");
        return;
      }
      setSyncState("stale");
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load integration health.");
    }
  }, [outletId]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Integrations"}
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
      {!health && !errorMsg ? (
        <LoadingState label="Loading integration health…" />
      ) : errorMsg && !health ? (
        <ErrorState title="Integration health unavailable" description={errorMsg} />
      ) : (
        <div className="mx-auto max-w-4xl space-y-4">
          <div>
            <h1 className="text-xl font-bold text-tp-ink">Integration health</h1>
            <p className="text-xs text-tp-muted">
              Simulated providers are never shown as connected. Pending reconciliation:{" "}
              <strong>{health?.pending_reconciliation ?? 0}</strong>
            </p>
          </div>
          <div className="overflow-x-auto rounded-panel border border-tp-border bg-[#0f141b] shadow-subtle">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-tp-border text-xs text-tp-muted">
                  <th className="px-3 py-2">Partner</th>
                  <th className="px-3 py-2">State</th>
                  <th className="px-3 py-2">Mode</th>
                </tr>
              </thead>
              <tbody>
                {(health?.integrations || []).map((row) => (
                  <tr key={row.name} className="border-b border-tp-border last:border-0">
                    <td className="px-3 py-2 font-medium text-tp-ink">{row.name}</td>
                    <td className="px-3 py-2">{STATE_LABEL[row.state] || row.state}</td>
                    <td className="px-3 py-2 text-tp-muted">{row.mode}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {health?.note && <p className="text-xs text-tp-muted">{health.note}</p>}
        </div>
      )}
    </ApplicationShell>
  );
}
