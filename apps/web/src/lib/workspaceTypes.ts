export type StaffRole = "owner" | "manager" | "host" | "server";

export type TableVisualState =
  | "AVAILABLE"
  | "OCCUPIED"
  | "RESERVED"
  | "CLEANING"
  | "OVERRUNNING"
  | "CLOSED";

export interface MemberOutlet {
  id: string;
  code: string;
  slug: string;
  name: string;
  role?: StaffRole;
  timezone?: string;
}

export interface StaffIdentity {
  user_id: string;
  display_name: string;
  role: StaffRole;
  section_scope: string | null;
  outlet_id: string;
  outlet_code: string;
  outlet_slug: string;
  outlet_name: string;
  organization_name?: string;
  demo_features_enabled?: boolean;
  member_outlets?: MemberOutlet[];
}

export interface FloorSection {
  id: string;
  code: string;
  name: string;
  min_coverage: number;
  floor_name?: string;
  color?: string;
  unavailable?: boolean;
}

export interface FloorTableSession {
  id: string;
  party_size: number;
  meal_stage: string;
  seated_at: string;
  elapsed_minutes: number | null;
  expected_ready_low_utc: string | null;
  expected_ready_utc: string | null;
  expected_ready_high_utc: string | null;
  overrun_flagged: boolean;
  departed_at?: string | null;
  service_notes: string | null;
  notes_acknowledged: boolean;
  version: number;
}

export interface FloorTableCommitment {
  owner_type: string;
  owner_id?: string;
  reference_code: string | null;
  guest_display_name: string | null;
  party_size: number | null;
  required_features?: string[];
  start_utc?: string;
  end_utc?: string;
  local_start_label: string;
}

export interface FloorTable {
  id: string;
  label: string;
  section_code: string;
  section_name: string;
  seats: number;
  min_party_size?: number;
  shape?: string;
  rotation?: number;
  floor_name?: string;
  locked?: boolean;
  x: number;
  y: number;
  width: number;
  height: number;
  verified_features: string[];
  optional_attributes: string[];
  physical_state: "READY" | "OCCUPIED" | "CLEANING" | "CLOSED";
  status_label: string;
  upcoming_protect_label?: string | null;
  closure_reason?: string | null;
  session: FloorTableSession | null;
  next_commitment: FloorTableCommitment | null;
}

export interface FloorCombination {
  id: string;
  label: string;
  effective_seats: number;
  member_table_ids: string[];
  verified_features: string[];
  optional_attributes: string[];
  approved: boolean;
}

export interface FloorBooking {
  id: string;
  reference_code: string;
  source: string;
  party_size: number;
  status: string;
  scheduled_start_utc: string;
  scheduled_end_utc: string;
  local_time_label: string;
  required_features: string[];
  optional_preferences?: string[];
  service_notes?: string | null;
  notes_acknowledged?: boolean;
  guest_display_name: string;
  needs_staff_review: boolean;
  review_reason: string | null;
  checked_in_at?: string | null;
  late_minutes: number;
  assigned_table_ids?: string[];
  assigned_table_labels?: string[];
  version: number;
}

export interface FloorQueueOffer {
  id: string;
  status: string;
  expires_at: string;
  acknowledged_at: string | null;
  table_ids: string[];
  table_labels?: string[];
}

export interface FloorQueue {
  id: string;
  reference_code: string;
  guest_display_name: string;
  party_size: number;
  state: string;
  joined_at: string;
  joined_local: string;
  elapsed_wait_minutes?: number;
  required_features?: string[];
  optional_preferences?: string[];
  service_notes?: string | null;
  wait_low_minutes: number | null;
  wait_high_minutes: number | null;
  estimate_status: string;
  explanation: string | null;
  reason_codes: string[];
  skip_count: number;
  skip_reasons?: string[];
  review_reason: string | null;
  version: number;
  offer: FloorQueueOffer | null;
}

export interface FloorAlert {
  type: string;
  severity: string;
  title?: string;
  message: string;
  recommended_action?: string;
  table_label?: string;
  booking_id?: string;
  queue_entry_id?: string;
  session_id?: string;
  commitment_id?: string;
}

export interface ShiftInfo {
  name: string;
  service_date: string;
  open_label: string;
  close_label: string;
  is_open: boolean;
}

export interface FloorSnapshot {
  outlet: {
    id: string;
    code: string;
    slug: string;
    name: string;
    timezone: string;
    sales_paused: boolean;
  };
  organization_name?: string;
  demo_features_enabled?: boolean;
  current_shift?: ShiftInfo;
  revision: number;
  as_of_utc: string;
  view_utc?: string;
  local_as_of: string;
  local_view: string;
  at_offset_minutes: number;
  read_only_forecast: boolean;
  actor_role: StaffRole;
  section_scope?: string | null;
  floor_version_number?: number;
  layout_metadata?: Record<string, unknown>;
  sections: FloorSection[];
  tables: FloorTable[];
  combinations: FloorCombination[];
  bookings: FloorBooking[];
  queue: FloorQueue[];
  alerts: FloorAlert[];
}

export interface TableGuidanceItem {
  table_id: string;
  label: string;
  seats: number;
  status: "COMPATIBLE" | "BLOCKED";
  plain_reason: string;
}

export interface Recommendation {
  outlet?: string;
  revision?: number;
  party_size?: number;
  has_active_target?: boolean;
  action: string;
  range_minutes: [number, number] | null;
  reasons: string[];
  explanation: string;
  plain_summary?: string;
  candidate_labels: string[];
  candidate_table_ids?: string[];
  compatible_table_ids?: string[];
  compatible_table_labels?: string[];
  table_guidance?: TableGuidanceItem[];
}

export type SelectedParty =
  | { kind: "booking"; item: FloorBooking }
  | { kind: "queue"; item: FloorQueue };

export function deriveTableVisualState(table: FloorTable): TableVisualState {
  if (table.physical_state === "CLOSED") return "CLOSED";
  if (table.physical_state === "CLEANING") return "CLEANING";
  if (table.physical_state === "OCCUPIED") {
    return table.session?.overrun_flagged ? "OVERRUNNING" : "OCCUPIED";
  }
  if (table.next_commitment) return "RESERVED";
  return "AVAILABLE";
}

export function formatSourceLabel(source: string): string {
  const map: Record<string, string> = {
    WEB: "Direct Web",
    PHONE: "Phone",
    WALK_IN: "Walk-in",
    WHATSAPP: "WhatsApp",
    SWIGGY_DINEOUT: "Swiggy Dineout",
    ZOMATO: "Zomato",
    DISTRICT: "District",
    EXTERNAL: "Partner",
  };
  return map[source.toUpperCase()] || source.replaceAll("_", " ");
}

export function formatFeatureLabel(feature: string): string {
  const map: Record<string, string> = {
    step_free: "Step-free",
    window: "Window",
    rooftop: "Rooftop",
    indoor: "Indoor",
    outdoor: "Outdoor",
    booth: "Booth",
    private: "Private",
    high_chair: "High chair",
    quiet: "Quiet",
    large_group: "Large group",
  };
  return map[feature.toLowerCase()] || feature.replaceAll("_", " ");
}

export function formatStageLabel(stage: string): string {
  const map: Record<string, string> = {
    NEWLY_SEATED: "Seated",
    ORDERING: "Ordering",
    DINING: "Dining",
    DESSERT: "Dessert",
    PAYMENT: "Paying",
    FINISHING: "Finishing",
    CLEANING: "Cleaning",
  };
  return map[stage] || stage.replaceAll("_", " ");
}

export function canAccessNav(role: StaffRole, route: string): boolean {
  if (role === "server") {
    return route === "server";
  }
  if (role === "host") {
    return route === "floor" || route === "reservations" || route === "waitlist";
  }
  if (role === "manager") {
    return ["floor", "reservations", "waitlist", "server", "editor", "staff", "owner"].includes(route);
  }
  return ["floor", "reservations", "waitlist", "server", "editor", "staff", "owner"].includes(route);
}

export function defaultRouteForRole(role: StaffRole, outletId: string): string {
  if (role === "server") return `/staff/${outletId}/server`;
  if (role === "owner") return `/staff/${outletId}/owner`;
  return `/staff/${outletId}/floor`;
}
