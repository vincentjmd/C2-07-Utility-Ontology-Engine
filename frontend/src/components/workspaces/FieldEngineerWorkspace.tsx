import React, { useEffect, useState, useCallback } from 'react';
import {
  MapPin,
  AlertTriangle,
  Lock,
  Activity,
  Cpu,
  Zap,
  Wrench,
  Layers,
  CheckCircle2,
  RefreshCw,
  Eye,
  Sparkles,
  Users,
} from 'lucide-react';
import { AuthSession } from '../../types/auth';
import { api } from '../../services/api';
import { AssignedCoverageResponse } from '../../types/dashboard';
import { NetworkMap } from '../NetworkMap';
import { TopologyExplorer, TopologySyncOutcome } from '../TopologyExplorer';
import { EvidenceDrawer } from '../EvidenceDrawer';
import { ChatMessage, GatewayQueryResponse, WorkspaceSnapshot } from '../../types/gateway';
import { GeoJSONFeatureCollection } from '../../types/gis';
import { KpiCard, PageHeader, SectionCard, StatusBadge, DetailDrawer } from '../ui';

interface FieldEngineerWorkspaceProps {
  session: AuthSession;
  activeTab: 'overview' | 'gis' | 'topology' | 'workorders';
  onTabChange?: (tab: 'overview' | 'gis' | 'topology' | 'workorders') => void;
  messages: ChatMessage[];
  isGatewayLoading: boolean;
  onSendQuery: (query: string) => Promise<void>;
  onInspectEvidence: (response: GatewayQueryResponse) => void;
  onLocateAsset?: (assetId: string, lat?: number, lon?: number) => void;
  selectedWorkOrderId?: string | null;
  onSelectWorkOrder?: (woId: string | null) => void;
  onOpenAssistant?: () => void;
  dashboardRefreshVersion?: number;
  dashboardSync?: {
    version: number;
    division?: string;
    statusFilter?: string;
    chartData?: {
      type: 'bar' | 'pie';
      title: string;
      labels: string[];
      series: number[];
    } | null;
    clear?: boolean;
  } | null;
  workOrderSync?: {
    version: number;
    status?: string;
    priority?: string;
    locality?: string;
    search?: string;
    selected_id?: string | null;
    clear?: boolean;
  } | null;
  onWorkOrderSyncOutcome?: (outcome: { version: number; ok: boolean; selectedId?: string | null; reason?: string }) => void;
  topologySync?: {
    version: number;
    id: string;
    mode: 'consumer' | 'substation' | 'feeder' | 'transformer';
  } | null;
  onTopologySyncOutcome?: (outcome: TopologySyncOutcome) => void;
  onSnapshotChange?: (snap: WorkspaceSnapshot) => void;
  selectedArea: string;
  onSelectArea: (area: string) => void;
  assetCollection: GeoJSONFeatureCollection | null;
  poleCollection: GeoJSONFeatureCollection | null;
  selectedTransformer: string | null;
  onSelectTransformer: (txId: string) => void;
  mapCenter: [number, number];
  mapZoom: number;
  isMapLoading: boolean;
  mapError: string | null;
  highlightedAssetIds?: string[];
  highlightStatusMap?: Record<string, string>;
  gisStatusFilter?: 'ALL' | 'ACTIVE' | 'RESTORED';
  onChangeGisStatusFilter?: (f: 'ALL' | 'ACTIVE' | 'RESTORED') => void;
  rawMapAssetsCount?: number;
  onRefreshMap: () => void;
  onResetView: () => void;
  isEvidenceOpen: boolean;
  selectedResponse: GatewayQueryResponse | null;
  onCloseEvidence: () => void;
}

export const FieldEngineerWorkspace: React.FC<FieldEngineerWorkspaceProps> = ({
  session,
  activeTab,
  onTabChange,
  messages,
  onSendQuery,
  selectedWorkOrderId,
  onSelectWorkOrder,
  onOpenAssistant,
  dashboardRefreshVersion = 0,
  dashboardSync,
  workOrderSync,
  onWorkOrderSyncOutcome,
  topologySync,
  onTopologySyncOutcome,
  onSnapshotChange,
  selectedArea,
  onSelectArea,
  assetCollection,
  poleCollection,
  onSelectTransformer,
  mapCenter,
  mapZoom,
  isMapLoading,
  mapError,
  highlightedAssetIds,
  highlightStatusMap,
  gisStatusFilter = 'ALL',
  onChangeGisStatusFilter,
  rawMapAssetsCount,
  onRefreshMap,
  onResetView,
  isEvidenceOpen,
  selectedResponse,
  onCloseEvidence,
}) => {
  const isNorth = session.division_scope === 'VISAKHAPATNAM-NORTH';
  const divisionName = isNorth ? 'Visakhapatnam North' : 'Visakhapatnam South';

  const divisionMetrics = isNorth
    ? {
        substations: '1 Substation (SUB-VSP-002 Madhurawada)',
        feeders: '6 Primary Feeders (11 kV)',
        transformers: '90 Distribution Transformers',
        poles: '4,050 Distribution Poles (80/20 in-line / tap-off)',
        consumers: '3,600 Mapped Billing Accounts',
        localities: ['Madhurawada', 'MVP Colony'],
      }
    : {
        substations: '2 Substations (SUB-VSP-003 Gajuwaka, SUB-VSP-004 Kurmannapalem)',
        feeders: '8 Primary Feeders (11 kV)',
        transformers: '120 Distribution Transformers',
        poles: '5,400 Distribution Poles (80/20 in-line / tap-off)',
        consumers: '4,800 Mapped Billing Accounts',
        localities: ['Gajuwaka', 'Kurmannapalem'],
      };

  const sampleWorkOrders = isNorth
    ? [
        {
          id: 'WO-VSP-N-0101',
          outage_id: 'OUT-VSP-0092',
          asset: 'TR-0091 (DTS-VSP-0091)',
          locality: 'Madhurawada',
          type: 'Transformer Fuse Replacement',
          status: 'ON_SITE',
          crew: 'CREW-NORTH-A',
          priority: 'HIGH',
        },
        {
          id: 'WO-VSP-N-0102',
          outage_id: 'OUT-VSP-0095',
          asset: 'POL-VSP-04120',
          locality: 'MVP Colony',
          type: 'LT Line Sag Correction',
          status: 'DISPATCHED',
          crew: 'CREW-NORTH-B',
          priority: 'MEDIUM',
        },
        {
          id: 'WO-VSP-N-0103',
          outage_id: 'OUT-VSP-0098',
          asset: 'FDR-VSP-008',
          locality: 'Madhurawada',
          type: 'Tree Branch Trimming along 11 kV corridor',
          status: 'REPAIRING',
          crew: 'CREW-NORTH-C',
          priority: 'HIGH',
        },
        {
          id: 'WO-VSP-N-0104',
          outage_id: 'OUT-VSP-0088',
          asset: 'TR-0105 (DTS-VSP-0105)',
          locality: 'MVP Colony',
          type: 'Earth Resistance Test & Busbar Inspection',
          status: 'COMPLETED',
          crew: 'CREW-NORTH-A',
          priority: 'LOW',
        },
      ]
    : [
        {
          id: 'WO-VSP-S-0201',
          outage_id: 'OUT-VSP-0182',
          asset: 'TR-0181 (DTS-VSP-0181)',
          locality: 'Gajuwaka',
          type: 'Distribution Transformer Oil Leakage Repair',
          status: 'ON_SITE',
          crew: 'CREW-SOUTH-1',
          priority: 'HIGH',
        },
        {
          id: 'WO-VSP-S-0202',
          outage_id: 'OUT-VSP-0189',
          asset: 'POL-VSP-08240',
          locality: 'Kurmannapalem',
          type: 'Jumper Cable Re-clamping',
          status: 'DISPATCHED',
          crew: 'CREW-SOUTH-2',
          priority: 'MEDIUM',
        },
        {
          id: 'WO-VSP-S-0203',
          outage_id: 'OUT-VSP-0194',
          asset: 'FDR-VSP-015',
          locality: 'Gajuwaka',
          type: 'Insulator Replacement on 11 kV corridor',
          status: 'REPAIRING',
          crew: 'CREW-SOUTH-3',
          priority: 'HIGH',
        },
        {
          id: 'WO-VSP-S-0204',
          outage_id: 'OUT-VSP-0178',
          asset: 'TR-0210 (DTS-VSP-0210)',
          locality: 'Kurmannapalem',
          type: 'Lightning Arrester Verification',
          status: 'COMPLETED',
          crew: 'CREW-SOUTH-1',
          priority: 'LOW',
        },
      ];

  const [workOrderStatusFilter, setWorkOrderStatusFilter] = useState<string>('ALL');
  const [workOrderPriorityFilter, setWorkOrderPriorityFilter] = useState<string>('ALL');
  const [workOrderLocalityFilter, setWorkOrderLocalityFilter] = useState<string>('ALL');
  const [workOrderSearchFilter, setWorkOrderSearchFilter] = useState<string>('');
  const [drawerWorkOrderId, setDrawerWorkOrderId] = useState<string | null>(null);
  const [liveOverviewMetrics, setLiveOverviewMetrics] = useState<{
    substations: number;
    feeders: number;
    transformers: number;
    poles: number;
    active_outages: number;
    open_work_orders: number;
  } | null>(null);
  const [liveWorkOrders, setLiveWorkOrders] = useState<Array<{
    id: string;
    outage_id: string;
    asset: string;
    locality: string;
    type: string;
    status: string;
    crew: string;
    priority: string;
    has_conflict?: boolean;
  }> | null>(null);
  const [woSummaryCounts, setWoSummaryCounts] = useState<{
    total: number;
    open: number;
    completed: number;
    conflict: number;
  } | null>(null);
  const [woError, setWoError] = useState<string | null>(null);
  const [overviewError, setOverviewError] = useState<string | null>(null);
  const [assignedCoverage, setAssignedCoverage] = useState<AssignedCoverageResponse | null>(null);
  const [isCoverageLoading, setIsCoverageLoading] = useState<boolean>(false);
  const [coverageError, setCoverageError] = useState<string | null>(null);

  useEffect(() => {
    if (session.user_role !== 'field_engineer') {
      setAssignedCoverage(null);
      return;
    }
    if (typeof (api as any).getAssignedCoverage !== 'function') return;
    let cancelled = false;
    setIsCoverageLoading(true);
    setCoverageError(null);
    setAssignedCoverage(null);
    api.getAssignedCoverage()
      .then((cov) => {
        if (!cancelled) setAssignedCoverage(cov);
      })
      .catch((err: any) => {
        if (!cancelled) setCoverageError(err?.message || 'Unable to load assigned consumer coverage.');
      })
      .finally(() => {
        if (!cancelled) setIsCoverageLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [session.user_role, session.division_scope, dashboardRefreshVersion]);

  useEffect(() => {
    if (typeof (api as any).getDashboardMetrics !== 'function') return;
    setOverviewError(null);
    api.getDashboardMetrics()
      .then((m) => {
        setLiveOverviewMetrics({
          substations: m.grid_inventory.substations_count,
          feeders: m.grid_inventory.feeders_count,
          transformers: m.grid_inventory.transformers_count,
          poles: m.grid_inventory.poles_count,
          active_outages: m.operational_status.active_outages,
          open_work_orders: m.operational_status.open_work_orders,
        });
      })
      .catch((err: any) => {
        setOverviewError(err?.message || 'Failed to load division metrics.');
      });
  }, [session.division_scope, dashboardRefreshVersion, dashboardSync?.version]);

  const loadWorkOrders = useCallback(async (overrides?: {
    status?: string;
    priority?: string;
    locality?: string;
    search?: string;
  }) => {
    const st = overrides?.status !== undefined ? overrides.status : workOrderStatusFilter;
    const pr = overrides?.priority !== undefined ? overrides.priority : workOrderPriorityFilter;
    const loc = overrides?.locality !== undefined ? overrides.locality : workOrderLocalityFilter;
    const srch = overrides?.search !== undefined ? overrides.search : workOrderSearchFilter;
    if (typeof (api as any).listWorkOrders !== 'function') {
      return { ok: true, items: sampleWorkOrders.map((s) => s.id) };
    }
    setWoError(null);
    try {
      const res = await api.listWorkOrders({
        status: st,
        priority: pr,
        locality: loc,
        work_order_id: srch || undefined,
        limit: 50,
      });
      const mapped = res.items.map((w) => ({
        id: w.work_order_id,
        outage_id: w.outage_id || 'UNLINKED',
        asset: w.affected_transformer_code
          ? `${w.affected_transformer_code} (${w.affected_transformer_id})`
          : w.affected_transformer_id || 'Division Asset',
        locality: w.area_name || divisionName,
        type: w.restoration_status
          ? `Restoration Stage: ${w.restoration_status}`
          : 'Field Maintenance Ticket',
        status: w.status,
        crew: w.assigned_crew_id || 'UNASSIGNED',
        priority: w.priority || 'MEDIUM',
        has_conflict: w.has_conflict,
      }));
      setLiveWorkOrders(mapped);
      setWoSummaryCounts({
        total: res.total_matching,
        open: res.open_count,
        completed: res.completed_count,
        conflict: res.conflict_count,
      });
      return { ok: true, items: mapped.map((m) => m.id) };
    } catch (err: any) {
      setWoError(err?.message || 'Unable to load live WFM work orders; showing fallback sample fixture.');
      return { ok: false, items: [] as string[], reason: err?.message || 'Work orders API error' };
    }
  }, [workOrderStatusFilter, workOrderPriorityFilter, workOrderLocalityFilter, workOrderSearchFilter, divisionName]);

  useEffect(() => {
    loadWorkOrders();
  }, [loadWorkOrders, session.division_scope]);

  useEffect(() => {
    if (!workOrderSync || !workOrderSync.version) return;
    let cancelled = false;
    (async () => {
      if (workOrderSync.clear) {
        setWorkOrderStatusFilter('ALL');
        setWorkOrderPriorityFilter('ALL');
        setWorkOrderLocalityFilter('ALL');
        setWorkOrderSearchFilter('');
        onSelectWorkOrder?.(null);
        const r = await loadWorkOrders({ status: 'ALL', priority: 'ALL', locality: 'ALL', search: '' });
        if (!cancelled) onWorkOrderSyncOutcome?.({ version: workOrderSync.version, ok: r.ok, reason: r.reason });
        return;
      }
      const nextStatus = workOrderSync.status || 'ALL';
      const nextPriority = workOrderSync.priority || 'ALL';
      const nextLocality = workOrderSync.locality || 'ALL';
      const nextSearch = workOrderSync.search ?? '';
      setWorkOrderStatusFilter(nextStatus);
      setWorkOrderPriorityFilter(nextPriority);
      setWorkOrderLocalityFilter(nextLocality);
      setWorkOrderSearchFilter(nextSearch);
      const r = await loadWorkOrders({ status: nextStatus, priority: nextPriority, locality: nextLocality, search: nextSearch });
      const targetId = workOrderSync.selected_id || null;
      const foundTarget = !targetId || r.items.includes(targetId);
      if (targetId && foundTarget) {
        onSelectWorkOrder?.(targetId);
      } else if (!targetId) {
        onSelectWorkOrder?.(null);
      }
      if (!cancelled) {
        onWorkOrderSyncOutcome?.({
          version: workOrderSync.version,
          ok: r.ok && foundTarget,
          selectedId: foundTarget ? targetId : null,
          reason: !r.ok
            ? r.reason
            : !foundTarget
            ? `Work Order ${targetId} was not found in rendered rows.`
            : undefined,
        });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [workOrderSync?.version]);

  const displayedWorkOrders = liveWorkOrders ?? sampleWorkOrders;
  const activeDrawerWo = displayedWorkOrders.find((w) => w.id === drawerWorkOrderId) || null;

  useEffect(() => {
    if (!divisionMetrics.localities.includes(selectedArea)) {
      onSelectArea(divisionMetrics.localities[0]);
    }
  }, [session.division_scope, selectedArea]);

  useEffect(() => {
    const shownPts = (assetCollection?.features || []).filter((f) => f.geometry?.type === 'Point');
    const excludedCnt =
      gisStatusFilter !== 'ALL' && rawMapAssetsCount !== undefined
        ? Math.max(0, rawMapAssetsCount - shownPts.length)
        : 0;
    onSnapshotChange?.({
      active_tab: 'overview',
      role: session.user_role,
      division_scope: session.division_scope,
      selected_area: selectedArea,
      outage_status_filter: gisStatusFilter,
      filters: { area_name: selectedArea, status_filter: gisStatusFilter },
      overview_metrics: liveOverviewMetrics,
      map_assets_count: assetCollection?.features?.length,
      visible_asset_ids: shownPts.map((f) => f.id).slice(0, 50),
      excluded_non_active_count: excludedCnt,
      loading: isMapLoading,
      error: mapError || overviewError,
    });
    onSnapshotChange?.({
      active_tab: 'gis',
      role: session.user_role,
      division_scope: session.division_scope,
      selected_area: selectedArea,
      outage_status_filter: gisStatusFilter,
      filters: { area_name: selectedArea, status_filter: gisStatusFilter },
      map_assets_count: assetCollection?.features?.length,
      map_transformers_count: shownPts.filter((f) => (f.properties as any)?.asset_type === 'transformer').length,
      visible_asset_ids: shownPts.map((f) => f.id).slice(0, 50),
      excluded_non_active_count: excludedCnt,
      highlighted_count: highlightedAssetIds?.length ?? 0,
      loading: isMapLoading,
      error: mapError || overviewError,
    });
  }, [session.user_role, session.division_scope, selectedArea, gisStatusFilter, rawMapAssetsCount, highlightedAssetIds, liveOverviewMetrics, assetCollection, isMapLoading, mapError, overviewError, onSnapshotChange]);

  useEffect(() => {
    onSnapshotChange?.({
      active_tab: 'workorders',
      role: session.user_role,
      division_scope: session.division_scope,
      displayed_count: displayedWorkOrders.length,
      total_count: woSummaryCounts?.total ?? displayedWorkOrders.length,
      summary_counts: woSummaryCounts,
      visible_row_ids: displayedWorkOrders.slice(0, 12).map((w) => w.id),
      visible_rows: displayedWorkOrders.slice(0, 10).map((w) => ({
        work_order_id: w.id,
        outage_id: w.outage_id,
        status: w.status,
        priority: w.priority,
        locality: w.locality,
      })),
      error: woError,
      filters: {
        status: workOrderStatusFilter,
        priority: workOrderPriorityFilter,
        locality: workOrderLocalityFilter,
        search: workOrderSearchFilter || undefined,
      },
      selected_work_order_id: selectedWorkOrderId || null,
    });
  }, [
    session.user_role,
    session.division_scope,
    displayedWorkOrders,
    woSummaryCounts,
    woError,
    workOrderStatusFilter,
    workOrderPriorityFilter,
    workOrderLocalityFilter,
    workOrderSearchFilter,
    selectedWorkOrderId,
    onSnapshotChange,
  ]);

  return (
    <div className="flex-1 flex flex-col overflow-hidden bg-[#f1f5f7]">
      {/* Assigned Division Scope Banner */}
      <div className="bg-white border-b border-slate-200 px-5 lg:px-7 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs shrink-0">
        <div className="flex flex-wrap items-center gap-2">
          <MapPin className="w-4 h-4 text-emerald-600" />
          <span className="font-semibold text-slate-700">Assigned Division:</span>
          <span className="font-mono text-emerald-800 font-bold bg-emerald-50 px-2.5 py-0.5 rounded-full border border-emerald-200">
            {divisionName} ({session.division_scope})
          </span>
          <span className="text-slate-500 hidden sm:inline">
            Authorized Localities: <strong className="text-slate-800">{divisionMetrics.localities.join(', ')}</strong>
          </span>
        </div>
        <StatusBadge tone="success">Read-Only Operational Guard</StatusBadge>
      </div>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto min-h-0">
        {/* TAB 1: FIELD OVERVIEW */}
        {activeTab === 'overview' && (
          <div className="p-5 lg:p-7 max-w-[1440px] mx-auto space-y-6">
            <PageHeader
              title={`${divisionName} Field Overview`}
              description={`Division-isolated operations summary across authorized localities: ${divisionMetrics.localities.join(' and ')}.`}
              icon={<Activity className="w-5 h-5" />}
              badges={<StatusBadge tone="indigo" mono>{session.division_scope}</StatusBadge>}
              actions={
                <>
                  <button
                    type="button"
                    onClick={() => onTabChange?.('gis')}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-200 text-xs font-semibold text-slate-700 shadow-xs"
                  >
                    <MapPin className="w-3.5 h-3.5 text-emerald-600" />
                    <span>Open Local GIS</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onTabChange?.('workorders')}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-200 text-xs font-semibold text-slate-700 shadow-xs"
                  >
                    <Wrench className="w-3.5 h-3.5 text-brand-600" />
                    <span>Inspect WFM Queue</span>
                  </button>
                </>
              }
            />

            {/* 4 Key KPI Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-4 gap-4">
              <KpiCard
                label="Substations"
                value={liveOverviewMetrics ? liveOverviewMetrics.substations : isNorth ? '1' : '2'}
                subtitle={divisionMetrics.substations}
                tone="violet"
                icon={<Cpu className="w-4 h-4" />}
              />
              <KpiCard
                label="11 kV Primary Feeders"
                value={liveOverviewMetrics ? liveOverviewMetrics.feeders : isNorth ? '6' : '8'}
                subtitle={divisionMetrics.feeders}
                tone="indigo"
                icon={<Zap className="w-4 h-4" />}
              />
              <KpiCard
                label="Distribution Transformers"
                value={liveOverviewMetrics ? liveOverviewMetrics.transformers : isNorth ? '90' : '120'}
                subtitle={
                  liveOverviewMetrics
                    ? `${liveOverviewMetrics.active_outages} Active Outages`
                    : '11 kV / 415 V Step-Down DTRs'
                }
                tone="sky"
                icon={<Layers className="w-4 h-4" />}
              />
              <KpiCard
                label="LT Distribution Poles"
                value={
                  liveOverviewMetrics
                    ? liveOverviewMetrics.poles.toLocaleString()
                    : isNorth
                    ? '4,050'
                    : '5,400'
                }
                subtitle={
                  liveOverviewMetrics
                    ? `${liveOverviewMetrics.open_work_orders} Open Work Orders`
                    : 'Road-Aligned Corridors'
                }
                tone="emerald"
                icon={<Wrench className="w-4 h-4" />}
              />
            </div>

            {session.user_role === 'field_engineer' && (
              <SectionCard
                testId="fe-assigned-coverage-card"
                title="My Assigned Coverage"
                subtitle="Authorized consumer accounts available for division topology inspection"
                icon={<Users className="w-4 h-4 text-brand-600" />}
                actions={
                  <StatusBadge tone="indigo" mono>
                    {assignedCoverage?.division_id || session.division_scope}
                  </StatusBadge>
                }
              >
                {isCoverageLoading ? (
                  <p className="text-xs text-slate-500">Loading assigned consumer coverage...</p>
                ) : coverageError ? (
                  <div className="bg-rose-50 border border-rose-200 text-rose-800 rounded-xl px-3.5 py-2.5 text-xs">
                    {coverageError}
                  </div>
                ) : assignedCoverage ? (
                  <div className="space-y-3">
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                      <div className="bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Assigned Division
                        </div>
                        <div className="font-semibold text-slate-900 mt-1">
                          {assignedCoverage.division_label}
                        </div>
                        {assignedCoverage.localities.length > 0 && (
                          <div className="text-[11px] text-slate-500 mt-0.5">
                            Localities: {assignedCoverage.localities.join(', ')}
                          </div>
                        )}
                      </div>

                      <div className="bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Accessible Consumers
                        </div>
                        <div className="font-mono text-lg font-bold text-slate-900 mt-0.5">
                          {assignedCoverage.accessible_consumers_count.toLocaleString()}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          Division-authorized accounts
                        </div>
                      </div>

                      <div className="bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Consumer ID Range{assignedCoverage.consumer_id_ranges.length > 1 ? 's' : ''}
                        </div>
                        {assignedCoverage.accessible_consumers_count === 0 ? (
                          <div className="text-slate-600 mt-1">No consumers mapped to this division.</div>
                        ) : assignedCoverage.has_sufficient_range_data && assignedCoverage.consumer_id_ranges.length > 0 ? (
                          <div className="mt-1 space-y-1">
                            {assignedCoverage.consumer_id_ranges.map((rng) => (
                              <div
                                key={`${rng.start_id}-${rng.end_id}`}
                                className="font-mono font-semibold text-slate-900 flex items-center justify-between gap-2"
                              >
                                <span>
                                  {rng.start_id === rng.end_id ? rng.start_id : `${rng.start_id} – ${rng.end_id}`}
                                </span>
                                <span className="text-[11px] font-sans font-normal text-slate-500">
                                  ({rng.count.toLocaleString()})
                                </span>
                              </div>
                            ))}
                            {assignedCoverage.additional_ranges_count > 0 && (
                              <div className="text-[11px] text-slate-500">
                                +{assignedCoverage.additional_ranges_count} additional non-contiguous range(s)
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="text-slate-700 mt-1">{assignedCoverage.coverage_description}</div>
                        )}
                      </div>
                    </div>

                    <p className="text-xs text-slate-600 leading-relaxed">
                      {assignedCoverage.scope_explanation}{' '}
                      {assignedCoverage.has_sufficient_range_data && !assignedCoverage.is_contiguous
                        ? `${assignedCoverage.coverage_description} `
                        : ''}
                      Enter any consumer ID from this division in Topology Explorer or the AI Assistant to trace its supply hierarchy.
                    </p>
                  </div>
                ) : (
                  <p className="text-xs text-slate-500">
                    Assigned division coverage for {divisionName} is currently unavailable.
                  </p>
                )}
              </SectionCard>
            )}

            {dashboardSync?.chartData && dashboardSync.chartData.labels.length > 0 && (
              <SectionCard
                testId="fe-overview-synced-chart"
                title={dashboardSync.chartData.title}
                subtitle="Synchronized division comparison"
              >
                <div className="space-y-3">
                  {(() => {
                    const maxVal = Math.max(...dashboardSync.chartData.series, 1);
                    return dashboardSync.chartData.labels.map((label, idx) => {
                      const val = Number(dashboardSync.chartData!.series[idx] ?? 0);
                      const pct = Math.max(4, Math.round((val / maxVal) * 100));
                      return (
                        <div key={`${label}-${idx}`} className="flex items-center gap-3 text-xs">
                          <span className="w-36 truncate text-slate-700 font-semibold">{label}</span>
                          <div className="flex-1 bg-slate-100 rounded-full h-3 overflow-hidden">
                            <div className="h-full bg-indigo-600 rounded-full" style={{ width: `${pct}%` }} />
                          </div>
                          <span className="w-16 text-right font-mono font-bold text-slate-900">{val.toLocaleString()}</span>
                        </div>
                      );
                    });
                  })()}
                </div>
              </SectionCard>
            )}

            {/* Quick Queries & Security Check + Local Activity Grid */}
            <div className="grid grid-cols-1 2xl:grid-cols-12 gap-5">
              <div className="2xl:col-span-7">
                <SectionCard
                  title="Division Quick Queries & Security Verification"
                  subtitle="Trigger grounded division queries or validate cross-division fail-closed RBAC"
                  icon={<Lock className="w-4 h-4 text-emerald-600" />}
                  actions={<StatusBadge tone="success">Fail-Closed RBAC Validation</StatusBadge>}
                >
                  <div className="space-y-4">
                    <div className="flex flex-wrap gap-2">
                      {isNorth ? (
                        <>
                          <button
                            onClick={() => onSendQuery('Show transformers in Madhurawada')}
                            className="bg-slate-50 hover:bg-brand-50 border border-[#d7e1e7] hover:border-brand-200 text-[#172630] hover:text-brand-700 text-xs font-semibold px-3.5 py-2 rounded-xl transition-colors"
                          >
                            Show transformers in Madhurawada
                          </button>
                          <button
                            onClick={() => onSendQuery('What is the status of feeder FDR-VSP-007?')}
                            className="bg-slate-50 hover:bg-brand-50 border border-[#d7e1e7] hover:border-brand-200 text-[#172630] hover:text-brand-700 text-xs font-semibold px-3.5 py-2 rounded-xl transition-colors"
                          >
                            Status of Feeder FDR-VSP-007
                          </button>
                          <button
                            onClick={() => onSendQuery('Show downstream poles for transformer TR-0091')}
                            className="bg-slate-50 hover:bg-brand-50 border border-[#d7e1e7] hover:border-brand-200 text-[#172630] hover:text-brand-700 text-xs font-semibold px-3.5 py-2 rounded-xl transition-colors"
                          >
                            Downstream poles for TR-0091
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            onClick={() => onSendQuery('Show transformers in Gajuwaka')}
                            className="bg-slate-50 hover:bg-indigo-50 border border-slate-200 hover:border-indigo-200 text-slate-700 hover:text-indigo-800 text-xs font-semibold px-3.5 py-2 rounded-xl transition-colors"
                          >
                            Show transformers in Gajuwaka
                          </button>
                          <button
                            onClick={() => onSendQuery('What is the status of feeder FDR-VSP-013?')}
                            className="bg-slate-50 hover:bg-indigo-50 border border-slate-200 hover:border-indigo-200 text-slate-700 hover:text-indigo-800 text-xs font-semibold px-3.5 py-2 rounded-xl transition-colors"
                          >
                            Status of Feeder FDR-VSP-013
                          </button>
                          <button
                            onClick={() => onSendQuery('Show downstream poles for transformer TR-0181')}
                            className="bg-slate-50 hover:bg-indigo-50 border border-slate-200 hover:border-indigo-200 text-slate-700 hover:text-indigo-800 text-xs font-semibold px-3.5 py-2 rounded-xl transition-colors"
                          >
                            Downstream poles for TR-0181
                          </button>
                        </>
                      )}

                      <button
                        onClick={() => onSendQuery('Show details for transformer DTS-VSP-0051')}
                        className="bg-rose-50 hover:bg-rose-100 border border-rose-200 text-rose-800 text-xs px-3.5 py-2 rounded-xl transition-colors flex items-center gap-1.5 font-semibold"
                      >
                        <AlertTriangle className="w-3.5 h-3.5 text-rose-600" />
                        <span>Test Cross-Division RBAC (Query Central DTS-VSP-0051)</span>
                      </button>
                    </div>

                    <p className="text-xs text-slate-600 leading-relaxed bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                      Clicking the cross-division test button queries transformer <code className="font-mono text-slate-900 font-semibold">DTS-VSP-0051</code> (located in Central
                      division Waltair Uplands). The policy engine evaluates your verified division claim and fails closed
                      with <code className="font-mono text-rose-700 font-semibold">ACCESS_RESTRICTED</code>, proving cross-division data isolation without leaking asset telemetry.
                    </p>
                  </div>
                </SectionCard>
              </div>

              {/* Recent Local Work Orders Glance Card */}
              <div className="2xl:col-span-5">
                <SectionCard
                  title="Local Maintenance Queue Snapshot"
                  subtitle="Latest read-only field maintenance tickets"
                  icon={<Wrench className="w-4 h-4" />}
                  actions={
                    <button
                      type="button"
                      onClick={() => onTabChange?.('workorders')}
                      className="text-xs font-semibold text-brand-600 hover:text-brand-700"
                    >
                      View All →
                    </button>
                  }
                >
                  <div className="space-y-2.5">
                    {displayedWorkOrders.slice(0, 3).map((wo) => (
                      <div
                        key={wo.id}
                        className="p-3 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between gap-2 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="font-mono font-bold text-slate-900">{wo.id} · {wo.asset}</div>
                          <div className="text-slate-500 truncate mt-0.5">{wo.locality} — {wo.type}</div>
                        </div>
                        <StatusBadge
                          tone={
                            wo.status === 'COMPLETED'
                              ? 'success'
                              : wo.status === 'ON_SITE'
                              ? 'warning'
                              : 'indigo'
                          }
                          mono
                        >
                          {wo.status}
                        </StatusBadge>
                      </div>
                    ))}
                  </div>
                </SectionCard>
              </div>
            </div>

            {/* Synced Live Division GIS Preview */}
            {(highlightedAssetIds && highlightedAssetIds.length > 0) ||
            messages.some((m) => m.role === 'assistant' && m.response?.visualization && m.response.policy_decision === 'PERMIT') ? (
              <SectionCard
                testId="fe-overview-synced-map"
                title={`Synced Division GIS Preview — ${selectedArea}`}
                subtitle="Automatically focused on query-highlighted assets"
                icon={<MapPin className="w-4 h-4 text-emerald-600" />}
                noPadding
                actions={
                  <div className="flex flex-wrap items-center gap-2">
                    {highlightedAssetIds && highlightedAssetIds.length > 0 && (
                      <StatusBadge tone="warning" mono>{highlightedAssetIds.length} asset(s) highlighted</StatusBadge>
                    )}
                    {gisStatusFilter !== 'ALL' && (
                      <StatusBadge tone="danger" mono>Filter: {gisStatusFilter} Only</StatusBadge>
                    )}
                    {onTabChange && (
                      <button
                        type="button"
                        onClick={() => onTabChange('gis')}
                        className="text-xs bg-brand-50 hover:bg-brand-100 text-brand-700 border border-brand-200 px-3 py-1.5 rounded-xl font-semibold transition-colors"
                      >
                        Open Full Local GIS View
                      </button>
                    )}
                  </div>
                }
              >
                <div className="h-[340px] w-full relative">
                  <NetworkMap
                    assetCollection={assetCollection}
                    poleCollection={poleCollection}
                    onSelectTransformer={onSelectTransformer}
                    center={mapCenter}
                    zoom={mapZoom}
                    highlightedAssetIds={highlightedAssetIds}
                    highlightStatusMap={highlightStatusMap}
                  />
                </div>
              </SectionCard>
            ) : null}
          </div>
        )}

        {/* TAB 2: LOCAL GIS */}
        {activeTab === 'gis' && (
          <div className="p-5 lg:p-7 max-w-[1440px] mx-auto space-y-4 h-full flex flex-col">
            <SectionCard
              title={`Local GIS Asset Map — ${divisionName}`}
              subtitle={`Authorized localities: ${divisionMetrics.localities.join(', ')}`}
              icon={<MapPin className="w-4 h-4 text-emerald-600" />}
              noPadding
              className="flex-1 flex flex-col min-h-[600px]"
              actions={
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="text-slate-500 font-medium">Locality:</span>
                  <select
                    id="area-select"
                    value={selectedArea}
                    onChange={(e) => onSelectArea(e.target.value)}
                    className="bg-white border border-[#d7e1e7] text-[#172630] text-xs rounded-xl px-2.5 py-1.5 font-mono focus:outline-none focus:border-brand-600 shadow-xs"
                  >
                    {divisionMetrics.localities.map((loc) => (
                      <option key={loc} value={loc}>
                        {loc}
                      </option>
                    ))}
                  </select>
                  {onChangeGisStatusFilter && (
                    <select
                      id="gis-outage-status-filter"
                      aria-label="GIS outage status filter"
                      value={gisStatusFilter}
                      onChange={(e) => onChangeGisStatusFilter(e.target.value as 'ALL' | 'ACTIVE' | 'RESTORED')}
                      className="bg-white border border-[#d7e1e7] text-[#172630] text-xs rounded-xl px-2.5 py-1.5 font-mono focus:outline-none focus:border-brand-600 shadow-xs"
                    >
                      <option value="ALL">All Assets</option>
                      <option value="ACTIVE">Active Outages Only</option>
                      <option value="RESTORED">Restored Only</option>
                    </select>
                  )}
                  <button
                    onClick={onRefreshMap}
                    disabled={isMapLoading}
                    className="bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-xs px-3 py-1.5 rounded-xl transition-colors disabled:opacity-50 inline-flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isMapLoading ? 'animate-spin text-brand-600' : ''}`} />
                    <span>{isMapLoading ? 'Loading...' : 'Refresh'}</span>
                  </button>
                  <button
                    onClick={onResetView}
                    className="bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-xs px-3 py-1.5 rounded-xl transition-colors"
                  >
                    Reset View
                  </button>
                </div>
              }
            >
              {gisStatusFilter !== 'ALL' && (() => {
                const shownPts = (assetCollection?.features || []).filter((f) => f.geometry?.type === 'Point').length;
                const totalPts = rawMapAssetsCount ?? shownPts;
                const excludedPts = Math.max(0, totalPts - shownPts);
                return (
                  <div
                    data-testid="gis-active-filter-badge"
                    className="bg-amber-50 border-b border-amber-200 text-amber-900 px-4 py-2 text-xs flex items-center justify-between gap-2"
                  >
                    <span>
                      GIS Outage Filter Applied: <strong className="font-mono">{gisStatusFilter}</strong> Only — {shownPts} matching asset(s) shown
                      {gisStatusFilter === 'RESTORED'
                        ? shownPts === 0
                          ? ` — no restored outages recorded in ${selectedArea} (${excludedPts} non-matching excluded)`
                          : ` (${excludedPts} non-matching excluded)`
                        : shownPts === 0
                        ? ` — no ${gisStatusFilter.toLowerCase()} outages recorded in ${selectedArea} (${excludedPts} restored/healthy excluded)`
                        : ` (${excludedPts} restored/healthy excluded)`}
                      {' '}· <span className="text-[11px] text-amber-800">Distinct assets with &ge;1 {gisStatusFilter.toLowerCase()} outage (non-additive across multi-incident assets).</span>
                    </span>
                    {onChangeGisStatusFilter && (
                      <button
                        type="button"
                        onClick={() => onChangeGisStatusFilter('ALL')}
                        className="text-amber-800 hover:text-amber-950 text-xs font-semibold underline"
                      >
                        Show All Assets
                      </button>
                    )}
                  </div>
                );
              })()}
              {mapError && (
                <div className="bg-rose-50 border-b border-rose-200 text-rose-800 px-4 py-2.5 text-xs">
                  {mapError}
                </div>
              )}
              <div className="h-[540px] xl:h-[600px] w-full relative">
                <NetworkMap
                  assetCollection={assetCollection}
                  poleCollection={poleCollection}
                  onSelectTransformer={onSelectTransformer}
                  onAskAiAsset={(prompt) => {
                    onOpenAssistant?.();
                    onSendQuery(prompt);
                  }}
                  center={mapCenter}
                  zoom={mapZoom}
                  highlightedAssetIds={highlightedAssetIds}
                  highlightStatusMap={highlightStatusMap}
                  gisStatusFilter={gisStatusFilter}
                />
              </div>
            </SectionCard>
          </div>
        )}

        {/* TAB 3: ASSET TOPOLOGY */}
        {activeTab === 'topology' && (
          <div className="p-5 lg:p-7 max-w-[1440px] mx-auto space-y-5">
            <div className="bg-white border border-slate-200 p-4 rounded-2xl text-xs text-slate-600 shadow-xs">
              <strong className="text-slate-900">Division Asset Topology Inspection:</strong> Search transformers, poles,
              and meters within your authorized division scope. Central division assets will be rejected by the policy
              engine.
            </div>
            <TopologyExplorer
              key={session.division_scope}
              initialCustomerId={isNorth ? 'CONS-VSP-0003601' : 'CONS-VSP-0007201'}
              authorizedDefaultSubstation={isNorth ? 'SUB-VSP-002' : 'SUB-VSP-003'}
              syncDirective={topologySync}
              onSyncOutcome={onTopologySyncOutcome}
              activeWorkspaceTab="topology"
              onSnapshotChange={onSnapshotChange}
              onQueryOutage={(prompt) => {
                onOpenAssistant?.();
                const q = /^CONS-/i.test(prompt.trim())
                  ? `What is the current outage status for consumer ${prompt.trim()}?`
                  : prompt;
                onSendQuery(q);
              }}
              onSelectOnMap={(_assetType, _assetId) => {
                onTabChange?.('gis');
              }}
            />
          </div>
        )}

        {/* TAB 4: WORK ORDERS (READ-ONLY) */}
        {activeTab === 'workorders' && (
          <div className="p-5 lg:p-7 max-w-[1440px] mx-auto space-y-5">
            <PageHeader
              title={`Active Maintenance Work Orders (${divisionName})`}
              description={`Read-only view of field maintenance tickets (${
                woSummaryCounts ? `${woSummaryCounts.total} total · ${woSummaryCounts.open} open` : 'WFM schema'
              }). Phase 1 restricts write actions and crew dispatching.`}
              icon={<Wrench className="w-5 h-5" />}
              badges={<StatusBadge tone="warning" mono>Phase 1: Read-Only</StatusBadge>}
            />

            {woSummaryCounts && (
              <div className="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-4 gap-4">
                <KpiCard label="Matching Work Orders" value={woSummaryCounts.total} tone="indigo" icon={<Wrench className="w-4 h-4" />} />
                <KpiCard label="Open / Active Crew" value={woSummaryCounts.open} tone="amber" icon={<Activity className="w-4 h-4" />} />
                <KpiCard label="Completed Tickets" value={woSummaryCounts.completed} tone="emerald" icon={<CheckCircle2 className="w-4 h-4" />} />
                <KpiCard label="OMS / WFM Conflicts" value={woSummaryCounts.conflict} tone="rose" icon={<AlertTriangle className="w-4 h-4" />} />
              </div>
            )}

            {/* Filter Toolbar */}
            <div className="bg-white border border-slate-200 p-4 rounded-2xl flex flex-wrap items-center gap-3 text-xs shadow-xs">
              <input
                type="text"
                aria-label="Search work orders by ID or outage"
                value={workOrderSearchFilter}
                onChange={(e) => setWorkOrderSearchFilter(e.target.value)}
                placeholder="Search WO / OUT / DTS ID..."
                className="bg-slate-50 border border-[#d7e1e7] rounded-xl px-3 py-2 text-xs text-[#172630] font-mono w-48 focus:outline-none focus:bg-white focus:border-brand-600"
              />
              <select
                aria-label="Filter work orders by status"
                value={workOrderStatusFilter}
                onChange={(e) => setWorkOrderStatusFilter(e.target.value)}
                className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs text-slate-800 font-mono"
              >
                <option value="ALL">All Statuses</option>
                <option value="OPEN">OPEN</option>
                <option value="ON_SITE">ON_SITE</option>
                <option value="ASSIGNED">ASSIGNED</option>
                <option value="COMPLETED">COMPLETED</option>
              </select>
              <select
                aria-label="Filter work orders by priority"
                value={workOrderPriorityFilter}
                onChange={(e) => setWorkOrderPriorityFilter(e.target.value)}
                className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs text-slate-800 font-mono"
              >
                <option value="ALL">All Priorities</option>
                <option value="CRITICAL">CRITICAL</option>
                <option value="HIGH">HIGH</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="LOW">LOW</option>
              </select>
              <select
                aria-label="Filter work orders by locality"
                value={workOrderLocalityFilter}
                onChange={(e) => setWorkOrderLocalityFilter(e.target.value)}
                className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs text-slate-800 font-mono"
              >
                <option value="ALL">All Localities</option>
                {divisionMetrics.localities.map((loc) => (
                  <option key={loc} value={loc}>{loc}</option>
                ))}
              </select>
              {(workOrderStatusFilter !== 'ALL' || workOrderPriorityFilter !== 'ALL' || workOrderLocalityFilter !== 'ALL' || workOrderSearchFilter) && (
                <button
                  type="button"
                  onClick={() => {
                    setWorkOrderStatusFilter('ALL');
                    setWorkOrderPriorityFilter('ALL');
                    setWorkOrderLocalityFilter('ALL');
                    setWorkOrderSearchFilter('');
                    onSelectWorkOrder?.(null);
                  }}
                  className="px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold"
                >
                  Clear Filters
                </button>
              )}
            </div>

            {woError && (
              <div className="bg-amber-50 border border-amber-200 text-amber-900 px-4 py-3 rounded-2xl text-xs">
                Notice: {woError}
              </div>
            )}

            <SectionCard noPadding>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200 font-mono uppercase text-[11px]">
                    <tr>
                      <th className="px-4 py-3.5">Work Order ID</th>
                      <th className="px-4 py-3.5">Outage Incident</th>
                      <th className="px-4 py-3.5">Target Asset</th>
                      <th className="px-4 py-3.5">Locality</th>
                      <th className="px-4 py-3.5">Maintenance Task</th>
                      <th className="px-4 py-3.5">Crew Assigned</th>
                      <th className="px-4 py-3.5">Status</th>
                      <th className="px-4 py-3.5">Priority</th>
                      <th className="px-4 py-3.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-mono">
                    {displayedWorkOrders.map((wo) => (
                      <tr
                        key={wo.id}
                        onClick={() => {
                          onSelectWorkOrder?.(wo.id);
                          setDrawerWorkOrderId(wo.id);
                        }}
                        className={`hover:bg-indigo-50/40 transition-colors cursor-pointer ${
                          selectedWorkOrderId === wo.id ? 'bg-indigo-50/70' : ''
                        }`}
                      >
                        <td className="px-4 py-3.5 font-bold text-slate-900">{wo.id}</td>
                        <td className="px-4 py-3.5 text-indigo-700 font-semibold">{wo.outage_id}</td>
                        <td className="px-4 py-3.5 text-slate-700">{wo.asset}</td>
                        <td className="px-4 py-3.5 text-slate-700 font-sans font-medium">{wo.locality}</td>
                        <td className="px-4 py-3.5 text-slate-600 font-sans">{wo.type}</td>
                        <td className="px-4 py-3.5 text-slate-500">{wo.crew}</td>
                        <td className="px-4 py-3.5">
                          <span
                            className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold border ${
                              wo.status === 'ON_SITE'
                                ? 'bg-amber-50 text-amber-800 border-amber-200'
                                : wo.status === 'REPAIRING'
                                ? 'bg-sky-50 text-sky-700 border-sky-200'
                                : wo.status === 'COMPLETED'
                                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                : 'bg-slate-100 text-slate-700 border-slate-200'
                            }`}
                          >
                            {wo.status}
                          </span>
                        </td>
                        <td className="px-4 py-3.5">
                          <span
                            className={`text-[11px] font-bold ${
                              wo.priority === 'HIGH' || wo.priority === 'CRITICAL'
                                ? 'text-rose-700'
                                : wo.priority === 'MEDIUM'
                                ? 'text-amber-700'
                                : 'text-slate-500'
                            }`}
                          >
                            {wo.priority}
                          </span>
                        </td>
                        <td className="px-4 py-3.5 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onSelectWorkOrder?.(wo.id);
                                setDrawerWorkOrderId(wo.id);
                              }}
                              className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-sans font-semibold inline-flex items-center gap-1"
                            >
                              <Eye className="w-3 h-3" /> Details
                            </button>
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onSelectWorkOrder?.(wo.id);
                                onOpenAssistant?.();
                                const prompt =
                                  wo.outage_id && wo.outage_id !== 'UNLINKED'
                                    ? `Inspect work order ${wo.id} and linked outage ${wo.outage_id}`
                                    : `Inspect work order ${wo.id}`;
                                onSendQuery(prompt);
                              }}
                              className="px-2.5 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-600 text-indigo-700 hover:text-white border border-indigo-200 text-[11px] font-sans font-semibold transition-colors"
                            >
                              Inspect in AI
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </SectionCard>
          </div>
        )}
      </main>

      {/* Work Order Detail Inspector Drawer */}
      <DetailDrawer
        isOpen={Boolean(activeDrawerWo)}
        onClose={() => setDrawerWorkOrderId(null)}
        title={activeDrawerWo ? `Work Order ${activeDrawerWo.id}` : 'Work Order Details'}
        subtitle={activeDrawerWo ? `${activeDrawerWo.locality} · ${activeDrawerWo.crew}` : undefined}
        icon={<Wrench className="w-4 h-4" />}
        footer={
          activeDrawerWo && (
            <>
              <button
                type="button"
                onClick={() => {
                  const wo = activeDrawerWo;
                  setDrawerWorkOrderId(null);
                  onOpenAssistant?.();
                  onSendQuery(
                    wo.outage_id && wo.outage_id !== 'UNLINKED'
                      ? `Inspect work order ${wo.id} and linked outage ${wo.outage_id}`
                      : `Inspect work order ${wo.id}`
                  );
                }}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold flex items-center gap-1.5"
              >
                <Sparkles className="w-3.5 h-3.5" /> Inspect in AI Assistant
              </button>
              <button
                type="button"
                onClick={() => setDrawerWorkOrderId(null)}
                className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold"
              >
                Close
              </button>
            </>
          )
        }
      >
        {activeDrawerWo && (
          <div className="space-y-4 text-xs">
            <div className="bg-white border border-slate-200 rounded-2xl p-4 grid grid-cols-2 gap-3 font-mono">
              <div>
                <span className="text-[10px] text-slate-400 uppercase block">Work Order ID</span>
                <strong className="text-slate-900">{activeDrawerWo.id}</strong>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 uppercase block">Linked Outage</span>
                <strong className="text-indigo-700">{activeDrawerWo.outage_id}</strong>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 uppercase block">Target Asset</span>
                <strong className="text-slate-900">{activeDrawerWo.asset}</strong>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 uppercase block">Locality</span>
                <strong className="text-slate-900 font-sans">{activeDrawerWo.locality}</strong>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 uppercase block">Status</span>
                <strong className="text-amber-800">{activeDrawerWo.status}</strong>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 uppercase block">Priority</span>
                <strong className="text-rose-700">{activeDrawerWo.priority}</strong>
              </div>
            </div>
            <div className="bg-white border border-slate-200 rounded-2xl p-4 space-y-1">
              <span className="text-[10px] font-bold uppercase text-slate-400 block">Task Description</span>
              <p className="text-sm text-slate-800">{activeDrawerWo.type}</p>
            </div>
            <div className="bg-amber-50 border border-amber-200 rounded-2xl p-3.5 text-amber-900">
              <strong>Phase 1 Read-Only Guard:</strong> Crew dispatch, reassignment, and completion writes are intentionally disabled.
            </div>
          </div>
        )}
      </DetailDrawer>

      <EvidenceDrawer
        isOpen={isEvidenceOpen}
        onClose={onCloseEvidence}
        queryResponse={selectedResponse}
        userRole={session.user_role}
      />
    </div>
  );
};
