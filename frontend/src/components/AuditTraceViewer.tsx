import React, { useEffect, useState } from 'react';
import {
  FileCheck2,
  Search,
  Clock,
  ShieldAlert,
  Database,
  RefreshCw,
  X,
  SlidersHorizontal,
  ChevronDown,
  ChevronRight,
  Tag,
  FlaskConical,
  AlertTriangle,
  Activity,
  Sparkles,
} from 'lucide-react';
import { api } from '../services/api';
import { AuditDetailResponse, AuditLogSummary } from '../types/audit';
import { WorkspaceSnapshot } from '../types/gateway';

interface AuditTraceViewerProps {
  userRole: string;
  selectedRequestId?: string | null;
  onSelectRequestId?: (reqId: string | null) => void;
  onClearSelectedRequestId?: () => void;
  onAskAiAboutRequest?: (requestId: string) => void;
  externalSync?: {
    version: number;
    overall_status?: string;
    policy_decision?: string;
    user_role?: string;
    selected_id?: string | null;
    search?: string;
    time_hint?: string;
    require_detail_open?: boolean;
    clear?: boolean;
  } | null;
  onSyncOutcome?: (outcome: { version: number; ok: boolean; selectedId?: string | null; reason?: string }) => void;
  activeWorkspaceTab?: string;
  onSnapshotChange?: (snap: WorkspaceSnapshot) => void;
}

/**
 * Friendly mapping for tool / intent operation names.
 */
export function getFriendlyOperationName(rawName?: string | null): string {
  if (!rawName) return 'Grounded Natural Language Query';
  const name = rawName.toLowerCase();
  if (name.includes('consumer_upstream_hierarchy') || name === 'get_consumer_hierarchy') {
    return 'Trace Supply Source (Consumer Upstream Hierarchy)';
  }
  if (name.includes('transformer_hierarchy')) {
    return 'Inspect Distribution Transformer Hierarchy';
  }
  if (name.includes('pole_connected_consumers')) {
    return 'List Connected Consumers for Pole';
  }
  if (name.includes('search_assets') || name.includes('area_assets')) {
    return 'Search GIS Assets by Geographic Area';
  }
  if (name.includes('poles_by_transformer') || name.includes('transformer_poles')) {
    return 'Get GIS Distribution Poles for Transformer';
  }
  if (name.includes('consumer_outage_status')) {
    return 'Check Consumer Outage & Work Order Status';
  }
  if (name.includes('outage_details')) {
    return 'Inspect Outage Incident & Restoration Details';
  }
  if (name.includes('substation_tree') || name.includes('substation_downstream')) {
    return 'Explore Connected Customers (Downstream Tree)';
  }
  return rawName.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * Friendly mapping for user roles.
 */
export function getFriendlyRoleName(role?: string | null): string {
  if (!role) return 'Unknown Role';
  switch (role) {
    case 'control_room':
      return 'Control Room Operator';
    case 'field_engineer':
      return 'Field Engineer';
    case 'auditor':
      return 'Compliance Auditor';
    case 'customer_service':
      return 'Customer Service Representative';
    default:
      return role;
  }
}

/**
 * Friendly mapping for division scope.
 */
export function getFriendlyDivisionName(scope?: string | null): string {
  if (!scope) return 'Unspecified';
  if (scope === 'ALL') return 'ALL (System-wide Distribution Grid)';
  if (scope === 'VISAKHAPATNAM-NORTH') return 'Visakhapatnam North Division';
  if (scope === 'VISAKHAPATNAM-CENTRAL') return 'Visakhapatnam Central Division';
  if (scope === 'VISAKHAPATNAM-SOUTH') return 'Visakhapatnam South Division';
  return scope;
}

/**
 * Carefully anchored pattern detecting raw HTTP route-like request strings
 * (e.g. "GET /api/v1/gis/area/Siripuram/assets", "POST /api/v1/gateway/query", "/api/v1/...").
 */
const HTTP_ROUTE_PATTERN = /^(?:(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+)?\/(?:api\/|health|[a-zA-Z0-9_-]+\/).*$/i;

export function isRouteLikeRequest(query?: string | null): boolean {
  if (!query) return false;
  return HTTP_ROUTE_PATTERN.test(query.trim());
}

/**
 * Derives an understandable human-readable description for route-like audit records
 * without exposing raw API endpoints in default operator workflows.
 */
export function formatAuditRequestDescription(query?: string | null, resolvedIntent?: string | null): string {
  if (!query || !query.trim()) return 'System-generated API event';
  const trimmed = query.trim();

  // If this is a standard operator natural language query, display it directly
  if (!isRouteLikeRequest(trimmed)) {
    return trimmed;
  }

  // If resolved_intent exists and is reliable, derive the operation name from it
  if (resolvedIntent && resolvedIntent.trim()) {
    return getFriendlyOperationName(resolvedIntent);
  }

  // Derive an understandable description from the route path structure
  const path = trimmed.replace(/^(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+/i, '');
  if (path.includes('/gis/area/')) {
    const areaMatch = path.match(/\/gis\/area\/([^/]+)/);
    const areaName = areaMatch ? decodeURIComponent(areaMatch[1]) : '';
    return areaName ? `GIS Network Assets Query (${areaName})` : 'GIS Network Assets Query';
  }
  if (path.includes('/gis/transformer/')) {
    return 'Transformer Connected Distribution Poles Query';
  }
  if (path.includes('/operational/consumer/')) {
    return 'Consumer Live Outage Status Query';
  }
  if (path.includes('/operational/outage/')) {
    return 'Outage Incident & Restoration Details Query';
  }
  if (path.includes('/network/consumer/')) {
    return 'Trace Supply Source (Consumer Upstream Hierarchy)';
  }
  if (path.includes('/network/substation/')) {
    return 'Explore Connected Customers (Downstream Tree)';
  }
  if (path.includes('/audit/')) {
    return 'Governance Audit Log Inspection';
  }
  if (path.includes('/auth/')) {
    return 'Session Profile Authentication';
  }
  if (path.includes('/health')) {
    return 'Platform Health Diagnostic Probe';
  }

  // Fallback neutral label when no reliable operation description exists
  return 'System-generated API event';
}

/**
 * Conservative identification of automated test activity.
 * Uses machine-identifiable indicators (recognized test-runner user identities
 * and explicit test session / request prefixes) instead of broad free-text query matching.
 * When evidence is insufficient, does not apply an automated test label.
 */
const RECOGNIZED_TEST_USER_PREFIXES = [
  'test_runner',
  'pytest',
  'eval_runner',
  'benchmark_runner',
  'automated_test',
  'synthetic_runner',
];

const MACHINE_TEST_REQUEST_PREFIXES = [
  'req-test-',
  'req-evidence-test-',
  'test-req-',
  'benchmark-req-',
  'pytest-req-',
];

const MACHINE_TEST_SESSION_PREFIXES = [
  'test-session-',
  'eval-session-',
  'pytest-session-',
  'benchmark-session-',
];

export function isAutomatedTestActivity(log: {
  user_id?: string;
  raw_user_query?: string;
  session_id?: string | null;
  request_id?: string;
}): boolean {
  const userId = (log.user_id || '').trim().toLowerCase();
  const requestId = (log.request_id || '').trim().toLowerCase();
  const sessionId = (log.session_id || '').trim().toLowerCase();

  // 1. Strong test-runner user identity match
  if (userId) {
    for (const prefix of RECOGNIZED_TEST_USER_PREFIXES) {
      if (userId === prefix || userId.startsWith(`${prefix}_`) || userId.startsWith(`${prefix}-`)) {
        return true;
      }
    }
  }

  // 2. Explicit machine test request ID prefix match
  if (requestId) {
    for (const prefix of MACHINE_TEST_REQUEST_PREFIXES) {
      if (requestId.startsWith(prefix)) {
        return true;
      }
    }
  }

  // 3. Explicit machine test session ID prefix match
  if (sessionId) {
    for (const prefix of MACHINE_TEST_SESSION_PREFIXES) {
      if (sessionId.startsWith(prefix)) {
        return true;
      }
    }
  }

  // Insufficient evidence -> do NOT classify as test activity
  return false;
}

/**
 * Classifies an asset / record identifier.
 */
function classifyRecordId(id: string): { label: string; color: string } {
  const upper = id.toUpperCase();
  if (upper.startsWith('CONS-')) return { label: 'Consumer', color: 'text-brand-300 bg-brand-950/70 border-brand-800' };
  if (upper.startsWith('CONN-')) return { label: 'Connection', color: 'text-amber-300 bg-amber-950/70 border-amber-800' };
  if (upper.startsWith('POL-') || upper.startsWith('P-')) return { label: 'Pole', color: 'text-emerald-300 bg-emerald-950/70 border-emerald-800' };
  if (upper.startsWith('DTS-') || upper.startsWith('TR-')) return { label: 'Transformer', color: 'text-cyan-300 bg-cyan-950/70 border-cyan-800' };
  if (upper.startsWith('FDR-')) return { label: 'Feeder', color: 'text-indigo-300 bg-indigo-950/70 border-indigo-800' };
  if (upper.startsWith('SUB-')) return { label: 'Substation', color: 'text-purple-300 bg-purple-950/70 border-purple-800' };
  if (upper.startsWith('OUT-')) return { label: 'Outage', color: 'text-rose-300 bg-rose-950/70 border-rose-800' };
  if (upper.startsWith('WO-')) return { label: 'Work Order', color: 'text-orange-300 bg-orange-950/70 border-orange-800' };
  if (upper.startsWith('COMP-')) return { label: 'Complaint', color: 'text-yellow-300 bg-yellow-950/70 border-yellow-800' };
  return { label: 'Record', color: 'text-slate-300 bg-slate-900 border-slate-700' };
}

export const AuditTraceViewer: React.FC<AuditTraceViewerProps> = ({
  userRole,
  selectedRequestId,
  onSelectRequestId,
  onClearSelectedRequestId,
  onAskAiAboutRequest,
  externalSync,
  onSyncOutcome,
  activeWorkspaceTab = 'audit_log',
  onSnapshotChange,
}) => {
  const [logs, setLogs] = useState<AuditLogSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [activeDetail, setActiveDetail] = useState<AuditDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [policyFilter, setPolicyFilter] = useState<string>('ALL');
  const [roleFilter, setRoleFilter] = useState<string>('ALL');
  const [activityFilter, setActivityFilter] = useState<'ALL' | 'OPERATOR' | 'TEST'>('ALL');
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [timeHintFilter, setTimeHintFilter] = useState<string>('');
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false);
  const lastFetchedDetailIdRef = React.useRef<string | null>(null);
  const activeDetailRef = React.useRef<AuditDetailResponse | null>(null);
  activeDetailRef.current = activeDetail;

  const isRoleAuthorized = userRole === 'auditor' || userRole === 'control_room';

  const fetchLogs = async (
    overrideStatus?: string,
    overrideRole?: string,
    overrideSearch?: string,
    overridePolicy?: string
  ): Promise<boolean> => {
    if (!isRoleAuthorized) return false;
    setLoading(true);
    setError(null);
    const st = overrideStatus !== undefined ? overrideStatus : statusFilter;
    const pol = overridePolicy !== undefined ? overridePolicy : policyFilter;
    const rl = overrideRole !== undefined ? overrideRole : roleFilter;
    const srch = overrideSearch !== undefined ? overrideSearch : searchTerm;
    try {
      const res = await api.listAuditLogs(50, 0, {
        overall_status: st,
        policy_decision: pol,
        user_role: rl,
        search: srch,
      });
      setLogs(res.items);
      setTotal(res.total);
      return true;
    } catch (err: any) {
      setError(err.message || 'Failed to load audit logs.');
      return false;
    } finally {
      setLoading(false);
    }
  };

  const fetchDetail = async (requestId: string): Promise<boolean> => {
    lastFetchedDetailIdRef.current = requestId;
    setLoadingDetail(true);
    setDetailError(null);
    setShowTechnicalDetails(false);
    try {
      const res = await api.getAuditDetail(requestId);
      setActiveDetail(res);
      return true;
    } catch (err: any) {
      lastFetchedDetailIdRef.current = null;
      setDetailError(err.message || `Failed to load details for request ${requestId}`);
      return false;
    } finally {
      setLoadingDetail(false);
    }
  };

  useEffect(() => {
    if (!isRoleAuthorized) return;
    const timer = window.setTimeout(() => {
      fetchLogs();
    }, searchTerm ? 180 : 0);
    return () => window.clearTimeout(timer);
  }, [userRole, statusFilter, policyFilter, roleFilter, searchTerm]);

  useEffect(() => {
    if (!externalSync || !externalSync.version || !isRoleAuthorized) return;
    let cancelled = false;
    (async () => {
      if (externalSync.clear) {
        setStatusFilter('ALL');
        setPolicyFilter('ALL');
        setRoleFilter('ALL');
        setSearchTerm('');
        setTimeHintFilter('');
        lastFetchedDetailIdRef.current = null;
        setActiveDetail(null);
        onClearSelectedRequestId?.();
        const ok = await fetchLogs('ALL', 'ALL', '', 'ALL');
        if (!cancelled) onSyncOutcome?.({ version: externalSync.version, ok });
        return;
      }
      const nextStatus = externalSync.overall_status || 'ALL';
      const nextPolicy = externalSync.policy_decision || 'ALL';
      const nextRole = externalSync.user_role || 'ALL';
      const nextSearch = externalSync.search ?? '';
      const nextTime = externalSync.time_hint || '';
      setStatusFilter(nextStatus);
      setPolicyFilter(nextPolicy);
      setRoleFilter(nextRole);
      if (externalSync.search !== undefined) {
        setSearchTerm(nextSearch);
      }
      setTimeHintFilter(nextTime);
      const logsOk = await fetchLogs(nextStatus, nextRole, nextSearch, nextPolicy);
      let detailOk = !externalSync.require_detail_open || Boolean(externalSync.selected_id);
      if (externalSync.selected_id) {
        if (
          activeDetailRef.current?.parent?.request_id !== externalSync.selected_id &&
          lastFetchedDetailIdRef.current !== externalSync.selected_id
        ) {
          detailOk = await fetchDetail(externalSync.selected_id);
        } else if (activeDetailRef.current?.parent?.request_id === externalSync.selected_id) {
          detailOk = true;
        } else {
          detailOk = await fetchDetail(externalSync.selected_id);
        }
      }
      if (!cancelled) {
        onSyncOutcome?.({
          version: externalSync.version,
          ok: logsOk && detailOk,
          selectedId: detailOk ? (externalSync.selected_id || null) : null,
          reason:
            logsOk && detailOk
              ? undefined
              : !detailOk && externalSync.require_detail_open && !externalSync.selected_id
              ? 'No matching audit record ID was resolved to open in the detail inspector.'
              : 'Audit log or request detail synchronization encountered an error.',
        });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [externalSync?.version]);

  useEffect(() => {
    if (!isRoleAuthorized) return;
    if (!selectedRequestId) {
      if (!externalSync?.selected_id) {
        lastFetchedDetailIdRef.current = null;
        setActiveDetail(null);
      }
      return;
    }
    if (
      activeDetailRef.current?.parent?.request_id === selectedRequestId ||
      lastFetchedDetailIdRef.current === selectedRequestId
    ) {
      return;
    }
    fetchDetail(selectedRequestId);
  }, [selectedRequestId, isRoleAuthorized]);

  const filteredLogs = logs.filter((log) => {
    if (statusFilter !== 'ALL' && log.overall_status !== statusFilter) return false;
    if (policyFilter !== 'ALL' && log.overall_policy_decision !== policyFilter) return false;
    const isTest = isAutomatedTestActivity(log);
    if (activityFilter === 'OPERATOR' && isTest) return false;
    if (activityFilter === 'TEST' && !isTest) return false;

    if (searchTerm) {
      const s = searchTerm.toLowerCase();
      const matchQuery = log.raw_user_query.toLowerCase().includes(s);
      const matchIntent = log.resolved_intent?.toLowerCase().includes(s);
      const matchFriendly = getFriendlyOperationName(log.resolved_intent).toLowerCase().includes(s);
      const matchId = log.request_id.toLowerCase().includes(s);
      const matchUser = log.user_id.toLowerCase().includes(s);
      const matchRole = log.user_role.toLowerCase().includes(s);
      return matchQuery || matchIntent || matchFriendly || matchId || matchUser || matchRole;
    }
    return true;
  });

  useEffect(() => {
    if (!isRoleAuthorized) return;
    const counts = { SUCCESS: 0, DENIED: 0, FAILED: 0 };
    const polCounts = { PERMIT: 0, DENY: 0 };
    for (const row of filteredLogs) {
      if (row.overall_status === 'SUCCESS') counts.SUCCESS += 1;
      else if (row.overall_status === 'DENIED') counts.DENIED += 1;
      else if (row.overall_status === 'FAILED') counts.FAILED += 1;
      if (row.overall_policy_decision === 'PERMIT') polCounts.PERMIT += 1;
      else if (row.overall_policy_decision === 'DENY') polCounts.DENY += 1;
    }
    onSnapshotChange?.({
      active_tab: activeWorkspaceTab,
      role: userRole,
      loading,
      error,
      displayed_count: filteredLogs.length,
      total_count: total,
      status_counts: counts,
      policy_counts: polCounts,
      visible_row_ids: filteredLogs.slice(0, 12).map((l) => l.request_id),
      visible_rows: filteredLogs.slice(0, 10).map((l) => ({
        request_id: l.request_id,
        overall_status: l.overall_status,
        overall_policy_decision: l.overall_policy_decision,
        user_role: l.user_role,
        resolved_intent: l.resolved_intent,
        retrieved_at: l.retrieved_at,
      })),
      filters: {
        overall_status: statusFilter,
        policy_decision: policyFilter,
        user_role: roleFilter,
        activity: activityFilter,
        search: searchTerm || undefined,
        time_hint: timeHintFilter || undefined,
      },
      selected_request_id: activeDetail?.parent?.request_id || selectedRequestId || null,
      selected_audit_summary: activeDetail?.parent
        ? {
            request_id: activeDetail.parent.request_id,
            user_role: activeDetail.parent.user_role,
            overall_policy_decision: activeDetail.parent.overall_policy_decision,
            overall_status: activeDetail.parent.overall_status,
            resolved_intent: activeDetail.parent.resolved_intent,
            denial_reason: activeDetail.parent.denial_reason,
            error_summary: activeDetail.parent.error_summary,
            child_trace_count: activeDetail.traces?.length ?? 0,
          }
        : null,
    });
  }, [
    isRoleAuthorized,
    activeWorkspaceTab,
    userRole,
    loading,
    error,
    total,
    statusFilter,
    policyFilter,
    roleFilter,
    activityFilter,
    searchTerm,
    timeHintFilter,
    activeDetail,
    selectedRequestId,
    logs,
    onSnapshotChange,
  ]);

  if (!isRoleAuthorized) {
    return (
      <div className="p-8 flex flex-col items-center justify-center h-full text-center space-y-4 bg-white border border-slate-200 rounded-2xl shadow-sm">
        <div className="w-16 h-16 rounded-2xl bg-rose-50 border border-rose-200 flex items-center justify-center text-rose-600">
          <ShieldAlert className="w-8 h-8" />
        </div>
        <div className="max-w-md">
          <h2 className="text-lg font-bold text-slate-900">Audit Governance Access Restricted</h2>
          <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
            Your authenticated role (<span className="font-mono text-rose-700 font-semibold">{userRole}</span>) is not
            authorized to inspect gateway audit logs or child tool traces. Audit log inspection is restricted to{' '}
            <span className="font-semibold text-slate-900">Compliance Auditor</span> and{' '}
            <span className="font-semibold text-slate-900">Control Room Operator</span> roles under the approved RBAC policy.
          </p>
        </div>
        <div className="text-xs bg-slate-50 border border-slate-200 px-4 py-2 rounded-xl text-slate-600">
          Use the profile switcher in the top right to switch to Compliance Auditor.
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col bg-white border border-slate-200 rounded-2xl shadow-sm text-slate-900 overflow-hidden">
      {/* Governance Header */}
      <div className="bg-white border-b border-slate-200 px-5 py-4 flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-amber-50 border border-amber-200 flex items-center justify-center text-amber-600">
            <FileCheck2 className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900">Append-Only Governance & Audit Trail</h2>
            <p className="text-xs text-slate-500">
              Correlated execution traces from <span className="font-mono text-slate-700 font-semibold">audit.gateway_query_audit_log</span>{' '}
              and <span className="font-mono text-slate-700 font-semibold">audit.tool_execution_trace</span>.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <span className="text-xs text-slate-600 bg-slate-50 px-3 py-1.5 rounded-xl border border-slate-200 font-mono">
            Total Logged: <strong className="text-slate-900">{total}</strong>
          </span>
          <button
            onClick={() => fetchLogs()}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-white hover:bg-slate-50 text-xs rounded-xl border border-slate-200 font-semibold text-slate-700 transition-colors disabled:opacity-50 shadow-xs"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin text-indigo-600' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Responsive Master-Detail Split Layout */}
      <div className="grid grid-cols-1 2xl:grid-cols-12 min-h-[620px]">
        {/* Left List Panel (5 cols) */}
        <div className="2xl:col-span-5 border-b 2xl:border-b-0 2xl:border-r border-slate-200 flex flex-col bg-slate-50/50">
          {/* Filter Bar */}
          <div className="p-3.5 border-b border-slate-200 flex flex-col gap-2.5 bg-white shrink-0">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative flex-1 min-w-[200px]">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  placeholder="Search by query, intent, ID..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl pl-8 pr-3 py-1.5 text-xs text-slate-900 placeholder-slate-400 focus:outline-none focus:bg-white focus:border-indigo-500 font-mono"
                />
              </div>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                aria-label="Filter by execution status"
                className="bg-white border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs text-slate-700 focus:outline-none focus:border-indigo-500"
              >
                <option value="ALL">All Statuses</option>
                <option value="SUCCESS">SUCCESS</option>
                <option value="DENIED">DENIED</option>
                <option value="FAILED">FAILED</option>
              </select>
              <select
                value={policyFilter}
                onChange={(e) => setPolicyFilter(e.target.value)}
                aria-label="Filter by policy decision"
                className="bg-white border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs text-slate-700 focus:outline-none focus:border-indigo-500"
              >
                <option value="ALL">All Policies</option>
                <option value="PERMIT">PERMIT</option>
                <option value="DENY">DENY</option>
              </select>
              <select
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value)}
                aria-label="Filter by caller role"
                className="bg-white border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs text-slate-700 focus:outline-none focus:border-indigo-500"
              >
                <option value="ALL">All Roles</option>
                <option value="control_room">control_room</option>
                <option value="field_engineer">field_engineer</option>
                <option value="customer_service">customer_service</option>
                <option value="auditor">auditor</option>
              </select>
            </div>
            {timeHintFilter && (
              <div className="flex items-center justify-between text-xs bg-sky-50 border border-sky-200 rounded-xl px-3 py-1.5 text-sky-900">
                <span>Time focus window: <strong className="font-mono">{timeHintFilter}</strong></span>
                <button
                  type="button"
                  onClick={() => setTimeHintFilter('')}
                  className="text-sky-700 hover:text-sky-950 text-xs font-semibold underline"
                >
                  Clear Time
                </button>
              </div>
            )}

            {/* Activity Source Filter */}
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className="text-slate-400 text-[10px] uppercase font-mono font-bold mr-1">Activity:</span>
              <button
                type="button"
                onClick={() => setActivityFilter('ALL')}
                className={`px-2.5 py-1 rounded-lg font-semibold transition-colors ${
                  activityFilter === 'ALL'
                    ? 'bg-brand-600 text-white'
                    : 'bg-slate-100 text-slate-600 hover:text-slate-900'
                }`}
              >
                All Records
              </button>
              <button
                type="button"
                onClick={() => setActivityFilter('OPERATOR')}
                className={`px-2.5 py-1 rounded-lg font-semibold transition-colors ${
                  activityFilter === 'OPERATOR'
                    ? 'bg-brand-600 text-white'
                    : 'bg-slate-100 text-slate-600 hover:text-slate-900'
                }`}
              >
                Operator Queries
              </button>
              <button
                type="button"
                onClick={() => setActivityFilter('TEST')}
                className={`px-2.5 py-1 rounded-lg font-semibold transition-colors flex items-center gap-1 ${
                  activityFilter === 'TEST'
                    ? 'bg-sky-600 text-white'
                    : 'bg-sky-50 text-sky-700 border border-sky-200 hover:bg-sky-100'
                }`}
              >
                <FlaskConical className="w-3 h-3" />
                <span>Automated Tests</span>
              </button>
            </div>
          </div>

          {/* Logs List */}
          <div className="flex-1 max-h-[680px] overflow-y-auto divide-y divide-slate-200/80">
            {loading && logs.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
                <RefreshCw className="w-4 h-4 animate-spin text-indigo-600" />
                <span>Loading audit trail...</span>
              </div>
            ) : error ? (
              <div className="p-4 text-xs text-rose-800 bg-rose-50 m-4 rounded-xl border border-rose-200">
                {error}
              </div>
            ) : filteredLogs.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500 space-y-1">
                <p className="font-semibold text-slate-700">No matching audit records found</p>
                <p className="text-[11px] text-slate-500">Try adjusting your search terms or status filters.</p>
              </div>
            ) : (
              filteredLogs.map((log) => {
                const isSelected = activeDetail?.parent.request_id === log.request_id;
                const isTest = isAutomatedTestActivity(log);
                const friendlyOperation = getFriendlyOperationName(log.resolved_intent);

                return (
                  <button
                    key={log.request_id}
                    data-testid="audit-log-row"
                    data-request-id={log.request_id}
                    data-selected={isSelected ? 'true' : 'false'}
                    onClick={() => {
                      onSelectRequestId?.(log.request_id);
                      fetchDetail(log.request_id);
                    }}
                    className={`w-full text-left p-4 transition-all flex flex-col gap-2 hover:bg-white ${
                      isSelected
                        ? 'bg-brand-50/70 border-l-4 border-brand-600'
                        : 'border-l-4 border-transparent'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="font-mono text-[11px] font-semibold text-slate-500">
                          {log.request_id.slice(0, 8)}...
                        </span>
                        <span className="text-[10px] px-2 py-0.5 rounded-full font-mono bg-white border border-slate-200 text-slate-700 font-medium">
                          {log.user_role}
                        </span>
                        {isTest && (
                          <span
                            className="text-[9px] font-semibold px-2 py-0.5 rounded-full bg-sky-50 text-sky-700 border border-sky-200 flex items-center gap-1"
                            title="Preserved audit record generated by automated test / verification suite"
                          >
                            <FlaskConical className="w-2.5 h-2.5" />
                            <span>Automated Test</span>
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span
                          className={`text-[10px] font-bold px-2 py-0.5 rounded-full font-mono border ${
                            log.overall_policy_decision === 'PERMIT'
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              : 'bg-rose-50 text-rose-700 border-rose-200'
                          }`}
                          title={`Policy Decision: ${log.overall_policy_decision}`}
                        >
                          {log.overall_policy_decision}
                        </span>
                        <span
                          className={`text-[10px] font-bold px-2 py-0.5 rounded-full uppercase border ${
                            log.overall_status === 'SUCCESS'
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              : log.overall_status === 'DENIED'
                              ? 'bg-amber-50 text-amber-800 border-amber-200'
                              : 'bg-rose-50 text-rose-700 border-rose-200'
                          }`}
                          title={`Execution Status: ${log.overall_status}`}
                        >
                          {log.overall_status}
                        </span>
                        <span className="text-[10px] text-slate-400 font-mono">
                          {log.total_execution_time_ms}ms
                        </span>
                      </div>
                    </div>

                    <div>
                      <p className="text-xs text-slate-900 line-clamp-1 font-semibold">
                        {isRouteLikeRequest(log.raw_user_query)
                          ? formatAuditRequestDescription(log.raw_user_query, log.resolved_intent)
                          : `"${log.raw_user_query}"`}
                      </p>
                      <p className="text-[11px] text-brand-700 font-medium truncate mt-0.5">
                        {friendlyOperation}
                      </p>
                    </div>

                    <div className="flex items-center justify-between text-[11px] text-slate-500 pt-1 border-t border-slate-200/70">
                      <span className="font-mono text-slate-600">User: {log.user_id}</span>
                      <span>
                        {new Date(log.retrieved_at).toLocaleDateString([], { month: 'short', day: 'numeric' })}{' '}
                        {new Date(log.retrieved_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Right Detail Panel (7 cols) */}
        <div className="2xl:col-span-7 flex flex-col bg-[#f8fafc] p-5 lg:p-6 overflow-y-auto">
          {loadingDetail ? (
            <div className="h-full flex items-center justify-center text-xs text-slate-500 gap-2 py-16">
              <RefreshCw className="w-4 h-4 animate-spin text-indigo-600" />
              <span>Loading correlated execution trace...</span>
            </div>
          ) : detailError ? (
            <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800">
              {detailError}
            </div>
          ) : !activeDetail ? (
            <div className="h-full flex flex-col items-center justify-center text-center text-slate-500 p-8 space-y-3 py-16">
              <FileCheck2 className="w-10 h-10 text-slate-300" />
              <div className="max-w-xs">
                <p className="text-sm font-semibold text-slate-700">Select an audit record</p>
                <p className="text-xs text-slate-500 mt-1">
                  Click any request log on the left to inspect its parent policy decision, parameters table, and correlated child tool traces.
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-5">
              {/* Parent Summary Card */}
              <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                      Parent Request Trace
                    </span>
                    <span
                      data-testid="audit-detail-request-id"
                      className="text-[11px] font-mono bg-brand-50 text-brand-700 border border-brand-200 px-2.5 py-0.5 rounded-full font-semibold"
                    >
                      {activeDetail.parent.request_id}
                    </span>
                    {isAutomatedTestActivity(activeDetail.parent) && (
                      <span className="text-[10px] font-semibold px-2.5 py-0.5 rounded-full bg-sky-50 text-sky-700 border border-sky-200 flex items-center gap-1">
                        <FlaskConical className="w-3 h-3" />
                        <span>Automated Test Activity</span>
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`text-xs font-bold px-2.5 py-0.5 rounded-full font-mono border ${
                        activeDetail.parent.overall_policy_decision === 'PERMIT'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : 'bg-rose-50 text-rose-700 border-rose-200'
                      }`}
                    >
                      {activeDetail.parent.overall_policy_decision}
                    </span>
                    <span
                      className={`text-xs font-bold px-2.5 py-0.5 rounded-full uppercase border ${
                        activeDetail.parent.overall_status === 'SUCCESS'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : activeDetail.parent.overall_status === 'DENIED'
                          ? 'bg-amber-50 text-amber-800 border-amber-200'
                          : 'bg-rose-50 text-rose-700 border-rose-200'
                      }`}
                    >
                      {activeDetail.parent.overall_status}
                    </span>
                    {onAskAiAboutRequest && (
                      <button
                        type="button"
                        onClick={() => onAskAiAboutRequest(activeDetail.parent.request_id)}
                        className="px-3 py-1 rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold flex items-center gap-1 transition-colors"
                      >
                        <Sparkles className="w-3 h-3" />
                        <span>Ask AI</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        lastFetchedDetailIdRef.current = null;
                        setActiveDetail(null);
                        if (onClearSelectedRequestId) onClearSelectedRequestId();
                      }}
                      className="p-1 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors ml-1"
                      title="Close detail view"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                {/* Friendly Operation Title & Description */}
                <div className="space-y-1">
                  <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider block">Operation</span>
                  <h3 className="text-sm font-bold text-[#172630] flex items-center gap-2">
                    <Activity className="w-4 h-4 text-brand-600" />
                    <span>{getFriendlyOperationName(activeDetail.parent.resolved_intent)}</span>
                  </h3>
                  <span className="font-mono text-[11px] text-slate-500 block">
                    Intent ID: {activeDetail.parent.resolved_intent || 'None (Direct Resolution / Blocked)'}
                  </span>
                </div>

                {/* Operator Query / Request Description */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider block">Request Description</span>
                    {isRouteLikeRequest(activeDetail.parent.raw_user_query) && (
                      <span className="text-[10px] font-mono text-sky-700 bg-sky-50 border border-sky-200 px-2 py-0.5 rounded-full">
                        System-Generated Route
                      </span>
                    )}
                  </div>
                  <p className="text-xs font-mono bg-slate-50 p-3 rounded-xl border border-slate-200 text-slate-900">
                    {isRouteLikeRequest(activeDetail.parent.raw_user_query)
                      ? formatAuditRequestDescription(activeDetail.parent.raw_user_query, activeDetail.parent.resolved_intent)
                      : `"${activeDetail.parent.raw_user_query}"`}
                  </p>
                </div>

                {/* Security Context Cards */}
                <div className="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-4 gap-2.5 text-xs pt-1">
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 uppercase block">User Identity</span>
                    <span className="font-mono text-slate-900 text-xs font-semibold block break-all mt-0.5">
                      {activeDetail.parent.user_id}
                    </span>
                  </div>
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 uppercase block">Caller Role</span>
                    <span className="text-brand-700 text-xs font-semibold block leading-snug mt-0.5">
                      {getFriendlyRoleName(activeDetail.parent.user_role)}
                    </span>
                    <span className="text-[10px] font-mono text-slate-500">({activeDetail.parent.user_role})</span>
                  </div>
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 uppercase block">Division Scope</span>
                    <span className="text-slate-900 text-xs font-semibold block leading-snug mt-0.5">
                      {getFriendlyDivisionName(activeDetail.parent.division_scope)}
                    </span>
                  </div>
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 uppercase block">Execution Duration</span>
                    <span className="font-mono text-slate-900 text-xs flex items-center gap-1 font-semibold mt-0.5">
                      <Clock className="w-3.5 h-3.5 text-slate-400" />
                      {activeDetail.parent.total_execution_time_ms} ms
                    </span>
                  </div>
                </div>

                {/* Timestamp Row */}
                <div className="bg-slate-50 p-2.5 rounded-xl border border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                  <span className="flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5 text-slate-400" />
                    <span>Logged At:</span>
                    <strong className="text-slate-900 font-mono">
                      {new Date(activeDetail.parent.retrieved_at).toLocaleString()}
                    </strong>
                  </span>
                  {activeDetail.parent.session_id && (
                    <span className="font-mono text-[11px] text-slate-500">
                      Session: {activeDetail.parent.session_id}
                    </span>
                  )}
                </div>

                {activeDetail.parent.denial_reason && (
                  <div className="bg-amber-50 border border-amber-200 rounded-xl p-3.5 text-xs text-amber-900 space-y-1.5">
                    <div className="flex items-center gap-2 font-bold text-amber-950 uppercase tracking-wide">
                      <ShieldAlert className="w-4 h-4 text-amber-600 shrink-0" />
                      <span>
                        {activeDetail.parent.denial_reason.includes('division')
                          ? 'Geographic Division Boundary Policy Rejection'
                          : activeDetail.parent.denial_reason.includes('role') || activeDetail.parent.denial_reason.includes('authorized')
                          ? 'Role-Based Access Control (RBAC) Rejection'
                          : 'Gateway Security Policy Rejection'}
                      </span>
                    </div>
                    <p className="text-xs text-amber-900 leading-relaxed pl-6">
                      {activeDetail.parent.denial_reason}
                    </p>
                  </div>
                )}

                {activeDetail.parent.error_summary && (
                  <div className="bg-rose-50 border border-rose-200 rounded-xl p-3.5 text-xs text-rose-900 space-y-1.5">
                    <div className="flex items-center gap-2 font-bold text-rose-800 uppercase tracking-wide">
                      <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
                      <span>Execution Error Summary</span>
                    </div>
                    <p className="text-xs text-rose-800 leading-relaxed pl-6">
                      {activeDetail.parent.error_summary}
                    </p>
                  </div>
                )}
              </div>

              {/* Child Tool Traces */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-bold text-slate-700 uppercase tracking-wider flex items-center gap-2">
                    <Database className="w-3.5 h-3.5 text-indigo-600" />
                    <span>Correlated Child Tool Executions ({activeDetail.traces.length})</span>
                  </h3>
                  <span className="text-[11px] text-slate-500 font-mono">1:N Correlated Traces</span>
                </div>

                {activeDetail.traces.length === 0 ? (
                  <div className="p-4 bg-white border border-slate-200 rounded-xl text-xs text-slate-500 space-y-1 text-center">
                    <p className="font-semibold text-slate-700">No child tool executions were performed</p>
                    <p className="text-[11px] text-slate-500">
                      This request was resolved or rejected before invoking any backend repository tools.
                    </p>
                  </div>
                ) : (
                  activeDetail.traces.map((trace) => {
                    const friendlyToolName = getFriendlyOperationName(trace.tool_name);
                    const paramEntries = Object.entries(trace.tool_parameters || {});

                    return (
                      <div
                        key={trace.trace_id}
                        className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3.5 shadow-xs"
                      >
                        {/* Step Header */}
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-[10px] font-mono bg-slate-100 px-2.5 py-0.5 rounded-full text-slate-700 border border-slate-200 font-bold">
                              Step #{trace.step_index}
                            </span>
                            <span className="font-bold text-xs text-slate-900">
                              {friendlyToolName}
                            </span>
                            <span className="font-mono text-[11px] text-slate-500">
                              ({trace.tool_name})
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span
                              className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-full border ${
                                trace.tool_policy_decision === 'PERMIT'
                                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                  : 'bg-rose-50 text-rose-700 border-rose-200'
                              }`}
                              title={`Tool Policy Decision: ${trace.tool_policy_decision}`}
                            >
                              {trace.tool_policy_decision}
                            </span>
                            <span
                              className={`text-[10px] font-bold px-2 py-0.5 rounded-full uppercase border ${
                                trace.execution_status === 'SUCCESS'
                                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                  : trace.execution_status === 'DENIED'
                                  ? 'bg-amber-50 text-amber-800 border-amber-200'
                                  : 'bg-rose-50 text-rose-700 border-rose-200'
                              }`}
                              title={`Execution Status: ${trace.execution_status}`}
                            >
                              {trace.execution_status}
                            </span>
                          </div>
                        </div>

                        {/* Tool Parameters Table */}
                        <div className="space-y-1.5">
                          <span className="text-[10px] text-slate-500 uppercase tracking-wider font-bold flex items-center gap-1.5">
                            <SlidersHorizontal className="w-3 h-3 text-indigo-600" />
                            <span>Tool Parameters (Key / Value)</span>
                          </span>

                          {paramEntries.length === 0 ? (
                            <p className="text-xs text-slate-500 italic bg-slate-50 p-2.5 rounded-xl border border-slate-200">
                              No parameters required for this operation.
                            </p>
                          ) : (
                            <div className="overflow-x-auto rounded-xl border border-slate-200">
                              <table className="w-full text-xs text-left">
                                <thead className="bg-slate-50 text-[10px] text-slate-500 uppercase font-mono border-b border-slate-200">
                                  <tr>
                                    <th className="py-2 px-3">Parameter Name</th>
                                    <th className="py-2 px-3">Bound Value</th>
                                    <th className="py-2 px-3">Type</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 bg-white">
                                  {paramEntries.map(([key, value]) => (
                                    <tr key={key} className="hover:bg-slate-50">
                                      <td className="py-2 px-3 font-mono text-indigo-700 text-[11px] font-semibold">
                                        {key}
                                      </td>
                                      <td className="py-2 px-3 font-mono text-slate-900 text-[11px]">
                                        {typeof value === 'object' && value !== null
                                          ? JSON.stringify(value)
                                          : String(value)}
                                      </td>
                                      <td className="py-2 px-3 font-mono text-slate-500 text-[10px]">
                                        {Array.isArray(value) ? 'array' : typeof value}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </div>

                        {/* Execution Metrics */}
                        <div className="grid grid-cols-2 gap-2.5 text-xs pt-1">
                          <div className="bg-slate-50 p-2.5 rounded-xl border border-slate-200 flex items-center justify-between">
                            <span className="text-[10px] font-semibold text-slate-500 uppercase">Records Returned</span>
                            <span className="font-mono text-slate-900 font-bold text-xs bg-white border border-slate-200 px-2.5 py-0.5 rounded-full">
                              {trace.records_returned_count} {trace.records_returned_count === 1 ? 'record' : 'records'}
                            </span>
                          </div>
                          <div className="bg-slate-50 p-2.5 rounded-xl border border-slate-200 flex items-center justify-between">
                            <span className="text-[10px] font-semibold text-slate-500 uppercase">Execution Duration</span>
                            <span className="font-mono text-slate-900 flex items-center gap-1 font-bold text-xs">
                              <Clock className="w-3.5 h-3.5 text-slate-400" />
                              {trace.execution_time_ms} ms
                            </span>
                          </div>
                        </div>

                        {/* Supporting Source Record IDs */}
                        {trace.source_record_ids && trace.source_record_ids.length > 0 && (
                          <div className="space-y-1.5 pt-1">
                            <span className="text-[10px] text-slate-500 uppercase tracking-wider font-bold block">
                              Supporting Source Record Identifiers ({trace.source_record_ids.length})
                            </span>
                            <div className="flex flex-wrap gap-1.5">
                              {trace.source_record_ids.map((id) => {
                                const cls = classifyRecordId(id);
                                return (
                                  <span
                                    key={id}
                                    className={`font-mono text-[10px] px-2 py-0.5 rounded-full border flex items-center gap-1 ${cls.color}`}
                                  >
                                    <Tag className="w-2.5 h-2.5 opacity-70" />
                                    <span>{id}</span>
                                  </span>
                                );
                              })}
                            </div>
                          </div>
                        )}

                        {trace.denial_reason && (
                          <div className="bg-amber-50 border border-amber-200 p-3 rounded-xl text-xs text-amber-900 space-y-1">
                            <div className="flex items-center gap-1.5 font-bold text-amber-950">
                              <ShieldAlert className="w-3.5 h-3.5 shrink-0 text-amber-600" />
                              <span>
                                {trace.denial_reason.includes('division')
                                  ? 'Division Scope Boundary Access Denial'
                                  : trace.denial_reason.includes('role') || trace.denial_reason.includes('authorized')
                                  ? 'Tool Role Permission (RBAC) Denial'
                                  : 'Gateway Tool Policy Denial'}
                              </span>
                            </div>
                            <p className="text-[11px] text-amber-900 pl-5 leading-normal">
                              {trace.denial_reason}
                            </p>
                          </div>
                        )}

                        {trace.error_details && (
                          <div className="bg-rose-50 border border-rose-200 p-3 rounded-xl text-xs text-rose-900 space-y-1">
                            <div className="flex items-center gap-1.5 font-bold text-rose-800">
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-rose-600" />
                              <span>Execution Error</span>
                            </div>
                            <p className="text-[11px] text-rose-800 pl-5 leading-normal">
                              {trace.error_details}
                            </p>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>

              {/* Collapsed Advanced Technical Details (JSON) */}
              <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden shadow-xs">
                <button
                  type="button"
                  onClick={() => setShowTechnicalDetails(!showTechnicalDetails)}
                  className="w-full p-4 flex items-center justify-between text-left hover:bg-slate-50 transition-colors"
                >
                  <div className="flex items-center gap-2">
                    {showTechnicalDetails ? (
                      <ChevronDown className="w-4 h-4 text-slate-500" />
                    ) : (
                      <ChevronRight className="w-4 h-4 text-slate-500" />
                    )}
                    <span className="text-xs font-bold text-slate-700 uppercase tracking-wider">
                      Advanced Technical Trace (JSON)
                    </span>
                  </div>
                  <span className="text-[11px] font-mono font-semibold text-indigo-600">
                    {showTechnicalDetails ? 'Collapse' : 'Expand'}
                  </span>
                </button>

                {showTechnicalDetails && (
                  <div className="p-4 pt-2 border-t border-slate-100 space-y-3 bg-slate-50/50">
                    {isRouteLikeRequest(activeDetail.parent.raw_user_query) && (
                      <div className="bg-white p-3 rounded-xl border border-slate-200 space-y-1">
                        <span className="text-[10px] text-slate-400 uppercase font-mono block">
                          Original Invoked API Route
                        </span>
                        <code className="text-xs font-mono text-indigo-700 block break-all">
                          {activeDetail.parent.raw_user_query}
                        </code>
                      </div>
                    )}
                    <p className="text-[11px] text-slate-500">
                      Raw JSON payload of parent audit record and child execution traces.
                    </p>
                    <pre className="bg-slate-900 text-indigo-100 p-3.5 rounded-xl text-[11px] font-mono overflow-x-auto max-h-72 leading-relaxed">
                      {JSON.stringify(activeDetail, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
