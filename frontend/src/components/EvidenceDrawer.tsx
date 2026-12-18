import React, { useState } from 'react';
import { createPortal } from 'react-dom';
import {
  X,
  Database,
  AlertTriangle,
  FileCheck,
  Hash,
  ShieldCheck,
  Clock,
  ChevronDown,
  ChevronRight,
  Info,
  MapPin,
  Building2,
  SlidersHorizontal,
  FileText,
  Tag,
} from 'lucide-react';
import { GatewayQueryResponse } from '../types/gateway';
import { ConflictRecord } from '../types/operational';

interface EvidenceDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  queryResponse: GatewayQueryResponse | null;
  userRole: string;
}

export function getFriendlyToolName(rawToolName?: string | null): string {
  if (!rawToolName) return 'Grounded Query Execution';
  const name = rawToolName.toLowerCase();
  if (name.includes('consumer_upstream_hierarchy') || name === 'get_consumer_hierarchy') {
    return 'Trace Supply Source (Consumer Upstream Hierarchy)';
  }
  if (name.includes('transformer_hierarchy')) {
    return 'Distribution Transformer Hierarchy Lookup';
  }
  if (name.includes('pole_connected_consumers')) {
    return 'Connected Consumers by Distribution Pole';
  }
  if (name.includes('search_assets') || name.includes('area_assets')) {
    return 'Search GIS Network Assets by Area';
  }
  if (name.includes('poles_by_transformer') || name.includes('transformer_poles')) {
    return 'Transformer Connected Poles Retrieval';
  }
  if (name.includes('consumer_outage_status')) {
    return 'Consumer Outage & Service Verification';
  }
  if (name.includes('outage_details')) {
    return 'OMS Outage Incident & Crew Restoration Details';
  }
  if (name.includes('substation_tree') || name.includes('substation_downstream')) {
    return 'Explore Connected Customers (Downstream Tree)';
  }
  return rawToolName;
}

function classifyEntityId(id: string): { label: string; color: string } {
  const upper = id.toUpperCase();
  if (upper.startsWith('CONS-')) return { label: 'Consumer', color: 'text-brand-700 bg-brand-50 border-brand-200' };
  if (upper.startsWith('CONN-')) return { label: 'Connection', color: 'text-amber-800 bg-amber-50 border-amber-200' };
  if (upper.startsWith('POL-') || upper.startsWith('P-')) return { label: 'Pole', color: 'text-emerald-700 bg-emerald-50 border-emerald-200' };
  if (upper.startsWith('DTS-') || upper.startsWith('TR-')) return { label: 'Transformer', color: 'text-sky-700 bg-sky-50 border-sky-200' };
  if (upper.startsWith('FDR-')) return { label: 'Feeder', color: 'text-violet-700 bg-violet-50 border-violet-200' };
  if (upper.startsWith('SUB-')) return { label: 'Substation', color: 'text-purple-700 bg-purple-50 border-purple-200' };
  if (upper.startsWith('OUT-')) return { label: 'Outage', color: 'text-rose-700 bg-rose-50 border-rose-200' };
  if (upper.startsWith('WO-')) return { label: 'Work Order', color: 'text-orange-700 bg-orange-50 border-orange-200' };
  if (upper.startsWith('COMP-') || upper.startsWith('CMP-')) return { label: 'Complaint', color: 'text-amber-800 bg-amber-50 border-amber-200' };
  return { label: 'Record', color: 'text-slate-700 bg-slate-100 border-slate-200' };
}

export const EvidenceDrawer: React.FC<EvidenceDrawerProps> = ({
  isOpen,
  onClose,
  queryResponse,
  userRole,
}) => {
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false);

  if (!isOpen || !queryResponse) return null;

  const rawData = queryResponse.raw_tool_data;
  const toolName = queryResponse.grounded_response?.evidence_summary?.tool_invoked || queryResponse.resolved_intent;
  const friendlyTool = getFriendlyToolName(toolName);
  const sourceIds: string[] = queryResponse.grounded_response?.evidence_summary?.source_record_ids || [];
  const conflicts: ConflictRecord[] = rawData?.detected_conflicts || queryResponse.detected_conflicts || [];

  const dataPayload = rawData?.data || rawData || {};
  const division = dataPayload.division_id || dataPayload.division || rawData?.substation?.division_id || rawData?.consumer?.division_id;
  const area = dataPayload.area_id || dataPayload.area_name || rawData?.substation?.area_id;
  const topologyStatus = dataPayload.topology_status || rawData?.topology_status;
  const coordinates =
    dataPayload.latitude && dataPayload.longitude
      ? `${Number(dataPayload.latitude).toFixed(4)}° N, ${Number(dataPayload.longitude).toFixed(4)}° E`
      : rawData?.substation?.latitude && rawData?.substation?.longitude
      ? `${Number(rawData.substation.latitude).toFixed(4)}° N, ${Number(rawData.substation.longitude).toFixed(4)}° E`
      : null;

  const extractedFilters: Array<{ label: string; value: string }> = [];
  const candidateParams =
    (queryResponse.tool_traces && queryResponse.tool_traces[0]?.tool_parameters) ||
    rawData?.arguments ||
    rawData?.parameters ||
    rawData?.tool_parameters;

  if (candidateParams && typeof candidateParams === 'object') {
    Object.entries(candidateParams).forEach(([k, v]) => {
      if (v !== undefined && v !== null) {
        extractedFilters.push({ label: k, value: String(v) });
      }
    });
  }

  const drawerContent = (
    <div className="fixed inset-0 z-[2000] overflow-hidden bg-slate-950/40 backdrop-blur-[2px] flex justify-end transition-opacity">
      <div className="w-full max-w-2xl bg-white border-l border-slate-200 h-full flex flex-col shadow-2xl text-slate-900">
        {/* Drawer Header */}
        <div className="p-5 border-b border-slate-200 flex items-center justify-between bg-white shrink-0">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-brand-50 border border-brand-200 flex items-center justify-center text-brand-600">
              <Database className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#172630]">Source Evidence & Provenance</h2>
              <p className="text-xs text-[#60717d]">
                Grounding records behind Request ID{' '}
                <span className="font-mono font-semibold text-brand-600">{queryResponse.request_id.slice(0, 8)}</span>
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            aria-label="Close drawer"
            className="p-2 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Content Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-5 bg-[#f8fafc]">
          {/* Section 1: Query Result Summary */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-xs font-bold text-slate-600 flex items-center gap-2 uppercase tracking-wider">
                <FileText className="w-3.5 h-3.5 text-indigo-600" />
                <span>Query Result Summary</span>
              </h3>
              <span className="text-[11px] font-mono font-semibold px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                {friendlyTool}
              </span>
            </div>

            <div className="space-y-1">
              <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider block">Operator Query</span>
              <p className="text-xs font-mono bg-slate-50 p-3 rounded-xl border border-slate-200 text-slate-800">
                "{queryResponse.user_query}"
              </p>
            </div>

            <div className="space-y-1">
              <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider block">Grounded Response Summary</span>
              <div className="text-xs text-slate-700 bg-slate-50 p-3.5 rounded-xl border border-slate-200 leading-relaxed">
                {(queryResponse.summary || queryResponse.explanation)
                  .replace(/\s*\[CONFLICTS DETECTED:[^\]]+\]/g, '')
                  .replace(/\s*Attention:\s*\d+\s*cross-system[^.]+\[[^\]]+\]\./g, '')
                  .trim()}
              </div>
            </div>
          </div>

          {/* Section 2: Gateway Tool Provenance */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs">
            <h3 className="text-xs font-bold text-slate-600 flex items-center gap-2 uppercase tracking-wider">
              <FileCheck className="w-3.5 h-3.5 text-indigo-600" />
              <span>Gateway Tool Provenance</span>
            </h3>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-400 block uppercase">Tool Invoked</span>
                <span className="font-mono font-semibold text-indigo-700 truncate block mt-0.5" title={toolName || 'N/A'}>
                  {toolName || 'N/A'}
                </span>
              </div>
              <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-400 block uppercase">Policy Decision</span>
                <span
                  className={`font-mono font-bold mt-0.5 block ${
                    queryResponse.policy_decision === 'PERMIT' ? 'text-emerald-700' : 'text-rose-700'
                  }`}
                >
                  {queryResponse.policy_decision}
                </span>
              </div>
              <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-400 block uppercase">Execution Status</span>
                <span className="font-mono font-semibold text-slate-800 mt-0.5 block">
                  {queryResponse.overall_status || (queryResponse.policy_decision === 'DENY' ? 'DENIED' : 'SUCCESS')}
                </span>
              </div>
              <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-400 block uppercase">Execution Latency</span>
                <span className="font-mono font-semibold text-slate-800 flex items-center gap-1 mt-0.5">
                  <Clock className="w-3 h-3 text-slate-400" />
                  {queryResponse.execution_time_ms} ms
                </span>
              </div>
            </div>
          </div>

          {/* Section 3: Entity & Geographic Context */}
          {(division || area || topologyStatus || coordinates) && (
            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs">
              <h3 className="text-xs font-bold text-slate-600 flex items-center gap-2 uppercase tracking-wider">
                <MapPin className="w-3.5 h-3.5 text-emerald-600" />
                <span>Entity & Geographic Context</span>
              </h3>
              <div className="grid grid-cols-2 gap-3 text-xs">
                {division && (
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 block uppercase">Division Scope</span>
                    <span className="font-mono font-semibold text-slate-800 flex items-center gap-1.5 mt-0.5">
                      <Building2 className="w-3.5 h-3.5 text-indigo-600" />
                      {division}
                    </span>
                  </div>
                )}
                {area && (
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 block uppercase">Area / Circle Boundary</span>
                    <span className="font-mono font-semibold text-slate-800 flex items-center gap-1.5 mt-0.5">
                      <MapPin className="w-3.5 h-3.5 text-emerald-600" />
                      {area}
                    </span>
                  </div>
                )}
                {topologyStatus && (
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 block uppercase">Topology State</span>
                    <span
                      className={`font-mono font-bold text-[11px] px-2 py-0.5 rounded-full inline-block mt-1 border ${
                        topologyStatus === 'CONNECTED'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : 'bg-amber-50 text-amber-800 border-amber-200'
                      }`}
                    >
                      {topologyStatus}
                    </span>
                  </div>
                )}
                {coordinates && (
                  <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
                    <span className="text-[10px] font-semibold text-slate-400 block uppercase">Spatial Coordinates</span>
                    <span className="font-mono text-slate-700 text-[11px] block mt-0.5">{coordinates}</span>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Section 4: Execution Filters & Parameters */}
          {extractedFilters.length > 0 && (
            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs">
              <h3 className="text-xs font-bold text-slate-600 flex items-center gap-2 uppercase tracking-wider">
                <SlidersHorizontal className="w-3.5 h-3.5 text-violet-600" />
                <span>Execution Filters & Parameters</span>
              </h3>
              <div className="overflow-x-auto border border-slate-200 rounded-xl">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 text-[10px] text-slate-500 uppercase font-mono border-b border-slate-200">
                    <tr>
                      <th className="py-2 px-3">Parameter</th>
                      <th className="py-2 px-3">Bound Value</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {extractedFilters.map((f, idx) => (
                      <tr key={idx} className="hover:bg-slate-50">
                        <td className="py-2 px-3 font-mono font-semibold text-indigo-700 text-[11px]">{f.label}</td>
                        <td className="py-2 px-3 font-mono text-slate-800 text-[11px]">{f.value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Section 5: Data Provenance & Synthetic Data Disclosure */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-2.5 shadow-xs">
            <div className="flex items-center gap-2 text-xs font-bold text-slate-600 uppercase tracking-wider">
              <Info className="w-3.5 h-3.5 text-sky-600" />
              <span>Data Provenance & Disclosure</span>
            </div>
            <div className="text-xs text-sky-900 leading-relaxed bg-sky-50 border border-sky-200 p-3.5 rounded-xl space-y-1.5">
              <p className="font-semibold text-sky-950">
                Synthetic Utility Data Environment:
              </p>
              <p className="text-[11px] text-sky-900">
                All electrical distribution network entities, consumer accounts, outage tickets, and work orders
                are deterministically generated synthetic test fixtures modeled on the Visakhapatnam urban/suburban grid hierarchy.
                No real customer Personally Identifiable Information (PII) or production SCADA data is stored or accessed.
              </p>
              <div className="pt-1.5 flex flex-wrap gap-2 text-[11px] font-mono text-sky-800 border-t border-sky-200/80">
                <span>Logical Schemas:</span>
                <span className="font-semibold">network_gis</span>
                <span>•</span>
                <span className="font-semibold">cis</span>
                <span>•</span>
                <span className="font-semibold">oms</span>
                <span>•</span>
                <span className="font-semibold">wfm</span>
                <span>•</span>
                <span className="font-semibold">audit</span>
              </div>
            </div>
          </div>

          {/* Section 6: Role-Based Data Minimization Boundary */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-2.5 shadow-xs">
            <div className="flex items-center gap-2 text-xs font-bold text-slate-600 uppercase tracking-wider">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
              <span>Role-Based Data Minimization Boundary</span>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Caller role <span className="font-mono text-indigo-700 font-semibold">{userRole}</span>{' '}
              is enforced by PostgreSQL query projection within the synthetic, read-only environment. Unauthorized personal PII and tariff loads are excluded at the database layer.
            </p>
            {userRole === 'customer_service' && (
              <div className="text-xs bg-sky-50 text-sky-900 border border-sky-200 p-3 rounded-xl">
                Customer Service minimization active: Consumer name, billing premises address, contact phone, tariff category, and meter serial numbers are redacted.
              </div>
            )}
            {(userRole === 'field_engineer' || userRole === 'auditor') && (
              <div className="text-xs bg-emerald-50 text-emerald-900 border border-emerald-200 p-3 rounded-xl">
                Engineering minimization active: Consumer name, billing address, and contact phone are redacted. Technical meter serial numbers and electrical phase specs are preserved.
              </div>
            )}
            {userRole === 'control_room' && (
              <div className="text-xs bg-indigo-50 text-indigo-900 border border-indigo-200 p-3 rounded-xl">
                Control Room Operator privileges active: System-wide grid visibility across all divisions within the synthetic, read-only demonstration environment.
              </div>
            )}
          </div>

          {/* Section 7: Underlying Source Record Identifiers */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold text-slate-600 flex items-center gap-2 uppercase tracking-wider">
                <Hash className="w-3.5 h-3.5 text-indigo-600" />
                <span>Supporting Source Record Identifiers</span>
              </h3>
              <span className="text-[11px] bg-slate-100 text-slate-700 border border-slate-200 px-2.5 py-0.5 rounded-full font-mono font-semibold">
                {sourceIds.length} {sourceIds.length === 1 ? 'record' : 'records'}
              </span>
            </div>

            {sourceIds.length === 0 ? (
              <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-600 space-y-1">
                <div className="flex items-center gap-2 text-slate-800 font-semibold">
                  <Info className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                  <span>No underlying source records returned</span>
                </div>
                <p className="text-[11px] text-slate-600 leading-normal pl-5">
                  {queryResponse.policy_decision === 'DENY'
                    ? 'No source records were retrieved because the request was blocked by gateway policy before database query execution.'
                    : queryResponse.overall_status === 'FAILED'
                    ? 'No source records were retrieved due to an execution failure during query dispatch.'
                    : 'The operation completed without generating or returning individual entity record identifiers (e.g. general status check or empty filter match).'}
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {sourceIds.map((id) => {
                  const classification = classifyEntityId(id);
                  return (
                    <div
                      key={id}
                      className="p-2.5 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between gap-2"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <Tag className="w-3 h-3 text-slate-400 shrink-0" />
                        <span className="font-mono text-xs font-semibold text-slate-800 truncate">{id}</span>
                      </div>
                      <span className={`text-[10px] font-mono uppercase px-2 py-0.5 rounded-full border shrink-0 ${classification.color}`}>
                        {classification.label}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Section 8: Operational Conflicts Callout */}
          {conflicts.length > 0 && (
            <div className="bg-amber-50 border border-amber-200 rounded-2xl p-5 space-y-3">
              <div className="flex items-center gap-2 text-xs font-bold text-amber-900 uppercase tracking-wider">
                <AlertTriangle className="w-4 h-4 text-amber-600" />
                <span>Detected Cross-System Discrepancies ({conflicts.length})</span>
              </div>
              <div className="space-y-2">
                {conflicts.map((c, i) => (
                  <div
                    key={i}
                    className="bg-white border border-amber-200 p-3.5 rounded-xl text-xs space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-amber-800 text-[11px]">
                        {c.conflict_code}
                      </span>
                      <span className="text-[10px] px-2 py-0.5 rounded-full font-bold uppercase bg-amber-100 border border-amber-300 text-amber-900">
                        {c.severity}
                      </span>
                    </div>
                    <p className="text-slate-700 text-xs leading-normal">{c.description}</p>
                    <div className="flex items-center gap-2 text-[11px] text-slate-500 pt-1 border-t border-slate-100">
                      <span>Systems: {c.source_systems_involved.join(' ↔ ')}</span>
                      <span>•</span>
                      <span>Verification Required: {c.verification_required ? 'YES (Manual)' : 'NO'}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Section 9: Advanced Technical Details */}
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
                  Advanced Technical Details (JSON Payload)
                </span>
              </div>
              <span className="text-[11px] font-mono font-semibold text-indigo-600">
                {showTechnicalDetails ? 'Collapse' : 'Expand'}
              </span>
            </button>

            {showTechnicalDetails && (
              <div className="p-4 pt-2 border-t border-slate-100 space-y-2.5 bg-slate-50/50">
                <p className="text-[11px] text-slate-500">
                  Raw unmodified payload from repository execution for audit verification.
                </p>
                <pre className="bg-slate-900 text-indigo-100 p-3.5 rounded-xl text-[11px] font-mono overflow-x-auto max-h-72 leading-relaxed">
                  {JSON.stringify(rawData || queryResponse.grounded_response, null, 2)}
                </pre>
              </div>
            )}
          </div>
        </div>

        {/* Drawer Footer */}
        <div className="p-3.5 bg-white border-t border-slate-200 text-xs text-slate-500 flex items-center justify-between px-6 shrink-0">
          <span className="font-mono text-[11px] text-slate-400">Append-Only Immutable Audit Log</span>
          <button
            onClick={onClose}
            className="px-4 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-800 rounded-xl text-xs font-semibold transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(drawerContent, document.body) : drawerContent;
};
