"use client";

import React, { useState } from "react";
import { Clock, RotateCcw, Wrench } from "lucide-react";
import { ApiError, apiFetch } from "@/lib/api";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ActionButton } from "@/components/ui/ActionButton";
import { ConfirmationDialog } from "@/components/ui/ConfirmationDialog";
import { useToast } from "@/components/ui/ToastProvider";
import { WhatsAppDrawer } from "@/components/WhatsAppDrawer";

/** Non-production testing workspace isolated from normal restaurant operations. */
export function DevToolsDrawer({
  open,
  onClose,
  outletId,
  outletCode,
  onChanged,
}: {
  open: boolean;
  onClose: () => void;
  outletId: string;
  outletCode: string;
  onChanged: () => void;
}) {
  const { pushToast } = useToast();
  const [busy, setBusy] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);

  const advanceClock = async (minutes: number) => {
    setBusy(true);
    try {
      await apiFetch(`/outlets/${outletId}/demo-clock`, {
        method: "POST",
        body: JSON.stringify({ advance_minutes: minutes }),
      });
      pushToast("success", `Demo clock advanced +${minutes} min`);
      onChanged();
    } catch (err) {
      pushToast("error", "Clock update failed", err instanceof ApiError ? err.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  const resetDemo = async () => {
    setBusy(true);
    try {
      await apiFetch(`/outlets/${outletId}/demo-reset`, { method: "POST" });
      pushToast("success", "Demo fixture reset to 19:30 IST");
      setConfirmReset(false);
      onChanged();
    } catch (err) {
      pushToast("error", "Reset failed", err instanceof ApiError ? err.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  const simulateDistrictConflict = async () => {
    setBusy(true);
    try {
      await apiFetch(`/outlets/${outletId}/aggregators/simulate`, {
        method: "POST",
        body: JSON.stringify({
          source: "district",
          guest_name: "District Conflict Guest",
          party_size: 4,
          scheduled_at: "2027-01-09T20:00:00+05:30",
          required_features: ["step_free"],
        }),
      });
      pushToast("info", "Simulated conflicting District booking");
      onChanged();
    } catch (err) {
      pushToast("error", "Simulation failed", err instanceof ApiError ? err.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <BottomSheet open={open} title={`Testing Workspace · ${outletCode}`} onClose={onClose}>
        <div className="space-y-5">
          <div className="rounded-card border border-amber-400/35 bg-amber-500/12 p-3 text-xs text-amber-200">
            <div className="flex items-center gap-1.5 font-semibold">
              <Wrench className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Non-production controls</span>
            </div>
            <p className="mt-1">
              These tools are strictly disabled when APP_ENV=production and never appear during live
              restaurant shifts.
            </p>
          </div>

          <section className="space-y-2 rounded-card border border-tp-border bg-[#0f141b] p-3.5">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold text-tp-ink">
              <Clock className="h-3.5 w-3.5 text-tp-muted" aria-hidden="true" />
              Demo Clock
            </h3>
            <div className="flex flex-wrap gap-2">
              <ActionButton size="sm" disabled={busy} onClick={() => void advanceClock(2)}>
                +2 min
              </ActionButton>
              <ActionButton size="sm" disabled={busy} onClick={() => void advanceClock(5)}>
                +5 min
              </ActionButton>
              <ActionButton size="sm" disabled={busy} onClick={() => void advanceClock(10)}>
                +10 min
              </ActionButton>
            </div>
            <div className="pt-2">
              <ActionButton
                size="sm"
                variant="danger"
                disabled={busy}
                icon={<RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => setConfirmReset(true)}
              >
                Reset Fixture (19:30)
              </ActionButton>
            </div>
          </section>

          <section className="space-y-2 rounded-card border border-tp-border bg-[#0f141b] p-3.5">
            <h3 className="text-xs font-semibold text-tp-ink">Partner Conflict Simulator</h3>
            <p className="text-xs text-tp-muted">
              Send a synthetic overlapping District reservation to test conflict reconciliation.
            </p>
            <ActionButton
              size="sm"
              variant="warning"
              disabled={busy}
              onClick={() => void simulateDistrictConflict()}
            >
              Simulate Conflicting District Booking
            </ActionButton>
          </section>

          <section className="rounded-card border border-tp-border bg-[#0f141b] p-3">
            <h3 className="mb-2 text-xs font-semibold text-tp-ink">WhatsApp Simulator</h3>
            <WhatsAppDrawer outletId={outletId} onChanged={onChanged} />
          </section>
        </div>
      </BottomSheet>

      <ConfirmationDialog
        open={confirmReset}
        title="Reset demo fixture?"
        description={`This restores ${outletCode} back to Saturday 19:30 IST synthetic data and clears temporary test bookings and waitlist entries for this outlet only.`}
        confirmLabel="Reset Fixture"
        tone="danger"
        loading={busy}
        onConfirm={() => void resetDemo()}
        onCancel={() => setConfirmReset(false)}
      />
    </>
  );
}
