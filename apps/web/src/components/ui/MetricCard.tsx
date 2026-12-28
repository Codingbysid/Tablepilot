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
      ? "text-red-700"
      : tone === "warning"
        ? "text-amber-700"
        : tone === "brand"
          ? "text-brand-700"
          : tone === "info"
            ? "text-blue-700"
            : "text-tp-ink";

  return (
    <div
      data-testid={testId}
      className="flex min-w-0 flex-col justify-between rounded-card border border-tp-border bg-white px-3 py-2.5 shadow-subtle"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[11px] font-medium text-tp-muted">{label}</span>
        {icon && <span className="shrink-0 text-tp-muted" aria-hidden="true">{icon}</span>}
      </div>
      <div className="mt-1 flex items-baseline gap-1.5">
        <span className={`tabular-nums text-lg font-bold leading-tight ${accent}`}>{value}</span>
        {subtext && <span className="truncate text-[11px] text-tp-muted">{subtext}</span>}
      </div>
    </div>
  );
}
