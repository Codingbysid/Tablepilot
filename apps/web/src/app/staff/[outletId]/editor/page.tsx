"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { Plus } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import type { FloorSnapshot } from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { ActionButton } from "@/components/ui/ActionButton";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

interface EditableTable {
  physical_table_id?: string;
  label: string;
  section_code: string;
  seats: number;
  x: number;
  y: number;
  verified_features: string[];
  optional_attributes: string[];
  active: boolean;
}

interface EditableSection {
  code: string;
  name: string;
  min_coverage: number;
}

interface EditableCombo {
  label: string;
  effective_seats: number;
  member_labels: string[];
  approved: boolean;
}

export default function FloorEditorPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [sections, setSections] = useState<EditableSection[]>([]);
  const [tables, setTables] = useState<EditableTable[]>([]);
  const [combos, setCombos] = useState<EditableCombo[]>([]);
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [authRequired, setAuthRequired] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor`);
      setSnapshot(res.data);
      setAuthRequired(false);
      setSyncState("live");
      setSections(res.data.sections.map((s) => ({ code: s.code, name: s.name, min_coverage: s.min_coverage })));
      setTables(
        res.data.tables.map((t) => ({
          physical_table_id: t.id,
          label: t.label,
          section_code: t.section_code,
          seats: t.seats,
          x: t.x,
          y: t.y,
          verified_features: t.verified_features,
          optional_attributes: t.optional_attributes,
          active: true,
        }))
      );
      const idToLabel = new Map(res.data.tables.map((t) => [t.id, t.label]));
      setCombos(
        res.data.combinations.map((c) => ({
          label: c.label,
          effective_seats: c.effective_seats,
          member_labels: c.member_table_ids.map((id) => idToLabel.get(id) || id),
          approved: c.approved,
        }))
      );
      setErrorMsg(null);
    } catch (err) {
      setSyncState("stale");
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setSnapshot(null);
        return;
      }
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load floor configuration.");
    }
  }, [outletId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSaveDraft = async () => {
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/floor-draft`, {
        method: "PUT",
        idempotencyKey: newIdempotencyKey("draft"),
        body: JSON.stringify({ sections, tables, combinations: combos }),
      });
      setStatusMsg("Draft saved. Publish to apply changes after verifying active bookings.");
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not save draft.");
    } finally {
      setBusy(false);
    }
  };

  const handlePublish = async () => {
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/publish`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("publish"),
      });
      setStatusMsg("Floor layout published.");
      await load();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Publish blocked.");
    } finally {
      setBusy(false);
    }
  };

  const addTable = () => {
    const nextNum = tables.length + 1;
    setTables([
      ...tables,
      {
        label: `T${nextNum}`,
        section_code: sections[0]?.code || "MAIN",
        seats: 4,
        x: 60 + ((nextNum * 30) % 420),
        y: 120,
        verified_features: [],
        optional_attributes: [],
        active: true,
      },
    ]);
  };

  const updateTable = (idx: number, patch: Partial<EditableTable>) => {
    setTables(tables.map((t, i) => (i === idx ? { ...t, ...patch } : t)));
  };

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Floor Layout"}
      organizationName={snapshot?.organization_name}
      role={snapshot?.actor_role || "manager"}
      localTimeIso={snapshot?.as_of_utc || null}
      shiftName={snapshot?.current_shift?.name || "Dinner"}
      syncState={syncState}
      onRetry={() => void load()}
      alerts={snapshot?.alerts || []}
      demoFeaturesEnabled={Boolean(snapshot?.demo_features_enabled)}
      authRequired={authRequired}
      onDataChanged={() => void load()}
    >
      {!snapshot && !errorMsg ? (
        <LoadingState label="Loading floor layout…" />
      ) : (
        <div className="mx-auto max-w-6xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">Floor Layout</h1>
              <p className="text-xs text-tp-muted">
                {tables.length} tables · {tables.filter((t) => t.active).reduce((s, t) => s + t.seats, 0)} total seats
              </p>
            </div>
            <div className="flex gap-2">
              <ActionButton variant="secondary" disabled={busy} onClick={() => void handleSaveDraft()}>
                Save Draft
              </ActionButton>
              <ActionButton variant="primary" disabled={busy} onClick={() => void handlePublish()}>
                Publish Layout
              </ActionButton>
            </div>
          </div>

          {errorMsg && <ErrorState title="Layout error" description={errorMsg} />}
          {statusMsg && (
            <div role="status" className="rounded-lg border border-brand-200 bg-brand-50 p-3 text-xs font-medium text-brand-900">
              {statusMsg}
            </div>
          )}

          <section className="rounded-panel border border-tp-border bg-white p-4 shadow-subtle">
            <h2 className="mb-2 text-sm font-semibold text-tp-ink">Draft Preview</h2>
            <svg viewBox="0 0 1200 760" role="img" aria-label="Floor layout preview" className="max-h-[420px] w-full rounded-lg border border-tp-border bg-tp-bg">
              {tables.filter((t) => t.active).map((t, idx) => (
                <g key={idx}>
                  <rect
                    x={t.x}
                    y={t.y}
                    width={92}
                    height={68}
                    rx={10}
                    fill={t.verified_features.includes("step_free") ? "#ECFDF5" : "#EFF6FF"}
                    stroke={t.verified_features.includes("step_free") ? "#15803D" : "#1D4ED8"}
                    strokeWidth={1.5}
                  />
                  <text x={t.x + 46} y={t.y + 30} textAnchor="middle" fontSize="12" fontWeight="700" fill="#101828">
                    {t.label} ({t.seats})
                  </text>
                  <text x={t.x + 46} y={t.y + 48} textAnchor="middle" fontSize="9.5" fill="#475467">
                    {t.section_code}
                  </text>
                </g>
              ))}
            </svg>
          </section>

          <section className="rounded-panel border border-tp-border bg-white p-4 shadow-subtle">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-tp-ink">Tables</h2>
              <ActionButton size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={addTable}>
                Add Table
              </ActionButton>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-tp-border text-tp-muted">
                    <th className="py-2 pr-2">Label</th>
                    <th className="py-2 pr-2">Section</th>
                    <th className="py-2 pr-2">Seats</th>
                    <th className="py-2 pr-2">X / Y</th>
                    <th className="py-2 pr-2">Step-Free</th>
                    <th className="py-2">Active</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-tp-border">
                  {tables.map((t, idx) => (
                    <tr key={idx}>
                      <td className="py-2 pr-2">
                        <input
                          aria-label={`Table ${idx + 1} label`}
                          value={t.label}
                          onChange={(e) => updateTable(idx, { label: e.target.value })}
                          className="w-16 rounded border border-tp-border px-2 py-1"
                        />
                      </td>
                      <td className="py-2 pr-2">
                        <select
                          aria-label={`Table ${t.label} section`}
                          value={t.section_code}
                          onChange={(e) => updateTable(idx, { section_code: e.target.value })}
                          className="rounded border border-tp-border bg-white px-2 py-1"
                        >
                          {sections.map((s) => (
                            <option key={s.code} value={s.code}>{s.name}</option>
                          ))}
                        </select>
                      </td>
                      <td className="py-2 pr-2">
                        <input
                          aria-label={`Table ${t.label} seats`}
                          type="number"
                          min={1}
                          max={20}
                          value={t.seats}
                          onChange={(e) => updateTable(idx, { seats: Number(e.target.value) })}
                          className="w-16 rounded border border-tp-border px-2 py-1"
                        />
                      </td>
                      <td className="py-2 pr-2">
                        <input
                          aria-label={`Table ${t.label} X`}
                          type="number"
                          value={t.x}
                          onChange={(e) => updateTable(idx, { x: Number(e.target.value) })}
                          className="mr-1 w-16 rounded border border-tp-border px-1.5 py-1"
                        />
                        <input
                          aria-label={`Table ${t.label} Y`}
                          type="number"
                          value={t.y}
                          onChange={(e) => updateTable(idx, { y: Number(e.target.value) })}
                          className="w-16 rounded border border-tp-border px-1.5 py-1"
                        />
                      </td>
                      <td className="py-2 pr-2">
                        <input
                          aria-label={`Table ${t.label} verified step-free`}
                          type="checkbox"
                          className="h-4 w-4 accent-brand-700"
                          checked={t.verified_features.includes("step_free")}
                          onChange={(e) =>
                            updateTable(idx, {
                              verified_features: e.target.checked
                                ? Array.from(new Set([...t.verified_features, "step_free"]))
                                : t.verified_features.filter((f) => f !== "step_free"),
                            })
                          }
                        />
                      </td>
                      <td className="py-2">
                        <input
                          aria-label={`Table ${t.label} active`}
                          type="checkbox"
                          className="h-4 w-4 accent-brand-700"
                          checked={t.active}
                          onChange={(e) => updateTable(idx, { active: e.target.checked })}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </ApplicationShell>
  );
}
