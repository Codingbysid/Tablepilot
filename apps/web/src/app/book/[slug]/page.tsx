"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ApiError,
  apiFetch,
  formatIstDateTime,
  newIdempotencyKey,
} from "@/lib/api";
import { AssistantPanel } from "@/components/AssistantPanel";

interface SlotItem {
  start_utc: string;
  local_time: string;
  local_date: string;
  available: boolean;
  relaxed_preferences: string[];
  guaranteed_features: string[];
  disclosure: string | null;
}

interface AvailabilityResponse {
  service_date: string;
  timezone: string;
  party_size: number;
  unknown_requirements: string[];
  needs_staff_review: boolean;
  review_reason: string | null;
  slots: SlotItem[];
  policy?: {
    dining_minutes: number;
    reset_minutes: number;
    hold_ttl_seconds: number;
    late_grace_minutes: number;
    early_checkin_minutes: number;
  };
  outlet: {
    slug: string;
    code: string;
    name: string;
    timezone: string;
    support_contact: string;
    sales_paused: boolean;
  };
}

interface HoldResponse {
  id: string;
  outlet_slug: string;
  reference_code: string;
  status: string;
  party_size: number;
  service_date: string;
  scheduled_start_utc: string;
  local_start: string;
  timezone: string;
  hold_expires_at: string;
  required_features: string[];
  optional_preferences: string[];
  relaxed_preferences: string[];
  version: number;
  management_token?: string;
}

const REQUIRED_OPTIONS = [
  { id: "step_free", label: "Step-free access (verified route)" },
  { id: "high_chair", label: "High chair" },
  { id: "accessible_restroom", label: "Accessible restroom" },
];

const PREFERENCE_OPTIONS = [
  { id: "rooftop", label: "Rooftop" },
  { id: "window", label: "Window" },
  { id: "indoor", label: "Indoor" },
  { id: "quiet", label: "Quiet corner" },
];

export default function BookOutletPage() {
  const params = useParams<{ slug: string }>();
  const slug = params.slug;

  const [serviceDate, setServiceDate] = useState("");
  const [partySize, setPartySize] = useState(4);
  const [requiredFeatures, setRequiredFeatures] = useState<string[]>([]);
  const [customReq, setCustomReq] = useState("");
  const [optionalPrefs, setOptionalPrefs] = useState<string[]>([]);
  const [serviceNotes, setServiceNotes] = useState("");

  const [availability, setAvailability] = useState<AvailabilityResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [hold, setHold] = useState<HoldResponse | null>(null);
  const [secondsLeft, setSecondsLeft] = useState<number>(0);
  const [guestName, setGuestName] = useState("");
  const [contactMethod, setContactMethod] = useState<"phone" | "email" | "whatsapp">("phone");
  const [contactValue, setContactValue] = useState("");
  const [confirmed, setConfirmed] = useState<HoldResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [savedToken, setSavedToken] = useState<string | null>(null);

  const toggleItem = (list: string[], setList: (v: string[]) => void, id: string) => {
    setList(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  };

  const loadAvailability = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams({
        party_size: String(partySize),
      });
      if (serviceDate) qs.set("date", serviceDate);
      const allReq = [...requiredFeatures];
      if (customReq.trim()) allReq.push(customReq.trim().toLowerCase());
      for (const f of allReq) qs.append("required_features", f);
      for (const p of optionalPrefs) qs.append("optional_preferences", p);

      const res = await apiFetch<AvailabilityResponse>(`/public/${slug}/availability?${qs}`);
      setAvailability(res.data);
      if (!serviceDate && res.data.service_date) {
        setServiceDate(res.data.service_date);
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load availability.");
    } finally {
      setLoading(false);
    }
  }, [slug, serviceDate, partySize, requiredFeatures, customReq, optionalPrefs]);

  useEffect(() => {
    void loadAvailability();
  }, [loadAvailability]);

  useEffect(() => {
    if (!hold || confirmed) return;
    const expiryMs = new Date(hold.hold_expires_at).getTime();
    const tick = () => {
      const remaining = Math.max(0, Math.round((expiryMs - Date.now()) / 1000));
      setSecondsLeft(remaining);
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [hold, confirmed]);

  const handleSelectSlot = async (slot: SlotItem) => {
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const allReq = [...requiredFeatures];
      if (customReq.trim()) allReq.push(customReq.trim().toLowerCase());
      const res = await apiFetch<HoldResponse>(`/public/${slug}/holds`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("hold"),
        body: JSON.stringify({
          start_utc: slot.start_utc,
          party_size: partySize,
          required_features: allReq,
          optional_preferences: optionalPrefs,
          service_notes: serviceNotes.trim() || null,
        }),
      });
      setHold(res.data);
      setSavedToken(res.data.management_token || null);
      // Demo hold countdown uses policy TTL seconds (180s) for local display if demo clock is in 2027
      setSecondsLeft(availability?.policy?.hold_ttl_seconds ?? 180);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not hold slot.");
      await loadAvailability();
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!hold) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch<HoldResponse>(`/holds/${hold.id}/confirm`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("confirm"),
        body: JSON.stringify({
          guest_display_name: guestName.trim(),
          contact_method: contactMethod,
          contact_value: contactValue.trim(),
          service_notes: serviceNotes.trim() || null,
        }),
      });
      setConfirmed(res.data);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not confirm booking.");
      if (err instanceof ApiError && err.status === 410) {
        setHold(null);
        await loadAvailability();
      }
    } finally {
      setSubmitting(false);
    }
  };

  const manageUrl = savedToken ? `/manage/${encodeURIComponent(savedToken)}` : null;

  return (
    <main className="mx-auto max-w-2xl px-4 py-6 sm:px-6">
      <div className="mb-4 flex items-center justify-between gap-2">
        <Link href="/" className="text-xs font-medium text-[#a3ff52] hover:underline">
          ← Home
        </Link>
        <Link
          href={`/queue/${slug}`}
          className="text-xs font-medium text-slate-300 hover:text-white hover:underline"
        >
          Walk-in waitlist
        </Link>
      </div>

      <header className="mb-6 space-y-1">
        <p className="text-xs font-semibold uppercase tracking-wide text-[#a3ff52]">
          {availability?.outlet.code || slug.toUpperCase()} · Asia/Kolkata
        </p>
        <h1 className="text-2xl font-bold text-slate-100">
          {availability?.outlet.name || "Reserve a table"}
        </h1>
        <p className="text-xs text-slate-300">
          Online holds last 3 minutes. Dining window is 75 min + 10 min reset. Need
          help? {availability?.outlet.support_contact || "Contact front desk"}.
        </p>
      </header>

      {errorMsg && (
        <div
          role="alert"
          className="mb-4 rounded-lg border border-rose-400/35 bg-rose-500/12 p-3 text-sm text-rose-200"
        >
          {errorMsg}
        </div>
      )}

      {confirmed ? (
        <section
          aria-live="polite"
          className="space-y-4 rounded-xl border border-[#a3ff52]/30 bg-[#a3ff52]/10 p-5"
        >
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-[#a3ff52]">
              Booking Confirmed
            </p>
            <h2 className="mt-1 text-xl font-bold text-slate-100">
              Reference: {confirmed.reference_code}
            </h2>
          </div>
          <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs text-slate-300">When (local time)</dt>
              <dd className="font-medium text-slate-100">
                {formatIstDateTime(confirmed.scheduled_start_utc)}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-300">Party size</dt>
              <dd className="font-medium text-slate-100">{confirmed.party_size} guests</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-300">Guaranteed features</dt>
              <dd className="font-medium text-slate-100">
                {confirmed.required_features.length > 0
                  ? confirmed.required_features.join(", ")
                  : "Standard seating"}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-300">Notifications</dt>
              <dd className="font-medium text-slate-100">
                Simulated locally (no message sent)
              </dd>
            </div>
          </dl>

          {manageUrl && (
            <div className="rounded-lg border border-[#a3ff52]/30 bg-[#0f141b] p-3">
              <p className="text-xs font-semibold text-slate-100">
                Save your private management link
              </p>
              <p className="mt-1 text-xs text-slate-300">
                Keep this link available to edit or cancel before check-in. No app
                install required.
              </p>
              <Link
                href={manageUrl}
                className="mt-2 inline-flex min-h-[44px] items-center justify-center rounded-lg bg-[#a3ff52] px-4 py-2 text-sm font-semibold text-[#090c10] font-semibold hover:bg-[#b6ff75]"
              >
                Manage Booking
              </Link>
            </div>
          )}

          <button
            type="button"
            onClick={() => {
              setConfirmed(null);
              setHold(null);
              void loadAvailability();
            }}
            className="min-h-[44px] rounded-lg border border-white/15 bg-[#0f141b] px-4 py-2 text-sm font-medium text-slate-100 hover:bg-[#1a2330]"
          >
            Make another reservation
          </button>
        </section>
      ) : hold ? (
        <section className="space-y-4 rounded-xl border border-white/10 bg-[#0f141b] p-5 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-stone-100 pb-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-amber-300">
                Table Held · Pending Confirmation
              </p>
              <h2 className="text-lg font-bold text-slate-100">
                {formatIstDateTime(hold.scheduled_start_utc)}
              </h2>
              <p className="text-xs text-slate-300">
                {hold.party_size} guests · Hold ref {hold.reference_code}
              </p>
            </div>
            <div
              role="timer"
              aria-live="polite"
              className="rounded-lg bg-amber-500/12 px-3 py-1.5 text-center"
            >
              <span className="block text-[10px] font-semibold uppercase text-amber-300">
                Hold expires in
              </span>
              <span className="font-mono text-base font-bold text-amber-200">
                {Math.floor(secondsLeft / 60)}:
                {String(secondsLeft % 60).padStart(2, "0")}
              </span>
            </div>
          </div>

          {hold.relaxed_preferences.length > 0 && (
            <p className="rounded-lg border border-amber-400/35 bg-amber-500/12 p-2.5 text-xs text-amber-200">
              Preference relaxed: {hold.relaxed_preferences.join(", ")}. Your required
              accessibility features are still guaranteed.
            </p>
          )}

          <form onSubmit={handleConfirm} className="space-y-4">
            <div>
              <label htmlFor="guest-name" className="block text-sm font-medium text-slate-100">
                Display name
              </label>
              <input
                id="guest-name"
                type="text"
                required
                value={guestName}
                onChange={(e) => setGuestName(e.target.value)}
                placeholder="e.g. Meera Iyer"
                className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 px-3 text-sm"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="contact-method" className="block text-sm font-medium text-slate-100">
                  Contact method
                </label>
                <select
                  id="contact-method"
                  value={contactMethod}
                  onChange={(e) =>
                    setContactMethod(e.target.value as "phone" | "email" | "whatsapp")
                  }
                  className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 bg-[#0f141b] px-3 text-sm"
                >
                  <option value="phone">Phone</option>
                  <option value="email">Email</option>
                  <option value="whatsapp">WhatsApp</option>
                </select>
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="contact-value" className="block text-sm font-medium text-slate-100">
                  Contact detail
                </label>
                <input
                  id="contact-value"
                  type="text"
                  required
                  value={contactValue}
                  onChange={(e) => setContactValue(e.target.value)}
                  placeholder="+91 90000 00000"
                  className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 px-3 text-sm"
                />
              </div>
            </div>

            <div className="rounded-lg border border-white/10 bg-[#090c10] p-3 text-xs text-slate-200">
              <p className="font-semibold text-slate-100">Service policy</p>
              <p className="mt-1">
                Early check-in opens 15 minutes before your slot. After 10 minutes late
                the host reviews the table before releasing it. Allergy notes require
                staff acknowledgement; this app does not guarantee food safety.
              </p>
            </div>

            <div className="flex flex-wrap gap-3">
              <button
                type="submit"
                disabled={submitting}
                className="min-h-[44px] flex-1 rounded-lg bg-[#a3ff52] px-4 py-2 text-sm font-semibold text-[#090c10] font-semibold hover:bg-[#b6ff75] disabled:opacity-50"
              >
                {submitting ? "Confirming..." : "Confirm Booking"}
              </button>
              <button
                type="button"
                onClick={() => setHold(null)}
                className="min-h-[44px] rounded-lg border border-white/15 bg-[#0f141b] px-4 py-2 text-sm font-medium text-slate-100"
              >
                Change time
              </button>
            </div>
          </form>
        </section>
      ) : (
        <div className="space-y-6">
          <section
            aria-label="Search criteria"
            className="space-y-4 rounded-xl border border-white/10 bg-[#0f141b] p-4 shadow-sm sm:p-5"
          >
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="service-date" className="block text-sm font-medium text-slate-100">
                  Date
                </label>
                <input
                  id="service-date"
                  type="date"
                  value={serviceDate}
                  onChange={(e) => setServiceDate(e.target.value)}
                  className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 px-3 text-sm"
                />
              </div>
              <div>
                <label htmlFor="party-size" className="block text-sm font-medium text-slate-100">
                  Party size
                </label>
                <select
                  id="party-size"
                  value={partySize}
                  onChange={(e) => setPartySize(Number(e.target.value))}
                  className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 bg-[#0f141b] px-3 text-sm"
                >
                  {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => (
                    <option key={n} value={n}>
                      {n} {n === 1 ? "guest" : "guests"}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <fieldset className="rounded-lg border border-[#a3ff52]/35 bg-[#141b24] p-3">
              <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-100">
                Required access &amp; seating features (mandatory)
              </legend>
              <p className="mb-2 text-xs text-slate-300">
                Verified requirements are strictly enforced and never overridden by
                preferences.
              </p>
              <div className="space-y-2">
                {REQUIRED_OPTIONS.map((opt) => (
                  <label
                    key={opt.id}
                    className="flex min-h-[36px] items-center gap-2 text-sm text-slate-100"
                  >
                    <input
                      type="checkbox"
                      checked={requiredFeatures.includes(opt.id)}
                      onChange={() =>
                        toggleItem(requiredFeatures, setRequiredFeatures, opt.id)
                      }
                      className="h-4 w-4 rounded border-stone-400 text-[#a3ff52]"
                    />
                    {opt.label}
                  </label>
                ))}
                <div className="pt-1">
                  <label htmlFor="custom-req" className="block text-xs text-slate-300">
                    Other requirement (escalates to staff)
                  </label>
                  <input
                    id="custom-req"
                    type="text"
                    value={customReq}
                    onChange={(e) => setCustomReq(e.target.value)}
                    placeholder="e.g. wheelchair_lift"
                    className="mt-1 min-h-[40px] w-full rounded-lg border border-white/15 bg-[#0f141b] px-3 text-xs"
                  />
                </div>
              </div>
            </fieldset>

            <fieldset className="rounded-lg border border-white/10 bg-[#090c10] p-3">
              <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-200">
                Optional seating preferences
              </legend>
              <p className="mb-2 text-xs text-slate-300">
                May be relaxed with clear disclosure if unavailable.
              </p>
              <div className="grid grid-cols-2 gap-2">
                {PREFERENCE_OPTIONS.map((opt) => (
                  <label
                    key={opt.id}
                    className="flex min-h-[36px] items-center gap-2 text-sm text-slate-100"
                  >
                    <input
                      type="checkbox"
                      checked={optionalPrefs.includes(opt.id)}
                      onChange={() =>
                        toggleItem(optionalPrefs, setOptionalPrefs, opt.id)
                      }
                      className="h-4 w-4 rounded border-stone-400 text-[#a3ff52]"
                    />
                    {opt.label}
                  </label>
                ))}
              </div>
            </fieldset>

            <div>
              <label htmlFor="service-notes" className="block text-sm font-medium text-slate-100">
                Allergy or service notes (requires staff acknowledgement)
              </label>
              <textarea
                id="service-notes"
                rows={2}
                value={serviceNotes}
                onChange={(e) => setServiceNotes(e.target.value)}
                placeholder="Share severe allergies or assistance notes"
                className="mt-1 w-full rounded-lg border border-white/15 px-3 py-2 text-sm"
              />
              <p className="mt-1 text-xs text-slate-300">
                Important: the app cannot guarantee food safety. Staff must acknowledge
                allergy notes before service.
              </p>
            </div>
          </section>

          <AssistantPanel
            endpoint={`/public/${slug}/assistant`}
            title="Ask TablePilot AI"
            placeholder="e.g. Is a step-free table for 4 free on 2027-01-09?"
            helperText="Checks live availability only. Cannot book, modify, or guarantee food safety."
          />

          <section aria-labelledby="slots-heading" className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 id="slots-heading" className="text-base font-semibold text-slate-100">
                Available times ({serviceDate})
              </h2>
              {loading && <span className="text-xs text-slate-400">Checking...</span>}
            </div>

            {availability?.needs_staff_review ? (
              <div
                role="status"
                className="rounded-xl border border-amber-400/45 bg-amber-500/12 p-4 text-sm text-amber-100"
              >
                <p className="font-semibold">Staff confirmation needed</p>
                <p className="mt-1 text-xs">
                  {availability.review_reason === "UNKNOWN_REQUIREMENT_NEEDS_STAFF"
                    ? `We need our team to verify: ${availability.unknown_requirements.join(", ")}.`
                    : availability.review_reason === "OVERSIZED_PARTY_NEEDS_STAFF"
                      ? "Parties larger than our online limit require staff assistance."
                      : "No verified table matches this requirement right now."}
                </p>
                <p className="mt-2 text-xs font-medium">
                  Contact: {availability.outlet.support_contact}
                </p>
              </div>
            ) : availability && availability.slots.length === 0 ? (
              <div className="rounded-xl border border-white/10 bg-[#0f141b] p-4 text-sm text-slate-200">
                No online slots available for this date and requirement combination.
                Try another date, smaller party size, or contact{" "}
                {availability.outlet.support_contact}.
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                {availability?.slots.map((slot) => (
                  <button
                    key={slot.start_utc}
                    type="button"
                    disabled={submitting}
                    onClick={() => handleSelectSlot(slot)}
                    className="flex min-h-[56px] flex-col items-start justify-center rounded-xl border border-white/10 bg-[#0f141b] px-3 py-2 text-left transition hover:border-[#a3ff52]/60 hover:bg-[#a3ff52]/10 disabled:opacity-50"
                  >
                    <span className="text-sm font-semibold text-slate-100">
                      {slot.local_time} IST
                    </span>
                    {slot.disclosure ? (
                      <span className="mt-0.5 text-[11px] leading-tight text-amber-300">
                        {slot.disclosure}
                      </span>
                    ) : (
                      <span className="mt-0.5 text-[11px] text-[#a3ff52]">
                        All options matched
                      </span>
                    )}
                  </button>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </main>
  );
}
