"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  Grid3x3,
  History,
  List,
  Magnet,
  Map as MapIcon,
  Maximize2,
  Minus,
  Plus,
  Redo2,
  Save,
  Undo2,
} from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import type { FloorSnapshot } from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { ActionButton } from "@/components/ui/ActionButton";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import {
  generate100TablesAppend,
  normalizeDraftResponse,
  uid,
  validateBuilderDocument,
  type BackgroundTraceConfig,
  type BuilderDocument,
  type BuilderElement,
  type BuilderSection,
  type BuilderTable,
  type ElementPreset,
  type FloorDraftResponse,
  type FloorVersionItem,
  type PublishPreviewData,
  type TablePreset,
  type TemplateDef,
  type ValidationIssue,
} from "@/components/floor-builder/builderTypes";
import { ToolboxPanel } from "@/components/floor-builder/ToolboxPanel";
import { BuilderCanvas, type SelectionItem } from "@/components/floor-builder/BuilderCanvas";
import { PropertiesPanel } from "@/components/floor-builder/PropertiesPanel";
import {
  PublishPreviewDialog,
  VersionHistoryDialog,
} from "@/components/floor-builder/PublishPreviewDialog";

function cloneDoc(doc: BuilderDocument): BuilderDocument {
  return JSON.parse(JSON.stringify(doc)) as BuilderDocument;
}

export default function FloorEditorPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [doc, setDoc] = useState<BuilderDocument | null>(null);
  const [history, setHistory] = useState<{ past: BuilderDocument[]; future: BuilderDocument[] }>({
    past: [],
    future: [],
  });
  const [draftId, setDraftId] = useState<string | null>(null);
  const [activeFloor, setActiveFloor] = useState<string>("Ground Floor");
  const [toolMode, setToolMode] = useState<"select" | "pan">("select");
  const [selected, setSelected] = useState<SelectionItem[]>([]);
  const [clipboard, setClipboard] = useState<{ tables: BuilderTable[]; elements: BuilderElement[] } | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [showGrid, setShowGrid] = useState(true);
  const [snapToGrid, setSnapToGrid] = useState(true);
  const [mobilePanel, setMobilePanel] = useState<"canvas" | "list" | "toolbox" | "inspector">("canvas");

  const [dirty, setDirty] = useState(false);
  const [autosaveStatus, setAutosaveStatus] = useState<string>("Saved");
  const [busy, setBusy] = useState(false);
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [authRequired, setAuthRequired] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [issuesOpen, setIssuesOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewData, setPreviewData] = useState<PublishPreviewData | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versions, setVersions] = useState<FloorVersionItem[]>([]);

  const autosaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const saveChainRef = useRef<Promise<boolean>>(Promise.resolve(true));
  const draftIdRef = useRef<string | null>(null);
  const draftRevisionRef = useRef<number>(0);
  const perfSamplesRef = useRef<number[]>([]);

  // Expose perf sample reader for E2E 100-table benchmark
  useEffect(() => {
    (window as unknown as Record<string, unknown>).__tpBuilderPerf = () => {
      const arr = perfSamplesRef.current;
      if (arr.length === 0) return { count: 0, avgMs: 0, maxMs: 0 };
      const sum = arr.reduce((a, b) => a + b, 0);
      return {
        count: arr.length,
        avgMs: Number((sum / arr.length).toFixed(2)),
        maxMs: Number(Math.max(...arr).toFixed(2)),
      };
    };
  }, []);

  const loadAll = useCallback(async () => {
    try {
      const snapRes = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor`);
      setSnapshot(snapRes.data);
      const draftRes = await apiFetch<FloorDraftResponse>(`/outlets/${outletId}/floor-draft`);
      const normalized = normalizeDraftResponse(draftRes.data);
      setDoc(normalized);
      draftIdRef.current = draftRes.data.floor_version_id;
      draftRevisionRef.current = draftRes.data.draft_revision || 0;
      setDraftId(draftRes.data.floor_version_id);
      setActiveFloor(normalized.layout_metadata.floors[0] || "Ground Floor");
      setHistory({ past: [], future: [] });
      setDirty(false);
      setAutosaveStatus(draftRes.data.has_saved_draft ? `Draft rev ${draftRes.data.draft_revision}` : "Synced with live floor");
      setAuthRequired(false);
      setSyncState("live");
      setErrorMsg(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSyncState("stale");
        setAuthRequired(true);
        setSnapshot(null);
        return;
      }
      if (err instanceof ApiError && err.status === 403) {
        setErrorMsg(err.message);
        return;
      }
      setSyncState("stale");
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load floor builder.");
    }
  }, [outletId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const protectedTableIds = useMemo(() => {
    const s = new Set<string>();
    if (!snapshot) return s;
    for (const t of snapshot.tables) {
      if (t.next_commitment) s.add(t.id);
    }
    return s;
  }, [snapshot]);

  const occupiedTableIds = useMemo(() => {
    const s = new Set<string>();
    if (!snapshot) return s;
    for (const t of snapshot.tables) {
      if (t.physical_state === "OCCUPIED" || t.physical_state === "CLEANING") s.add(t.id);
    }
    return s;
  }, [snapshot]);

  const issues = useMemo<ValidationIssue[]>(() => {
    if (!doc) return [];
    return validateBuilderDocument(doc, protectedTableIds, occupiedTableIds);
  }, [doc, protectedTableIds, occupiedTableIds]);

  const blockingCount = issues.filter((i) => i.severity === "error").length;

  const commitDoc = useCallback((updater: (prev: BuilderDocument) => BuilderDocument) => {
    setDoc((prev) => {
      if (!prev) return prev;
      const next = updater(cloneDoc(prev));
      setHistory((h) => ({
        past: [...h.past.slice(-29), cloneDoc(prev)],
        future: [],
      }));
      setDirty(true);
      setAutosaveStatus("Unsaved changes");
      return next;
    });
  }, []);

  const saveDraft = useCallback(
    async (silent = false): Promise<boolean> => {
      if (!doc) return false;
      if (autosaveTimerRef.current) {
        clearTimeout(autosaveTimerRef.current);
        autosaveTimerRef.current = null;
      }
      const run = async (): Promise<boolean> => {
        if (!silent) setBusy(true);
        setAutosaveStatus("Saving…");
        setErrorMsg(null);
        try {
          const currentDraftId = draftIdRef.current;
          const currentRevision = draftRevisionRef.current;
          const res = await apiFetch<{ draft_id: string; draft_revision: number; version_number: number }>(
            `/outlets/${outletId}/floor-draft`,
            {
              method: "PUT",
              idempotencyKey: newIdempotencyKey("draft"),
              body: JSON.stringify({
                sections: doc.sections,
                tables: doc.tables.map((t) => ({
                  physical_table_id: t.physical_table_id || undefined,
                  is_new: t.is_new || undefined,
                  label: t.label,
                  section_code: t.section_code,
                  floor_name: t.floor_name,
                  seats: t.seats,
                  min_party_size: t.min_party_size,
                  shape: t.shape,
                  rotation: t.rotation,
                  x: t.x,
                  y: t.y,
                  width: t.width,
                  height: t.height,
                  verified_features: t.verified_features,
                  optional_attributes: t.optional_attributes,
                  active: t.active,
                  locked: t.locked,
                  notes: t.notes || null,
                })),
                combinations: doc.combinations.map((c) => ({
                  label: c.label,
                  effective_seats: c.effective_seats,
                  member_labels: c.member_labels,
                  verified_features: c.verified_features,
                  optional_attributes: c.optional_attributes,
                  approved: c.approved,
                })),
                layout_metadata: doc.layout_metadata,
                expected_draft_revision: currentDraftId ? currentRevision : null,
              }),
            }
          );
          draftIdRef.current = res.data.draft_id;
          draftRevisionRef.current = res.data.draft_revision;
          setDraftId(res.data.draft_id);
          setDirty(false);
          setAutosaveStatus(`Saved · rev ${res.data.draft_revision}`);
          if (!silent) setStatusMsg(`Draft v${res.data.version_number} saved (rev ${res.data.draft_revision}).`);
          return true;
        } catch (err) {
          const msg = err instanceof ApiError ? err.message : "Could not save draft.";
          setErrorMsg(msg);
          setAutosaveStatus("Save failed — local changes kept");
          return false;
        } finally {
          if (!silent) setBusy(false);
        }
      };
      const next = saveChainRef.current.then(run, run);
      saveChainRef.current = next.then(
        () => true,
        () => true
      );
      return next;
    },
    [doc, outletId]
  );

  // Debounced autosave (only after meaningful committed edits, never during pointer move)
  useEffect(() => {
    if (!dirty || !doc || blockingCount > 0) return;
    if (autosaveTimerRef.current) clearTimeout(autosaveTimerRef.current);
    autosaveTimerRef.current = setTimeout(() => {
      void saveDraft(true);
    }, 2500);
    return () => {
      if (autosaveTimerRef.current) clearTimeout(autosaveTimerRef.current);
    };
  }, [dirty, doc, blockingCount, saveDraft]);

  const handleUndo = useCallback(() => {
    setHistory((h) => {
      if (h.past.length === 0 || !doc) return h;
      const previous = h.past[h.past.length - 1];
      setDoc(previous);
      setDirty(true);
      setAutosaveStatus("Unsaved changes");
      return { past: h.past.slice(0, -1), future: [cloneDoc(doc), ...h.future.slice(0, 29)] };
    });
  }, [doc]);

  const handleRedo = useCallback(() => {
    setHistory((h) => {
      if (h.future.length === 0 || !doc) return h;
      const next = h.future[0];
      setDoc(next);
      setDirty(true);
      setAutosaveStatus("Unsaved changes");
      return { past: [...h.past.slice(-29), cloneDoc(doc)], future: h.future.slice(1) };
    });
  }, [doc]);

  const nextUniqueTableLabel = useCallback((tables: BuilderTable[], prefix = "T"): string => {
    const used = new Set(tables.map((t) => t.label.toUpperCase()));
    let n = tables.length + 1;
    while (used.has(`${prefix}${n}`)) n++;
    return `${prefix}${n}`;
  }, []);

  const handleAddTable = (preset: TablePreset, x?: number, y?: number) => {
    if (!doc) return;
    const defaultSec = doc.sections.find((s) => s.floor_name === activeFloor) || doc.sections[0];
    const lbl = nextUniqueTableLabel(doc.tables);
    const id = uid("tbl");
    commitDoc((d) => ({
      ...d,
      tables: [
        ...d.tables,
        {
          client_id: id,
          is_new: true,
          label: lbl,
          section_code: defaultSec.code,
          floor_name: activeFloor,
          seats: preset.seats,
          min_party_size: preset.min_party_size,
          shape: preset.shape,
          rotation: 0,
          x: x ?? 80 + ((d.tables.length * 24) % 440),
          y: y ?? 120 + ((d.tables.length * 20) % 280),
          width: preset.width,
          height: preset.height,
          verified_features: [],
          optional_attributes: [],
          active: true,
          locked: false,
          notes: "",
        },
      ],
    }));
    setSelected([{ type: "table", id }]);
  };

  const handleAddElement = (preset: ElementPreset, x?: number, y?: number) => {
    if (!doc) return;
    const id = uid("el");
    commitDoc((d) => ({
      ...d,
      layout_metadata: {
        ...d.layout_metadata,
        elements: [
          ...d.layout_metadata.elements,
          {
            id,
            category: preset.category,
            kind: preset.kind,
            label: preset.label,
            floor_name: activeFloor,
            x: x ?? 120,
            y: y ?? 60,
            width: preset.width,
            height: preset.height,
            rotation: 0,
            layer_order: d.layout_metadata.elements.length + 1,
            locked: false,
          },
        ],
      },
    }));
    setSelected([{ type: "element", id }]);
  };

  const handleDuplicateSelected = useCallback(() => {
    if (!doc || selected.length === 0) return;
    const nextSel: SelectionItem[] = [];
    commitDoc((d) => {
      const addedTables: BuilderTable[] = [];
      const addedElements: BuilderElement[] = [];
      for (const item of selected) {
        if (item.type === "table") {
          const src = d.tables.find((t) => t.client_id === item.id);
          if (!src) continue;
          const newId = uid("tbl");
          const newLabel = nextUniqueTableLabel([...d.tables, ...addedTables]);
          addedTables.push({
            ...src,
            client_id: newId,
            physical_table_id: undefined,
            is_new: true,
            label: newLabel,
            x: src.x + 28,
            y: src.y + 28,
            locked: false,
          });
          nextSel.push({ type: "table", id: newId });
        } else {
          const src = d.layout_metadata.elements.find((el) => el.id === item.id);
          if (!src) continue;
          const newId = uid("el");
          addedElements.push({ ...src, id: newId, x: src.x + 24, y: src.y + 24, locked: false });
          nextSel.push({ type: "element", id: newId });
        }
      }
      return {
        ...d,
        tables: [...d.tables, ...addedTables],
        layout_metadata: {
          ...d.layout_metadata,
          elements: [...d.layout_metadata.elements, ...addedElements],
        },
      };
    });
    setSelected(nextSel);
  }, [doc, selected, commitDoc, nextUniqueTableLabel]);

  const handleDeleteSelected = useCallback(() => {
    if (!doc || selected.length === 0) return;
    const delTbl = new Set(selected.filter((s) => s.type === "table").map((s) => s.id));
    const delEl = new Set(selected.filter((s) => s.type === "element").map((s) => s.id));
    commitDoc((d) => ({
      ...d,
      tables: d.tables.filter((t) => !delTbl.has(t.client_id) || t.locked),
      layout_metadata: {
        ...d.layout_metadata,
        elements: d.layout_metadata.elements.filter((el) => !delEl.has(el.id) || el.locked),
      },
    }));
    setSelected([]);
  }, [doc, selected, commitDoc]);

  // Keyboard shortcuts (ignored while typing inside form controls)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isForm =
        target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
      if (isForm) return;

      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void saveDraft(false);
        return;
      }
      if (mod && e.key.toLowerCase() === "z" && !e.shiftKey) {
        e.preventDefault();
        handleUndo();
        return;
      }
      if ((mod && e.key.toLowerCase() === "z" && e.shiftKey) || (mod && e.key.toLowerCase() === "y")) {
        e.preventDefault();
        handleRedo();
        return;
      }
      if (mod && e.key.toLowerCase() === "d") {
        e.preventDefault();
        handleDuplicateSelected();
        return;
      }
      if (mod && e.key.toLowerCase() === "c" && doc && selected.length > 0) {
        e.preventDefault();
        setClipboard({
          tables: doc.tables.filter((t) => selected.some((s) => s.type === "table" && s.id === t.client_id)),
          elements: doc.layout_metadata.elements.filter((el) => selected.some((s) => s.type === "element" && s.id === el.id)),
        });
        return;
      }
      if (mod && e.key.toLowerCase() === "v" && clipboard && doc) {
        e.preventDefault();
        const nextSel: SelectionItem[] = [];
        commitDoc((d) => {
          const addedT: BuilderTable[] = [];
          const addedE: BuilderElement[] = [];
          for (const src of clipboard.tables) {
            const newId = uid("tbl");
            addedT.push({
              ...src,
              client_id: newId,
              physical_table_id: undefined,
              is_new: true,
              label: nextUniqueTableLabel([...d.tables, ...addedT]),
              floor_name: activeFloor,
              x: src.x + 32,
              y: src.y + 32,
              locked: false,
            });
            nextSel.push({ type: "table", id: newId });
          }
          for (const src of clipboard.elements) {
            const newId = uid("el");
            addedE.push({ ...src, id: newId, floor_name: activeFloor, x: src.x + 32, y: src.y + 32, locked: false });
            nextSel.push({ type: "element", id: newId });
          }
          return {
            ...d,
            tables: [...d.tables, ...addedT],
            layout_metadata: { ...d.layout_metadata, elements: [...d.layout_metadata.elements, ...addedE] },
          };
        });
        setSelected(nextSel);
        return;
      }
      if (e.key.toLowerCase() === "v" && !mod) {
        setToolMode("select");
        return;
      }
      if (e.key === "Escape") {
        setSelected([]);
        setPreviewOpen(false);
        setVersionsOpen(false);
        return;
      }
      if (e.key === "Delete" || e.key === "Backspace") {
        handleDeleteSelected();
        return;
      }
      if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key) && selected.length > 0) {
        e.preventDefault();
        const step = e.shiftKey ? 10 : 2;
        const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
        const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
        const tIds = new Set(selected.filter((s) => s.type === "table").map((s) => s.id));
        const eIds = new Set(selected.filter((s) => s.type === "element").map((s) => s.id));
        commitDoc((d) => ({
          ...d,
          tables: d.tables.map((t) =>
            tIds.has(t.client_id) && !t.locked ? { ...t, x: Math.max(0, t.x + dx), y: Math.max(0, t.y + dy) } : t
          ),
          layout_metadata: {
            ...d.layout_metadata,
            elements: d.layout_metadata.elements.map((el) =>
              eIds.has(el.id) && !el.locked ? { ...el, x: Math.max(0, el.x + dx), y: Math.max(0, el.y + dy) } : el
            ),
          },
        }));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    activeFloor,
    clipboard,
    commitDoc,
    doc,
    handleDeleteSelected,
    handleDuplicateSelected,
    handleRedo,
    handleUndo,
    nextUniqueTableLabel,
    saveDraft,
    selected,
  ]);

  const handleOpenPreview = async () => {
    setErrorMsg(null);
    if (dirty || !draftId) {
      const ok = await saveDraft(false);
      if (!ok) return;
    }
    setBusy(true);
    try {
      const res = await apiFetch<PublishPreviewData>(`/outlets/${outletId}/floor-draft/preview`, {
        method: "POST",
      });
      setPreviewData(res.data);
      setPreviewOpen(true);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load publish preview.");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmPublish = async () => {
    if (!previewData) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/publish`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("publish"),
        body: JSON.stringify({
          draft_id: previewData.draft_id,
          expected_draft_revision: previewData.draft_revision,
        }),
      });
      setPreviewOpen(false);
      setStatusMsg(`Published floor version ${previewData.version_number}. Live Floor clients updated.`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Publish blocked.");
    } finally {
      setBusy(false);
    }
  };

  const handleOpenVersions = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch<{ versions: FloorVersionItem[] }>(`/outlets/${outletId}/floor-versions`);
      setVersions(res.data.versions);
      setVersionsOpen(true);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load version history.");
    } finally {
      setBusy(false);
    }
  };

  const handleRestoreVersion = async (versionId: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/floor-versions/${versionId}/restore`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("restore"),
      });
      setVersionsOpen(false);
      setStatusMsg("Historical version copied to draft. Live service is unchanged until you publish.");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not restore version.");
    } finally {
      setBusy(false);
    }
  };

  const totalTables = doc?.tables.filter((t) => t.active).length || 0;
  const totalSeats = doc?.tables.filter((t) => t.active).reduce((s, t) => s + t.seats, 0) || 0;

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Floor Builder"}
      organizationName={snapshot?.organization_name}
      role={snapshot?.actor_role}
      localTimeIso={snapshot?.as_of_utc || null}
      shiftName={snapshot?.current_shift?.name || "Dinner"}
      syncState={syncState}
      onRetry={() => void loadAll()}
      alerts={snapshot?.alerts || []}
      demoFeaturesEnabled={Boolean(snapshot?.demo_features_enabled)}
      authRequired={authRequired}
      onDataChanged={() => void loadAll()}
      fullBleed
    >
      {!doc ? (
        <div className="p-6">
          {errorMsg ? <ErrorState title="Floor builder unavailable" description={errorMsg} /> : <LoadingState label="Loading floor-plan builder…" />}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col bg-tp-bg">
          {/* Top Editor Toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-tp-border bg-[#0f141b] px-3 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-sm font-bold text-tp-ink">Floor-Plan Builder</h1>
              <select
                aria-label="Active floor"
                data-testid="floor-selector"
                value={activeFloor}
                onChange={(e) => {
                  setActiveFloor(e.target.value);
                  setSelected([]);
                }}
                className="min-h-[34px] rounded-md border border-tp-border bg-[#0f141b] px-2 text-xs font-medium text-tp-ink"
              >
                {doc.layout_metadata.floors.map((fl) => (
                  <option key={fl} value={fl}>{fl}</option>
                ))}
              </select>
              <div className="flex items-center rounded-md border border-tp-border bg-tp-bg p-0.5">
                <button
                  type="button"
                  aria-label="Undo"
                  data-testid="undo-btn"
                  disabled={history.past.length === 0}
                  onClick={handleUndo}
                  className="rounded p-1.5 text-tp-ink hover:bg-[#1a2330] disabled:opacity-40"
                >
                  <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  aria-label="Redo"
                  data-testid="redo-btn"
                  disabled={history.future.length === 0}
                  onClick={handleRedo}
                  className="rounded p-1.5 text-tp-ink hover:bg-[#1a2330] disabled:opacity-40"
                >
                  <Redo2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
              <div className="flex items-center gap-1 rounded-md border border-tp-border bg-tp-bg px-1.5 py-0.5 text-[11px]">
                <button type="button" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.4, Number((z - 0.1).toFixed(2))))} className="p-1 hover:text-brand-700">
                  <Minus className="h-3 w-3" aria-hidden="true" />
                </button>
                <span className="min-w-[36px] text-center font-medium">{Math.round(zoom * 100)}%</span>
                <button type="button" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(2.5, Number((z + 0.1).toFixed(2))))} className="p-1 hover:text-brand-700">
                  <Plus className="h-3 w-3" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  aria-label="Fit to screen"
                  onClick={() => {
                    setZoom(1);
                    setPan({ x: 0, y: 0 });
                  }}
                  className="p-1 hover:text-brand-700"
                >
                  <Maximize2 className="h-3 w-3" aria-hidden="true" />
                </button>
              </div>
              <button
                type="button"
                aria-pressed={showGrid}
                aria-label="Toggle grid"
                onClick={() => setShowGrid((g) => !g)}
                className={`inline-flex min-h-[32px] items-center gap-1 rounded-md border px-2 text-xs ${
                  showGrid ? "border-[#a3ff52]/40 bg-[#a3ff52]/10 text-[#a3ff52]" : "border-tp-border bg-[#0f141b] text-tp-muted"
                }`}
              >
                <Grid3x3 className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">Grid</span>
              </button>
              <button
                type="button"
                aria-pressed={snapToGrid}
                aria-label="Toggle snap to grid"
                onClick={() => setSnapToGrid((s) => !s)}
                className={`inline-flex min-h-[32px] items-center gap-1 rounded-md border px-2 text-xs ${
                  snapToGrid ? "border-[#a3ff52]/40 bg-[#a3ff52]/10 text-[#a3ff52]" : "border-tp-border bg-[#0f141b] text-tp-muted"
                }`}
              >
                <Magnet className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">Snap</span>
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <ActionButton
                size="sm"
                variant="secondary"
                icon={<History className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => void handleOpenVersions()}
                disabled={busy}
              >
                History
              </ActionButton>
              <ActionButton
                size="sm"
                variant="secondary"
                icon={<Save className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => void saveDraft(false)}
                disabled={busy}
                data-testid="save-draft-btn"
              >
                Save Draft
              </ActionButton>
              <ActionButton
                size="sm"
                variant="primary"
                icon={<Eye className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => void handleOpenPreview()}
                disabled={busy}
                data-testid="preview-publish-btn"
              >
                Preview & Publish
              </ActionButton>
            </div>
          </div>

          {/* Mobile / Tablet Panel Switcher */}
          <div className="flex items-center gap-1 border-b border-tp-border bg-[#0f141b] px-3 py-1.5 xl:hidden">
            {(
              [
                ["canvas", "Canvas", <MapIcon key="c" className="h-3.5 w-3.5" />],
                ["list", "List", <List key="l" className="h-3.5 w-3.5" />],
                ["toolbox", "Library", <Plus key="t" className="h-3.5 w-3.5" />],
                ["inspector", `Props (${selected.length})`, <Grid3x3 key="p" className="h-3.5 w-3.5" />],
              ] as const
            ).map(([id, label, icon]) => (
              <button
                key={id}
                type="button"
                onClick={() => setMobilePanel(id)}
                className={`inline-flex min-h-[36px] flex-1 items-center justify-center gap-1 rounded-md text-xs font-medium ${
                  mobilePanel === id ? "bg-tp-ink text-white" : "bg-tp-surface2 text-tp-muted"
                }`}
              >
                {icon}
                {label}
              </button>
            ))}
          </div>

          {errorMsg && (
            <div className="border-b border-rose-400/35 bg-rose-500/12 px-4 py-2 text-xs font-medium text-rose-200">
              {errorMsg}
            </div>
          )}
          {statusMsg && (
            <div role="status" className="border-b border-[#a3ff52]/30 bg-[#a3ff52]/10 px-4 py-2 text-xs font-medium text-[#a3ff52]">
              {statusMsg}
            </div>
          )}

          {/* Main 3-Column Builder Workspace */}
          <div className="flex min-h-0 flex-1 overflow-hidden">
            <div className={`${mobilePanel === "toolbox" ? "flex w-full" : "hidden"} xl:flex`}>
              <ToolboxPanel
                toolMode={toolMode}
                onToolModeChange={setToolMode}
                doc={doc}
                activeFloor={activeFloor}
                onActiveFloorChange={(fl) => {
                  setActiveFloor(fl);
                  setSelected([]);
                }}
                onAddFloor={(floorName) => {
                  commitDoc((d) => ({
                    ...d,
                    layout_metadata: {
                      ...d.layout_metadata,
                      floors: Array.from(new Set([...d.layout_metadata.floors, floorName])),
                    },
                  }));
                  setActiveFloor(floorName);
                }}
                onAddSection={(sec: BuilderSection) =>
                  commitDoc((d) => ({ ...d, sections: [...d.sections, sec] }))
                }
                onUpdateSection={(code, patch) =>
                  commitDoc((d) => ({
                    ...d,
                    sections: d.sections.map((s) => (s.code === code ? { ...s, ...patch } : s)),
                  }))
                }
                onDeleteSection={(code) =>
                  commitDoc((d) => {
                    const fallback = d.sections.find((s) => s.code !== code);
                    if (!fallback) return d;
                    return {
                      ...d,
                      sections: d.sections.filter((s) => s.code !== code),
                      tables: d.tables.map((t) =>
                        t.section_code === code ? { ...t, section_code: fallback.code } : t
                      ),
                    };
                  })
                }
                onAddTable={(preset) => handleAddTable(preset)}
                onAddElement={(preset) => handleAddElement(preset)}
                onApplyTemplate={(tpl: TemplateDef) => {
                  const built = tpl.build();
                  commitDoc(() => built);
                  setActiveFloor(built.layout_metadata.floors[0] || "Ground Floor");
                  setSelected([]);
                  setStatusMsg(`Loaded "${tpl.name}" template into draft. Review before publishing.`);
                }}
                onBulk100Tables={() => {
                  commitDoc((d) => generate100TablesAppend(d, activeFloor));
                  setStatusMsg("Expanded draft to 100 tables for interactive stress testing.");
                }}
                onBackgroundChange={(bg: BackgroundTraceConfig | null) =>
                  commitDoc((d) => ({
                    ...d,
                    layout_metadata: { ...d.layout_metadata, background_image: bg },
                  }))
                }
              />
            </div>

            <div className={`${mobilePanel === "canvas" ? "flex" : "hidden"} min-w-0 flex-1 p-2 sm:p-3 xl:flex`}>
              <BuilderCanvas
                doc={doc}
                activeFloor={activeFloor}
                toolMode={toolMode}
                selected={selected}
                zoom={zoom}
                pan={pan}
                showGrid={showGrid}
                snapToGrid={snapToGrid}
                showCombinations
                onZoomChange={setZoom}
                onPanChange={setPan}
                onSelect={setSelected}
                onCommitDrag={(tPatches, ePatches) => {
                  commitDoc((d) => ({
                    ...d,
                    tables: d.tables.map((t) =>
                      tPatches.has(t.client_id) ? { ...t, ...tPatches.get(t.client_id) } : t
                    ),
                    layout_metadata: {
                      ...d.layout_metadata,
                      elements: d.layout_metadata.elements.map((el) =>
                        ePatches.has(el.id) ? { ...el, ...ePatches.get(el.id) } : el
                      ),
                    },
                  }));
                }}
                onDropTablePreset={(preset, x, y) => handleAddTable(preset, x, y)}
                onDropElementPreset={(preset, x, y) => handleAddElement(preset, x, y)}
                onPerfSample={(ms) => {
                  perfSamplesRef.current.push(ms);
                  if (perfSamplesRef.current.length > 200) perfSamplesRef.current.shift();
                }}
              />
            </div>

            {/* Keyboard-accessible list view (tablet/mobile fallback) */}
            {mobilePanel === "list" && (
              <div className="flex-1 overflow-y-auto p-3 xl:hidden">
                <div className="space-y-2">
                  {doc.tables
                    .filter((t) => t.floor_name === activeFloor)
                    .map((t) => (
                      <button
                        key={t.client_id}
                        type="button"
                        onClick={() => {
                          setSelected([{ type: "table", id: t.client_id }]);
                          setMobilePanel("inspector");
                        }}
                        className="flex w-full items-center justify-between rounded-lg border border-tp-border bg-[#0f141b] p-3 text-left text-xs"
                      >
                        <div>
                          <div className="font-bold text-tp-ink">{t.label}</div>
                          <div className="text-tp-muted">
                            {t.seats} seats · {t.section_code} · ({t.x}, {t.y})
                          </div>
                        </div>
                        <span className="rounded bg-tp-surface2 px-2 py-0.5 font-medium">Edit</span>
                      </button>
                    ))}
                </div>
              </div>
            )}

            <div className={`${mobilePanel === "inspector" ? "flex w-full" : "hidden"} xl:flex`}>
              <PropertiesPanel
                doc={doc}
                selected={selected}
                onUpdateTable={(clientId, patch) =>
                  commitDoc((d) => ({
                    ...d,
                    tables: d.tables.map((t) => (t.client_id === clientId ? { ...t, ...patch } : t)),
                  }))
                }
                onUpdateElement={(id, patch) =>
                  commitDoc((d) => ({
                    ...d,
                    layout_metadata: {
                      ...d.layout_metadata,
                      elements: d.layout_metadata.elements.map((el) =>
                        el.id === id ? { ...el, ...patch } : el
                      ),
                    },
                  }))
                }
                onDuplicateSelected={handleDuplicateSelected}
                onDeleteSelected={handleDeleteSelected}
                onCreateCombo={(label, effectiveSeats, memberLabels, approved) =>
                  commitDoc((d) => ({
                    ...d,
                    combinations: [
                      ...d.combinations,
                      {
                        client_id: uid("cmb"),
                        label,
                        effective_seats: effectiveSeats,
                        member_labels: memberLabels,
                        verified_features: [],
                        optional_attributes: [],
                        approved,
                      },
                    ],
                  }))
                }
                onDeleteCombo={(clientId) =>
                  commitDoc((d) => ({
                    ...d,
                    combinations: d.combinations.filter((c) => c.client_id !== clientId),
                  }))
                }
                onToggleComboApproved={(clientId) =>
                  commitDoc((d) => ({
                    ...d,
                    combinations: d.combinations.map((c) =>
                      c.client_id === clientId ? { ...c, approved: !c.approved } : c
                    ),
                  }))
                }
                onBulkUpdateTables={(ids, patch) => {
                  const idSet = new Set(ids);
                  commitDoc((d) => ({
                    ...d,
                    tables: d.tables.map((t) => (idSet.has(t.client_id) ? { ...t, ...patch } : t)),
                  }));
                }}
              />
            </div>
          </div>

          {/* Validation Popover */}
          {issuesOpen && (
            <div
              role="region"
              aria-label="Layout validation issues"
              className="max-h-48 overflow-y-auto border-t border-tp-border bg-[#0f141b] px-4 py-2 text-xs shadow-panel"
            >
              {issues.length === 0 ? (
                <div className="py-2 text-emerald-300">No blocking issues or warnings detected.</div>
              ) : (
                <div className="space-y-1">
                  {issues.map((issue) => (
                    <button
                      key={issue.id}
                      type="button"
                      onClick={() => {
                        if (issue.floorName) setActiveFloor(issue.floorName);
                        if (issue.targetType === "table" && issue.targetId) {
                          setSelected([{ type: "table", id: issue.targetId }]);
                        } else if (issue.targetType === "element" && issue.targetId) {
                          setSelected([{ type: "element", id: issue.targetId }]);
                        }
                        setIssuesOpen(false);
                      }}
                      className="flex w-full items-center gap-2 rounded px-2 py-1 text-left hover:bg-tp-surface2"
                    >
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          issue.severity === "error"
                            ? "bg-rose-500/12 text-rose-300"
                            : "bg-amber-500/12 text-amber-300"
                        }`}
                      >
                        {issue.severity === "error" ? "BLOCKING" : "WARN"}
                      </span>
                      <span className="text-tp-ink">{issue.message}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Bottom Status Bar */}
          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-tp-border bg-[#0f141b] px-4 py-1.5 text-[11px] text-tp-muted">
            <div className="flex flex-wrap items-center gap-3">
              <span data-testid="builder-total-tables" className="font-semibold text-tp-ink">
                {totalTables} tables
              </span>
              <span data-testid="builder-total-seats" className="font-semibold text-tp-ink">
                {totalSeats} seats
              </span>
              <span>{selected.length} selected</span>
              <button
                type="button"
                onClick={() => setIssuesOpen((o) => !o)}
                className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium ${
                  blockingCount > 0
                    ? "bg-rose-500/12 text-rose-300"
                    : issues.length > 0
                      ? "bg-amber-500/12 text-amber-300"
                      : "bg-emerald-500/12 text-emerald-300"
                }`}
              >
                {blockingCount > 0 ? (
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                ) : (
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                )}
                {blockingCount} error(s) · {issues.length - blockingCount} warning(s)
              </button>
            </div>
            <div data-testid="builder-save-status" className="font-medium text-tp-ink">
              {autosaveStatus}
            </div>
          </footer>
        </div>
      )}

      <PublishPreviewDialog
        open={previewOpen}
        preview={previewData}
        dirty={dirty}
        busy={busy}
        onClose={() => setPreviewOpen(false)}
        onConfirmPublish={() => void handleConfirmPublish()}
      />

      <VersionHistoryDialog
        open={versionsOpen}
        versions={versions}
        busy={busy}
        onClose={() => setVersionsOpen(false)}
        onRestore={(vid) => void handleRestoreVersion(vid)}
      />
    </ApplicationShell>
  );
}
