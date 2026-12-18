export interface ProposedToolCall {
  tool_name: string | null;
  arguments: Record<string, any>;
  raw_llm_response?: string;
}

export interface GroundedEvidenceSummary {
  tool_invoked: string;
  records_returned_count: number;
  source_record_ids: string[];
}

export interface GroundedResponse {
  explanation: string;
  evidence_summary: GroundedEvidenceSummary;
  is_grounded: boolean;
}

export interface GatewayToolTrace {
  step_index: number;
  tool_name: string;
  tool_parameters: Record<string, any>;
  policy_decision: 'PERMIT' | 'DENY';
  denial_reason?: string | null;
  execution_status: 'SUCCESS' | 'ERROR' | 'DENIED';
  records_returned_count: number;
  source_record_ids: string[];
  execution_time_ms: number;
  error_details?: string | null;
  status?: string; // alias for execution_status
}

export interface VisualizationAction {
  action: 'HIGHLIGHT_ASSETS' | 'FOCUS_LOCALITY' | 'SHOW_TOPOLOGY_PATH' | 'HIGHLIGHT_AFFECTED_ASSETS' | 'SHOW_COMPARISON_CHART' | 'SHOW_ASSET_DISTRIBUTION';
  area_name?: string;
  affected_area_names?: string[];
  asset_ids?: string[];
  asset_type?: 'transformer' | 'pole' | 'feeder' | 'substation' | 'all';
  parent_transformer_id?: string;
  network_path?: Record<string, any>;
  status_styling?: Record<string, 'OUTAGE_ACTIVE' | 'CONFLICT_AMBER' | 'IN_SERVICE' | 'HIGHLIGHT_CYAN' | string>;
  status_map?: Record<string, string>;
  status_filter?: string;
  chart_data?: {
    type: 'bar' | 'pie';
    title: string;
    labels: string[];
    series: number[];
  };
  breakdown?: Record<string, { active: number; restored: number; total: number }>;
}

export type WorkspaceSyncStatus =
  | 'APPLIED'
  | 'NOT_REQUIRED'
  | 'CLARIFICATION_REQUIRED'
  | 'DENIED'
  | 'FAILED';

export type WorkspaceActionType =
  | 'NAVIGATE_TO_FEATURE'
  | 'APPLY_FILTERS'
  | 'SEARCH_ENTITY'
  | 'SELECT_ENTITY'
  | 'OPEN_DETAILS'
  | 'SELECT_TABLE_ROW'
  | 'SYNC_TABLE_RESULTS'
  | 'SYNC_DASHBOARD_METRICS'
  | 'SYNC_CHART_DATA'
  | 'SYNC_GIS_VIEW'
  | 'HIGHLIGHT_ASSETS'
  | 'SYNC_TOPOLOGY_VIEW'
  | 'SYNC_AUDIT_FILTERS'
  | 'SYNC_PERMISSION_VIEW'
  | 'SYNC_PROVENANCE_VIEW'
  | 'REFRESH_WORKSPACE'
  | 'CLEAR_RELEVANT_FILTERS'
  | 'NONE'
  // Legacy aliases retained strictly for test-fixture backward compatibility:
  | 'SYNC_CONSUMER_DIRECTORY'
  | 'SELECT_CONSUMER_LOOKUP'
  | 'SYNC_COMPLAINT_LIST'
  | 'SELECT_WORK_ORDER'
  | 'REFRESH_DASHBOARD';

export interface WorkspaceAction {
  profile?: string | null;
  action_type: WorkspaceActionType;
  target_tab?: string | null;
  feature_id?: string | null;
  destination_label?: string | null;
  entity_type?: string | null;
  entity_ids?: string[];
  selected_id?: string | null;
  filters?: Record<string, any>;
  division_scope?: string | null;
  locality_scope?: string | null;
  result_payload?: Record<string, any> | null;
  follow_up_actions?: WorkspaceAction[];
  outcome_expectation:
    | 'APPLY'
    | 'NOT_REQUIRED'
    | 'CLARIFICATION_REQUIRED'
    | 'DENIED'
    | 'FAILED';
  authorization_decision?: 'PERMIT' | 'DENY' | null;
  execution_status?: string | null;
  reason?: string | null;
}

export interface WorkspaceActionResult {
  status: WorkspaceSyncStatus;
  action_type: WorkspaceAction['action_type'];
  target_tab?: string | null;
  summary: string;
  applied_filters?: Record<string, any>;
  selected_id?: string | null;
  entity_ids?: string[];
}

export interface GatewayQueryResponse {
  request_id: string;
  user_query: string;
  resolved_intent: string | null;
  policy_decision: 'PERMIT' | 'DENY' | string;
  explanation: string;
  evidence?: any;
  execution_time_ms: number;
  trace_id?: string | null;
  // Enhanced Structured Contract (Priority 1):
  summary?: string;
  operational_status?: string;
  indicators?: Record<string, any>;
  alerts?: Array<{ code: string; description: string; affected_count: number; severity: string }>;
  network_context?: Record<string, any>;
  provenance?: Record<string, any>;
  execution_trace?: Record<string, any>;
  visualization?: VisualizationAction;
  workspace_action?: WorkspaceAction | null;
  // Synthetic client-side convenience accessors:
  answer?: string; // alias for explanation
  tools_used?: string[];
  grounded?: boolean;
  detected_conflicts?: Array<{ type: string; description: string; [key: string]: any }>;
  raw_tool_data?: any;
  grounded_response?: GroundedResponse;
  tool_traces?: GatewayToolTrace[];
  overall_status?: 'SUCCESS' | 'FAILED' | 'DENIED' | string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: string;
  response?: GatewayQueryResponse;
  workspace_action_result?: WorkspaceActionResult;
}

export interface DiscussedEntity {
  type: string;
  id: string;
}

export interface WorkspaceSnapshot {
  active_tab: string;
  role?: string;
  division_scope?: string;
  selected_division?: string;
  selected_area?: string;
  loading?: boolean;
  error?: string | null;
  displayed_count?: number;
  total_count?: number;
  baseline_total?: number;
  connected_count?: number;
  pending_count?: number;
  page?: number;
  filters?: Record<string, any>;
  metrics?: Record<string, any> | null;
  synced_chart?: {
    title: string;
    labels: string[];
    series: number[];
  } | null;
  selected_schema?: string | null;
  schemas?: Array<{ schema_name: string; tables_count: number; total_records: number }>;
  total_records?: number;
  governance_sync?: Record<string, any> | null;
  map_assets_count?: number;
  map_boundaries_count?: number;
  map_transformers_count?: number;
  map_feeders_count?: number;
  map_substations_count?: number;
  map_poles_count?: number;
  highlighted_count?: number;
  selected_asset_id?: string | null;
  outage_status_filter?: string;
  visible_asset_ids?: string[];
  excluded_non_active_count?: number;
  operational_summary?: Record<string, any> | null;
  overview_metrics?: Record<string, any> | null;
  summary_counts?: Record<string, any> | null;
  selected_work_order_id?: string | null;
  topology_mode?: string;
  view_mode?: string;
  search_id?: string;
  loaded_entity_id?: string | null;
  loaded_entity_type?: string | null;
  topology_status?: string | null;
  topology_counts?: Record<string, any> | null;
  status_counts?: Record<string, number> | null;
  selected_request_id?: string | null;
  selected_audit_summary?: Record<string, any> | null;
  policy_counts?: Record<string, number> | null;
  selected_consumer?: Record<string, any> | null;
  selected_consumer_id?: string | null;
  selected_complaint_id?: string | null;
  search_query?: string;
  visible_row_ids?: string[];
  visible_rows?: Array<Record<string, any>>;
  active_legend?: Array<{
    color: string;
    label: string;
    category: string;
    active_count?: number;
  }>;
}

export interface WorkspaceContext {
  role?: string;
  division?: string;
  active_tab?: string;
  locality?: string;
  selected_asset_id?: string | null;
  selected_asset_type?: string;
  last_area_name?: string;
  last_asset_id?: string;
  last_discussed_entities?: DiscussedEntity[];
  recent_tool_names?: string[];
  active_filters?: Record<string, any>;
  selected_consumer_id?: string | null;
  candidate_consumer_ids?: string[];
  candidate_entities?: Array<{ entity_type: string; id: string }>;
  rejected_entity_ids?: string[];
  consumer_search?: string;
  selected_work_order_id?: string | null;
  selected_complaint_id?: string | null;
  selected_audit_request_id?: string | null;
  last_denied_context?: {
    request_id?: string | null;
    query?: string;
    policy_decision?: string;
    denial_reason?: string;
    resolved_intent?: string | null;
  } | null;
  workspace_snapshot?: WorkspaceSnapshot;
  recent_messages?: Array<{
    role: string;
    content: string;
    resolved_intent?: string | null;
    policy_decision?: string | null;
    denial_reason?: string | null;
    workspace_action_status?: string | null;
  }>;
}
