"use client";

import React, { useState } from "react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ActionButton } from "@/components/ui/ActionButton";
import { useToast } from "@/components/ui/ToastProvider";

const PARTY_SIZES = [1, 2, 3, 4, 5, 6, 7, 8];

export function AddWalkInSheet({
  open,
  onClose,
  outletSlug,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  outletSlug: string;
  onCreated: () => void;
}) {
  const { pushToast } = useToast();
  const [name, setName] = useState("");
  const [partySize, setPartySize] = useState(2);
  const [phone, setPhone] = useState("");
  const [stepFree, setStepFree] = useState(false);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrMsg(null);
    const displayName = name.trim() || `Walk-in (${partySize})`;
    try {
      await apiFetch(`/public/${outletSlug}/queue`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("walkin-q"),
        body: JSON.stringify({
          guest_display_name: displayName,
          party_size: partySize,
          contact_method: "phone",
          contact_value: phone.trim() || null,
          required_features: stepFree ? ["step_free"] : [],
          optional_preferences: [],
          service_notes: notes.trim() || null,
        }),
      });
      pushToast("success", "Walk-in added to waitlist", `${displayName} · party of ${partySize}`);
      setName("");
      setPhone("");
      setNotes("");
      setStepFree(false);
      onCreated();
      onClose();
    } catch (err) {
      setErrMsg(err instanceof ApiError ? err.message : "Could not add walk-in.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <BottomSheet open={open} title="Add Walk-in" onClose={onClose}>
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        {errMsg && (
          <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900">
            {errMsg}
          </div>
        )}

        <div>
          <p className="mb-1.5 text-xs font-semibold text-tp-ink">Party size *</p>
          <div className="grid grid-cols-4 gap-1.5">
            {PARTY_SIZES.map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => setPartySize(n)}
                className={`min-h-[44px] rounded-lg border text-sm font-semibold transition ${
                  partySize === n
                    ? "border-brand-700 bg-brand-700 text-white"
                    : "border-tp-border bg-white text-tp-ink hover:bg-tp-subtle"
                }`}
              >
                {n}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label htmlFor="walkin-name" className="block text-xs font-semibold text-tp-ink">
            Guest name (optional)
          </label>
          <input
            id="walkin-name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={`Defaults to Walk-in (${partySize})`}
            className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
          />
        </div>

        <div>
          <label htmlFor="walkin-phone" className="block text-xs font-semibold text-tp-ink">
            Phone number (optional)
          </label>
          <input
            id="walkin-phone"
            type="tel"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            placeholder="+91 98450 00000"
            className="mt-1 min-h-[44px] w-full rounded-lg border border-tp-border px-3 text-sm"
          />
        </div>

        <label className="flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg border border-tp-border bg-tp-subtle/50 px-3 text-xs font-medium text-tp-ink">
          <input
            type="checkbox"
            checked={stepFree}
            onChange={(e) => setStepFree(e.target.checked)}
            className="h-4 w-4 accent-brand-700"
          />
          <span>Step-free access required</span>
        </label>

        <div>
          <label htmlFor="walkin-notes" className="block text-xs font-semibold text-tp-ink">
            Service or allergy notes (optional)
          </label>
          <textarea
            id="walkin-notes"
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Allergies, high chair, celebration…"
            className="mt-1 w-full rounded-lg border border-tp-border px-3 py-2 text-sm"
          />
        </div>

        <div className="flex gap-2 pt-2">
          <ActionButton variant="secondary" size="touch" className="flex-1" onClick={onClose}>
            Cancel
          </ActionButton>
          <ActionButton type="submit" variant="primary" size="touch" className="flex-1" loading={busy}>
            Add to Waitlist
          </ActionButton>
        </div>
      </form>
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
          <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900">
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

        <label className="flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg border border-tp-border bg-tp-subtle/50 px-3 text-xs font-medium text-tp-ink">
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
