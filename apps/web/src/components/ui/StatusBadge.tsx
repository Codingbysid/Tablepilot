import React from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Clock,
  Sparkles,
  Users,
} from "lucide-react";
import type { TableVisualState } from "@/lib/workspaceTypes";

type BadgeTone =
  | TableVisualState
  | "SUCCESS"
  | "WARNING"
  | "DANGER"
  | "INFO"
  | "NEUTRAL"
  | "PURPLE";

const TONE_MAP: Record<BadgeTone, { cls: string; label?: string; Icon?: React.ComponentType<{ className?: string }> }> = {
  AVAILABLE: {
    cls: "border-emerald-400/35 bg-emerald-500/12 text-emerald-300",
    label: "Available",
    Icon: CheckCircle2,
  },
  OCCUPIED: {
    cls: "border-sky-400/35 bg-sky-500/12 text-sky-300",
    label: "Occupied",
    Icon: Users,
  },
  RESERVED: {
    cls: "border-violet-400/35 bg-violet-500/14 text-violet-300",
    label: "Reserved",
    Icon: Clock,
  },
  CLEANING: {
    cls: "border-amber-400/35 bg-amber-500/12 text-amber-300",
    label: "Cleaning",
    Icon: Sparkles,
  },
  OVERRUNNING: {
    cls: "border-rose-400/40 bg-rose-500/14 text-rose-300",
    label: "Running over",
    Icon: AlertTriangle,
  },
  CLOSED: {
    cls: "border-slate-500/30 bg-slate-500/15 text-slate-300",
    label: "Closed",
    Icon: Ban,
  },
  SUCCESS: { cls: "border-emerald-400/35 bg-emerald-500/12 text-emerald-300" },
  WARNING: { cls: "border-amber-400/35 bg-amber-500/12 text-amber-300" },
  DANGER: { cls: "border-rose-400/40 bg-rose-500/14 text-rose-300" },
  INFO: { cls: "border-sky-400/35 bg-sky-500/12 text-sky-300" },
  NEUTRAL: { cls: "border-white/10 bg-white/[0.05] text-slate-300" },
  PURPLE: { cls: "border-violet-400/35 bg-violet-500/14 text-violet-300" },
};

export function StatusBadge({
  tone,
  label,
  compact = false,
  className = "",
}: {
  tone: BadgeTone;
  label?: string;
  compact?: boolean;
  className?: string;
}) {
  const cfg = TONE_MAP[tone];
  const Icon = cfg.Icon;
  const text = label ?? cfg.label ?? tone;

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border font-medium whitespace-nowrap ${
        compact ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-0.5 text-xs"
      } ${cfg.cls} ${className}`}
    >
      {Icon && <Icon className={compact ? "h-3 w-3" : "h-3.5 w-3.5"} aria-hidden="true" />}
      <span>{text}</span>
    </span>
  );
}
