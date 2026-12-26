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

interface BookingView {
  id: string;
  reference_code: string;
  status: string;
  party_size: number;
  service_date: string;
  scheduled_start_utc: string;
  scheduled_end_utc: string;
  local_start: string;
  timezone: string;
  required_features: string[];
  optional_preferences: string[];
  relaxed_preferences: string[];
  service_notes: string | null;
  notes_acknowledged: boolean;
  guest_display_name: string;
  version: number;
}

export default function ManageBookingPage() {
  const params = useParams<{ token: string }>();
  const rawToken = decodeURIComponent(params.token);

  const [booking, setBooking] = useState<BookingView | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const [partySize, setPartySize] = useState(4);
  const [localTime, setLocalTime] = useState("20:00");
  const [stepFree, setStepFree] = useState(false);
  const [notes, setNotes] = useState("");

  const loadFromToken = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const ex = await apiFetch<{ resource_type: string; resource_id: string }>(
        "/guest/sessions/exchange",
        {
          method: "POST",
          body: JSON.stringify({ token: rawToken }),
        }
      );
      if (typeof window !== "undefined") {
        window.history.replaceState({}, "", "/manage/active");
      }
      const b = await apiFetch<BookingView>(`/bookings/${ex.data.resource_id}`);
      setBooking(b.data);
      setPartySize(b.data.party_size);
      setStepFree(b.data.required_features.includes("step_free"));
      setNotes(b.data.service_notes || "");
      const timePart = b.data.local_start.slice(11, 16);
      if (timePart) setLocalTime(timePart);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError ? err.message : "Could not open management link."
      );
    } finally {
      setLoading(false);
    }
  }, [rawToken]);

  useEffect(() => {
    void loadFromToken();
  }, [loadFromToken]);

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!booking) return;
    setSaving(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const startIso = `${booking.service_date}T${localTime}:00+05:30`;
      const req = stepFree
        ? Array.from(new Set([...booking.required_features, "step_free"]))
        : booking.required_features.filter((f) => f !== "step_free");
      const res = await apiFetch<BookingView>(`/bookings/${booking.id}`, {
        method: "PATCH",
        idempotencyKey: newIdempotencyKey("edit"),
        ifMatch: booking.version,
        body: JSON.stringify({
          party_size: partySize,
          start_utc: new Date(startIso).toISOString(),
          required_features: req,
          service_notes: notes.trim() || null,
        }),
      });
      setBooking(res.data);
      setInfoMsg("Booking updated atomically.");
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? `${err.message} (Original booking preserved.)`
          : "Edit failed. Your original booking is unchanged."
      );
    } finally {
      setSaving(false);
    }
  };

  const handleCancel = async () => {
    if (!booking) return;
    setSaving(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const res = await apiFetch<BookingView>(`/bookings/${booking.id}/cancel`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("cancel"),
        body: JSON.stringify({ reason: "Guest cancelled online" }),
      });
      setBooking(res.data);
      setInfoMsg("Booking cancelled.");
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not cancel booking.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <main className="mx-auto max-w-xl px-4 py-6 sm:px-6">
      <Link href="/" className="text-xs font-medium text-brand-700 hover:underline">
        ← Home
      </Link>
      <h1 className="mt-2 text-2xl font-bold text-stone-900">Manage Reservation</h1>

      {loading && <p className="mt-4 text-sm text-stone-600">Loading your booking...</p>}

      {errorMsg && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900"
        >
          {errorMsg}
        </div>
      )}
      {infoMsg && (
        <div
          role="status"
          className="mt-4 rounded-lg border border-brand-200 bg-brand-50 p-3 text-sm text-brand-900"
        >
          {infoMsg}
        </div>
      )}

      {booking && (
        <section className="mt-4 space-y-5 rounded-xl border border-stone-200 bg-white p-5 shadow-sm">
          <div className="flex items-start justify-between gap-2 border-b border-stone-100 pb-3">
            <div>
              <p className="text-xs font-semibold text-stone-500">
                Reference {booking.reference_code}
              </p>
              <h2 className="text-lg font-bold text-stone-900">
                {formatIstDateTime(booking.scheduled_start_utc)}
              </h2>
              <p className="text-xs text-stone-600">
                {booking.party_size} guests · v{booking.version}
              </p>
            </div>
            <span
              className={`rounded-full px-2.5 py-1 text-xs font-semibold ${
                booking.status === "CONFIRMED"
                  ? "bg-brand-100 text-brand-800"
                  : booking.status === "CANCELLED"
                    ? "bg-stone-200 text-stone-700"
                    : "bg-amber-100 text-amber-900"
              }`}
            >
              {booking.status}
            </span>
          </div>

          {booking.status === "CHECKED_IN" ? (
            <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              You are already checked in. Please speak with the host desk for any
              changes or cancellations.
            </p>
          ) : booking.status === "CONFIRMED" || booking.status === "HELD" ? (
            <form onSubmit={handleSaveEdit} className="space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="edit-size" className="block text-sm font-medium text-stone-800">
                    Party size
                  </label>
                  <select
                    id="edit-size"
                    value={partySize}
                    onChange={(e) => setPartySize(Number(e.target.value))}
                    className="mt-1 min-h-[44px] w-full rounded-lg border border-stone-300 bg-white px-3 text-sm"
                  >
                    {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
                      <option key={n} value={n}>
                        {n} guests
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="edit-time" className="block text-sm font-medium text-stone-800">
                    Time (IST)
                  </label>
                  <input
                    id="edit-time"
                    type="time"
                    step={900}
                    value={localTime}
                    onChange={(e) => setLocalTime(e.target.value)}
                    className="mt-1 min-h-[44px] w-full rounded-lg border border-stone-300 px-3 text-sm"
                  />
                </div>
              </div>

              <label className="flex min-h-[36px] items-center gap-2 text-sm text-stone-800">
                <input
                  type="checkbox"
                  checked={stepFree}
                  onChange={(e) => setStepFree(e.target.checked)}
                  className="h-4 w-4 rounded border-stone-400"
                />
                Require verified step-free access
              </label>

              <div>
                <label htmlFor="edit-notes" className="block text-sm font-medium text-stone-800">
                  Service / allergy notes
                </label>
                <textarea
                  id="edit-notes"
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm"
                />
              </div>

              <div className="flex flex-wrap gap-3 pt-1">
                <button
                  type="submit"
                  disabled={saving}
                  className="min-h-[44px] flex-1 rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
                >
                  {saving ? "Updating..." : "Save Change Atomically"}
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={handleCancel}
                  className="min-h-[44px] rounded-lg border border-red-300 bg-white px-4 py-2 text-sm font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50"
                >
                  Cancel Booking
                </button>
              </div>
              <p className="text-xs text-stone-500">
                Failed changes never cancel or alter your existing confirmed booking.
              </p>
            </form>
          ) : null}
        </section>
      )}
    </main>
  );
}
