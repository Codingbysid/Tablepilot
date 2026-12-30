"use client";

import React, { useState } from "react";
import { Copy, Link2, Lock, Trash2, Unlock } from "lucide-react";
import {
  OPTIONAL_ATTRIBUTE_OPTIONS,
  VERIFIED_FEATURE_OPTIONS,
  type BuilderCombo,
  type BuilderDocument,
  type BuilderElement,
  type BuilderTable,
  type TableShape,
} from "@/components/floor-builder/builderTypes";
import type { SelectionItem } from "@/components/floor-builder/BuilderCanvas";
import { ActionButton } from "@/components/ui/ActionButton";

export function PropertiesPanel({
  doc,
  selected,
  onUpdateTable,
  onUpdateElement,
  onDuplicateSelected,
  onDeleteSelected,
  onCreateCombo,
  onDeleteCombo,
  onToggleComboApproved,
  onBulkUpdateTables,
}: {
  doc: BuilderDocument;
  selected: SelectionItem[];
  onUpdateTable: (clientId: string, patch: Partial<BuilderTable>) => void;
  onUpdateElement: (id: string, patch: Partial<BuilderElement>) => void;
  onDuplicateSelected: () => void;
  onDeleteSelected: () => void;
  onCreateCombo: (label: string, effectiveSeats: number, memberLabels: string[], approved: boolean) => void;
  onDeleteCombo: (clientId: string) => void;
  onToggleComboApproved: (clientId: string) => void;
  onBulkUpdateTables: (ids: string[], patch: Partial<BuilderTable>) => void;
}) {
  const [comboLabel, setComboLabel] = useState("");
  const [comboSeats, setComboSeats] = useState(6);

  const selectedTables = selected
    .filter((s) => s.type === "table")
    .map((s) => doc.tables.find((t) => t.client_id === s.id))
    .filter(Boolean) as BuilderTable[];

  const selectedElements = selected
    .filter((s) => s.type === "element")
    .map((s) => doc.layout_metadata.elements.find((el) => el.id === s.id))
    .filter(Boolean) as BuilderElement[];

  const singleTable = selected.length === 1 && selectedTables.length === 1 ? selectedTables[0] : null;
  const singleElement = selected.length === 1 && selectedElements.length === 1 ? selectedElements[0] : null;

  const toggleArr = (arr: string[], key: string): string[] =>
    arr.includes(key) ? arr.filter((x) => x !== key) : [...arr, key];

  const handleComboCreate = () => {
    if (selectedTables.length < 2) return;
    const labels = selectedTables.map((t) => t.label);
    const defaultLabel = comboLabel.trim() || labels.join("+");
    onCreateCombo(defaultLabel, Math.max(2, comboSeats), labels, true);
    setComboLabel("");
  };

  return (
    <aside
      aria-label="Object properties inspector"
      className="flex h-full w-full flex-col border-l border-tp-border bg-[#0f141b] xl:w-[296px] xl:shrink-0"
    >
      <div className="border-b border-tp-border px-3.5 py-2.5">
        <h2 className="text-xs font-bold uppercase tracking-wide text-tp-muted">Properties</h2>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-3.5 text-xs">
        {selected.length === 0 && (
          <div className="space-y-4">
            <p className="rounded-lg bg-tp-bg p-3 text-tp-muted">
              Select a table or structural object to edit position, size, capacity, features, and rules. Shift-click multiple tables to create an approved combination.
            </p>
            <div className="space-y-2">
              <div className="text-xs font-semibold text-tp-ink">
                Approved Combinations ({doc.combinations.length})
              </div>
              {doc.combinations.length === 0 ? (
                <p className="text-[11px] text-tp-muted">No combinations defined yet.</p>
              ) : (
                <div className="space-y-1.5">
                  {doc.combinations.map((c: BuilderCombo) => (
                    <div
                      key={c.client_id}
                      data-testid={`combo-item-${c.label}`}
                      className="rounded-lg border border-tp-border bg-tp-bg p-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-tp-ink">{c.label}</span>
                        <div className="flex items-center gap-1">
                          <span className="rounded bg-violet-500/12 px-1.5 py-0.5 text-[10px] font-semibold text-violet-300">
                            {c.effective_seats}p
                          </span>
                          <button
                            type="button"
                            aria-label={`Delete combination ${c.label}`}
                            onClick={() => onDeleteCombo(c.client_id)}
                            className="rounded p-1 text-tp-muted hover:bg-rose-500/20 hover:text-rose-200"
                          >
                            <Trash2 className="h-3 w-3" aria-hidden="true" />
                          </button>
                        </div>
                      </div>
                      <div className="mt-0.5 flex items-center justify-between text-[10px] text-tp-muted">
                        <span>{c.member_labels.join(" + ")}</span>
                        <label className="flex items-center gap-1">
                          <input
                            type="checkbox"
                            checked={c.approved}
                            onChange={() => onToggleComboApproved(c.client_id)}
                          />
                          Approved
                        </label>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {singleTable && (
          <div className="space-y-3" data-testid="table-properties-form">
            <div className="flex items-center justify-between">
              <span className="rounded bg-[#a3ff52]/10 px-2 py-0.5 text-[10px] font-semibold text-[#a3ff52]">
                Operational Table
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label={singleTable.locked ? "Unlock table" : "Lock table"}
                  onClick={() => onUpdateTable(singleTable.client_id, { locked: !singleTable.locked })}
                  className="rounded border border-tp-border p-1 text-tp-muted hover:text-white"
                >
                  {singleTable.locked ? <Lock className="h-3.5 w-3.5" aria-hidden="true" /> : <Unlock className="h-3.5 w-3.5" aria-hidden="true" />}
                </button>
                <button
                  type="button"
                  aria-label="Duplicate table"
                  onClick={onDuplicateSelected}
                  className="rounded border border-tp-border p-1 text-tp-muted hover:text-white"
                >
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  aria-label="Delete table"
                  onClick={onDeleteSelected}
                  className="rounded border border-tp-border p-1 text-rose-300 hover:bg-rose-500/20"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>

            <div className="text-[10px] text-tp-muted">
              Stable ID:{" "}
              <span className="font-mono text-tp-ink">
                {singleTable.physical_table_id ? singleTable.physical_table_id.slice(0, 8) : "new"}
              </span>
            </div>

            <label className="block space-y-1">
              <span className="font-semibold text-tp-ink">Display label</span>
              <input
                aria-label="Table display label"
                value={singleTable.label}
                onChange={(e) => onUpdateTable(singleTable.client_id, { label: e.target.value.toUpperCase() })}
                className="w-full rounded-md border border-tp-border px-2.5 py-1.5"
              />
            </label>

            <div className="grid grid-cols-2 gap-2">
              <label className="block space-y-1">
                <span className="font-semibold text-tp-ink">Seats</span>
                <input
                  aria-label="Table seats"
                  type="number"
                  min={1}
                  max={40}
                  value={singleTable.seats}
                  onChange={(e) => {
                    const nextSeats = Math.max(1, Number(e.target.value) || 1);
                    onUpdateTable(singleTable.client_id, {
                      seats: nextSeats,
                      min_party_size: Math.min(singleTable.min_party_size, nextSeats),
                    });
                  }}
                  className="w-full rounded-md border border-tp-border px-2 py-1.5"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold text-tp-ink">Min party</span>
                <input
                  aria-label="Table minimum party size"
                  type="number"
                  min={1}
                  max={singleTable.seats}
                  value={singleTable.min_party_size}
                  onChange={(e) =>
                    onUpdateTable(singleTable.client_id, {
                      min_party_size: Math.max(1, Number(e.target.value) || 1),
                    })
                  }
                  className="w-full rounded-md border border-tp-border px-2 py-1.5"
                />
              </label>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <label className="block space-y-1">
                <span className="font-semibold text-tp-ink">Shape</span>
                <select
                  aria-label="Table shape"
                  value={singleTable.shape}
                  onChange={(e) => onUpdateTable(singleTable.client_id, { shape: e.target.value as TableShape })}
                  className="w-full rounded-md border border-tp-border bg-[#0f141b] px-2 py-1.5"
                >
                  <option value="rect">Rectangle</option>
                  <option value="square">Square</option>
                  <option value="circle">Circle</option>
                  <option value="booth">Booth</option>
                  <option value="communal">Communal</option>
                  <option value="bar">Bar</option>
                </select>
              </label>
              <label className="block space-y-1">
                <span className="font-semibold text-tp-ink">Floor</span>
                <select
                  aria-label="Table floor"
                  value={singleTable.floor_name}
                  onChange={(e) => onUpdateTable(singleTable.client_id, { floor_name: e.target.value })}
                  className="w-full rounded-md border border-tp-border bg-[#0f141b] px-2 py-1.5"
                >
                  {doc.layout_metadata.floors.map((fl) => (
                    <option key={fl} value={fl}>{fl}</option>
                  ))}
                </select>
              </label>
            </div>

            <label className="block space-y-1">
              <span className="font-semibold text-tp-ink">Section</span>
              <select
                aria-label="Table section"
                value={singleTable.section_code}
                onChange={(e) => onUpdateTable(singleTable.client_id, { section_code: e.target.value })}
                className="w-full rounded-md border border-tp-border bg-[#0f141b] px-2 py-1.5"
              >
                {doc.sections.map((s) => (
                  <option key={s.code} value={s.code}>{s.name} ({s.code})</option>
                ))}
              </select>
            </label>

            {/* Accessible numeric geometry */}
            <div className="space-y-1.5 rounded-lg border border-tp-border bg-tp-bg p-2.5">
              <div className="text-[10px] font-semibold uppercase text-tp-muted">Position & Size</div>
              <div className="grid grid-cols-2 gap-1.5">
                <label className="flex items-center justify-between gap-1">
                  X
                  <input
                    aria-label="Table X position"
                    type="number"
                    min={0}
                    max={5000}
                    value={singleTable.x}
                    onChange={(e) => onUpdateTable(singleTable.client_id, { x: Math.max(0, Number(e.target.value) || 0) })}
                    className="w-16 rounded border border-tp-border bg-[#0f141b] px-1.5 py-1"
                  />
                </label>
                <label className="flex items-center justify-between gap-1">
                  Y
                  <input
                    aria-label="Table Y position"
                    type="number"
                    min={0}
                    max={5000}
                    value={singleTable.y}
                    onChange={(e) => onUpdateTable(singleTable.client_id, { y: Math.max(0, Number(e.target.value) || 0) })}
                    className="w-16 rounded border border-tp-border bg-[#0f141b] px-1.5 py-1"
                  />
                </label>
                <label className="flex items-center justify-between gap-1">
                  W
                  <input
                    aria-label="Table width"
                    type="number"
                    min={32}
                    max={600}
                    value={singleTable.width}
                    onChange={(e) => onUpdateTable(singleTable.client_id, { width: Math.max(32, Number(e.target.value) || 32) })}
                    className="w-16 rounded border border-tp-border bg-[#0f141b] px-1.5 py-1"
                  />
                </label>
                <label className="flex items-center justify-between gap-1">
                  H
                  <input
                    aria-label="Table height"
                    type="number"
                    min={24}
                    max={400}
                    value={singleTable.height}
                    onChange={(e) => onUpdateTable(singleTable.client_id, { height: Math.max(24, Number(e.target.value) || 24) })}
                    className="w-16 rounded border border-tp-border bg-[#0f141b] px-1.5 py-1"
                  />
                </label>
              </div>
              <label className="flex items-center justify-between gap-1 pt-0.5">
                Rotation (°)
                <input
                  aria-label="Table rotation degrees"
                  type="number"
                  min={0}
                  max={359}
                  value={singleTable.rotation}
                  onChange={(e) =>
                    onUpdateTable(singleTable.client_id, {
                      rotation: ((Number(e.target.value) || 0) % 360 + 360) % 360,
                    })
                  }
                  className="w-20 rounded border border-tp-border bg-[#0f141b] px-1.5 py-1"
                />
              </label>
            </div>

            <label className="flex items-center gap-2 font-medium text-tp-ink">
              <input
                type="checkbox"
                checked={singleTable.active}
                onChange={(e) => onUpdateTable(singleTable.client_id, { active: e.target.checked })}
                className="h-4 w-4 accent-brand-700"
              />
              Active in live service
            </label>

            {/* Verified mandatory features */}
            <div className="space-y-1.5 border-t border-tp-border pt-2.5">
              <div className="text-[11px] font-semibold text-tp-ink">Verified Physical Features</div>
              <p className="text-[10px] text-tp-muted">
                Only check after physical inspection. Drawings alone do not verify compliance.
              </p>
              {VERIFIED_FEATURE_OPTIONS.map((opt) => (
                <label key={opt.key} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={singleTable.verified_features.includes(opt.key)}
                    onChange={() =>
                      onUpdateTable(singleTable.client_id, {
                        verified_features: toggleArr(singleTable.verified_features, opt.key),
                      })
                    }
                    className="h-3.5 w-3.5 accent-emerald-700"
                  />
                  {opt.label}
                </label>
              ))}
            </div>

            {/* Optional preferences */}
            <div className="space-y-1.5 border-t border-tp-border pt-2.5">
              <div className="text-[11px] font-semibold text-tp-ink">Optional Preferences</div>
              <div className="grid grid-cols-2 gap-1">
                {OPTIONAL_ATTRIBUTE_OPTIONS.map((opt) => (
                  <label key={opt.key} className="flex items-center gap-1.5 text-[11px]">
                    <input
                      type="checkbox"
                      checked={singleTable.optional_attributes.includes(opt.key)}
                      onChange={() =>
                        onUpdateTable(singleTable.client_id, {
                          optional_attributes: toggleArr(singleTable.optional_attributes, opt.key),
                        })
                      }
                      className="accent-brand-700"
                    />
                    {opt.label}
                  </label>
                ))}
              </div>
            </div>

            <label className="block space-y-1 border-t border-tp-border pt-2.5">
              <span className="font-semibold text-tp-ink">Operational notes</span>
              <textarea
                rows={2}
                value={singleTable.notes || ""}
                onChange={(e) => onUpdateTable(singleTable.client_id, { notes: e.target.value })}
                className="w-full rounded-md border border-tp-border px-2 py-1.5"
              />
            </label>
          </div>
        )}

        {singleElement && (
          <div className="space-y-3" data-testid="element-properties-form">
            <div className="flex items-center justify-between">
              <span className="rounded bg-[#1a2330] px-2 py-0.5 text-[10px] font-semibold text-slate-300">
                Non-bookable Element
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label={singleElement.locked ? "Unlock element" : "Lock element"}
                  onClick={() => onUpdateElement(singleElement.id, { locked: !singleElement.locked })}
                  className="rounded border border-tp-border p-1 text-tp-muted hover:text-white"
                >
                  {singleElement.locked ? <Lock className="h-3.5 w-3.5" aria-hidden="true" /> : <Unlock className="h-3.5 w-3.5" aria-hidden="true" />}
                </button>
                <button
                  type="button"
                  aria-label="Duplicate element"
                  onClick={onDuplicateSelected}
                  className="rounded border border-tp-border p-1 text-tp-muted hover:text-white"
                >
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  aria-label="Delete element"
                  onClick={onDeleteSelected}
                  className="rounded border border-tp-border p-1 text-rose-300 hover:bg-rose-500/20"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>

            <label className="block space-y-1">
              <span className="font-semibold text-tp-ink">Label</span>
              <input
                value={singleElement.label}
                onChange={(e) => onUpdateElement(singleElement.id, { label: e.target.value })}
                className="w-full rounded-md border border-tp-border px-2.5 py-1.5"
              />
            </label>
            <div className="grid grid-cols-2 gap-1.5">
              <label className="flex items-center justify-between gap-1">
                X
                <input
                  type="number"
                  value={singleElement.x}
                  onChange={(e) => onUpdateElement(singleElement.id, { x: Math.max(0, Number(e.target.value) || 0) })}
                  className="w-16 rounded border border-tp-border px-1.5 py-1"
                />
              </label>
              <label className="flex items-center justify-between gap-1">
                Y
                <input
                  type="number"
                  value={singleElement.y}
                  onChange={(e) => onUpdateElement(singleElement.id, { y: Math.max(0, Number(e.target.value) || 0) })}
                  className="w-16 rounded border border-tp-border px-1.5 py-1"
                />
              </label>
              <label className="flex items-center justify-between gap-1">
                W
                <input
                  type="number"
                  min={16}
                  value={singleElement.width}
                  onChange={(e) => onUpdateElement(singleElement.id, { width: Math.max(16, Number(e.target.value) || 16) })}
                  className="w-16 rounded border border-tp-border px-1.5 py-1"
                />
              </label>
              <label className="flex items-center justify-between gap-1">
                H
                <input
                  type="number"
                  min={10}
                  value={singleElement.height}
                  onChange={(e) => onUpdateElement(singleElement.id, { height: Math.max(10, Number(e.target.value) || 10) })}
                  className="w-16 rounded border border-tp-border px-1.5 py-1"
                />
              </label>
              <label className="flex items-center justify-between gap-1">
                Rot (°)
                <input
                  type="number"
                  value={singleElement.rotation}
                  onChange={(e) =>
                    onUpdateElement(singleElement.id, {
                      rotation: ((Number(e.target.value) || 0) % 360 + 360) % 360,
                    })
                  }
                  className="w-16 rounded border border-tp-border px-1.5 py-1"
                />
              </label>
              <label className="flex items-center justify-between gap-1">
                Layer
                <input
                  type="number"
                  value={singleElement.layer_order}
                  onChange={(e) => onUpdateElement(singleElement.id, { layer_order: Number(e.target.value) || 0 })}
                  className="w-16 rounded border border-tp-border px-1.5 py-1"
                />
              </label>
            </div>
          </div>
        )}

        {selected.length >= 2 && (
          <div className="space-y-3" data-testid="multi-select-panel">
            <div className="font-semibold text-tp-ink">{selected.length} objects selected</div>
            {selectedTables.length >= 2 && (
              <>
                <label className="block space-y-1">
                  <span className="font-medium text-tp-muted">Move tables to section</span>
                  <select
                    defaultValue=""
                    onChange={(e) => {
                      if (!e.target.value) return;
                      onBulkUpdateTables(
                        selectedTables.map((t) => t.client_id),
                        { section_code: e.target.value }
                      );
                    }}
                    className="w-full rounded-md border border-tp-border bg-[#0f141b] px-2 py-1.5"
                  >
                    <option value="">Choose section…</option>
                    {doc.sections.map((s) => (
                      <option key={s.code} value={s.code}>{s.name}</option>
                    ))}
                  </select>
                </label>

                <div className="space-y-2 rounded-lg border border-violet-400/35 bg-violet-500/12 p-3">
                  <div className="flex items-center gap-1.5 font-semibold text-violet-200">
                    <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Create Approved Combination
                  </div>
                  <div className="text-[10px] text-violet-300">
                    Members: {selectedTables.map((t) => t.label).join(" + ")}
                  </div>
                  <input
                    aria-label="Combination label"
                    value={comboLabel}
                    onChange={(e) => setComboLabel(e.target.value.toUpperCase())}
                    placeholder={selectedTables.map((t) => t.label).join("+")}
                    className="w-full rounded-md border border-tp-border bg-[#0f141b] px-2 py-1.5"
                  />
                  <label className="flex items-center justify-between gap-2">
                    <span>Effective seats</span>
                    <input
                      aria-label="Combination effective seats"
                      type="number"
                      min={2}
                      max={40}
                      value={comboSeats}
                      onChange={(e) => setComboSeats(Math.max(2, Number(e.target.value) || 2))}
                      className="w-16 rounded-md border border-tp-border bg-[#0f141b] px-2 py-1"
                    />
                  </label>
                  <p className="text-[10px] text-tp-muted">
                    Set real usable capacity (often lower than the arithmetic sum).
                  </p>
                  <ActionButton
                    size="sm"
                    variant="primary"
                    className="w-full"
                    onClick={handleComboCreate}
                    data-testid="create-combo-btn"
                  >
                    Create Combination
                  </ActionButton>
                </div>
              </>
            )}

            <div className="flex gap-2">
              <ActionButton size="sm" variant="secondary" className="flex-1" onClick={onDuplicateSelected}>
                Duplicate
              </ActionButton>
              <ActionButton size="sm" variant="danger" className="flex-1" onClick={onDeleteSelected}>
                Delete
              </ActionButton>
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
