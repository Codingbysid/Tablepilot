export type TableShape = "square" | "rect" | "circle" | "booth" | "communal" | "bar";

export type ElementCategory = "structural" | "restaurant" | "accessibility";

export type ElementKind =
  | "wall"
  | "door"
  | "entrance"
  | "exit"
  | "window"
  | "staircase"
  | "lift"
  | "pillar"
  | "partition"
  | "kitchen"
  | "bar"
  | "reception"
  | "waiting_area"
  | "restroom"
  | "service_station"
  | "billing_counter"
  | "buffet_counter"
  | "step_free_entrance"
  | "ramp"
  | "accessible_restroom"
  | "accessible_seating"
  | "restricted_route"
  | "accessible_pathway";

export interface BuilderSection {
  id?: string;
  code: string;
  name: string;
  min_coverage: number;
  floor_name: string;
  color: string;
  unavailable?: boolean;
}

export interface BuilderTable {
  client_id: string;
  physical_table_id?: string;
  is_new?: boolean;
  label: string;
  section_code: string;
  floor_name: string;
  seats: number;
  min_party_size: number;
  shape: TableShape;
  rotation: number;
  x: number;
  y: number;
  width: number;
  height: number;
  verified_features: string[];
  optional_attributes: string[];
  active: boolean;
  locked: boolean;
  notes?: string;
}

export interface BuilderCombo {
  id?: string;
  client_id: string;
  label: string;
  effective_seats: number;
  member_labels: string[];
  verified_features: string[];
  optional_attributes: string[];
  approved: boolean;
}

export interface BuilderElement {
  id: string;
  category: ElementCategory;
  kind: ElementKind;
  label: string;
  floor_name: string;
  x: number;
  y: number;
  width: number;
  height: number;
  rotation: number;
  layer_order: number;
  locked: boolean;
}

export interface BackgroundTraceConfig {
  data_url: string;
  opacity: number;
  x: number;
  y: number;
  scale: number;
  locked: boolean;
  filename?: string;
}

export interface SectionBound {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface LayoutMetadata {
  floors: string[];
  elements: BuilderElement[];
  section_bounds?: Record<string, SectionBound>;
  background_image?: BackgroundTraceConfig | null;
}

export interface BuilderDocument {
  sections: BuilderSection[];
  tables: BuilderTable[];
  combinations: BuilderCombo[];
  layout_metadata: LayoutMetadata;
}

export interface ValidationIssue {
  id: string;
  severity: "error" | "warning";
  message: string;
  targetType?: "table" | "element" | "combo" | "section" | "global";
  targetId?: string;
  floorName?: string;
}

export interface PublishPreviewData {
  draft_id: string;
  version_number: number;
  draft_revision: number;
  published_version_number: number;
  tables_added: Array<{ label: string; seats: number; section_code: string }>;
  tables_removed: Array<{ label: string; seats: number; section_code: string }>;
  capacity_changes: Array<{ label: string; from_seats: number; to_seats: number }>;
  section_changes: Array<{ label: string; from_section: string; to_section: string }>;
  affected_bookings: Array<{
    reference_code: string;
    guest_display_name: string;
    party_size: number;
    table_label: string;
  }>;
  total_seats_before: number;
  total_seats_after: number;
  blocking_errors: string[];
  warnings: string[];
  can_publish: boolean;
}

export interface FloorVersionItem {
  id: string;
  version_number: number;
  status: string;
  draft_revision: number;
  notes: string | null;
  created_by: string;
  created_at: string | null;
  published_at: string | null;
  tables_count: number;
  seats_count: number;
}

export interface FloorDraftResponse {
  floor_version_id: string | null;
  version_number: number;
  status: string;
  draft_revision: number;
  notes: string | null;
  has_saved_draft: boolean;
  published_version_id: string | null;
  published_version_number: number;
  layout_metadata: Partial<LayoutMetadata>;
  sections: Array<{
    id?: string;
    code: string;
    name: string;
    min_coverage: number;
    floor_name?: string;
    color?: string;
    unavailable?: boolean;
  }>;
  tables: Array<{
    physical_table_id?: string;
    label: string;
    section_code: string;
    seats: number;
    min_party_size?: number;
    shape?: string;
    rotation?: number;
    floor_name?: string;
    x: number;
    y: number;
    width: number;
    height: number;
    verified_features?: string[];
    optional_attributes?: string[];
    active?: boolean;
    locked?: boolean;
    notes?: string | null;
  }>;
  combinations: Array<{
    id?: string;
    label: string;
    effective_seats: number;
    member_labels: string[];
    verified_features?: string[];
    optional_attributes?: string[];
    approved?: boolean;
  }>;
}

export const AI_FLOOR_RECOGNITION_ENABLED = false;

export const DEFAULT_FLOORS = [
  "Ground Floor",
  "First Floor",
  "Rooftop",
  "Outdoor",
  "Private Dining",
];

export const VERIFIED_FEATURE_OPTIONS = [
  { key: "step_free", label: "Verified step-free access" },
  { key: "high_chair", label: "High chair space" },
  { key: "accessible_restroom", label: "Near accessible restroom" },
];

export const OPTIONAL_ATTRIBUTE_OPTIONS = [
  { key: "window", label: "Window seating" },
  { key: "rooftop", label: "Rooftop" },
  { key: "outdoor", label: "Outdoor" },
  { key: "indoor", label: "Indoor" },
  { key: "booth", label: "Booth" },
  { key: "quiet", label: "Quiet area" },
  { key: "private", label: "Private" },
  { key: "large_group", label: "Large group" },
];

export interface TablePreset {
  key: string;
  label: string;
  seats: number;
  min_party_size: number;
  shape: TableShape;
  width: number;
  height: number;
  note: string;
}

export const TABLE_PRESETS: TablePreset[] = [
  { key: "2sq", label: "2-seat square", seats: 2, min_party_size: 1, shape: "square", width: 68, height: 68, note: "Compact two-top" },
  { key: "2ci", label: "2-seat circular", seats: 2, min_party_size: 1, shape: "circle", width: 68, height: 68, note: "Round cafe table" },
  { key: "4sq", label: "4-seat square", seats: 4, min_party_size: 1, shape: "square", width: 88, height: 80, note: "Standard four-top" },
  { key: "4ci", label: "4-seat circular", seats: 4, min_party_size: 1, shape: "circle", width: 88, height: 88, note: "Round dining table" },
  { key: "6re", label: "6-seat rectangular", seats: 6, min_party_size: 2, shape: "rect", width: 124, height: 80, note: "Family table" },
  { key: "8re", label: "8-seat rectangular", seats: 8, min_party_size: 4, shape: "rect", width: 152, height: 84, note: "Group dining" },
  { key: "com", label: "Large communal", seats: 12, min_party_size: 4, shape: "communal", width: 210, height: 88, note: "Shared long table" },
  { key: "bth", label: "Booth seating", seats: 4, min_party_size: 2, shape: "booth", width: 108, height: 76, note: "Banquette / booth" },
  { key: "cst", label: "Custom capacity", seats: 5, min_party_size: 1, shape: "rect", width: 100, height: 80, note: "Adjustable seats" },
  { key: "bar", label: "Bar seating", seats: 2, min_party_size: 1, shape: "bar", width: 84, height: 48, note: "Counter stools" },
];

export interface ElementPreset {
  kind: ElementKind;
  category: ElementCategory;
  label: string;
  width: number;
  height: number;
}

export const STRUCTURAL_PRESETS: ElementPreset[] = [
  { kind: "wall", category: "structural", label: "Wall", width: 180, height: 14 },
  { kind: "door", category: "structural", label: "Door", width: 52, height: 18 },
  { kind: "entrance", category: "structural", label: "Entrance", width: 88, height: 28 },
  { kind: "exit", category: "structural", label: "Exit", width: 72, height: 26 },
  { kind: "window", category: "structural", label: "Window", width: 120, height: 12 },
  { kind: "staircase", category: "structural", label: "Staircase", width: 96, height: 64 },
  { kind: "lift", category: "structural", label: "Lift", width: 64, height: 64 },
  { kind: "pillar", category: "structural", label: "Pillar", width: 28, height: 28 },
  { kind: "partition", category: "structural", label: "Partition", width: 120, height: 16 },
];

export const RESTAURANT_PRESETS: ElementPreset[] = [
  { kind: "kitchen", category: "restaurant", label: "Kitchen", width: 180, height: 110 },
  { kind: "bar", category: "restaurant", label: "Bar Counter", width: 160, height: 64 },
  { kind: "reception", category: "restaurant", label: "Reception", width: 96, height: 48 },
  { kind: "waiting_area", category: "restaurant", label: "Waiting Area", width: 128, height: 72 },
  { kind: "restroom", category: "restaurant", label: "Restroom", width: 96, height: 72 },
  { kind: "service_station", category: "restaurant", label: "Service Station", width: 68, height: 48 },
  { kind: "billing_counter", category: "restaurant", label: "Billing Counter", width: 88, height: 44 },
  { kind: "buffet_counter", category: "restaurant", label: "Buffet Counter", width: 160, height: 52 },
];

export const ACCESSIBILITY_PRESETS: ElementPreset[] = [
  { kind: "step_free_entrance", category: "accessibility", label: "Step-free Entrance", width: 108, height: 34 },
  { kind: "ramp", category: "accessibility", label: "Ramp", width: 96, height: 40 },
  { kind: "accessible_restroom", category: "accessibility", label: "Accessible Restroom", width: 108, height: 72 },
  { kind: "accessible_seating", category: "accessibility", label: "Accessible Seating", width: 92, height: 40 },
  { kind: "restricted_route", category: "accessibility", label: "Restricted Route", width: 120, height: 26 },
  { kind: "accessible_pathway", category: "accessibility", label: "Accessible Pathway", width: 160, height: 36 },
];

export function uid(prefix: string): string {
  return `${prefix}-${Math.random().toString(36).slice(2, 9)}`;
}

export function normalizeDraftResponse(data: FloorDraftResponse): BuilderDocument {
  const sections: BuilderSection[] =
    data.sections.length > 0
      ? data.sections.map((s, idx) => ({
          id: s.id,
          code: s.code,
          name: s.name,
          min_coverage: s.min_coverage,
          floor_name: s.floor_name || "Ground Floor",
          color: s.color || SECTION_COLORS[idx % SECTION_COLORS.length],
          unavailable: Boolean(s.unavailable),
        }))
      : [
          {
            code: "MAIN",
            name: "Main Dining",
            min_coverage: 1,
            floor_name: "Ground Floor",
            color: "#0F766E",
            unavailable: false,
          },
        ];

  const sectionFloorMap = new Map(sections.map((s) => [s.code, s.floor_name]));
  const floorsSet = new Set<string>(data.layout_metadata?.floors || []);
  for (const s of sections) floorsSet.add(s.floor_name || "Ground Floor");
  for (const t of data.tables) floorsSet.add(t.floor_name || sectionFloorMap.get(t.section_code) || "Ground Floor");
  if (floorsSet.size === 0) floorsSet.add("Ground Floor");

  const validShapes: TableShape[] = ["square", "rect", "circle", "booth", "communal", "bar"];
  const tables: BuilderTable[] = data.tables.map((t) => {
    const rawShape = (t.shape || "rect").toLowerCase() as TableShape;
    return {
      client_id: t.physical_table_id || uid("tbl"),
      physical_table_id: t.physical_table_id,
      label: t.label,
      section_code: t.section_code,
      floor_name: t.floor_name || sectionFloorMap.get(t.section_code) || "Ground Floor",
      seats: t.seats,
      min_party_size: t.min_party_size || 1,
      shape: validShapes.includes(rawShape) ? rawShape : "rect",
      rotation: t.rotation || 0,
      x: t.x,
      y: t.y,
      width: Math.max(32, t.width || 96),
      height: Math.max(32, t.height || 76),
      verified_features: t.verified_features || [],
      optional_attributes: t.optional_attributes || [],
      active: t.active !== false,
      locked: Boolean(t.locked),
      notes: t.notes || "",
    };
  });

  const combinations: BuilderCombo[] = data.combinations.map((c) => ({
    id: c.id,
    client_id: c.id || uid("cmb"),
    label: c.label,
    effective_seats: c.effective_seats,
    member_labels: c.member_labels || [],
    verified_features: c.verified_features || [],
    optional_attributes: c.optional_attributes || [],
    approved: c.approved !== false,
  }));

  return {
    sections,
    tables,
    combinations,
    layout_metadata: {
      floors: Array.from(floorsSet),
      elements: Array.isArray(data.layout_metadata?.elements) ? data.layout_metadata.elements : [],
      section_bounds: data.layout_metadata?.section_bounds || {},
      background_image: data.layout_metadata?.background_image || null,
    },
  };
}

export const SECTION_COLORS = [
  "#0F766E",
  "#1D4ED8",
  "#7C3AED",
  "#B45309",
  "#15803D",
  "#BE123C",
];

function rectsOverlap(
  a: { x: number; y: number; width: number; height: number },
  b: { x: number; y: number; width: number; height: number },
  gap = 0
): boolean {
  return (
    a.x - gap < b.x + b.width &&
    a.x + a.width + gap > b.x &&
    a.y - gap < b.y + b.height &&
    a.y + a.height + gap > b.y
  );
}

export function validateBuilderDocument(
  doc: BuilderDocument,
  protectedTableIds: Set<string>,
  occupiedTableIds: Set<string>
): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  const secCodes = new Set(doc.sections.map((s) => s.code.toUpperCase()));
  const seenLabels = new Map<string, BuilderTable>();

  if (doc.sections.length === 0) {
    issues.push({
      id: "no-sections",
      severity: "error",
      message: "At least one section is required.",
      targetType: "global",
    });
  }

  for (const t of doc.tables) {
    const key = t.label.trim().toUpperCase();
    if (!key) {
      issues.push({
        id: `empty-lbl-${t.client_id}`,
        severity: "error",
        message: "A table is missing its display label.",
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    } else if (seenLabels.has(key)) {
      issues.push({
        id: `dup-lbl-${t.client_id}`,
        severity: "error",
        message: `Duplicate table label "${key}".`,
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    } else {
      seenLabels.set(key, t);
    }

    if (t.seats < 1 || t.seats > 40) {
      issues.push({
        id: `seats-${t.client_id}`,
        severity: "error",
        message: `${t.label} must have between 1 and 40 seats.`,
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    }
    if (t.min_party_size < 1 || t.min_party_size > t.seats) {
      issues.push({
        id: `minparty-${t.client_id}`,
        severity: "error",
        message: `${t.label} minimum party size must be 1–${t.seats}.`,
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    }
    if (!secCodes.has(t.section_code.toUpperCase())) {
      issues.push({
        id: `sec-${t.client_id}`,
        severity: "error",
        message: `${t.label} references an unknown section (${t.section_code}).`,
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    }
    if (t.x < 0 || t.y < 0 || t.x > 5000 || t.y > 5000) {
      issues.push({
        id: `oob-${t.client_id}`,
        severity: "error",
        message: `${t.label} is outside canvas bounds (0–5000).`,
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    }
    if (t.physical_table_id && !t.active && occupiedTableIds.has(t.physical_table_id)) {
      issues.push({
        id: `occ-${t.client_id}`,
        severity: "error",
        message: `${t.label} is currently occupied and cannot be deactivated.`,
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    } else if (t.physical_table_id && !t.active && protectedTableIds.has(t.physical_table_id)) {
      issues.push({
        id: `prot-${t.client_id}`,
        severity: "error",
        message: `${t.label} has active/future commitments and cannot be removed.`,
        targetType: "table",
        targetId: t.client_id,
        floorName: t.floor_name,
      });
    }
  }

  // Protected or occupied physical tables deleted from draft
  const presentPids = new Set(doc.tables.map((t) => t.physical_table_id).filter(Boolean) as string[]);
  for (const pid of protectedTableIds) {
    if (!presentPids.has(pid)) {
      issues.push({
        id: `removed-prot-${pid}`,
        severity: "error",
        message: "A table with protected reservations was removed from the draft.",
        targetType: "global",
      });
    }
  }
  for (const pid of occupiedTableIds) {
    if (!presentPids.has(pid)) {
      issues.push({
        id: `removed-occ-${pid}`,
        severity: "error",
        message: "An occupied table was removed from the draft.",
        targetType: "global",
      });
    }
  }

  // Combinations
  const byLabel = new Map(doc.tables.map((t) => [t.label.toUpperCase(), t]));
  for (const c of doc.combinations) {
    const members = c.member_labels.map((m) => m.toUpperCase());
    if (members.length < 2) {
      issues.push({
        id: `cmb-min-${c.client_id}`,
        severity: "error",
        message: `Combination ${c.label} needs at least 2 tables.`,
        targetType: "combo",
        targetId: c.client_id,
      });
      continue;
    }
    const resolved = members.map((m) => byLabel.get(m)).filter(Boolean) as BuilderTable[];
    if (resolved.length !== members.length) {
      issues.push({
        id: `cmb-miss-${c.client_id}`,
        severity: "error",
        message: `Combination ${c.label} references a missing table.`,
        targetType: "combo",
        targetId: c.client_id,
      });
      continue;
    }
    const floors = new Set(resolved.map((r) => r.floor_name));
    if (floors.size > 1) {
      issues.push({
        id: `cmb-flr-${c.client_id}`,
        severity: "warning",
        message: `Combination ${c.label} spans multiple floors.`,
        targetType: "combo",
        targetId: c.client_id,
      });
    } else if (resolved.length >= 2) {
      const a = resolved[0];
      const b = resolved[1];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (dist > 260) {
        issues.push({
          id: `cmb-dist-${c.client_id}`,
          severity: "warning",
          message: `Combination ${c.label} tables are physically far apart (${Math.round(dist)}px).`,
          targetType: "combo",
          targetId: c.client_id,
          floorName: a.floor_name,
        });
      }
    }
  }

  // Overlap & spacing warnings (per floor, capped to keep list readable on 100+ tables)
  const activeTables = doc.tables.filter((t) => t.active);
  let overlapWarnings = 0;
  let closeWarnings = 0;
  for (let i = 0; i < activeTables.length; i++) {
    for (let j = i + 1; j < activeTables.length; j++) {
      const a = activeTables[i];
      const b = activeTables[j];
      if (a.floor_name !== b.floor_name) continue;
      if (rectsOverlap(a, b, 0)) {
        if (overlapWarnings < 8) {
          issues.push({
            id: `ov-${a.client_id}-${b.client_id}`,
            severity: "warning",
            message: `${a.label} overlaps ${b.label}.`,
            targetType: "table",
            targetId: a.client_id,
            floorName: a.floor_name,
          });
        }
        overlapWarnings++;
      } else if (rectsOverlap(a, b, 10) && closeWarnings < 5) {
        issues.push({
          id: `cl-${a.client_id}-${b.client_id}`,
          severity: "warning",
          message: `${a.label} is placed very close to ${b.label}.`,
          targetType: "table",
          targetId: a.client_id,
          floorName: a.floor_name,
        });
        closeWarnings++;
      }
    }
  }

  // Entrance & accessibility warnings
  const hasEntrance = doc.layout_metadata.elements.some(
    (el) => el.kind === "entrance" || el.kind === "step_free_entrance"
  );
  if (!hasEntrance && activeTables.length > 0) {
    issues.push({
      id: "warn-no-entrance",
      severity: "warning",
      message: "No entrance marker placed yet (recommended for orientation).",
      targetType: "global",
    });
  }
  const hasStepFree = activeTables.some((t) => t.verified_features.includes("step_free"));
  if (!hasStepFree && activeTables.length > 0) {
    issues.push({
      id: "warn-verify-access",
      severity: "warning",
      message: "Verify physical accessibility directly before marking tables step-free. Drawings do not confirm legal compliance.",
      targetType: "global",
    });
  }

  return issues;
}

export interface TemplateDef {
  id: string;
  name: string;
  subtitle: string;
  tableCount: number;
  build: () => BuilderDocument;
}

function buildGridTemplate(
  count: number,
  sectionsSpec: Array<{ code: string; name: string; floor: string; color: string; seats: number; shape: TableShape }>,
  prefix = "N"
): BuilderDocument {
  const sections: BuilderSection[] = sectionsSpec.map((s) => ({
    code: s.code,
    name: s.name,
    floor_name: s.floor,
    color: s.color,
    min_coverage: 1,
    unavailable: false,
  }));
  const floors = Array.from(new Set(sectionsSpec.map((s) => s.floor)));
  const tables: BuilderTable[] = [];
  const perFloorCount = new Map<string, number>();

  for (let i = 0; i < count; i++) {
    const sec = sectionsSpec[i % sectionsSpec.length];
    const floorIdx = perFloorCount.get(sec.floor) || 0;
    perFloorCount.set(sec.floor, floorIdx + 1);
    const cols = 6;
    const col = floorIdx % cols;
    const row = Math.floor(floorIdx / cols);
    const w = sec.shape === "rect" ? 112 : sec.shape === "circle" ? 80 : 84;
    const h = sec.shape === "rect" ? 72 : 76;
    tables.push({
      client_id: uid("tpl-t"),
      is_new: true,
      label: `${prefix}${i + 1}`,
      section_code: sec.code,
      floor_name: sec.floor,
      seats: sec.seats,
      min_party_size: sec.seats >= 6 ? 2 : 1,
      shape: sec.shape,
      rotation: 0,
      x: 60 + col * 140,
      y: 100 + row * 116,
      width: w,
      height: h,
      verified_features: i % 5 === 0 ? ["step_free"] : [],
      optional_attributes: sec.code === "ROOF" ? ["rooftop"] : ["indoor"],
      active: true,
      locked: false,
      notes: "",
    });
  }

  const elements: BuilderElement[] = [
    {
      id: uid("el"),
      category: "structural",
      kind: "entrance",
      label: "Entrance",
      floor_name: floors[0],
      x: 420,
      y: 20,
      width: 100,
      height: 30,
      rotation: 0,
      layer_order: 1,
      locked: false,
    },
    {
      id: uid("el"),
      category: "restaurant",
      kind: "reception",
      label: "Reception",
      floor_name: floors[0],
      x: 280,
      y: 20,
      width: 100,
      height: 44,
      rotation: 0,
      layer_order: 1,
      locked: false,
    },
  ];

  return {
    sections,
    tables,
    combinations: [],
    layout_metadata: { floors, elements, section_bounds: {}, background_image: null },
  };
}

export const STARTER_TEMPLATES: TemplateDef[] = [
  {
    id: "compact_cafe",
    name: "Compact Cafe",
    subtitle: "12 tables · indoor + window",
    tableCount: 12,
    build: () =>
      buildGridTemplate(12, [
        { code: "CAFE", name: "Main Cafe", floor: "Ground Floor", color: "#0F766E", seats: 2, shape: "circle" },
        { code: "WIN", name: "Window Bar", floor: "Ground Floor", color: "#1D4ED8", seats: 4, shape: "square" },
      ], "C"),
  },
  {
    id: "casual_dining",
    name: "Casual Dining",
    subtitle: "25 tables · booths & four-tops",
    tableCount: 25,
    build: () =>
      buildGridTemplate(25, [
        { code: "MAIN", name: "Main Dining", floor: "Ground Floor", color: "#0F766E", seats: 4, shape: "square" },
        { code: "BOOTH", name: "Booths", floor: "Ground Floor", color: "#7C3AED", seats: 4, shape: "booth" },
      ], "D"),
  },
  {
    id: "premium_restaurant",
    name: "Premium Restaurant",
    subtitle: "40 tables · 3 dining zones",
    tableCount: 40,
    build: () =>
      buildGridTemplate(40, [
        { code: "MAIN", name: "Main Hall", floor: "Ground Floor", color: "#0F766E", seats: 4, shape: "rect" },
        { code: "LOUNGE", name: "Lounge", floor: "Ground Floor", color: "#1D4ED8", seats: 2, shape: "circle" },
        { code: "PDR", name: "Private Dining", floor: "Ground Floor", color: "#7C3AED", seats: 6, shape: "rect" },
      ], "P"),
  },
  {
    id: "multi_section",
    name: "Multi-Section Restaurant",
    subtitle: "60 tables · 2 floors",
    tableCount: 60,
    build: () =>
      buildGridTemplate(60, [
        { code: "MAIN", name: "Ground Main", floor: "Ground Floor", color: "#0F766E", seats: 4, shape: "square" },
        { code: "BAR", name: "Bar Zone", floor: "Ground Floor", color: "#B45309", seats: 2, shape: "bar" },
        { code: "UPPER", name: "First Floor", floor: "First Floor", color: "#1D4ED8", seats: 4, shape: "rect" },
        { code: "TERR", name: "Terrace", floor: "First Floor", color: "#15803D", seats: 6, shape: "rect" },
      ], "M"),
  },
  {
    id: "rooftop_restaurant",
    name: "Rooftop Restaurant",
    subtitle: "20 tables · open-air deck",
    tableCount: 20,
    build: () =>
      buildGridTemplate(20, [
        { code: "ROOF", name: "Sky Deck", floor: "Rooftop", color: "#15803D", seats: 4, shape: "circle" },
        { code: "CAB", name: "Cabanas", floor: "Rooftop", color: "#7C3AED", seats: 6, shape: "booth" },
      ], "R"),
  },
  {
    id: "blank_canvas",
    name: "Blank Canvas",
    subtitle: "Empty starter layout",
    tableCount: 0,
    build: () => ({
      sections: [
        {
          code: "MAIN",
          name: "Main Dining",
          floor_name: "Ground Floor",
          color: "#0F766E",
          min_coverage: 1,
          unavailable: false,
        },
      ],
      tables: [],
      combinations: [],
      layout_metadata: {
        floors: ["Ground Floor"],
        elements: [],
        section_bounds: {},
        background_image: null,
      },
    }),
  },
];

export function generate100TablesAppend(doc: BuilderDocument, activeFloor: string): BuilderDocument {
  const defaultSec = doc.sections.find((s) => s.floor_name === activeFloor) || doc.sections[0];
  const existingLabels = new Set(doc.tables.map((t) => t.label.toUpperCase()));
  const floorTables = doc.tables.filter((t) => t.floor_name === activeFloor);
  const startY =
    floorTables.length > 0
      ? Math.max(...floorTables.map((t) => t.y + t.height)) + 48
      : 80;
  const baseIdx = doc.tables.length;
  const nextTables = [...doc.tables];
  let added = 0;
  let seq = 1;
  while (nextTables.length < 100 && added < 100) {
    const lbl = `B${seq}`;
    seq++;
    if (existingLabels.has(lbl)) continue;
    existingLabels.add(lbl);
    const idx = nextTables.length;
    const localIdx = idx - baseIdx;
    const col = localIdx % 10;
    const row = Math.floor(localIdx / 10);
    nextTables.push({
      client_id: uid("bench"),
      is_new: true,
      label: lbl,
      section_code: defaultSec.code,
      floor_name: activeFloor,
      seats: 4,
      min_party_size: 1,
      shape: idx % 3 === 0 ? "circle" : "square",
      rotation: 0,
      x: 40 + col * 110,
      y: startY + row * 96,
      width: 82,
      height: 68,
      verified_features: [],
      optional_attributes: [],
      active: true,
      locked: false,
      notes: "",
    });
    added++;
  }
  return { ...doc, tables: nextTables };
}
