"use client";

import React, { useEffect, useState } from "react";
import { Accessibility, CheckCircle2, Clock } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import {
  canOverrideQueuePriority,
  type DisplacedParty,
  type FloorSection,
  type PriorityViolationState,
  type StaffRole,
} from "@/lib/workspaceTypes";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ActionButton } from "@/components/ui/ActionButton";
import { useToast } from "@/components/ui/ToastProvider";

const PARTY_SIZES = [1, 2, 3, 4, 5, 6, 7, 8];

interface WalkinCandidate {
  kind: "TABLE" | "COMBINATION";
  combination_id: string | null;
  table_ids: string[];
  labels: string[];
  label: string;
  effective_seats: number;
  recommended: boolean;
  explanation: string;
}

interface WalkinPreviewResponse {
  party_size: number;
  can_seat_now: boolean;
  queue_allows_immediate?: boolean;
  outside_service_hours: boolean;
  dining_minutes: number;
  reset_minutes: number;
  wait_estimate: {
    action: string;
    range_low_minutes: number | null;
    range_high_minutes: number | null;
    estimate_status: string;
    explanation: string;
  };
  compatible_tables: WalkinCandidate[];
  compatible_combinations: WalkinCandidate[];
  blocked_tables: { table_id: string; label: string; reason: string }[];
}

export function AddWalkInSheet({
  open,
  onClose,
  outletId,
  sections = [],
  role,
  onPriorityViolation,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  outletId: string;
  outletSlug?: string;
  sections?: FloorSection[];
  role?: StaffRole;
  onPriorityViolation?: (violation: PriorityViolationState) => void;
  onCreated: () => void;
}) {
  const { pushToast } = useToast();
  const [name, setName] = useState("");
  const [partySize, setPartySize] = useState(2);
  const [phone, setPhone] = useState("");
  const [stepFree, setStepFree] = useState(false);
  const [highChair, setHighChair] = useState(false);
  const [preferredSection, setPreferredSection] = useState("");
  const [occasion, setOccasion] = useState("");
  const [notes, setNotes] = useState("");
  const [preview, setPreview] = useState<WalkinPreviewResponse | null>(null);
  const [selectedChoice, setSelectedChoice] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [priorityBlocked, setPriorityBlocked] = useState<DisplacedParty[] | null>(null);
  const [seatIdemKey, setSeatIdemKey] = useState(() => newIdempotencyKey("walkin-seat"));
  const [waitlistIdemKey, setWaitlistIdemKey] = useState(() => newIdempotencyKey("walkin-wl"));

  // Rotate idempotency keys whenever payload fields change so retries of the same intent stay idempotent
  // while switching intent (e.g. failed Seat Now -> Waitlist or edited details) never triggers 409 KEY_REUSED.
  useEffect(() => {
    setSeatIdemKey(newIdempotencyKey("walkin-seat"));
  }, [partySize, name, phone, stepFree, highChair, preferredSection, occasion, notes, selectedChoice]);

  useEffect(() => {
    setWaitlistIdemKey(newIdempotencyKey("walkin-wl"));
  }, [partySize, name, phone, stepFree, highChair, preferredSection, occasion, notes]);

  useEffect(() => {
    if (!open || !outletId) return;
    let cancelled = false;
    const qs = new URLSearchParams({ party_size: String(partySize) });
    if (stepFree) qs.append("required_features", "step_free");
    if (highChair) qs.append("required_features", "high_chair");
    if (preferredSection) qs.set("preferred_section", preferredSection);

    apiFetch<WalkinPreviewResponse>(`/outlets/${outletId}/walkin-preview?${qs}`)
      .then((res) => {
        if (cancelled) return;
        setPreview(res.data);
        const first = res.data.compatible_tables[0] || res.data.compatible_combinations[0];
        if (first) {
          setSelectedChoice(
            first.kind === "COMBINATION"
              ? `combo:${first.combination_id}`
              : `table:${first.table_ids[0]}`
          );
        } else {
          setSelectedChoice("");
        }
      })
      .catch(() => {
        if (!cancelled) setPreview(null);
      });
    return () => {
      cancelled = true;
    };
  }, [open, outletId, partySize, stepFree, highChair, preferredSection]);

  const resetForm = () => {
    setName("");
    setPhone("");
    setNotes("");
    setOccasion("");
    setStepFree(false);
    setHighChair(false);
    setPreferredSection("");
    setErrMsg(null);
    setPriorityBlocked(null);
    setSeatIdemKey(newIdempotencyKey("walkin-seat"));
    setWaitlistIdemKey(newIdempotencyKey("walkin-wl"));
  };

  const handleSeatNow = async () => {
    if (!preview?.can_seat_now || !selectedChoice) return;
    setBusy(true);
    setErrMsg(null);
    setPriorityBlocked(null);
    const displayName = name.trim() || `Walk-in · Party of ${partySize}`;
    const req: string[] = [];
    if (stepFree) req.push("step_free");
    if (highChair) req.push("high_chair");
    const prefs: string[] = [];
    const isCombo = selectedChoice.startsWith("combo:");
    const action = isCombo ? "seat_combination" : "seat_walkin";
    const payload: Record<string, unknown> = isCombo
      ? {
          combination_id: selectedChoice.replace("combo:", ""),
          party_size: partySize,
          guest_display_name: displayName,
          required_features: req,
          optional_preferences: prefs,
          service_notes: notes.trim() || undefined,
          source: "WALK_IN",
        }
      : {
          table_id: selectedChoice.replace("table:", ""),
          party_size: partySize,
          guest_display_name: displayName,
          required_features: req,
          optional_preferences: prefs,
          service_notes: notes.trim() || undefined,
        };
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: seatIdemKey,
        body: JSON.stringify({ action, payload }),
      });
      pushToast("success", "Party seated", `${displayName} · party of ${partySize}`);
      resetForm();
      onCreated();
      onClose();
    } catch (err) {
      if (err instanceof ApiError && err.code === "QUEUE_PRIORITY_VIOLATION") {
        const displaced = Array.isArray(err.details?.displaced_parties)
          ? (err.details.displaced_parties as DisplacedParty[])
          : [];
        const tableLabels = Array.isArray(err.details?.table_labels)
          ? (err.details.table_labels as string[])
          : [];
        if (canOverrideQueuePriority(role) && onPriorityViolation) {
          onPriorityViolation({
            action,
            payload,
            tableLabels,
            displacedParties: displaced,
            message: err.message,
            onSuccess: () => {
              pushToast("success", "Party seated", `${displayName} · party of ${partySize}`);
              resetForm();
              onCreated();
              onClose();
            },
          });
          return;
        }
        setPriorityBlocked(displaced);
        setErrMsg(null);
        return;
      }
      setErrMsg(err instanceof ApiError ? err.message : "Could not seat party.");
    } finally {
      setBusy(false);
    }
  };

  const handleAddToWaitlist = async () => {
    setBusy(true);
    setErrMsg(null);
    const displayName = name.trim() || `Walk-in · Party of ${partySize}`;
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: waitlistIdemKey,
        body: JSON.stringify({
          action: "staff_join_queue",
          payload: {
            guest_display_name: displayName,
            party_size: partySize,
            contact_value: phone.trim() || undefined,
            required_features: [
              ...(stepFree ? ["step_free"] : []),
              ...(highChair ? ["high_chair"] : []),
            ],
            optional_preferences: [],
            preferred_section: preferredSection || undefined,
            occasion: occasion.trim() || undefined,
            service_notes: notes.trim() || undefined,
          },
        }),
      });
      pushToast("success", "Added to waitlist", `${displayName} · party of ${partySize}`);
      resetForm();
      onCreated();
      onClose();
    } catch (err) {
      setErrMsg(err instanceof ApiError ? err.message : "Could not add walk-in.");
    } finally {
      setBusy(false);
    }
  };

  const allOptions = [
    ...(preview?.compatible_tables || []),
    ...(preview?.compatible_combinations || []),
  ];

  return (
    <BottomSheet open={open} title="Add Walk-in" onClose={onClose}>
      <div className="space-y-4">
        {errMsg && (
          <div role="alert" className="rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-xs text-rose-200">
            {errMsg}
          </div>
        )}
        {priorityBlocked && (
          <div
            role="alert"
            data-testid="priority-blocked-alert"
            className="rounded-lg border border-amber-400/45 bg-amber-500/12 p-3 text-xs text-amber-100"
          >
            <p className="font-semibold">Earlier waiting party has priority</p>
            <ul className="mt-1 list-disc pl-4 space-y-0.5">
              {priorityBlocked.map((p) => (
                <li key={p.queue_entry_id}>
                  <strong>{p.guest_display_name}</strong> ({p.party_size}p, {p.reference_code})
                </li>
              ))}
            </ul>
            <p className="mt-1.5">
              Seat the earlier party first or request a manager or captain override.
            </p>
          </div>
        )}

        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <span className="text-xs font-semibold text-tp-ink">Party size *</span>
            <input
              aria-label="Manual party size"
              type="number"
              min={1}
              max={30}
              value={partySize}
              onChange={(e) => setPartySize(Math.max(1, Math.min(30, Number(e.target.value) || 1)))}
              className="w-16 rounded border border-tp-border px-2 py-0.5 text-center text-xs font-semibold"
            />
          </div>
          <div className="grid grid-cols-5 gap-1.5">
            {PARTY_SIZES.map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => setPartySize(n)}
                className={`min-h-[42px] rounded-lg border text-sm font-semibold transition ${
                  partySize === n
                    ? "border-[#a3ff52]/70 bg-[#a3ff52] text-[#090c10] font-semibold"
                    : "border-tp-border bg-[#0f141b] text-tp-ink hover:bg-[#1a2330]"
                }`}
              >
                {n}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setPartySize(9)}
              className={`min-h-[42px] rounded-lg border text-sm font-semibold transition ${
                partySize >= 9
                  ? "border-[#a3ff52]/70 bg-[#a3ff52] text-[#090c10] font-semibold"
                  : "border-tp-border bg-[#0f141b] text-tp-ink hover:bg-[#1a2330]"
              }`}
            >
              9+
            </button>
          </div>
        </div>

        {/* Live backend availability calculator */}
        {preview && preview.party_size === partySize && (
          <div
            data-testid="walkin-live-preview"
            className={`space-y-2 rounded-card border p-3 text-xs ${
              preview.can_seat_now
                ? "border-emerald-400/35 bg-emerald-500/12"
                : preview.outside_service_hours
                  ? "border-rose-400/35 bg-rose-500/12"
                  : "border-amber-400/35 bg-amber-500/12"
            }`}
          >
            <div className="flex items-center gap-1.5 font-semibold text-tp-ink">
              {preview.can_seat_now ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-300" aria-hidden="true" />
              ) : (
                <Clock className="h-4 w-4 text-amber-300" aria-hidden="true" />
              )}
              <span>
                {preview.queue_allows_immediate && preview.wait_estimate.action === "SEAT_NOW"
                  ? "Ready to seat now"
                  : preview.outside_service_hours
                    ? "Service is closed"
                    : preview.wait_estimate.range_low_minutes !== null &&
                        preview.wait_estimate.range_high_minutes !== null &&
                        !(preview.wait_estimate.range_low_minutes === 0 && preview.wait_estimate.range_high_minutes === 0)
                      ? `Estimated wait: ${preview.wait_estimate.range_low_minutes}–${preview.wait_estimate.range_high_minutes} min`
                      : preview.can_seat_now
                        ? "Table available — check queue priority"
                        : "Checking with the host"}
              </span>
            </div>
            <p className="text-tp-muted">
              {preview.wait_estimate.explanation} · Typical dining: {preview.dining_minutes}m
            </p>

            {allOptions.length > 0 && (
              <div className="space-y-1 pt-1">
                <label htmlFor="walkin-table-choice" className="block text-[11px] font-semibold text-tp-ink">
                  Assign table or approved combination
                </label>
                <select
                  id="walkin-table-choice"
                  value={selectedChoice}
                  onChange={(e) => setSelectedChoice(e.target.value)}
                  className="min-h-[38px] w-full rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-xs font-medium text-tp-ink"
                >
                  {allOptions.map((opt) => {
                    const val =
                      opt.kind === "COMBINATION"
                        ? `combo:${opt.combination_id}`
                        : `table:${opt.table_ids[0]}`;
                    return (
                      <option key={val} value={val}>
                        {opt.recommended ? "Recommended · " : ""}
                        {opt.label} ({opt.effective_seats} seats
                        {opt.kind === "COMBINATION" ? " · combined" : ""})
                      </option>
                    );
                  })}
                </select>
              </div>
            )}
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="walkin-name" className="block text-xs font-semibold text-tp-ink">
              Guest name (optional)
            </label>
            <input
              id="walkin-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={`Walk-in · Party of ${partySize}`}
              className="mt-1 min-h-[40px] w-full rounded-lg border border-tp-border px-3 text-sm"
            />
          </div>
          <div>
            <label htmlFor="walkin-phone" className="block text-xs font-semibold text-tp-ink">
              Phone (optional)
            </label>
            <input
              id="walkin-phone"
              type="tel"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="+91 98450..."
              className="mt-1 min-h-[40px] w-full rounded-lg border border-tp-border px-3 text-sm"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="flex min-h-[40px] cursor-pointer items-center gap-2 rounded-lg border border-tp-border bg-[#141b24]/70 px-2.5 text-xs font-medium text-tp-ink">
            <input
              type="checkbox"
              checked={stepFree}
              onChange={(e) => setStepFree(e.target.checked)}
              className="h-4 w-4 accent-brand-700"
            />
            <Accessibility className="h-3.5 w-3.5 text-[#a3ff52]" aria-hidden="true" />
            <span>Step-free</span>
          </label>
          <label className="flex min-h-[40px] cursor-pointer items-center gap-2 rounded-lg border border-tp-border bg-[#141b24]/70 px-2.5 text-xs font-medium text-tp-ink">
            <input
              type="checkbox"
              checked={highChair}
              onChange={(e) => setHighChair(e.target.checked)}
              className="h-4 w-4 accent-brand-700"
            />
            <span>High chair</span>
          </label>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <select
            aria-label="Preferred section"
            value={preferredSection}
            onChange={(e) => setPreferredSection(e.target.value)}
            className="min-h-[38px] rounded-lg border border-tp-border bg-[#0f141b] px-2.5 text-xs"
          >
            <option value="">Any section</option>
            {sections.length > 0 ? (
              sections.map((s) => (
                <option key={s.code} value={s.code.toLowerCase()}>
                  {s.name}
                </option>
              ))
            ) : (
              <>
                <option value="indoor">Indoor</option>
                <option value="outdoor">Outdoor</option>
                <option value="rooftop">Rooftop</option>
              </>
            )}
          </select>
          <input
            type="text"
            aria-label="Special occasion"
            value={occasion}
            onChange={(e) => setOccasion(e.target.value)}
            placeholder="Occasion (optional)"
            className="min-h-[38px] rounded-lg border border-tp-border px-2.5 text-xs"
          />
        </div>

        <div>
          <label htmlFor="walkin-notes" className="block text-xs font-semibold text-tp-ink">
            Service or allergy notes (optional)
          </label>
          <textarea
            id="walkin-notes"
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Allergies, seating notes…"
            className="mt-1 w-full rounded-lg border border-tp-border px-3 py-2 text-xs"
          />
        </div>

        <div className="grid grid-cols-3 gap-2 border-t border-tp-border pt-3">
          <ActionButton variant="secondary" size="touch" onClick={onClose} disabled={busy}>
            Cancel
          </ActionButton>
          <ActionButton
            variant="warning"
            size="touch"
            loading={busy}
            disabled={Boolean(preview?.outside_service_hours)}
            onClick={() => void handleAddToWaitlist()}
          >
            Waitlist
          </ActionButton>
          <ActionButton
            variant="primary"
            size="touch"
            loading={busy}
            disabled={!preview?.can_seat_now || !selectedChoice}
            onClick={() => void handleSeatNow()}
          >
            Seat Now
          </ActionButton>
        </div>
      </div>
    </BottomSheet>
  );
}

export function NewReservationSheet({
  open,
  onClose,
  outletId,
  defaultDate,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  outletId: string;
  defaultDate: string;
  onCreated: () => void;
}) {
  const { pushToast } = useToast();
  const [name, setName] = useState("");
  const [partySize, setPartySize] = useState(2);
  const [serviceDate, setServiceDate] = useState(defaultDate);
  const [timeStr, setTimeStr] = useState("20:30");
  const [phone, setPhone] = useState("");
  const [stepFree, setStepFree] = useState(false);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [idemKey, setIdemKey] = useState(() => newIdempotencyKey("phone-bk"));

  useEffect(() => {
    if (defaultDate && !serviceDate) {
      setServiceDate(defaultDate);
    }
  }, [defaultDate, serviceDate]);

  useEffect(() => {
    setIdemKey(newIdempotencyKey("phone-bk"));
  }, [name, partySize, serviceDate, timeStr, phone, stepFree, notes]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrMsg(null);
    const iso = new Date(`${serviceDate || defaultDate}T${timeStr}:00+05:30`).toISOString();
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: idemKey,
        body: JSON.stringify({
          action: "staff_booking",
          payload: {
            source: "PHONE",
            guest_display_name: name.trim(),
            party_size: partySize,
            start_utc: iso,
            contact_value: phone.trim() || undefined,
            required_features: stepFree ? ["step_free"] : [],
            optional_preferences: [],
            service_notes: notes.trim() || undefined,
          },
        }),
      });
      pushToast("success", "Reservation saved", `${name.trim()} · ${partySize} guests at ${timeStr}`);
      setName("");
      setPhone("");
      setNotes("");
      setStepFree(false);
      setIdemKey(newIdempotencyKey("phone-bk"));
      onCreated();
      onClose();
    } catch (err) {
      // Preserve form state on rejection so host never loses entered details
      setErrMsg(err instanceof ApiError ? err.message : "Could not save reservation.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <BottomSheet open={open} title="New Reservation" onClose={onClose}>
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        {errMsg && (
          <div role="alert" className="rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-xs text-rose-200">
            {errMsg}
          </div>
        )}

        <div>
          <label htmlFor="res-name" className="block text-xs font-semibold text-tp-ink">
            Guest name *
          </label>
          <input
            id="res-name"
            type="text"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Full name"
            className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="res-size" className="block text-xs font-semibold text-tp-ink">
              Party size *
            </label>
            <input
              id="res-size"
              type="number"
              min={1}
              max={20}
              required
              value={partySize}
              onChange={(e) => setPartySize(Number(e.target.value))}
              className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
            />
          </div>
          <div>
            <label htmlFor="res-date" className="block text-xs font-semibold text-tp-ink">
              Service date *
            </label>
            <input
              id="res-date"
              type="date"
              required
              value={serviceDate || defaultDate}
              onChange={(e) => setServiceDate(e.target.value)}
              className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="res-time" className="block text-xs font-semibold text-tp-ink">
              Time (IST) *
            </label>
            <input
              id="res-time"
              type="time"
              required
              value={timeStr}
              onChange={(e) => setTimeStr(e.target.value)}
              className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
            />
          </div>
          <div>
            <label htmlFor="res-phone" className="block text-xs font-semibold text-tp-ink">
              Phone (optional)
            </label>
            <input
              id="res-phone"
              type="tel"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="+91..."
              className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
            />
          </div>
        </div>

        <label className="flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg border border-tp-border bg-[#141b24]/70 px-3 text-xs font-medium text-tp-ink">
          <input
            type="checkbox"
            checked={stepFree}
            onChange={(e) => setStepFree(e.target.checked)}
            className="h-4 w-4 accent-brand-700"
          />
          <span>Step-free access required</span>
        </label>

        <div>
          <label htmlFor="res-notes" className="block text-xs font-semibold text-tp-ink">
            Notes (optional)
          </label>
          <textarea
            id="res-notes"
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Allergy or seating notes…"
            className="mt-1 w-full rounded-lg border border-tp-border px-3 py-2 text-sm"
          />
        </div>

        <div className="flex gap-2 pt-2">
          <ActionButton variant="secondary" size="touch" className="flex-1" onClick={onClose}>
            Cancel
          </ActionButton>
          <ActionButton type="submit" variant="primary" size="touch" className="flex-1" loading={busy}>
            Save Reservation
          </ActionButton>
        </div>
      </form>
    </BottomSheet>
  );
}
