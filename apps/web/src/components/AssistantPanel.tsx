"use client";

import { useState } from "react";
import { ApiError, apiFetch } from "@/lib/api";

interface AssistantResponse {
  model: string;
  reply: string;
  tools_used: string[];
  read_only: boolean;
}

export function AssistantPanel({
  endpoint,
  title = "Ask TablePilot AI",
  placeholder,
  helperText,
}: {
  endpoint: string;
  title?: string;
  placeholder: string;
  helperText: string;
}) {
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [reply, setReply] = useState<AssistantResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!message.trim()) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch<AssistantResponse>(endpoint, {
        method: "POST",
        body: JSON.stringify({ message: message.trim() }),
      });
      setReply(res.data);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Assistant unavailable.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section
      aria-label={title}
      className="rounded-xl border border-stone-200 bg-white shadow-sm"
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex min-h-[44px] w-full items-center justify-between px-4 py-2.5 text-left text-sm font-semibold text-stone-900"
      >
        <span>{title} (Read-only)</span>
        <span className="text-xs font-normal text-stone-500">{open ? "Hide" : "Expand"}</span>
      </button>

      {open && (
        <div className="space-y-3 border-t border-stone-100 p-4">
          <p className="text-xs text-stone-600">{helperText}</p>
          <form onSubmit={handleAsk} className="flex flex-col gap-2 sm:flex-row">
            <label htmlFor={`ai-input-${endpoint}`} className="sr-only">
              {title} question
            </label>
            <input
              id={`ai-input-${endpoint}`}
              type="text"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder={placeholder}
              className="min-h-[44px] flex-1 rounded-lg border border-stone-300 px-3 text-sm"
            />
            <button
              type="submit"
              disabled={loading || !message.trim()}
              className="min-h-[44px] rounded-lg bg-brand-700 px-4 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
            >
              {loading ? "Asking..." : "Ask"}
            </button>
          </form>

          {errorMsg && (
            <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-2.5 text-xs text-red-900">
              {errorMsg}
            </div>
          )}

          {reply && (
            <div
              role="status"
              aria-live="polite"
              className="space-y-1.5 rounded-lg border border-brand-200 bg-brand-50 p-3 text-sm text-stone-900"
            >
              <p className="whitespace-pre-wrap">{reply.reply}</p>
              <p className="text-[11px] text-stone-600">
                Model: {reply.model} · Tools: {reply.tools_used.length > 0 ? reply.tools_used.join(", ") : "none"} · Read-only
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
