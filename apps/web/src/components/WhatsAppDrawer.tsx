"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, apiFetch } from "@/lib/api";

interface WhatsAppDashboard {
  period_month: string;
  usage_cap: { limit_count: number; used_count: number };
  consents: { opted_in: number; opted_out: number };
  escalated_count: number;
  threads: {
    thread_id: string;
    guest_phone_ref: string;
    escalated: boolean;
    escalation_reason: string | null;
    awaiting_confirmation: boolean;
  }[];
  messages: {
    thread_id: string;
    direction: "INBOUND" | "OUTBOUND";
    body: string;
    delivery_status: string;
    created_at: string;
  }[];
}

export function WhatsAppDrawer({
  outletId,
  onChanged,
}: {
  outletId: string;
  onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<WhatsAppDashboard | null>(null);
  const [phone, setPhone] = useState("+919000012345");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<WhatsAppDashboard>(`/outlets/${outletId}/whatsapp`);
      setData(res.data);
      setErrorMsg(null);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load WhatsApp status.");
    }
  }, [outletId]);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  const sendSim = async (bodyText: string) => {
    if (!bodyText.trim()) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/whatsapp/simulate`, {
        method: "POST",
        body: JSON.stringify({ from_phone_e164: phone, text: bodyText.trim() }),
      });
      setText("");
      await load();
      onChanged();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Simulation failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      aria-label="WhatsApp simulator and status"
      className="rounded-xl border border-white/10 bg-[#0f141b] shadow-sm"
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex min-h-[44px] w-full flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left text-sm font-semibold text-slate-100"
      >
        <span>
          WhatsApp Receptionist &amp; Simulator (Non-Prod)
          {data && data.escalated_count > 0 && (
            <span className="ml-2 rounded-full bg-rose-500/20 px-2 py-0.5 text-[10px] font-bold text-rose-300">
              {data.escalated_count} escalated
            </span>
          )}
        </span>
        <span className="text-xs font-normal text-slate-300">
          {data
            ? `Cap: ${data.usage_cap.used_count}/${data.usage_cap.limit_count} · Opted-in: ${data.consents.opted_in}`
            : open
              ? "Hide"
              : "Expand"}
        </span>
      </button>

      {open && (
        <div className="space-y-3 border-t border-stone-100 p-4 text-xs">
          {errorMsg && (
            <div role="alert" className="rounded border border-rose-400/35 bg-rose-500/12 p-2 text-rose-200">
              {errorMsg}
            </div>
          )}

          {data && (
            <div className="flex flex-wrap gap-3 text-[11px] text-slate-200">
              <span>Period: <strong>{data.period_month}</strong></span>
              <span>Usage cap: <strong>{data.usage_cap.used_count} / {data.usage_cap.limit_count}</strong></span>
              <span>Opted in: <strong>{data.consents.opted_in}</strong></span>
              <span>Opted out: <strong>{data.consents.opted_out}</strong></span>
            </div>
          )}

          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              disabled={busy}
              onClick={() => void sendSim("Book for 4 on 2027-01-09 at 21:30 step-free")}
              className="rounded border border-white/15 bg-[#090c10] px-2 py-1 hover:bg-[#1a2330]"
            >
              Try: Book 4 @ 21:30 step-free
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void sendSim("YES")}
              className="rounded border border-[#a3ff52]/40 bg-[#a3ff52]/10 px-2 py-1 text-[#a3ff52] hover:bg-[#a3ff52]/20"
            >
              Reply: YES
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void sendSim("STOP")}
              className="rounded border border-amber-400/45 bg-amber-500/12 px-2 py-1 text-amber-200 hover:bg-amber-500/25"
            >
              Reply: STOP
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void sendSim("I have a severe peanut allergy, need human")}
              className="rounded border border-rose-400/45 bg-rose-500/12 px-2 py-1 text-rose-200 hover:bg-rose-500/20"
            >
              Test: Escalate
            </button>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void sendSim(text);
            }}
            className="flex flex-col gap-2 sm:flex-row"
          >
            <input
              aria-label="Simulated guest phone"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              className="min-h-[38px] w-full rounded border border-white/15 px-2 sm:w-40"
            />
            <input
              aria-label="Simulated WhatsApp message"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Type a WhatsApp message..."
              className="min-h-[38px] flex-1 rounded border border-white/15 px-2"
            />
            <button
              type="submit"
              disabled={busy || !text.trim()}
              className="min-h-[38px] rounded bg-[#a3ff52] px-3 font-semibold text-[#090c10] font-semibold disabled:opacity-50"
            >
              Send
            </button>
          </form>

          {data && data.messages.length > 0 && (
            <div className="max-h-48 space-y-1.5 overflow-y-auto rounded-lg border border-white/10 bg-[#090c10] p-2.5">
              {data.messages.map((m, idx) => (
                <div
                  key={idx}
                  className={`rounded p-2 ${
                    m.direction === "INBOUND"
                      ? "bg-[#0f141b] text-slate-100"
                      : "bg-[#a3ff52]/10 text-slate-100"
                  }`}
                >
                  <p className="text-[10px] font-semibold uppercase text-slate-400">
                    {m.direction} · {m.delivery_status}
                  </p>
                  <p className="whitespace-pre-wrap">{m.body}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
