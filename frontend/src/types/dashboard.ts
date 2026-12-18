export interface GridInventoryMetrics {
  substations_count: number;
  feeders_count: number;
  transformers_count: number;
  poles_count: number;
  in_line_poles_count: number;
  tap_off_poles_count: number;
  consumers_count: number;
  connections_count: number;
}

export interface OperationalStatusMetrics {
  active_outages: number;
  restored_outages: number;
  total_outages: number;
  open_work_orders: number;
  completed_work_orders: number;
  total_work_orders: number;
  active_complaints: number;
  total_complaints: number;
  conflicts_detected: number;
}

export interface ReliabilityIndices {
  saifi: number;
  saidi: number;
  caidi: number;
  is_synthetic_demonstration: boolean;
  demonstration_disclosure: string;
}

export interface ConsumerCategoryBreakdown {
  domestic: number;
  commercial: number;
  industrial: number;
  agricultural: number;
}

export interface DashboardProvenanceMetadata {
  data_origin: string;
  is_live_telemetry: boolean;
  division_scope: string;
  retrieved_at: string;
  database_connected: boolean;
}

export interface DashboardMetricsResponse {
  division_scope: string;
  grid_inventory: GridInventoryMetrics;
  operational_status: OperationalStatusMetrics;
  reliability_indices: ReliabilityIndices;
  consumer_categories: ConsumerCategoryBreakdown;
  provenance: DashboardProvenanceMetadata;
}

export interface SchemaSourceHealth {
  schema_name: string;
  display_name: string;
  table_count: number;
  total_records: number;
  last_source_update: string | null;
  status: string;
}

export interface ProvenanceSourcesResponse {
  overall_status: string;
  database_connected: boolean;
  system_architecture_disclosure: string;
  schemas: SchemaSourceHealth[];
  retrieved_at: string;
}

export interface ConsumerIdRange {
  start_id: string;
  end_id: string;
  count: number;
}

export interface AssignedCoverageResponse {
  division_id: string;
  division_label: string;
  localities: string[];
  accessible_consumers_count: number;
  consumer_id_ranges: ConsumerIdRange[];
  additional_ranges_count: number;
  is_contiguous: boolean;
  has_sufficient_range_data: boolean;
  coverage_description: string;
  scope_explanation: string;
  retrieved_at: string;
}
