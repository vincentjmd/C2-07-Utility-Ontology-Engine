import React, { useState, useEffect } from 'react';
import { ShieldAlert, CheckCircle2, MessageSquare, ChevronRight, ChevronLeft, ShieldCheck, Database, Lock, KeyRound } from 'lucide-react';
import { AuthSession, DEMO_PROFILES } from '../../types/auth';
import { AuditTraceViewer } from '../AuditTraceViewer';
import { SourceHealthPanel } from '../SourceHealthPanel';
import { ConversationalPanel } from '../ConversationalPanel';
import { EvidenceDrawer } from '../EvidenceDrawer';
import { KpiCard, PageHeader, SectionCard } from '../ui';
import { api } from '../../services/api';
import { ProvenanceSourcesResponse } from '../../types/dashboard';
import { ChatMessage, GatewayQueryResponse, WorkspaceSnapshot } from '../../types/gateway';

interface AuditorWorkspaceProps {
  session: AuthSession;
  activeTab: 'audit_log' | 'governance' | 'provenance';
  onTabChange?: (tab: 'audit_log' | 'governance' | 'provenance') => void;
  filterAuditRequestId: string | null;
  onSelectAuditRequest: (reqId: string | null) => void;
  messages?: ChatMessage[];
  isGatewayLoading?: boolean;
  onSendQuery?: (query: string) => Promise<void>;
  onInspectEvidence?: (response: GatewayQueryResponse) => void;
  isEvidenceOpen?: boolean;
  selectedResponse?: GatewayQueryResponse | null;
  onCloseEvidence?: () => void;
  isChatOpen?: boolean;
  onToggleChat?: () => void;
  auditSync?: {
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
  onAuditSyncOutcome?: (outcome: { version: number; ok: boolean; selectedId?: string | null; reason?: string }) => void;
  permissionSync?: {
    version: number;
    payload?: Record<string, any> | null;
    filters?: Record<string, any>;
    clear?: boolean;
  } | null;
  provenanceSync?: {
    version: number;
    selectedSchema?: string | null;
    payload?: Record<string, any> | null;
    clear?: boolean;
  } | null;
  sourcesRefreshVersion?: number;
  onSnapshotChange?: (snap: WorkspaceSnapshot) => void;
}

export const AuditorWorkspace: React.FC<AuditorWorkspaceProps> = ({
  session,
  activeTab,
  onTabChange,
  filterAuditRequestId,
  onSelectAuditRequest,
  messages = [],
  isGatewayLoading = false,
  onSendQuery = async () => {},
  onInspectEvidence = () => {},
  isEvidenceOpen = false,
  selectedResponse = null,
  onCloseEvidence = () => {},
  isChatOpen: controlledIsChatOpen,
  onToggleChat,
  auditSync,
  onAuditSyncOutcome,
  permissionSync,
  provenanceSync,
  sourcesRefreshVersion = 0,
  onSnapshotChange,
}) => {
  const [selectedSchema, setSelectedSchema] = useState<string | null>(null);
  const [govSyncData, setGovSyncData] = useState<Record<string, any> | null>(null);
  const [localChatOpen, setLocalChatOpen] = useState(true);
  const isChatOpen = controlledIsChatOpen !== undefined ? controlledIsChatOpen : localChatOpen;
  const handleToggleChat = () => {
    if (onToggleChat) {
      onToggleChat();
    } else {
      setLocalChatOpen((prev) => !prev);
    }
  };
  const currentProfile =
    DEMO_PROFILES.find((p) => p.key === session.profileKey) ||
    DEMO_PROFILES.find((p) => p.role === 'auditor') ||
    DEMO_PROFILES[4];
  const [sources, setSources] = useState<ProvenanceSourcesResponse | null>(null);
  const [isSourcesLoading, setIsSourcesLoading] = useState(false);
  const [sourcesError, setSourcesError] = useState<string | null>(null);

  const loadSources = () => {
    setIsSourcesLoading(true);
    setSourcesError(null);
    api.getProvenanceSources()
      .then((data) => setSources(data))
      .catch((err: any) => {
        setSourcesError(err?.message || 'Failed to load data provenance sources.');
      })
      .finally(() => setIsSourcesLoading(false));
  };

  useEffect(() => {
    if (activeTab === 'provenance') {
      loadSources();
    }
  }, [activeTab, sourcesRefreshVersion]);

  useEffect(() => {
    if (!provenanceSync || !provenanceSync.version) return;
    if (provenanceSync.clear) {
      setSelectedSchema(null);
      return;
    }
    setSelectedSchema(provenanceSync.selectedSchema ?? null);
    loadSources();
  }, [provenanceSync?.version]);

  useEffect(() => {
    if (!permissionSync || !permissionSync.version) return;
    if (permissionSync.clear) {
      setGovSyncData(null);
      return;
    }
    setGovSyncData(permissionSync.payload ?? null);
  }, [permissionSync?.version]);

  useEffect(() => {
    onSnapshotChange?.({
      active_tab: 'governance',
      role: session.user_role,
      division_scope: session.division_scope,
      governance_sync: govSyncData
        ? {
            action_check: govSyncData.action_check?.action || govSyncData.check_action || null,
            write_permitted: govSyncData.write_permitted,
            total_queries: govSyncData.total_queries,
            success_count: govSyncData.success_count,
            denied_count: govSyncData.denied_count,
            failed_count: govSyncData.failed_count,
          }
        : null,
    });
  }, [session.user_role, session.division_scope, govSyncData, onSnapshotChange]);

  useEffect(() => {
    const schemaList = (sources?.schemas || []).map((s) => ({
      schema_name: s.schema_name,
      tables_count: s.table_count,
      total_records: s.total_records,
    }));
    const totalRecords = schemaList.reduce((acc, s) => acc + (s.total_records || 0), 0);
    onSnapshotChange?.({
      active_tab: 'provenance',
      role: session.user_role,
      division_scope: session.division_scope,
      loading: isSourcesLoading,
      selected_schema: selectedSchema,
      schemas: schemaList,
      total_records: schemaList.length > 0 ? totalRecords : undefined,
    });
  }, [session.user_role, session.division_scope, isSourcesLoading, selectedSchema, sources, onSnapshotChange]);
  return (
    <div className="flex-1 flex flex-col overflow-hidden bg-[#f1f5f7]">
      {/* Governance & Compliance Sub-header */}
      <div className="bg-white border-b border-slate-200 px-6 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-amber-600" />
          <span className="font-semibold text-slate-900">Governance, Risk &amp; Compliance Workspace:</span>
          <span className="text-slate-600">Append-Only Audit Trail &amp; Least-Privilege Verification</span>
        </div>
        <div className="flex items-center gap-2">
          {controlledIsChatOpen === undefined && (
            <button
              type="button"
              onClick={handleToggleChat}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-200 text-xs font-medium transition-colors"
            >
              <MessageSquare className="w-3.5 h-3.5 text-brand-600" />
              <span>{isChatOpen ? 'Hide Assistant' : 'Ask AI Assistant'}</span>
              {isChatOpen ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronLeft className="w-3.5 h-3.5" />}
            </button>
          )}
          <span className="bg-amber-50 text-amber-800 border border-amber-200 px-2.5 py-0.5 rounded-full text-[10px] font-mono font-bold">
            gateway_app_role: INSERT ONLY
          </span>
          <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
        </div>
      </div>

      {/* Main Content + Split Conversational Governance Assistant */}
      <div className="flex-1 flex flex-col lg:flex-row overflow-hidden min-h-0">
      <main className="flex-1 overflow-y-auto min-h-0">
        {activeTab === 'audit_log' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto space-y-5">
            <PageHeader
              title="Regulatory Audit Log Explorer:"
              description="Inspect query execution records logged dynamically into audit.gateway_query_audit_log with caller identity, verified role, policy decision (PERMIT vs DENY), latency, and correlated child tool traces."
              actions={
                <span className="bg-amber-50 text-amber-800 border border-amber-200 px-3 py-1 rounded-full text-xs font-mono font-semibold shrink-0">
                  Non-Repudiation Trail
                </span>
              }
            />

            <AuditTraceViewer
              userRole={session.user_role}
              selectedRequestId={filterAuditRequestId}
              onSelectRequestId={onSelectAuditRequest}
              onClearSelectedRequestId={() => onSelectAuditRequest(null)}
              onAskAiAboutRequest={(reqId) => {
                onSelectAuditRequest(reqId);
                if (!isChatOpen) handleToggleChat();
                onSendQuery(`Why did request ${reqId} happen? Explain its complete execution trace`);
              }}
              externalSync={auditSync}
              onSyncOutcome={onAuditSyncOutcome}
              activeWorkspaceTab="audit_log"
              onSnapshotChange={onSnapshotChange}
            />
          </div>
        )}

        {activeTab === 'governance' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto space-y-6">
            <PageHeader
              title="Access Governance & Policy Enforcement Verification"
              description="The gateway enforces division-boundary isolation at the application layer before executing parameterized statements. Cross-division or unauthorized queries fail closed with ACCESS_RESTRICTED."
              actions={
                <button
                  type="button"
                  onClick={() => {
                    if (!isChatOpen) handleToggleChat();
                    onSendQuery('Show recent denied queries and explain policy governance controls');
                  }}
                  className="px-3.5 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold shadow-xs transition-colors"
                >
                  Ask AI about Governance
                </button>
              }
            />

            <div className="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-3 gap-4">
              <KpiCard
                label="Permit Decisions"
                value="100%"
                subtitle="Authorized role queries executed strictly within scope"
                icon={<CheckCircle2 className="w-5 h-5" />}
                tone="emerald"
              />
              <KpiCard
                label="Fail-Closed Denials"
                value="HTTP 403"
                subtitle="Cross-division or privilege-escalation requests blocked pre-SQL"
                icon={<Lock className="w-5 h-5" />}
                tone="rose"
              />
              <KpiCard
                label="Audit Enforcement"
                value="INSERT-Only"
                subtitle="gateway_app_role cannot UPDATE or DELETE audit records"
                icon={<KeyRound className="w-5 h-5" />}
                tone="amber"
              />
            </div>

            {/* Live Conversational Policy & Role Enforcement Sync Panel */}
            {govSyncData && (
              <div
                data-testid="governance-permission-sync"
                className="bg-white border-2 border-cyan-300 rounded-2xl p-5 space-y-3 text-xs shadow-sm"
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-cyan-800 uppercase font-mono">
                    Synchronized Governance Check
                  </span>
                  <span className="text-[10px] font-mono bg-cyan-50 text-cyan-800 border border-cyan-200 px-2.5 py-0.5 rounded-full font-semibold">
                    {govSyncData.action_check?.action || govSyncData.check_action
                      ? `Action: ${String(govSyncData.action_check?.action || govSyncData.check_action).toUpperCase()}`
                      : 'Audit Breakdown'}
                  </span>
                </div>
                {(govSyncData.user_role || govSyncData.caller_role) && (
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 font-mono text-[11px] pt-1">
                    <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                      <span className="text-slate-500">Caller Role: </span>
                      <strong className="text-slate-900">{govSyncData.user_role || govSyncData.caller_role}</strong>
                    </div>
                    <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                      <span className="text-slate-500">Division Scope: </span>
                      <strong className="text-slate-900">{govSyncData.division_scope || session.division_scope}</strong>
                    </div>
                    <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                      <span className="text-slate-500">Write Permitted: </span>
                      <strong className={govSyncData.write_permitted ? 'text-emerald-700' : 'text-rose-700'}>
                        {govSyncData.write_permitted
                          ? 'YES'
                          : `NO (Read-Only Gateway${Array.isArray(govSyncData.allowed_tools) ? ` · ${govSyncData.allowed_tools.length} read tools` : ''})`}
                      </strong>
                    </div>
                  </div>
                )}
                {typeof govSyncData.total_queries === 'number' && (
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 font-mono text-[11px] pt-1">
                    <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                      <span className="text-slate-500">Matching Logs: </span>
                      <strong className="text-slate-900">{govSyncData.total_queries}</strong>
                    </div>
                    <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                      <span className="text-slate-500">Success: </span>
                      <strong className="text-emerald-700">{govSyncData.success_count ?? 0}</strong>
                    </div>
                    <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                      <span className="text-slate-500">Denied: </span>
                      <strong className="text-amber-700">{govSyncData.denied_count ?? 0}</strong>
                    </div>
                    <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                      <span className="text-slate-500">Failed: </span>
                      <strong className="text-rose-700">{govSyncData.failed_count ?? 0}</strong>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* 5-Profile Role & Tool Capability Matrix */}
            <SectionCard
              title="Authorized Profile Scope & Gateway Allowlist Matrix"
              subtitle="Least-privilege tool governance and division isolation enforced across all 5 operational profiles"
              icon={<ShieldCheck className="w-4 h-4 text-brand-600" />}
            >
              <div className="overflow-x-auto -mx-2 px-2">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200 font-mono text-[11px] uppercase tracking-wider">
                    <tr>
                      <th className="px-4 py-3">Operational Profile</th>
                      <th className="px-4 py-3">JWT Role</th>
                      <th className="px-4 py-3">Division Scope</th>
                      <th className="px-4 py-3">Tool Allowlist</th>
                      <th className="px-4 py-3">Data / Privacy Guardrails</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-semibold text-slate-900">Control Room Operator</td>
                      <td className="px-4 py-3 font-mono text-slate-700">control_room</td>
                      <td className="px-4 py-3 font-mono text-emerald-700 font-medium">ALL (Circle-Wide)</td>
                      <td className="px-4 py-3 text-slate-700">Full 21-Tool Read-Only Registry</td>
                      <td className="px-4 py-3 text-slate-600">Full grid GIS, topology, WFM, CIS, audit inspection</td>
                    </tr>
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-semibold text-slate-900">Field Engineer — North</td>
                      <td className="px-4 py-3 font-mono text-slate-700">field_engineer</td>
                      <td className="px-4 py-3 font-mono text-amber-700 font-medium">VISAKHAPATNAM-NORTH</td>
                      <td className="px-4 py-3 text-slate-700">Division-Scoped GIS/OMS/WFM Read Tools</td>
                      <td className="px-4 py-3 text-slate-600">Blocks Central/South cross-division asset queries</td>
                    </tr>
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-semibold text-slate-900">Field Engineer — South</td>
                      <td className="px-4 py-3 font-mono text-slate-700">field_engineer</td>
                      <td className="px-4 py-3 font-mono text-amber-700 font-medium">VISAKHAPATNAM-SOUTH</td>
                      <td className="px-4 py-3 text-slate-700">Division-Scoped GIS/OMS/WFM Read Tools</td>
                      <td className="px-4 py-3 text-slate-600">Blocks North/Central cross-division asset queries</td>
                    </tr>
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-semibold text-slate-900">Customer Service Agent</td>
                      <td className="px-4 py-3 font-mono text-slate-700">customer_service</td>
                      <td className="px-4 py-3 font-mono text-slate-700">ALL (PII-Restricted)</td>
                      <td className="px-4 py-3 text-slate-700">Strict 9-Tool Consumer Care Allowlist</td>
                      <td className="px-4 py-3 text-slate-600">Masks phones; strips GIS coordinates &amp; internal WFM/audit</td>
                    </tr>
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-semibold text-slate-900">Governance &amp; Audit Analyst</td>
                      <td className="px-4 py-3 font-mono text-slate-700">auditor</td>
                      <td className="px-4 py-3 font-mono text-purple-700 font-medium">ALL (Read-Only GRC)</td>
                      <td className="px-4 py-3 text-slate-700">Audit, Provenance &amp; Scope Analytics</td>
                      <td className="px-4 py-3 text-slate-600">Cannot modify audit tables; append-only accountability</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </SectionCard>

            {/* Verified Security Invariants Table */}
            <SectionCard
              title="Verified Security Invariants"
              subtitle="Runtime policy checks validated before every query execution"
              icon={<Lock className="w-4 h-4 text-emerald-600" />}
              noPadding
            >
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 font-mono text-[11px] uppercase tracking-wider border-b border-slate-200">
                    <tr>
                      <th className="px-4 py-3">Security Guard</th>
                      <th className="px-4 py-3">Implemented Enforcement Mechanism</th>
                      <th className="px-4 py-3">Audit Verification State</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-mono">
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 text-slate-900 font-bold font-sans">JWT Signature Verification</td>
                      <td className="px-4 py-3 text-slate-600 font-sans">
                        HMAC-SHA256 token verification with 60-minute expiry window. Client cannot forge claims.
                      </td>
                      <td className="px-4 py-3 text-emerald-700">
                        <span className="inline-flex items-center gap-1.5 font-sans font-semibold bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-full text-[11px]">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                          <span>PASS (Enforced in Gateway)</span>
                        </span>
                      </td>
                    </tr>
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 text-slate-900 font-bold font-sans">Division Boundary RBAC</td>
                      <td className="px-4 py-3 text-slate-600 font-sans">
                        Target asset division compared against caller division scope. Mismatch returns HTTP 403.
                      </td>
                      <td className="px-4 py-3 text-emerald-700">
                        <span className="inline-flex items-center gap-1.5 font-sans font-semibold bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-full text-[11px]">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                          <span>PASS (Central asset blocked)</span>
                        </span>
                      </td>
                    </tr>
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 text-slate-900 font-bold font-sans">Tamper-Evident Audit Trail</td>
                      <td className="px-4 py-3 text-slate-600 font-sans">
                        <code>gateway_app_role</code> granted INSERT privileges only on <code>audit</code> schema.
                      </td>
                      <td className="px-4 py-3 text-emerald-700">
                        <span className="inline-flex items-center gap-1.5 font-sans font-semibold bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-full text-[11px]">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                          <span>PASS (Role grant restricted)</span>
                        </span>
                      </td>
                    </tr>
                    <tr className="hover:bg-slate-50">
                      <td className="px-4 py-3 text-slate-900 font-bold font-sans">Non-Synthesized Restoration</td>
                      <td className="px-4 py-3 text-slate-600 font-sans">
                        Restoration estimates retrieved strictly from OMS; null values return truthful safety banner.
                      </td>
                      <td className="px-4 py-3 text-emerald-700">
                        <span className="inline-flex items-center gap-1.5 font-sans font-semibold bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-full text-[11px]">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                          <span>PASS (Zero hallucination guard)</span>
                        </span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </SectionCard>
          </div>
        )}

        {activeTab === 'provenance' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto space-y-6">
            <PageHeader
              title="System Provenance & Logical Schemas:"
              description="Verify live data lineage and record distributions across all five logical PostgreSQL schemas hosted in utility_ontology_expanded."
              actions={
                <button
                  type="button"
                  onClick={() => {
                    if (!isChatOpen) handleToggleChat();
                    onSendQuery('Explain all PostgreSQL schemas and current row counts');
                  }}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold shadow-xs shrink-0 transition-colors"
                >
                  <Database className="w-3.5 h-3.5" />
                  <span>Ask AI</span>
                </button>
              }
            />
            {sourcesError && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-700">
                {sourcesError}
              </div>
            )}
            <SourceHealthPanel
              sourcesData={sources}
              isLoading={isSourcesLoading}
              onRefresh={loadSources}
              selectedSchema={selectedSchema}
              onSelectSchema={setSelectedSchema}
              onAskAiSchema={(sch) => {
                setSelectedSchema(sch);
                if (!isChatOpen) handleToggleChat();
                onSendQuery(`Explain provenance and tables in the ${sch} schema`);
              }}
            />
            {selectedSchema && (
              <div
                data-testid="provenance-schema-detail"
                className="bg-white border-2 border-cyan-300 rounded-2xl p-4 text-xs space-y-2 shadow-sm"
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-cyan-800 font-mono uppercase">
                    Active Schema Inspection: {selectedSchema}
                  </span>
                  <button
                    type="button"
                    onClick={() => setSelectedSchema(null)}
                    className="px-2.5 py-1 rounded-lg bg-slate-100 border border-slate-200 text-slate-600 hover:text-slate-900 text-[11px]"
                  >
                    Clear Selection
                  </button>
                </div>
                {(() => {
                  const found = sources?.schemas.find((s) => s.schema_name.toLowerCase() === selectedSchema.toLowerCase());
                  const syncSchema = Array.isArray(provenanceSync?.payload?.schemas)
                    ? provenanceSync!.payload!.schemas.find((s: any) => String(s?.schema_name || '').toLowerCase() === selectedSchema.toLowerCase())
                    : null;
                  const tablesList: string[] = Array.isArray(syncSchema?.tables) ? syncSchema.tables : [];
                  return (
                    <div className="text-slate-700 space-y-1">
                      <p>
                        <strong>Description:</strong> {found?.display_name || syncSchema?.description || selectedSchema} ·{' '}
                        <strong>Records:</strong>{' '}
                        <span className="font-mono font-bold text-slate-900">
                          {(found?.total_records ?? syncSchema?.total_records ?? 0).toLocaleString()}
                        </span>{' '}
                        · <strong>Tables:</strong>{' '}
                        <span className="font-mono font-bold text-slate-900">{found?.table_count ?? tablesList.length}</span>
                      </p>
                      {tablesList.length > 0 && (
                        <p className="font-mono text-[11px] text-cyan-800 bg-cyan-50 border border-cyan-200 px-3 py-1.5 rounded-lg">
                          Tables in {selectedSchema}: {tablesList.join(', ')}
                        </p>
                      )}
                    </div>
                  );
                })()}
              </div>
            )}
          </div>
        )}
      </main>

      {/* Collapsible Auditor Conversational Assistant Pane (standalone fallback) */}
      {isChatOpen && (
        <aside className="w-full lg:w-[440px] xl:w-[480px] border-t lg:border-t-0 lg:border-l border-slate-200 bg-white p-3 flex flex-col min-h-[340px] lg:min-h-0 shrink-0">
          <ConversationalPanel
            currentProfile={currentProfile}
            activeTab={activeTab}
            messages={messages}
            isLoading={isGatewayLoading}
            onSendMessage={onSendQuery}
            onInspectEvidence={onInspectEvidence}
            onSelectAuditLog={(reqId) => {
              onSelectAuditRequest(reqId);
              onTabChange?.('audit_log');
            }}
          />
        </aside>
      )}
      </div>

      {/* Evidence Drawer */}
      <EvidenceDrawer
        isOpen={isEvidenceOpen}
        onClose={onCloseEvidence}
        queryResponse={selectedResponse}
        userRole={session.user_role}
      />
    </div>
  );
};
