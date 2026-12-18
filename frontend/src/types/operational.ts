export interface ConflictRecord {
  conflict_code: string;
  severity: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';
  description: string;
  affected_source_record_ids: string[];
  source_systems_involved: string[];
  verification_required: boolean;
}

export interface ConsumerSummary {
  customer_id: string;
  customer_name?: string | null;
  division_id: string;
  account_status: string;
  consumer_category?: string | null;
  sanctioned_load_kw?: number | null;
  billing_address?: string | null;
  contact_phone_mask?: string | null;
  source_updated_at?: string | null;
}

export interface ServiceConnectionSummary {
  connection_id: string;
  customer_id: string;
  pole_id?: string | null;
  division_id: string;
  connection_status: string;
  meter_number?: string | null;
  phase_type?: string | null;
  source_updated_at?: string | null;
}

export interface NetworkPathSummary {
  pole_id?: string | null;
  pole_code?: string | null;
  transformer_id?: string | null;
  transformer_code?: string | null;
  feeder_id?: string | null;
  feeder_name?: string | null;
  substation_id?: string | null;
  substation_name?: string | null;
  is_complete: boolean;
  gap_reason?: string | null;
}

export interface WorkOrderSummary {
  work_order_id: string;
  outage_id: string;
  division_id: string;
  status: string; // CREATED, ASSIGNED, EN_ROUTE, ON_SITE, COMPLETED
  restoration_status: string; // PENDING_INSPECTION, REPAIRING, TESTING, POWER_RESTORED
  assigned_crew_id: string;
  priority: string;
  source_updated_at?: string | null;
}

export interface ComplaintSummary {
  complaint_id: string;
  customer_id: string;
  division_id: string;
  related_outage_id?: string | null;
  category: string;
  status: string;
  complaint_text: string;
  complaint_created_at: string;
  complaint_updated_at: string;
}

export interface OutageSummary {
  outage_id: string;
  division_id: string;
  affected_transformer_id?: string | null;
  affected_feeder_id?: string | null;
  outage_scope: string;
  status: string; // ACTIVE, PARTIALLY_RESTORED, RESTORED, CANCELLED
  cause_code: string;
  outage_start_at: string;
  restoration_at?: string | null; // NULL if active or cancelled or unrecorded
  source_updated_at?: string | null;
  work_orders: WorkOrderSummary[];
}

export interface ConsumerOutageStatusResponse {
  customer: ConsumerSummary;
  service_connection?: ServiceConnectionSummary | null;
  network_path: NetworkPathSummary;
  has_active_outage: boolean;
  has_unresolved_discrepancy: boolean;
  active_outages_count: number;
  restored_outages_count: number;
  cancelled_outages_count: number;
  outages: OutageSummary[];
  complaints: ComplaintSummary[];
  detected_conflicts: ConflictRecord[];
  staleness_threshold_hours: number;
  retrieved_at: string;
}

export interface OutageDetailsResponse {
  outage_id: string;
  division_id: string;
  affected_transformer_id?: string | null;
  affected_transformer_code?: string | null;
  affected_feeder_id?: string | null;
  affected_feeder_name?: string | null;
  status: string;
  cause_code: string;
  outage_start_at: string;
  restoration_at?: string | null;
  source_updated_at?: string | null;
  work_orders: WorkOrderSummary[];
  linked_complaints_count: number;
  complaints: ComplaintSummary[];
  has_unresolved_discrepancy: boolean;
  detected_conflicts: ConflictRecord[];
  staleness_threshold_hours: number;
  retrieved_at: string;
}
