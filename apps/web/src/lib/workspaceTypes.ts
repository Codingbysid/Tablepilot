export type StaffRole = "owner" | "manager" | "host" | "captain" | "server" | "cleaner";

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
  visit_id?: string | null;
  id: string;
  party_size: number;
  meal_stage: string;
  seated_at: string;
  stage_updated_at?: string;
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
  quoted_wait_low_minutes?: number | null;
  quoted_wait_high_minutes?: number | null;
  quoted_at?: string | null;
  current_status?: string;
  queue_rank?: number | null;
  priority_class?: string;
  priority_explanation?: string;
  recommended_table_labels?: string[];
  estimate_status: string;
  explanation: string | null;
  reason_codes: string[];
  skip_count: number;
  skip_reasons?: string[];
  review_reason: string | null;
  version: number;
  offer: FloorQueueOffer | null;
  decision?: {
    status: string;
    plain_language_summary: string;
    valid_until: string;
    quoted_wait?: { low_minutes: number | null; high_minutes: number | null };
  };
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

export interface DisplacedParty {
  queue_entry_id: string;
  reference_code: string;
  guest_display_name: string;
  party_size: number;
  joined_at: string;
}

export interface PriorityViolationState {
  action: string;
  payload: Record<string, unknown>;
  ifMatch?: number;
  tableLabels: string[];
  displacedParties: DisplacedParty[];
  message: string;
  onSuccess?: () => void;
}

export function canOverrideQueuePriority(role?: StaffRole): boolean {
  return role === "manager" || role === "owner" || role === "captain";
}

export type PilotMode = "DEMO" | "SHADOW" | "ASSISTED" | "LIVE";

export interface ReassignmentProposal {
  id: string;
  input_revision: number;
  trigger_booking_id: string;
  booking_versions: Record<string, number>;
  proposed_moves: {
    booking_id: string;
    reference_code: string;
    guest_display_name: string;
    party_size: number;
    from_table_ids: string[];
    from_labels: string[];
    to_table_ids: string[];
    to_labels: string[];
    combination_id: string | null;
  }[];
  affected_queue_ids: string[];
  delay_before_minutes: number;
  delay_after_minutes: number;
  estimated_delay_reduction_minutes: number;
  evidence_mode: "DETERMINISTIC_RULES" | "EMPIRICAL_SURVIVAL";
  risk_level: "WATCH" | "AT_RISK" | "CRITICAL" | "BLOCKED";
  explanation: string;
  required_role: StaffRole;
  status: string;
  expires_at: string;
}

export interface BookingRiskAssessment {
  booking_id: string;
  reference_code: string;
  guest_display_name: string;
  party_size: number;
  status: string;
  scheduled_start_utc: string;
  scheduled_label: string;
  assigned_table_ids: string[];
  assigned_labels: string[];
  assigned_table_risk: string;
  fulfilment_risk: string;
  risk_level: "SAFE" | "WATCH" | "AT_RISK" | "CRITICAL" | "BLOCKED" | "INSUFFICIENT_DATA";
  expected_delay_minutes: number;
  worst_case_delay_minutes: number;
  assigned_median_ready_label: string | null;
  has_feasible_alternative: boolean;
  evidence_mode: "DETERMINISTIC_RULES" | "EMPIRICAL_SURVIVAL";
  sample_size: number;
  explanation: string;
  version: number;
}

export interface SmartAlert {
  alert_key: string;
  category: string;
  severity: string;
  title: string;
  message: string;
  entity_type: string;
  entity_id: string;
  condition_active: boolean;
  state: "OPEN" | "ACKNOWLEDGED" | "SNOOZED" | "RESOLVED";
  assigned_to_user_id: string | null;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  snoozed_until_utc: string | null;
  is_snoozed: boolean;
  note: string | null;
}

export interface CommandCentreData {
  outlet_id: string;
  as_of_utc: string;
  revision: number;
  pilot_mode: PilotMode;
  is_synthetic: boolean;
  early_checkin_minutes: number;
  late_grace_minutes: number;
  risk_assessments: BookingRiskAssessment[];
  recommendations: ReassignmentProposal[];
  alerts: SmartAlert[];
  priority_buckets: {
    needs_action: Record<string, unknown>[];
    arrived_and_waiting: Record<string, unknown>[];
    at_risk: Record<string, unknown>[];
    arriving_soon: Record<string, unknown>[];
    waiting_walkins: Record<string, unknown>[];
  };
  end_of_service: {
    ready_to_close: boolean;
    counts: Record<string, number>;
  };
}

export interface FloorSnapshot {
  outlet: {
    id: string;
    code: string;
    slug: string;
    name: string;
    timezone: string;
    sales_paused: boolean;
    pilot_mode?: PilotMode;
    is_synthetic?: boolean;
  };
  policy?: {
    late_grace_minutes: number;
    early_checkin_minutes?: number;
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
  decision?: {
    status: string;
    plain_language_summary: string;
    valid_until: string;
    quoted_wait?: { low_minutes: number | null; high_minutes: number | null; quoted_at: string | null };
    alternatives?: Array<{ labels: string[]; explanation: string }>;
    rejected?: Array<{ label: string; explanation: string }>;
    priority_explanation?: string;
  } | null;
  valid_until?: string | null;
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
    NEWLY_SEATED: "Newly seated",
    MENU_PROVIDED: "Menu provided",
    ORDERING: "Ordering",
    ORDER_TAKEN: "Order taken",
    STARTERS_SERVED: "Starters served",
    DINING: "Dining",
    MAIN_SERVED: "Main course served",
    DESSERT: "Dessert",
    DESSERT_SERVED: "Dessert served",
    BILL_REQUESTED: "Bill requested",
    PAYMENT: "Paying",
    PAYMENT_COMPLETED: "Payment completed",
    FINISHING: "Finishing",
    CLEANING: "Cleaning",
  };
  return map[stage] || stage.replaceAll("_", " ");
}

export interface ServiceTask {
  id: string;
  outlet_id: string;
  section_code: string;
  table_id: string | null;
  table_label: string | null;
  session_id: string | null;
  visit_id: string | null;
  task_type: string;
  title: string;
  notes: string | null;
  priority: "LOW" | "NORMAL" | "HIGH" | "URGENT";
  status: "OPEN" | "ACKNOWLEDGED" | "IN_PROGRESS" | "COMPLETED" | "CANCELLED" | "ESCALATED";
  assigned_to_user_id: string | null;
  assigned_to_name: string | null;
  created_by: string;
  due_at_utc: string | null;
  completed_at_utc: string | null;
  completed_by: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface RosterEntry {
  id: string;
  staff_user_id: string;
  staff_name: string;
  section_code: string;
  role: string;
  status: "ON_SHIFT" | "TEMPORARY_SUPPORT" | "UNAVAILABLE" | "OFF_SHIFT";
  eligible_donor: boolean;
  is_temporary_support: boolean;
  reassigned_from_section: string | null;
  active: boolean;
  version: number;
}

export interface SectionCoordinationCard {
  section_code: string;
  section_name: string;
  active: boolean;
  min_coverage: number;
  active_tables: number;
  seated_covers: number;
  newly_seated: number;
  awaiting_orders: number;
  awaiting_payment: number;
  cleaning_backlog: number;
  upcoming_reservations: number;
  workload_points: number;
  assigned_servers: number;
  required_servers: number;
  projected_assigned: number;
  status_indicator: "GREEN" | "AMBER" | "RED" | "GREY";
  assigned_staff: RosterEntry[];
}

export interface StaffCoordinationSnapshot {
  outlet_code: string;
  service_date: string;
  shift_name: string;
  revision: number;
  points_per_server: number;
  sections: SectionCoordinationCard[];
  roster: RosterEntry[];
  proposed_moves: Array<{
    from_section: string;
    to_section: string;
    count: number;
    reason: string;
  }>;
  uncovered_positions: Array<{
    section_code: string;
    uncovered_count: number;
    reason: string;
    reason_label?: string;
  }>;
  total_uncovered: number;
  unassigned_future_demand: number;
  decisions: Array<{
    id: string;
    decision: string;
    reason: string;
    decided_by: string;
    decided_at: string | null;
  }>;
}

export function canAccessNav(role: StaffRole, route: string): boolean {
  if (role === "server" || role === "cleaner") {
    return route === "server";
  }
  if (role === "host" || role === "captain") {
    return route === "floor" || route === "reservations" || route === "waitlist";
  }
  return ["floor", "reservations", "waitlist", "server", "editor", "staff", "owner", "integrations"].includes(route);
}

export function defaultRouteForRole(role: StaffRole, outletId: string): string {
  if (role === "server" || role === "cleaner") return `/staff/${outletId}/server`;
  if (role === "owner") return `/staff/${outletId}/owner`;
  return `/staff/${outletId}/floor`;
}
