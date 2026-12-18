import React, { useState, useMemo } from 'react';
import {
  ShieldCheck,
  ShieldAlert,
  AlertTriangle,
  CheckCircle2,
  Download,
  Search,
  Filter,
  Layers,
  MapPin,
  Building,
  Zap,
  Box,
  Home,
  User,
  Wrench,
  AlertCircle,
  FileCheck,
  Compass,
  SlidersHorizontal,
  Ban,
  XCircle,
} from 'lucide-react';
import { GatewayQueryResponse } from '../types/gateway';
import { DemoProfile } from '../types/auth';
import {
  BoundedTableCard,
  DetailFieldRow,
  DetailSectionList,
  MarkdownText,
  extractAssetInspection,
  extractRangeModel,
  findStepData,
  formatRoleLabel,
  formatTimestampIST,
} from './assistant';

interface StructuredResultViewProps {
  response: GatewayQueryResponse;
  currentProfile: DemoProfile;
  onInspectEvidence?: (response: GatewayQueryResponse) => void;
  onLocateAsset?: (assetId: string, lat?: number, lon?: number) => void;
  onSelectAuditLog?: (requestId: string) => void;
  onSendFollowUp?: (query: string) => void;
  onNavigateFeature?: (
    targetTab: string,
    selection?: {
      consumerId?: string;
      workOrderId?: string;
      complaintId?: string;
      assetId?: string;
    }
  ) => void;
}

const RangeConstraintBadgeStrip: React.FC<{ response: GatewayQueryResponse; rawData: any }> = ({
  response,
  rawData,
}) => {
  const model = extractRangeModel(response, rawData);
  if (!model) {
    return null;
  }

  const lowerBracket = model.lowerInclusive ? '[' : '(';
  const upperBracket = model.upperInclusive ? ']' : ')';
  const unitSuffix = model.unit ? ` ${model.unit}` : '';
  const hasNumericOrDateBounds = model.lowerBound !== null || model.upperBound !== null;
  const boundIntervalLabel = hasNumericOrDateBounds
    ? `${lowerBracket}${model.lowerBound !== null ? `${model.lowerBound}${unitSuffix}` : '−∞'} to ${
        model.upperBound !== null ? `${model.upperBound}${unitSuffix}` : '+∞'
      }${upperBracket}`
    : null;

  const rows: DetailFieldRow[] = [
    { label: 'Attribute', value: model.attribute, mono: true, tone: 'brand' },
    {
      label: 'Lower Bound',
      value:
        model.lowerBound !== null
          ? `${model.lowerBound}${unitSuffix} (${model.lowerInclusive ? 'Inclusive' : 'Exclusive'})`
          : null,
      mono: true,
    },
    {
      label: 'Upper Bound',
      value:
        model.upperBound !== null
          ? `${model.upperBound}${unitSuffix} (${model.upperInclusive ? 'Inclusive' : 'Exclusive'})`
          : null,
      mono: true,
    },
    { label: 'Interval Notation', value: boundIntervalLabel, mono: true },
    { label: 'Unit', value: model.unit, mono: true },
    {
      label: 'ID Range',
      value:
        model.minCustomerId && model.maxCustomerId
          ? `${model.minCustomerId} to ${model.maxCustomerId}`
          : null,
      mono: true,
    },
    {
      label: 'Matching Records',
      value: model.totalMatches !== null ? Number(model.totalMatches).toLocaleString() : null,
      mono: true,
      tone: 'brand',
    },
    {
      label: 'Observed Min / Max',
      value:
        model.observedMin !== null && model.observedMax !== null
          ? `${model.observedMin} to ${model.observedMax}`
          : null,
      mono: true,
    },
  ];

  return (
    <DetailSectionList
      testId="range-constraint-summary"
      title={`Range Filter (${model.attribute}):`}
      icon={<SlidersHorizontal className="w-3.5 h-3.5" />}
      badge={
        boundIntervalLabel ? (
          <span className="px-2 py-0.5 rounded-md bg-brand-50 text-brand-700 border border-brand-200 font-mono text-[10px] font-bold">
            {boundIntervalLabel}
          </span>
        ) : undefined
      }
      rows={rows}
    />
  );
};

export const StructuredResultView: React.FC<StructuredResultViewProps> = ({
  response,
  currentProfile,
  onInspectEvidence,
  onLocateAsset,
  onSelectAuditLog,
  onSendFollowUp,
  onNavigateFeature,
}) => {
  const [assetSearchQuery, setAssetSearchQuery] = useState('');
  const [assetTypeFilter, setAssetTypeFilter] = useState('ALL');

  const rawData = response.raw_tool_data?.data ?? response.raw_tool_data ?? response.evidence?.data ?? response.evidence;
  const toolName = response.resolved_intent || response.grounded_response?.evidence_summary?.tool_invoked || '';
  const stepDataFor = (prefix: string) => findStepData(response, prefix, rawData);

  const isDenied = response.policy_decision === 'DENY' || response.overall_status === 'DENIED';
  const isFailed = !isDenied && response.overall_status === 'FAILED';
  const isUnsupported =
    response.operational_status === 'UNSUPPORTED' ||
    response.execution_trace?.execution_status === 'UNSUPPORTED';

  const conflicts: Array<{ conflict_code?: string; type?: string; description?: string }> = useMemo(() => {
    if (response.detected_conflicts && response.detected_conflicts.length > 0) {
      return response.detected_conflicts;
    }
    if (rawData?.detected_conflicts && rawData.detected_conflicts.length > 0) {
      return rawData.detected_conflicts;
    }
    return [];
  }, [response, rawData]);

  const operationalStatusInfo = useMemo(() => {
    if (isDenied) {
      return { label: 'ACCESS RESTRICTED', color: 'bg-rose-50 text-rose-700 border-rose-200' };
    }
    if (conflicts.length > 0) {
      return { label: 'CONFLICTS DETECTED', color: 'bg-rose-50 text-rose-700 border-rose-200 animate-pulse' };
    }
    if (rawData?.has_active_outage || rawData?.outage?.status === 'ACTIVE') {
      return { label: 'OUTAGE ACTIVE', color: 'bg-amber-50 text-amber-800 border-amber-200' };
    }
    if (rawData?.topology_status && rawData.topology_status !== 'CONNECTED') {
      return { label: 'TOPOLOGY GAP', color: 'bg-amber-50 text-amber-800 border-amber-200' };
    }
    return { label: 'POWER NORMAL', color: 'bg-emerald-50 text-emerald-700 border-emerald-200' };
  }, [isDenied, conflicts, rawData]);

  const exportTableToCsv = (filename: string, headers: string[], rows: (string | number | undefined | null)[][]) => {
    const escapeCsv = (val: any) => {
      if (val === null || val === undefined) return '""';
      const s = String(val).replace(/"/g, '""');
      return `"${s}"`;
    };
    const csvContent = [
      headers.map(escapeCsv).join(','),
      ...rows.map((row) => row.map(escapeCsv).join(',')),
    ].join('\r\n');

    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.setAttribute('href', url);
    link.setAttribute('download', filename);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const formatTime = (ts?: string | null) => {
    if (!ts) return null;
    try {
      const d = new Date(ts);
      return d.toLocaleString('en-IN', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      });
    } catch {
      return ts;
    }
  };

  // 1. Access Denied Security Boundary
  if (isDenied) {
    return (
      <div className="space-y-3 mt-2">
        <div className="bg-rose-50/70 border border-rose-200 rounded-2xl p-4 text-rose-900 space-y-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-rose-100 border border-rose-200 flex items-center justify-center text-rose-700 shrink-0">
              <ShieldAlert className="w-4 h-4" />
            </div>
            <div>
              <h4 className="text-xs font-bold uppercase tracking-wider text-rose-800">
                Security Policy Boundary Enforced
              </h4>
              <p className="text-[11px] text-rose-700">
                Deterministic Gateway Policy Decision: <strong>DENY</strong>
              </p>
            </div>
          </div>

          <div className="text-xs leading-relaxed bg-white p-3 rounded-xl border border-rose-200 font-sans text-slate-800">
            <MarkdownText content={response.explanation || ''} />
          </div>

          <div className="grid grid-cols-2 gap-2 text-[11px] font-mono bg-white p-2.5 rounded-xl border border-rose-200/80">
            <div>
              <span className="text-slate-400 block">Caller Role:</span>
              <span className="text-slate-900 font-semibold">{currentProfile.role}</span>
            </div>
            <div>
              <span className="text-slate-400 block">Authorized Scope:</span>
              <span className="text-slate-900 font-semibold">{currentProfile.division_scope}</span>
            </div>
          </div>

          <p className="text-[11px] text-rose-800/80 italic">
            Zero restricted database records or internal identifiers were exposed in accordance with utility data minimization.
          </p>
        </div>

        {onSelectAuditLog && (
          <button
            type="button"
            onClick={() => onSelectAuditLog(response.request_id)}
            className="text-[11px] text-rose-700 hover:text-rose-900 flex items-center gap-1 font-mono font-semibold"
          >
            <ShieldCheck className="w-3.5 h-3.5" /> Inspect Denied Audit Trace ({response.request_id.slice(0, 8)})
          </button>
        )}
      </div>
    );
  }

  // 2. Execution Failure / Unsupported Capability cards
  if (isFailed) {
    return (
      <div className="mt-2 bg-rose-50 border border-rose-200 rounded-2xl p-4 space-y-2 text-xs text-rose-900">
        <div className="flex items-center gap-2 font-bold text-rose-800">
          <XCircle className="w-4 h-4 text-rose-600" />
          <span>Tool Execution Failure</span>
        </div>
        <p className="text-rose-800 leading-relaxed">{response.explanation}</p>
      </div>
    );
  }

  if (isUnsupported) {
    return (
      <div className="mt-2 bg-amber-50 border border-amber-200 rounded-2xl p-4 space-y-2 text-xs text-amber-900">
        <div className="flex items-center gap-2 font-bold text-amber-900">
          <Ban className="w-4 h-4 text-amber-600" />
          <span>Unsupported Capability (Phase 1 Read-Only Boundary)</span>
        </div>
        <p className="leading-relaxed">{response.explanation}</p>
      </div>
    );
  }

  const clarificationCandidates: Array<Record<string, any>> = Array.isArray(response.network_context?.candidate_entities)
    ? response.network_context.candidate_entities
    : Array.isArray(rawData?.candidates)
    ? rawData.candidates
    : [];
  if (response.operational_status === 'CLARIFICATION_REQUIRED' && clarificationCandidates.length > 0 && !toolName.includes('search_consumer_directory')) {
    return (
      <div className="mt-2 bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-2.5 text-xs">
        <div className="flex items-center gap-2 font-bold text-slate-800">
          <AlertCircle className="w-4 h-4 text-brand-600" />
          <span>Select a Matching Candidate ({clarificationCandidates.length})</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {clarificationCandidates.slice(0, 5).map((cand: any, idx: number) => {
            const cid = String(cand.canonical_id || cand.id || '');
            if (!cid) return null;
            const metaParts = [cand.display_code && cand.display_code !== cid ? cand.display_code : null, cand.division_id, cand.locality, cand.status].filter(Boolean);
            return (
              <button
                key={`${cid}-${idx}`}
                type="button"
                onClick={() => onSendFollowUp?.(`Inspect ${cid}`)}
                className="px-3 py-1.5 rounded-xl bg-white hover:bg-brand-50 border border-slate-200 hover:border-brand-300 text-left transition-colors"
              >
                <span className="font-mono font-bold text-brand-700 block">{cid}</span>
                {metaParts.length > 0 && (
                  <span className="text-[10px] text-slate-500">{metaParts.join(' · ')}</span>
                )}
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  // 3. Profile-Aware Access Scope Card (lookup_session_permissions)
  if (toolName.includes('lookup_session_permissions') && rawData) {
    const scopeData = stepDataFor('lookup_session_permissions') || rawData;
    const locs: string[] = Array.isArray(scopeData.authorized_localities) ? scopeData.authorized_localities : [];
    const features: string[] = Array.isArray(scopeData.authorized_features) ? scopeData.authorized_features : [];
    const restrictions = scopeData.gis_access_restricted
      ? 'GIS spatial visualization restricted (Customer Service PII minimization enforced)'
      : 'Division scope boundaries enforced; Phase 1 read-only mode active';

    return (
      <div className="space-y-2.5 mt-2 text-xs">
        <DetailSectionList
          title="Session Authorization & Access Scope"
          icon={<ShieldCheck className="w-4 h-4" />}
          badge={
            <span className="px-2 py-0.5 rounded-md font-mono text-[10px] font-bold bg-brand-50 text-brand-700 border border-brand-200">
              {scopeData.assigned_division || currentProfile.division_scope}
            </span>
          }
          rows={[
            {
              label: 'Assigned Division',
              value: scopeData.assigned_division || currentProfile.division_scope,
              mono: true,
              tone: 'brand',
            },
            {
              label: 'Authenticated Role',
              value: formatRoleLabel(scopeData.role || currentProfile.role),
            },
            {
              label: 'Authorized Localities',
              value: `${scopeData.authorized_localities_count ?? locs.length} permitted`,
              mono: true,
            },
            {
              label: 'GIS Access Policy',
              value: scopeData.gis_access_restricted ? 'RESTRICTED' : 'AUTHORIZED',
              mono: true,
              tone: scopeData.gis_access_restricted ? 'danger' : 'success',
            },
            {
              label: 'Restrictions',
              value: restrictions,
            },
            {
              label: 'Target Area Check',
              value: scopeData.target_area_check
                ? `${scopeData.target_area_check.target_area}: ${scopeData.target_area_check.status}`
                : null,
              mono: true,
              tone: scopeData.target_area_check?.status === 'ALLOWED' ? 'success' : 'danger',
            },
          ]}
        />

        {locs.length > 0 && (
          <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-3">
            <span className="text-[10px] font-bold uppercase text-[#475864] block mb-1.5">
              Permitted Localities ({locs.length})
            </span>
            <div className="flex flex-wrap gap-1.5">
              {locs.map((loc) => (
                <span key={loc} className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-800 border border-emerald-200 font-medium text-[11px]">
                  {loc}
                </span>
              ))}
            </div>
          </div>
        )}

        {features.length > 0 && (
          <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-3">
            <span className="text-[10px] font-bold uppercase text-[#475864] block mb-1.5">
              Permitted Features ({features.length})
            </span>
            <div className="flex flex-wrap gap-1.5">
              {features.map((feat) => (
                <span key={feat} className="px-2 py-0.5 rounded-md bg-white border border-[#d7e1e7] text-[10px] font-mono text-[#172630]">
                  {feat}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  // 4. GIS Legend Explanation Card
  if ((toolName.includes('gis_legend') || Array.isArray(rawData?.legend_items)) && rawData) {
    const items: any[] = Array.isArray(rawData.legend_items) ? rawData.legend_items : [];
    return (
      <div className="mt-2 bg-slate-50 border border-slate-200 rounded-2xl p-3.5 space-y-2.5 text-xs">
        <div className="flex items-center justify-between border-b border-slate-200 pb-2">
          <span className="font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
            <Compass className="w-4 h-4 text-emerald-600" /> GIS Symbology & Map Legend
          </span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {items.map((item, idx) => (
            <div key={idx} className="bg-white border border-slate-200 p-2 rounded-xl flex items-center gap-2">
              <span
                className="w-3 h-3 rounded-full shrink-0 border border-slate-300"
                style={{ backgroundColor: item.color || '#6366f1' }}
              />
              <div className="min-w-0">
                <div className="font-semibold text-slate-900 truncate">{item.label || item.category}</div>
                {item.meaning && <div className="text-[10px] text-slate-500 truncate">{item.meaning}</div>}
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  // 5. Outage Breakdown & Division Comparison Chart
  if ((toolName === 'get_outage_breakdown' || rawData?.division_breakdown || rawData?.breakdown) && rawData) {
    let breakdown: Array<{ division: string; active_outages: number; restored_outages: number; total_outages: number }> = [];
    if (Array.isArray(rawData.division_breakdown)) {
      breakdown = rawData.division_breakdown;
    } else if (rawData.breakdown && typeof rawData.breakdown === 'object') {
      if (Array.isArray(rawData.breakdown)) {
        breakdown = rawData.breakdown;
      } else {
        breakdown = Object.entries(rawData.breakdown).map(([div, stats]: [string, any]) => ({
          division: div,
          active_outages: stats.active ?? stats.active_outages ?? 0,
          restored_outages: stats.restored ?? stats.restored_outages ?? 0,
          total_outages: stats.total ?? stats.total_outages ?? (stats.active ?? 0) + (stats.restored ?? 0),
        }));
      }
    }

    const totals = {
      active_outages: rawData.total_active ?? rawData.overall_totals?.active_outages ?? breakdown.reduce((sum, b) => sum + b.active_outages, 0),
      restored_outages: rawData.total_restored ?? rawData.overall_totals?.restored_outages ?? breakdown.reduce((sum, b) => sum + b.restored_outages, 0),
      total_outages: rawData.grand_total ?? rawData.overall_totals?.total_outages ?? breakdown.reduce((sum, b) => sum + b.total_outages, 0),
    };

    const maxOutages = Math.max(...breakdown.map((b: any) => b.total_outages || 1), 100);
    const highestDivision = Array.isArray(rawData.highest_active_divisions)
      ? rawData.highest_active_divisions.join(', ')
      : rawData.highest_active_division || 'Central, South';
    const highestCount = rawData.highest_active_count ?? (breakdown.length > 0 ? Math.max(...breakdown.map((b: any) => b.active_outages)) : 25);

    return (
      <div className="space-y-3 mt-2">
        <RangeConstraintBadgeStrip response={response} rawData={rawData} />
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
            <div className="flex items-center gap-2">
              <Zap className="w-4 h-4 text-amber-600" />
              <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Active & Restored Outages by Division
              </h4>
            </div>
            <span className="text-[10px] px-2.5 py-0.5 rounded-full font-mono font-bold bg-amber-50 text-amber-800 border border-amber-200">
              Highest Active: {highestDivision.replace(/VISAKHAPATNAM-/g, '')} ({highestCount})
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase font-semibold">Active Outages</span>
              <span className="text-base font-bold font-mono text-rose-700">{totals.active_outages}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase font-semibold">Restored Outages</span>
              <span className="text-base font-bold font-mono text-emerald-700">{totals.restored_outages}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase font-semibold">Total Recorded</span>
              <span className="text-base font-bold font-mono text-slate-900">{totals.total_outages}</span>
            </div>
          </div>

          <div className="space-y-2.5 pt-1">
            <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block">
              Division Comparison Bar Chart
            </span>
            {breakdown.map((item: any, idx: number) => {
              const activePct = (item.active_outages / maxOutages) * 100;
              const restoredPct = (item.restored_outages / maxOutages) * 100;
              const divLabel = item.division.replace(/^VISAKHAPATNAM-/i, '').toUpperCase();
              return (
                <div key={idx} className="space-y-1">
                  <div className="flex justify-between items-center text-xs">
                    <span className="font-bold text-slate-800 font-mono">{divLabel}</span>
                    <span className="text-[11px] text-slate-500 font-mono">
                      <span className="text-rose-700 font-bold">{item.active_outages} Active</span>
                      {' • '}
                      <span className="text-emerald-700 font-semibold">{item.restored_outages} Restored</span>
                      {' • '}
                      <span className="text-slate-800 font-bold">{item.total_outages} Total</span>
                    </span>
                  </div>
                  <div className="w-full bg-white rounded-full h-3 overflow-hidden flex border border-slate-200">
                    <div
                      className="bg-rose-500 transition-all duration-500"
                      style={{ width: `${activePct}%` }}
                      title={`${divLabel}: ${item.active_outages} Active Outages`}
                    />
                    <div
                      className="bg-emerald-500 transition-all duration-500"
                      style={{ width: `${restoredPct}%` }}
                      title={`${divLabel}: ${item.restored_outages} Restored Outages`}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          <div className="flex items-center justify-end gap-4 text-[10px] text-slate-500 pt-1">
            <div className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-rose-500 inline-block" />
              <span>Active Outage</span>
            </div>
            <div className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500 inline-block" />
              <span>Restored</span>
            </div>
          </div>

          {breakdown.length > 0 && (
            <div className="overflow-x-auto bg-white border border-slate-200 rounded-xl">
              <table className="w-full text-left text-[11px] border-collapse font-mono">
                <thead className="bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                  <tr>
                    <th className="py-1.5 px-2.5">Division</th>
                    <th className="py-1.5 px-2 text-right">Active</th>
                    <th className="py-1.5 px-2 text-right">Restored</th>
                    <th className="py-1.5 px-2 text-right">Total</th>
                    <th className="py-1.5 px-2.5 text-right">Active %</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {breakdown.map((item: any, idx: number) => {
                    const divLabel = String(item.division || '').replace(/^VISAKHAPATNAM-/i, '');
                    const pct = item.total_outages > 0 ? Math.round((item.active_outages / item.total_outages) * 100) : 0;
                    return (
                      <tr key={idx} className="hover:bg-slate-50">
                        <td className="py-1.5 px-2.5 font-sans font-semibold text-slate-800">{divLabel}</td>
                        <td className="py-1.5 px-2 text-right text-rose-700 font-bold">{item.active_outages}</td>
                        <td className="py-1.5 px-2 text-right text-emerald-700 font-semibold">{item.restored_outages}</td>
                        <td className="py-1.5 px-2 text-right text-slate-900 font-bold">{item.total_outages}</td>
                        <td className="py-1.5 px-2.5 text-right text-slate-600">{pct}%</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {((Array.isArray(rawData.active_transformer_ids) && rawData.active_transformer_ids.length > 0) ||
            (Array.isArray(rawData.restored_transformer_ids) && rawData.restored_transformer_ids.length > 0)) && (
            <div className="pt-2 border-t border-slate-200 space-y-1.5">
              <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block">
                {rawData.restored_transformer_ids?.length > 0
                  ? `Restored Outage Transformer IDs (${rawData.restored_transformer_ids.length})`
                  : `Affected Active Outage Transformer IDs (${rawData.active_transformer_ids.length})`}
              </span>
              <div className="flex flex-wrap gap-1 max-h-24 overflow-y-auto">
                {(rawData.restored_transformer_ids?.length > 0
                  ? rawData.restored_transformer_ids
                  : rawData.active_transformer_ids
                ).map((tid: string) => (
                  <span
                    key={tid}
                    className={`px-2 py-0.5 rounded font-mono text-[10px] font-semibold border ${
                      rawData.restored_transformer_ids?.length > 0
                        ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                        : 'bg-rose-50 text-rose-700 border-rose-200'
                    }`}
                  >
                    {tid}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  // 6. Substation Downstream Tree
  if (toolName === 'get_substation_downstream_tree' && rawData) {
    const sub = rawData.substation || {};
    const feeders: any[] = rawData.feeders || [];

    return (
      <div className="space-y-3 mt-2">
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
            <div className="flex items-center gap-2">
              <Building className="w-4 h-4 text-brand-600" />
              <h4 className="text-xs font-bold text-[#172630] uppercase tracking-wider">
                {sub.substation_name || sub.substation_id} Downstream Tree
              </h4>
            </div>
            <span className="text-[10px] px-2.5 py-0.5 rounded-full font-mono font-bold bg-accent-50 text-accent-700 border border-accent-200">
              {sub.voltage_kv || '33/11'} kV • {sub.capacity_mva || '50'} MVA
            </span>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-center">
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">11kV Feeders</span>
              <span className="text-sm font-bold font-mono text-brand-700">{rawData.total_feeders ?? feeders.length}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Transformers</span>
              <span className="text-sm font-bold font-mono text-emerald-700">{rawData.total_transformers}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Poles</span>
              <span className="text-sm font-bold font-mono text-sky-700">{rawData.total_poles?.toLocaleString?.() ?? rawData.total_poles}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Consumers</span>
              <span className="text-sm font-bold font-mono text-brand-700">{rawData.total_consumers?.toLocaleString?.() ?? rawData.total_consumers}</span>
            </div>
          </div>

          {feeders.length > 0 && (
            <div className="space-y-1.5 pt-1">
              <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block">
                Connected 11kV Feeders ({feeders.length})
              </span>
              <div className="overflow-x-auto bg-white border border-slate-200 rounded-xl">
                <table className="w-full text-left text-xs border-collapse">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                    <tr>
                      <th className="py-2 px-2.5">Feeder ID</th>
                      <th className="py-2 px-2">Code</th>
                      <th className="py-2 px-2">Division</th>
                      <th className="py-2 px-2">DTS Count</th>
                      <th className="py-2 px-2.5">Consumers</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                    {feeders.map((f: any, idx: number) => (
                      <tr key={idx} className="hover:bg-slate-50">
                        <td className="py-2 px-2.5 font-bold text-brand-700">{f.feeder?.feeder_id ?? f.feeder_id ?? '—'}</td>
                        <td className="py-2 px-2 text-slate-800">{f.feeder?.feeder_code ?? f.feeder_code ?? '—'}</td>
                        <td className="py-2 px-2 text-slate-500">{f.feeder?.division_id ?? f.division_id ?? '—'}</td>
                        <td className="py-2 px-2 text-emerald-700 font-bold">{f.total_transformer_count ?? f.transformer_count ?? f.total_transformers ?? '—'}</td>
                        <td className="py-2 px-2.5 text-brand-700">{f.total_consumer_count ?? f.consumer_count ?? f.total_consumers ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  // 7. Feeder Downstream Tree
  if (toolName === 'get_feeder_downstream_tree' && rawData) {
    const feeder = rawData.feeder || {};
    const transformers: any[] = rawData.transformers || [];

    return (
      <div className="space-y-3 mt-2">
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
            <div className="flex items-center gap-2">
              <Zap className="w-4 h-4 text-sky-600" />
              <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Feeder {feeder.feeder_code || feeder.feeder_id} Downstream Tree
              </h4>
            </div>
            <span className="text-[10px] px-2.5 py-0.5 rounded-full font-mono font-bold bg-sky-50 text-sky-700 border border-sky-200">
              Substation: {feeder.substation_id}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Distribution Transformers</span>
              <span className="text-sm font-bold font-mono text-emerald-700">{rawData.total_transformers ?? transformers.length}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">LT Poles</span>
              <span className="text-sm font-bold font-mono text-sky-700">{rawData.total_poles?.toLocaleString?.() ?? rawData.total_poles}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Connected Consumers</span>
              <span className="text-sm font-bold font-mono text-brand-700">{rawData.total_consumers?.toLocaleString?.() ?? rawData.total_consumers}</span>
            </div>
          </div>

          {transformers.length > 0 && (
            <div className="space-y-1.5 pt-1">
              <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block">
                Connected Transformers ({transformers.length})
              </span>
              <div className="max-h-56 overflow-y-auto bg-white border border-slate-200 rounded-xl">
                <table className="w-full text-left text-xs border-collapse">
                  <thead className="sticky top-0 bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                    <tr>
                      <th className="py-2 px-2.5">DTS Code</th>
                      <th className="py-2 px-2">Capacity</th>
                      <th className="py-2 px-2">Division</th>
                      <th className="py-2 px-2.5">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                    {transformers.slice(0, 20).map((t: any, idx: number) => {
                      const tx = t.transformer || t;
                      const dtsCode = tx.transformer_code || tx.transformer_id || 'N/A';
                      const capKva = tx.capacity_kva !== undefined && tx.capacity_kva !== null ? `${tx.capacity_kva} kVA` : 'N/A';
                      const divId = tx.division_id || 'N/A';
                      const st = tx.status || 'UNKNOWN';
                      const isHealthy = st === 'IN_SERVICE' || st === 'ACTIVE';
                      return (
                        <tr key={idx} className="hover:bg-slate-50">
                          <td className="py-2 px-2.5 font-bold text-emerald-700">{dtsCode}</td>
                          <td className="py-2 px-2 text-slate-700">{capKva}</td>
                          <td className="py-2 px-2 text-slate-500">{divId}</td>
                          <td className="py-2 px-2.5">
                            <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${isHealthy ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-rose-50 text-rose-700 border-rose-200'}`}>
                              {st}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  // 8. Entity Count Card
  if (
    (toolName === 'count_utility_entities' ||
      (toolName.includes('count_utility_entities') &&
        !toolName.includes('get_outage_affected_transformers') &&
        !toolName.includes('get_dashboard_kpis'))) &&
    rawData
  ) {
    const cntData = stepDataFor('count_utility_entities') || rawData;
    const scopeLabel = cntData.area_name || cntData.division || cntData.division_scope || 'ALL';
    const statusLabel = cntData.status_filter || cntData.status || 'ALL';
    const hasScopedBreakdown = cntData.active_count !== undefined && cntData.restored_count !== undefined;
    const hasEnclosingTotal =
      typeof cntData.total_domain_records === 'number' &&
      cntData.total_domain_records !== cntData.count;
    return (
      <div className="space-y-3 mt-2">
        <RangeConstraintBadgeStrip response={response} rawData={cntData} />
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-2.5">
          <div className="flex items-center justify-between gap-2 border-b border-slate-200 pb-2">
            <div className="flex items-center gap-2">
              <Box className="w-4 h-4 text-brand-600" />
              <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Utility Entity Count ({scopeLabel})
              </h4>
            </div>
            <span className="text-[10px] px-2.5 py-0.5 rounded-full font-mono font-bold bg-white text-slate-700 border border-slate-200">
              Status: {statusLabel}
            </span>
          </div>
          <div className="flex items-center justify-between p-3.5 bg-white rounded-xl border border-slate-200">
            <div className="space-y-1">
              <span className="text-xs text-slate-500 block">
                Filtered Count — <strong className="text-slate-900 uppercase">{cntData.entity_type || 'Entity'}</strong>
              </span>
              <span className="text-[11px] text-slate-600 font-mono block">
                Scope: {cntData.area_name ? `${cntData.area_name} (` : ''}{cntData.division || cntData.division_scope || 'ALL'}{cntData.area_name ? ')' : ''} · Filter: {statusLabel}
              </span>
              {hasScopedBreakdown && (
                <span className="text-[11px] text-slate-700 font-mono block">
                  Active: {cntData.active_count} · Restored: {cntData.restored_count}
                </span>
              )}
              {hasEnclosingTotal && (
                <span className="text-[11px] text-amber-800 bg-amber-50 px-2 py-0.5 rounded-md border border-amber-200 font-mono inline-block">
                  Enclosing Division Scope Total: {cntData.total_domain_records?.toLocaleString?.() ?? cntData.total_domain_records}
                </span>
              )}
            </div>
            <div className="text-3xl font-bold font-mono text-brand-700 tabular-nums">
              {cntData.count?.toLocaleString?.() ?? cntData.count}
            </div>
          </div>
        </div>
      </div>
    );
  }

  // 9. Consumer Outage Status Card
  if (toolName === 'get_consumer_outage_status' && rawData) {
    const cust = rawData.customer || {};
    const sc = rawData.service_connection || {};
    const netPath = rawData.network_path || {};
    const outages: any[] = rawData.outages || [];
    const complaints: any[] = rawData.complaints || [];

    return (
      <div className="space-y-3 mt-2">
        {/* Layer Distinction Bar */}
        <div className="flex flex-wrap items-center gap-2 p-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs">
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Policy:</span>
            <span className="px-2 py-0.5 rounded-full font-mono font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
              PERMIT
            </span>
          </div>
          <span className="text-slate-300">|</span>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Tool Execution:</span>
            <span className="px-2 py-0.5 rounded-full font-mono font-bold bg-sky-50 text-sky-700 border border-sky-200">
              SUCCESS ({rawData.records_returned_count ?? outages.length} records)
            </span>
          </div>
          <span className="text-slate-300">|</span>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Operational Status:</span>
            <span className={`px-2 py-0.5 rounded-full font-mono font-bold border ${operationalStatusInfo.color}`}>
              {operationalStatusInfo.label}
            </span>
          </div>
        </div>

        {/* Consumer Profile & Supply Summary (Separate Labelled Rows) */}
        <DetailSectionList
          title="Consumer Supply & Profile"
          icon={<User className="w-3.5 h-3.5" />}
          rows={[
            { label: 'Consumer ID', value: cust.customer_id, mono: true, tone: 'brand' },
            { label: 'Consumer Name', value: cust.customer_name || 'Consumer Account' },
            { label: 'Locality', value: cust.area_name || cust.locality || netPath.area_name },
            { label: 'Division', value: cust.division_id },
            { label: 'Tariff Category', value: cust.consumer_category || 'DOMESTIC', mono: true },
            { label: 'Connection Status', value: sc.connection_status || cust.connection_status || 'CONNECTED', mono: true },
            {
              label: 'Supply Status',
              value:
                rawData.has_active_outage || outages.some((o) => o.status === 'ACTIVE')
                  ? 'UPSTREAM_OUTAGE_DETECTED'
                  : rawData.supply_status || operationalStatusInfo.label,
              mono: true,
              tone: rawData.has_active_outage ? 'warning' : 'success',
            },
            {
              label: 'Outage Info',
              value:
                outages.length > 0
                  ? `${outages.length} outage event(s) — latest ${outages[0].outage_id} (${outages[0].status})`
                  : 'No active or recent outages on feeding hierarchy',
            },
            {
              label: 'Complaint Summary',
              value: `${complaints.length} linked complaint docket(s)`,
              mono: true,
            },
          ]}
        />

        {/* Upstream Feeding Hierarchy Path */}
        <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-3.5 space-y-2">
          <div>
            <span className="text-[10px] text-[#475864] font-bold uppercase tracking-wider block mb-1.5">
              Upstream Feeding Hierarchy
            </span>
            <div className="flex flex-wrap items-center gap-1.5 text-xs font-mono bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-brand-700 font-semibold flex items-center gap-1">
                <Zap className="w-3 h-3" />
                {netPath.feeder_name || netPath.feeder_id || 'Feeder Unavailable'}
              </span>
              <span className="text-slate-400 font-sans">&rarr;</span>
              <span className="text-sky-700 font-semibold flex items-center gap-1">
                <Box className="w-3 h-3" />
                {netPath.transformer_code || netPath.transformer_id || 'DTS Unavailable'}
              </span>
              <span className="text-slate-400 font-sans">&rarr;</span>
              <span className="text-emerald-700 font-semibold flex items-center gap-1">
                <MapPin className="w-3 h-3" />
                {netPath.pole_code || netPath.pole_id || 'Pole Pending'}
              </span>
              <span className="text-slate-400 font-sans">&rarr;</span>
              <span className="text-amber-700 font-semibold flex items-center gap-1">
                <Home className="w-3 h-3" />
                Meter: {sc.meter_number || 'Unmetered'}
              </span>
            </div>
          </div>
        </div>

        {/* Outages Table */}
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-2.5">
          <div className="flex items-center justify-between">
            <h5 className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
              <AlertCircle className="w-3.5 h-3.5 text-amber-600" />
              <span>Relevant Outage Events ({outages.length})</span>
            </h5>
            {outages.length > 0 && (
              <button
                type="button"
                onClick={() =>
                  exportTableToCsv(
                    `outages_${cust.customer_id || 'consumer'}.csv`,
                    ['Outage ID', 'Status', 'Cause', 'Start Time', 'Restoration / ETA'],
                    outages.map((o) => [
                      o.outage_id,
                      o.status,
                      o.cause_code,
                      formatTime(o.outage_start_at),
                      formatTime(o.restoration_at || o.estimated_restoration) || 'Not estimated / Unavailable',
                    ])
                  )
                }
                className="text-[11px] font-semibold text-brand-700 hover:text-brand-900 flex items-center gap-1"
              >
                <Download className="w-3 h-3" /> Export CSV
              </button>
            )}
          </div>

          {outages.length === 0 ? (
            <p className="text-xs text-slate-500 italic">No outage events recorded on connected feeding assets.</p>
          ) : (
            <div className="overflow-x-auto bg-white border border-slate-200 rounded-xl">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-2.5">Outage ID</th>
                    <th className="py-2 px-2">Status</th>
                    <th className="py-2 px-2">Cause</th>
                    <th className="py-2 px-2">Trip Time</th>
                    <th className="py-2 px-2.5">Restoration / ETA</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                  {outages.map((o, idx) => (
                    <tr key={idx} className="hover:bg-slate-50">
                      <td className="py-2 px-2.5 font-bold text-slate-900">{o.outage_id}</td>
                      <td className="py-2 px-2">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                            o.status === 'ACTIVE'
                              ? 'bg-rose-50 text-rose-700 border-rose-200'
                              : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          }`}
                        >
                          {o.status}
                        </span>
                      </td>
                      <td className="py-2 px-2 text-slate-700">{o.cause_code || 'UNSPECIFIED'}</td>
                      <td className="py-2 px-2 text-slate-600">{formatTime(o.outage_start_at) || 'N/A'}</td>
                      <td className="py-2 px-2.5">
                        {o.restoration_at || o.estimated_restoration ? (
                          <span className="text-emerald-700 font-semibold">
                            {formatTime(o.restoration_at || o.estimated_restoration)}
                          </span>
                        ) : (
                          <span className="text-amber-800 italic font-sans text-[11px]">
                            Not estimated / Unavailable
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Associated Work Orders */}
        {outages.some((o) => o.work_orders && o.work_orders.length > 0) && (
          <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-2">
            <h5 className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
              <Wrench className="w-3.5 h-3.5 text-brand-600" />
              <span>Dispatched Field Crew Work Orders</span>
            </h5>
            <div className="space-y-1.5">
              {outages.flatMap((o) => o.work_orders || []).map((wo: any, wIdx: number) => (
                <div key={wIdx} className="flex flex-wrap items-center justify-between gap-2 text-xs bg-white p-2.5 rounded-xl border border-slate-200">
                  <span className="font-mono font-bold text-slate-900">{wo.work_order_id}</span>
                  <span className="text-slate-500">Crew: <strong className="text-slate-900">{wo.assigned_crew_id}</strong></span>
                  <span className="text-slate-500">Status: <strong className="text-brand-700">{wo.status}</strong></span>
                  <span className="text-slate-500">Stage: <strong className="text-emerald-700">{wo.restoration_status || 'N/A'}</strong></span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Linked Consumer Complaints */}
        {complaints.length > 0 && (
          <BoundedTableCard
            title="Related Consumer Complaint Dockets"
            count={complaints.length}
            icon={<FileCheck className="w-3.5 h-3.5 text-brand-600" />}
            initialLimit={4}
          >
            {(limit) => (
              <table className="w-full text-left text-[11px] border-collapse">
                <thead className="bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-2.5">Docket</th>
                    <th className="py-2 px-2">Category</th>
                    <th className="py-2 px-2">Status</th>
                    <th className="py-2 px-2.5">Summary</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {complaints.slice(0, limit).map((cmp: any, cIdx: number) => (
                    <tr key={cIdx} className="hover:bg-slate-50">
                      <td className="py-2 px-2.5 font-mono font-bold text-slate-900">{cmp.complaint_id}</td>
                      <td className="py-2 px-2 font-mono text-slate-700">{cmp.category || 'N/A'}</td>
                      <td className="py-2 px-2">
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-50 border border-amber-200 text-amber-800">
                          {cmp.status}
                        </span>
                      </td>
                      <td className="py-2 px-2.5 text-slate-600">{cmp.complaint_text || 'Complaint logged'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </BoundedTableCard>
        )}

        {/* Contextual Actions */}
        {(onNavigateFeature || onSendFollowUp) && (
          <div className="flex flex-wrap items-center gap-2 pt-0.5 text-xs">
            {currentProfile.role === 'customer_service' && onNavigateFeature && cust.customer_id && (
              <button
                type="button"
                onClick={() => onNavigateFeature('connections', { consumerId: cust.customer_id })}
                className="px-3 py-1.5 rounded-xl bg-white hover:bg-brand-50 border border-[#d7e1e7] hover:border-brand-200 text-brand-700 font-semibold transition-colors"
              >
                View in Directory
              </button>
            )}
            {onSendFollowUp && cust.customer_id && (
              <button
                type="button"
                onClick={() => onSendFollowUp(`Trace upstream network path for consumer ${cust.customer_id}`)}
                className="px-3 py-1.5 rounded-xl bg-white hover:bg-brand-50 border border-[#d7e1e7] hover:border-brand-200 text-[#172630] hover:text-brand-700 font-semibold transition-colors"
              >
                Inspect Supply Path
              </button>
            )}
            {currentProfile.role !== 'customer_service' && onNavigateFeature && (
              <button
                type="button"
                onClick={() =>
                  onNavigateFeature(currentProfile.role === 'field_engineer' ? 'gis' : 'console', {
                    assetId: netPath.transformer_id || undefined,
                  })
                }
                className="px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-800 font-semibold transition-colors inline-flex items-center gap-1"
              >
                <MapPin className="w-3.5 h-3.5" /> Open on Map
              </button>
            )}
          </div>
        )}
      </div>
    );
  }

  // 10. Geographic Asset Queries
  if (
    (toolName === 'search_assets_by_geographic_area' || toolName === 'get_poles_by_transformer') &&
    (rawData?.features || Array.isArray(rawData))
  ) {
    const rawFeatures = rawData.features || rawData;
    const allFeatures: any[] = Array.isArray(rawFeatures) ? rawFeatures : [];

    const boundaryFeatures = allFeatures.filter((f) => f.properties?.asset_type === 'area_boundary');
    const assetFeatures = allFeatures.filter((f) => f.properties?.asset_type !== 'area_boundary');
    const targetFeatures = assetFeatures.length > 0 ? assetFeatures : allFeatures;

    const filteredFeatures = targetFeatures.filter((f) => {
      const props = f.properties || {};
      const idMatch =
        (props.asset_id || props.transformer_id || props.pole_id || f.id || '')
          .toLowerCase()
          .includes(assetSearchQuery.toLowerCase()) ||
        (props.asset_code || props.transformer_code || props.pole_code || props.substation_name || '')
          .toLowerCase()
          .includes(assetSearchQuery.toLowerCase());

      if (!idMatch) return false;
      if (assetTypeFilter === 'ALL') return true;
      return (props.asset_type || '').toUpperCase() === assetTypeFilter.toUpperCase();
    });

    const typeCounts: Record<string, number> = {};
    assetFeatures.forEach((f) => {
      const t = (f.properties?.asset_type || 'asset').toLowerCase();
      typeCounts[t] = (typeCounts[t] || 0) + 1;
    });

    const highlightedSample = assetFeatures
      .slice(0, 4)
      .map((f) => f.properties?.asset_code || f.properties?.transformer_code || f.properties?.pole_code || f.id)
      .filter(Boolean)
      .join(', ');

    return (
      <div className="space-y-3 mt-2">
        <DetailSectionList
          title="GIS Spatial Investigation Summary"
          icon={<MapPin className="w-3.5 h-3.5" />}
          badge={
            <span className="px-2 py-0.5 rounded-full font-mono text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
              {assetFeatures.length} assets
            </span>
          }
          rows={[
            {
              label: 'Locality',
              value:
                boundaryFeatures[0]?.properties?.area_name ||
                assetFeatures[0]?.properties?.area_name ||
                response.visualization?.area_name ||
                'Authorized Scope',
            },
            {
              label: 'Entity Types',
              value: Object.entries(typeCounts)
                .map(([t, cnt]) => `${cnt} ${t}(s)`)
                .join(', '),
              mono: true,
            },
            { label: 'Matching Records', value: `${assetFeatures.length} infrastructure asset(s)`, mono: true, tone: 'brand' },
            {
              label: 'Applied Filters',
              value:
                assetTypeFilter !== 'ALL' || assetSearchQuery
                  ? `Type=${assetTypeFilter}${assetSearchQuery ? `, Search=${assetSearchQuery}` : ''}`
                  : 'Authorized division & bounding extent',
              mono: true,
            },
            {
              label: 'Highlighted Assets',
              value: highlightedSample ? `${highlightedSample}${assetFeatures.length > 4 ? ` (+${assetFeatures.length - 4} more)` : ''}` : null,
              mono: true,
            },
          ]}
        />

        <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
            <div>
              <h4 className="text-xs font-bold text-[#172630] uppercase tracking-wider flex items-center gap-2">
                <MapPin className="w-4 h-4 text-emerald-600" />
                <span>Geographic Grid Assets ({assetFeatures.length})</span>
              </h4>
              <div className="flex flex-wrap gap-1.5 mt-1.5">
                {Object.entries(typeCounts).map(([type, cnt]) => (
                  <span key={type} className="text-[10px] px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-700 font-mono">
                    {cnt} {type}s
                  </span>
                ))}
                {boundaryFeatures.length > 0 && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-brand-50 border border-brand-200 text-brand-700 font-mono">
                    Query Filter Extent: {boundaryFeatures[0].properties?.area_name || 'Locality'} (Boundary)
                  </span>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={() =>
                exportTableToCsv(
                  'gis_assets_export.csv',
                  ['Asset ID', 'Code / Name', 'Type', 'Division', 'Area', 'Latitude', 'Longitude', 'Status'],
                  filteredFeatures.map((f) => {
                    const p = f.properties || {};
                    const coords = f.geometry?.coordinates || [];
                    return [
                      p.asset_id || p.transformer_id || p.pole_id || f.id,
                      p.asset_code || p.transformer_code || p.pole_code || p.substation_name || 'N/A',
                      p.asset_type || 'N/A',
                      p.division_id || 'N/A',
                      p.area_name || 'N/A',
                      coords[1] ?? '',
                      coords[0] ?? '',
                      p.status || 'N/A',
                    ];
                  })
                )
              }
              className="px-2.5 py-1 rounded-xl bg-white hover:bg-brand-50 text-brand-700 border border-[#d7e1e7] text-xs font-semibold flex items-center gap-1.5 transition-colors"
            >
              <Download className="w-3.5 h-3.5" /> Export Displayed CSV
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[160px]">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={assetSearchQuery}
                onChange={(e) => setAssetSearchQuery(e.target.value)}
                placeholder="Search asset code or ID..."
                className="w-full bg-white border border-[#d7e1e7] rounded-xl pl-8 pr-3 py-1.5 text-xs text-[#172630] font-mono placeholder-slate-400 focus:outline-none focus:border-brand-600"
              />
            </div>

            <div className="flex items-center gap-1.5 text-xs">
              <Filter className="w-3.5 h-3.5 text-slate-400" />
              <select
                value={assetTypeFilter}
                onChange={(e) => setAssetTypeFilter(e.target.value)}
                className="bg-white border border-[#d7e1e7] rounded-xl px-2.5 py-1.5 text-[#172630] text-xs focus:outline-none focus:border-brand-600"
              >
                <option value="ALL">All Types</option>
                <option value="SUBSTATION">Substations</option>
                <option value="TRANSFORMER">Transformers</option>
                <option value="POLE">Poles</option>
              </select>
            </div>
          </div>

          <div className="max-h-60 overflow-y-auto bg-white border border-slate-200 rounded-xl">
            <table className="w-full text-left text-xs border-collapse">
              <thead className="sticky top-0 bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                <tr>
                  <th className="py-2 px-2.5">Asset ID</th>
                  <th className="py-2 px-2">Code / Name</th>
                  <th className="py-2 px-2">Type</th>
                  <th className="py-2 px-2">Division / Area</th>
                  <th className="py-2 px-2">Coordinates</th>
                  <th className="py-2 px-2">Status</th>
                  {onLocateAsset && <th className="py-2 px-2 text-right">Map</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                {filteredFeatures.slice(0, 50).map((f, idx) => {
                  const p = f.properties || {};
                  const coords = f.geometry?.coordinates || [];
                  const id = p.asset_id || p.transformer_id || p.pole_id || f.id;
                  const name = p.asset_code || p.transformer_code || p.pole_code || p.substation_name || id;

                  return (
                    <tr key={idx} className="hover:bg-slate-50">
                      <td className="py-2 px-2.5 font-bold text-[#172630]">{id}</td>
                      <td className="py-2 px-2 text-brand-700 font-sans font-medium">{name}</td>
                      <td className="py-2 px-2 text-slate-700">{p.asset_type || 'N/A'}</td>
                      <td className="py-2 px-2 text-slate-500 font-sans">
                        {p.division_id || 'N/A'}{p.area_name ? ` (${p.area_name})` : ''}
                      </td>
                      <td className="py-2 px-2 text-slate-500">
                        {coords.length >= 2 ? `${coords[1].toFixed(4)}, ${coords[0].toFixed(4)}` : 'N/A'}
                      </td>
                      <td className="py-2 px-2">
                        <span className="px-2 py-0.5 rounded-full text-[10px] bg-slate-100 border border-slate-200 text-slate-700">
                          {p.status || 'IN_SERVICE'}
                        </span>
                      </td>
                      {onLocateAsset && (
                        <td className="py-2 px-2 text-right">
                          {coords.length >= 2 && (
                            <button
                              type="button"
                              onClick={() => onLocateAsset(id, coords[1], coords[0])}
                              className="text-emerald-600 hover:text-emerald-800 p-1"
                              title="Locate on Leaflet map"
                            >
                              <MapPin className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {filteredFeatures.length > 50 && (
            <p className="text-[10px] text-slate-500 italic text-right">
              Showing top 50 of {filteredFeatures.length} matching assets. Export CSV to inspect full dataset.
            </p>
          )}
        </div>
      </div>
    );
  }

  // 11. Consumer Upstream Hierarchy
  if (toolName === 'get_consumer_upstream_hierarchy' && rawData) {
    const isConnected = rawData.topology_status === 'CONNECTED';
    const sub = rawData.substation;
    const fdr = rawData.feeder;
    const tx = rawData.transformer;
    const pol = rawData.pole;
    const sc = rawData.service_connection;

    return (
      <div className="space-y-3 mt-2">
        <div className="flex flex-wrap items-center gap-2 p-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs">
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Policy:</span>
            <span className="px-2 py-0.5 rounded-full font-mono font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
              PERMIT
            </span>
          </div>
          <span className="text-slate-300">|</span>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Tool Execution:</span>
            <span className="px-2 py-0.5 rounded-full font-mono font-bold bg-sky-50 text-sky-700 border border-sky-200">
              SUCCESS
            </span>
          </div>
          <span className="text-slate-300">|</span>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Topology Status:</span>
            <span
              className={`px-2 py-0.5 rounded-full font-mono font-bold border ${
                isConnected
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : 'bg-amber-50 text-amber-800 border-amber-200'
              }`}
            >
              {rawData.topology_status}
            </span>
          </div>
        </div>

        <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-4 space-y-3">
          <div className="flex items-center justify-between border-b border-slate-200 pb-2.5">
            <div className="flex items-center gap-2">
              <Layers className="w-4 h-4 text-brand-600" />
              <div>
                <h4 className="text-xs font-bold text-[#172630] uppercase tracking-wider">
                  Upstream Electrical Distribution Path
                </h4>
                <span className="text-[11px] text-[#475864] font-mono">
                  Consumer: <strong className="text-[#172630]">{rawData.customer_id}</strong>
                </span>
              </div>
            </div>

            <button
              type="button"
              onClick={() =>
                exportTableToCsv(
                  `hierarchy_${rawData.customer_id}.csv`,
                  ['Level', 'Entity ID', 'Entity Name / Code', 'Status', 'Technical Rating'],
                  [
                    ['Substation (33/11kV)', sub?.substation_id || 'N/A', sub?.substation_name || 'Missing', sub?.status || 'N/A', `${sub?.voltage_kv ?? ''} kV`],
                    ['Feeder (11kV)', fdr?.feeder_id || 'N/A', fdr?.feeder_name || 'Missing', fdr?.status || 'N/A', `${fdr?.operating_voltage_kv ?? ''} kV`],
                    ['Transformer (DTS)', tx?.transformer_id || 'N/A', tx?.transformer_code || 'Missing', tx?.status || 'N/A', `${tx?.capacity_kva ?? ''} kVA`],
                    ['Pole', pol?.pole_id || 'N/A', pol?.pole_code || 'Pending', pol?.status || 'N/A', pol?.pole_type || 'N/A'],
                    ['Service Connection', sc?.connection_id || 'N/A', sc?.meter_number || 'Pending', sc?.connection_status || 'N/A', sc?.phase_type || 'N/A'],
                  ]
                )
              }
              className="text-[11px] font-semibold text-brand-700 hover:text-brand-900 flex items-center gap-1"
            >
              <Download className="w-3 h-3" /> Export Hierarchy
            </button>
          </div>

          {!isConnected && rawData.gap_reason && (
            <div className="bg-amber-50 border border-amber-200 p-3 rounded-xl text-xs text-amber-900 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <div>
                <strong>Topological Discontinuity:</strong> {rawData.gap_reason}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 text-xs">
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-brand-700 font-bold flex items-center gap-1">
                <Building className="w-3 h-3" /> Substation
              </span>
              <span className="font-semibold text-[#172630] block truncate mt-0.5">{sub?.substation_name || 'Unavailable'}</span>
              <span className="text-[10px] font-mono text-slate-500">{sub?.substation_id || 'N/A'}</span>
            </div>

            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-accent-700 font-bold flex items-center gap-1">
                <Zap className="w-3 h-3" /> Feeder
              </span>
              <span className="font-semibold text-[#172630] block truncate mt-0.5">{fdr?.feeder_name || 'Unavailable'}</span>
              <span className="text-[10px] font-mono text-slate-500">{fdr?.feeder_id || 'N/A'}</span>
            </div>

            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-sky-700 font-bold flex items-center gap-1">
                <Box className="w-3 h-3" /> Transformer
              </span>
              <span className="font-semibold text-slate-900 block truncate mt-0.5">{tx?.transformer_code || tx?.transformer_id || 'Unavailable'}</span>
              <span className="text-[10px] font-mono text-slate-500">{tx?.capacity_kva ? `${tx.capacity_kva} kVA` : 'N/A'}</span>
            </div>

            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-emerald-700 font-bold flex items-center gap-1">
                <MapPin className="w-3 h-3" /> Pole
              </span>
              <span className="font-semibold text-slate-900 block truncate mt-0.5">{pol?.pole_code || 'Pending'}</span>
              <span className="text-[10px] font-mono text-slate-500">{pol?.pole_id || 'Unmapped'}</span>
            </div>

            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-amber-700 font-bold flex items-center gap-1">
                <Home className="w-3 h-3" /> Connection
              </span>
              <span className="font-semibold text-slate-900 block truncate mt-0.5">Meter: {sc?.meter_number || 'N/A'}</span>
              <span className="text-[10px] font-mono text-slate-500">{sc?.connection_id || 'N/A'}</span>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // 12. Outage Investigation Details
  if (toolName === 'get_outage_details' && rawData) {
    const outage = rawData.outage || rawData;
    const workOrders: any[] = rawData.work_orders || [];
    const complaints: any[] = rawData.complaints || [];

    return (
      <div className="space-y-3 mt-2">
        <div className="flex flex-wrap items-center gap-2 p-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs">
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Policy:</span>
            <span className="px-2 py-0.5 rounded-full font-mono font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
              PERMIT
            </span>
          </div>
          <span className="text-slate-300">|</span>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Tool Execution:</span>
            <span className="px-2 py-0.5 rounded-full font-mono font-bold bg-sky-50 text-sky-700 border border-sky-200">
              SUCCESS
            </span>
          </div>
          <span className="text-slate-300">|</span>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] text-slate-500 uppercase font-semibold">Outage State:</span>
            <span
              className={`px-2 py-0.5 rounded-full font-mono font-bold border ${
                outage.status === 'ACTIVE'
                  ? 'bg-rose-50 text-rose-700 border-rose-200'
                  : 'bg-emerald-50 text-emerald-700 border-emerald-200'
              }`}
            >
              {outage.status}
            </span>
          </div>
        </div>

        <DetailSectionList
          title={`Outage Investigation: ${outage.outage_id}`}
          icon={<AlertCircle className="w-4 h-4 text-amber-600" />}
          badge={
            <span
              className={`px-2 py-0.5 rounded-full font-mono text-[10px] font-bold border ${
                outage.status === 'ACTIVE'
                  ? 'bg-rose-50 text-rose-700 border-rose-200'
                  : 'bg-emerald-50 text-emerald-700 border-emerald-200'
              }`}
            >
              {outage.status}
            </span>
          }
          rows={[
            { label: 'Outage ID', value: outage.outage_id, mono: true, tone: 'brand' },
            { label: 'Status', value: outage.status, mono: true, tone: outage.status === 'ACTIVE' ? 'danger' : 'success' },
            { label: 'Division', value: outage.division_id, mono: true },
            { label: 'Locality', value: outage.area_name || outage.locality || rawData.locality },
            {
              label: 'Affected Asset',
              value: outage.affected_transformer_id || outage.affected_feeder_id || 'Grid Section',
              mono: true,
              tone: 'brand',
            },
            {
              label: 'Affected Consumers',
              value:
                rawData.affected_consumers_count !== undefined && rawData.affected_consumers_count !== null
                  ? String(rawData.affected_consumers_count)
                  : null,
              mono: true,
            },
            { label: 'Cause Code', value: outage.cause_code || 'UNSPECIFIED', mono: true },
            { label: 'Start Time', value: formatTime(outage.outage_start_at) || 'N/A', mono: true },
            { label: 'Restoration Time', value: formatTime(outage.restoration_at), mono: true, tone: 'success' },
            {
              label: 'Restoration ETA',
              value: outage.estimated_restoration
                ? formatTime(outage.estimated_restoration)
                : !outage.restoration_at
                ? 'Not estimated / Unavailable'
                : null,
              mono: Boolean(outage.estimated_restoration),
              tone: outage.estimated_restoration ? 'brand' : 'warning',
            },
          ]}
        />

        {workOrders.length > 0 && (
          <BoundedTableCard
            title="Assigned Field Repair Work Orders"
            count={workOrders.length}
            icon={<Wrench className="w-3.5 h-3.5 text-brand-600" />}
            headerActions={
              currentProfile.role === 'field_engineer' && onNavigateFeature ? (
                <button
                  type="button"
                  onClick={() => onNavigateFeature('workorders', { workOrderId: workOrders[0]?.work_order_id })}
                  className="text-[11px] font-semibold text-brand-700 hover:text-brand-900"
                >
                  Open Work Orders &rarr;
                </button>
              ) : undefined
            }
          >
            {(limit) => (
              <table className="w-full text-left text-xs border-collapse">
                <thead className="sticky top-0 bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-2.5">Work Order ID</th>
                    <th className="py-2 px-2">Crew ID</th>
                    <th className="py-2 px-2">Status</th>
                    <th className="py-2 px-2">Restoration Stage</th>
                    <th className="py-2 px-2.5">Priority</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                  {workOrders.slice(0, limit).map((wo, wIdx) => (
                    <tr key={wIdx} className="hover:bg-slate-50">
                      <td className="py-2 px-2.5 font-bold text-[#172630]">{wo.work_order_id}</td>
                      <td className="py-2 px-2 text-slate-700">{wo.assigned_crew_id}</td>
                      <td className="py-2 px-2 text-brand-700 font-semibold">{wo.status}</td>
                      <td className="py-2 px-2 text-emerald-700">{wo.restoration_status || 'N/A'}</td>
                      <td className="py-2 px-2.5 text-amber-800">{wo.priority || 'N/A'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </BoundedTableCard>
        )}

        {complaints.length > 0 && (
          <BoundedTableCard
            title="Correlated Complaint Dockets"
            count={complaints.length}
            icon={<FileCheck className="w-3.5 h-3.5 text-amber-600" />}
            initialLimit={4}
          >
            {(limit) => (
              <table className="w-full text-left text-[11px] border-collapse">
                <thead className="sticky top-0 bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-2.5">Complaint ID</th>
                    <th className="py-2 px-2">Category</th>
                    <th className="py-2 px-2">Status</th>
                    <th className="py-2 px-2.5">Consumer</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono">
                  {complaints.slice(0, limit).map((cmp, cIdx) => (
                    <tr key={cIdx} className="hover:bg-slate-50">
                      <td className="py-2 px-2.5 font-bold text-[#172630]">{cmp.complaint_id}</td>
                      <td className="py-2 px-2 text-slate-700">{cmp.category || 'N/A'}</td>
                      <td className="py-2 px-2 text-amber-800 font-semibold">{cmp.status}</td>
                      <td className="py-2 px-2.5 text-brand-700">{cmp.customer_id || 'Protected'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </BoundedTableCard>
        )}

        {(onSendFollowUp || onNavigateFeature) && (outage.affected_transformer_id || outage.affected_feeder_id) && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {onSendFollowUp && outage.affected_transformer_id && (
              <button
                type="button"
                onClick={() => onSendFollowUp(`Show details for transformer ${outage.affected_transformer_id}`)}
                className="px-3 py-1.5 rounded-xl bg-white hover:bg-brand-50 border border-[#d7e1e7] text-brand-700 font-semibold transition-colors"
              >
                Inspect Affected Asset ({outage.affected_transformer_id})
              </button>
            )}
            {currentProfile.role !== 'customer_service' && onNavigateFeature && (
              <button
                type="button"
                onClick={() =>
                  onNavigateFeature(currentProfile.role === 'field_engineer' ? 'gis' : 'console', {
                    assetId: outage.affected_transformer_id,
                  })
                }
                className="px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-800 font-semibold transition-colors inline-flex items-center gap-1"
              >
                <MapPin className="w-3.5 h-3.5" /> Open on Map
              </button>
            )}
          </div>
        )}
      </div>
    );
  }

  // 13. Dashboard KPIs
  if (toolName.includes('get_dashboard_kpis') && rawData) {
    const inv = rawData.grid_inventory || {};
    const ops = rawData.operational_status || {};
    const rel = rawData.reliability_indices || null;
    const cs = rawData.consumer_summary || null;
    const statusFilter = String(rawData.status_filter || ops.status_filter || 'ALL').trim().toUpperCase();
    const activeOnly = statusFilter === 'ACTIVE';
    const restoredOnly = statusFilter === 'RESTORED';
    const isOutageFiltered = activeOnly || restoredOnly;

    return (
      <div className="space-y-3 mt-2 text-xs">
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-3">
          <div className="flex items-center justify-between gap-2 border-b border-slate-200 pb-2">
            <span className="font-bold text-slate-900 uppercase tracking-wider">
              Grid KPIs &amp; Operational Snapshot ({rawData.division_scope || 'ALL'})
            </span>
            {isOutageFiltered && (
              <span
                data-testid="assistant-kpi-status-filter-badge"
                className="text-[10px] font-bold px-2.5 py-0.5 rounded-full bg-amber-50 border border-amber-200 text-amber-800 uppercase tracking-wide"
              >
                {activeOnly ? 'ACTIVE ONLY' : 'RESTORED ONLY'}
              </span>
            )}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 font-mono">
            {inv.transformers_count !== undefined && (
              <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                <span className="text-[10px] text-slate-500 block">Transformers / Poles</span>
                <span className="text-sm font-bold text-slate-900">{inv.transformers_count} / {inv.poles_count?.toLocaleString?.() || inv.poles_count}</span>
              </div>
            )}
            {activeOnly ? (
              <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                <span className="text-[10px] text-slate-500 block">Active Outages</span>
                <span className="text-sm font-bold text-rose-700">{ops.active_outages ?? 0}</span>
              </div>
            ) : restoredOnly ? (
              <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                <span className="text-[10px] text-slate-500 block">Restored Outages</span>
                <span className="text-sm font-bold text-emerald-700">{ops.restored_outages ?? 0}</span>
              </div>
            ) : (
              <>
                <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                  <span className="text-[10px] text-slate-500 block">Active / Restored Outages</span>
                  <span className="text-sm font-bold text-amber-800">{ops.active_outages ?? 0} / {ops.restored_outages ?? 0}</span>
                </div>
                <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                  <span className="text-[10px] text-slate-500 block">Open Complaints</span>
                  <span className="text-sm font-bold text-sky-700">{ops.active_complaints ?? 0} / {ops.total_complaints ?? 0}</span>
                </div>
                {ops.open_work_orders !== undefined && (
                  <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                    <span className="text-[10px] text-slate-500 block">Work Orders (Open/Done)</span>
                    <span className="text-sm font-bold text-brand-700">{ops.open_work_orders} / {ops.completed_work_orders}</span>
                  </div>
                )}
              </>
            )}
            {rel && (
              <>
                <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                  <span className="text-[10px] text-slate-500 block">SAIFI (IEEE 1366)</span>
                  <span className="text-sm font-bold text-emerald-700">{rel.saifi}</span>
                </div>
                <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                  <span className="text-[10px] text-slate-500 block">SAIDI / CAIDI (min)</span>
                  <span className="text-sm font-bold text-emerald-700">{rel.saidi} / {rel.caidi}</span>
                </div>
              </>
            )}
            {cs && (
              <div className="bg-white p-2.5 rounded-xl border border-slate-200">
                <span className="text-[10px] text-slate-500 block">Consumers (Pending)</span>
                <span className="text-sm font-bold text-slate-900">{cs.total_consumers?.toLocaleString?.()} ({cs.pending_pole_allocation})</span>
              </div>
            )}
          </div>
          {rawData.data_minimization_note && (
            <p className="text-[11px] text-sky-900 bg-sky-50 border border-sky-200 px-3 py-2 rounded-xl">
              {rawData.data_minimization_note}
            </p>
          )}
        </div>
      </div>
    );
  }

  // 14. Work Order Details
  if (toolName.includes('get_work_order_details') && rawData) {
    const wos: any[] = Array.isArray(rawData.work_orders)
      ? rawData.work_orders
      : rawData.work_order
      ? [rawData.work_order]
      : [];
    const primaryWo = rawData.work_order || (wos.length === 1 ? wos[0] : null);
    const conflictCount = wos.filter((wo) => wo.has_oms_wfm_conflict).length;
    const openCount = wos.filter((wo) => !['COMPLETED', 'CLOSED'].includes(String(wo.status || '').toUpperCase())).length;

    return (
      <div className="space-y-2.5 mt-2 text-xs">
        <RangeConstraintBadgeStrip response={response} rawData={rawData} />
        <div className="grid grid-cols-3 gap-2 text-center font-mono">
          <div className="bg-slate-50 p-2 rounded-xl border border-slate-200">
            <span className="text-[10px] text-slate-500 block uppercase">Matching</span>
            <span className="text-sm font-bold text-[#172630]">{rawData.total_matching ?? wos.length}</span>
          </div>
          <div className="bg-slate-50 p-2 rounded-xl border border-slate-200">
            <span className="text-[10px] text-slate-500 block uppercase">Open / On-Site</span>
            <span className="text-sm font-bold text-amber-800">{openCount}</span>
          </div>
          <div className="bg-slate-50 p-2 rounded-xl border border-slate-200">
            <span className="text-[10px] text-slate-500 block uppercase">Conflicts</span>
            <span className={`text-sm font-bold ${conflictCount > 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
              {conflictCount}
            </span>
          </div>
        </div>

        {primaryWo && (
          <DetailSectionList
            title="Work Order Details"
            icon={<Wrench className="w-3.5 h-3.5" />}
            rows={[
              { label: 'Work-Order ID', value: primaryWo.work_order_id, mono: true, tone: 'brand' },
              {
                label: 'Status',
                value: `${primaryWo.status}${primaryWo.has_oms_wfm_conflict ? ' (OMS/WFM CONFLICT)' : ''}`,
                mono: true,
                tone: primaryWo.has_oms_wfm_conflict ? 'danger' : 'success',
              },
              { label: 'Priority', value: primaryWo.priority, mono: true, tone: 'warning' },
              { label: 'Linked Outage', value: primaryWo.outage_id, mono: true },
              {
                label: 'Asset',
                value: primaryWo.affected_transformer_code || primaryWo.affected_transformer_id || rawData.transformer_id,
                mono: true,
                tone: 'brand',
              },
              { label: 'Locality', value: primaryWo.area_name || primaryWo.locality },
              { label: 'Assigned Crew', value: primaryWo.assigned_crew_id, mono: true },
              { label: 'Restoration Stage', value: primaryWo.restoration_status, mono: true },
              { label: 'Created At', value: formatTimestampIST(primaryWo.created_at), mono: true },
              { label: 'Dispatched At', value: formatTimestampIST(primaryWo.dispatched_at), mono: true },
              { label: 'Completed At', value: formatTimestampIST(primaryWo.completed_at), mono: true },
            ]}
          />
        )}

        <BoundedTableCard
          title="Work Order Records"
          count={wos.length}
          icon={<Wrench className="w-3.5 h-3.5 text-brand-600" />}
          emptyMessage="No matching maintenance work orders were found in the authorized division scope."
          headerActions={
            currentProfile.role === 'field_engineer' && onNavigateFeature ? (
              <button
                type="button"
                onClick={() => onNavigateFeature('workorders', { workOrderId: wos[0]?.work_order_id })}
                className="text-[11px] font-semibold text-brand-700 hover:text-brand-900"
              >
                Open Work Orders &rarr;
              </button>
            ) : undefined
          }
        >
          {(limit) => (
            <table className="w-full text-left border-collapse font-mono text-[11px]">
              <thead className="sticky top-0 bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                <tr>
                  <th className="py-2 px-2.5">WO ID</th>
                  <th className="py-2 px-2">Status</th>
                  <th className="py-2 px-2">Priority</th>
                  <th className="py-2 px-2">Outage</th>
                  <th className="py-2 px-2">Transformer</th>
                  <th className="py-2 px-2">Locality</th>
                  <th className="py-2 px-2.5">Crew</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {wos.slice(0, limit).map((wo, idx) => (
                  <tr key={idx} className="hover:bg-slate-50">
                    <td className="py-2 px-2.5 font-bold text-[#172630]">{wo.work_order_id}</td>
                    <td className="py-2 px-2">
                      <span className={wo.has_oms_wfm_conflict ? 'text-rose-700 font-bold' : 'text-emerald-700 font-semibold'}>
                        {wo.status} {wo.has_oms_wfm_conflict ? '(CONFLICT)' : ''}
                      </span>
                    </td>
                    <td className="py-2 px-2 text-amber-800">{wo.priority || 'N/A'}</td>
                    <td className="py-2 px-2 text-brand-700">{wo.outage_id || 'N/A'}</td>
                    <td className="py-2 px-2 text-sky-700">
                      {wo.affected_transformer_code || wo.affected_transformer_id || rawData.transformer_id || 'N/A'}
                    </td>
                    <td className="py-2 px-2 text-slate-600 font-sans">{wo.area_name || wo.locality || 'N/A'}</td>
                    <td className="py-2 px-2.5 text-slate-600">{wo.assigned_crew_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </BoundedTableCard>
      </div>
    );
  }

  // 15. Complaint Details
  if (toolName.includes('get_complaint_details') && rawData) {
    const cmps: any[] = Array.isArray(rawData.complaints)
      ? rawData.complaints
      : rawData.complaint
      ? [rawData.complaint]
      : [];
    const totalMatches = rawData.total_count ?? rawData.total_matching ?? cmps.length;
    const resolvedCount = cmps.filter((c) => ['RESOLVED', 'CLOSED'].includes(String(c.status || '').toUpperCase())).length;
    const openCount = cmps.length - resolvedCount;

    return (
      <div className="space-y-2.5 mt-2 text-xs">
        <RangeConstraintBadgeStrip response={response} rawData={rawData} />
        <div className="grid grid-cols-3 gap-2 text-center font-mono">
          <div className="bg-slate-50 p-2 rounded-xl border border-slate-200">
            <span className="text-[10px] text-slate-500 block uppercase">Total Matched</span>
            <span className="text-sm font-bold text-[#172630]">{totalMatches}</span>
          </div>
          <div className="bg-slate-50 p-2 rounded-xl border border-slate-200">
            <span className="text-[10px] text-slate-500 block uppercase">Open / Active</span>
            <span className="text-sm font-bold text-amber-800">{openCount}</span>
          </div>
          <div className="bg-slate-50 p-2 rounded-xl border border-slate-200">
            <span className="text-[10px] text-slate-500 block uppercase">Resolved</span>
            <span className="text-sm font-bold text-emerald-700">{resolvedCount}</span>
          </div>
        </div>

        <BoundedTableCard
          title="CIS Complaint Dockets"
          count={cmps.length}
          icon={<FileCheck className="w-3.5 h-3.5 text-amber-600" />}
          emptyMessage="No matching consumer complaint dockets were found for this query."
          headerActions={
            currentProfile.role === 'customer_service' && onNavigateFeature ? (
              <button
                type="button"
                onClick={() => onNavigateFeature('complaints', { complaintId: cmps[0]?.complaint_id })}
                className="text-[11px] font-semibold text-brand-700 hover:text-brand-900"
              >
                Open Complaints &rarr;
              </button>
            ) : undefined
          }
        >
          {(limit) => (
            <div className="divide-y divide-slate-100">
              {cmps.slice(0, limit).map((c, idx) => (
                <div key={idx} className="p-2.5 flex items-start justify-between gap-2.5 hover:bg-slate-50">
                  <div className="min-w-0 space-y-0.5">
                    <div className="font-mono text-[11px] font-bold text-[#172630] flex flex-wrap items-center gap-1.5">
                      <span>{c.complaint_id}</span>
                      <span className="px-1.5 py-0.5 rounded bg-slate-100 border border-slate-200 text-slate-700 text-[10px]">
                        {c.category}
                      </span>
                      {c.priority && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-50 border border-amber-200 text-amber-800 text-[10px]">
                          {c.priority}
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-slate-700">{c.complaint_text}</div>
                    <div className="text-[10px] font-mono text-slate-500 flex flex-wrap items-center gap-2">
                      {c.customer_id && <span>Consumer: {c.customer_id}</span>}
                      {(c.locality || c.area_name) && <span>· {c.locality || c.area_name}</span>}
                      {c.complaint_created_at && <span>· {formatTimestampIST(c.complaint_created_at)}</span>}
                    </div>
                  </div>
                  <div className="flex flex-col items-end gap-1.5 shrink-0">
                    <span className="px-2 py-0.5 rounded-full font-mono text-[10px] font-semibold bg-amber-50 border border-amber-200 text-amber-800">
                      {c.status}
                    </span>
                    {onSendFollowUp && c.customer_id && (
                      <button
                        type="button"
                        onClick={() => onSendFollowUp(`What is the current outage status for consumer ${c.customer_id}?`)}
                        className="text-[10px] font-semibold text-brand-700 hover:underline"
                      >
                        View Consumer
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </BoundedTableCard>
      </div>
    );
  }

  // 16. Consumer Directory Results
  if (toolName.includes('search_consumer_directory') && rawData) {
    const items: any[] = Array.isArray(rawData.items) ? rawData.items : [];
    const totalMatched = rawData.total_matching ?? items.length;
    const supFilter = typeof rawData.supply_status_filter === 'string' ? rawData.supply_status_filter : null;
    const connFilter = typeof rawData.connection_status_filter === 'string' ? rawData.connection_status_filter : null;
    const locFilter = typeof rawData.locality_filter === 'string' ? rawData.locality_filter : null;
    const supFilterLabel =
      supFilter === 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED'
        ? 'No Active Upstream Outage'
        : supFilter === 'UPSTREAM_OUTAGE_DETECTED'
        ? 'Upstream Outage Detected'
        : supFilter === 'NOT_ENERGIZED_NOT_APPLICABLE'
        ? 'Not Energized / Pending Pole'
        : supFilter;
    return (
      <div className="space-y-2.5 mt-2 text-xs">
        <RangeConstraintBadgeStrip response={response} rawData={rawData} />
        {(supFilterLabel || connFilter || locFilter) && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-slate-500 font-medium">Applied filter:</span>
            {locFilter && (
              <span className="px-2 py-0.5 rounded-full bg-slate-100 border border-slate-200 text-slate-700 font-medium">
                {locFilter}
              </span>
            )}
            {connFilter && (
              <span className="px-2 py-0.5 rounded-full bg-slate-100 border border-slate-200 text-slate-700 font-mono text-[10px]">
                {connFilter}
              </span>
            )}
            {supFilterLabel && (
              <span
                className={`px-2 py-0.5 rounded-full border font-semibold ${
                  supFilter === 'UPSTREAM_OUTAGE_DETECTED'
                    ? 'bg-rose-50 border-rose-200 text-rose-700'
                    : supFilter === 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED'
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                    : 'bg-amber-50 border-amber-200 text-amber-700'
                }`}
              >
                {supFilterLabel}
              </span>
            )}
          </div>
        )}
        <BoundedTableCard
          title="Consumer Directory Results"
          count={items.length}
          icon={<User className="w-3.5 h-3.5 text-brand-600" />}
          emptyMessage="No consumer accounts matched the current filters."
          headerActions={
            <div className="flex items-center gap-2">
              <span className="font-mono text-[11px] font-semibold text-brand-700">
                {Number(totalMatched).toLocaleString()} total matched
              </span>
              {currentProfile.role === 'customer_service' && onNavigateFeature && (
                <button
                  type="button"
                  onClick={() => onNavigateFeature('connections', { consumerId: items[0]?.customer_id })}
                  className="text-[11px] font-semibold text-brand-700 hover:text-brand-900"
                >
                  Open Directory &rarr;
                </button>
              )}
            </div>
          }
        >
          {(limit) => (
            <table className="w-full text-left border-collapse font-mono text-[11px]">
              <thead className="sticky top-0 bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                <tr>
                  <th className="py-2 px-2.5">Consumer ID</th>
                  <th className="py-2 px-2">Locality</th>
                  <th className="py-2 px-2">Connection</th>
                  <th className="py-2 px-2.5">Supply Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.slice(0, limit).map((it, idx) => (
                  <tr key={idx} className="hover:bg-slate-50">
                    <td className="py-2 px-2.5 font-bold text-[#172630]">
                      {onSendFollowUp ? (
                        <button
                          type="button"
                          onClick={() => onSendFollowUp(`What is the current outage status for consumer ${it.customer_id}?`)}
                          className="text-brand-700 hover:underline font-bold"
                        >
                          {it.customer_id}
                        </button>
                      ) : (
                        it.customer_id
                      )}
                    </td>
                    <td className="py-2 px-2 text-slate-600 font-sans">{it.locality || it.division_id || 'N/A'}</td>
                    <td className="py-2 px-2 text-slate-600">{it.connection_status}</td>
                    <td className="py-2 px-2.5">
                      <span className={it.supply_status === 'UPSTREAM_OUTAGE_DETECTED' ? 'text-rose-700 font-semibold' : 'text-emerald-700 font-semibold'}>
                        {it.supply_status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </BoundedTableCard>
      </div>
    );
  }

  // 17. Governance Audit Case Investigation & Analytics
  if (toolName.includes('get_audit_analytics') && rawData) {
    const auditData = stepDataFor('get_audit_analytics') || rawData;
    const caseAnalysis = auditData?.audit_case_analysis;
    const auditRec = auditData?.audit_record;
    if (caseAnalysis || auditRec) {
      const reqId = caseAnalysis?.request_id || auditRec?.request_id || '';
      const childTraces: any[] = Array.isArray(auditData?.traces) ? auditData.traces : [];
      const retrievedAt = formatTimestampIST(auditRec?.retrieved_at || caseAnalysis?.retrieved_at);
      const rawQuery = caseAnalysis?.raw_user_query || auditRec?.raw_user_query || null;
      const resolvedIntent = caseAnalysis?.resolved_intent || auditRec?.resolved_intent || null;
      const callerId = caseAnalysis?.user_id || auditRec?.user_id || null;
      const rawRole = caseAnalysis?.user_role || auditRec?.user_role || null;
      const roleLabel = formatRoleLabel(rawRole);
      const divisionScope = caseAnalysis?.division_scope || auditRec?.division_scope || null;
      const policyDecision =
        caseAnalysis?.authorization_decision || auditRec?.overall_policy_decision || null;
      const authReason = caseAnalysis?.authorization_reason || auditRec?.denial_reason || null;
      const execStatus = caseAnalysis?.execution_status || auditRec?.overall_status || null;
      const totalChildRecords = childTraces.reduce(
        (acc, t) => acc + (typeof t.records_returned_count === 'number' ? t.records_returned_count : 0),
        0
      );
      const toolNamesList = childTraces.map((t) => t.tool_name).filter(Boolean);
      const execDurationMs =
        auditRec?.execution_time_ms ??
        (childTraces.length > 0
          ? childTraces.reduce((acc, t) => acc + (typeof t.execution_time_ms === 'number' ? t.execution_time_ms : 0), 0)
          : null);

      return (
        <div className="space-y-2.5 mt-2 text-xs">
          <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
              <div className="min-w-0">
                <span className="font-bold text-[#172630] uppercase tracking-wider block">
                  Audit Case Investigation
                </span>
                {reqId && (
                  <div className="text-[11px] font-mono text-brand-700 [overflow-wrap:anywhere] mt-0.5">
                    Audit Case: <code>{reqId}</code>
                  </div>
                )}
              </div>
              <span className="font-mono text-[10px] font-bold text-amber-900 bg-amber-50 px-2 py-0.5 rounded-md border border-amber-200 shrink-0">
                {caseAnalysis?.classification_quadrant ||
                  caseAnalysis?.denial_cause_category ||
                  auditRec?.overall_policy_decision ||
                  'RECORD'}
              </span>
            </div>

            <DetailSectionList
              title="Request Details"
              rows={[
                { label: 'Timestamp', value: retrievedAt, mono: true },
                { label: 'Caller', value: callerId, mono: true },
                { label: 'Role', value: roleLabel },
                { label: 'Division Scope', value: divisionScope, mono: true },
                { label: 'User Query', value: rawQuery },
                { label: 'Resolved Intent', value: resolvedIntent, mono: true, tone: 'brand' },
              ]}
            />

            <DetailSectionList
              title="Authorization"
              rows={[
                {
                  label: 'Policy Decision',
                  value: policyDecision,
                  mono: true,
                  tone: policyDecision === 'DENY' ? 'danger' : 'success',
                },
                { label: 'Authorization Reason', value: authReason },
                { label: 'Applied Role', value: rawRole, mono: true },
                { label: 'Denial Category', value: caseAnalysis?.denial_cause_category, mono: true },
              ]}
            />

            <DetailSectionList
              title="Execution"
              rows={[
                {
                  label: 'Execution Status',
                  value: execStatus,
                  mono: true,
                  tone: execStatus === 'FAILED' || execStatus === 'DENIED' ? 'danger' : 'success',
                },
                { label: 'Child Tool Executions', value: String(childTraces.length), mono: true },
                {
                  label: 'Tool(s) Executed',
                  value: toolNamesList.length > 0 ? toolNamesList.join(', ') : null,
                  mono: true,
                  tone: 'brand',
                },
                {
                  label: 'Records Returned',
                  value: childTraces.length > 0 ? String(totalChildRecords) : null,
                  mono: true,
                },
                {
                  label: 'Execution Duration',
                  value: execDurationMs !== null && execDurationMs !== undefined ? `${execDurationMs} ms` : null,
                  mono: true,
                },
                { label: 'Failure Stage', value: caseAnalysis?.failure_stage, mono: true, tone: 'danger' },
                { label: 'Failure Cause', value: caseAnalysis?.failure_cause, tone: 'danger' },
              ]}
            />

            {childTraces.length > 0 && (
              <div className="overflow-x-auto bg-white border border-[#d7e1e7] rounded-xl">
                <table className="w-full text-left border-collapse font-mono text-[10px]">
                  <thead className="bg-[#f7fafb] border-b border-slate-200 text-slate-500 uppercase">
                    <tr>
                      <th className="py-1.5 px-2">Step</th>
                      <th className="py-1.5 px-2">Tool</th>
                      <th className="py-1.5 px-2">Policy</th>
                      <th className="py-1.5 px-2">Status</th>
                      <th className="py-1.5 px-2 text-right">Records</th>
                      <th className="py-1.5 px-2 text-right">Latency</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {childTraces.map((tr: any, tIdx: number) => (
                      <tr key={tIdx} className="hover:bg-slate-50">
                        <td className="py-1.5 px-2 text-slate-500">#{tr.step_index ?? tIdx + 1}</td>
                        <td className="py-1.5 px-2 font-semibold text-brand-700">{tr.tool_name}</td>
                        <td className="py-1.5 px-2">{tr.policy_decision}</td>
                        <td className="py-1.5 px-2">{tr.execution_status || tr.status}</td>
                        <td className="py-1.5 px-2 text-right">{tr.records_returned_count ?? 0}</td>
                        <td className="py-1.5 px-2 text-right">
                          {tr.execution_time_ms !== undefined && tr.execution_time_ms !== null
                            ? `${tr.execution_time_ms} ms`
                            : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {onSelectAuditLog && reqId && (
              <button
                type="button"
                onClick={() => onSelectAuditLog(reqId)}
                className="text-[11px] text-brand-700 hover:text-brand-900 font-semibold inline-flex items-center gap-1"
              >
                Inspect Audit Trace &rarr;
              </button>
            )}
          </div>
        </div>
      );
    }

    const entries: any[] = Array.isArray(auditData.recent_entries) ? auditData.recent_entries : [];
    return (
      <div className="space-y-2 mt-2 text-xs">
        <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
            <span className="font-bold text-[#172630] uppercase tracking-wider">Governance Audit Analytics</span>
            <span className="font-mono text-[11px] font-semibold text-amber-800">
              Total: {auditData.total_matching_queries ?? 0} · Denied: {auditData.denied_queries_count ?? 0} · Failed: {auditData.failed_queries_count ?? 0}
            </span>
          </div>
          <div className="space-y-1.5">
            {entries.slice(0, 5).map((e, idx) => (
              <div key={idx} className="bg-white p-2.5 rounded-xl border border-[#d7e1e7] flex items-center justify-between gap-2">
                <div className="min-w-0 space-y-0.5">
                  <div className="font-mono text-[10px] font-semibold text-slate-700 truncate">
                    {e.user_role} · {e.overall_policy_decision} · {e.resolved_intent || 'Conversational'}
                  </div>
                  <div className="text-[11px] text-[#475864] truncate">{e.raw_user_query}</div>
                </div>
                {onSelectAuditLog && e.request_id && (
                  <button
                    type="button"
                    onClick={() => onSelectAuditLog(e.request_id)}
                    className="px-2.5 py-1 rounded-lg bg-amber-50 hover:bg-amber-100 border border-amber-200 text-amber-900 font-mono text-[10px] font-semibold shrink-0"
                  >
                    Inspect Trace
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  // 18. System Provenance
  if (toolName.includes('get_system_provenance') && Array.isArray(rawData?.schemas)) {
    return (
      <div className="space-y-2 mt-2 text-xs">
        <div className="bg-slate-50 border border-[#d7e1e7] rounded-xl p-4 space-y-2.5">
          <span className="font-bold text-[#172630] uppercase tracking-wider block border-b border-slate-200 pb-2">
            PostgreSQL Schema Provenance ({rawData.total_records_across_schemas?.toLocaleString?.()} rows)
          </span>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 font-mono text-[11px]">
            {rawData.schemas.map((s: any) => (
              <div key={s.schema_name} className="bg-white p-2.5 rounded-xl border border-slate-200">
                <div className="font-bold text-brand-700">{s.schema_name}</div>
                <div className="text-slate-600">{s.total_records?.toLocaleString?.()} total records</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  // 19. Outage-Affected Distribution Transformers
  if (toolName.includes('get_outage_affected_transformers') && rawData) {
    const txData = stepDataFor('get_outage_affected_transformers') || rawData;
    const items: any[] = Array.isArray(txData.affected_transformers) ? txData.affected_transformers : [];
    const divSummary: any[] = Array.isArray(txData.division_summary) ? txData.division_summary : [];
    const unresolvedCount = Number(txData.unresolved_outage_count ?? 0);
    const unlinkedDivCount = Number(txData.unassociated_division_outage_count ?? 0);

    return (
      <div className="space-y-3 mt-2 text-xs">
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
            <div className="flex items-center gap-2">
              <Zap className="w-4 h-4 text-rose-600" />
              <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Outage-Affected Distribution Transformers ({txData.area_name || txData.division_scope || 'ALL'})
              </h4>
            </div>
            <span className="text-[10px] px-2.5 py-0.5 rounded-full font-mono font-bold bg-rose-50 text-rose-700 border border-rose-200">
              Status: {txData.status_filter || 'ACTIVE'}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2 text-center font-mono">
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Distinct Transformers</span>
              <span className="text-sm font-bold text-rose-700">
                {txData.distinct_affected_transformers_count ?? txData.distinct_affected_transformer_count ?? (items.length || (Array.isArray(txData.affected_transformer_ids) ? txData.affected_transformer_ids.length : 0))}
              </span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Outage Records</span>
              <span className="text-sm font-bold text-amber-800">{txData.matching_outage_records_count ?? txData.count ?? 0}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-500 block uppercase">Total in Scope</span>
              <span className="text-sm font-bold text-slate-900">{txData.total_transformers_in_scope ?? txData.total_domain_records ?? 0}</span>
            </div>
          </div>

          {divSummary.length > 0 && (
            <div className="flex flex-wrap gap-1.5 text-[10px] font-mono">
              {divSummary.map((d: any, idx: number) => (
                <span key={idx} className="px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-700">
                  {String(d.division_id || '').replace(/^VISAKHAPATNAM-/i, '')}
                  {Array.isArray(d.areas) && d.areas.length > 0 ? ` (${d.areas.join(', ')})` : ''}: {d.distinct_affected_transformers_count} TX / {d.matching_outage_records_count} outages
                </span>
              ))}
            </div>
          )}

          {(unresolvedCount > 0 || unlinkedDivCount > 0) && (
            <div className="bg-amber-50 border border-amber-200 rounded-xl px-3 py-2 text-[11px] text-amber-900 flex items-center gap-1.5">
              <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
              <span>
                Unresolved transformer associations: {unresolvedCount > 0 ? `${unresolvedCount} matching outage record(s) without a linked transformer` : `${unlinkedDivCount} unlocalized division outage(s)`}.
              </span>
            </div>
          )}

          {items.length > 0 && (
            <div className="overflow-x-auto max-h-52 overflow-y-auto bg-white border border-slate-200 rounded-xl">
              <table className="w-full text-left border-collapse font-mono text-[11px]">
                <thead className="sticky top-0 bg-slate-50 border-b border-slate-200 text-[10px] text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-2.5">Transformer</th>
                    <th className="py-2 px-2">Division / Locality</th>
                    <th className="py-2 px-2.5 text-right">Outages</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {items.map((it: any, idx: number) => (
                    <tr key={it.transformer_id || idx} className="hover:bg-slate-50">
                      <td className="py-1.5 px-2.5 text-rose-700 font-bold">
                        {it.transformer_id}
                        {it.transformer_code ? ` (${it.transformer_code})` : ''}
                      </td>
                      <td className="py-1.5 px-2 text-slate-700">
                        {String(it.division_id || '').replace(/^VISAKHAPATNAM-/i, '')} · {it.area_name || 'N/A'}
                      </td>
                      <td className="py-1.5 px-2.5 text-right text-amber-800 font-semibold">{it.outage_count ?? 1}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    );
  }

  // Multi-Step Chart Comparison
  if (Array.isArray(response.evidence?.steps) && response.evidence.steps.length >= 2 && response.visualization?.chart_data) {
    const cd = response.visualization.chart_data;
    const labels: string[] = cd.labels || [];
    const values: number[] = cd.series || (cd as any).values || [];
    const maxVal = Math.max(...values, 1);
    return (
      <div className="space-y-2 mt-2 text-xs">
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-2.5">
          <span className="font-bold text-slate-900 uppercase tracking-wider block border-b border-slate-200 pb-2">
            {cd.title || 'Multi-Step Comparison'}
          </span>
          <div className="space-y-2">
            {labels.map((lbl, idx) => {
              const val = values[idx] ?? 0;
              const pct = Math.round((val / maxVal) * 100);
              return (
                <div key={idx} className="space-y-1">
                  <div className="flex justify-between font-mono text-[11px]">
                    <span className="text-slate-700 font-semibold">{lbl}</span>
                    <span className="text-brand-700 font-bold">{val}</span>
                  </div>
                  <div className="w-full h-2.5 bg-white rounded-full overflow-hidden border border-slate-200">
                    <div className="h-full bg-brand-600 rounded-full" style={{ width: `${Math.max(pct, 4)}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    );
  }

  // 20. Individual Grid Asset Inspection (Substation / Feeder / Transformer / Pole)
  const assetModel = extractAssetInspection(toolName, rawData);
  if (assetModel) {
    const isHealthy = ['IN_SERVICE', 'ACTIVE', 'OPERATIONAL'].includes(assetModel.status.toUpperCase());
    return (
      <div className="space-y-2.5 mt-2 text-xs">
        <RangeConstraintBadgeStrip response={response} rawData={rawData} />
        <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
          <div className="flex items-center gap-2">
              <Box className="w-4 h-4 text-brand-600" />
              <div>
                <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                  {assetModel.assetType}: {assetModel.codeOrName}
                </h4>
                <span className="font-mono text-[11px] text-slate-500">ID: {assetModel.assetId}</span>
              </div>
            </div>
            <span
              className={`px-2.5 py-0.5 rounded-full font-mono text-[10px] font-bold border ${
                isHealthy
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : 'bg-amber-50 text-amber-800 border-amber-200'
              }`}
            >
              {assetModel.status}
            </span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 font-mono">
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-400 block uppercase">Rating / Type</span>
              <span className="font-bold text-slate-900">{assetModel.capacityOrVoltage || 'Unavailable'}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-400 block uppercase">Division</span>
              <span className="font-semibold text-slate-900">{assetModel.divisionId || 'Unavailable'}</span>
            </div>
            <div className="bg-white p-2.5 rounded-xl border border-slate-200">
              <span className="text-[10px] text-slate-400 block uppercase">Locality</span>
              <span className="font-semibold text-slate-900">{assetModel.locality || 'Unavailable'}</span>
            </div>
            {currentProfile.role !== 'customer_service' &&
              assetModel.latitude !== null &&
              assetModel.longitude !== null && (
                <div className="bg-white p-2.5 rounded-xl border border-slate-200 col-span-2 sm:col-span-3">
                  <span className="text-[10px] text-slate-400 block uppercase">GIS Coordinates (Lat, Lon)</span>
                  <span className="font-semibold text-slate-900">
                    {assetModel.latitude.toFixed(6)}, {assetModel.longitude.toFixed(6)}
                  </span>
                </div>
              )}
          </div>

          {(assetModel.parentRef || assetModel.downstreamCountLabel || assetModel.activeOutageId) && (
            <div className="bg-white border border-slate-200 rounded-xl p-2.5 flex flex-wrap items-center gap-3 text-[11px] font-mono">
              {assetModel.parentRef && (
                <span>
                  Upstream Parent: <strong className="text-brand-700">{assetModel.parentRef}</strong>
                </span>
              )}
              {assetModel.downstreamCountLabel && (
                <span>
                  Connected: <strong className="text-slate-900">{assetModel.downstreamCountLabel}</strong>
                </span>
              )}
              {assetModel.activeOutageId && (
                <span className="text-rose-700 font-bold">
                  Active Outage: {assetModel.activeOutageId}
                </span>
              )}
            </div>
          )}

          {(onLocateAsset || onSendFollowUp) && (
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              {currentProfile.role !== 'customer_service' &&
                onLocateAsset &&
                assetModel.latitude !== null &&
                assetModel.longitude !== null && (
                  <button
                    type="button"
                    onClick={() => onLocateAsset(assetModel.assetId, assetModel.latitude!, assetModel.longitude!)}
                    className="px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-800 font-semibold inline-flex items-center gap-1 transition-colors"
                  >
                    <MapPin className="w-3.5 h-3.5" /> Open on Map
                  </button>
                )}
              {onSendFollowUp && (
                <button
                  type="button"
                  onClick={() => onSendFollowUp(`Check outages affecting ${assetModel.assetId}`)}
                  className="px-3 py-1.5 rounded-xl bg-white hover:bg-brand-50 border border-[#d7e1e7] text-brand-700 font-semibold transition-colors"
                >
                  View Related Outages
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    );
  }

  // Default Grounded Summary / Empty-State Unavailable Card + Provenance Button
  const hasEmptyDataset =
    rawData &&
    ((Array.isArray(rawData.items) && rawData.items.length === 0) ||
      rawData.records_returned_count === 0);

  return (
    <div className="space-y-2 mt-2">
      <RangeConstraintBadgeStrip response={response} rawData={rawData} />
      {hasEmptyDataset && (
        <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 text-xs text-slate-600 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 text-slate-400 shrink-0" />
          <span>No matching operational records matched this query within your authorized scope.</span>
        </div>
      )}
      {response.grounded && (
        <div className="flex items-center gap-1.5 text-xs text-slate-600">
          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
          <span>Grounded deterministic response ({response.grounded_response?.evidence_summary?.records_returned_count ?? 1} source records).</span>
        </div>
      )}
      {onInspectEvidence && response.evidence && (
        <button
          type="button"
          onClick={() => onInspectEvidence(response)}
          className="text-[11px] text-brand-700 hover:text-brand-800 flex items-center gap-1 mt-1 font-mono font-semibold"
        >
          <FileCheck className="w-3.5 h-3.5 text-brand-600" />
          <span>Inspect Provenance Details</span>
        </button>
      )}
    </div>
  );
};
