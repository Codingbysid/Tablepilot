"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";

interface ServerTable {
  id: string;
  label: string;
  section_code: string;
  section_name: string;
  seats: number;
  physical_state: string;
  session: {
    id: string;
    party_size: number;
    meal_stage: string;
    elapsed_minutes: number | null;
    service_notes: string | null;
    notes_acknowledged: boolean;
    version: number;
  } | null;
}

interface FloorResponse {
  outlet: { code: string; name: string };
  section_scope: string | null;
  actor_role: string;
  tables: ServerTable[];
}

const STAGES = ["NEWLY_SEATED", "ORDERING", "DINING", "DESSERT", "PAYMENT", "FINISHING"];

export default function ServerSectionPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [data, setData] = useState<FloorResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<FloorResponse>(`/outlets/${outletId}/floor`);
      setData(res.data);
      setErrorMsg(null);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load section view.");
    }
  }, [outletId]);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(id);
  }, [load]);

  const act = async (action: string, payload: Record<string, unknown>, ifMatch?: number) => {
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
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-3xl space-y-5 px-4 py-6">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 pb-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-brand-700">
            {data?.outlet.code || "..."} · Server View ({data?.section_scope || "All Sections"})
          </p>
          <h1 className="text-2xl font-bold text-stone-900">Section Service List</h1>
          <p className="text-xs text-stone-600">
            Assigned tables and service notes only. No guest contact directory or sales
            exports.
          </p>
        </div>
        <Link
          href="/staff/login"
          className="rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs font-medium hover:bg-stone-50"
        >
          Switch Role
        </Link>
      </header>

      {errorMsg && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          {errorMsg}
        </div>
      )}

      <div className="space-y-3">
        {data?.tables.map((t) => (
          <article
            key={t.id}
            className="rounded-xl border border-stone-200 bg-white p-4 shadow-sm"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-bold text-stone-900">
                {t.label} · {t.section_name} ({t.seats} seats)
              </h2>
              <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-semibold text-stone-800">
                {t.physical_state}
              </span>
            </div>

            {t.session ? (
              <div className="mt-3 space-y-3">
                <p className="text-xs text-stone-600">
                  Party of {t.session.party_size} · Stage:{" "}
                  <strong>{t.session.meal_stage}</strong> · Elapsed:{" "}
                  {t.session.elapsed_minutes ?? 0}m
                </p>

                {t.session.service_notes && (
                  <div
                    className={`rounded-lg border p-3 text-xs ${
                      t.session.notes_acknowledged
                        ? "border-brand-200 bg-brand-50 text-brand-900"
                        : "border-amber-300 bg-amber-50 text-amber-950"
                    }`}
                  >
                    <p className="font-semibold">
                      {t.session.notes_acknowledged
                        ? "Service / allergy note acknowledged"
                        : "Pending acknowledgement required"}
                    </p>
                    <p className="mt-0.5">{t.session.service_notes}</p>
                    {!t.session.notes_acknowledged && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => act("acknowledge_notes", { session_id: t.session!.id })}
                        className="mt-2 min-h-[36px] rounded-lg bg-amber-700 px-3 py-1 font-semibold text-white"
                      >
                        Acknowledge Note
                      </button>
                    )}
                  </div>
                )}

                <div className="flex flex-wrap gap-1.5">
                  {STAGES.map((stage) => (
                    <button
                      key={stage}
                      type="button"
                      disabled={busy || t.session?.meal_stage === stage}
                      onClick={() =>
                        act(
                          "update_meal_stage",
                          { session_id: t.session!.id, meal_stage: stage },
                          t.session?.version
                        )
                      }
                      className={`min-h-[36px] rounded-lg border px-2.5 py-1 text-xs font-medium ${
                        t.session?.meal_stage === stage
                          ? "border-brand-700 bg-brand-700 text-white"
                          : "border-stone-300 bg-white text-stone-800 hover:bg-stone-50"
                      }`}
                    >
                      {stage.replaceAll("_", " ")}
                    </button>
                  ))}
                </div>

                <div className="flex flex-wrap gap-2 border-t border-stone-100 pt-2">
                  {t.physical_state !== "CLEANING" && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => act("mark_departed", { session_id: t.session!.id })}
                      className="min-h-[40px] rounded-lg bg-amber-700 px-3 text-xs font-semibold text-white"
                    >
                      Guests left
                    </button>
                  )}
                  {t.physical_state === "CLEANING" && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => act("reset_table", { session_id: t.session!.id })}
                      className="min-h-[40px] rounded-lg bg-brand-700 px-3 text-xs font-semibold text-white"
                    >
                      Table ready
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <p className="mt-2 text-xs text-stone-500">No active seating.</p>
            )}
          </article>
        ))}
      </div>
    </main>
  );
}
