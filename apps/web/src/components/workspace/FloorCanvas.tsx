"use client";

import React, { useMemo, useRef, useState } from "react";
import { List, Map as MapIcon, Maximize2, Minus, Plus } from "lucide-react";
import {
  deriveTableVisualState,
  formatStageLabel,
  type FloorSection,
  type FloorTable,
  type TableVisualState,
} from "@/lib/workspaceTypes";
import { TableFloorCard } from "@/components/workspace/ui/OpsPrimitives";

const STATE_STYLE: Record<
  TableVisualState,
  { fill: string; stroke: string; badgeBg: string; badgeText: string; shortLabel: string }
> = {
  AVAILABLE: {
    fill: "rgba(16, 185, 129, 0.14)",
    stroke: "#34D399",
    badgeBg: "rgba(16, 185, 129, 0.22)",
    badgeText: "#6EE7B7",
    shortLabel: "Ready",
  },
  OCCUPIED: {
    fill: "rgba(14, 165, 233, 0.14)",
    stroke: "#38BDF8",
    badgeBg: "rgba(14, 165, 233, 0.22)",
    badgeText: "#7DD3FC",
    shortLabel: "Occupied",
  },
  RESERVED: {
    fill: "rgba(139, 92, 246, 0.16)",
    stroke: "#A78BFA",
    badgeBg: "rgba(139, 92, 246, 0.26)",
    badgeText: "#C4B5FD",
    shortLabel: "Protected",
  },
  CLEANING: {
    fill: "rgba(245, 158, 11, 0.14)",
    stroke: "#FBBF24",
    badgeBg: "rgba(245, 158, 11, 0.22)",
    badgeText: "#FCD34D",
    shortLabel: "Cleaning",
  },
  OVERRUNNING: {
    fill: "rgba(244, 63, 94, 0.20)",
    stroke: "#FB7185",
    badgeBg: "rgba(244, 63, 94, 0.30)",
    badgeText: "#FDA4AF",
    shortLabel: "Overrun",
  },
  CLOSED: {
    fill: "rgba(100, 116, 139, 0.16)",
    stroke: "#64748B",
    badgeBg: "rgba(100, 116, 139, 0.24)",
    badgeText: "#CBD5E1",
    shortLabel: "Closed",
  },
};

export function FloorCanvas({
  sections,
  tables,
  selectedTableId,
  recommendedTableIds = [],
  dimIncompatible = false,
  onSelectTable,
  readOnlyNotice,
}: {
  sections: FloorSection[];
  tables: FloorTable[];
  selectedTableId: string | null;
  recommendedTableIds?: string[];
  dimIncompatible?: boolean;
  onSelectTable: (tableId: string) => void;
  readOnlyNotice?: string | null;
}) {
  const [viewMode, setViewMode] = useState<"map" | "list">("map");
  const [sectionFilter, setSectionFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [zoom, setZoom] = useState<number>(1);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const dragRef = useRef<{ startX: number; startY: number; origX: number; origY: number } | null>(
    null
  );

  const recommendedSet = useMemo(() => new Set(recommendedTableIds), [recommendedTableIds]);

  const filteredTables = useMemo(() => {
    return tables.filter((t) => {
      if (sectionFilter !== "ALL" && t.section_code !== sectionFilter) return false;
      if (statusFilter !== "ALL") {
        const vstate = deriveTableVisualState(t);
        if (statusFilter === "ATTENTION") {
          if (vstate !== "OVERRUNNING" && vstate !== "CLEANING" && vstate !== "CLOSED") {
            return false;
          }
        } else if (vstate !== statusFilter) {
          return false;
        }
      }
      return true;
    });
  }, [tables, sectionFilter, statusFilter]);

  const bounds = useMemo(() => {
    const src = filteredTables.length > 0 ? filteredTables : tables;
    if (src.length === 0) return { minX: 0, minY: 0, width: 560, height: 280 };
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const t of src) {
      minX = Math.min(minX, t.x);
      minY = Math.min(minY, t.y);
      maxX = Math.max(maxX, t.x + t.width);
      maxY = Math.max(maxY, t.y + t.height);
    }
    const padX = 36;
    const padY = 48;
    return {
      minX: minX - padX,
      minY: minY - padY,
      width: Math.max(160, maxX - minX + padX * 2),
      height: Math.max(120, maxY - minY + padY * 2),
    };
  }, [filteredTables, tables]);

  const sectionZones = useMemo(() => {
    const map = new Map<
      string,
      { code: string; name: string; minX: number; minY: number; maxX: number; maxY: number; count: number }
    >();
    for (const t of filteredTables) {
      const cur = map.get(t.section_code);
      if (!cur) {
        map.set(t.section_code, {
          code: t.section_code,
          name: t.section_name,
          minX: t.x,
          minY: t.y,
          maxX: t.x + t.width,
          maxY: t.y + t.height,
          count: 1,
        });
      } else {
        cur.minX = Math.min(cur.minX, t.x);
        cur.minY = Math.min(cur.minY, t.y);
        cur.maxX = Math.max(cur.maxX, t.x + t.width);
        cur.maxY = Math.max(cur.maxY, t.y + t.height);
        cur.count += 1;
      }
    }
    return Array.from(map.values());
  }, [filteredTables]);

  const overview = filteredTables.length > 18 && zoom < 1.45;
  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("[data-table-node='true']")) return;
    dragRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      origX: pan.x,
      origY: pan.y,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragRef.current) return;
    setPan({
      x: dragRef.current.origX + (e.clientX - dragRef.current.startX),
      y: dragRef.current.origY + (e.clientY - dragRef.current.startY),
    });
  };

  const handlePointerUp = () => {
    dragRef.current = null;
  };

  return (
    <div className="flex h-full min-h-[400px] flex-col rounded-panel border border-white/10 bg-[#0f141b] shadow-subtle">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by section">
          <button
            type="button"
            onClick={() => { setSectionFilter("ALL"); resetView(); }}
            className={`min-h-[32px] rounded-full border px-2.5 text-xs font-medium transition ${
              sectionFilter === "ALL"
                ? "border-[#a3ff52]/40 bg-[#a3ff52]/15 text-[#a3ff52]"
                : "border-white/10 bg-[#141b24] text-slate-300 hover:border-white/20 hover:text-white"
            }`}
          >
            All sections ({tables.length})
          </button>
          {sections.map((sec) => {
            const count = tables.filter((t) => t.section_code === sec.code).length;
            return (
              <button
                key={sec.code}
                type="button"
                onClick={() => { setSectionFilter(sec.code); resetView(); }}
                className={`min-h-[32px] rounded-full border px-2.5 text-xs font-medium transition ${
                  sectionFilter === sec.code
                    ? "border-[#a3ff52]/40 bg-[#a3ff52]/15 text-[#a3ff52]"
                    : "border-white/10 bg-[#141b24] text-slate-300 hover:border-white/20 hover:text-white"
                }`}
              >
                {sec.name} ({count})
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1.5">
          <select
            aria-label="Filter by table status"
            value={statusFilter}
            onChange={(e) => { setStatusFilter(e.target.value); resetView(); }}
            className="min-h-[32px] rounded-lg border border-white/10 bg-[#141b24] px-2 text-xs font-medium text-slate-200"
          >
            <option value="ALL">All statuses</option>
            <option value="AVAILABLE">Available</option>
            <option value="OCCUPIED">Occupied</option>
            <option value="RESERVED">Reserved</option>
            <option value="CLEANING">Cleaning</option>
            <option value="ATTENTION">Needs attention</option>
            <option value="CLOSED">Closed</option>
          </select>

          <div className="inline-flex rounded-lg border border-white/10 bg-[#090c10] p-0.5">
            <button
              type="button"
              onClick={() => setViewMode("map")}
              aria-pressed={viewMode === "map"}
              className={`inline-flex min-h-[28px] items-center gap-1 rounded-md px-2 text-xs font-medium ${
                viewMode === "map" ? "bg-[#1a2330] text-[#a3ff52]" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <MapIcon className="h-3.5 w-3.5" aria-hidden="true" />
              Map
            </button>
            <button
              type="button"
              onClick={() => setViewMode("list")}
              aria-pressed={viewMode === "list"}
              className={`inline-flex min-h-[28px] items-center gap-1 rounded-md px-2 text-xs font-medium ${
                viewMode === "list" ? "bg-[#1a2330] text-[#a3ff52]" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <List className="h-3.5 w-3.5" aria-hidden="true" />
              List
            </button>
          </div>
        </div>
      </div>

      {readOnlyNotice && (
        <div className="border-b border-violet-400/25 bg-violet-500/10 px-3 py-1.5 text-xs font-medium text-violet-200">
          {readOnlyNotice}
        </div>
      )}

      {/* Map Canvas or Keyboard-Accessible List */}
      {viewMode === "map" ? (
        <div className="relative flex-1 overflow-hidden bg-[#090c10]">
          <div
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
            onPointerLeave={handlePointerUp}
            onPointerCancel={handlePointerUp}
            className="flex h-full min-h-[360px] w-full touch-none cursor-grab items-center justify-center overflow-hidden p-1 active:cursor-grabbing"
          >
            <svg
              viewBox={`${bounds.minX} ${bounds.minY} ${bounds.width} ${bounds.height}`}
              preserveAspectRatio="xMidYMid meet"
              role="img"
              aria-label={`Interactive floor layout showing ${filteredTables.length} tables`}
              data-testid="floor-canvas-svg"
              className="h-full w-full select-none"
              style={{
                transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
                transformOrigin: "center center",
                transition: dragRef.current ? "none" : "transform 160ms ease-out",
              }}
            >
              {/* Section zone backdrops */}
              {sectionZones.map((zone) => (
                <g key={zone.code}>
                  <rect
                    x={zone.minX - 16}
                    y={zone.minY - 30}
                    width={zone.maxX - zone.minX + 32}
                    height={zone.maxY - zone.minY + 46}
                    rx={14}
                    fill="#0F141B"
                    stroke="rgba(255,255,255,0.10)"
                    strokeWidth={1.2}
                    strokeDasharray="4 4"
                  />
                  <text
                    x={zone.minX - 4}
                    y={zone.minY - 12}
                    fontSize={11}
                    fontWeight={700}
                    fill="#94A3B8"
                    style={{ letterSpacing: "0.06em" }}
                  >
                    {zone.name.toUpperCase()} · {zone.count} TABLES
                  </text>
                </g>
              ))}

              {/* Operational tables */}
              {filteredTables.map((t) => {
                const vstate = deriveTableVisualState(t);
                const st = STATE_STYLE[vstate];
                const isSelected = t.id === selectedTableId;
                const isRecommended = recommendedSet.has(t.id);
                const dimmed = dimIncompatible && !isRecommended && !isSelected;
                const isStepFree = t.verified_features.includes("step_free");
                const subLine =
                  vstate === "OVERRUNNING" && t.session
                    ? `Overrun · ${t.session.elapsed_minutes ?? 0}m`
                    : t.session
                      ? `${formatStageLabel(t.session.meal_stage)} · ${t.session.elapsed_minutes ?? 0}m`
                      : t.upcoming_protect_label
                        ? t.upcoming_protect_label
                        : st.shortLabel;

                return (
                  <g
                    key={t.id}
                    data-table-node="true"
                    data-testid={`floor-table-${t.label}`}
                    tabIndex={0}
                    role="button"
                    aria-label={`${t.label}, ${t.seats} seats, ${t.section_name}, ${st.shortLabel}${
                      t.upcoming_protect_label ? `, ${t.upcoming_protect_label}` : ""
                    }${isStepFree ? ", verified step-free" : ""}`}
                    onClick={() => onSelectTable(t.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectTable(t.id);
                      }
                    }}
                    transform={
                      t.rotation
                        ? `rotate(${t.rotation} ${t.x + t.width / 2} ${t.y + t.height / 2})`
                        : undefined
                    }
                    opacity={dimmed ? 0.42 : 1}
                    style={{ cursor: "pointer" }}
                  >
                    {isRecommended && (
                      <rect
                        x={t.x - 4}
                        y={t.y - 4}
                        width={t.width + 8}
                        height={t.height + 8}
                        rx={t.shape === "circle" ? Math.max(t.width, t.height) / 2 : 14}
                        fill="none"
                        stroke="#A3FF52"
                        strokeWidth={2.5}
                        strokeDasharray="5 3"
                      />
                    )}
                    {t.shape === "circle" ? (
                      <ellipse
                        cx={t.x + t.width / 2}
                        cy={t.y + t.height / 2}
                        rx={t.width / 2}
                        ry={t.height / 2}
                        fill={st.fill}
                        stroke={isSelected ? "#A3FF52" : st.stroke}
                        strokeWidth={isSelected ? 3.2 : 1.5}
                      />
                    ) : (
                      <rect
                        x={t.x}
                        y={t.y}
                        width={t.width}
                        height={t.height}
                        rx={t.shape === "booth" ? 16 : 10}
                        fill={st.fill}
                        stroke={isSelected ? "#A3FF52" : st.stroke}
                        strokeWidth={isSelected ? 3.2 : 1.5}
                      />
                    )}
                    <title>{t.label} · {t.seats} seats · {subLine}{isStepFree ? " · Step-free" : ""}</title>
                    {overview ? (
                      <>
                      <text x={t.x + t.width / 2} y={t.y + t.height / 2 - 6}
                        dominantBaseline="central" textAnchor="middle"
                        fontSize={Math.min(22, t.width / Math.max(2, t.label.length * 0.8))}
                        fontWeight={700} fill={st.badgeText}>
                        {t.label}
                      </text>
                      <text x={t.x + t.width / 2} y={t.y + t.height / 2 + 12}
                        dominantBaseline="central" textAnchor="middle"
                        fontSize={11} fontWeight={700} fill={st.badgeText}>
                        {vstate === "AVAILABLE" ? "○" : vstate === "OCCUPIED" ? "●" : vstate === "RESERVED" ? "◇" : vstate === "CLEANING" ? "◌" : vstate === "OVERRUNNING" ? "!" : "×"}
                        {isRecommended ? " ★" : ""}
                      </text>
                      </>
                    ) : (
                    <>
                    <text
                      x={t.x + 10}
                      y={t.y + 20}
                      fontSize={12.5}
                      fontWeight={700}
                      fill="#F1F5F9"
                    >
                      {t.label}
                    </text>
                    <text
                      x={t.x + t.width - 10}
                      y={t.y + 20}
                      textAnchor="end"
                      fontSize={10}
                      fontWeight={600}
                      fill="#94A3B8"
                    >
                      {t.seats}p
                    </text>
                    <text
                      x={t.x + 10}
                      y={t.y + 39}
                      fontSize={9.5}
                      fontWeight={600}
                      fill={st.badgeText}
                    >
                      {subLine.length > 18 ? `${subLine.slice(0, 17)}…` : subLine}
                    </text>
                    <text
                      x={t.x + 10}
                      y={t.y + t.height - 10}
                      fontSize={8.5}
                      fontWeight={500}
                      fill="#94A3B8"
                    >
                      {isStepFree ? "Step-free · " : ""}
                      {t.seats} seats
                    </text>
                    </>
                    )}
                  </g>
                );
              })}
            </svg>
          </div>

          {overview && (
            <div className="pointer-events-none absolute inset-x-2 top-2 text-center text-xs text-slate-400">
              Overview shows table ID and status. Zoom in for times and capacity.
            </div>
          )}
          {/* Zoom controls */}
          <div className="absolute bottom-3 right-3 flex items-center gap-1 rounded-lg border border-white/15 bg-[#0f141b]/95 p-1 shadow-panel backdrop-blur">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(0.6, Number((z - 0.15).toFixed(2))))}
              aria-label="Zoom out"
              className="flex h-11 w-11 items-center justify-center rounded text-slate-200 hover:bg-white/[0.08]"
            >
              <Minus className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <span className="tp-mono-num min-w-[40px] text-center text-[11px] font-medium text-slate-300">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(3.5, Number((z + 0.15).toFixed(2))))}
              aria-label="Zoom in"
              className="flex h-11 w-11 items-center justify-center rounded text-slate-200 hover:bg-white/[0.08]"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={resetView}
              aria-label="Fit floor to screen"
              className="flex h-11 w-11 items-center justify-center rounded text-slate-200 hover:bg-white/[0.08]"
            >
              <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      ) : (
        <div className="flex-1 space-y-5 overflow-y-auto bg-[#090c10] p-3">
          {sectionZones.map((zone, idx) => {
            const zoneTables = filteredTables.filter((t) => t.section_code === zone.code);
            return (
              <div key={zone.code} className="space-y-2.5">
                <div className="flex items-center justify-between border-b border-white/10 pb-1.5">
                  <h3 className="tp-mono-num text-[11px] font-semibold uppercase tracking-widest text-slate-400">
                    {String(idx + 1).padStart(2, "0")} {zone.name} · {zoneTables.length} tables
                  </h3>
                </div>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
                  {zoneTables.map((t) => {
                    const overrunMins =
                      t.session?.overrun_flagged && t.session.elapsed_minutes != null
                        ? Math.max(1, t.session.elapsed_minutes - 75)
                        : null;
                    return (
                      <TableFloorCard
                        key={t.id}
                        testId={`table-card-${t.label}`}
                        label={t.label}
                        seats={t.seats}
                        state={t.physical_state}
                        selected={t.id === selectedTableId}
                        verifiedFeatures={t.verified_features}
                        guestName={t.session ? `Party of ${t.session.party_size}` : null}
                        partySize={t.session?.party_size ?? null}
                        mealStage={t.session?.meal_stage ?? null}
                        elapsedMinutes={t.session?.elapsed_minutes ?? null}
                        overrunMinutes={overrunMins}
                        unacknowledgedNotesCount={
                          t.session?.service_notes && !t.session.notes_acknowledged ? 1 : 0
                        }
                        protectedBooking={
                          t.next_commitment
                            ? {
                                guestName: t.next_commitment.guest_display_name || "Reserved",
                                partySize: t.next_commitment.party_size ?? 0,
                                promisedTime: t.next_commitment.local_start_label,
                              }
                            : null
                        }
                        closureReason={t.closure_reason}
                        onClick={() => onSelectTable(t.id)}
                      />
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Persistent legend: text + symbol, not colour alone */}
      <div className="flex flex-wrap items-center gap-3 border-t border-white/10 bg-[#0f141b] px-3 py-2 text-[11px] text-slate-400">
        {(
          [
            ["AVAILABLE", "○", "text-emerald-300"],
            ["OCCUPIED", "●", "text-sky-300"],
            ["RESERVED", "◇", "text-violet-300"],
            ["CLEANING", "◌", "text-amber-300"],
            ["OVERRUNNING", "!", "text-rose-400"],
            ["CLOSED", "×", "text-slate-400"],
          ] as const
        ).map(([k, mark, color]) => (
          <span key={k} className="inline-flex items-center gap-1.5">
            <span className={`font-bold ${color}`} aria-hidden="true">
              {mark}
            </span>
            <span>{STATE_STYLE[k].shortLabel}</span>
          </span>
        ))}
        <span className="inline-flex items-center gap-1.5">
          <span className="font-bold text-[#a3ff52]" aria-hidden="true">
            ★
          </span>
          <span>Recommended</span>
        </span>
      </div>
    </div>
  );
}
