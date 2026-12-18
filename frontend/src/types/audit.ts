export interface AuditLogSummary {
  request_id: string;
  session_id?: string | null;
  user_id: string;
  user_role: string;
  division_scope: string;
  raw_user_query: string;
  resolved_intent?: string | null;
  overall_policy_decision: 'PERMIT' | 'DENY';
  denial_reason?: string | null;
  overall_status: 'SUCCESS' | 'FAILED' | 'DENIED';
  total_execution_time_ms: number;
  error_summary?: string | null;
  retrieved_at: string;
}

export interface ToolTraceSummary {
  trace_id: string;
  request_id: string;
  step_index: number;
  tool_name: string;
  tool_parameters: Record<string, any>;
  tool_policy_decision: 'PERMIT' | 'DENY';
  denial_reason?: string | null;
  execution_status: 'SUCCESS' | 'ERROR' | 'DENIED';
  records_returned_count: number;
  source_record_ids: string[];
  execution_time_ms: number;
  error_details?: string | null;
  executed_at: string;
}

export interface AuditDetailResponse {
  parent: AuditLogSummary;
  traces: ToolTraceSummary[];
}

export interface PaginatedAuditLogsResponse {
  total: number;
  items: AuditLogSummary[];
  limit: number;
  offset: number;
}
