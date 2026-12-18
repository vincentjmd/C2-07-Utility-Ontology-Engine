import React, { useState, useEffect, useCallback } from 'react';
import {
  Users,
  Search,
  CheckCircle2,
  AlertTriangle,
  Clock,
  ShieldCheck,
  FileText,
  RefreshCw,
  ChevronLeft,
  ChevronRight,
  X,
  Zap,
  Building,
  MapPin,
  Eye,
  ArrowRight,
  Phone,
  Home,
  Info,
} from 'lucide-react';
import { AuthSession, DEMO_PROFILES } from '../../types/auth';
import { TopologyExplorer, TopologySyncOutcome } from '../TopologyExplorer';
import { EvidenceDrawer } from '../EvidenceDrawer';
import { KpiCard, PageHeader, SectionCard, DetailDrawer } from '../ui';
import { ChatMessage, GatewayQueryResponse, WorkspaceSnapshot } from '../../types/gateway';
import { ConsumerDirectoryItem, ConsumerComplaintItem } from '../../types/network';
import { api } from '../../services/api';

const maskPhone = (phone?: string | null): string => {
  if (!phone) return '+91-98XXX-XXXXX';
  const clean = phone.trim();
  if (clean.includes('XXX')) return clean;
  const digits = clean.replace(/\D/g, '');
  if (digits.length >= 12 && digits.startsWith('91')) {
    return `+91-${digits.slice(2, 4)}XXX-XXXXX`;
  }
  if (digits.length >= 10) {
    return `+91-${digits.slice(0, 2)}XXX-XXXXX`;
  }
  return '+91-98XXX-XXXXX';
};

interface CustomerServiceWorkspaceProps {
  session: AuthSession;
  activeTab: 'lookup' | 'complaints' | 'connections' | 'supplypath';
  messages: ChatMessage[];
  isGatewayLoading: boolean;
  onSendQuery: (query: string) => Promise<void>;
  onInspectEvidence: (response: GatewayQueryResponse) => void;
  isEvidenceOpen: boolean;
  selectedResponse: GatewayQueryResponse | null;
  onCloseEvidence: () => void;
  /** Optional: switches the active tab from within the workspace (e.g. to jump to 'lookup' after Verify Outage) */
  onTabChange?: (tab: 'lookup' | 'complaints' | 'connections' | 'supplypath') => void;
  onOpenAssistant?: () => void;
  selectedComplaintId?: string | null;
  selectedConsumerId?: string | null;
  onSelectComplaintId?: (complaintId: string | null) => void;
  onSelectConsumerId?: (customerId: string | null) => void;
  onDirectoryContextChange?: (ctx: {
    search?: string;
    division?: string;
    locality?: string;
    connectionStatus?: string;
    supplyStatus?: string;
  }) => void;
  syncDirective?: {
    version: number;
    action_type: string;
    target_tab?: string | null;
    entity_type?: string | null;
    filters?: Record<string, any>;
    selected_id?: string | null;
    result_payload?: Record<string, any> | null;
    clear?: boolean;
  } | null;
  onCsSyncOutcome?: (outcome: { version: number; ok: boolean; selectedId?: string | null; reason?: string }) => void;
  topologySync?: {
    version: number;
    id: string;
    mode: 'consumer' | 'substation' | 'feeder' | 'transformer';
  } | null;
  onTopologySyncOutcome?: (outcome: TopologySyncOutcome) => void;
  onSnapshotChange?: (snap: WorkspaceSnapshot) => void;
}

export const CustomerServiceWorkspace: React.FC<CustomerServiceWorkspaceProps> = ({
  session,
  activeTab,
  messages,
  isGatewayLoading,
  onSendQuery,
  onInspectEvidence,
  isEvidenceOpen,
  selectedResponse,
  onCloseEvidence,
  onTabChange: _onTabChange,
  onOpenAssistant,
  selectedComplaintId,
  selectedConsumerId,
  onSelectComplaintId,
  onSelectConsumerId,
  onDirectoryContextChange,
  syncDirective,
  onCsSyncOutcome,
  topologySync,
  onTopologySyncOutcome,
  onSnapshotChange,
}) => {
  const [searchTerm, setSearchTerm] = useState('CONS-VSP-0000001');
  const [selectedDocketDetail, setSelectedDocketDetail] = useState<{
    docket_id: string;
    consumer_id: string;
    locality: string;
    category: string;
    description: string;
    status: string;
    registered_at: string;
    resolved_at?: string | null;
  } | null>(null);

  const currentProfile =
    DEMO_PROFILES.find((p) => p.key === session.profileKey) || DEMO_PROFILES[1];
  const _recentQueryCount = messages.filter((m) => m.role === 'user').length;
  void currentProfile;
  void isGatewayLoading;
  void onInspectEvidence;

  // Representative Customer Operational Complaint Dockets (CIS Schema)
  const sampleComplaints = [
    {
      docket_id: 'CMP-2026-000101',
      consumer_id: 'CONS-VSP-0000001',
      locality: 'Siripuram',
      category: 'NO_POWER',
      description: 'Power cut reported after heavy wind on feeder FDR-VSP-001.',
      status: 'RESOLVED',
      registered_at: '2026-11-26 14:10 IST',
      resolved_at: '2026-11-26 16:30 IST',
    },
    {
      docket_id: 'CMP-2026-000102',
      consumer_id: 'CONS-VSP-0000002',
      locality: 'Siripuram',
      category: 'NO_POWER',
      description: 'Frequent tripping reported on local distribution transformer TR-0002.',
      status: 'IN_PROGRESS',
      registered_at: '2026-11-27 09:20 IST',
      resolved_at: null,
    },
    {
      docket_id: 'CMP-2026-000103',
      consumer_id: 'CONS-VSP-0000005',
      locality: 'Waltair Uplands',
      category: 'VOLTAGE_FLUCTUATION',
      description: 'Low voltage noticed on Phase B supply during evening hours.',
      status: 'REGISTERED',
      registered_at: '2026-11-27 18:45 IST',
      resolved_at: null,
    },
    {
      docket_id: 'CMP-2026-000104',
      consumer_id: 'CONS-EDGE-PENDING-01',
      locality: 'Siripuram',
      category: 'BILLING',
      description: 'New service connection drop meter installation pending verification.',
      status: 'REGISTERED',
      registered_at: '2026-11-27 11:00 IST',
      resolved_at: null,
    },
  ];

  // Live Complaints State (CIS Schema) with offline mock fallback
  const [liveComplaints, setLiveComplaints] = useState<Array<{
    docket_id: string;
    consumer_id: string;
    locality: string;
    category: string;
    description: string;
    status: string;
    registered_at: string;
    resolved_at: string | null;
  }> | null>(null);
  const [complaintsSyncStatus, setComplaintsSyncStatus] = useState<string>('ALL');
  const [complaintsLocalityFilter, setComplaintsLocalityFilter] = useState<string>('ALL');
  const [complaintsSearchFilter, setComplaintsSearchFilter] = useState<string>('');
  const [complaintsCategoryFilter, setComplaintsCategoryFilter] = useState<string>('ALL');
  const [complaintsTotalMatching, setComplaintsTotalMatching] = useState<number | null>(null);
  const [selectedLookupConsumer, setSelectedLookupConsumer] = useState<{
    customer_id: string;
    division_id?: string;
    locality?: string;
    account_status?: string;
    connection_status?: string | null;
    supply_status?: string;
    active_outage_id?: string | null;
  } | null>(null);

  const [complaintsError, setComplaintsError] = useState<string | null>(null);

  const loadComplaints = useCallback(async (overrides?: {
    status?: string;
    locality?: string;
    search?: string;
    category?: string;
  }): Promise<{ ok: boolean; reason?: string }> => {
    if (typeof (api as any).listComplaints !== 'function') return { ok: true };
    const st = overrides?.status !== undefined ? overrides.status : complaintsSyncStatus;
    const loc = overrides?.locality !== undefined ? overrides.locality : complaintsLocalityFilter;
    const srch = overrides?.search !== undefined ? overrides.search : complaintsSearchFilter;
    const cat = overrides?.category !== undefined ? overrides.category : complaintsCategoryFilter;
    setComplaintsError(null);
    try {
      const res = await api.listComplaints({
        status: st,
        locality: loc,
        search: srch || undefined,
        category: cat,
        limit: 50,
      });
      setComplaintsTotalMatching(res.total_matching);
      setLiveComplaints(
        res.items.map((c) => ({
          docket_id: c.complaint_id,
          consumer_id: c.customer_id,
          locality: c.locality || c.division_id,
          category: c.category,
          description: c.complaint_text,
          status: c.status,
          registered_at: new Date(c.complaint_created_at).toLocaleString('en-IN', {
            timeZone: 'Asia/Kolkata',
            hour12: false,
          }),
          resolved_at: c.complaint_updated_at || null,
        }))
      );
      return { ok: true };
    } catch (err: any) {
      const msg = err?.message || 'Unable to load live CIS complaints; displaying sample fallback.';
      setComplaintsError(msg);
      return { ok: false, reason: msg };
    }
  }, [complaintsSyncStatus, complaintsLocalityFilter, complaintsSearchFilter, complaintsCategoryFilter]);

  // Directory state
  const [consumers, setConsumers] = useState<ConsumerDirectoryItem[]>([]);
  const [totalConsumers, setTotalConsumers] = useState(0); // Matching accounts for active filter
  const [summaryTotal, setSummaryTotal] = useState(12001);
  const [summaryConnected, setSummaryConnected] = useState(12000);
  const [summaryPending, setSummaryPending] = useState(1);
  const [directoryLoading, setDirectoryLoading] = useState(false);
  const [directoryError, setDirectoryError] = useState<string | null>(null);

  // Filters
  const [dirQuery, setDirQuery] = useState('');
  const [selectedDivision, setSelectedDivision] = useState<string>(
    session.division_scope !== 'ALL' ? session.division_scope : 'ALL'
  );
  const [selectedLocality, setSelectedLocality] = useState<string>('ALL');
  const [selectedStatus, setSelectedStatus] = useState<string>('ALL'); // Connection State: ALL, CONNECTED, PENDING_POLE_ALLOCATION
  const [selectedSupplyStatus, setSelectedSupplyStatus] = useState<string>('ALL'); // Supply Condition
  const [page, setPage] = useState(1);
  const pageSize = 20;

  // Consumer Detail Drawer state
  const [selectedConsumer, setSelectedConsumer] = useState<ConsumerDirectoryItem | null>(null);
  const [consumerComplaints, setConsumerComplaints] = useState<ConsumerComplaintItem[]>([]);
  const [complaintsLoading, setComplaintsLoading] = useState(false);

  // Fetch consumers from backend API
  const pendingDirSyncRef = React.useRef<{ version: number; selectedId?: string | null } | null>(null);

  const fetchConsumers = useCallback(async () => {
    setDirectoryLoading(true);
    setDirectoryError(null);
    try {
      const res = await api.searchConsumers({
        query: dirQuery.trim() || undefined,
        division: selectedDivision,
        locality: selectedLocality,
        status: selectedStatus,
        supply_status: selectedSupplyStatus,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      });
      setConsumers(res.items);
      setTotalConsumers(res.total);
      if (res.total_accounts) setSummaryTotal(res.total_accounts);
      if (res.connected_count !== undefined) setSummaryConnected(res.connected_count);
      if (res.pending_count !== undefined) setSummaryPending(res.pending_count);
      if (pendingDirSyncRef.current) {
        const pending = pendingDirSyncRef.current;
        pendingDirSyncRef.current = null;
        onCsSyncOutcome?.({
          version: pending.version,
          ok: true,
          selectedId: pending.selectedId || null,
        });
      }
    } catch (err: any) {
      console.error('Failed to load consumers directory:', err);
      const errMsg = err.message || 'Failed to retrieve consumer accounts';
      setDirectoryError(errMsg);
      if (pendingDirSyncRef.current) {
        const pending = pendingDirSyncRef.current;
        pendingDirSyncRef.current = null;
        onCsSyncOutcome?.({
          version: pending.version,
          ok: false,
          selectedId: pending.selectedId || null,
          reason: errMsg,
        });
      }
    } finally {
      setDirectoryLoading(false);
    }
  }, [dirQuery, selectedDivision, selectedLocality, selectedStatus, selectedSupplyStatus, page, pageSize, onCsSyncOutcome]);

  // Trigger fetch when filters or page change
  useEffect(() => {
    fetchConsumers();
    onDirectoryContextChange?.({
      search: dirQuery.trim() || undefined,
      division: selectedDivision !== 'ALL' ? selectedDivision : undefined,
      locality: selectedLocality !== 'ALL' ? selectedLocality : undefined,
      connectionStatus: selectedStatus !== 'ALL' ? selectedStatus : undefined,
      supplyStatus: selectedSupplyStatus !== 'ALL' ? selectedSupplyStatus : undefined,
    });
  }, [fetchConsumers, dirQuery, selectedDivision, selectedLocality, selectedStatus, selectedSupplyStatus, onDirectoryContextChange]);

  useEffect(() => {
    if (activeTab === 'complaints') {
      loadComplaints();
    }
  }, [activeTab, loadComplaints, session.division_scope]);

  useEffect(() => {
    onSnapshotChange?.({
      active_tab: 'lookup',
      role: session.user_role,
      division_scope: session.division_scope,
      search_query: searchTerm,
      selected_consumer: selectedLookupConsumer
        ? {
            customer_id: selectedLookupConsumer.customer_id,
            division_id: selectedLookupConsumer.division_id,
            locality: selectedLookupConsumer.locality,
            account_status: selectedLookupConsumer.account_status,
            connection_status: selectedLookupConsumer.connection_status,
            supply_status: selectedLookupConsumer.supply_status,
            active_outage_id: selectedLookupConsumer.active_outage_id,
          }
        : null,
    });
  }, [session.user_role, session.division_scope, searchTerm, selectedLookupConsumer, onSnapshotChange]);

  useEffect(() => {
    const displayedList = liveComplaints ?? sampleComplaints;
    onSnapshotChange?.({
      active_tab: 'complaints',
      role: session.user_role,
      division_scope: session.division_scope,
      displayed_count: displayedList.length,
      total_count: complaintsTotalMatching ?? displayedList.length,
      visible_row_ids: displayedList.slice(0, 12).map((c) => ((c as any).complaint_id || c.docket_id)),
      visible_rows: displayedList.slice(0, 10).map((c) => ({
        complaint_id: ((c as any).complaint_id || c.docket_id),
        status: c.status,
        category: c.category,
        locality: c.locality,
      })),
      filters: {
        status: complaintsSyncStatus,
        locality: complaintsLocalityFilter,
        category: complaintsCategoryFilter,
        search: complaintsSearchFilter || undefined,
      },
      selected_complaint_id: selectedComplaintId || null,
    });
  }, [
    session.user_role,
    session.division_scope,
    liveComplaints,
    complaintsTotalMatching,
    complaintsSyncStatus,
    complaintsLocalityFilter,
    complaintsCategoryFilter,
    complaintsSearchFilter,
    selectedComplaintId,
    onSnapshotChange,
  ]);

  useEffect(() => {
    onSnapshotChange?.({
      active_tab: 'connections',
      role: session.user_role,
      division_scope: session.division_scope,
      loading: directoryLoading,
      error: directoryError,
      displayed_count: consumers.length,
      total_count: totalConsumers,
      visible_row_ids: consumers.slice(0, 12).map((c) => c.customer_id),
      visible_rows: consumers.slice(0, 10).map((c) => ({
        customer_id: c.customer_id,
        locality: c.locality,
        connection_status: c.connection_status,
        supply_status: c.supply_status,
      })),
      baseline_total: summaryTotal,
      connected_count: summaryConnected,
      pending_count: summaryPending,
      page,
      filters: {
        query: dirQuery.trim() || undefined,
        division: selectedDivision,
        locality: selectedLocality,
        connection_status: selectedStatus,
        supply_status: selectedSupplyStatus,
      },
      selected_consumer_id: selectedConsumer?.customer_id || null,
    });
  }, [
    session.user_role,
    session.division_scope,
    directoryLoading,
    directoryError,
    consumers,
    totalConsumers,
    summaryTotal,
    summaryConnected,
    summaryPending,
    page,
    dirQuery,
    selectedDivision,
    selectedLocality,
    selectedStatus,
    selectedSupplyStatus,
    selectedConsumer,
    onSnapshotChange,
  ]);

  useEffect(() => {
    if (!syncDirective || !syncDirective.version) return;
    const f = syncDirective.filters || {};
    const act = syncDirective.action_type;
    if (act === 'CLEAR_RELEVANT_FILTERS' || syncDirective.clear) {
      if (syncDirective.entity_type === 'complaint' || activeTab === 'complaints') {
        setComplaintsSyncStatus('ALL');
        setComplaintsLocalityFilter('ALL');
        setComplaintsSearchFilter('');
        setComplaintsCategoryFilter('ALL');
        onSelectComplaintId?.(null);
        loadComplaints({ status: 'ALL', locality: 'ALL', search: '', category: 'ALL' }).then((r) =>
          onCsSyncOutcome?.({ version: syncDirective.version, ok: r.ok, reason: r.reason })
        );
      } else {
        pendingDirSyncRef.current = { version: syncDirective.version, selectedId: null };
        setDirQuery('');
        setSelectedLocality('ALL');
        setSelectedStatus('ALL');
        setSelectedSupplyStatus('ALL');
        setPage(1);
        setSelectedLookupConsumer(null);
        if (dirQuery === '' && selectedLocality === 'ALL' && selectedStatus === 'ALL' && selectedSupplyStatus === 'ALL' && page === 1) {
          fetchConsumers();
        }
      }
      return;
    }

    if (act === 'APPLY_FILTERS' || act === 'SEARCH_ENTITY' || act === 'SYNC_CONSUMER_DIRECTORY') {
      const nextQ = typeof f.query === 'string' ? f.query : '';
      const nextLoc = typeof f.locality === 'string' && f.locality ? f.locality : 'ALL';
      const nextConnSt = typeof f.connection_status === 'string' && f.connection_status ? f.connection_status : 'ALL';
      const nextSupSt = typeof f.supply_status === 'string' && f.supply_status ? f.supply_status : 'ALL';
      const unchanged =
        nextQ === dirQuery &&
        nextLoc === selectedLocality &&
        nextConnSt === selectedStatus &&
        nextSupSt === selectedSupplyStatus &&
        page === 1;
      pendingDirSyncRef.current = { version: syncDirective.version, selectedId: syncDirective.selected_id || null };
      setDirQuery(nextQ);
      setSelectedLocality(nextLoc);
      setSelectedStatus(nextConnSt);
      setSelectedSupplyStatus(nextSupSt);
      setPage(1);
      if (syncDirective.selected_id) {
        setSearchTerm(syncDirective.selected_id);
        const rpItems = syncDirective.result_payload?.items;
        const matched = Array.isArray(rpItems)
          ? rpItems.find((it: any) => it?.customer_id === syncDirective.selected_id)
          : null;
        setSelectedLookupConsumer(
          matched || {
            customer_id: syncDirective.selected_id,
            locality: nextLoc !== 'ALL' ? nextLoc : undefined,
          }
        );
      } else if (act === 'SEARCH_ENTITY' && Number(f.total_matching ?? -1) === 0) {
        // Explicit no-match search: clear stale inspected consumer card!
        setSelectedLookupConsumer(null);
        if (nextQ) setSearchTerm(nextQ);
      }
      if (unchanged) {
        fetchConsumers();
      }
    } else if (act === 'SELECT_ENTITY' || act === 'OPEN_DETAILS' || act === 'SELECT_CONSUMER_LOOKUP') {
      if (syncDirective.selected_id) {
        setSearchTerm(syncDirective.selected_id);
        setDirQuery(syncDirective.selected_id);
        setPage(1);
        const rp = syncDirective.result_payload || {};
        const custObj = rp.customer || rp.consumer || {};
        const scObj = rp.service_connection || {};
        setSelectedLookupConsumer({
          customer_id: syncDirective.selected_id,
          division_id: custObj.division_id,
          locality: rp.locality || rp.network_path?.area_name,
          account_status: custObj.account_status,
          connection_status: scObj.connection_status || rp.connection_status,
          supply_status: rp.supply_status || (rp.active_outage?.outage_id ? 'UPSTREAM_OUTAGE_DETECTED' : rp.operational_status),
          active_outage_id: rp.active_outage?.outage_id || rp.outage?.outage_id || null,
        });
        onCsSyncOutcome?.({ version: syncDirective.version, ok: true, selectedId: syncDirective.selected_id });
      } else {
        onCsSyncOutcome?.({ version: syncDirective.version, ok: false, reason: 'No consumer ID returned for lookup sync.' });
      }
    } else if (
      act === 'SYNC_COMPLAINT_LIST' ||
      ((act === 'SYNC_TABLE_RESULTS' || act === 'SELECT_TABLE_ROW') &&
        (syncDirective.entity_type === 'complaint' || syncDirective.target_tab === 'complaints' || activeTab === 'complaints'))
    ) {
      const nextSt = typeof f.status === 'string' && f.status ? f.status : 'ALL';
      const nextLoc = typeof f.locality === 'string' && f.locality ? f.locality : 'ALL';
      const nextSrch = typeof f.search === 'string' ? f.search : '';
      const nextCat = typeof f.category === 'string' && f.category ? f.category : 'ALL';
      setComplaintsSyncStatus(nextSt);
      setComplaintsLocalityFilter(nextLoc);
      setComplaintsSearchFilter(nextSrch);
      setComplaintsCategoryFilter(nextCat);
      if (syncDirective.selected_id) {
        onSelectComplaintId?.(syncDirective.selected_id);
      }
      loadComplaints({ status: nextSt, locality: nextLoc, search: nextSrch, category: nextCat }).then((r) =>
        onCsSyncOutcome?.({
          version: syncDirective.version,
          ok: r.ok,
          selectedId: syncDirective.selected_id || null,
          reason: r.reason,
        })
      );
    }
  }, [syncDirective?.version]);

  // Load complaints whenever a consumer is selected
  const handleSelectConsumer = async (consumer: ConsumerDirectoryItem) => {
    setSelectedConsumer(consumer);
    onSelectConsumerId?.(consumer.customer_id);
    setComplaintsLoading(true);
    setConsumerComplaints([]);
    try {
      const complaints = await api.getConsumerComplaints(consumer.customer_id);
      setConsumerComplaints(complaints);
    } catch (err) {
      console.error('Failed to load complaints for consumer:', err);
      setConsumerComplaints([]);
    } finally {
      setComplaintsLoading(false);
    }
  };

  // Quick lookup helper from lookup tab
  const handleQuickLookup = async (customerId: string) => {
    try {
      const res = await api.searchConsumers({ query: customerId, limit: 1 });
      if (res.items.length > 0) {
        handleSelectConsumer(res.items[0]);
      } else {
        onSendQuery(`What is the current outage status for consumer ${customerId}?`);
      }
    } catch {
      onSendQuery(`What is the current outage status for consumer ${customerId}?`);
    }
  };

  const totalPages = Math.ceil(totalConsumers / pageSize) || 1;
  const displayedComplaints = liveComplaints ?? sampleComplaints;
  const complaintsInProgressCount = displayedComplaints.filter((c) => c.status === 'IN_PROGRESS').length;
  const complaintsOpenCount = displayedComplaints.filter(
    (c) => c.status === 'REGISTERED' || c.status === 'OPEN'
  ).length;
  const complaintsResolvedCount = displayedComplaints.filter(
    (c) => c.status === 'RESOLVED' || c.status === 'CLOSED'
  ).length;

  return (
    <div className="flex-1 flex flex-col overflow-hidden bg-[#f1f5f7]">
      {/* Customer Desk Sub-header */}
      <div className="bg-white border-b border-slate-200 px-6 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-2">
          <Users className="w-4 h-4 text-brand-600" />
          <span className="font-semibold text-slate-900">Customer Operations Desk:</span>
          <span className="text-slate-600">Consumer Directory &amp; Outage Inquiry</span>
        </div>
        <div className="flex items-center gap-2.5 flex-wrap">
          <span className="text-[11px] font-mono text-slate-700 bg-slate-100 px-2.5 py-0.5 rounded-full border border-slate-200">
            Total Accounts: <strong className="text-slate-900">{summaryTotal.toLocaleString()}</strong>
          </span>
          <span className="text-[11px] font-mono text-emerald-800 bg-emerald-50 px-2.5 py-0.5 rounded-full border border-emerald-200">
            Matching Accounts: <strong>{totalConsumers.toLocaleString()}</strong>
          </span>
          <div className="flex items-center gap-1.5 text-brand-700 bg-brand-50 border border-brand-200 px-2.5 py-0.5 rounded-full text-[11px] font-mono">
            <ShieldCheck className="w-3.5 h-3.5" />
            <span>PII Minimization Enforced</span>
          </div>
        </div>
      </div>

      {/* Main Tab View */}
      <main className="flex-1 overflow-y-auto">
        {/* TAB 1: CUSTOMER LOOKUP */}
        {activeTab === 'lookup' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto space-y-6">
            <PageHeader
              title="Consumer Account Status & Outage Verification"
              description="Verify consumer power supply continuity, upstream feeder linkage, and published CIS/OMS restoration status."
              actions={
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => _onTabChange?.('connections')}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 text-xs font-medium shadow-xs transition-colors"
                  >
                    <Users className="w-3.5 h-3.5 text-brand-600" />
                    <span>Open Directory</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onOpenAssistant?.()}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold shadow-sm transition-colors"
                  >
                    <Zap className="w-3.5 h-3.5" />
                    <span>Ask AI Assistant</span>
                  </button>
                </div>
              }
            />

            {/* Service Scope KPI Row */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <KpiCard
                label="Total Registered Accounts"
                value={summaryTotal.toLocaleString()}
                subtitle="Authorized consumer accounts in CIS"
                icon={<Users className="w-5 h-5" />}
                tone="indigo"
              />
              <KpiCard
                label="Connected / Pole Allocated"
                value={summaryConnected.toLocaleString()}
                subtitle="Mapped to LT distribution poles"
                icon={<CheckCircle2 className="w-5 h-5" />}
                tone="emerald"
              />
              <KpiCard
                label="Pending Pole Allocation"
                value={summaryPending.toLocaleString()}
                subtitle="Unassigned drop; not energized"
                icon={<Clock className="w-5 h-5" />}
                tone="amber"
              />
            </div>

            {/* Consumer Quick Search Bar */}
            <SectionCard
              title="Account Lookup & Status Verification"
              subtitle="Search by exact Consumer ID or partial numeric suffix to inspect account status or launch an AI outage check"
              icon={<Search className="w-4 h-4 text-brand-600" />}
            >
              <div className="flex flex-col sm:flex-row gap-2.5">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    placeholder="Enter Consumer ID (e.g., CONS-VSP-0000001, CONS-VSP-0000002, CONS-EDGE-PENDING-01)"
                    className="w-full bg-slate-50 border border-slate-300 rounded-xl pl-10 pr-4 py-2.5 text-xs text-slate-900 placeholder-slate-400 focus:outline-none focus:bg-white focus:border-brand-500 focus:ring-2 focus:ring-brand-500/20 font-mono"
                  />
                </div>
                <button
                  onClick={() => {
                    onOpenAssistant?.();
                    onSendQuery(`What is the current outage status for consumer ${searchTerm}?`);
                  }}
                  className="bg-brand-600 hover:bg-brand-700 text-white font-semibold text-xs px-5 py-2.5 rounded-xl transition-all shadow-sm shrink-0"
                >
                  Verify Status
                </button>
                <button
                  onClick={() => handleQuickLookup(searchTerm)}
                  className="bg-white hover:bg-slate-50 text-slate-800 font-medium text-xs px-4 py-2.5 rounded-xl transition-all border border-slate-300 flex items-center justify-center gap-1.5 shrink-0 shadow-xs"
                  title="View Account Details & Supply Path"
                >
                  <Eye className="w-3.5 h-3.5 text-brand-600" />
                  <span>Inspect Account</span>
                </button>
              </div>

              {/* Quick Consumer Scenario Chips */}
              <div className="mt-4 pt-4 border-t border-slate-100">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-2">
                  Quick Evaluation Scenarios
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    onClick={() => {
                      setSearchTerm('CONS-VSP-0000001');
                      onOpenAssistant?.();
                      onSendQuery('What is the current outage status for consumer CONS-VSP-0000001?');
                    }}
                    className="bg-slate-50 hover:bg-emerald-50 border border-slate-200 hover:border-emerald-300 text-slate-700 text-xs px-3 py-1.5 rounded-lg transition-colors flex items-center gap-1.5"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                    <span className="font-mono font-medium">CONS-VSP-0000001</span>
                    <span className="text-slate-500">(Active Upstream Outage in OMS)</span>
                  </button>
                  <button
                    onClick={() => {
                      setSearchTerm('CONS-VSP-0000002');
                      onOpenAssistant?.();
                      onSendQuery('What is the current outage status for consumer CONS-VSP-0000002?');
                    }}
                    className="bg-slate-50 hover:bg-amber-50 border border-slate-200 hover:border-amber-300 text-slate-700 text-xs px-3 py-1.5 rounded-lg transition-colors flex items-center gap-1.5"
                  >
                    <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                    <span className="font-mono font-medium">CONS-VSP-0000002</span>
                    <span className="text-slate-500">(OMS/WFM Discrepancy)</span>
                  </button>
                  <button
                    onClick={() => {
                      setSearchTerm('CONS-EDGE-PENDING-01');
                      handleQuickLookup('CONS-EDGE-PENDING-01');
                    }}
                    className="bg-slate-50 hover:bg-blue-50 border border-slate-200 hover:border-blue-300 text-slate-700 text-xs px-3 py-1.5 rounded-lg transition-colors flex items-center gap-1.5"
                  >
                    <Clock className="w-3.5 h-3.5 text-blue-600" />
                    <span className="font-mono font-medium">CONS-EDGE-PENDING-01</span>
                    <span className="text-slate-500">(Unassigned Pole Drop)</span>
                  </button>
                </div>
              </div>
            </SectionCard>

            {/* Synchronized Inspected Consumer Detail Card (Zero PII / Zero Meter / Zero GIS Coordinates) */}
            {selectedLookupConsumer && (
              <div
                data-testid="cs-lookup-consumer-card"
                className="bg-white border-2 border-cyan-300 p-4 rounded-2xl flex flex-wrap items-center justify-between gap-4 text-xs shadow-sm"
              >
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-bold text-slate-900 text-sm">
                      {selectedLookupConsumer.customer_id}
                    </span>
                    {selectedLookupConsumer.division_id && (
                      <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200 font-mono text-[10px]">
                        {selectedLookupConsumer.division_id}
                      </span>
                    )}
                    {selectedLookupConsumer.locality && (
                      <span className="px-2 py-0.5 rounded-full bg-cyan-50 text-cyan-800 border border-cyan-200 text-[10px] font-medium">
                        {selectedLookupConsumer.locality}
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-600 font-mono">
                    {selectedLookupConsumer.account_status && (
                      <span>
                        Account: <strong className="text-slate-900">{selectedLookupConsumer.account_status}</strong>
                      </span>
                    )}
                    {selectedLookupConsumer.connection_status && (
                      <span>
                        Connection:{' '}
                        <strong className="text-emerald-700">{selectedLookupConsumer.connection_status}</strong>
                      </span>
                    )}
                    {selectedLookupConsumer.supply_status && (
                      <span>
                        Supply: <strong className="text-amber-700">{selectedLookupConsumer.supply_status}</strong>
                      </span>
                    )}
                    {selectedLookupConsumer.active_outage_id && (
                      <span>
                        Active Outage:{' '}
                        <strong className="text-rose-700">{selectedLookupConsumer.active_outage_id}</strong>
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      onSelectConsumerId?.(selectedLookupConsumer.customer_id);
                      onOpenAssistant?.();
                      onSendQuery(`Check outage status and complaints for consumer ${selectedLookupConsumer.customer_id}`);
                    }}
                    className="px-3 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-[11px] font-semibold shadow-xs"
                  >
                    Ask AI
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      onSelectConsumerId?.(selectedLookupConsumer.customer_id);
                      _onTabChange?.('supplypath');
                    }}
                    className="px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 text-slate-700 border border-slate-300 text-[11px] font-medium"
                  >
                    Inspect Supply Path
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedLookupConsumer(null)}
                    className="px-2.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-600 text-[11px]"
                  >
                    Clear
                  </button>
                </div>
              </div>
            )}

            {/* Safety Restoration ETA Notice Box */}
            <div className="bg-amber-50 border border-amber-200 p-4 rounded-xl flex items-start gap-3">
              <Clock className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
              <div className="text-xs text-amber-900 leading-relaxed">
                <strong className="text-amber-950 font-semibold">Utility Operational Safety Standard:</strong> In strict
                compliance with power utility safety protocols, estimated restoration times (ETAs) are never
                synthesized, hallucinated, or guessed. If an outage is recorded without an official field-confirmed ETA,
                the engine truthfully discloses: <em>&ldquo;Restoration time not published by field operations.&rdquo;</em>
              </div>
            </div>

            {/* Authorized Care Capabilities & Guided AI Prompts (Assistant lives in Right Panel) */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <SectionCard
                title="Customer Care Capabilities & Privacy Guardrails"
                subtitle="Strict 9-tool read-only allowlist active for this profile"
                icon={<ShieldCheck className="w-4 h-4 text-emerald-600" />}
              >
                <ul className="space-y-2 text-xs text-slate-700">
                  <li className="flex items-start gap-2">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0 mt-0.5" />
                    <span>Verify live upstream outage impact, feeder linkage, and published restoration notices.</span>
                  </li>
                  <li className="flex items-start gap-2">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0 mt-0.5" />
                    <span>Review consumer complaint dockets, connection allocation state, and locality account coverage.</span>
                  </li>
                  <li className="flex items-start gap-2">
                    <ShieldCheck className="w-3.5 h-3.5 text-brand-600 shrink-0 mt-0.5" />
                    <span>Contact phone numbers remain masked (`+91-XX...`) and GIS coordinates are omitted from Customer Care views.</span>
                  </li>
                </ul>
              </SectionCard>

              <SectionCard
                title="Conversational Quick Prompts"
                subtitle={`Click any prompt to query the right-side AI Assistant${_recentQueryCount > 0 ? ` (${_recentQueryCount} queries this session)` : ''}`}
                icon={<FileText className="w-4 h-4 text-brand-600" />}
              >
                <div className="flex flex-wrap gap-2">
                  {[
                    'Which range of consumers exist in Madhurawada?',
                    'Show open complaints in Siripuram',
                    'Trace upstream supply path for consumer CONS-VSP-0000001',
                    'Count pending pole allocation consumers across Visakhapatnam',
                  ].map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => {
                        onOpenAssistant?.();
                        onSendQuery(prompt);
                      }}
                      className="text-left text-xs px-3 py-2 rounded-lg bg-slate-50 hover:bg-brand-50 text-slate-700 hover:text-brand-800 border border-slate-200 hover:border-brand-300 transition-colors"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </SectionCard>
            </div>
          </div>
        )}

        {/* TAB 2: COMPLAINT HISTORY */}
        {activeTab === 'complaints' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto space-y-5">
            <PageHeader
              title="Customer Operational Complaint Dockets"
              description={
                complaintsTotalMatching !== null
                  ? `${complaintsTotalMatching.toLocaleString()} matching complaint docket(s) in CIS (${complaintsSyncStatus} status${complaintsLocalityFilter !== 'ALL' ? ` · ${complaintsLocalityFilter}` : ''}).`
                  : 'Synthetic complaint records correlated against active and restored outage incidents in OMS.'
              }
              actions={
                <span className="text-[11px] font-mono text-brand-700 bg-brand-50 px-3 py-1 rounded-full border border-brand-200">
                  CIS Schema · cis.complaint
                </span>
              }
            />

            {/* Complaint Summary KPIs */}
            <div className="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-4 gap-4">
              <KpiCard
                label="Displayed / Matching"
                value={(complaintsTotalMatching ?? displayedComplaints.length).toLocaleString()}
                subtitle="Dockets matching active filters"
                icon={<FileText className="w-5 h-5" />}
                tone="indigo"
              />
              <KpiCard
                label="Open / Registered"
                value={complaintsOpenCount.toLocaleString()}
                subtitle="Awaiting field correlation or triage"
                icon={<Clock className="w-5 h-5" />}
                tone="sky"
              />
              <KpiCard
                label="In Progress"
                value={complaintsInProgressCount.toLocaleString()}
                subtitle="Active investigation / field dispatch"
                icon={<AlertTriangle className="w-5 h-5" />}
                tone="amber"
              />
              <KpiCard
                label="Resolved / Closed"
                value={complaintsResolvedCount.toLocaleString()}
                subtitle="Supply confirmed restored in CIS"
                icon={<CheckCircle2 className="w-5 h-5" />}
                tone="emerald"
              />
            </div>

            {/* Complaint Filters Bar */}
            <div className="bg-white border border-slate-200 p-4 rounded-xl shadow-xs flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="font-semibold text-slate-800">Filter Complaint Dockets</div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  aria-label="Search complaint docket or consumer ID"
                  value={complaintsSearchFilter}
                  onChange={(e) => setComplaintsSearchFilter(e.target.value)}
                  placeholder="CMP / CONS ID..."
                  className="bg-slate-50 border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs text-slate-900 placeholder-slate-400 font-mono w-40 focus:outline-none focus:bg-white focus:border-brand-500"
                />
                <select
                  aria-label="Filter complaints by status"
                  value={complaintsSyncStatus}
                  onChange={(e) => setComplaintsSyncStatus(e.target.value)}
                  className="bg-slate-50 border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs text-slate-800 font-mono focus:outline-none focus:bg-white focus:border-brand-500"
                >
                  <option value="ALL">All Statuses</option>
                  <option value="OPEN">OPEN</option>
                  <option value="REGISTERED">REGISTERED</option>
                  <option value="IN_PROGRESS">IN_PROGRESS</option>
                  <option value="CLOSED">CLOSED</option>
                </select>
                <select
                  aria-label="Filter complaints by locality"
                  value={complaintsLocalityFilter}
                  onChange={(e) => setComplaintsLocalityFilter(e.target.value)}
                  className="bg-slate-50 border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs text-slate-800 font-mono focus:outline-none focus:bg-white focus:border-brand-500"
                >
                  <option value="ALL">All Localities</option>
                  <option value="Madhurawada">Madhurawada</option>
                  <option value="MVP Colony">MVP Colony</option>
                  <option value="Siripuram">Siripuram</option>
                  <option value="Waltair Uplands">Waltair Uplands</option>
                  <option value="Gajuwaka">Gajuwaka</option>
                  <option value="Kurmannapalem">Kurmannapalem</option>
                </select>
                {(complaintsSyncStatus !== 'ALL' || complaintsLocalityFilter !== 'ALL' || complaintsSearchFilter || complaintsCategoryFilter !== 'ALL') && (
                  <button
                    type="button"
                    onClick={() => {
                      setComplaintsSyncStatus('ALL');
                      setComplaintsLocalityFilter('ALL');
                      setComplaintsSearchFilter('');
                      setComplaintsCategoryFilter('ALL');
                      onSelectComplaintId?.(null);
                    }}
                    className="px-2.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-medium border border-slate-200"
                  >
                    Clear
                  </button>
                )}
              </div>
            </div>
            {complaintsError && (
              <div className="bg-amber-50 border border-amber-200 text-amber-800 px-4 py-2.5 rounded-xl text-xs">
                Notice: {complaintsError}
              </div>
            )}

            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200 font-mono text-[11px] uppercase tracking-wider">
                    <tr>
                      <th className="px-4 py-3">Docket ID</th>
                      <th className="px-4 py-3">Consumer ID</th>
                      <th className="px-4 py-3">Locality</th>
                      <th className="px-4 py-3">Category</th>
                      <th className="px-4 py-3">Description</th>
                      <th className="px-4 py-3">Registered At</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Assistant</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-mono">
                    {displayedComplaints.map((cmp) => (
                      <tr
                        key={cmp.docket_id}
                        onClick={() => {
                          onSelectComplaintId?.(cmp.docket_id);
                          onSelectConsumerId?.(cmp.consumer_id);
                          setSelectedDocketDetail(cmp);
                        }}
                        className={`hover:bg-slate-50 transition-colors cursor-pointer ${
                          selectedComplaintId === cmp.docket_id ? 'bg-brand-50/60' : ''
                        }`}
                      >
                        <td className="px-4 py-3 font-bold text-slate-900">{cmp.docket_id}</td>
                        <td className="px-4 py-3 text-brand-700 font-medium">{cmp.consumer_id}</td>
                        <td className="px-4 py-3 text-slate-700 font-sans">{cmp.locality}</td>
                        <td className="px-4 py-3 text-slate-700">
                          <span className="bg-slate-100 border border-slate-200 px-2 py-0.5 rounded text-[10px] font-medium">
                            {cmp.category}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-slate-700 font-sans max-w-xs truncate">{cmp.description}</td>
                        <td className="px-4 py-3 text-slate-500">{cmp.registered_at}</td>
                        <td className="px-4 py-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                              cmp.status === 'RESOLVED' || cmp.status === 'CLOSED'
                                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                : cmp.status === 'IN_PROGRESS'
                                ? 'bg-amber-50 text-amber-800 border-amber-200'
                                : 'bg-slate-100 text-slate-700 border-slate-200'
                            }`}
                          >
                            {cmp.status}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectComplaintId?.(cmp.docket_id);
                              onSelectConsumerId?.(cmp.consumer_id);
                              onOpenAssistant?.();
                              onSendQuery(`Inspect complaint ${cmp.docket_id} and consumer ${cmp.consumer_id} status`);
                            }}
                            className="px-2.5 py-1 rounded-lg bg-brand-50 hover:bg-brand-600 text-brand-700 hover:text-white text-[11px] font-sans font-semibold border border-brand-200 transition-colors"
                          >
                            Ask AI
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* TAB 3: CONSUMER DIRECTORY (Full Searchable & Filterable Table) */}
        {activeTab === 'connections' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto space-y-5">
            <PageHeader
              title="Consumer Directory"
              description="Searchable customer account directory with live upstream supply continuity and pole allocation states"
            />

            {/* Approved Dataset Summary Counts Bar */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <KpiCard
                label="Total Consumer Accounts"
                value={summaryTotal.toLocaleString()}
                subtitle="Total registered consumer accounts"
                icon={<Users className="w-5 h-5" />}
                tone="sky"
              />
              <KpiCard
                label="Connected / Pole Allocated"
                value={summaryConnected.toLocaleString()}
                subtitle="Physically mapped to LT distribution poles"
                icon={<CheckCircle2 className="w-5 h-5" />}
                tone="emerald"
              />
              <KpiCard
                label="Pending Pole Allocation"
                value={summaryPending.toLocaleString()}
                subtitle="Unassigned drop; not energized"
                icon={<Clock className="w-5 h-5" />}
                tone="amber"
              />
            </div>

            {/* Filter Controls Bar */}
            <div className="bg-white border border-slate-200 p-4 rounded-xl shadow-xs space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-900">Filter Consumer Directory</span>
                <button
                  onClick={() => {
                    setDirQuery('');
                    setSelectedLocality('ALL');
                    setSelectedStatus('ALL');
                    setSelectedSupplyStatus('ALL');
                    if (session.division_scope === 'ALL') setSelectedDivision('ALL');
                    setPage(1);
                  }}
                  className="flex items-center gap-1.5 px-3 py-1 bg-slate-100 hover:bg-slate-200 border border-slate-200 rounded-lg text-xs text-slate-700 font-medium transition-colors"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  <span>Reset Filters</span>
                </button>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
                {/* Search query input */}
                <div>
                  <label className="block text-[10px] font-mono uppercase text-slate-500 mb-1">Search Account</label>
                  <div className="relative">
                    <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={dirQuery}
                      onChange={(e) => {
                        setDirQuery(e.target.value);
                        setPage(1);
                      }}
                      placeholder="ID, Meter, Pole..."
                      className="w-full bg-slate-50 border border-slate-300 rounded-lg pl-9 pr-3 py-2 text-slate-900 placeholder-slate-400 focus:outline-none focus:bg-white focus:border-brand-500 font-mono text-xs"
                    />
                  </div>
                </div>

                {/* Division selector */}
                <div>
                  <label className="block text-[10px] font-mono uppercase text-slate-500 mb-1">Division</label>
                  <select
                    value={selectedDivision}
                    onChange={(e) => {
                      setSelectedDivision(e.target.value);
                      setPage(1);
                    }}
                    disabled={session.division_scope !== 'ALL'}
                    className="w-full bg-slate-50 border border-slate-300 rounded-lg px-3 py-2 text-slate-800 focus:outline-none focus:bg-white focus:border-brand-500 disabled:opacity-60"
                  >
                    {session.division_scope === 'ALL' && <option value="ALL">All Divisions (Circle-Wide)</option>}
                    <option value="VISAKHAPATNAM-CENTRAL">Visakhapatnam Central</option>
                    <option value="VISAKHAPATNAM-NORTH">Visakhapatnam North</option>
                    <option value="VISAKHAPATNAM-SOUTH">Visakhapatnam South</option>
                  </select>
                </div>

                {/* Locality selector */}
                <div>
                  <label className="block text-[10px] font-mono uppercase text-slate-500 mb-1">Locality</label>
                  <select
                    value={selectedLocality}
                    onChange={(e) => {
                      setSelectedLocality(e.target.value);
                      setPage(1);
                    }}
                    className="w-full bg-slate-50 border border-slate-300 rounded-lg px-3 py-2 text-slate-800 focus:outline-none focus:bg-white focus:border-brand-500"
                  >
                    <option value="ALL">All Localities</option>
                    <option value="Siripuram">Siripuram (Central)</option>
                    <option value="Waltair Uplands">Waltair Uplands (Central)</option>
                    <option value="Madhurawada">Madhurawada (North)</option>
                    <option value="MVP Colony">MVP Colony (North)</option>
                    <option value="Gajuwaka">Gajuwaka (South)</option>
                    <option value="Kurmannapalem">Kurmannapalem (South)</option>
                    <option value="Siripuram (Unassigned Pole)">Siripuram (Unassigned Pole)</option>
                  </select>
                </div>

                {/* Connection Status selector */}
                <div>
                  <label className="block text-[10px] font-mono uppercase text-slate-500 mb-1">Connection State</label>
                  <select
                    value={selectedStatus}
                    onChange={(e) => {
                      setSelectedStatus(e.target.value);
                      setPage(1);
                    }}
                    className="w-full bg-slate-50 border border-slate-300 rounded-lg px-3 py-2 text-slate-800 focus:outline-none focus:bg-white focus:border-brand-500"
                  >
                    <option value="ALL">All Connection States</option>
                    <option value="CONNECTED">Connected / Pole Allocated</option>
                    <option value="PENDING_POLE_ALLOCATION">Pending Pole Allocation</option>
                  </select>
                </div>

                {/* Supply Condition selector */}
                <div>
                  <label className="block text-[10px] font-mono uppercase text-slate-500 mb-1">Supply Condition</label>
                  <select
                    value={selectedSupplyStatus}
                    onChange={(e) => {
                      setSelectedSupplyStatus(e.target.value);
                      setPage(1);
                    }}
                    className="w-full bg-slate-50 border border-slate-300 rounded-lg px-3 py-2 text-slate-800 focus:outline-none focus:bg-white focus:border-brand-500"
                  >
                    <option value="ALL">All Supply Conditions</option>
                    <option value="UPSTREAM_OUTAGE_DETECTED">Upstream Outage Detected</option>
                    <option value="NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED">No Active Upstream Outage Detected</option>
                    <option value="NOT_ENERGIZED_NOT_APPLICABLE">Not Energized / Not Applicable</option>
                  </select>
                </div>
              </div>
            </div>

            {/* Error Banner */}
            {directoryError && (
              <div className="bg-rose-50 border border-rose-200 text-rose-800 px-4 py-3 rounded-xl text-xs flex items-center justify-between">
                <span>{directoryError}</span>
                <button onClick={fetchConsumers} className="underline font-medium text-rose-700 ml-2">
                  Retry
                </button>
              </div>
            )}

            {/* Results Table */}
            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200 font-mono text-[11px] uppercase tracking-wider">
                    <tr>
                      <th className="px-4 py-3">Consumer ID</th>
                      <th className="px-4 py-3">Locality &amp; Division</th>
                      <th className="px-4 py-3">Category &amp; Load</th>
                      <th className="px-4 py-3">Upstream Supply (Pole &amp; DTS)</th>
                      <th className="px-4 py-3">Connection State</th>
                      <th className="px-4 py-3">Supply Condition</th>
                      <th className="px-4 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {directoryLoading ? (
                      <tr>
                        <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                          <div className="flex items-center justify-center gap-2">
                            <RefreshCw className="w-4 h-4 animate-spin text-brand-600" />
                            <span>Loading consumer accounts from database...</span>
                          </div>
                        </td>
                      </tr>
                    ) : consumers.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                          No consumer accounts matched the current search or filters.
                        </td>
                      </tr>
                    ) : (
                      consumers.map((c) => (
                        <tr
                          key={c.customer_id}
                          className="hover:bg-slate-50 transition-colors font-mono group cursor-pointer"
                          onClick={() => handleSelectConsumer(c)}
                        >
                          {/* Consumer ID */}
                          <td className="px-4 py-3">
                            <div className="font-bold text-slate-900 flex items-center gap-1.5">
                              <span>{c.customer_id}</span>
                              {c.connection_status === 'PENDING_POLE_ALLOCATION' && (
                                <span className="text-[9px] bg-amber-50 text-amber-800 border border-amber-200 px-1.5 py-0.5 rounded font-mono">
                                  PENDING
                                </span>
                              )}
                            </div>
                            <div className="text-[11px] text-slate-500 font-sans truncate max-w-[150px]">
                              {c.customer_name}
                            </div>
                          </td>

                          {/* Locality & Division */}
                          <td className="px-4 py-3 font-sans">
                            <div className="text-slate-800 font-medium flex items-center gap-1">
                              <MapPin className="w-3 h-3 text-brand-600 shrink-0" />
                              <span>{c.locality}</span>
                            </div>
                            <div className="text-[10px] text-slate-500 font-mono">
                              {c.division_id.replace('VISAKHAPATNAM-', '')}
                            </div>
                          </td>

                          {/* Category & Load */}
                          <td className="px-4 py-3">
                            <span className="bg-slate-100 border border-slate-200 text-slate-700 px-2 py-0.5 rounded text-[10px] font-medium">
                              {c.consumer_category}
                            </span>
                            <div className="text-[11px] text-slate-500 mt-0.5">
                              {c.sanctioned_load_kw} kW · {c.phase_type || 'SINGLE_PHASE'}
                            </div>
                          </td>

                          {/* Upstream Supply */}
                          <td className="px-4 py-3 font-mono">
                            {c.pole_id ? (
                              <div>
                                <span className="text-emerald-700 font-semibold">{c.pole_id}</span>
                                <div className="text-[10px] text-slate-500">
                                  {c.transformer_id || 'Direct Tap'}
                                </div>
                              </div>
                            ) : (
                              <span className="text-amber-700 text-xs font-sans font-medium">
                                Unassigned
                              </span>
                            )}
                          </td>

                          {/* Connection State */}
                          <td className="px-4 py-3">
                            {c.connection_status === 'CONNECTED' ? (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                                Connected
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                                Pending Allocation
                              </span>
                            )}
                          </td>

                          {/* Supply Condition */}
                          <td className="px-4 py-3">
                            {c.supply_status === 'UPSTREAM_OUTAGE_DETECTED' ? (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-rose-50 text-rose-700 border border-rose-200 inline-flex items-center gap-1">
                                <AlertTriangle className="w-3 h-3 text-rose-600 shrink-0" />
                                <span>Upstream Outage</span>
                              </span>
                            ) : c.supply_status === 'NOT_ENERGIZED_NOT_APPLICABLE' ? (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-amber-50 text-amber-800 border border-amber-200 inline-flex items-center gap-1">
                                <Clock className="w-3 h-3 text-amber-600 shrink-0" />
                                <span>Not Energized / N/A</span>
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 inline-flex items-center gap-1">
                                <CheckCircle2 className="w-3 h-3 text-emerald-600 shrink-0" />
                                <span>No Active Outage</span>
                              </span>
                            )}
                          </td>

                          {/* Actions */}
                          <td className="px-4 py-3 text-right">
                            <div className="inline-flex items-center justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onSelectConsumerId?.(c.customer_id);
                                  onOpenAssistant?.();
                                  onSendQuery(`Check outage status and supply continuity for consumer ${c.customer_id}`);
                                }}
                                className="px-2.5 py-1 rounded-lg bg-brand-50 hover:bg-brand-600 text-brand-700 hover:text-white border border-brand-200 text-xs font-sans font-semibold transition-colors"
                              >
                                Ask AI
                              </button>
                              <button
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handleSelectConsumer(c);
                                }}
                                className="px-2.5 py-1 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-lg text-xs font-sans font-medium transition-colors border border-slate-200 inline-flex items-center gap-1"
                              >
                                <Eye className="w-3 h-3 text-brand-600" />
                                <span>Details</span>
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {/* Pagination Bar */}
              <div className="bg-slate-50 border-t border-slate-200 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-600 font-mono">
                <div>
                  Showing {totalConsumers > 0 ? (page - 1) * pageSize + 1 : 0} to{' '}
                  {Math.min(page * pageSize, totalConsumers)} of <strong className="text-slate-900">{totalConsumers.toLocaleString()}</strong> matching accounts ({summaryTotal.toLocaleString()} total accounts in database)
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setPage((p) => Math.max(p - 1, 1))}
                    disabled={page <= 1}
                    className="p-1.5 rounded-lg bg-white border border-slate-300 text-slate-700 hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </button>
                  <span className="px-2">
                    Page {page} of {totalPages}
                  </span>
                  <button
                    onClick={() => setPage((p) => Math.min(p + 1, totalPages))}
                    disabled={page >= totalPages}
                    className="p-1.5 rounded-lg bg-white border border-slate-300 text-slate-700 hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    <ChevronRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            </div>

            {/* Operational Telemetry Clarification Notice */}
            <div className="p-3.5 bg-white border border-slate-200 rounded-xl text-[11px] text-slate-600 flex items-start gap-2.5 leading-relaxed">
              <Info className="w-4 h-4 text-slate-400 shrink-0 mt-0.5" />
              <span>
                <strong className="text-slate-800">Operational Telemetry Standard:</strong> Supply condition reflects upstream electrical supply continuity derived from physical hierarchy and active OMS records. Because live smart-meter voltage telemetry is not deployed, premise energization is never asserted as independently verified.
              </span>
            </div>
          </div>
        )}

        {/* TAB 4: UPSTREAM SUPPLY PATH EXPLORER */}
        {activeTab === 'supplypath' && (
          <div className="p-5 lg:p-6 max-w-[1640px] mx-auto space-y-4">
            <div className="bg-white border border-slate-200 p-4 rounded-xl text-xs text-slate-700 shadow-xs flex items-start gap-3">
              <Zap className="w-4 h-4 text-brand-600 shrink-0 mt-0.5" />
              <div>
                <strong className="text-slate-900">Customer Supply Path Continuity:</strong> Trace the complete
                upstream power delivery hierarchy from any consumer premise meter to its service tap-off pole,
                distribution transformer, 11 kV primary feeder, and 33/11 kV substation.
              </div>
            </div>
            <TopologyExplorer
              initialCustomerId={selectedConsumerId || 'CONS-VSP-0000001'}
              disableAutoFetch={true}
              syncDirective={topologySync}
              onSyncOutcome={onTopologySyncOutcome}
              activeWorkspaceTab="supplypath"
              onSnapshotChange={onSnapshotChange}
              onQueryOutage={(target) => {
                onOpenAssistant?.();
                const q = /^CONS-/i.test(target.trim())
                  ? `What is the current outage status for consumer ${target.trim()}?`
                  : target;
                onSendQuery(q);
              }}
            />
          </div>
        )}
      </main>

      {/* COMPLAINT DOCKET SLIDE-OVER DETAIL DRAWER */}
      <DetailDrawer
        isOpen={Boolean(selectedDocketDetail)}
        onClose={() => setSelectedDocketDetail(null)}
        title={selectedDocketDetail?.docket_id || 'Complaint Docket'}
        subtitle={
          selectedDocketDetail
            ? `${selectedDocketDetail.consumer_id} · ${selectedDocketDetail.locality}`
            : undefined
        }
        footer={
          selectedDocketDetail ? (
            <div className="flex items-center justify-between gap-2 w-full">
              <button
                type="button"
                onClick={() => {
                  const docket = selectedDocketDetail;
                  setSelectedDocketDetail(null);
                  onSelectComplaintId?.(docket.docket_id);
                  onSelectConsumerId?.(docket.consumer_id);
                  onOpenAssistant?.();
                  onSendQuery(`Inspect complaint ${docket.docket_id} and consumer ${docket.consumer_id} status`);
                }}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold shadow-xs"
              >
                <span>Investigate in AI Assistant</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setSelectedDocketDetail(null)}
                className="px-4 py-2 rounded-lg bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 text-xs font-medium"
              >
                Close
              </button>
            </div>
          ) : undefined
        }
      >
        {selectedDocketDetail && (
          <div className="space-y-4 text-xs">
            <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-slate-500 font-mono text-[11px] uppercase">Status</span>
                <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-white border border-slate-300 text-slate-800">
                  {selectedDocketDetail.status}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-500 font-mono text-[11px] uppercase">Category</span>
                <span className="font-mono font-semibold text-slate-900">{selectedDocketDetail.category}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-500 font-mono text-[11px] uppercase">Registered</span>
                <span className="font-mono text-slate-700">{selectedDocketDetail.registered_at}</span>
              </div>
              {selectedDocketDetail.resolved_at && (
                <div className="flex items-center justify-between">
                  <span className="text-slate-500 font-mono text-[11px] uppercase">Resolved</span>
                  <span className="font-mono text-emerald-700">{selectedDocketDetail.resolved_at}</span>
                </div>
              )}
            </div>
            <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-1.5">
              <div className="text-[11px] font-mono uppercase text-slate-500">Customer Description</div>
              <p className="text-slate-800 leading-relaxed">{selectedDocketDetail.description}</p>
            </div>
          </div>
        )}
      </DetailDrawer>

      {/* ACCOUNT DETAIL MODAL / DRAWER */}
      {selectedConsumer && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={selectedConsumer.customer_id}
          className="fixed inset-0 z-[2000] flex items-center justify-center p-4 bg-slate-950/50 backdrop-blur-xs"
        >
          <div className="bg-white border border-slate-200 rounded-2xl w-full max-w-2xl max-h-[90vh] flex flex-col shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-200">
            {/* Modal Header */}
            <div className="px-6 py-4 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-xl bg-brand-50 border border-brand-200 flex items-center justify-center text-brand-600">
                  <Users className="w-4 h-4" />
                </div>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="font-bold text-slate-900 text-base font-mono">{selectedConsumer.customer_id}</h3>
                    <span
                      className={`text-[10px] font-mono px-2 py-0.5 rounded-full font-bold border ${
                        selectedConsumer.connection_status === 'CONNECTED'
                          ? 'bg-blue-50 text-blue-700 border-blue-200'
                          : 'bg-amber-50 text-amber-800 border-amber-200'
                      }`}
                    >
                      {selectedConsumer.connection_status === 'CONNECTED' ? 'CONNECTED / POLE ALLOCATED' : 'PENDING POLE ALLOCATION'}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600">{selectedConsumer.customer_name} · {selectedConsumer.locality}</p>
                </div>
              </div>
              <button
                onClick={() => setSelectedConsumer(null)}
                className="text-slate-400 hover:text-slate-700 p-1.5 rounded-lg hover:bg-slate-200/60 transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="flex-1 overflow-y-auto p-6 space-y-5 text-xs bg-white">
              {/* Independent Connection vs Supply State Cards */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5 space-y-1.5">
                  <span className="text-slate-500 text-[10px] uppercase font-mono tracking-wider block">
                    Connection State
                  </span>
                  <div>
                    {selectedConsumer.connection_status === 'CONNECTED' ? (
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-blue-50 text-blue-700 border border-blue-200">
                        Connected / Pole Allocated
                      </span>
                    ) : (
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-800 border border-amber-200">
                        Pending Pole Allocation
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-600 mt-1">
                    {selectedConsumer.pole_id
                      ? `Mapped to physical LT distribution pole ${selectedConsumer.pole_id}.`
                      : 'Unassigned pole. Connection drop installation is pending.'}
                  </p>
                </div>

                <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5 space-y-1.5">
                  <span className="text-slate-500 text-[10px] uppercase font-mono tracking-wider block">
                    Upstream Supply Condition
                  </span>
                  <div>
                    {selectedConsumer.supply_status === 'UPSTREAM_OUTAGE_DETECTED' ? (
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 inline-flex items-center gap-1">
                        <AlertTriangle className="w-3.5 h-3.5 text-rose-600" />
                        <span>Upstream Outage Detected</span>
                      </span>
                    ) : selectedConsumer.supply_status === 'NOT_ENERGIZED_NOT_APPLICABLE' ? (
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-amber-50 text-amber-800 border border-amber-200 inline-flex items-center gap-1">
                        <Clock className="w-3.5 h-3.5 text-amber-600" />
                        <span>Not Energized / Not Applicable</span>
                      </span>
                    ) : (
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 inline-flex items-center gap-1">
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                        <span>No Active Upstream Outage Detected</span>
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-600 mt-1">
                    {selectedConsumer.supply_status === 'UPSTREAM_OUTAGE_DETECTED'
                      ? `Active outage logged on upstream transformer/feeder (${selectedConsumer.active_outage_id}).`
                      : selectedConsumer.supply_status === 'NOT_ENERGIZED_NOT_APPLICABLE'
                      ? 'No pole assigned; premise is not energized.'
                      : 'No active outages recorded on upstream feeder or DTS in OMS.'}
                  </p>
                </div>
              </div>

              {/* Account Information Card */}
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-3">
                <h4 className="font-semibold uppercase text-[11px] tracking-wider text-slate-500">
                  Account Profile &amp; PII Minimization
                </h4>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <span className="text-slate-500 text-[11px]">Tariff Category:</span>
                    <div className="text-slate-900 font-medium">{selectedConsumer.consumer_category}</div>
                  </div>
                  <div>
                    <span className="text-slate-500 text-[11px]">Sanctioned Load:</span>
                    <div className="text-slate-900 font-medium">{selectedConsumer.sanctioned_load_kw} kW</div>
                  </div>
                  <div>
                    <span className="text-slate-500 text-[11px]">Masked Contact:</span>
                    <div className="text-slate-900 font-mono flex items-center gap-1">
                      <Phone className="w-3 h-3 text-slate-400" />
                      <span>{maskPhone(selectedConsumer.contact_phone_mask)}</span>
                    </div>
                  </div>
                  <div>
                    <span className="text-slate-500 text-[11px]">Customer Account Record Status:</span>
                    <div className="text-emerald-700 font-semibold">{selectedConsumer.account_status}</div>
                  </div>
                </div>
                <div className="pt-2 border-t border-slate-200">
                  <span className="text-slate-500 text-[11px]">Premise Address:</span>
                  <div className="text-slate-800 flex items-start gap-1 mt-0.5">
                    <Home className="w-3.5 h-3.5 text-slate-400 shrink-0 mt-0.5" />
                    <span>{selectedConsumer.billing_address}</span>
                  </div>
                </div>
              </div>

              {/* Upstream Hierarchy Trace */}
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-3">
                <h4 className="font-semibold uppercase text-[11px] tracking-wider text-slate-500">
                  Upstream Supply Path Continuity
                </h4>
                {selectedConsumer.pole_id ? (
                  <div className="space-y-2">
                    <div className="flex items-center gap-2.5 p-2.5 bg-white border border-slate-200 rounded-lg">
                      <Building className="w-4 h-4 text-purple-600 shrink-0" />
                      <div className="flex-1">
                        <span className="text-[10px] text-slate-500">33/11 kV Substation:</span>
                        <div className="font-mono text-slate-900 font-semibold">
                          {selectedConsumer.substation_id || 'SUB-VSP-001 (Siripuram 33/11kV)'}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 p-2.5 bg-white border border-slate-200 rounded-lg">
                      <Zap className="w-4 h-4 text-blue-600 shrink-0" />
                      <div className="flex-1">
                        <span className="text-[10px] text-slate-500">11 kV Primary Feeder:</span>
                        <div className="font-mono text-slate-900 font-semibold">
                          {selectedConsumer.feeder_id || 'FDR-VSP-001 (Siripuram Feeder)'}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 p-2.5 bg-white border border-slate-200 rounded-lg">
                      <Zap className="w-4 h-4 text-amber-600 shrink-0" />
                      <div className="flex-1">
                        <span className="text-[10px] text-slate-500">Distribution Transformer (DTS):</span>
                        <div className="font-mono text-slate-900 font-semibold">
                          {selectedConsumer.transformer_id || 'DTS-VSP-0001'}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 p-2.5 bg-white border border-slate-200 rounded-lg">
                      <MapPin className="w-4 h-4 text-emerald-600 shrink-0" />
                      <div className="flex-1">
                        <span className="text-[10px] text-slate-500">LT Service Tap Pole:</span>
                        <div className="font-mono text-slate-900 font-semibold">
                          {selectedConsumer.pole_id} ({selectedConsumer.pole_type || 'CONCRETE_PSCC'})
                        </div>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-amber-900 leading-relaxed">
                    <div className="flex items-center gap-2 font-semibold text-amber-950 mb-1">
                      <AlertTriangle className="w-4 h-4 text-amber-600" />
                      <span>Pending Service Drop Allocation — Not Energized</span>
                    </div>
                    <p className="text-[11px]">
                      This account (<code className="font-mono">{selectedConsumer.customer_id}</code>) has requested connection in{' '}
                      <strong>{selectedConsumer.locality}</strong> but does not yet have an assigned LT distribution pole.
                      Its supply state is <strong>Not Energized / Not Applicable</strong>.
                    </p>
                  </div>
                )}
              </div>

              {/* Safety Restoration ETA Notice */}
              <div className="bg-amber-50 border border-amber-200 p-3 rounded-xl flex items-start gap-2.5">
                <Clock className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div className="text-[11px] text-amber-900 leading-relaxed">
                  <strong className="text-amber-950">Operational Safety Protocol:</strong> Estimated restoration
                  times are never synthesized or fabricated if absent from OMS. If field operations have not published a
                  re-energization time, no ETA will be displayed.
                </div>
              </div>

              {/* CIS Complaints History */}
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h4 className="font-semibold uppercase text-[11px] tracking-wider text-slate-500">
                    Registered Complaint Dockets (CIS Schema)
                  </h4>
                  <span className="text-[10px] font-mono text-brand-700 font-semibold">
                    {consumerComplaints.length} Records
                  </span>
                </div>

                {complaintsLoading ? (
                  <div className="text-center py-4 text-slate-500 flex items-center justify-center gap-2">
                    <RefreshCw className="w-3.5 h-3.5 animate-spin text-brand-600" />
                    <span>Loading complaint history...</span>
                  </div>
                ) : consumerComplaints.length === 0 ? (
                  <div className="text-slate-500 text-center py-3 italic">
                    No complaint dockets recorded for this consumer account.
                  </div>
                ) : (
                  <div className="space-y-2">
                    {consumerComplaints.map((cmp) => (
                      <div
                        key={cmp.complaint_id}
                        className="bg-white border border-slate-200 p-3 rounded-lg flex items-start justify-between gap-3"
                      >
                        <div>
                          <div className="flex items-center gap-2 mb-1">
                            <span className="font-mono font-bold text-slate-900 text-[11px]">{cmp.complaint_id}</span>
                            <span className="bg-slate-100 border border-slate-200 text-slate-700 px-1.5 py-0.5 rounded text-[10px]">
                              {cmp.category}
                            </span>
                            {cmp.related_outage_id && (
                              <span className="text-rose-700 text-[10px] font-mono">
                                Rel Outage: {cmp.related_outage_id}
                              </span>
                            )}
                          </div>
                          <p className="text-slate-700 text-[11px] font-sans">{cmp.complaint_text}</p>
                          <span className="text-[10px] text-slate-500 mt-1 block">
                            Logged: {new Date(cmp.complaint_created_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
                          </span>
                        </div>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold shrink-0 border ${
                            cmp.status === 'RESOLVED'
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              : 'bg-amber-50 text-amber-800 border-amber-200'
                          }`}
                        >
                          {cmp.status}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Modal Footer */}
            <div className="px-6 py-3.5 border-t border-slate-200 bg-slate-50 flex items-center justify-between">
              <button
                onClick={() => {
                  const id = selectedConsumer.customer_id;
                  onSelectConsumerId?.(id);
                  setSelectedConsumer(null);
                  // Keep user in-place on Consumer Directory & open the universal AI assistant drawer
                  onOpenAssistant?.();
                  onSendQuery(`What is the current outage status for consumer ${id}?`);
                }}
                className="flex items-center gap-1.5 bg-brand-600 hover:bg-brand-700 text-white font-semibold text-xs px-4 py-2 rounded-lg transition-all shadow-xs"
              >
                <span>Verify Outage in Assistant</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={() => setSelectedConsumer(null)}
                className="bg-white hover:bg-slate-100 text-slate-700 text-xs font-medium px-4 py-2 rounded-lg transition-colors border border-slate-300"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Slide-over Evidence Drawer */}
      <EvidenceDrawer
        isOpen={isEvidenceOpen}
        onClose={onCloseEvidence}
        queryResponse={selectedResponse}
        userRole={session.user_role}
      />
    </div>
  );
};
