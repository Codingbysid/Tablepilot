"use client";

import React, { useState } from "react";
import {
  Accessibility,
  Building2,
  Hand,
  ImagePlus,
  Layers,
  LayoutGrid,
  MousePointer2,
  Plus,
  Sparkles,
  Trash2,
  UtensilsCrossed,
} from "lucide-react";
import {
  ACCESSIBILITY_PRESETS,
  AI_FLOOR_RECOGNITION_ENABLED,
  DEFAULT_FLOORS,
  RESTAURANT_PRESETS,
  SECTION_COLORS,
  STARTER_TEMPLATES,
  STRUCTURAL_PRESETS,
  TABLE_PRESETS,
  type BackgroundTraceConfig,
  type BuilderDocument,
  type BuilderSection,
  type ElementPreset,
  type TablePreset,
  type TemplateDef,
} from "@/components/floor-builder/builderTypes";

type ToolboxTab = "tables" | "structure" | "restaurant" | "access" | "sections" | "templates";

export function ToolboxPanel({
  toolMode,
  onToolModeChange,
  doc,
  activeFloor,
  onActiveFloorChange,
  onAddFloor,
  onAddSection,
  onUpdateSection,
  onDeleteSection,
  onAddTable,
  onAddElement,
  onApplyTemplate,
  onBulk100Tables,
  onBackgroundChange,
}: {
  toolMode: "select" | "pan";
  onToolModeChange: (mode: "select" | "pan") => void;
  doc: BuilderDocument;
  activeFloor: string;
  onActiveFloorChange: (floor: string) => void;
  onAddFloor: (floorName: string) => void;
  onAddSection: (sec: BuilderSection) => void;
  onUpdateSection: (code: string, patch: Partial<BuilderSection>) => void;
  onDeleteSection: (code: string) => void;
  onAddTable: (preset: TablePreset) => void;
  onAddElement: (preset: ElementPreset) => void;
  onApplyTemplate: (tpl: TemplateDef) => void;
  onBulk100Tables: () => void;
  onBackgroundChange: (bg: BackgroundTraceConfig | null) => void;
}) {
  const [tab, setTab] = useState<ToolboxTab>("tables");
  const [newFloorName, setNewFloorName] = useState("");
  const [newSecName, setNewSecName] = useState("");
  const [uploadError, setUploadError] = useState<string | null>(null);

  const bg = doc.layout_metadata.background_image || null;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setUploadError(null);
    const file = e.target.files?.[0];
    if (!file) return;
    if (!["image/png", "image/jpeg"].includes(file.type)) {
      setUploadError("Only PNG or JPEG images are supported.");
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      setUploadError("Image must be 2 MB or smaller.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const result = typeof reader.result === "string" ? reader.result : "";
      onBackgroundChange({
        data_url: result,
        opacity: bg?.opacity ?? 0.35,
        x: bg?.x ?? 0,
        y: bg?.y ?? 0,
        scale: bg?.scale ?? 1,
        locked: true,
        filename: file.name,
      });
    };
    reader.readAsDataURL(file);
  };

  const tabButton = (id: ToolboxTab, label: string, icon: React.ReactNode) => (
    <button
      key={id}
      type="button"
      onClick={() => setTab(id)}
      aria-pressed={tab === id}
      className={`flex min-h-[34px] flex-1 flex-col items-center justify-center rounded-md px-1.5 py-1 text-[10px] font-medium transition-colors ${
        tab === id
          ? "bg-[#a3ff52]/10 text-[#a3ff52] ring-1 ring-brand-200"
          : "text-tp-muted hover:bg-tp-surface2 hover:text-white"
      }`}
    >
      {icon}
      <span className="mt-0.5 leading-none">{label}</span>
    </button>
  );

  return (
    <aside
      aria-label="Floor builder toolbox"
      className="flex h-full w-full flex-col border-r border-tp-border bg-[#0f141b] xl:w-[272px] xl:shrink-0"
    >
      {/* Pointer Mode */}
      <div className="flex items-center gap-1.5 border-b border-tp-border p-2.5">
        <button
          type="button"
          onClick={() => onToolModeChange("select")}
          aria-pressed={toolMode === "select"}
          className={`inline-flex min-h-[34px] flex-1 items-center justify-center gap-1.5 rounded-md px-2 text-xs font-medium ${
            toolMode === "select"
              ? "bg-tp-ink text-white"
              : "bg-tp-surface2 text-tp-muted hover:text-white"
          }`}
        >
          <MousePointer2 className="h-3.5 w-3.5" aria-hidden="true" />
          Select (V)
        </button>
        <button
          type="button"
          onClick={() => onToolModeChange("pan")}
          aria-pressed={toolMode === "pan"}
          className={`inline-flex min-h-[34px] flex-1 items-center justify-center gap-1.5 rounded-md px-2 text-xs font-medium ${
            toolMode === "pan"
              ? "bg-tp-ink text-white"
              : "bg-tp-surface2 text-tp-muted hover:text-white"
          }`}
        >
          <Hand className="h-3.5 w-3.5" aria-hidden="true" />
          Pan
        </button>
      </div>

      {/* Category Tabs */}
      <div className="grid grid-cols-3 gap-1 border-b border-tp-border bg-tp-bg p-2">
        {tabButton("tables", "Tables", <LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" />)}
        {tabButton("structure", "Structure", <Building2 className="h-3.5 w-3.5" aria-hidden="true" />)}
        {tabButton("restaurant", "Zones", <UtensilsCrossed className="h-3.5 w-3.5" aria-hidden="true" />)}
        {tabButton("access", "Access", <Accessibility className="h-3.5 w-3.5" aria-hidden="true" />)}
        {tabButton("sections", "Floors", <Layers className="h-3.5 w-3.5" aria-hidden="true" />)}
        {tabButton("templates", "Import", <ImagePlus className="h-3.5 w-3.5" aria-hidden="true" />)}
      </div>

      {/* Library Body */}
      <div className="flex-1 space-y-2 overflow-y-auto p-3">
        {tab === "tables" && (
          <>
            <p className="text-[11px] text-tp-muted">
              Click to place an operational table on <span className="font-semibold text-tp-ink">{activeFloor}</span>.
            </p>
            <div className="grid grid-cols-1 gap-1.5">
              {TABLE_PRESETS.map((p) => (
                <button
                  key={p.key}
                  type="button"
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.setData("application/tp-table", JSON.stringify(p));
                  }}
                  onClick={() => onAddTable(p)}
                  data-testid={`add-table-${p.key}`}
                  className="flex min-h-[42px] items-center justify-between rounded-lg border border-tp-border bg-[#0f141b] px-2.5 py-2 text-left transition-colors hover:border-brand-400 hover:bg-[#a3ff52]/10"
                >
                  <div>
                    <div className="text-xs font-semibold text-tp-ink">{p.label}</div>
                    <div className="text-[10px] text-tp-muted">{p.note}</div>
                  </div>
                  <span className="rounded bg-tp-surface2 px-1.5 py-0.5 text-[10px] font-semibold text-tp-ink">
                    {p.seats}p
                  </span>
                </button>
              ))}
            </div>
          </>
        )}

        {(tab === "structure" || tab === "restaurant" || tab === "access") && (
          <>
            <p className="rounded-md bg-tp-surface2 px-2.5 py-1.5 text-[10px] text-tp-muted">
              Non-bookable layout markers never create bookable inventory.
            </p>
            <div className="grid grid-cols-1 gap-1.5">
              {(tab === "structure"
                ? STRUCTURAL_PRESETS
                : tab === "restaurant"
                  ? RESTAURANT_PRESETS
                  : ACCESSIBILITY_PRESETS
              ).map((preset) => (
                <button
                  key={preset.kind}
                  type="button"
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.setData("application/tp-element", JSON.stringify(preset));
                  }}
                  onClick={() => onAddElement(preset)}
                  className="flex min-h-[38px] items-center justify-between rounded-lg border border-tp-border bg-[#0f141b] px-2.5 py-1.5 text-left text-xs font-medium text-tp-ink hover:border-brand-400 hover:bg-[#a3ff52]/10"
                >
                  <span>{preset.label}</span>
                  <Plus className="h-3.5 w-3.5 text-tp-muted" aria-hidden="true" />
                </button>
              ))}
            </div>
          </>
        )}

        {tab === "sections" && (
          <div className="space-y-4">
            {/* Floors */}
            <div className="space-y-2">
              <div className="text-xs font-semibold text-tp-ink">Floors</div>
              <div className="flex flex-wrap gap-1.5">
                {doc.layout_metadata.floors.map((fl) => (
                  <button
                    key={fl}
                    type="button"
                    onClick={() => onActiveFloorChange(fl)}
                    className={`rounded-md border px-2 py-1 text-[11px] font-medium ${
                      activeFloor === fl
                        ? "border-[#a3ff52]/60 bg-[#a3ff52]/10 text-[#a3ff52]"
                        : "border-tp-border bg-[#0f141b] text-tp-muted hover:text-white"
                    }`}
                  >
                    {fl}
                  </button>
                ))}
              </div>
              <div className="flex gap-1">
                <input
                  value={newFloorName}
                  onChange={(e) => setNewFloorName(e.target.value)}
                  list="tp-floor-suggestions"
                  placeholder="Add floor…"
                  aria-label="New floor name"
                  className="min-w-0 flex-1 rounded-md border border-tp-border px-2 py-1 text-xs"
                />
                <datalist id="tp-floor-suggestions">
                  {DEFAULT_FLOORS.map((f) => (
                    <option key={f} value={f} />
                  ))}
                </datalist>
                <button
                  type="button"
                  onClick={() => {
                    const trimmed = newFloorName.trim();
                    if (!trimmed) return;
                    onAddFloor(trimmed);
                    setNewFloorName("");
                  }}
                  className="rounded-md bg-tp-ink px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800"
                >
                  Add
                </button>
              </div>
            </div>

            {/* Sections */}
            <div className="space-y-2 border-t border-tp-border pt-3">
              <div className="text-xs font-semibold text-tp-ink">Sections</div>
              <div className="space-y-2">
                {doc.sections.map((s) => {
                  const secTables = doc.tables.filter((t) => t.section_code === s.code && t.active);
                  const totalSeats = secTables.reduce((sum, t) => sum + t.seats, 0);
                  const accSeats = secTables
                    .filter((t) => t.verified_features.includes("step_free"))
                    .reduce((sum, t) => sum + t.seats, 0);
                  const comboCount = doc.combinations.filter((c) =>
                    c.member_labels.some((lbl) =>
                      secTables.some((t) => t.label.toUpperCase() === lbl.toUpperCase())
                    )
                  ).length;

                  return (
                    <div
                      key={s.code}
                      className="space-y-1.5 rounded-lg border border-tp-border bg-tp-bg p-2"
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <input
                          type="color"
                          aria-label={`${s.name} color`}
                          value={s.color}
                          onChange={(e) => onUpdateSection(s.code, { color: e.target.value })}
                          className="h-5 w-5 cursor-pointer rounded border-0 bg-transparent p-0"
                        />
                        <input
                          aria-label={`Section ${s.code} name`}
                          value={s.name}
                          onChange={(e) => onUpdateSection(s.code, { name: e.target.value })}
                          className="min-w-0 flex-1 rounded border border-tp-border bg-[#0f141b] px-1.5 py-0.5 text-xs font-semibold"
                        />
                        {doc.sections.length > 1 && (
                          <button
                            type="button"
                            aria-label={`Delete section ${s.name}`}
                            onClick={() => onDeleteSection(s.code)}
                            className="rounded p-1 text-tp-muted hover:bg-rose-500/20 hover:text-rose-200"
                          >
                            <Trash2 className="h-3 w-3" aria-hidden="true" />
                          </button>
                        )}
                      </div>
                      <div className="grid grid-cols-2 gap-1 text-[10px] text-tp-muted">
                        <select
                          aria-label={`${s.name} floor`}
                          value={s.floor_name}
                          onChange={(e) => onUpdateSection(s.code, { floor_name: e.target.value })}
                          className="rounded border border-tp-border bg-[#0f141b] px-1 py-0.5"
                        >
                          {doc.layout_metadata.floors.map((fl) => (
                            <option key={fl} value={fl}>{fl}</option>
                          ))}
                        </select>
                        <label className="flex items-center justify-end gap-1">
                          Min staff
                          <input
                            type="number"
                            min={0}
                            max={20}
                            value={s.min_coverage}
                            onChange={(e) =>
                              onUpdateSection(s.code, { min_coverage: Number(e.target.value) || 0 })
                            }
                            className="w-10 rounded border border-tp-border bg-[#0f141b] px-1 py-0.5 text-center"
                          />
                        </label>
                      </div>
                      <div className="flex items-center justify-between text-[10px] text-tp-muted">
                        <span>
                          {secTables.length}t · {totalSeats}p · {accSeats} acc · {comboCount} cmb
                        </span>
                        <label className="flex items-center gap-1">
                          <input
                            type="checkbox"
                            checked={Boolean(s.unavailable)}
                            onChange={(e) =>
                              onUpdateSection(s.code, { unavailable: e.target.checked })
                            }
                          />
                          Paused
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="flex gap-1">
                <input
                  value={newSecName}
                  onChange={(e) => setNewSecName(e.target.value)}
                  placeholder="New section name…"
                  aria-label="New section name"
                  className="min-w-0 flex-1 rounded-md border border-tp-border px-2 py-1 text-xs"
                />
                <button
                  type="button"
                  onClick={() => {
                    const name = newSecName.trim();
                    if (!name) return;
                    const codeBase = name.replace(/[^a-zA-Z0-9]/g, "").slice(0, 8).toUpperCase() || "SEC";
                    const existing = new Set(doc.sections.map((s) => s.code));
                    let code = codeBase;
                    let i = 2;
                    while (existing.has(code)) {
                      code = `${codeBase}${i}`;
                      i++;
                    }
                    onAddSection({
                      code,
                      name,
                      min_coverage: 1,
                      floor_name: activeFloor,
                      color: SECTION_COLORS[doc.sections.length % SECTION_COLORS.length],
                      unavailable: false,
                    });
                    setNewSecName("");
                  }}
                  className="rounded-md bg-[#a3ff52] px-2.5 py-1 text-xs font-medium text-[#090c10] font-semibold hover:bg-[#b6ff75]"
                >
                  Add
                </button>
              </div>
            </div>
          </div>
        )}

        {tab === "templates" && (
          <div className="space-y-4">
            {/* Reference Tracing Image */}
            <div className="space-y-2 rounded-lg border border-tp-border bg-tp-bg p-2.5">
              <div className="text-xs font-semibold text-tp-ink">Reference Plan Image</div>
              <p className="text-[10px] text-tp-muted">
                Upload a PNG or JPEG (&le; 2 MB) to trace manually underneath the layout.
              </p>
              <input
                type="file"
                accept="image/png,image/jpeg"
                aria-label="Upload floor plan reference image"
                onChange={handleFileChange}
                className="w-full text-[11px] file:mr-2 file:rounded file:border-0 file:bg-tp-ink file:px-2 file:py-1 file:text-[10px] file:font-medium file:text-white"
              />
              {uploadError && <p className="text-[10px] font-medium text-rose-300">{uploadError}</p>}
              {bg && (
                <div className="space-y-1.5 pt-1 text-[10px]">
                  <label className="flex items-center justify-between">
                    <span>Opacity ({Math.round(bg.opacity * 100)}%)</span>
                    <input
                      type="range"
                      min={0.05}
                      max={1}
                      step={0.05}
                      value={bg.opacity}
                      onChange={(e) =>
                        onBackgroundChange({ ...bg, opacity: Number(e.target.value) })
                      }
                      className="w-28 accent-brand-700"
                    />
                  </label>
                  <label className="flex items-center justify-between">
                    <span>Scale ({bg.scale.toFixed(1)}×)</span>
                    <input
                      type="range"
                      min={0.4}
                      max={2.5}
                      step={0.1}
                      value={bg.scale}
                      onChange={(e) => onBackgroundChange({ ...bg, scale: Number(e.target.value) })}
                      className="w-28 accent-brand-700"
                    />
                  </label>
                  <div className="grid grid-cols-2 gap-1">
                    <label className="flex items-center gap-1">
                      X
                      <input
                        type="number"
                        value={bg.x}
                        onChange={(e) => onBackgroundChange({ ...bg, x: Number(e.target.value) })}
                        className="w-full rounded border border-tp-border bg-[#0f141b] px-1 py-0.5"
                      />
                    </label>
                    <label className="flex items-center gap-1">
                      Y
                      <input
                        type="number"
                        value={bg.y}
                        onChange={(e) => onBackgroundChange({ ...bg, y: Number(e.target.value) })}
                        className="w-full rounded border border-tp-border bg-[#0f141b] px-1 py-0.5"
                      />
                    </label>
                  </div>
                  <div className="flex items-center justify-between pt-1">
                    <label className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={bg.locked}
                        onChange={(e) =>
                          onBackgroundChange({ ...bg, locked: e.target.checked })
                        }
                      />
                      Lock background
                    </label>
                    <button
                      type="button"
                      onClick={() => onBackgroundChange(null)}
                      className="font-medium text-rose-300 hover:underline"
                    >
                      Remove
                    </button>
                  </div>
                </div>
              )}
              {!AI_FLOOR_RECOGNITION_ENABLED && (
                <div className="mt-1 flex items-start gap-1.5 rounded border border-dashed border-tp-border bg-[#0f141b] p-2 text-[10px] text-tp-muted">
                  <Sparkles className="mt-0.5 h-3 w-3 shrink-0 text-tp-muted" aria-hidden="true" />
                  <span>
                    Optional AI tracing assist is disabled. Manual editing works offline without AI services, and any future assisted layout requires manager review.
                  </span>
                </div>
              )}
            </div>

            {/* Starter Templates */}
            <div className="space-y-1.5">
              <div className="text-xs font-semibold text-tp-ink">Starter Templates (Draft Only)</div>
              {STARTER_TEMPLATES.map((tpl) => (
                <button
                  key={tpl.id}
                  type="button"
                  onClick={() => onApplyTemplate(tpl)}
                  data-testid={`template-${tpl.id}`}
                  className="flex w-full items-center justify-between rounded-lg border border-tp-border bg-[#0f141b] px-2.5 py-2 text-left hover:border-brand-400 hover:bg-[#a3ff52]/10"
                >
                  <div>
                    <div className="text-xs font-semibold text-tp-ink">{tpl.name}</div>
                    <div className="text-[10px] text-tp-muted">{tpl.subtitle}</div>
                  </div>
                  <span className="rounded bg-tp-surface2 px-1.5 py-0.5 text-[10px] font-semibold">
                    {tpl.tableCount}
                  </span>
                </button>
              ))}
              <button
                type="button"
                data-testid="btn-fill-100-tables"
                onClick={onBulk100Tables}
                className="w-full rounded-lg border border-dashed border-brand-400 bg-[#a3ff52]/10 px-2.5 py-2 text-xs font-semibold text-[#a3ff52] hover:bg-[#a3ff52]/15"
              >
                Expand draft to 100 tables (stress test)
              </button>
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
