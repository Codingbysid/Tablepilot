import React from "react";

export function MetricCard({
  label,
  value,
  subtext,
  tone = "neutral",
  icon,
  testId,
}: {
  label: string;
  value: string;
  subtext?: string;
  tone?: "neutral" | "brand" | "warning" | "danger" | "info";
  icon?: React.ReactNode;
  testId?: string;
}) {
  const accent =
    tone === "danger"
      ? "text-rose-400"
      : tone === "warning"
        ? "text-amber-300"
        : tone === "brand"
          ? "text-[#a3ff52]"
          : tone === "info"
            ? "text-sky-300"
            : "text-slate-100";

  return (
    <div
      data-testid={testId}
      className="flex min-w-0 flex-col justify-between rounded-card border border-white/10 bg-[#0f141b] px-3 py-2.5 shadow-subtle"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[11px] font-medium uppercase tracking-wider text-slate-400">
          {label}
        </span>
        {icon && <span className="shrink-0 text-slate-400" aria-hidden="true">{icon}</span>}
      </div>
      <div className="mt-1 flex items-baseline gap-1.5">
        <span className={`tp-mono-num text-lg font-bold leading-tight ${accent}`}>{value}</span>
        {subtext && <span className="truncate text-[11px] text-slate-400">{subtext}</span>}
      </div>
    </div>
  );
}
