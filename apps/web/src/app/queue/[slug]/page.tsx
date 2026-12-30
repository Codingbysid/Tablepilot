"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";

interface JoinQueueResponse {
  id: string;
  reference_code: string;
  state: string;
  estimate_status: string;
  wait_low_minutes: number | null;
  wait_high_minutes: number | null;
  explanation: string;
  queue_token: string;
}

export default function JoinWaitlistPage() {
  const params = useParams<{ slug: string }>();
  const router = useRouter();
  const slug = params.slug;

  const [name, setName] = useState("");
  const [partySize, setPartySize] = useState(4);
  const [phone, setPhone] = useState("");
  const [stepFree, setStepFree] = useState(false);
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleJoin = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch<JoinQueueResponse>(`/public/${slug}/queue`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("queue"),
        body: JSON.stringify({
          guest_display_name: name.trim(),
          party_size: partySize,
          contact_method: "phone",
          contact_value: phone.trim() || null,
          required_features: stepFree ? ["step_free"] : [],
          optional_preferences: [],
          service_notes: notes.trim() || null,
        }),
      });
      router.push(`/queue/status/${encodeURIComponent(res.data.queue_token)}`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not join waitlist.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="mx-auto max-w-md px-4 py-6 sm:px-6">
      <div className="mb-4 flex items-center justify-between">
        <Link href="/" className="text-xs font-medium text-[#a3ff52] hover:underline">
          ← Home
        </Link>
        <Link
          href={`/book/${slug}`}
          className="text-xs font-medium text-slate-300 hover:underline"
        >
          Book ahead instead
        </Link>
      </div>

      <header className="mb-5">
        <p className="text-xs font-semibold uppercase tracking-wide text-amber-300">
          {slug.toUpperCase()} · QR Walk-in Waitlist
        </p>
        <h1 className="text-2xl font-bold text-slate-100">Join the Waitlist</h1>
        <p className="mt-1 text-xs text-slate-300">
          No table is promised before an offer. You will see your personal wait range
          and last refresh time.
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

      <form
        onSubmit={handleJoin}
        className="space-y-4 rounded-xl border border-white/10 bg-[#0f141b] p-5 shadow-sm"
      >
        <div>
          <label htmlFor="q-name" className="block text-sm font-medium text-slate-100">
            Your name
          </label>
          <input
            id="q-name"
            type="text"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Priya Sharma"
            className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 px-3 text-sm"
          />
        </div>

        <div>
          <label htmlFor="q-size" className="block text-sm font-medium text-slate-100">
            Party size
          </label>
          <select
            id="q-size"
            value={partySize}
            onChange={(e) => setPartySize(Number(e.target.value))}
            className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 bg-[#0f141b] px-3 text-sm"
          >
            {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
              <option key={n} value={n}>
                {n} {n === 1 ? "guest" : "guests"}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="q-phone" className="block text-sm font-medium text-slate-100">
            Phone number (optional)
          </label>
          <input
            id="q-phone"
            type="text"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            placeholder="+91 90000 00000"
            className="mt-1 min-h-[44px] w-full rounded-lg border border-white/15 px-3 text-sm"
          />
        </div>

        <label className="flex min-h-[36px] items-center gap-2 text-sm text-slate-100">
          <input
            type="checkbox"
            checked={stepFree}
            onChange={(e) => setStepFree(e.target.checked)}
            className="h-4 w-4 rounded border-stone-400"
          />
          Require verified step-free access
        </label>

        <div>
          <label htmlFor="q-notes" className="block text-sm font-medium text-slate-100">
            Allergy / service notes (optional)
          </label>
          <textarea
            id="q-notes"
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            className="mt-1 w-full rounded-lg border border-white/15 px-3 py-2 text-sm"
          />
          <p className="mt-1 text-xs text-slate-400">
            Staff must acknowledge allergy notes. App does not guarantee food safety.
          </p>
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="min-h-[44px] w-full rounded-lg bg-[#a3ff52] px-4 py-2 text-sm font-semibold text-[#090c10] font-semibold hover:bg-[#b6ff75] disabled:opacity-50"
        >
          {submitting ? "Checking wait time..." : "Join Waitlist"}
        </button>
      </form>
    </main>
  );
}
