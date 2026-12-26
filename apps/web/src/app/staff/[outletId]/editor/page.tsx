"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";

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

interface FloorSnap {
  outlet: { code: string; name: string };
  floor_version_number: number;
  sections: EditableSection[];
  tables: {
    id: string;
    label: string;
    section_code: string;
    seats: number;
    x: number;
    y: number;
    verified_features: string[];
    optional_attributes: string[];
  }[];
  combinations: {
    label: string;
    effective_seats: number;
    member_table_ids: string[];
    approved: boolean;
  }[];
}

export default function FloorEditorPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [outletName, setOutletName] = useState("");
  const [sections, setSections] = useState<EditableSection[]>([]);
  const [tables, setTables] = useState<EditableTable[]>([]);
  const [combos, setCombos] = useState<EditableCombo[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<FloorSnap>(`/outlets/${outletId}/floor`);
      setOutletName(`${res.data.outlet.code} · ${res.data.outlet.name} (v${res.data.floor_version_number})`);
      setSections(res.data.sections);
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
    } catch (err) {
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
      setStatusMsg("Draft saved. Publish to apply changes (validates active bookings first).");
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
      setStatusMsg("Floor version published successfully.");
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
        x: 60 + nextNum * 25,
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
    <main className="mx-auto max-w-5xl space-y-5 px-4 py-6">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 pb-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-brand-700">
            Manager Floor Editor (F01)
          </p>
          <h1 className="text-2xl font-bold text-stone-900">{outletName || "Floor Configuration"}</h1>
        </div>
        <div className="flex gap-2">
          <Link href={`/staff/${outletId}/floor`} className="rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs font-medium">
            ← Back to Floor
          </Link>
          <button type="button" disabled={busy} onClick={handleSaveDraft} className="rounded-lg border border-brand-700 bg-white px-3 py-2 text-xs font-semibold text-brand-800 disabled:opacity-50">
            Save Draft
          </button>
          <button type="button" disabled={busy} onClick={handlePublish} className="rounded-lg bg-brand-700 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">
            Publish Floor
          </button>
        </div>
      </header>

      {errorMsg && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          {errorMsg}
        </div>
      )}
      {statusMsg && (
        <div role="status" className="rounded-lg border border-brand-200 bg-brand-50 p-3 text-sm text-brand-900">
          {statusMsg}
        </div>
      )}

      <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
        <h2 className="mb-2 text-sm font-bold text-stone-900">Draft Preview (SVG)</h2>
        <svg viewBox="0 0 520 270" role="img" aria-label="Floor draft preview" className="w-full rounded-lg border border-stone-200 bg-stone-50">
          {tables.filter((t) => t.active).map((t, idx) => (
            <g key={idx}>
              <rect
                x={t.x}
                y={t.y}
                width={96}
                height={70}
                rx={8}
                fill={t.verified_features.includes("step_free") ? "#dcfce7" : "#e0f2fe"}
                stroke="#334155"
                strokeWidth={1.5}
              />
              <text x={t.x + 48} y={t.y + 30} textAnchor="middle" fontSize="12" fontWeight="700" fill="#0f172a">
                {t.label} ({t.seats})
              </text>
              <text x={t.x + 48} y={t.y + 48} textAnchor="middle" fontSize="9" fill="#475569">
                {t.section_code}
              </text>
            </g>
          ))}
        </svg>
      </section>

      <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-bold text-stone-900">Tables (Keyboard-Editable)</h2>
          <button type="button" onClick={addTable} className="rounded border border-stone-300 px-3 py-1 text-xs font-medium">
            + Add Table
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-stone-200 text-stone-600">
                <th className="py-2 pr-2">Label</th>
                <th className="py-2 pr-2">Section</th>
                <th className="py-2 pr-2">Seats</th>
                <th className="py-2 pr-2">X / Y</th>
                <th className="py-2 pr-2">Verified Step-Free</th>
                <th className="py-2">Active</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {tables.map((t, idx) => (
                <tr key={idx}>
                  <td className="py-2 pr-2">
                    <input
                      aria-label={`Table ${idx + 1} label`}
                      value={t.label}
                      onChange={(e) => updateTable(idx, { label: e.target.value })}
                      className="w-16 rounded border border-stone-300 px-2 py-1"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <select
                      aria-label={`Table ${t.label} section`}
                      value={t.section_code}
                      onChange={(e) => updateTable(idx, { section_code: e.target.value })}
                      className="rounded border border-stone-300 bg-white px-2 py-1"
                    >
                      {sections.map((s) => (
                        <option key={s.code} value={s.code}>{s.code}</option>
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
                      className="w-16 rounded border border-stone-300 px-2 py-1"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      aria-label={`Table ${t.label} X`}
                      type="number"
                      value={t.x}
                      onChange={(e) => updateTable(idx, { x: Number(e.target.value) })}
                      className="mr-1 w-14 rounded border border-stone-300 px-1 py-1"
                    />
                    <input
                      aria-label={`Table ${t.label} Y`}
                      type="number"
                      value={t.y}
                      onChange={(e) => updateTable(idx, { y: Number(e.target.value) })}
                      className="w-14 rounded border border-stone-300 px-1 py-1"
                    />
                  </td>
                  <td className="py-2 pr-2">
                    <input
                      aria-label={`Table ${t.label} verified step-free`}
                      type="checkbox"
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
    </main>
  );
}
