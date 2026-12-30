"use client";

import React from "react";
import { Globe, LogOut, Moon, Sun } from "lucide-react";
import type { Locale, TranslationDict } from "@/lib/i18n";

export function ServerProfilePanel({
  displayName,
  role,
  outletName,
  sectionScope,
  shiftName,
  lastSyncedAt,
  darkMode,
  locale,
  t,
  onToggleDarkMode,
  onChangeLocale,
  onSignOut,
}: {
  displayName: string;
  role: string;
  outletName: string;
  sectionScope: string | null;
  shiftName: string;
  lastSyncedAt: string | null;
  darkMode: boolean;
  locale: Locale;
  t: TranslationDict;
  onToggleDarkMode: () => void;
  onChangeLocale: (loc: Locale) => void;
  onSignOut: () => void;
}) {
  const cardCls = darkMode
    ? "border-slate-700 bg-[#141b24] text-slate-100"
    : "border-tp-border bg-[#0f141b] text-tp-ink";
  const mutedCls = darkMode ? "text-slate-400" : "text-tp-muted";

  return (
    <div className="space-y-4" data-testid="server-profile-panel">
      <div className={`rounded-2xl border p-4 shadow-subtle ${cardCls}`}>
        <h2 className="text-lg font-bold">{displayName}</h2>
        <p className={`text-sm capitalize ${mutedCls}`}>
          {role} · {outletName}
        </p>
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
          <div className={`rounded-xl p-2.5 ${darkMode ? "bg-slate-800" : "bg-tp-subtle"}`}>
            <p className={mutedCls}>Assigned section</p>
            <p className="mt-0.5 text-sm font-bold">{sectionScope || "All Sections"}</p>
          </div>
          <div className={`rounded-xl p-2.5 ${darkMode ? "bg-slate-800" : "bg-tp-subtle"}`}>
            <p className={mutedCls}>Active shift</p>
            <p className="mt-0.5 text-sm font-bold">{shiftName}</p>
          </div>
        </div>
        <p className={`mt-3 text-[11px] ${mutedCls}`}>
          {t.lastSync}:{" "}
          {lastSyncedAt
            ? new Date(lastSyncedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })
            : "—"}
        </p>
      </div>

      <div className={`space-y-3 rounded-2xl border p-4 shadow-subtle ${cardCls}`}>
        <button
          type="button"
          onClick={onToggleDarkMode}
          data-testid="toggle-dark-mode"
          className={`flex min-h-[48px] w-full items-center justify-between rounded-xl border px-3 text-sm font-semibold ${
            darkMode ? "border-slate-700 bg-slate-800 text-white" : "border-tp-border bg-tp-bg text-tp-ink"
          }`}
        >
          <span className="flex items-center gap-2">
            {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            {t.lowLightMode}
          </span>
          <span className="text-xs font-bold">{darkMode ? "ON" : "OFF"}</span>
        </button>

        <div className="space-y-1.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold">
            <Globe className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t.language}</span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            {(
              [
                ["en", "English"],
                ["hi", "हिन्दी"],
                ["kn", "ಕನ್ನಡ"],
              ] as const
            ).map(([code, label]) => (
              <button
                key={code}
                type="button"
                data-testid={`lang-${code}`}
                onClick={() => onChangeLocale(code)}
                className={`min-h-[44px] rounded-xl border text-xs font-bold ${
                  locale === code
                    ? "border-[#a3ff52]/70 bg-[#a3ff52] text-[#090c10] font-semibold"
                    : darkMode
                      ? "border-slate-700 bg-slate-800 text-slate-200"
                      : "border-tp-border bg-[#0f141b] text-tp-ink"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <button
        type="button"
        onClick={onSignOut}
        className="flex min-h-[48px] w-full items-center justify-center gap-2 rounded-xl border border-rose-400/45 bg-rose-500/12 text-sm font-bold text-rose-200 hover:bg-rose-500/20"
      >
        <LogOut className="h-4 w-4" aria-hidden="true" />
        {t.signOut}
      </button>
    </div>
  );
}
