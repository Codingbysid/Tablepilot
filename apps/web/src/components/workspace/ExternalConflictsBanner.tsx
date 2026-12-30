"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import { ActionButton } from "@/components/ui/ActionButton";
import { useToast } from "@/components/ui/ToastProvider";

interface Commitment {
  id: string;
  source: "swiggy_dineout" | "zomato" | "district";
  external_booking_id: string;
  status: string;
  guest_name: string;
  party_size: number;
  scheduled_at: string;
  conflict_reason: string | null;
}

const SOURCE_LABELS: Record<string, string> = {
  swiggy_dineout: "Swiggy Dineout",
  zomato: "Zomato",
  district: "District",
};

/** Displays only actionable partner conflicts during normal shifts (zero simulator clutter). */
export function ExternalConflictsBanner({
  outletId,
  refreshKey,
  onResolved,
}: {
  outletId: string;
  refreshKey: number;
  onResolved: () => void;
}) {
  const { pushToast } = useToast();
  const [conflicts, setConflicts] = useState<Commitment[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<{ commitments: Commitment[] }>(
        `/outlets/${outletId}/aggregators/commitments`
      );
      setConflicts((res.data.commitments || []).filter((c) => c.status === "NEEDS_REVIEW"));
    } catch {
      setConflicts([]);
    }
  }, [outletId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const resolve = async (id: string) => {
    setBusyId(id);
    try {
      await apiFetch(`/outlets/${outletId}/aggregators/commitments/${id}/resolve`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("resolve"),
        body: JSON.stringify({
          resolution_action: "mark_contacted_resolved",
          resolution_note: "Guest contacted and offered next safe slot",
        }),
      });
      pushToast("success", "External conflict resolved", "Online interval pause lifted.");
      await load();
      onResolved();
    } catch (err) {
      pushToast("error", "Resolve failed", err instanceof ApiError ? err.message : undefined);
    } finally {
      setBusyId(null);
    }
  };

  if (conflicts.length === 0) return null;

  return (
    <div
      role="alert"
      data-testid="external-conflicts-banner"
      className="space-y-2 rounded-card border border-rose-400/40 bg-rose-500/12 p-3 text-xs text-rose-100"
    >
      <div className="flex items-center gap-1.5 font-semibold">
        <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
        <span>
          Partner booking conflicts needing review ({conflicts.length}) — overlapping online holds paused
        </span>
      </div>
      <div className="space-y-2">
        {conflicts.map((c) => (
          <div
            key={c.id}
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-400/25 bg-[#0f141b] p-2.5"
          >
            <div>
              <span className="mr-2 rounded-full border border-violet-400/35 bg-violet-500/15 px-2 py-0.5 text-[10px] font-semibold text-violet-200">
                {SOURCE_LABELS[c.source] || c.source}
              </span>
              <strong className="text-slate-100">{c.external_booking_id}</strong> · {c.guest_name} (
              {c.party_size} guests)
              {c.conflict_reason && <p className="mt-0.5 text-rose-300">{c.conflict_reason}</p>}
            </div>
            <ActionButton
              variant="primary"
              size="sm"
              loading={busyId === c.id}
              onClick={() => void resolve(c.id)}
            >
              Resolve Conflict
            </ActionButton>
          </div>
        ))}
      </div>
    </div>
  );
}
