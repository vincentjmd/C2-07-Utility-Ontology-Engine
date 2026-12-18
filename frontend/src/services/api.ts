import { AuthSession, DemoProfileKey } from '../types/auth';
import { GatewayQueryResponse } from '../types/gateway';
import { GeoJSONFeatureCollection } from '../types/gis';
import { ConsumerOutageStatusResponse, OutageDetailsResponse } from '../types/operational';
import {
  ConsumerUpstreamHierarchyResponse,
  FeederDownstreamTreeResponse,
  TransformerHierarchyResponse,
  SubstationDownstreamTreeResponse,
  ConsumerDirectoryResponse,
  ConsumerComplaintItem,
} from '../types/network';
import { AuditDetailResponse, PaginatedAuditLogsResponse } from '../types/audit';
import { DashboardMetricsResponse, ProvenanceSourcesResponse, AssignedCoverageResponse } from '../types/dashboard';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '';

export interface SessionMode {
  app_env: string;
  demo_auth_enabled: boolean;
  reviewer_gate_enabled: boolean;
  requires_access_code: boolean;
}

class ApiService {
  private currentSession: AuthSession | null = null;
  private onSessionChangeCallbacks: ((session: AuthSession | null) => void)[] = [];
  private requiresAccessCodeCache: boolean | null = null;

  public getSession(): AuthSession | null {
    return this.currentSession;
  }

  public getInitialSession(): AuthSession | null {
    try {
      const stored = sessionStorage.getItem('c207_session');
      if (stored) {
        const parsed = JSON.parse(stored) as AuthSession;
        if (parsed.expires_at > Math.floor(Date.now() / 1000)) {
          this.currentSession = parsed;
          return parsed;
        }
        sessionStorage.removeItem('c207_session');
      }
    } catch {}
    return null;
  }

  public logout(): void {
    this.notifySession(null);
    try {
      sessionStorage.removeItem('c207_session');
    } catch {}
  }

  public subscribeSession(callback: (session: AuthSession | null) => void): () => void {
    this.onSessionChangeCallbacks.push(callback);
    return () => {
      this.onSessionChangeCallbacks = this.onSessionChangeCallbacks.filter((cb) => cb !== callback);
    };
  }

  private notifySession(session: AuthSession | null) {
    this.currentSession = session;
    this.onSessionChangeCallbacks.forEach((cb) => cb(session));
  }

  public async getSessionMode(): Promise<SessionMode> {
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/session-mode`, { method: 'GET' });
      if (res.ok) {
        const mode = (await res.json()) as SessionMode;
        this.requiresAccessCodeCache = Boolean(mode.requires_access_code);
        return mode;
      }
    } catch {}
    return {
      app_env: 'development',
      demo_auth_enabled: true,
      reviewer_gate_enabled: false,
      requires_access_code: false,
    };
  }

  /**
   * Request signed JWT session for a predefined demo profile.
   * Uses /demo-session in local dev mode, or /reviewer-session with access code / active JWT in production.
   * Frontend NEVER mints or tampers with tokens.
   */
  public async switchDemoProfile(profileKey: DemoProfileKey, accessCode?: string): Promise<AuthSession> {
    const trimmedCode = accessCode?.trim();
    const useReviewerFirst = Boolean(trimmedCode) || this.requiresAccessCodeCache === true;

    const callEndpoint = async (endpoint: string, body: Record<string, any>) => {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (this.currentSession?.token) {
        headers['Authorization'] = `Bearer ${this.currentSession.token}`;
      }
      return fetch(`${API_BASE}${endpoint}`, {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
      });
    };

    let res = useReviewerFirst
      ? await callEndpoint('/api/v1/auth/reviewer-session', {
          profile_id: profileKey,
          ...(trimmedCode ? { access_code: trimmedCode } : {}),
        })
      : await callEndpoint('/api/v1/auth/demo-session', { profile_id: profileKey });

    if (!useReviewerFirst && res.status === 404) {
      this.requiresAccessCodeCache = true;
      res = await callEndpoint('/api/v1/auth/reviewer-session', {
        profile_id: profileKey,
        ...(trimmedCode ? { access_code: trimmedCode } : {}),
      });
    }

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to authenticate demo profile ${profileKey}`);
    }

    const data = await res.json();
    const session: AuthSession = {
      token: data.access_token,
      user_id: data.profile.profile_id,
      user_role: data.profile.role,
      division_scope: data.profile.division_scope,
      expires_at: Math.floor(Date.now() / 1000) + data.expires_in,
      profileKey,
    };

    this.notifySession(session);
    try {
      sessionStorage.setItem('c207_session', JSON.stringify(session));
    } catch {}
    return session;
  }

  private getAuthHeader(): Record<string, string> {
    if (!this.currentSession?.token) {
      throw new Error('Not authenticated. Please select a demo profile.');
    }
    return {
      Authorization: `Bearer ${this.currentSession.token}`,
      'Content-Type': 'application/json',
    };
  }

  public async checkHealth(): Promise<boolean> {
    try {
      const res = await fetch(`${API_BASE}/health`, { method: 'GET' });
      return res.ok;
    } catch {
      return false;
    }
  }

  public async queryGateway(
    userQuery: string,
    workspaceContext?: Record<string, any>
  ): Promise<GatewayQueryResponse> {
    const headers = this.getAuthHeader();
    const payload: Record<string, any> = { query: userQuery };
    if (workspaceContext) {
      payload.workspace_context = workspaceContext;
    }
    const res = await fetch(`${API_BASE}/api/v1/gateway/query`, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      const rawDetail = String(err.detail || '');
      const hasInternal = /\[SQL:|INSERT\s+INTO|SELECT\s+|postgresql|psycopg|asyncpg|Traceback|\[parameters:/i.test(rawDetail);
      const safeDetail = hasInternal || res.status >= 500
        ? (rawDetail && !hasInternal ? rawDetail : `Gateway request could not be completed (HTTP ${res.status}).`)
        : rawDetail;
      throw new Error(safeDetail || `Gateway query failed with HTTP ${res.status}`);
    }

    const data = await res.json();

    // Extract detected conflicts from evidence if present
    const conflicts =
      data.evidence?.conflicts ||
      data.evidence?.detected_conflicts ||
      (data.evidence?.data?.conflicts ?? []);

    const responseObj: GatewayQueryResponse = {
      ...data,
      answer: data.explanation,
      tools_used: Array.isArray(data.tools_used) && data.tools_used.length > 0
        ? data.tools_used
        : (data.resolved_intent ? [data.resolved_intent] : []),
      grounded: Boolean(data.evidence),
      detected_conflicts: conflicts,
      raw_tool_data: data.evidence,
      grounded_response: {
        explanation: data.explanation,
        evidence_summary: {
          tool_invoked: data.resolved_intent || 'unknown',
          records_returned_count:
            data.evidence?.records_returned_count ??
            (data.evidence?.features?.length ?? (data.evidence ? 1 : 0)),
          source_record_ids: data.evidence?.source_record_ids || [],
        },
        is_grounded: Boolean(data.evidence),
      },
      overall_status: data.policy_decision === 'DENY' ? 'DENIED' : 'SUCCESS',
    };

    return responseObj;
  }

  public async getAreaAssets(areaName: string): Promise<GeoJSONFeatureCollection> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/gis/area/${encodeURIComponent(areaName)}/assets`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch GIS assets for ${areaName}`);
    }

    return await res.json();
  }

  public async getTransformerPoles(transformerId: string): Promise<GeoJSONFeatureCollection> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/gis/transformer/${encodeURIComponent(transformerId)}/poles`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch poles for transformer ${transformerId}`);
    }

    return await res.json();
  }

  public async getConsumerOutageStatus(customerId: string): Promise<ConsumerOutageStatusResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/operational/consumer/${encodeURIComponent(customerId)}/outage-status`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch outage status for consumer ${customerId}`);
    }

    return await res.json();
  }

  public async getOutageDetails(outageId: string): Promise<OutageDetailsResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/operational/outage/${encodeURIComponent(outageId)}`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch outage details for ${outageId}`);
    }

    return await res.json();
  }

  public async getConsumerHierarchy(customerId: string): Promise<ConsumerUpstreamHierarchyResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/network/consumer/${encodeURIComponent(customerId)}/hierarchy`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch network hierarchy for ${customerId}`);
    }

    return await res.json();
  }

  public async getFeederDownstreamTree(feederId: string): Promise<FeederDownstreamTreeResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/network/feeder/${encodeURIComponent(feederId)}/tree`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch downstream tree for feeder ${feederId}`);
    }

    return await res.json();
  }

  public async getTransformerHierarchy(transformerId: string): Promise<TransformerHierarchyResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/network/transformer/${encodeURIComponent(transformerId)}/hierarchy`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch hierarchy for transformer ${transformerId}`);
    }

    return await res.json();
  }

  public async getSubstationDownstreamTree(substationId: string): Promise<SubstationDownstreamTreeResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/network/substation/${encodeURIComponent(substationId)}/tree`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch downstream tree for ${substationId}`);
    }

    return await res.json();
  }

  public async listAuditLogs(
    limit: number = 25,
    offset: number = 0,
    filters?: { overall_status?: string; policy_decision?: string; user_role?: string; search?: string }
  ): Promise<PaginatedAuditLogsResponse> {
    const headers = this.getAuthHeader();
    const q = new URLSearchParams();
    q.set('limit', String(limit));
    q.set('offset', String(offset));
    if (filters?.overall_status && filters.overall_status !== 'ALL') {
      q.set('overall_status', filters.overall_status);
    }
    if (filters?.policy_decision && filters.policy_decision !== 'ALL') {
      q.set('policy_decision', filters.policy_decision);
    }
    if (filters?.user_role && filters.user_role !== 'ALL') {
      q.set('user_role', filters.user_role);
    }
    if (filters?.search && filters.search.trim()) {
      q.set('search', filters.search.trim());
    }
    const res = await fetch(`${API_BASE}/api/v1/audit/logs?${q.toString()}`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch audit logs (HTTP ${res.status})`);
    }

    return await res.json();
  }

  public async getAuditDetail(requestId: string): Promise<AuditDetailResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/audit/logs/${encodeURIComponent(requestId)}`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch audit detail for ${requestId}`);
    }

    return await res.json();
  }

  public async getDashboardMetrics(division?: string, statusFilter?: string): Promise<DashboardMetricsResponse> {
    const headers = this.getAuthHeader();
    const q = new URLSearchParams();
    if (division && division !== 'ALL') {
      q.set('division', division);
    }
    if (statusFilter && statusFilter !== 'ALL') {
      q.set('status_filter', statusFilter);
    }
    const qs = q.toString();
    const res = await fetch(`${API_BASE}/api/v1/dashboard/metrics${qs ? `?${qs}` : ''}`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch dashboard metrics (HTTP ${res.status})`);
    }

    return await res.json();
  }

  public async getProvenanceSources(): Promise<ProvenanceSourcesResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/provenance/sources`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch provenance sources (HTTP ${res.status})`);
    }

    return await res.json();
  }

  public async getAssignedCoverage(): Promise<AssignedCoverageResponse> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/dashboard/assigned-coverage`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch assigned coverage (HTTP ${res.status})`);
    }

    return await res.json();
  }

  public async searchConsumers(params: {
    query?: string;
    division?: string;
    locality?: string;
    status?: string;
    supply_status?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<ConsumerDirectoryResponse> {
    const headers = this.getAuthHeader();
    const q = new URLSearchParams();
    if (params.query) q.set('query', params.query);
    if (params.division && params.division !== 'ALL') q.set('division', params.division);
    if (params.locality && params.locality !== 'ALL') q.set('locality', params.locality);
    if (params.status && params.status !== 'ALL') q.set('status', params.status);
    if (params.supply_status && params.supply_status !== 'ALL') q.set('supply_status', params.supply_status);
    if (params.limit !== undefined) q.set('limit', String(params.limit));
    if (params.offset !== undefined) q.set('offset', String(params.offset));

    const res = await fetch(`${API_BASE}/api/v1/network/consumers?${q.toString()}`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to search consumers (HTTP ${res.status})`);
    }

    return await res.json();
  }

  public async getConsumerComplaints(customerId: string): Promise<ConsumerComplaintItem[]> {
    const headers = this.getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/network/consumer/${encodeURIComponent(customerId)}/complaints`, {
      headers,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch complaints for ${customerId} (HTTP ${res.status})`);
    }

    return await res.json();
  }

  public async listWorkOrders(params: {
    status?: string;
    priority?: string;
    locality?: string;
    work_order_id?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<{
    total_matching: number;
    open_count: number;
    completed_count: number;
    conflict_count: number;
    division_scope: string;
    items: Array<{
      work_order_id: string;
      division_id: string;
      outage_id?: string | null;
      outage_status?: string | null;
      assigned_crew_id?: string | null;
      priority?: string | null;
      status: string;
      restoration_status?: string | null;
      affected_transformer_id?: string | null;
      affected_transformer_code?: string | null;
      area_name?: string | null;
      has_conflict: boolean;
      conflict_summary?: string | null;
      source_updated_at?: string | null;
    }>;
    retrieved_at: string;
  }> {
    const headers = this.getAuthHeader();
    const q = new URLSearchParams();
    if (params.status && params.status !== 'ALL') q.set('status', params.status);
    if (params.priority && params.priority !== 'ALL') q.set('priority', params.priority);
    if (params.locality && params.locality !== 'ALL') q.set('locality', params.locality);
    if (params.work_order_id && params.work_order_id.trim()) q.set('work_order_id', params.work_order_id.trim());
    if (params.limit !== undefined) q.set('limit', String(params.limit));
    if (params.offset !== undefined) q.set('offset', String(params.offset));
    const qs = q.toString();
    const res = await fetch(`${API_BASE}/api/v1/operational/work-orders${qs ? `?${qs}` : ''}`, {
      headers,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch work orders (HTTP ${res.status})`);
    }
    return await res.json();
  }

  public async listComplaints(params: {
    status?: string;
    locality?: string;
    search?: string;
    category?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<{
    total_matching: number;
    open_count: number;
    closed_count: number;
    division_scope: string;
    items: Array<ConsumerComplaintItem & { locality?: string | null }>;
  }> {
    const headers = this.getAuthHeader();
    const q = new URLSearchParams();
    if (params.status && params.status !== 'ALL') q.set('status', params.status);
    if (params.locality && params.locality !== 'ALL') q.set('locality', params.locality);
    if (params.search && params.search.trim()) q.set('search', params.search.trim());
    if (params.category && params.category !== 'ALL') q.set('category', params.category);
    if (params.limit !== undefined) q.set('limit', String(params.limit));
    if (params.offset !== undefined) q.set('offset', String(params.offset));
    const qs = q.toString();
    const res = await fetch(`${API_BASE}/api/v1/network/complaints${qs ? `?${qs}` : ''}`, {
      headers,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Failed to fetch complaints (HTTP ${res.status})`);
    }
    return await res.json();
  }
}

export const api = new ApiService();
export const apiService = api;
