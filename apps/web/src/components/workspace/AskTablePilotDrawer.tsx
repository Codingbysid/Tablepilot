"use client";

import React, { useState } from "react";
import { Send, Sparkles } from "lucide-react";
import { ApiError, apiFetch } from "@/lib/api";
import { BottomSheet } from "@/components/ui/BottomSheet";
import { ActionButton } from "@/components/ui/ActionButton";

const SUGGESTED_QUESTIONS = [
  "Which customers have waited the longest?",
  "Which tables are likely to become available?",
  "Are any reservations at risk?",
  "Which section is busiest?",
  "Which tables can accommodate six people?",
];

interface AssistantReply {
  reply?: string;
  answer?: string;
  model?: string;
}

export function AskTablePilotDrawer({
  open,
  onClose,
  outletId,
}: {
  open: boolean;
  onClose: () => void;
  outletId: string;
}) {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [history, setHistory] = useState<{ q: string; a: string; err?: boolean }[]>([]);

  const ask = async (promptText: string) => {
    const trimmed = promptText.trim();
    if (!trimmed || loading) return;
    setLoading(true);
    setQuestion("");
    try {
      const res = await apiFetch<AssistantReply>(`/outlets/${outletId}/assistant`, {
        method: "POST",
        body: JSON.stringify({ message: trimmed }),
      });
      const answer =
        res.data.reply ||
        res.data.answer ||
        "No additional details are available for that question right now.";
      setHistory((prev) => [...prev, { q: trimmed, a: answer }]);
    } catch (err) {
      const msg =
        err instanceof ApiError && err.status === 503
          ? "Ask TablePilot is not configured in this environment. Use the live floor controls directly."
          : err instanceof ApiError
            ? err.message
            : "Could not reach TablePilot Assistant.";
      setHistory((prev) => [...prev, { q: trimmed, a: msg, err: true }]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <BottomSheet open={open} title="Ask TablePilot" onClose={onClose}>
      <div className="flex h-full flex-col gap-4">
        <div className="rounded-card border border-[#a3ff52]/35 bg-[#141b24] p-3 text-xs text-[#a3ff52]">
          <div className="flex items-center gap-1.5 font-semibold">
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Read-only floor guidance</span>
          </div>
          <p className="mt-1 text-[#a3ff52]">
            Answers use live validated floor data with guest contact details hidden. TablePilot
            never modifies bookings or seats guests automatically.
          </p>
        </div>

        <div className="space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-tp-muted">
            Suggested questions
          </p>
          <div className="flex flex-wrap gap-1.5">
            {SUGGESTED_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                disabled={loading}
                onClick={() => void ask(q)}
                className="rounded-lg border border-tp-border bg-[#0f141b] px-2.5 py-1.5 text-left text-xs text-tp-ink hover:border-[#a3ff52]/45 hover:bg-[#a3ff52]/10 disabled:opacity-50"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto">
          {history.map((item, i) => (
            <div key={i} className="space-y-1.5">
              <p className="ml-auto max-w-[90%] rounded-lg bg-[#a3ff52] px-3 py-2 text-xs text-[#090c10] font-semibold">
                {item.q}
              </p>
              <p
                className={`max-w-[95%] whitespace-pre-wrap rounded-lg border px-3 py-2 text-xs ${
                  item.err
                    ? "border-amber-400/35 bg-amber-500/12 text-amber-200"
                    : "border-tp-border bg-[#141b24]/80 text-tp-ink"
                }`}
              >
                {item.a}
              </p>
            </div>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void ask(question);
          }}
          className="flex items-center gap-2 border-t border-tp-border pt-3"
        >
          <label htmlFor="ask-tp-input" className="sr-only">
            Ask a question about the live floor
          </label>
          <input
            id="ask-tp-input"
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about waits, risks, or capacity…"
            className="min-h-[40px] flex-1 rounded-lg border border-tp-border bg-[#0f141b] px-3 text-xs text-tp-ink"
          />
          <ActionButton
            type="submit"
            variant="primary"
            size="md"
            loading={loading}
            icon={<Send className="h-3.5 w-3.5" aria-hidden="true" />}
          >
            Ask
          </ActionButton>
        </form>
      </div>
    </BottomSheet>
  );
}
