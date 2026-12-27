"use client";

import React from "react";
import { Accessibility, AlertTriangle, CheckCircle2, Clock, Users } from "lucide-react";
import {
  formatFeatureLabel,
  formatSourceLabel,
  type FloorBooking,
  type FloorQueue,
} from "@/lib/workspaceTypes";
import { StatusBadge } from "@/components/ui/StatusBadge";

export function PartyCard({
  kind,
  booking,
  queueEntry,
  selected = false,
  onSelect,
}: {
  kind: "booking" | "queue";
  booking?: FloorBooking;
  queueEntry?: FloorQueue;
  selected?: boolean;
  onSelect: () => void;
}) {
  if (kind === "booking" && booking) {
    const isLate = booking.status === "CONFIRMED" && booking.late_minutes >= 10;
    const isCheckedIn = booking.status === "CHECKED_IN";
    const isReview = booking.status === "NEEDS_REVIEW" || booking.needs_staff_review;

    return (
      <button
        type="button"
        onClick={onSelect}
        data-testid={`party-card-${booking.reference_code}`}
        aria-pressed={selected}
        className={`flex w-full flex-col gap-1.5 rounded-card border bg-white p-3 text-left transition-all duration-150 hover:border-brand-300 hover:shadow-subtle ${
          selected ? "border-brand-700 ring-2 ring-brand-700/20" : "border-tp-border"
        }`}
      >
        <div className="flex w-full items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-tp-ink">
              {booking.guest_display_name}
            </p>
            <p className="text-[11px] text-tp-muted">
              {booking.reference_code} · {formatSourceLabel(booking.source)}
            </p>
          </div>
          <span className="shrink-0 tabular-nums text-xs font-semibold text-tp-ink">
            {booking.local_time_label}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 rounded bg-tp-subtle px-1.5 py-0.5 text-[11px] font-medium text-tp-ink">
            <Users className="h-3 w-3" aria-hidden="true" />
            {booking.party_size}
          </span>
          {booking.assigned_table_labels && booking.assigned_table_labels.length > 0 && (
            <span className="rounded bg-violet-50 px-1.5 py-0.5 text-[11px] font-semibold text-violet-800">
              {booking.assigned_table_labels.join("+")}
            </span>
          )}
          {isCheckedIn && <StatusBadge tone="SUCCESS" label="Arrived" compact />}
          {isLate && (
            <StatusBadge tone="DANGER" label={`${booking.late_minutes}m late`} compact />
          )}
          {isReview && <StatusBadge tone="WARNING" label="Needs review" compact />}
          {!isCheckedIn && !isLate && !isReview && (
            <StatusBadge tone="PURPLE" label="Confirmed" compact />
          )}
          {booking.required_features.map((f) => (
            <span
              key={f}
              className="inline-flex items-center gap-0.5 rounded bg-brand-50 px-1.5 py-0.5 text-[10px] font-semibold text-brand-800"
            >
              {f === "step_free" && <Accessibility className="h-3 w-3" aria-hidden="true" />}
              {formatFeatureLabel(f)}
            </span>
          ))}
        </div>
      </button>
    );
  }

  if (kind === "queue" && queueEntry) {
    const isOffered = queueEntry.state === "OFFERED";
    const isAck = Boolean(queueEntry.offer?.acknowledged_at);
    const isReview = queueEntry.state === "REVIEW";
    const elapsed = queueEntry.elapsed_wait_minutes ?? 0;

    return (
      <button
        type="button"
        onClick={onSelect}
        data-testid={`party-card-${queueEntry.reference_code}`}
        aria-pressed={selected}
        className={`flex w-full flex-col gap-1.5 rounded-card border bg-white p-3 text-left transition-all duration-150 hover:border-brand-300 hover:shadow-subtle ${
          selected ? "border-brand-700 ring-2 ring-brand-700/20" : "border-tp-border"
        }`}
      >
        <div className="flex w-full items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-tp-ink">
              {queueEntry.guest_display_name}
            </p>
            <p className="text-[11px] text-tp-muted">
              {queueEntry.reference_code} · Joined {queueEntry.joined_local}
            </p>
          </div>
          <span className="inline-flex shrink-0 items-center gap-1 tabular-nums text-xs font-semibold text-tp-ink">
            <Clock className="h-3 w-3 text-tp-muted" aria-hidden="true" />
            {elapsed}m
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 rounded bg-tp-subtle px-1.5 py-0.5 text-[11px] font-medium text-tp-ink">
            <Users className="h-3 w-3" aria-hidden="true" />
            {queueEntry.party_size}
          </span>
          {isOffered ? (
            <StatusBadge
              tone="INFO"
              label={
                isAck
                  ? `Acknowledged${queueEntry.offer?.table_labels?.length ? ` · ${queueEntry.offer.table_labels.join("+")}` : ""}`
                  : `Offered${queueEntry.offer?.table_labels?.length ? ` · ${queueEntry.offer.table_labels.join("+")}` : ""}`
              }
              compact
            />
          ) : isReview ? (
            <StatusBadge tone="WARNING" label="Needs review" compact />
          ) : queueEntry.current_status === "READY_NOW" ? (
            <StatusBadge tone="SUCCESS" label="Ready now" compact />
          ) : queueEntry.wait_low_minutes !== null && queueEntry.wait_high_minutes !== null ? (
            <StatusBadge
              tone="NEUTRAL"
              label={`Now ${queueEntry.wait_low_minutes}–${queueEntry.wait_high_minutes}m`}
              compact
            />
          ) : (
            <StatusBadge tone="WARNING" label="Checking" compact />
          )}
          {queueEntry.quoted_wait_low_minutes != null &&
            queueEntry.quoted_wait_high_minutes != null &&
            (queueEntry.quoted_wait_low_minutes !== queueEntry.wait_low_minutes ||
              queueEntry.quoted_wait_high_minutes !== queueEntry.wait_high_minutes) && (
              <span className="text-[10px] text-tp-muted">
                Quoted {queueEntry.quoted_wait_low_minutes}–{queueEntry.quoted_wait_high_minutes}m
              </span>
            )}
          {queueEntry.skip_count >= 2 && (
            <span className="inline-flex items-center gap-0.5 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
              Skipped {queueEntry.skip_count}×
            </span>
          )}
          {isAck && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />}
          {(queueEntry.required_features || []).map((f) => (
            <span
              key={f}
              className="inline-flex items-center gap-0.5 rounded bg-brand-50 px-1.5 py-0.5 text-[10px] font-semibold text-brand-800"
            >
              {f === "step_free" && <Accessibility className="h-3 w-3" aria-hidden="true" />}
              {formatFeatureLabel(f)}
            </span>
          ))}
        </div>
      </button>
    );
  }

  return null;
}
