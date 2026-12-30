"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";

interface Commitment {
  id: string;
  source: "swiggy_dineout" | "zomato" | "district";
  external_booking_id: string;
  status: string;
  guest_name: string;
  party_size: number;
  scheduled_at: string;
  is_discount_voucher_only: boolean;
  conflict_reason: string | null;
  interval_paused_until: string | null;
}

const SOURCE_LABELS: Record<string, { label: string; cls: string }> = {
  swiggy_dineout: { label: "Swiggy Dineout", cls: "bg-orange-100 text-orange-900" },
  zomato: { label: "Zomato", cls: "bg-rose-500/20 text-rose-200" },
  district: { label: "District", cls: "bg-violet-500/15 text-violet-200" },
};

export function AggregatorReconciliationPanel({
  outletId,
  onChanged,
}: {
  outletId: string;
  onChanged: () => void;
}) {
  const [items, setItems] = useState<Commitment[]>([]);
  const [showImport, setShowImport] = useState(false);
  const [rawText, setRawText] = useState(
    "Swiggy Dineout booking #SWG-9901\nGuest: Kavya Menon\nParty: 4\nDate: 2027-01-09 20:00\nRequirement: step-free"
  );
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<{ commitments: Commitment[] }>(
        `/outlets/${outletId}/aggregators/commitments`
      );
      setItems(res.data.commitments);
    } catch {
      // ignore initial auth race
    }
  }, [outletId]);

  useEffect(() => {
    void load();
  }, [load]);

  const simulateConflict = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const res = await apiFetch<{ status: string; external_booking_id: string }>(
        `/outlets/${outletId}/aggregators/simulate`,
        {
          method: "POST",
          body: JSON.stringify({
            source: "district",
            guest_name: "District Conflict Guest",
            party_size: 4,
            scheduled_at: "2027-01-09T20:00:00+05:30",
            required_features: ["step_free"],
          }),
        }
      );
      setMsg(`Simulated District booking ${res.data.external_booking_id} (${res.data.status}).`);
      await load();
      onChanged();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Simulation failed.");
    } finally {
      setBusy(false);
    }
  };

  const resolve = async (id: string) => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/aggregators/commitments/${id}/resolve`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("resolve"),
        body: JSON.stringify({
          resolution_action: "mark_contacted_resolved",
          resolution_note: "Guest contacted and offered next safe slot",
        }),
      });
      setMsg("External conflict resolved. Online interval pause lifted.");
      await load();
      onChanged();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Resolve failed.");
    } finally {
      setBusy(false);
    }
  };

  const runPasteImport = async (mode: "PREVIEW" | "COMMIT") => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const res = await apiFetch<{ mode: string; parsed: Record<string, unknown>; result?: { status: string } }>(
        `/outlets/${outletId}/aggregators/parse-import`,
        {
          method: "POST",
          idempotencyKey: mode === "COMMIT" ? newIdempotencyKey("paste") : undefined,
          body: JSON.stringify({ raw_text: rawText, mode }),
        }
      );
      setPreview(res.data.parsed);
      if (mode === "COMMIT") {
        setMsg(`Imported aggregator booking (${res.data.result?.status || "DONE"}).`);
        await load();
        onChanged();
      }
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Parse/import failed.");
    } finally {
      setBusy(false);
    }
  };

  const conflicts = items.filter((i) => i.status === "NEEDS_REVIEW");

  return (
    <section
      aria-label="External aggregator channels and conflicts"
      className="space-y-3 rounded-xl border border-white/10 bg-[#0f141b] p-4 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-bold text-slate-100">
            Aggregator Channels (Swiggy Dineout · Zomato · District)
          </h2>
          <p className="text-xs text-slate-300">
            Conflicts pause online confirmations for the overlapping window until resolved.
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <button
            type="button"
            disabled={busy}
            onClick={() => setShowImport((v) => !v)}
            className="rounded-lg border border-white/15 bg-[#0f141b] px-3 py-1.5 font-medium hover:bg-[#1a2330]"
          >
            {showImport ? "Hide Quick-Import" : "Quick-Import Paste"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void simulateConflict()}
            className="rounded-lg border border-violet-400/35 bg-violet-500/12 px-3 py-1.5 font-semibold text-violet-100 hover:bg-violet-500/20"
          >
            Simulate Conflicting District Booking
          </button>
        </div>
      </div>

      {err && (
        <div role="alert" className="rounded border border-rose-400/35 bg-rose-500/12 p-2 text-xs text-rose-200">
          {err}
        </div>
      )}
      {msg && (
        <div role="status" className="rounded border border-[#a3ff52]/30 bg-[#a3ff52]/10 p-2 text-xs text-[#a3ff52]">
          {msg}
        </div>
      )}

      {conflicts.length > 0 && (
        <div
          role="alert"
          data-testid="external-conflicts-banner"
          className="space-y-2 rounded-lg border-2 border-rose-400/45 bg-rose-500/12 p-3"
        >
          <p className="text-xs font-bold uppercase tracking-wide text-rose-200">
            External Conflicts Requiring Reconciliation ({conflicts.length}) — Overlapping Window Paused
          </p>
          {conflicts.map((c) => {
            const meta = SOURCE_LABELS[c.source] || { label: c.source, cls: "bg-[#141b24] text-slate-100" };
            return (
              <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-[#0f141b] p-2.5 text-xs">
                <div>
                  <span className={`mr-2 rounded-full px-2 py-0.5 text-[10px] font-semibold ${meta.cls}`}>
                    {meta.label}
                  </span>
                  <strong>{c.external_booking_id}</strong> · {c.guest_name} ({c.party_size})
                  <p className="mt-0.5 text-rose-300">{c.conflict_reason}</p>
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void resolve(c.id)}
                  className="min-h-[36px] rounded-lg bg-[#a3ff52] px-3 font-semibold text-[#090c10] font-semibold hover:bg-[#b6ff75]"
                >
                  Resolve Conflict
                </button>
              </div>
            );
          })}
        </div>
      )}

      {showImport && (
        <div className="space-y-2 rounded-lg border border-white/10 bg-[#090c10] p-3 text-xs">
          <label htmlFor="agg-paste" className="block font-semibold text-slate-100">
            Paste Swiggy Dineout / Zomato / District notification
          </label>
          <textarea
            id="agg-paste"
            rows={4}
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            className="w-full rounded border border-white/15 bg-[#0f141b] p-2 font-mono text-xs"
          />
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void runPasteImport("PREVIEW")}
              className="rounded border border-white/15 bg-[#0f141b] px-3 py-1.5 font-medium"
            >
              Preview Parse
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void runPasteImport("COMMIT")}
              className="rounded bg-[#a3ff52] px-3 py-1.5 font-semibold text-[#090c10] font-semibold"
            >
              Commit Import
            </button>
          </div>
          {preview && (
            <pre className="overflow-x-auto rounded bg-[#0f141b] p-2 text-[11px] text-slate-100">
              {JSON.stringify(preview, null, 2)}
            </pre>
          )}
        </div>
      )}
    </section>
  );
}
