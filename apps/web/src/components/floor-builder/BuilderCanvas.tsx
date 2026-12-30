"use client";

import React, { useMemo, useRef, useState } from "react";
import {
  type BuilderCombo,
  type BuilderDocument,
  type BuilderElement,
  type BuilderTable,
  type ElementPreset,
  type TablePreset,
} from "@/components/floor-builder/builderTypes";

export type SelectionItem = { type: "table" | "element"; id: string };

interface DragInteraction {
  mode: "move" | "resize" | "rotate" | "pan";
  pointerId: number;
  startClientX: number;
  startClientY: number;
  originPanX: number;
  originPanY: number;
  targetType?: "table" | "element";
  targetId?: string;
  corner?: "nw" | "ne" | "sw" | "se";
  initialTables: Map<string, { x: number; y: number; width: number; height: number; rotation: number }>;
  initialElements: Map<string, { x: number; y: number; width: number; height: number; rotation: number }>;
  moved: boolean;
}

const GRID_SIZE = 20;
const SNAP_THRESHOLD = 6;

function snapVal(v: number, enabled: boolean): number {
  return enabled ? Math.round(v / GRID_SIZE) * GRID_SIZE : Math.round(v);
}

export function BuilderCanvas({
  doc,
  activeFloor,
  toolMode,
  selected,
  zoom,
  pan,
  showGrid,
  snapToGrid,
  showCombinations,
  onZoomChange,
  onPanChange,
  onSelect,
  onCommitDrag,
  onDropTablePreset,
  onDropElementPreset,
  onPerfSample,
}: {
  doc: BuilderDocument;
  activeFloor: string;
  toolMode: "select" | "pan";
  selected: SelectionItem[];
  zoom: number;
  pan: { x: number; y: number };
  showGrid: boolean;
  snapToGrid: boolean;
  showCombinations: boolean;
  onZoomChange: (zoom: number) => void;
  onPanChange: (pan: { x: number; y: number }) => void;
  onSelect: (items: SelectionItem[]) => void;
  onCommitDrag: (
    tablePatches: Map<string, Partial<BuilderTable>>,
    elementPatches: Map<string, Partial<BuilderElement>>
  ) => void;
  onDropTablePreset: (preset: TablePreset, x: number, y: number) => void;
  onDropElementPreset: (preset: ElementPreset, x: number, y: number) => void;
  onPerfSample?: (ms: number) => void;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const dragRef = useRef<DragInteraction | null>(null);
  const [liveTables, setLiveTables] = useState<Map<string, Partial<BuilderTable>>>(() => new Map());
  const [liveElements, setLiveElements] = useState<Map<string, Partial<BuilderElement>>>(() => new Map());
  const [guides, setGuides] = useState<{ x?: number; y?: number }>({});

  const selectedTableIds = useMemo(
    () => new Set(selected.filter((s) => s.type === "table").map((s) => s.id)),
    [selected]
  );
  const selectedElementIds = useMemo(
    () => new Set(selected.filter((s) => s.type === "element").map((s) => s.id)),
    [selected]
  );
  const sectionColors = useMemo(
    () => new Map(doc.sections.map((s) => [s.code, s.color || "#0F766E"])),
    [doc.sections]
  );

  const floorTables = useMemo(
    () => doc.tables.filter((t) => t.floor_name === activeFloor),
    [doc.tables, activeFloor]
  );
  const floorElements = useMemo(
    () =>
      doc.layout_metadata.elements
        .filter((el) => el.floor_name === activeFloor)
        .slice()
        .sort((a, b) => a.layer_order - b.layer_order),
    [doc.layout_metadata.elements, activeFloor]
  );

  const viewBox = useMemo(() => {
    let maxX = 1200;
    let maxY = 760;
    for (const t of floorTables) {
      maxX = Math.max(maxX, t.x + t.width + 120);
      maxY = Math.max(maxY, t.y + t.height + 120);
    }
    for (const el of floorElements) {
      maxX = Math.max(maxX, el.x + el.width + 120);
      maxY = Math.max(maxY, el.y + el.height + 120);
    }
    return { width: maxX, height: maxY };
  }, [floorTables, floorElements]);

  const toCanvasCoords = (clientX: number, clientY: number): { x: number; y: number } => {
    const svg = svgRef.current;
    if (!svg) return { x: 0, y: 0 };
    const rect = svg.getBoundingClientRect();
    const scaleX = viewBox.width / Math.max(1, rect.width);
    const scaleY = viewBox.height / Math.max(1, rect.height);
    return {
      x: Math.max(0, Math.round((clientX - rect.left) * scaleX)),
      y: Math.max(0, Math.round((clientY - rect.top) * scaleY)),
    };
  };

  const clientDeltaToCanvas = (dxPx: number, dyPx: number): { dx: number; dy: number } => {
    const svg = svgRef.current;
    if (!svg) return { dx: dxPx, dy: dyPx };
    const rect = svg.getBoundingClientRect();
    return {
      dx: (dxPx * viewBox.width) / Math.max(1, rect.width),
      dy: (dyPx * viewBox.height) / Math.max(1, rect.height),
    };
  };

  const getEffTable = (t: BuilderTable): BuilderTable => {
    const patch = liveTables.get(t.client_id);
    return patch ? { ...t, ...patch } : t;
  };

  const getEffElement = (el: BuilderElement): BuilderElement => {
    const patch = liveElements.get(el.id);
    return patch ? { ...el, ...patch } : el;
  };

  const beginMove = (
    e: React.PointerEvent,
    type: "table" | "element",
    id: string,
    locked: boolean
  ) => {
    e.stopPropagation();
    const isAlreadySelected =
      type === "table" ? selectedTableIds.has(id) : selectedElementIds.has(id);

    if (e.shiftKey) {
      if (isAlreadySelected) {
        onSelect(selected.filter((s) => !(s.type === type && s.id === id)));
      } else {
        onSelect([...selected, { type, id }]);
      }
      return;
    }

    const nextSelection: SelectionItem[] = isAlreadySelected ? selected : [{ type, id }];
    if (!isAlreadySelected) onSelect(nextSelection);

    // Guard: prevent accidental touch dragging of unselected items or locked items
    if (toolMode === "pan" || locked || (e.pointerType === "touch" && !isAlreadySelected)) {
      return;
    }

    const initialTables = new Map<
      string,
      { x: number; y: number; width: number; height: number; rotation: number }
    >();
    const initialElements = new Map<
      string,
      { x: number; y: number; width: number; height: number; rotation: number }
    >();
    for (const item of nextSelection) {
      if (item.type === "table") {
        const t = floorTables.find((x) => x.client_id === item.id);
        if (t && !t.locked) {
          initialTables.set(t.client_id, {
            x: t.x,
            y: t.y,
            width: t.width,
            height: t.height,
            rotation: t.rotation,
          });
        }
      } else {
        const el = floorElements.find((x) => x.id === item.id);
        if (el && !el.locked) {
          initialElements.set(el.id, {
            x: el.x,
            y: el.y,
            width: el.width,
            height: el.height,
            rotation: el.rotation,
          });
        }
      }
    }

    dragRef.current = {
      mode: "move",
      pointerId: e.pointerId,
      startClientX: e.clientX,
      startClientY: e.clientY,
      originPanX: pan.x,
      originPanY: pan.y,
      targetType: type,
      targetId: id,
      initialTables,
      initialElements,
      moved: false,
    };
    (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
  };

  const beginResize = (
    e: React.PointerEvent,
    type: "table" | "element",
    id: string,
    corner: "nw" | "ne" | "sw" | "se"
  ) => {
    e.stopPropagation();
    const initialTables = new Map<
      string,
      { x: number; y: number; width: number; height: number; rotation: number }
    >();
    const initialElements = new Map<
      string,
      { x: number; y: number; width: number; height: number; rotation: number }
    >();
    if (type === "table") {
      const t = floorTables.find((x) => x.client_id === id);
      if (!t || t.locked) return;
      initialTables.set(id, { x: t.x, y: t.y, width: t.width, height: t.height, rotation: t.rotation });
    } else {
      const el = floorElements.find((x) => x.id === id);
      if (!el || el.locked) return;
      initialElements.set(id, {
        x: el.x,
        y: el.y,
        width: el.width,
        height: el.height,
        rotation: el.rotation,
      });
    }
    dragRef.current = {
      mode: "resize",
      pointerId: e.pointerId,
      startClientX: e.clientX,
      startClientY: e.clientY,
      originPanX: pan.x,
      originPanY: pan.y,
      targetType: type,
      targetId: id,
      corner,
      initialTables,
      initialElements,
      moved: false,
    };
    svgRef.current?.setPointerCapture?.(e.pointerId);
  };

  const beginRotate = (e: React.PointerEvent, type: "table" | "element", id: string) => {
    e.stopPropagation();
    const initialTables = new Map<
      string,
      { x: number; y: number; width: number; height: number; rotation: number }
    >();
    const initialElements = new Map<
      string,
      { x: number; y: number; width: number; height: number; rotation: number }
    >();
    if (type === "table") {
      const t = floorTables.find((x) => x.client_id === id);
      if (!t || t.locked) return;
      initialTables.set(id, { x: t.x, y: t.y, width: t.width, height: t.height, rotation: t.rotation });
    } else {
      const el = floorElements.find((x) => x.id === id);
      if (!el || el.locked) return;
      initialElements.set(id, {
        x: el.x,
        y: el.y,
        width: el.width,
        height: el.height,
        rotation: el.rotation,
      });
    }
    dragRef.current = {
      mode: "rotate",
      pointerId: e.pointerId,
      startClientX: e.clientX,
      startClientY: e.clientY,
      originPanX: pan.x,
      originPanY: pan.y,
      targetType: type,
      targetId: id,
      initialTables,
      initialElements,
      moved: false,
    };
    svgRef.current?.setPointerCapture?.(e.pointerId);
  };

  const handleCanvasPointerDown = (e: React.PointerEvent) => {
    if (toolMode === "pan" || e.button === 1) {
      dragRef.current = {
        mode: "pan",
        pointerId: e.pointerId,
        startClientX: e.clientX,
        startClientY: e.clientY,
        originPanX: pan.x,
        originPanY: pan.y,
        initialTables: new Map(),
        initialElements: new Map(),
        moved: false,
      };
      svgRef.current?.setPointerCapture?.(e.pointerId);
      return;
    }
    onSelect([]);
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    const d = dragRef.current;
    if (!d) return;
    const t0 = performance.now();

    if (d.mode === "pan") {
      onPanChange({
        x: d.originPanX + (e.clientX - d.startClientX),
        y: d.originPanY + (e.clientY - d.startClientY),
      });
      return;
    }

    const { dx, dy } = clientDeltaToCanvas(e.clientX - d.startClientX, e.clientY - d.startClientY);
    if (Math.abs(dx) > 1 || Math.abs(dy) > 1) d.moved = true;

    if (d.mode === "move") {
      let guideX: number | undefined;
      let guideY: number | undefined;
      let snapDx = dx;
      let snapDy = dy;

      // Smart alignment guides for single-table drags
      if (d.targetType === "table" && d.targetId && d.initialTables.size === 1) {
        const init = d.initialTables.get(d.targetId);
        if (init) {
          const cx = init.x + dx + init.width / 2;
          const cy = init.y + dy + init.height / 2;
          for (const other of floorTables) {
            if (other.client_id === d.targetId) continue;
            const ocx = other.x + other.width / 2;
            const ocy = other.y + other.height / 2;
            if (Math.abs(cx - ocx) <= SNAP_THRESHOLD) {
              snapDx = ocx - init.width / 2 - init.x;
              guideX = ocx;
            }
            if (Math.abs(cy - ocy) <= SNAP_THRESHOLD) {
              snapDy = ocy - init.height / 2 - init.y;
              guideY = ocy;
            }
          }
        }
      }
      setGuides({ x: guideX, y: guideY });

      const nextT = new Map<string, Partial<BuilderTable>>();
      d.initialTables.forEach((init, id) => {
        nextT.set(id, {
          x: Math.max(0, Math.min(5000, snapVal(init.x + snapDx, snapToGrid && guideX === undefined))),
          y: Math.max(0, Math.min(5000, snapVal(init.y + snapDy, snapToGrid && guideY === undefined))),
        });
      });
      const nextE = new Map<string, Partial<BuilderElement>>();
      d.initialElements.forEach((init, id) => {
        nextE.set(id, {
          x: Math.max(0, Math.min(5000, snapVal(init.x + dx, snapToGrid))),
          y: Math.max(0, Math.min(5000, snapVal(init.y + dy, snapToGrid))),
        });
      });
      setLiveTables(nextT);
      setLiveElements(nextE);
    } else if (d.mode === "resize" && d.targetId && d.corner) {
      const applyResize = (init: { x: number; y: number; width: number; height: number }) => {
        let x = init.x;
        let y = init.y;
        let width = init.width;
        let height = init.height;
        if (d.corner === "se") {
          width = Math.max(32, snapVal(init.width + dx, snapToGrid));
          height = Math.max(24, snapVal(init.height + dy, snapToGrid));
        } else if (d.corner === "sw") {
          const nw = Math.max(32, snapVal(init.width - dx, snapToGrid));
          x = init.x + (init.width - nw);
          width = nw;
          height = Math.max(24, snapVal(init.height + dy, snapToGrid));
        } else if (d.corner === "ne") {
          width = Math.max(32, snapVal(init.width + dx, snapToGrid));
          const nh = Math.max(24, snapVal(init.height - dy, snapToGrid));
          y = init.y + (init.height - nh);
          height = nh;
        } else {
          const nw = Math.max(32, snapVal(init.width - dx, snapToGrid));
          const nh = Math.max(24, snapVal(init.height - dy, snapToGrid));
          x = init.x + (init.width - nw);
          y = init.y + (init.height - nh);
          width = nw;
          height = nh;
        }
        return { x: Math.max(0, x), y: Math.max(0, y), width, height };
      };
      if (d.targetType === "table") {
        const init = d.initialTables.get(d.targetId);
        if (init) setLiveTables(new Map([[d.targetId, applyResize(init)]]));
      } else {
        const init = d.initialElements.get(d.targetId);
        if (init) setLiveElements(new Map([[d.targetId, applyResize(init)]]));
      }
    } else if (d.mode === "rotate" && d.targetId) {
      const init =
        d.targetType === "table"
          ? d.initialTables.get(d.targetId)
          : d.initialElements.get(d.targetId);
      if (init) {
        const pt = toCanvasCoords(e.clientX, e.clientY);
        const cx = init.x + init.width / 2;
        const cy = init.y + init.height / 2;
        const angle = (Math.atan2(pt.y - cy, pt.x - cx) * 180) / Math.PI + 90;
        const snapped = Math.round(angle / 5) * 5;
        const rot = ((snapped % 360) + 360) % 360;
        if (d.targetType === "table") {
          setLiveTables(new Map([[d.targetId, { rotation: rot }]]));
        } else {
          setLiveElements(new Map([[d.targetId, { rotation: rot }]]));
        }
      }
    }

    if (onPerfSample) {
      onPerfSample(performance.now() - t0);
    }
  };

  const handlePointerUp = () => {
    const d = dragRef.current;
    dragRef.current = null;
    setGuides({});
    if (!d) return;
    if (d.mode !== "pan" && d.moved && (liveTables.size > 0 || liveElements.size > 0)) {
      onCommitDrag(new Map(liveTables), new Map(liveElements));
    }
    setLiveTables(new Map());
    setLiveElements(new Map());
  };

  const handleWheel = (e: React.WheelEvent) => {
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      const delta = e.deltaY < 0 ? 0.1 : -0.1;
      onZoomChange(Math.max(0.4, Math.min(2.5, Number((zoom + delta).toFixed(2)))));
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const coords = toCanvasCoords(e.clientX, e.clientY);
    const tblData = e.dataTransfer.getData("application/tp-table");
    if (tblData) {
      const preset = JSON.parse(tblData) as TablePreset;
      onDropTablePreset(preset, snapVal(coords.x, snapToGrid), snapVal(coords.y, snapToGrid));
      return;
    }
    const elData = e.dataTransfer.getData("application/tp-element");
    if (elData) {
      const preset = JSON.parse(elData) as ElementPreset;
      onDropElementPreset(preset, snapVal(coords.x, snapToGrid), snapVal(coords.y, snapToGrid));
    }
  };

  // Pre-compute combination link lines on this floor
  const comboLines = useMemo(() => {
    if (!showCombinations) return [];
    const byLabel = new Map(floorTables.map((t) => [t.label.toUpperCase(), getEffTable(t)]));
    const lines: Array<{ combo: BuilderCombo; x1: number; y1: number; x2: number; y2: number; key: string }> = [];
    for (const c of doc.combinations) {
      const members = c.member_labels
        .map((m) => byLabel.get(m.toUpperCase()))
        .filter(Boolean) as BuilderTable[];
      for (let i = 0; i < members.length - 1; i++) {
        const a = members[i];
        const b = members[i + 1];
        lines.push({
          combo: c,
          x1: a.x + a.width / 2,
          y1: a.y + a.height / 2,
          x2: b.x + b.width / 2,
          y2: b.y + b.height / 2,
          key: `${c.client_id}-${i}`,
        });
      }
    }
    return lines;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc.combinations, floorTables, liveTables, showCombinations]);

  const bg = doc.layout_metadata.background_image || null;

  return (
    <div
      onWheel={handleWheel}
      onDragOver={(e) => e.preventDefault()}
      onDrop={handleDrop}
      className={`relative flex flex-1 items-center justify-center overflow-hidden bg-[#090c10] ${
        toolMode === "pan" ? "cursor-grab active:cursor-grabbing" : "cursor-default"
      }`}
    >
      <svg
        ref={svgRef}
        data-testid="builder-canvas-svg"
        viewBox={`0 0 ${viewBox.width} ${viewBox.height}`}
        role="img"
        aria-label={`Floor plan builder canvas for ${activeFloor} with ${floorTables.length} tables`}
        onPointerDown={handleCanvasPointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        style={{
          transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
          transformOrigin: "center center",
          touchAction: "none",
        }}
        className="h-full max-h-[calc(100vh-180px)] w-full select-none rounded-lg border border-tp-border bg-[#0f141b] shadow-subtle"
      >
        <defs>
          <pattern id="tp-builder-grid" width={GRID_SIZE} height={GRID_SIZE} patternUnits="userSpaceOnUse">
            <path d={`M ${GRID_SIZE} 0 L 0 0 0 ${GRID_SIZE}`} fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth={0.7} />
          </pattern>
        </defs>

        {showGrid && <rect x={0} y={0} width={viewBox.width} height={viewBox.height} fill="url(#tp-builder-grid)" />}

        {/* Background reference tracing image */}
        {bg?.data_url && (
          <image
            href={bg.data_url}
            x={bg.x}
            y={bg.y}
            width={viewBox.width * bg.scale}
            height={viewBox.height * bg.scale}
            opacity={bg.opacity}
            preserveAspectRatio="xMinYMin meet"
            pointerEvents="none"
          />
        )}

        {/* Smart alignment guides */}
        {guides.x !== undefined && (
          <line x1={guides.x} y1={0} x2={guides.x} y2={viewBox.height} stroke="#A3FF52" strokeWidth={1.2} strokeDasharray="4 3" pointerEvents="none" />
        )}
        {guides.y !== undefined && (
          <line x1={0} y1={guides.y} x2={viewBox.width} y2={guides.y} stroke="#A3FF52" strokeWidth={1.2} strokeDasharray="4 3" pointerEvents="none" />
        )}

        {/* Non-bookable structural/restaurant/accessibility elements */}
        {floorElements.map((raw) => {
          const el = getEffElement(raw);
          const isSel = selectedElementIds.has(el.id);
          const fill =
            el.category === "accessibility"
              ? "rgba(16, 185, 129, 0.14)"
              : el.category === "restaurant"
                ? "#141b24"
                : "#1a2330";
          const stroke =
            el.category === "accessibility"
              ? "#34D399"
              : el.category === "restaurant"
                ? "rgba(255,255,255,0.22)"
                : "rgba(255,255,255,0.16)";

          return (
            <g
              key={el.id}
              data-element-node="true"
              data-testid={`builder-element-${el.id}`}
              transform={`rotate(${el.rotation} ${el.x + el.width / 2} ${el.y + el.height / 2})`}
              onPointerDown={(e) => beginMove(e, "element", el.id, el.locked)}
              style={{ cursor: el.locked ? "not-allowed" : "move" }}
            >
              <rect
                x={el.x}
                y={el.y}
                width={el.width}
                height={el.height}
                rx={4}
                fill={fill}
                stroke={isSel ? "#0F766E" : stroke}
                strokeWidth={isSel ? 2.5 : 1.2}
                strokeDasharray={el.category === "accessibility" ? "5 3" : el.category === "restaurant" ? "3 2" : undefined}
              />
              <text
                x={el.x + el.width / 2}
                y={el.y + el.height / 2 + 4}
                textAnchor="middle"
                fontSize={10}
                fontWeight={600}
                fill="#CBD5E1"
                pointerEvents="none"
              >
                {el.label}
              </text>
              {isSel && !el.locked && selected.length === 1 && (
                <>
                  <circle cx={el.x + el.width} cy={el.y + el.height} r={5} fill="#0F766E" stroke="#FFFFFF" strokeWidth={1.5} onPointerDown={(e) => beginResize(e, "element", el.id, "se")} style={{ cursor: "nwse-resize" }} />
                  <circle cx={el.x + el.width / 2} cy={el.y - 16} r={5} fill="#FFFFFF" stroke="#0F766E" strokeWidth={1.8} onPointerDown={(e) => beginRotate(e, "element", el.id)} style={{ cursor: "grab" }} />
                </>
              )}
            </g>
          );
        })}

        {/* Approved combination links */}
        {comboLines.map((ln) => (
          <g key={ln.key} pointerEvents="none">
            <line
              x1={ln.x1}
              y1={ln.y1}
              x2={ln.x2}
              y2={ln.y2}
              stroke={ln.combo.approved ? "#7C3AED" : "#B45309"}
              strokeWidth={2.5}
              strokeDasharray="6 4"
            />
            <rect
              x={(ln.x1 + ln.x2) / 2 - 22}
              y={(ln.y1 + ln.y2) / 2 - 9}
              width={44}
              height={18}
              rx={9}
              fill="#1e1b4b"
              stroke="#A78BFA"
              strokeWidth={1}
            />
            <text
              x={(ln.x1 + ln.x2) / 2}
              y={(ln.y1 + ln.y2) / 2 + 3.5}
              textAnchor="middle"
              fontSize={9}
              fontWeight={700}
              fill="#DDD6FE"
            >
              {ln.combo.effective_seats}p
            </text>
          </g>
        ))}

        {/* Operational tables */}
        {floorTables.map((raw) => {
          const t = getEffTable(raw);
          const isSel = selectedTableIds.has(t.client_id);
          const secColor = sectionColors.get(t.section_code) || "#38BDF8";
          const fill = !t.active ? "#141b24" : isSel ? "rgba(163, 255, 82, 0.14)" : "#141b24";
          const stroke = isSel ? "#A3FF52" : !t.active ? "#475569" : secColor;
          const cx = t.x + t.width / 2;
          const cy = t.y + t.height / 2;

          return (
            <g
              key={t.client_id}
              data-builder-table="true"
              data-testid={`builder-table-${t.label}`}
              transform={`rotate(${t.rotation} ${cx} ${cy})`}
              onPointerDown={(e) => beginMove(e, "table", t.client_id, t.locked)}
              style={{ cursor: t.locked ? "not-allowed" : "move" }}
              opacity={t.active ? 1 : 0.6}
            >
              {t.shape === "circle" ? (
                <ellipse
                  cx={cx}
                  cy={cy}
                  rx={t.width / 2}
                  ry={t.height / 2}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isSel ? 3 : 2}
                />
              ) : (
                <rect
                  x={t.x}
                  y={t.y}
                  width={t.width}
                  height={t.height}
                  rx={t.shape === "booth" ? 16 : 9}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isSel ? 3 : 2}
                />
              )}
              <text
                x={cx}
                y={cy - 2}
                textAnchor="middle"
                fontSize={12}
                fontWeight={700}
                fill="#F1F5F9"
                pointerEvents="none"
              >
                {t.label}
              </text>
              <text
                x={cx}
                y={cy + 13}
                textAnchor="middle"
                fontSize={10}
                fill="#94A3B8"
                pointerEvents="none"
              >
                {t.seats}p · {t.section_code}
                {t.verified_features.includes("step_free") ? " ♿" : ""}
              </text>
              {t.locked && (
                <text x={t.x + 8} y={t.y + 13} fontSize={9} fontWeight={700} fill="#B45309" pointerEvents="none">
                  L
                </text>
              )}

              {/* Resize & rotate handles when single table selected */}
              {isSel && !t.locked && selected.length === 1 && (
                <>
                  <line x1={cx} y1={t.y} x2={cx} y2={t.y - 16} stroke="#0F766E" strokeWidth={1.5} pointerEvents="none" />
                  <circle
                    cx={cx}
                    cy={t.y - 16}
                    r={5.5}
                    fill="#FFFFFF"
                    stroke="#0F766E"
                    strokeWidth={2}
                    onPointerDown={(e) => beginRotate(e, "table", t.client_id)}
                    style={{ cursor: "grab" }}
                  />
                  {(["nw", "ne", "sw", "se"] as const).map((corner) => {
                    const hx = corner.endsWith("e") ? t.x + t.width : t.x;
                    const hy = corner.startsWith("s") ? t.y + t.height : t.y;
                    return (
                      <rect
                        key={corner}
                        x={hx - 4.5}
                        y={hy - 4.5}
                        width={9}
                        height={9}
                        rx={2}
                        fill="#0F766E"
                        stroke="#FFFFFF"
                        strokeWidth={1.5}
                        onPointerDown={(e) => beginResize(e, "table", t.client_id, corner)}
                        style={{ cursor: corner === "nw" || corner === "se" ? "nwse-resize" : "nesw-resize" }}
                      />
                    );
                  })}
                </>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
