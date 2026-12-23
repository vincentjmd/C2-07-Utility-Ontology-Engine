import React from 'react';
import { DashboardView } from '../DashboardView';
import { NetworkMap } from '../NetworkMap';
import { TopologyExplorer, TopologySyncOutcome } from '../TopologyExplorer';
import { AuditTraceViewer } from '../AuditTraceViewer';
import { EvidenceDrawer } from '../EvidenceDrawer';
import { AuthSession } from '../../types/auth';
import { ChatMessage, GatewayQueryResponse, WorkspaceSnapshot } from '../../types/gateway';
import { GeoJSONFeatureCollection } from '../../types/gis';
import { MapPin, RefreshCw, Download, Zap, AlertTriangle, CheckCircle2, Radio, Layers, LayoutDashboard, FileCheck2 } from 'lucide-react';
import { KpiCard, PageHeader, SectionCard, StatusBadge } from '../ui';

interface ControlRoomWorkspaceProps {
  session: AuthSession;
  activeTab: 'console' | 'dashboard' | 'topology' | 'audit';
  setActiveTab: (tab: 'console' | 'dashboard' | 'topology' | 'audit') => void;
  messages: ChatMessage[];
  isGatewayLoading: boolean;
  onSendQuery: (query: string) => Promise<void>;
  onInspectEvidence: (response: GatewayQueryResponse) => void;
  onLocateAsset: (assetId: string, lat?: number, lon?: number) => void;
  onSelectAuditLog: (requestId: string) => void;
  selectedArea: string;
  onSelectArea: (area: string) => void;
  assetCollection: GeoJSONFeatureCollection | null;
  poleCollection: GeoJSONFeatureCollection | null;
  selectedTransformer: string | null;
  onSelectTransformer: (txId: string) => void;
  onClearTransformerDrilldown: () => void;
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
  onExportCsv: () => void;
  operationalSummary: {
    active_outages: number;
    restored_outages: number;
    cancelled_outages: number;
    conflicts_detected: number;
  };
  isEvidenceOpen: boolean;
  selectedResponse: GatewayQueryResponse | null;
  onCloseEvidence: () => void;
  filterAuditRequestId: string | null;
  onClearAuditFilter: () => void;
  dashboardRefreshVersion?: number;
  dashboardSync?: {
    version: number;
    division?: string;
    chartData?: {
      type: 'bar' | 'pie';
      title: string;
      labels: string[];
      series: number[];
    } | null;
    selectedSchema?: string | null;
    clear?: boolean;
  } | null;
  onDashboardSyncOutcome?: (outcome: { version: number; ok: boolean; division?: string; reason?: string }) => void;
  topologySync?: {
    version: number;
    id: string;
    mode: 'consumer' | 'substation' | 'feeder' | 'transformer';
  } | null;
  onTopologySyncOutcome?: (outcome: TopologySyncOutcome) => void;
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
  onSnapshotChange?: (snap: WorkspaceSnapshot) => void;
  onQueryOutage?: (customerId: string) => void;
  onSelectAuditRequest?: (reqId: string | null) => void;
  onOpenAssistant?: () => void;
}

export const ControlRoomWorkspace: React.FC<ControlRoomWorkspaceProps> = ({
  session,
  activeTab,
  setActiveTab,
  onSendQuery,
  selectedArea,
  onSelectArea,
  assetCollection,
  poleCollection,
  selectedTransformer,
  onSelectTransformer,
  onClearTransformerDrilldown,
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
  onExportCsv,
  operationalSummary,
  isEvidenceOpen,
  selectedResponse,
  onCloseEvidence,
  filterAuditRequestId,
  onClearAuditFilter,
  dashboardRefreshVersion = 0,
  dashboardSync,
  onDashboardSyncOutcome,
  topologySync,
  onTopologySyncOutcome,
  auditSync,
  onAuditSyncOutcome,
  onSnapshotChange,
  onQueryOutage,
  onSelectAuditRequest,
  onOpenAssistant,
}) => {
  return (
    <div className="flex-1 flex flex-col overflow-hidden bg-[#f1f5f7]">
      <main className="flex-1 overflow-y-auto min-h-0">
        {/* Tab 1: Operational Console (Spacious Grid Status + Full Geospatial Console) */}
        {activeTab === 'console' && (
          <div className="p-5 lg:p-6 space-y-6 max-w-[1640px] mx-auto">
            <PageHeader
              title="Operational Console"
              description="Circle-wide operational situation monitor, feeder spatial filtering, and interactive GIS corridor inspection across Visakhapatnam."
              icon={<Radio className="w-5 h-5" />}
              badges={
                <>
                  <StatusBadge tone="success">11kV Feeder In-Service</StatusBadge>
                  <StatusBadge tone="warning">Phase 1 Read-Only · Dispatches Disabled</StatusBadge>
                </>
              }
              actions={
                <>
                  <button
                    type="button"
                    onClick={() => setActiveTab('dashboard')}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-200 text-xs font-semibold text-slate-700 shadow-xs transition-colors"
                  >
                    <LayoutDashboard className="w-3.5 h-3.5 text-brand-600" />
                    <span>Analytics Dashboard</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab('audit')}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-200 text-xs font-semibold text-slate-700 shadow-xs transition-colors"
                  >
                    <FileCheck2 className="w-3.5 h-3.5 text-amber-600" />
                    <span>Audit Trail</span>
                  </button>
                </>
              }
            />

            {/* Top Operational Status KPI Row (Live Status vs Outages vs Data Quality Separated Visually) */}
            <div className="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-4 gap-4">
              <KpiCard
                label="Grid Feed Status"
                value="In-Service"
                subtitle="11kV primary network feeders energized"
                tone="emerald"
                icon={<Zap className="w-4 h-4" />}
              />
              <KpiCard
                label="Active Outages"
                value={operationalSummary.active_outages}
                subtitle="Ongoing OMS restoration incidents"
                tone="rose"
                icon={<AlertTriangle className="w-4 h-4" />}
                onClick={() => {
                  onOpenAssistant?.();
                  onSendQuery('Compare active outages across divisions');
                }}
              />
              <KpiCard
                label="Restored Outages"
                value={operationalSummary.restored_outages}
                subtitle="Completed & restored incidents in window"
                tone="emerald"
                icon={<CheckCircle2 className="w-4 h-4" />}
              />
              <KpiCard
                label="OMS / WFM Conflicts"
                value={operationalSummary.conflicts_detected}
                subtitle="Cross-system status discrepancies detected"
                tone="amber"
                icon={<AlertTriangle className="w-4 h-4" />}
                onClick={() => {
                  onOpenAssistant?.();
                  onSendQuery('What is the current outage status for consumer CONS-VSP-0000002?');
                }}
              />
            </div>

            {/* Spacious Geospatial Console Card */}
            <SectionCard
              title="Visakhapatnam GIS Spatial Filter"
              subtitle="Spatial Query Extent Filter (Geometric Bounding Box, Not GVMC Municipal Boundary)"
              icon={<MapPin className="w-4 h-4" />}
              noPadding
              actions={
                <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
                  <label htmlFor="area-select" className="text-slate-500 text-xs font-medium">
                    Area:
                  </label>
                  <select
                    id="area-select"
                    value={selectedArea}
                    onChange={(e) => onSelectArea(e.target.value)}
                    className="bg-white border border-[#d7e1e7] rounded-xl px-2.5 py-1.5 text-[#172630] text-xs font-medium focus:outline-none focus:border-brand-600 shadow-xs max-w-full"
                  >
                    <option value="Siripuram">Siripuram (Central)</option>
                    <option value="Waltair Uplands">Waltair Uplands (Central)</option>
                    <option value="Madhurawada">Madhurawada (North)</option>
                    <option value="MVP Colony">MVP Colony (North)</option>
                    <option value="Gajuwaka">Gajuwaka (South)</option>
                    <option value="Kurmannapalem">Kurmannapalem (South)</option>
                    <option value="Visakhapatnam">Visakhapatnam (City-Wide Overview)</option>
                  </select>

                  {onChangeGisStatusFilter && (
                    <select
                      id="gis-outage-status-filter"
                      aria-label="GIS outage status filter"
                      value={gisStatusFilter}
                      onChange={(e) => onChangeGisStatusFilter(e.target.value as 'ALL' | 'ACTIVE' | 'RESTORED')}
                      className="bg-white border border-[#d7e1e7] rounded-xl px-2.5 py-1.5 text-[#172630] text-xs font-medium focus:outline-none focus:border-brand-600 shadow-xs max-w-full"
                    >
                      <option value="ALL">All Assets</option>
                      <option value="ACTIVE">Active Outages Only</option>
                      <option value="RESTORED">Restored Only</option>
                    </select>
                  )}

                  <button
                    onClick={onRefreshMap}
                    disabled={isMapLoading}
                    title="Reload area assets"
                    className="p-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 transition-colors"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isMapLoading ? 'animate-spin text-brand-600' : ''}`} />
                  </button>

                  {assetCollection && assetCollection.features?.length > 0 && (
                    <button
                      onClick={onExportCsv}
                      title={`Export ${assetCollection.features.length} assets to CSV`}
                      className="px-2.5 py-1.5 rounded-xl bg-brand-50 hover:bg-brand-100 text-brand-700 border border-brand-200 text-xs font-semibold flex items-center gap-1 transition-colors"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>CSV</span>
                    </button>
                  )}
                </div>
              }
            >
              {/* Map Status Alerts */}
              {mapError && (
                <div className="px-4 py-2.5 bg-rose-50 border-b border-rose-200 text-rose-800 text-xs flex items-center justify-between">
                  <span>{mapError}</span>
                  <span className="text-[11px] text-rose-600 font-mono">RBAC / Scope rejection</span>
                </div>
              )}

              {/* Active Outage Filter Pill */}
              {gisStatusFilter !== 'ALL' && (() => {
                const shownPts = (assetCollection?.features || []).filter((f) => f.geometry?.type === 'Point').length;
                const totalPts = rawMapAssetsCount ?? shownPts;
                const excludedPts = Math.max(0, totalPts - shownPts);
                return (
                  <div
                    data-testid="gis-active-filter-badge"
                    className="px-4 py-2 bg-amber-50 border-b border-amber-200 text-amber-900 text-xs flex items-center justify-between gap-2"
                  >
                    <span>
                      GIS Filter: <strong className="font-mono">{gisStatusFilter}</strong> Outages Only — {shownPts} shown
                      {shownPts === 0
                        ? ` — no ${gisStatusFilter.toLowerCase()} outages recorded in ${selectedArea} (${excludedPts} non-matching excluded)`
                        : ` (${excludedPts} non-matching excluded)`}
                      {' '}· <span className="text-[11px] text-amber-800">Counts distinct assets with &ge;1 {gisStatusFilter.toLowerCase()} outage (multi-incident transformers appear in both Active &amp; Restored).</span>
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

              {/* Active Drilldown Pill */}
              {selectedTransformer && (
                <div className="px-4 py-2 bg-sky-50 border-b border-sky-200 text-sky-900 text-xs flex items-center justify-between">
                  <span>
                    Active Pole Drilldown: <strong className="font-mono">{selectedTransformer}</strong>
                  </span>
                  <button
                    onClick={onClearTransformerDrilldown}
                    className="text-sky-700 hover:text-sky-950 text-xs font-semibold underline"
                  >
                    Clear Drilldown
                  </button>
                </div>
              )}

              {/* Spacious Leaflet Map Canvas */}
              <div className="h-[520px] xl:h-[580px] w-full relative">
                <NetworkMap
                  assetCollection={assetCollection}
                  poleCollection={poleCollection}
                  onSelectTransformer={onSelectTransformer}
                  onAskAiAsset={(prompt) => {
                    onQueryOutage?.(prompt);
                  }}
                  center={mapCenter}
                  zoom={mapZoom}
                  highlightedAssetIds={highlightedAssetIds}
                  highlightStatusMap={highlightStatusMap}
                  gisStatusFilter={gisStatusFilter}
                />
              </div>
            </SectionCard>

            {/* Quick Operational Shortcuts Bar */}
            <div className="bg-white border border-[#d7e1e7] rounded-xl p-4 shadow-2xs flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs text-[#475864]">
                <Layers className="w-4 h-4 text-brand-600 shrink-0" />
                <span>Need upstream path inspection or outage transformer correlation? Ask the AI Assistant or switch directly to Topology Explorer.</span>
              </div>
              <button
                type="button"
                onClick={() => setActiveTab('topology')}
                className="px-3.5 py-1.5 rounded-lg bg-brand-50 hover:bg-brand-100 text-brand-700 border border-brand-200 text-xs font-semibold transition-colors"
              >
                Open Topology Explorer
              </button>
            </div>
          </div>
        )}

        {/* Tab 2: Grid Dashboard */}
        {activeTab === 'dashboard' && (
          <div className="h-full overflow-hidden">
            <DashboardView
              session={session}
              refreshVersion={dashboardRefreshVersion}
              dashboardSync={dashboardSync}
              onSyncOutcome={onDashboardSyncOutcome}
              onAskAi={(prompt) => {
                onOpenAssistant?.();
                onSendQuery(prompt);
              }}
              onSnapshotChange={onSnapshotChange}
            />
          </div>
        )}

        {/* Tab 3: Topology Explorer */}
        {activeTab === 'topology' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto">
            <TopologyExplorer
              initialCustomerId="CONS-VSP-0000001"
              syncDirective={topologySync}
              onSyncOutcome={onTopologySyncOutcome}
              activeWorkspaceTab="topology"
              onSnapshotChange={onSnapshotChange}
              onQueryOutage={onQueryOutage}
              onSelectOnMap={(_assetType, _assetId) => {
                setActiveTab('console');
              }}
            />
          </div>
        )}

        {/* Tab 4: Governance & Audit Log Viewer */}
        {activeTab === 'audit' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto">
            <AuditTraceViewer
              userRole={session.user_role}
              selectedRequestId={filterAuditRequestId}
              onSelectRequestId={onSelectAuditRequest}
              onClearSelectedRequestId={onClearAuditFilter}
              onAskAiAboutRequest={(reqId) => {
                onSelectAuditRequest?.(reqId);
                onOpenAssistant?.();
                onSendQuery(`Why did request ${reqId} happen? Explain its complete execution trace`);
              }}
              externalSync={auditSync}
              onSyncOutcome={onAuditSyncOutcome}
              activeWorkspaceTab="audit"
              onSnapshotChange={onSnapshotChange}
            />
          </div>
        )}
      </main>

      <EvidenceDrawer
        isOpen={isEvidenceOpen}
        onClose={onCloseEvidence}
        queryResponse={selectedResponse}
        userRole={session.user_role}
      />
    </div>
  );
};
