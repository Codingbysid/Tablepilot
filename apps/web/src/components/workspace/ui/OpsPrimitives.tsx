"use client";

import React from "react";

export type Tone = "lime" | "ready" | "occupied" | "protected" | "cleaning" | "danger" | "neutral";

const TONE_CLASSES: Record<Tone, string> = {
  lime: "bg-[#a3ff52]/12 text-[#a3ff52] border-[#a3ff52]/35",
  ready: "bg-emerald-500/12 text-emerald-300 border-emerald-400/35",
  occupied: "bg-sky-500/12 text-sky-300 border-sky-400/35",
  protected: "bg-violet-500/14 text-violet-300 border-violet-400/35",
  cleaning: "bg-amber-500/12 text-amber-300 border-amber-400/35",
  danger: "bg-rose-500/14 text-rose-300 border-rose-400/40",
  neutral: "bg-slate-500/15 text-slate-300 border-slate-500/30",
};

const DOT_CLASSES: Record<Tone, string> = {
  lime: "bg-[#a3ff52]",
  ready: "bg-emerald-400",
  occupied: "bg-sky-400",
  protected: "bg-violet-400",
  cleaning: "bg-amber-400",
  danger: "bg-rose-400",
  neutral: "bg-slate-400",
};

export function OpsPill({
  label,
  tone = "neutral",
  dot = false,
  className = "",
}: {
  label: string;
  tone?: Tone;
  dot?: boolean;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-wide whitespace-nowrap ${TONE_CLASSES[tone]} ${className}`}
    >
      {dot ? <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${DOT_CLASSES[tone]}`} /> : null}
      {label}
    </span>
  );
}

const SOURCE_TONES: Record<string, Tone> = {
  SWIGGY_DINEOUT: "cleaning",
  ZOMATO: "danger",
  WHATSAPP: "ready",
  PHONE: "occupied",
  DISTRICT: "protected",
  DIRECT_WEB: "occupied",
  WEB: "occupied",
  WALK_IN: "neutral",
};

export function SourcePill({ source }: { source: string }) {
  const key = source.toUpperCase().replace(/\s+/g, "_");
  const tone = SOURCE_TONES[key] ?? "neutral";
  const label = source.replace(/_/g, " ");
  return <OpsPill label={label} tone={tone} className="capitalize" />;
}

/** Mandatory verified requirements (solid high-contrast sky) vs optional preferences (muted slate). */
export function RequirementTag({ label, mandatory }: { label: string; mandatory: boolean }) {
  return (
    <span
      className={
        mandatory
          ? "inline-flex items-center gap-1 rounded-md border border-sky-400/40 bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-200"
          : "inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[11px] text-slate-400"
      }
    >
      {label.replace(/_/g, " ")}
    </span>
  );
}

/** Figma 5-card KPI strip item with v0 crisp operational sublabel. */
export function KpiStatCard({
  label,
  value,
  denominator,
  sublabel,
  accent = "neutral",
  onClick,
  testId,
}: {
  label: string;
  value: string | number;
  denominator?: string | number;
  sublabel: string;
  accent?: Tone;
  onClick?: () => void;
  testId?: string;
}) {
  const valueTone: Record<Tone, string> = {
    lime: "text-[#a3ff52]",
    ready: "text-emerald-300",
    occupied: "text-sky-300",
    protected: "text-violet-300",
    cleaning: "text-amber-300",
    danger: "text-rose-400",
    neutral: "text-slate-100",
  };
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      data-testid={testId}
      className={`tp-card flex min-w-0 flex-col justify-between p-4 text-left transition ${
        onClick ? "hover:border-white/20 hover:bg-[#141b24]" : ""
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[11px] font-medium uppercase tracking-wider text-slate-400">
          {label}
        </span>
        <span className={`h-2 w-2 shrink-0 rounded-full ${DOT_CLASSES[accent]}`} />
      </div>
      <div className="tp-mono-num mt-2 flex items-baseline">
        {denominator !== undefined ? (
          <span className={`text-2xl font-semibold leading-none ${valueTone[accent]}`}>
            {value}
            <span className="text-lg font-medium text-slate-500"> / {denominator}</span>
          </span>
        ) : (
          <span className={`text-2xl font-semibold leading-none ${valueTone[accent]}`}>{value}</span>
        )}
      </div>
      <p className="mt-1.5 truncate text-xs text-slate-400">{sublabel}</p>
    </Tag>
  );
}

export interface TableTileProps {
  label: string;
  seats: number;
  state: "READY" | "OCCUPIED" | "CLEANING" | "CLOSED";
  isCombined?: boolean;
  selected?: boolean;
  verifiedFeatures?: string[];
  guestName?: string | null;
  partySize?: number | null;
  mealStage?: string | null;
  elapsedMinutes?: number | null;
  expectedDiningMinutes?: number | null;
  overrunMinutes?: number | null;
  unacknowledgedNotesCount?: number;
  cleaningRemainingMinutes?: number | null;
  protectedBooking?: {
    guestName: string;
    partySize: number;
    promisedTime: string;
    source?: string;
    mandatoryFeature?: string | null;
  } | null;
  closureReason?: string | null;
  onClick?: () => void;
  testId?: string;
}

/** Mix-and-match Floor Table Card: Figma clean border/surfaces + v0 operational richness. */
export function TableFloorCard(props: TableTileProps) {
  const {
    label,
    seats,
    state,
    isCombined,
    selected,
    verifiedFeatures = [],
    guestName,
    partySize,
    mealStage,
    elapsedMinutes,
    expectedDiningMinutes = 75,
    overrunMinutes,
    unacknowledgedNotesCount = 0,
    cleaningRemainingMinutes,
    protectedBooking,
    closureReason,
    onClick,
    testId,
  } = props;

  const isOverrun = (overrunMinutes ?? 0) > 0;
  const tone: Tone = isOverrun
    ? "danger"
    : state === "READY"
      ? protectedBooking
        ? "protected"
        : "ready"
      : state === "OCCUPIED"
        ? "occupied"
        : state === "CLEANING"
          ? "cleaning"
          : "neutral";

  const borderByTone: Record<Tone, string> = {
    lime: "border-[#a3ff52]/50",
    ready: "border-emerald-400/25 hover:border-emerald-400/50",
    occupied: "border-sky-400/25 hover:border-sky-400/50",
    protected: "border-violet-400/35 hover:border-violet-400/60",
    cleaning: "border-amber-400/30 hover:border-amber-400/55",
    danger: "border-rose-500/55 bg-rose-950/20 hover:border-rose-400/75",
    neutral: "border-slate-700/60 opacity-80 hover:border-slate-500/60",
  };

  const progressPct =
    state === "OCCUPIED" && elapsedMinutes != null && expectedDiningMinutes
      ? Math.min(100, Math.round((elapsedMinutes / expectedDiningMinutes) * 100))
      : 0;

  return (
    <button
      type="button"
      onClick={onClick}
      data-testid={testId}
      className={`group flex min-h-[126px] w-full flex-col justify-between rounded-xl border bg-[#0f141b] p-3 text-left transition ${borderByTone[tone]} ${
        selected ? "ring-2 ring-[#a3ff52] ring-offset-2 ring-offset-[#090c10]" : ""
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="text-sm font-semibold text-slate-100">{label}</span>
            {isCombined ? (
              <OpsPill label="COMBINED" tone="protected" className="px-1.5 py-0 text-[10px]" />
            ) : null}
          </div>
          <p className="tp-mono-num text-[11px] text-slate-400">{seats} seats</p>
        </div>
        <OpsPill
          label={isOverrun ? `OVERRUN +${overrunMinutes}m` : state}
          tone={
            isOverrun
              ? "danger"
              : state === "READY"
                ? "ready"
                : state === "OCCUPIED"
                  ? "occupied"
                  : state === "CLEANING"
                    ? "cleaning"
                    : "neutral"
          }
          dot
          className="shrink-0 text-[10px]"
        />
      </div>

      <div className="mt-2.5 space-y-1.5">
        {state === "OCCUPIED" ? (
          <>
            <div className="flex items-baseline justify-between gap-2">
              <span className="truncate text-xs font-medium text-slate-100">
                {guestName || "Walk-in party"}
              </span>
              {elapsedMinutes != null ? (
                <span
                  className={`tp-mono-num shrink-0 text-[11px] ${
                    isOverrun ? "font-semibold text-rose-400" : "text-slate-400"
                  }`}
                >
                  {elapsedMinutes}m
                </span>
              ) : null}
            </div>
            <p className="text-[11px] capitalize text-slate-400">
              {partySize ? `${partySize} pax` : ""}
              {mealStage ? ` · ${mealStage.toLowerCase().replace(/_/g, " ")}` : ""}
            </p>
            <div className="h-1 w-full overflow-hidden rounded-full bg-white/10">
              <div
                className={`h-full rounded-full ${isOverrun ? "bg-rose-500" : "bg-sky-400"}`}
                style={{ width: `${progressPct}%` }}
              />
            </div>
            {unacknowledgedNotesCount > 0 ? (
              <div className="rounded-md border border-rose-400/30 bg-rose-500/12 px-2 py-0.5 text-[11px] font-medium text-rose-300">
                {unacknowledgedNotesCount} unacknowledged note
                {unacknowledgedNotesCount > 1 ? "s" : ""}
              </div>
            ) : null}
          </>
        ) : state === "CLEANING" ? (
          <div className="space-y-1">
            <p className="text-xs font-medium text-amber-200">
              {cleaningRemainingMinutes != null
                ? `Cleaning · ready in ${cleaningRemainingMinutes}m`
                : "Cleaning in progress"}
            </p>
            <div className="h-1 w-full overflow-hidden rounded-full bg-white/10">
              <div className="h-full w-2/3 rounded-full bg-amber-400" />
            </div>
          </div>
        ) : state === "CLOSED" ? (
          <p className="line-clamp-2 text-xs text-slate-400">
            {closureReason || "Temporarily closed"}
          </p>
        ) : protectedBooking ? (
          <div className="rounded-lg border border-violet-400/30 bg-violet-500/10 p-2">
            <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wide text-violet-300">
              <span>Protected</span>
              <span className="tp-mono-num">{protectedBooking.promisedTime}</span>
            </div>
            <p className="mt-0.5 truncate text-xs font-medium text-slate-100">
              {protectedBooking.guestName}
            </p>
            <p className="text-[11px] text-slate-400">
              {protectedBooking.partySize} pax
              {protectedBooking.source ? ` · ${protectedBooking.source}` : ""}
            </p>
          </div>
        ) : (
          <p className="text-xs text-slate-500">Open · no upcoming hold</p>
        )}
      </div>

      {verifiedFeatures.length > 0 ? (
        <div className="mt-2 flex flex-wrap gap-1">
          {verifiedFeatures.map((f) => (
            <RequirementTag key={f} label={f} mandatory />
          ))}
        </div>
      ) : null}
    </button>
  );
}

/** v0 side-by-side CURRENT vs PROPOSED reassignment card + Figma electric-lime Approve CTA. */
export function ReassignmentProposalCard({
  isSwap,
  requiredRole,
  expiresLabel,
  guestName,
  partySize,
  promisedTime,
  referenceCode,
  riskLevel,
  currentLabel,
  currentBand,
  proposedLabel,
  proposedBand,
  delayReductionMinutes,
  swapPartnerSummary,
  explanation,
  evidenceLabel,
  canApprove,
  disabledReason,
  onApprove,
  onDismiss,
}: {
  isSwap: boolean;
  requiredRole: string;
  expiresLabel: string;
  guestName: string;
  partySize: number;
  promisedTime: string;
  referenceCode: string;
  riskLevel: string;
  currentLabel: string;
  currentBand: { earliest: string; median: string; conservative: string };
  proposedLabel: string;
  proposedBand: { earliest: string; median: string; conservative: string };
  delayReductionMinutes: number;
  swapPartnerSummary?: string | null;
  explanation: string;
  evidenceLabel: string;
  canApprove: boolean;
  disabledReason?: string | null;
  onApprove: () => void;
  onDismiss: () => void;
}) {
  return (
    <div className="tp-card flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <OpsPill
          label={isSwap ? `Pairwise swap · ${requiredRole}+` : `Single move · ${requiredRole}+`}
          tone={isSwap ? "protected" : "ready"}
          dot
        />
        <span className="tp-mono-num text-xs text-slate-400">{expiresLabel}</span>
      </div>

      <div className="flex items-start justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold text-slate-100">
            {guestName}{" "}
            <span className="font-normal text-slate-400">
              · {partySize} guests · {promisedTime}
            </span>
          </h4>
          <p className="tp-mono-num text-xs text-slate-400">{referenceCode}</p>
        </div>
        <OpsPill
          label={riskLevel.replace(/_/g, " ")}
          tone={riskLevel === "CRITICAL" ? "danger" : "cleaning"}
        />
      </div>

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <div className="rounded-lg border border-white/10 bg-[#090c10] p-2.5">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Current · {currentLabel}
          </p>
          <div className="tp-mono-num mt-1.5 grid grid-cols-3 gap-1 text-xs text-slate-200">
            <div>
              <span className="block text-[10px] text-slate-500">Earliest</span>
              {currentBand.earliest}
            </div>
            <div>
              <span className="block text-[10px] text-slate-500">Median</span>
              <span className="font-semibold text-amber-300">{currentBand.median}</span>
            </div>
            <div>
              <span className="block text-[10px] text-slate-500">Conserv.</span>
              {currentBand.conservative}
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-emerald-400/25 bg-emerald-950/20 p-2.5">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
            Proposed · {proposedLabel}
          </p>
          <div className="tp-mono-num mt-1.5 grid grid-cols-3 gap-1 text-xs text-slate-200">
            <div>
              <span className="block text-[10px] text-slate-400">Earliest</span>
              {proposedBand.earliest}
            </div>
            <div>
              <span className="block text-[10px] text-slate-400">Median</span>
              <span className="font-semibold text-emerald-300">{proposedBand.median}</span>
            </div>
            <div>
              <span className="block text-[10px] text-slate-400">Conserv.</span>
              {proposedBand.conservative}
            </div>
          </div>
          <p className="mt-1.5 text-[11px] font-medium text-[#a3ff52]">
            Delay reduction: -{delayReductionMinutes} min
          </p>
        </div>
      </div>

      {swapPartnerSummary ? (
        <div className="rounded-lg border border-violet-400/30 bg-violet-500/10 px-3 py-2 text-xs text-violet-200">
          {swapPartnerSummary}
        </div>
      ) : null}

      <p className="text-xs leading-relaxed text-slate-300">{explanation}</p>
      <p className="text-[11px] text-slate-500">Evidence: {evidenceLabel}</p>

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button
          type="button"
          onClick={onApprove}
          disabled={!canApprove}
          title={disabledReason || undefined}
          className="tp-btn-lime min-h-[40px] rounded-lg px-4 py-2 text-xs"
        >
          {isSwap ? "Approve swap" : "Approve move"}
        </button>
        <button
          type="button"
          onClick={onDismiss}
          className="tp-btn-ghost min-h-[40px] rounded-lg px-3 py-2 text-xs text-slate-300"
        >
          Dismiss
        </button>
        {disabledReason ? <span className="text-[11px] text-amber-300">{disabledReason}</span> : null}
      </div>
    </div>
  );
}
