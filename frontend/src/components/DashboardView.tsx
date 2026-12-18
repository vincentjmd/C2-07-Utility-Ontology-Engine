import React, { useEffect, useState, useCallback } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle,
  Compass,
  Layers,
  RefreshCw,
  ShieldAlert,
  Users,
  Zap,
  BarChart3,
  Flame,
  FileWarning,
  Cpu,
  Home,
} from 'lucide-react';
import { api } from '../services/api';
import { DashboardMetricsResponse, ProvenanceSourcesResponse } from '../types/dashboard';
import { AuthSession, DEMO_PROFILES } from '../types/auth';
import { WorkspaceSnapshot } from '../types/gateway';
import { SourceHealthPanel } from './SourceHealthPanel';
import { KpiCard, SectionCard, DonutChart, HorizontalBarChart, StatusBadge } from './ui';

interface DashboardViewProps {
  session: AuthSession | null;
  refreshVersion?: number;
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
    selectedSchema?: string | null;
    clear?: boolean;
  } | null;
  onSyncOutcome?: (outcome: { version: number; ok: boolean; division?: string; statusFilter?: string; reason?: string }) => void;
  onAskAi?: (prompt: string) => void;
  onSnapshotChange?: (snap: WorkspaceSnapshot) => void;
}

export const DashboardView: React.FC<DashboardViewProps> = ({
  session,
  refreshVersion = 0,
  dashboardSync,
  onSyncOutcome,
  onAskAi,
  onSnapshotChange,
}) => {
  const defaultDivision = session?.division_scope && session.division_scope !== 'ALL' ? session.division_scope : 'ALL';
  const [selectedDivision, setSelectedDivision] = useState<string>(defaultDivision);
  const [outageStatusFilter, setOutageStatusFilter] = useState<'ALL' | 'ACTIVE' | 'RESTORED'>('ALL');
  const [syncedChart, setSyncedChart] = useState<{
    type: 'bar' | 'pie';
    title: string;
    labels: string[];
    series: number[];
  } | null>(null);
  const [selectedSchema, setSelectedSchema] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<DashboardMetricsResponse | null>(null);
  const [sources, setSources] = useState<ProvenanceSourcesResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pendingSyncRef = React.useRef<{
    version: number;
    expectedDivision?: string;
    expectedStatusFilter?: 'ALL' | 'ACTIVE' | 'RESTORED';
    minSeq?: number;
  } | null>(null);
  const fetchSeqRef = React.useRef<number>(0);
  const committedFetchSeqRef = React.useRef<number>(0);

  const currentProfile = DEMO_PROFILES.find((p) => p.key === session?.profileKey) || DEMO_PROFILES[0];

  useEffect(() => {
    setSelectedDivision(session?.division_scope && session.division_scope !== 'ALL' ? session.division_scope : 'ALL');
    setOutageStatusFilter('ALL');
    setSyncedChart(null);
    setSelectedSchema(null);
  }, [session?.token, session?.division_scope]);

  useEffect(() => {
    if (!dashboardSync || !dashboardSync.version) return;
    if (dashboardSync.clear) {
      pendingSyncRef.current = { version: dashboardSync.version, expectedDivision: defaultDivision, expectedStatusFilter: 'ALL' };
      setSelectedDivision(defaultDivision);
      setOutageStatusFilter('ALL');
      setSyncedChart(null);
      setSelectedSchema(null);
      return;
    }
    let nextDiv: string | undefined;
    if (dashboardSync.division) {
      const dUp = dashboardSync.division.trim().toUpperCase();
      nextDiv =
        dUp === 'NORTH' || dUp === 'DIV-NORTH'
          ? 'VISAKHAPATNAM-NORTH'
          : dUp === 'SOUTH' || dUp === 'DIV-SOUTH'
          ? 'VISAKHAPATNAM-SOUTH'
          : dUp === 'CENTRAL' || dUp === 'DIV-CENTRAL'
          ? 'VISAKHAPATNAM-CENTRAL'
          : dUp;
      setSelectedDivision(nextDiv);
    }
    const rawSt = dashboardSync.statusFilter ? dashboardSync.statusFilter.trim().toUpperCase() : 'ALL';
    const nextStatus: 'ALL' | 'ACTIVE' | 'RESTORED' =
      rawSt === 'ACTIVE' ? 'ACTIVE' : rawSt === 'RESTORED' ? 'RESTORED' : 'ALL';
    setOutageStatusFilter(nextStatus);
    pendingSyncRef.current = {
      version: dashboardSync.version,
      expectedDivision: nextDiv,
      expectedStatusFilter: nextStatus,
      minSeq: fetchSeqRef.current + 1,
    };
    if (dashboardSync.chartData !== undefined) {
      setSyncedChart(dashboardSync.chartData);
    }
    if (dashboardSync.selectedSchema !== undefined) {
      setSelectedSchema(dashboardSync.selectedSchema);
    }
  }, [dashboardSync?.version]);

  const fetchDashboardData = useCallback(async () => {
    const pending = pendingSyncRef.current;
    if (pending) {
      const divReady = !pending.expectedDivision || selectedDivision === pending.expectedDivision;
      const stReady = !pending.expectedStatusFilter || outageStatusFilter === pending.expectedStatusFilter;
      if (!divReady || !stReady) {
        // Wait for committed React state update before fetching & settling sync outcome
        return;
      }
    }
    const seq = ++fetchSeqRef.current;
    setIsLoading(true);
    setError(null);
    try {
      const divArg = selectedDivision !== 'ALL' ? selectedDivision : undefined;
      const [metricsData, sourcesData] = await Promise.all([
        outageStatusFilter !== 'ALL'
          ? api.getDashboardMetrics(divArg, outageStatusFilter)
          : api.getDashboardMetrics(divArg),
        api.getProvenanceSources(),
      ]);
      if (seq !== fetchSeqRef.current) {
        // Discard stale response so an earlier unfiltered fetch can never overwrite filtered metrics
        return;
      }
      committedFetchSeqRef.current = seq;
      setMetrics(metricsData ?? null);
      setSources(sourcesData ?? null);
    } catch (err: any) {
      if (seq !== fetchSeqRef.current) return;
      console.error('Failed to load dashboard data:', err);
      const errMsg = err.message || 'Error communicating with backend dashboard endpoints.';
      setError(errMsg);
      if (pendingSyncRef.current !== null && pendingSyncRef.current.version === pending?.version) {
        const ver = pendingSyncRef.current.version;
        pendingSyncRef.current = null;
        onSyncOutcome?.({
          version: ver,
          ok: false,
          division: selectedDivision,
          statusFilter: outageStatusFilter,
          reason: errMsg,
        });
      }
    } finally {
      if (seq === fetchSeqRef.current) {
        setIsLoading(false);
      }
    }
  }, [selectedDivision, outageStatusFilter, onSyncOutcome]);

  useEffect(() => {
    fetchDashboardData();
  }, [fetchDashboardData, session?.token, refreshVersion, dashboardSync?.version]);

  // Settle pending dashboardSync ONLY after filtered metrics & statusFilter have committed to React state/DOM
  useEffect(() => {
    const pending = pendingSyncRef.current;
    if (!pending || isLoading || !metrics) return;
    if (pending.minSeq && committedFetchSeqRef.current < pending.minSeq) return;
    const divReady =
      !pending.expectedDivision ||
      (selectedDivision === pending.expectedDivision &&
        (pending.expectedDivision === 'ALL' || metrics.division_scope === pending.expectedDivision));
    const stReady = !pending.expectedStatusFilter || outageStatusFilter === pending.expectedStatusFilter;
    if (!divReady || !stReady) return;
    const ver = pending.version;
    pendingSyncRef.current = null;
    onSyncOutcome?.({
      version: ver,
      ok: true,
      division: metrics.division_scope || selectedDivision,
      statusFilter: outageStatusFilter,
    });
  }, [metrics, isLoading, selectedDivision, outageStatusFilter, onSyncOutcome]);

  useEffect(() => {
    const filteredOpStatus = metrics
      ? outageStatusFilter === 'ACTIVE'
        ? {
            active_outages: metrics.operational_status.active_outages,
            status_filter: 'ACTIVE',
            excluded_statuses: ['RESTORED'],
          }
        : outageStatusFilter === 'RESTORED'
        ? {
            restored_outages: metrics.operational_status.restored_outages,
            status_filter: 'RESTORED',
            excluded_statuses: ['ACTIVE'],
          }
        : metrics.operational_status
      : null;
    onSnapshotChange?.({
      active_tab: 'dashboard',
      role: session?.user_role,
      division_scope: session?.division_scope,
      selected_division: selectedDivision,
      outage_status_filter: outageStatusFilter,
      filters: {
        division: selectedDivision,
        status_filter: outageStatusFilter,
      },
      loading: isLoading,
      error,
      metrics: metrics
        ? {
            grid_inventory: metrics.grid_inventory,
            operational_status: filteredOpStatus,
            reliability_indices: metrics.reliability_indices,
            consumer_categories: metrics.consumer_categories,
          }
        : null,
      synced_chart: syncedChart,
      selected_schema: selectedSchema,
      schemas: sources?.schemas?.map((s) => ({
        schema_name: s.schema_name,
        tables_count: s.table_count,
        total_records: s.total_records,
      })),
    });
  }, [session?.user_role, session?.division_scope, selectedDivision, outageStatusFilter, isLoading, error, metrics, syncedChart, selectedSchema, sources, onSnapshotChange]);

  return (
    <div className="flex flex-col h-full overflow-y-auto p-5 lg:p-7 gap-6 text-[#172630] bg-[#f1f5f7]">
      {/* Role-Specific Workspace Header Card */}
      <div className="bg-white border border-[#d7e1e7] rounded-2xl p-5 shadow-sm flex flex-col 2xl:flex-row 2xl:items-center justify-between gap-4">
        <div className="flex items-start sm:items-center gap-3.5 min-w-0">
          <div className="w-11 h-11 rounded-2xl bg-brand-50 border border-brand-200 text-brand-600 flex items-center justify-center shrink-0">
            <Compass className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-bold text-lg text-[#172630]">
                {currentProfile.label} Workspace
              </h2>
              <span className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${currentProfile.badgeColor}`}>
                Role: {session?.user_role || 'control_room'}
              </span>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-[#f1f5f7] border border-[#d7e1e7] text-[#172630] font-medium">
                Scope: {metrics?.division_scope || session?.division_scope || 'ALL'}
              </span>
            </div>
            <p className="text-xs text-[#60717d] mt-1">
              {currentProfile.description}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {session?.division_scope === 'ALL' && (
            <select
              id="dashboard-division-filter"
              aria-label="Dashboard division scope filter"
              value={selectedDivision}
              onChange={(e) => setSelectedDivision(e.target.value)}
              className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs font-medium text-slate-800 focus:outline-none focus:border-indigo-500 shadow-xs"
            >
              <option value="ALL">All Divisions</option>
              <option value="VISAKHAPATNAM-NORTH">North Division</option>
              <option value="VISAKHAPATNAM-SOUTH">South Division</option>
              <option value="VISAKHAPATNAM-CENTRAL">Central Division</option>
            </select>
          )}
          <select
            id="dashboard-outage-status-filter"
            aria-label="Dashboard outage status filter"
            value={outageStatusFilter}
            onChange={(e) => setOutageStatusFilter(e.target.value as 'ALL' | 'ACTIVE' | 'RESTORED')}
            className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs font-medium text-slate-800 focus:outline-none focus:border-indigo-500 shadow-xs"
          >
            <option value="ALL">All Statuses</option>
            <option value="ACTIVE">Active Outages Only</option>
            <option value="RESTORED">Restored Only</option>
          </select>
          <span className="text-[11px] text-slate-500 font-mono hidden sm:inline px-1">
            Retrieved: {metrics?.provenance?.retrieved_at ? new Date(metrics.provenance.retrieved_at).toLocaleTimeString() : 'N/A'}
          </span>
          <button
            onClick={fetchDashboardData}
            disabled={isLoading}
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-200 text-xs font-semibold text-slate-700 transition-colors shadow-xs"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin text-indigo-600' : ''}`} />
            <span>Refresh</span>
          </button>
          {onAskAi && (
            <button
              type="button"
              onClick={() =>
                onAskAi(
                  selectedDivision && selectedDivision !== 'ALL'
                    ? `Explain the current Grid Dashboard metrics and active outages for ${selectedDivision}`
                    : 'Explain the current Grid Dashboard KPIs and active outages'
                )
              }
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold transition-colors shadow-xs"
            >
              <span>Ask AI</span>
            </button>
          )}
        </div>
      </div>

      {/* Synced Comparison Bar Chart (when AI assistant updates comparison focus) */}
      {syncedChart && syncedChart.labels.length > 0 && (
        <SectionCard
          testId="dashboard-synced-chart"
          title={syncedChart.title}
          subtitle="Synchronized via AI Assistant query focus"
          icon={<BarChart3 className="w-4 h-4" />}
          actions={
            <button
              type="button"
              onClick={() => setSyncedChart(null)}
              className="text-xs text-slate-600 hover:text-slate-900 px-2.5 py-1 bg-slate-100 hover:bg-slate-200 rounded-lg font-medium"
            >
              Clear Chart Focus
            </button>
          }
        >
          <HorizontalBarChart
            items={syncedChart.labels.map((label, idx) => ({
              label,
              value: Number(syncedChart.series[idx] ?? 0),
              colorClass: 'bg-brand-600',
            }))}
          />
        </SectionCard>
      )}

      {error && (
        <div className="p-4 bg-rose-50 border border-rose-200 rounded-2xl text-rose-800 text-xs flex items-center gap-2.5 shadow-xs">
          <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      )}

      {/* Active Outage Filter Pill */}
      {outageStatusFilter !== 'ALL' && (
        <div
          data-testid="dashboard-active-filter-badge"
          className="bg-amber-50 border border-amber-200 rounded-2xl px-4 py-3 text-xs text-amber-900 flex flex-wrap items-center justify-between gap-2"
        >
          <span>
            Outage Filter Applied: <strong className="font-mono">{outageStatusFilter}</strong> Only
            {outageStatusFilter === 'ACTIVE'
              ? ' — Restored outages, work orders & unrelated inquiry cards excluded from disturbance snapshot.'
              : ' — Active outages excluded from disturbance snapshot.'}
          </span>
          <button
            type="button"
            onClick={() => setOutageStatusFilter('ALL')}
            className="text-xs px-3 py-1 rounded-xl bg-white border border-amber-300 text-amber-900 hover:bg-amber-100 font-semibold"
          >
            Reset Status Filter
          </button>
        </div>
      )}

      {/* Primary Operational Disturbance KPIs */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-bold uppercase tracking-wider text-[#60717d] flex items-center gap-1.5">
            <Activity className="w-3.5 h-3.5 text-brand-600" />
            <span>Operational Disturbance Snapshot</span>
          </h3>
          <StatusBadge tone="warning">Phase 1: Strictly Read-Only</StatusBadge>
        </div>

        <div className={`grid gap-4 ${outageStatusFilter === 'ALL' ? 'grid-cols-1 sm:grid-cols-2 2xl:grid-cols-4' : 'grid-cols-1 sm:grid-cols-2'}`}>
          {outageStatusFilter !== 'RESTORED' && (
            <KpiCard
              testId="dashboard-active-outages-card"
              label="Active Outages"
              value={metrics ? metrics.operational_status.active_outages : '—'}
              subtitle="Under restoration monitoring"
              tone="rose"
              icon={<Zap className="w-4 h-4" />}
            />
          )}

          {outageStatusFilter !== 'ACTIVE' && (
            <KpiCard
              testId="dashboard-restored-outages-card"
              label="Restored (24h)"
              value={metrics ? metrics.operational_status.restored_outages : '—'}
              subtitle="Closed successfully in OMS"
              tone="emerald"
              icon={<CheckCircle className="w-4 h-4" />}
            />
          )}

          {outageStatusFilter === 'ALL' && (
            <KpiCard
              label="Field Work Orders"
              value={metrics ? metrics.operational_status.total_work_orders : '—'}
              subtitle={metrics ? `${metrics.operational_status.open_work_orders} Active On-Site` : '—'}
              tone="indigo"
              icon={<Users className="w-4 h-4" />}
            />
          )}

          {outageStatusFilter === 'ALL' && (
            <KpiCard
              label="Consumer Inquiries"
              value={metrics ? metrics.operational_status.total_complaints : '—'}
              subtitle={metrics ? `${metrics.operational_status.active_complaints} In Progress` : '—'}
              tone="amber"
              icon={<Flame className="w-4 h-4" />}
            />
          )}
        </div>
      </section>

      {/* Conflict Alert Banner */}
      {outageStatusFilter === 'ALL' && metrics && metrics.operational_status.conflicts_detected > 0 && (
        <div className="bg-amber-50 border border-amber-200 rounded-2xl p-4 text-xs text-amber-900 flex items-start gap-3 shadow-xs">
          <FileWarning className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <span className="font-bold text-amber-950">Cross-System Discrepancy Detected: </span>
            <span>
              {metrics.operational_status.conflicts_detected} event ticket(s) exhibit contradictory statuses between OMS and WFM records (e.g. OMS indicates RESTORED while field crew work order indicates ON_SITE / REPAIRING).
            </span>
          </div>
        </div>
      )}

      {/* Middle Analytics Row: Outage Breakdown + APERC Tariff + IEEE 1366 Reliability */}
      <section className="grid grid-cols-1 2xl:grid-cols-12 gap-5">
        {/* Left 7 Cols: Active vs Restored Donut + APERC Tariffs */}
        <div className="2xl:col-span-7 flex flex-col gap-5">
          {outageStatusFilter === 'ALL' && metrics && (
            <SectionCard
              title="Outage Lifecycle Breakdown"
              subtitle={`Division scope: ${metrics.division_scope || 'ALL'}`}
              icon={<Activity className="w-4 h-4" />}
            >
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-6 items-center">
                <DonutChart
                  centerLabel="TOTAL OUTAGES"
                  centerValue={metrics.operational_status.total_outages}
                  segments={[
                    { label: 'Active', value: metrics.operational_status.active_outages, color: '#e11d48' },
                    { label: 'Restored', value: metrics.operational_status.restored_outages, color: '#059669' },
                  ]}
                />
                <div className="space-y-3">
                  <HorizontalBarChart
                    items={[
                      {
                        label: 'Active Outages',
                        value: metrics.operational_status.active_outages,
                        meta: `${metrics.operational_status.active_outages.toLocaleString()} active`,
                        colorClass: 'bg-rose-600',
                      },
                      {
                        label: 'Restored Outages',
                        value: metrics.operational_status.restored_outages,
                        meta: `${metrics.operational_status.restored_outages.toLocaleString()} restored`,
                        colorClass: 'bg-emerald-600',
                      },
                      {
                        label: 'Open Work Orders',
                        value: metrics.operational_status.open_work_orders,
                        meta: `${metrics.operational_status.open_work_orders.toLocaleString()} open`,
                        colorClass: 'bg-brand-600',
                      },
                      {
                        label: 'Active Complaints',
                        value: metrics.operational_status.active_complaints,
                        meta: `${metrics.operational_status.active_complaints.toLocaleString()} open`,
                        colorClass: 'bg-amber-500',
                      },
                    ]}
                  />
                </div>
              </div>
            </SectionCard>
          )}

          <SectionCard
            title="APERC Tariff Classification Breakdown"
            subtitle="Connected consumer base segmented by sanctioned load tariff class"
            icon={<BarChart3 className="w-4 h-4" />}
          >
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5">
                <span className="text-[11px] font-semibold text-slate-500 block">Domestic (Cat I)</span>
                <p className="text-lg font-bold font-mono text-slate-900 mt-1 tabular-nums">
                  {metrics ? metrics.consumer_categories.domestic.toLocaleString() : '—'}
                </p>
                <span className="text-[10px] text-slate-400">1.0–5.0 kW</span>
              </div>
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5">
                <span className="text-[11px] font-semibold text-slate-500 block">Commercial (Cat II)</span>
                <p className="text-lg font-bold font-mono text-slate-900 mt-1 tabular-nums">
                  {metrics ? metrics.consumer_categories.commercial.toLocaleString() : '—'}
                </p>
                <span className="text-[10px] text-slate-400">3.0–25.0 kW</span>
              </div>
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5">
                <span className="text-[11px] font-semibold text-slate-500 block">Industrial (Cat III)</span>
                <p className="text-lg font-bold font-mono text-slate-900 mt-1 tabular-nums">
                  {metrics ? metrics.consumer_categories.industrial.toLocaleString() : '—'}
                </p>
                <span className="text-[10px] text-slate-400">20.0–100.0 kW</span>
              </div>
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5">
                <span className="text-[11px] font-semibold text-slate-500 block">Agricultural / Gen</span>
                <p className="text-lg font-bold font-mono text-slate-900 mt-1 tabular-nums">
                  {metrics ? metrics.consumer_categories.agricultural.toLocaleString() : '—'}
                </p>
                <span className="text-[10px] text-slate-400">Water / Public</span>
              </div>
            </div>
          </SectionCard>
        </div>

        {/* Right 5 Cols: IEEE 1366 Reliability Indices */}
        <div className="2xl:col-span-5">
          <SectionCard
            title="IEEE 1366 Reliability Indices"
            subtitle="Distribution system reliability performance benchmarks"
            icon={<Zap className="w-4 h-4" />}
            actions={<StatusBadge tone="info">Synthetic Demo</StatusBadge>}
            className="h-full"
          >
            <div className="space-y-4">
              <div className="grid grid-cols-3 gap-3">
                <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5 text-center">
                  <span className="text-xs text-slate-500 font-bold">SAIFI</span>
                  <p className="text-xl font-bold font-mono text-slate-900 mt-1 tabular-nums">
                    {metrics ? metrics.reliability_indices.saifi.toFixed(3) : '—'}
                  </p>
                  <span className="text-[10px] text-slate-400">int / cust</span>
                </div>

                <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5 text-center">
                  <span className="text-xs text-slate-500 font-bold">SAIDI</span>
                  <p className="text-xl font-bold font-mono text-slate-900 mt-1 tabular-nums">
                    {metrics ? metrics.reliability_indices.saidi.toFixed(2) : '—'}
                  </p>
                  <span className="text-[10px] text-slate-400">min / cust</span>
                </div>

                <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5 text-center">
                  <span className="text-xs text-slate-500 font-bold">CAIDI</span>
                  <p className="text-xl font-bold font-mono text-slate-900 mt-1 tabular-nums">
                    {metrics ? metrics.reliability_indices.caidi.toFixed(2) : '—'}
                  </p>
                  <span className="text-[10px] text-slate-400">min / int</span>
                </div>
              </div>

              <div className="bg-amber-50 border border-amber-200 rounded-xl p-3.5 text-xs text-amber-900 flex items-start gap-2.5">
                <ShieldAlert className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold text-amber-950">Regulatory Compliance Notice: </span>
                  <span>
                    {metrics?.reliability_indices.demonstration_disclosure ||
                      'Calculated strictly as illustrative synthetic demonstration metrics from simulated outage timestamps.'}
                  </span>
                </div>
              </div>

              <div className="space-y-2 text-xs text-slate-600 border-t border-slate-100 pt-3 leading-relaxed">
                <div>
                  <strong className="text-slate-900">SAIFI:</strong> System Average Interruption Frequency Index (average customer interruption events).
                </div>
                <div>
                  <strong className="text-slate-900">SAIDI:</strong> System Average Interruption Duration Index (cumulative interruption minutes per customer).
                </div>
                <div>
                  <strong className="text-slate-900">CAIDI:</strong> Customer Average Interruption Duration Index (average restoration duration per incident).
                </div>
              </div>
            </div>
          </SectionCard>
        </div>
      </section>

      {/* Grid Inventory Section */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-bold uppercase tracking-wider text-[#60717d] flex items-center gap-1.5">
            <Layers className="w-3.5 h-3.5 text-brand-600" />
            <span>Distribution Grid Inventory ({metrics?.division_scope || 'ALL'})</span>
          </h3>
          <span className="text-xs text-slate-500">Authoritative database table counts</span>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 2xl:grid-cols-6 gap-4">
          <KpiCard
            label="Primary Substations"
            value={metrics ? metrics.grid_inventory.substations_count : '—'}
            subtitle="33/11 kV Grid Anchors"
            tone="violet"
            icon={<Cpu className="w-4 h-4" />}
          />
          <KpiCard
            label="11 kV Feeders"
            value={metrics ? metrics.grid_inventory.feeders_count : '—'}
            subtitle="100% Energized"
            tone="indigo"
            icon={<Zap className="w-4 h-4" />}
          />
          <KpiCard
            label="Distribution Transformers"
            value={metrics ? metrics.grid_inventory.transformers_count : '—'}
            subtitle="11kV / 415V Step-Down"
            tone="sky"
            icon={<Layers className="w-4 h-4" />}
          />
          <KpiCard
            label="LT Distribution Poles"
            value={metrics ? metrics.grid_inventory.poles_count : '—'}
            subtitle={metrics ? `${metrics.grid_inventory.tap_off_poles_count.toLocaleString()} Tap-off` : '—'}
            tone="emerald"
            icon={<Compass className="w-4 h-4" />}
          />
          <KpiCard
            label="Consumer Accounts"
            value={metrics ? metrics.grid_inventory.consumers_count : '—'}
            subtitle="12,001 Baseline"
            tone="indigo"
            icon={<Users className="w-4 h-4" />}
          />
          <KpiCard
            label="Service Connections"
            value={metrics ? metrics.grid_inventory.connections_count : '—'}
            subtitle="1:1 Metered (1 Pending)"
            tone="slate"
            icon={<Home className="w-4 h-4" />}
          />
        </div>
      </section>

      {/* Logical Schema & PostgreSQL Data Tier Health */}
      <section>
        <SourceHealthPanel
          sourcesData={sources}
          isLoading={isLoading}
          onRefresh={fetchDashboardData}
          selectedSchema={selectedSchema}
          onSelectSchema={setSelectedSchema}
        />
      </section>
    </div>
  );
};
