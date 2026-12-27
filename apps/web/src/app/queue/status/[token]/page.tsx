"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  API_BASE,
  ApiError,
  apiFetch,
  formatIstTime,
  newIdempotencyKey,
} from "@/lib/api";

interface QueueStatusView {
  id: string;
  reference_code: string;
  party_size: number;
  state: string;
  estimate_status: string;
  wait_low_minutes: number | null;
  wait_high_minutes: number | null;
  current_status?: string;
  quoted_wait_low_minutes?: number | null;
  quoted_wait_high_minutes?: number | null;
  explanation: string;
  joined_at: string;
  estimate_as_of_utc: string;
  local_as_of: string;
  review_reason: string | null;
  offer: {
    id: string;
    status: string;
    issued_at: string;
    expires_at: string;
    acknowledged_at: string | null;
  } | null;
}

export default function QueueStatusPage() {
  const params = useParams<{ token: string }>();
  const rawToken = decodeURIComponent(params.token);

  const [queueId, setQueueId] = useState<string | null>(null);
  const [entry, setEntry] = useState<QueueStatusView | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [syncState, setSyncState] = useState<"live" | "polling" | "stale">("polling");
  const [busy, setBusy] = useState(false);
  const exchangedRef = useRef(false);

  const fetchStatus = useCallback(async (qid: string) => {
    try {
      const res = await apiFetch<QueueStatusView>(`/queue/${qid}`);
      setEntry(res.data);
      setErrorMsg(null);
    } catch (err) {
      setSyncState("stale");
      setErrorMsg(err instanceof ApiError ? err.message : "Unable to refresh status.");
    }
  }, []);

  useEffect(() => {
    if (exchangedRef.current) return;
    exchangedRef.current = true;
    const init = async () => {
      try {
        const ex = await apiFetch<{ resource_id: string }>("/guest/sessions/exchange", {
          method: "POST",
          body: JSON.stringify({ token: rawToken }),
        });
        if (typeof window !== "undefined") {
          window.history.replaceState({}, "", "/queue/status/active");
        }
        setQueueId(ex.data.resource_id);
        await fetchStatus(ex.data.resource_id);
      } catch (err) {
        setErrorMsg(err instanceof ApiError ? err.message : "Invalid waitlist link.");
      }
    };
    void init();
  }, [rawToken, fetchStatus]);

  useEffect(() => {
    if (!queueId) return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_BASE}/guest/events`, { withCredentials: true });
      es.onopen = () => {
        setSyncState("live");
        void fetchStatus(queueId);
      };
      es.onmessage = () => {
        void fetchStatus(queueId);
      };
      es.onerror = () => setSyncState("polling");
    } catch {
      setSyncState("polling");
    }
    const poll = window.setInterval(() => {
      void fetchStatus(queueId);
    }, 3000);
    return () => {
      if (es) es.close();
      window.clearInterval(poll);
    };
  }, [queueId, fetchStatus]);

  const handleAction = async (action: "acknowledge" | "leave") => {
    if (!queueId) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch<QueueStatusView>(`/queue/${queueId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(`q-${action}`),
        body: JSON.stringify({ action }),
      });
      setEntry(res.data);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-md px-4 py-6 sm:px-6">
      <div className="mb-4 flex items-center justify-between">
        <Link href="/" className="text-xs font-medium text-brand-700 hover:underline">
          ← Home
        </Link>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
            syncState === "live"
              ? "bg-brand-100 text-brand-800"
              : syncState === "polling"
                ? "bg-amber-100 text-amber-900"
                : "bg-red-100 text-red-900"
          }`}
        >
          {syncState === "live"
            ? "Live updates on"
            : syncState === "polling"
              ? "Polling every 3s"
              : "Connection stale"}
        </span>
      </div>

      <h1 className="text-2xl font-bold text-stone-900">Your Waitlist Status</h1>
      <p className="mt-1 text-xs text-stone-600">
        Private view — shows only your party. Keep this page open for live updates.
      </p>

      {errorMsg && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900"
        >
          {errorMsg}
        </div>
      )}

      {entry && (
        <section
          aria-live="polite"
          className="mt-5 space-y-4 rounded-xl border border-stone-200 bg-white p-5 shadow-sm"
        >
          <div className="flex items-start justify-between gap-2 border-b border-stone-100 pb-3">
            <div>
              <p className="text-xs font-semibold text-stone-500">
                Ref {entry.reference_code} · Party of {entry.party_size}
              </p>
              <p
                data-testid="queue-state-badge"
                className="mt-1 text-lg font-bold text-stone-900"
              >
                {entry.state === "OFFERED"
                  ? "Table Ready — Please Acknowledge"
                  : entry.state === "SEATED"
                    ? "You are seated"
                    : entry.state === "REVIEW"
                      ? "Host reviewing your wait"
                      : entry.state === "LEFT"
                        ? "You left the waitlist"
                        : entry.estimate_status === "HOST_CHECKING"
                          ? "Host checking"
                          : entry.current_status === "READY_NOW"
                            ? "Ready now"
                            : entry.wait_low_minutes !== null && entry.wait_high_minutes !== null
                            ? `Wait ${entry.wait_low_minutes}–${entry.wait_high_minutes} min`
                            : "Waiting"}
              </p>
            </div>
            <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-semibold text-stone-800">
              {entry.state}
            </span>
          </div>

          <p className="text-sm text-stone-800">{entry.explanation}</p>
          {entry.quoted_wait_low_minutes != null && entry.quoted_wait_high_minutes != null && (
            <p className="text-xs text-stone-500">
              Originally quoted {entry.quoted_wait_low_minutes}–{entry.quoted_wait_high_minutes} min
            </p>
          )}

          <p className="text-xs text-stone-500">
            Last updated: {formatIstTime(entry.estimate_as_of_utc)} IST
          </p>

          {entry.state === "OFFERED" && entry.offer && (
            <div className="space-y-3 rounded-lg border border-brand-300 bg-brand-50 p-3.5">
              <p className="text-sm font-semibold text-brand-900">
                {entry.offer.status === "ACKNOWLEDGED"
                  ? "Offer acknowledged — head to the host desk to be seated."
                  : "A compatible table is ready for 5 minutes."}
              </p>
              <p className="text-xs text-brand-800">
                Offer deadline: {formatIstTime(entry.offer.expires_at)} IST. Acknowledging
                keeps the same deadline and does not auto-seat your party.
              </p>
              {entry.offer.status === "ACTIVE" && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleAction("acknowledge")}
                  className="min-h-[44px] w-full rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
                >
                  {busy ? "Sending..." : "Acknowledge Ready Offer"}
                </button>
              )}
            </div>
          )}

          {["WAITING", "OFFERED", "REVIEW"].includes(entry.state) && (
            <button
              type="button"
              disabled={busy}
              onClick={() => handleAction("leave")}
              className="min-h-[44px] w-full rounded-lg border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-800 hover:bg-stone-50 disabled:opacity-50"
            >
              Leave Waitlist
            </button>
          )}
        </section>
      )}
    </main>
  );
}
