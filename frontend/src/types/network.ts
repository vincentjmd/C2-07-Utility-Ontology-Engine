export type TopologyStatus =
  | 'CONNECTED'
  | 'GAP_NO_SERVICE_CONNECTION'
  | 'GAP_PENDING_POLE'
  | 'GAP_UNRESOLVED_POLE'
  | 'GAP_MISSING_PARENT';

export interface SubstationNode {
  substation_id: string;
  substation_name: string;
  division_id: string;
  area_id: string;
  status: string;
  voltage_kv: number;
  capacity_mva: number;
  latitude?: number | null;
  longitude?: number | null;
  source_updated_at: string;
}

export interface FeederNode {
  feeder_id: string;
  substation_id: string;
  division_id: string;
  feeder_name: string;
  status: string;
  operating_voltage_kv: number;
  max_capacity_amps: number;
  source_updated_at: string;
}

export interface TransformerNode {
  transformer_id: string;
  feeder_id: string;
  transformer_code: string;
  division_id: string;
  area_id: string;
  status: string;
  capacity_kva: number;
  latitude?: number | null;
  longitude?: number | null;
  source_updated_at: string;
}

export interface PoleNode {
  pole_id: string;
  transformer_id?: string | null;
  division_id: string;
  pole_code: string;
  pole_type: string;
  status: string;
  mapping_status: string;
  latitude?: number | null;
  longitude?: number | null;
  source_updated_at: string;
}

export interface ServiceConnectionNode {
  connection_id: string;
  customer_id: string;
  pole_id?: string | null;
  division_id: string;
  connection_status: string;
  meter_number: string;
  phase_type: string;
  source_updated_at: string;
}

export interface ConsumerNode {
  customer_id: string;
  customer_name?: string | null;
  division_id: string;
  account_status: string;
  consumer_category?: string | null;
  sanctioned_load_kw?: number | null;
  billing_address?: string | null;
  contact_phone_mask?: string | null;
  source_updated_at: string;
}

export interface ConsumerUpstreamHierarchyResponse {
  customer_id: string;
  division_id: string;
  topology_status: TopologyStatus;
  missing_parent_entity?: string | null;
  gap_reason?: string | null;
  consumer: ConsumerNode;
  service_connection?: ServiceConnectionNode | null;
  pole?: PoleNode | null;
  transformer?: TransformerNode | null;
  feeder?: FeederNode | null;
  substation?: SubstationNode | null;
  path_summary: string[];
  retrieved_at: string;
}

export interface PoleTreeNode {
  pole: PoleNode;
  connected_consumer_count: number;
  consumers?: ConsumerNode[];
}

export interface TransformerTreeNode {
  transformer: TransformerNode;
  poles: PoleTreeNode[];
  total_pole_count: number;
  total_consumer_count: number;
}

export interface FeederTreeNode {
  feeder: FeederNode;
  transformers: TransformerTreeNode[];
  total_transformer_count: number;
  total_pole_count: number;
  total_consumer_count: number;
}

export interface FeederDownstreamTreeResponse {
  feeder: FeederNode;
  upstream_substation?: SubstationNode | null;
  transformers: TransformerTreeNode[];
  total_transformers: number;
  total_poles: number;
  total_consumers: number;
  retrieved_at: string;
}

export interface TransformerHierarchyResponse {
  transformer: TransformerNode;
  upstream_feeder?: FeederNode | null;
  upstream_substation?: SubstationNode | null;
  poles: PoleTreeNode[];
  total_poles: number;
  total_consumers: number;
  retrieved_at: string;
}

export interface SubstationDownstreamTreeResponse {
  substation: SubstationNode;
  feeders: FeederTreeNode[];
  total_feeders: number;
  total_transformers: number;
  total_poles: number;
  total_consumers: number;
  retrieved_at: string;
}

export interface ConsumerDirectoryItem {
  customer_id: string;
  customer_name: string;
  division_id: string;
  account_status: string;
  consumer_category: string;
  sanctioned_load_kw: number;
  billing_address: string;
  contact_phone_mask?: string | null;
  connection_id?: string | null;
  meter_number?: string | null;
  connection_status?: string | null;
  phase_type?: string | null;
  pole_id?: string | null;
  pole_type?: string | null;
  transformer_id?: string | null;
  feeder_id?: string | null;
  substation_id?: string | null;
  locality: string;
  supply_status: string;
  active_outage_id?: string | null;
  active_outage_status?: string | null;
  active_outage_cause?: string | null;
}

export interface ConsumerDirectoryResponse {
  items: ConsumerDirectoryItem[];
  total: number;
  limit: number;
  offset: number;
  division_scope: string;
  total_accounts: number;
  connected_count: number;
  pending_count: number;
}

export interface ConsumerComplaintItem {
  complaint_id: string;
  customer_id: string;
  division_id: string;
  related_outage_id?: string | null;
  category: string;
  status: string;
  complaint_text: string;
  complaint_created_at: string;
  complaint_updated_at?: string | null;
}
