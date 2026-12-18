import React, { useState, useEffect, useRef } from 'react';
import {
  Layers,
  ChevronRight,
  ChevronDown,
  Building,
  Zap,
  Box,
  MapPin,
  Home,
  User,
  AlertOctagon,
  CheckCircle2,
  Search,
  RefreshCw,
  Download,
  HelpCircle,
  Eye,
  Code2,
  AlertTriangle,
  Radio,
  Compass,
} from 'lucide-react';
import { api } from '../services/api';
import {
  ConsumerUpstreamHierarchyResponse,
  FeederDownstreamTreeResponse,
  TransformerHierarchyResponse,
  SubstationDownstreamTreeResponse,
} from '../types/network';
import { WorkspaceSnapshot } from '../types/gateway';

export interface TopologySyncOutcome {
  version: number;
  ok: boolean;
  mode: 'consumer' | 'substation' | 'feeder' | 'transformer';
  expectedId: string;
  loadedId: string | null;
  reason?: string;
}

interface TopologyExplorerProps {
  initialCustomerId?: string;
  authorizedDefaultSubstation?: string;
  onSelectOnMap?: (assetType: string, assetId: string) => void;
  onQueryOutage?: (customerId: string) => void;
  /** When true, suppresses the auto-fetch on mount and shows an access-restricted notice instead of infrastructure data */
  disableAutoFetch?: boolean;
  syncDirective?: {
    version: number;
    id: string;
    mode: 'consumer' | 'substation' | 'feeder' | 'transformer';
  } | null;
  onSyncOutcome?: (outcome: TopologySyncOutcome) => void;
  activeWorkspaceTab?: string;
  onSnapshotChange?: (snap: WorkspaceSnapshot) => void;
}

export const TopologyExplorer: React.FC<TopologyExplorerProps> = ({
  initialCustomerId = 'CONS-VSP-0000001',
  authorizedDefaultSubstation = 'SUB-VSP-001',
  onSelectOnMap,
  onQueryOutage,
  disableAutoFetch = false,
  syncDirective,
  onSyncOutcome,
  activeWorkspaceTab = 'topology',
  onSnapshotChange,
}) => {
  const [searchId, setSearchId] = useState(initialCustomerId);
  const [activeTab, setActiveTab] = useState<'consumer' | 'substation' | 'feeder' | 'transformer'>('consumer');
  const [viewMode, setViewMode] = useState<'simple' | 'technical'>('simple');
  const [consumerHierarchy, setConsumerHierarchy] = useState<ConsumerUpstreamHierarchyResponse | null>(null);
  const [substationTree, setSubstationTree] = useState<SubstationDownstreamTreeResponse | null>(null);
  const [feederTree, setFeederTree] = useState<FeederDownstreamTreeResponse | null>(null);
  const [transformerHierarchy, setTransformerHierarchy] = useState<TransformerHierarchyResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [treeSearchFilter, setTreeSearchFilter] = useState('');
  const requestSeqRef = useRef(0);
  const skipNextAutoFetchRef = useRef(false);
  const hasMountedAutoFetchRef = useRef(false);

  const [expandedNodes, setExpandedNodes] = useState<Record<string, boolean>>({
    'SUB-VSP-001': true,
    'FDR-VSP-001': true,
    'DTS-VSP-0001': true,
  });

  const toggleNode = (id: string) => {
    setExpandedNodes((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const exportTopologyCsv = () => {
    const escapeCsv = (val: any) => {
      if (val === null || val === undefined) return '""';
      const s = String(val).replace(/"/g, '""');
      return `"${s}"`;
    };

    if (activeTab === 'consumer' && consumerHierarchy) {
      const headers = ['Hierarchy Level', 'Stage #', 'Asset / Entity ID', 'Name / Tag Code', 'Division', 'Status', 'Technical Rating', 'Last Updated'];
      const rows = [
        ['Substation', '1', consumerHierarchy.substation?.substation_id || '', consumerHierarchy.substation?.substation_name || 'Missing', consumerHierarchy.substation?.division_id || '', consumerHierarchy.substation?.status || '', `${consumerHierarchy.substation?.voltage_kv ?? ''} kV`, consumerHierarchy.substation?.source_updated_at || ''],
        ['Feeder', '2', consumerHierarchy.feeder?.feeder_id || '', consumerHierarchy.feeder?.feeder_name || 'Missing', consumerHierarchy.feeder?.division_id || '', consumerHierarchy.feeder?.status || '', `${consumerHierarchy.feeder?.operating_voltage_kv ?? ''} kV`, consumerHierarchy.feeder?.source_updated_at || ''],
        ['Distribution Transformer', '3', consumerHierarchy.transformer?.transformer_id || '', consumerHierarchy.transformer?.transformer_code || 'Missing', consumerHierarchy.transformer?.division_id || '', consumerHierarchy.transformer?.status || '', `${consumerHierarchy.transformer?.capacity_kva ?? ''} kVA`, consumerHierarchy.transformer?.source_updated_at || ''],
        ['Distribution Pole', '4', consumerHierarchy.pole?.pole_id || '', consumerHierarchy.pole?.pole_code || 'Pending', consumerHierarchy.pole?.division_id || '', consumerHierarchy.pole?.status || '', consumerHierarchy.pole?.pole_type || '', consumerHierarchy.pole?.source_updated_at || ''],
        ['Service Connection', '5', consumerHierarchy.service_connection?.connection_id || '', consumerHierarchy.service_connection?.meter_number || 'Pending', consumerHierarchy.service_connection?.division_id || '', consumerHierarchy.service_connection?.connection_status || '', consumerHierarchy.service_connection?.phase_type || '', consumerHierarchy.service_connection?.source_updated_at || ''],
        ['Consumer Delivery Point', '6', consumerHierarchy.consumer?.customer_id || '', consumerHierarchy.consumer?.customer_name || '', consumerHierarchy.consumer?.division_id || '', consumerHierarchy.consumer?.account_status || '', `${consumerHierarchy.consumer?.sanctioned_load_kw ?? ''} kW`, consumerHierarchy.consumer?.source_updated_at || ''],
      ];
      const csv = [headers.map(escapeCsv).join(','), ...rows.map((r) => r.map(escapeCsv).join(','))].join('\r\n');
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `upstream_supply_source_${consumerHierarchy.customer_id}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } else if (activeTab === 'substation' && substationTree) {
      const headers = ['Substation ID', 'Substation Name', 'Feeder ID', 'Feeder Name', 'Transformer ID', 'Transformer Code', 'Capacity kVA', 'Poles Count', 'Consumers Count'];
      const rows: string[][] = [];
      substationTree.feeders.forEach((f) => {
        f.transformers.forEach((t) => {
          rows.push([
            substationTree.substation.substation_id,
            substationTree.substation.substation_name,
            f.feeder.feeder_id,
            f.feeder.feeder_name,
            t.transformer.transformer_id,
            t.transformer.transformer_code,
            String(t.transformer.capacity_kva || ''),
            String(t.total_pole_count || ''),
            String(t.total_consumer_count || ''),
          ]);
        });
      });
      const csv = [headers.map(escapeCsv).join(','), ...rows.map((r) => r.map(escapeCsv).join(','))].join('\r\n');
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `downstream_connected_customers_${substationTree.substation.substation_id}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }
  };

  const clearAllHierarchyStates = () => {
    setConsumerHierarchy(null);
    setSubstationTree(null);
    setFeederTree(null);
    setTransformerHierarchy(null);
  };

  interface FetchOutcome {
    ok: boolean;
    loadedId: string | null;
    aliases?: string[];
    error?: string;
    stale?: boolean;
  }

  const fetchConsumerHierarchy = async (cid: string): Promise<FetchOutcome> => {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    clearAllHierarchyStates();
    try {
      const res = await api.getConsumerHierarchy(cid);
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      setConsumerHierarchy(res);
      const loaded = res?.customer_id || res?.consumer?.customer_id || null;
      return { ok: Boolean(loaded), loadedId: loaded };
    } catch (err: any) {
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      const msg = err?.message || `Failed to resolve supply source for ${cid}`;
      setError(msg);
      return { ok: false, loadedId: null, error: msg };
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  };

  const fetchSubstationTree = async (sid: string): Promise<FetchOutcome> => {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    clearAllHierarchyStates();
    try {
      const res = await api.getSubstationDownstreamTree(sid);
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      setSubstationTree(res);
      const loaded = res?.substation?.substation_id || null;
      return { ok: Boolean(loaded), loadedId: loaded };
    } catch (err: any) {
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      const msg = err?.message || `Failed to resolve downstream tree for ${sid}`;
      setError(msg);
      return { ok: false, loadedId: null, error: msg };
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  };

  const fetchFeederTree = async (fid: string): Promise<FetchOutcome> => {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    clearAllHierarchyStates();
    try {
      const res = await api.getFeederDownstreamTree(fid);
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      setFeederTree(res);
      const loaded = res?.feeder?.feeder_id || null;
      return { ok: Boolean(loaded), loadedId: loaded };
    } catch (err: any) {
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      const msg = err?.message || `Failed to resolve downstream tree for feeder ${fid}`;
      setError(msg);
      return { ok: false, loadedId: null, error: msg };
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  };

  const fetchTransformerHierarchy = async (tid: string): Promise<FetchOutcome> => {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    clearAllHierarchyStates();
    try {
      const res = await api.getTransformerHierarchy(tid);
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      setTransformerHierarchy(res);
      const loaded = res?.transformer?.transformer_id || res?.transformer?.transformer_code || null;
      const aliases = [res?.transformer?.transformer_id, res?.transformer?.transformer_code].filter(
        (v): v is string => Boolean(v)
      );
      return { ok: Boolean(loaded), loadedId: loaded, aliases };
    } catch (err: any) {
      if (seq !== requestSeqRef.current) {
        return { ok: false, loadedId: null, stale: true };
      }
      const msg = err?.message || `Failed to resolve hierarchy for transformer ${tid}`;
      setError(msg);
      return { ok: false, loadedId: null, error: msg };
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  };

  const inferModeFromId = (rawId: string, fallback: 'consumer' | 'substation' | 'feeder' | 'transformer') => {
    const up = rawId.trim().toUpperCase();
    if (up.startsWith('FDR-')) return 'feeder';
    if (up.startsWith('DTS-') || up.startsWith('TR-')) return 'transformer';
    if (up.startsWith('SUB-')) return 'substation';
    if (up.startsWith('CONS-')) return 'consumer';
    return fallback;
  };

  const fetchByMode = (mode: 'consumer' | 'substation' | 'feeder' | 'transformer', targetId: string) => {
    if (mode === 'consumer') return fetchConsumerHierarchy(targetId);
    if (mode === 'feeder') return fetchFeederTree(targetId);
    if (mode === 'transformer') return fetchTransformerHierarchy(targetId);
    return fetchSubstationTree(targetId);
  };

  useEffect(() => {
    if (!hasMountedAutoFetchRef.current) {
      hasMountedAutoFetchRef.current = true;
      if (syncDirective?.version && syncDirective.id && (!disableAutoFetch || syncDirective.mode === 'consumer')) {
        return;
      }
    }
    if (skipNextAutoFetchRef.current) {
      skipNextAutoFetchRef.current = false;
      return;
    }
    if (disableAutoFetch) return;
    if (activeTab === 'consumer') {
      const targetId = searchId.trim();
      if (!targetId) {
        clearAllHierarchyStates();
        setError(null);
        return;
      }
      fetchConsumerHierarchy(targetId);
    } else if (activeTab === 'substation') {
      const targetSub = (searchId.trim() && searchId.trim().toUpperCase().startsWith('SUB-'))
        ? searchId.trim()
        : authorizedDefaultSubstation;
      if (!targetSub) {
        clearAllHierarchyStates();
        setError(null);
        return;
      }
      fetchSubstationTree(targetSub);
    } else if (activeTab === 'feeder') {
      const targetFdr = searchId.trim().toUpperCase().startsWith('FDR-') ? searchId.trim() : '';
      if (targetFdr) fetchFeederTree(targetFdr);
    } else if (activeTab === 'transformer') {
      const up = searchId.trim().toUpperCase();
      if (up.startsWith('DTS-') || up.startsWith('TR-')) fetchTransformerHierarchy(searchId.trim());
    }
  }, [activeTab, disableAutoFetch, authorizedDefaultSubstation]);

  useEffect(() => {
    if (!syncDirective || !syncDirective.version || !syncDirective.id) return;
    const { version, id, mode } = syncDirective;
    const resolvedMode = inferModeFromId(id, mode);
    if (disableAutoFetch && resolvedMode !== 'consumer') {
      onSyncOutcome?.({
        version,
        ok: false,
        mode: resolvedMode,
        expectedId: id,
        loadedId: null,
        reason: 'Infrastructure topology view is restricted for this role.',
      });
      return;
    }
    if (resolvedMode !== activeTab) {
      skipNextAutoFetchRef.current = true;
    }
    setSearchId(id);
    setActiveTab(resolvedMode);
    let cancelled = false;
    fetchByMode(resolvedMode, id).then((outcome) => {
      if (cancelled || outcome.stale) return;
      const normExpected = id.trim().toUpperCase();
      const normLoaded = (outcome.loadedId || '').trim().toUpperCase();
      const matched =
        outcome.ok &&
        Boolean(normLoaded) &&
        (normLoaded === normExpected ||
          (outcome.aliases || []).some((a) => a.trim().toUpperCase() === normExpected));
      onSyncOutcome?.({
        version,
        ok: matched,
        mode: resolvedMode,
        expectedId: id,
        loadedId: outcome.loadedId,
        reason: matched
          ? undefined
          : outcome.error ||
            (outcome.loadedId
              ? `Loaded entity (${outcome.loadedId}) does not match expected (${id}).`
              : `Failed to load ${id} into Topology Explorer.`),
      });
    });
    return () => {
      cancelled = true;
    };
  }, [syncDirective?.version]);

  useEffect(() => {
    let loadedId: string | null = null;
    let loadedType: string | null = null;
    let topoStatus: string | null = null;
    let topoCounts: Record<string, any> | null = null;

    if (activeTab === 'consumer' && consumerHierarchy) {
      loadedId = consumerHierarchy.customer_id;
      loadedType = 'consumer';
      topoStatus = consumerHierarchy.topology_status;
      topoCounts = {
        substation_id: consumerHierarchy.substation?.substation_id,
        feeder_id: consumerHierarchy.feeder?.feeder_id,
        transformer_id: consumerHierarchy.transformer?.transformer_code || consumerHierarchy.transformer?.transformer_id,
        pole_id: consumerHierarchy.pole?.pole_code || consumerHierarchy.pole?.pole_id,
      };
    } else if (activeTab === 'substation' && substationTree) {
      loadedId = substationTree.substation.substation_id;
      loadedType = 'substation';
      topoCounts = {
        feeders: substationTree.total_feeders,
        transformers: substationTree.total_transformers,
        poles: substationTree.total_poles,
        consumers: substationTree.total_consumers,
      };
    } else if (activeTab === 'feeder' && feederTree) {
      loadedId = feederTree.feeder.feeder_id;
      loadedType = 'feeder';
      topoCounts = {
        transformers: feederTree.total_transformers,
        poles: feederTree.total_poles,
        consumers: feederTree.total_consumers,
      };
    } else if (activeTab === 'transformer' && transformerHierarchy) {
      loadedId = transformerHierarchy.transformer.transformer_code || transformerHierarchy.transformer.transformer_id;
      loadedType = 'transformer';
      topoCounts = {
        poles: transformerHierarchy.total_poles,
        consumers: transformerHierarchy.total_consumers,
      };
    }

    onSnapshotChange?.({
      active_tab: activeWorkspaceTab,
      topology_mode: activeTab,
      view_mode: viewMode,
      search_id: searchId,
      loading,
      error,
      loaded_entity_id: loadedId,
      loaded_entity_type: loadedType,
      topology_status: topoStatus,
      topology_counts: topoCounts,
    });
  }, [
    activeWorkspaceTab,
    activeTab,
    viewMode,
    searchId,
    loading,
    error,
    consumerHierarchy,
    substationTree,
    feederTree,
    transformerHierarchy,
    onSnapshotChange,
  ]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchId.trim()) return;
    const raw = searchId.trim();
    const resolvedMode = inferModeFromId(raw, activeTab);
    if (resolvedMode !== activeTab) {
      setActiveTab(resolvedMode);
    }
    fetchByMode(resolvedMode, raw);
  };

  return (
    <div className="flex flex-col bg-white border border-slate-200 rounded-2xl shadow-sm text-slate-900 overflow-hidden">
      {/* Access restriction banner — shown when viewing restricted infrastructure tabs */}
      {disableAutoFetch && activeTab !== 'consumer' && (
        <div className="m-4 p-4 bg-amber-50 border border-amber-200 rounded-xl flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div className="text-xs text-amber-900 leading-relaxed">
            <strong className="text-amber-950">Access Restricted:</strong> Infrastructure network topology
            (substation → feeder → transformer hierarchy) is not available for the Customer Service role.
            Use the <strong>Customer Lookup</strong> tab to verify consumer supply status or ask the assistant
            about a specific consumer account outage.
          </div>
        </div>
      )}
      {/* Explorer Top Toolbar */}
      <div className="bg-white border-b border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4 shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-brand-50 border border-brand-200 flex items-center justify-center text-brand-600">
            <Layers className="w-5 h-5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-slate-900">Electrical Distribution Network Topology</h2>
              <span className="text-[11px] bg-amber-50 text-amber-800 font-mono font-semibold px-2.5 py-0.5 rounded-full border border-amber-200">
                Phase 1 Read-Only
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              <strong className="text-slate-700">How does electricity reach this customer?</strong> Tracing physical supply path from primary substations to consumer revenue meters (typical nominal reference levels: 33 kV → 11 kV → 415/240 V).
            </p>
          </div>
        </div>

        {/* Search Mode Toggle & Input */}
        <div className="flex items-center gap-2.5 flex-wrap">
          <div className="bg-slate-100 border border-slate-200 p-1 rounded-xl flex flex-wrap items-center gap-1 text-xs">
            <button
              onClick={() => {
                setActiveTab('consumer');
                setSearchId(initialCustomerId);
              }}
              className={`px-3 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                activeTab === 'consumer'
                  ? 'bg-brand-600 text-white shadow-xs'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-white'
              }`}
              title="Trace Supply Source (Consumer Upstream): Trace power flow backwards from customer meter to origin substation"
            >
              <Radio className="w-3.5 h-3.5" />
              <span>Trace Supply Source</span>
            </button>
            <button
              onClick={() => {
                setActiveTab('substation');
                setSearchId(authorizedDefaultSubstation);
              }}
              className={`px-3 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                activeTab === 'substation'
                  ? 'bg-brand-600 text-white shadow-xs'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-white'
              }`}
              title="Explore Connected Customers (Substation Downstream): Follow power distribution forward from substation to all consumers"
            >
              <Compass className="w-3.5 h-3.5" />
              <span>Explore Connected Customers</span>
            </button>
            {!disableAutoFetch && (
              <>
                <button
                  onClick={() => {
                    setActiveTab('feeder');
                  }}
                  className={`px-2.5 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                    activeTab === 'feeder'
                      ? 'bg-brand-600 text-white shadow-xs'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-white'
                  }`}
                  title="Inspect 11 kV Feeder Downstream Tree"
                >
                  <Zap className="w-3.5 h-3.5" />
                  <span>Feeder</span>
                </button>
                <button
                  onClick={() => {
                    setActiveTab('transformer');
                  }}
                  className={`px-2.5 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                    activeTab === 'transformer'
                      ? 'bg-brand-600 text-white shadow-xs'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-white'
                  }`}
                  title="Inspect Distribution Transformer Hierarchy"
                >
                  <Box className="w-3.5 h-3.5" />
                  <span>Transformer</span>
                </button>
              </>
            )}
          </div>

          {/* Simple vs Technical View Toggle */}
          <div className="bg-slate-100 border border-slate-200 p-1 rounded-xl flex items-center gap-1 text-xs">
            <button
              type="button"
              onClick={() => setViewMode('simple')}
              className={`px-2.5 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                viewMode === 'simple'
                  ? 'bg-white text-brand-700 shadow-xs border border-[#d7e1e7]'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
              title="Simple View: Explains the electrical supply path in everyday language with friendly component descriptions"
            >
              <Eye className="w-3.5 h-3.5" />
              <span>Simple View</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('technical')}
              className={`px-2.5 py-1.5 rounded-lg font-semibold transition-all flex items-center gap-1.5 ${
                viewMode === 'technical'
                  ? 'bg-white text-brand-700 shadow-xs border border-[#d7e1e7]'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
              title="Technical View: Shows exact engineering attributes, database identifiers, coordinates, and impedance ratings"
            >
              <Code2 className="w-3.5 h-3.5" />
              <span>Technical View</span>
            </button>
          </div>

          {/* Search Form */}
          <form onSubmit={handleSearchSubmit} className="flex items-center gap-1.5">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                data-testid="topology-search-input"
                value={searchId}
                onChange={(e) => setSearchId(e.target.value)}
                placeholder={activeTab === 'consumer' ? 'CONS-VSP-0000001' : 'SUB-VSP-001'}
                className="bg-slate-50 border border-[#d7e1e7] rounded-xl pl-8 pr-3 py-1.5 text-xs text-[#172630] font-mono placeholder-slate-400 focus:outline-none focus:bg-white focus:border-brand-600 w-44"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              className="bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-colors disabled:opacity-50"
            >
              {loading ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : 'Inspect'}
            </button>

            {(consumerHierarchy || substationTree) && (
              <button
                type="button"
                onClick={exportTopologyCsv}
                className="bg-white hover:bg-brand-50 text-brand-700 border border-[#d7e1e7] px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition-colors"
                title="Export explored hierarchy as CSV"
              >
                <Download className="w-3.5 h-3.5" />
                <span>Export CSV</span>
              </button>
            )}
          </form>
        </div>
      </div>

      {/* Everyday Language Orientation Banner */}
      <div className="bg-indigo-50/50 border-b border-slate-200 px-5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 shrink-0">
        <div className="flex items-center gap-2">
          <HelpCircle className="w-4 h-4 text-indigo-600 shrink-0" />
          {activeTab === 'consumer' ? (
            <span>
              <strong className="text-slate-900">Trace Supply Source (Upstream Flow):</strong> Follows power flow backwards—from customer meter through poles and transformers to the origin substation. Answers: <em className="text-indigo-700 font-medium">"Where does this customer's power originate?"</em>
            </span>
          ) : (
            <span>
              <strong className="text-slate-900">Explore Connected Customers (Downstream Flow):</strong> Follows power distribution forward—from the substation out to all feeders, transformers, poles, and meters. Answers: <em className="text-indigo-700 font-medium">"Who is impacted if this asset goes offline?"</em>
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 text-[11px] font-mono text-slate-500">
          <span>Hierarchy: Substation → Feeder → Transformer → Pole → Service Connection → Consumer</span>
        </div>
      </div>

      {/* Main Content Area */}
      <div className="p-5 lg:p-6 space-y-6 bg-[#f8fafc]">
        {error && (
          <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800 flex items-center gap-3">
            <AlertOctagon className="w-5 h-5 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}

        {/* 1. Consumer Upstream Hierarchy Path View */}
        {activeTab === 'consumer' && consumerHierarchy && (
          <div
            className="space-y-6"
            data-testid="topology-consumer-hierarchy"
            data-selected-customer-id={consumerHierarchy.customer_id}
          >
            {/* Status & Sequential Directional Connector Flow */}
            <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-4">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                    Physical Power Supply Journey
                  </span>
                  <span className="text-xs font-mono text-indigo-700 font-bold bg-indigo-50 px-2.5 py-0.5 rounded-full border border-indigo-200">
                    {consumerHierarchy.customer_id}
                  </span>
                  <span className="text-xs text-slate-500">
                    Division: <strong className="text-slate-900">{consumerHierarchy.division_id}</strong>
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <span
                    className={`text-xs font-bold px-3 py-1 rounded-full flex items-center gap-1.5 border ${
                      consumerHierarchy.topology_status === 'CONNECTED'
                        ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                        : 'bg-amber-50 text-amber-800 border-amber-200'
                    }`}
                  >
                    {consumerHierarchy.topology_status === 'CONNECTED' ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                    ) : (
                      <AlertOctagon className="w-4 h-4 text-amber-600" />
                    )}
                    <span>{consumerHierarchy.topology_status}</span>
                  </span>
                </div>
              </div>

              {/* Numbered Sequential Stages */}
              <div className="bg-slate-50 p-4 rounded-xl border border-slate-200 space-y-3">
                <div className="flex items-center justify-between text-[11px] text-slate-500 pb-2 border-b border-slate-200 flex-wrap gap-2">
                  <span className="font-bold text-slate-700 flex items-center gap-1.5 uppercase tracking-wide">
                    <Zap className="w-3.5 h-3.5 text-amber-600" />
                    <span>Downstream Electricity Flow (Supply Path Stages)</span>
                  </span>
                  <span className="font-mono text-[10px] text-slate-600 bg-white px-2.5 py-0.5 rounded-full border border-slate-200">
                    Typical Nominal Reference Levels: 33 kV → 11 kV → 415 V (3Ø) / 240 V (1Ø)
                  </span>
                </div>
                <p className="text-[11px] text-slate-600 leading-relaxed italic bg-white p-2.5 rounded-lg border border-slate-200">
                  Note: Voltage ratings (33 kV, 11 kV, 415/240 V) indicate typical utility nominal engineering reference levels. Listed asset attributes reflect design nameplate ratings from network records, not live telemetry.
                </p>

                <div className="grid grid-cols-2 sm:grid-cols-3 2xl:grid-cols-6 gap-3 pt-1">
                  {/* Stage 1: Substation */}
                  <div className={`p-3 rounded-xl border text-center relative transition-all ${
                    consumerHierarchy.substation
                      ? 'bg-white border-violet-200 shadow-xs'
                      : 'bg-rose-50 border-rose-200'
                  }`}>
                    <span className="absolute top-2 left-2 text-[10px] font-mono font-bold text-violet-700 bg-violet-50 border border-violet-200 px-1.5 rounded">
                      1
                    </span>
                    <Building className="w-4 h-4 text-violet-600 mx-auto mb-1 mt-2" />
                    <span className="text-[10px] text-slate-400 block uppercase font-semibold">Substation</span>
                    <span className="text-xs font-bold text-slate-900 leading-tight break-words block" title={consumerHierarchy.substation?.substation_name || 'Missing'}>
                      {consumerHierarchy.substation?.substation_name || 'Missing Substation'}
                    </span>
                    <span className="text-[10px] font-mono text-violet-700 block mt-0.5 font-semibold">
                      {consumerHierarchy.substation?.voltage_kv ? `${consumerHierarchy.substation.voltage_kv} kV` : 'Unmapped'}
                    </span>
                  </div>

                  {/* Stage 2: Feeder */}
                  <div className={`p-3 rounded-xl border text-center relative transition-all ${
                    consumerHierarchy.feeder
                      ? 'bg-white border-indigo-200 shadow-xs'
                      : 'bg-rose-50 border-rose-200'
                  }`}>
                    <span className="absolute top-2 left-2 text-[10px] font-mono font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 px-1.5 rounded">
                      2
                    </span>
                    <Zap className="w-4 h-4 text-indigo-600 mx-auto mb-1 mt-2" />
                    <span className="text-[10px] text-slate-400 block uppercase font-semibold">11kV Feeder</span>
                    <span className="text-xs font-bold text-slate-900 leading-tight break-words block" title={consumerHierarchy.feeder?.feeder_name || 'Missing'}>
                      {consumerHierarchy.feeder?.feeder_name || 'Missing Feeder'}
                    </span>
                    <span className="text-[10px] font-mono text-indigo-700 block mt-0.5 font-semibold">
                      {consumerHierarchy.feeder?.operating_voltage_kv ? `${consumerHierarchy.feeder.operating_voltage_kv} kV` : 'Unmapped'}
                    </span>
                  </div>

                  {/* Stage 3: Transformer */}
                  <div className={`p-3 rounded-xl border text-center relative transition-all ${
                    consumerHierarchy.transformer
                      ? 'bg-white border-sky-200 shadow-xs'
                      : 'bg-rose-50 border-rose-200'
                  }`}>
                    <span className="absolute top-2 left-2 text-[10px] font-mono font-bold text-sky-700 bg-sky-50 border border-sky-200 px-1.5 rounded">
                      3
                    </span>
                    <Box className="w-4 h-4 text-sky-600 mx-auto mb-1 mt-2" />
                    <span className="text-[10px] text-slate-400 block uppercase font-semibold">Transformer</span>
                    <span className="text-xs font-bold text-slate-900 truncate block" title={consumerHierarchy.transformer?.transformer_code || 'Missing'}>
                      {consumerHierarchy.transformer?.transformer_code || 'Missing Transformer'}
                    </span>
                    <span className="text-[10px] font-mono text-sky-700 block mt-0.5 font-semibold">
                      {consumerHierarchy.transformer?.capacity_kva ? `${consumerHierarchy.transformer.capacity_kva} kVA` : 'Unmapped'}
                    </span>
                  </div>

                  {/* Stage 4: Pole */}
                  <div className={`p-3 rounded-xl border text-center relative transition-all ${
                    consumerHierarchy.pole
                      ? 'bg-white border-emerald-200 shadow-xs'
                      : 'bg-amber-50 border-amber-200'
                  }`}>
                    <span className="absolute top-2 left-2 text-[10px] font-mono font-bold text-emerald-700 bg-emerald-50 border border-emerald-200 px-1.5 rounded">
                      4
                    </span>
                    <MapPin className="w-4 h-4 text-emerald-600 mx-auto mb-1 mt-2" />
                    <span className="text-[10px] text-slate-400 block uppercase font-semibold">Pole</span>
                    <span className="text-xs font-bold text-slate-900 truncate block" title={consumerHierarchy.pole?.pole_code || 'Unmapped'}>
                      {consumerHierarchy.pole?.pole_code || 'Pole Pending'}
                    </span>
                    <span className="text-[10px] font-mono text-emerald-700 block mt-0.5 font-semibold">
                      {consumerHierarchy.pole?.pole_type || (consumerHierarchy.pole ? 'MAPPED' : 'UNMAPPED')}
                    </span>
                  </div>

                  {/* Stage 5: Meter / Connection */}
                  <div className={`p-3 rounded-xl border text-center relative transition-all ${
                    consumerHierarchy.service_connection
                      ? 'bg-white border-amber-200 shadow-xs'
                      : 'bg-amber-50 border-amber-200'
                  }`}>
                    <span className="absolute top-2 left-2 text-[10px] font-mono font-bold text-amber-800 bg-amber-50 border border-amber-200 px-1.5 rounded">
                      5
                    </span>
                    <Home className="w-4 h-4 text-amber-600 mx-auto mb-1 mt-2" />
                    <span className="text-[10px] text-slate-400 block uppercase font-semibold">Service Drop</span>
                    <span className="text-xs font-bold text-slate-900 leading-tight break-words block font-mono" title={consumerHierarchy.service_connection?.meter_number || 'Pending'}>
                      {consumerHierarchy.service_connection?.meter_number || 'Meter Pending'}
                    </span>
                    <span className="text-[10px] font-mono text-amber-800 block mt-0.5 font-semibold">
                      {consumerHierarchy.service_connection?.phase_type || 'Unassigned'}
                    </span>
                  </div>

                  {/* Stage 6: Consumer */}
                  <div className="p-3 rounded-xl border text-center relative bg-white border-indigo-200 shadow-xs">
                    <span className="absolute top-2 left-2 text-[10px] font-mono font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 px-1.5 rounded">
                      6
                    </span>
                    <User className="w-4 h-4 text-indigo-600 mx-auto mb-1 mt-2" />
                    <span className="text-[10px] text-slate-400 block uppercase font-semibold">Customer</span>
                    <span className="text-xs font-bold text-slate-900 leading-tight break-words block" title={consumerHierarchy.consumer.customer_name || consumerHierarchy.customer_id}>
                      {consumerHierarchy.consumer.customer_name || consumerHierarchy.customer_id}
                    </span>
                    <span className="text-[10px] font-mono text-indigo-700 block mt-0.5 font-semibold">
                      {consumerHierarchy.consumer.sanctioned_load_kw ? `${consumerHierarchy.consumer.sanctioned_load_kw} kW` : 'Active'}
                    </span>
                  </div>
                </div>
              </div>

              {consumerHierarchy.gap_reason && (
                <div className="bg-amber-50 border border-amber-200 p-3.5 rounded-xl text-xs text-amber-900 flex items-start gap-3">
                  <AlertOctagon className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                  <div>
                    <strong className="font-semibold text-amber-950">Topological Discontinuity Detected:</strong>{' '}
                    <span>{consumerHierarchy.gap_reason}</span>
                    {consumerHierarchy.missing_parent_entity && (
                      <span className="block mt-1 font-mono text-[11px] text-amber-800">
                        Missing Entity Level: {consumerHierarchy.missing_parent_entity}
                      </span>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Detailed Stage Cards */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {consumerHierarchy.substation ? (
                <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs flex flex-col justify-between">
                  <div>
                    <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                      <span className="text-xs font-bold text-violet-700 flex items-center gap-1.5">
                        <span className="w-5 h-5 rounded-full bg-violet-50 border border-violet-200 flex items-center justify-center text-[10px] font-mono">1</span>
                        <span>Primary Substation</span>
                      </span>
                      <span className="text-[10px] bg-slate-100 px-2 py-0.5 rounded-full font-mono text-slate-600">
                        {consumerHierarchy.substation.substation_id}
                      </span>
                    </div>
                    <h4 className="text-sm font-bold text-slate-900 mt-2.5">{consumerHierarchy.substation.substation_name}</h4>
                    {viewMode === 'simple' ? (
                      <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
                        Receives bulk transmission power (typical nominal 33 kV reference) from the state grid and steps it down to medium distribution voltage (nominal 11 kV) for neighborhood feeders. Recorded rating: {consumerHierarchy.substation.voltage_kv} kV.
                      </p>
                    ) : (
                      <div className="space-y-1.5 text-xs text-slate-600 mt-2.5 bg-slate-50 p-3 rounded-xl border border-slate-200 font-mono">
                        <div className="flex justify-between"><span>Voltage Rating:</span><strong className="text-slate-900">{consumerHierarchy.substation.voltage_kv} kV</strong></div>
                        <div className="flex justify-between"><span>Capacity:</span><strong className="text-slate-900">{consumerHierarchy.substation.capacity_mva} MVA</strong></div>
                        <div className="flex justify-between"><span>Area Boundary:</span><strong className="text-slate-900">{consumerHierarchy.substation.area_id}</strong></div>
                        {consumerHierarchy.substation.latitude && consumerHierarchy.substation.longitude && (
                          <div className="flex justify-between"><span>Coordinates:</span><strong className="text-slate-900">{Number(consumerHierarchy.substation.latitude).toFixed(4)}, {Number(consumerHierarchy.substation.longitude).toFixed(4)}</strong></div>
                        )}
                      </div>
                    )}
                  </div>
                  <div className="pt-2.5 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
                    <span>Status: <strong className="text-emerald-700">{consumerHierarchy.substation.status}</strong></span>
                    {onSelectOnMap && consumerHierarchy.substation.latitude && (
                      <button type="button" onClick={() => onSelectOnMap('substation', consumerHierarchy.substation!.substation_id)} className="text-xs text-violet-700 hover:text-violet-900 flex items-center gap-1 font-semibold">
                        <MapPin className="w-3.5 h-3.5" /> View Map
                      </button>
                    )}
                  </div>
                </div>
              ) : (
                <div className="bg-rose-50/50 border border-dashed border-rose-300 rounded-2xl p-5 space-y-2">
                  <div className="text-xs font-bold text-rose-700 flex items-center gap-1.5"><AlertTriangle className="w-4 h-4" /> Stage 1: Substation Unmapped</div>
                  <p className="text-xs text-slate-600">No upstream substation link found for this circuit.</p>
                </div>
              )}

              {consumerHierarchy.feeder ? (
                <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs flex flex-col justify-between">
                  <div>
                    <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                      <span className="text-xs font-bold text-indigo-700 flex items-center gap-1.5">
                        <span className="w-5 h-5 rounded-full bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[10px] font-mono">2</span>
                        <span>11kV Distribution Feeder</span>
                      </span>
                      <span className="text-[10px] bg-slate-100 px-2 py-0.5 rounded-full font-mono text-slate-600">
                        {consumerHierarchy.feeder.feeder_id}
                      </span>
                    </div>
                    <h4 className="text-sm font-bold text-slate-900 mt-2.5">{consumerHierarchy.feeder.feeder_name}</h4>
                    {viewMode === 'simple' ? (
                      <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
                        Medium-voltage 11 kV nominal class trunk line distributing electricity from the substation breakers along street corridors to local distribution transformers. Recorded rating: {consumerHierarchy.feeder.operating_voltage_kv} kV.
                      </p>
                    ) : (
                      <div className="space-y-1.5 text-xs text-slate-600 mt-2.5 bg-slate-50 p-3 rounded-xl border border-slate-200 font-mono">
                        <div className="flex justify-between"><span>Operating Voltage:</span><strong className="text-slate-900">{consumerHierarchy.feeder.operating_voltage_kv} kV</strong></div>
                        <div className="flex justify-between"><span>Max Capacity:</span><strong className="text-slate-900">{consumerHierarchy.feeder.max_capacity_amps} A</strong></div>
                        <div className="flex justify-between"><span>Substation Link:</span><strong className="text-slate-900">{consumerHierarchy.feeder.substation_id}</strong></div>
                      </div>
                    )}
                  </div>
                  <div className="pt-2.5 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
                    <span>Status: <strong className="text-emerald-700">{consumerHierarchy.feeder.status}</strong></span>
                    <span className="text-[11px] font-mono text-slate-400">11 kV Overhead</span>
                  </div>
                </div>
              ) : (
                <div className="bg-rose-50/50 border border-dashed border-rose-300 rounded-2xl p-5 space-y-2">
                  <div className="text-xs font-bold text-rose-700 flex items-center gap-1.5"><AlertTriangle className="w-4 h-4" /> Stage 2: Feeder Unmapped</div>
                  <p className="text-xs text-slate-600">No upstream feeder link identified.</p>
                </div>
              )}

              {consumerHierarchy.transformer ? (
                <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs flex flex-col justify-between">
                  <div>
                    <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                      <span className="text-xs font-bold text-sky-700 flex items-center gap-1.5">
                        <span className="w-5 h-5 rounded-full bg-sky-50 border border-sky-200 flex items-center justify-center text-[10px] font-mono">3</span>
                        <span>Distribution Transformer (DTS)</span>
                      </span>
                      <span className="text-[10px] bg-slate-100 px-2 py-0.5 rounded-full font-mono text-slate-600">
                        {consumerHierarchy.transformer.transformer_id}
                      </span>
                    </div>
                    <h4 className="text-sm font-bold text-slate-900 mt-2.5">Code: {consumerHierarchy.transformer.transformer_code}</h4>
                    {viewMode === 'simple' ? (
                      <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
                        Converts 11 kV medium voltage down to secondary distribution levels (typical nominal 415 V three-phase / 240 V single-phase reference) safe for residential and commercial premises. Recorded capacity: {consumerHierarchy.transformer.capacity_kva} kVA.
                      </p>
                    ) : (
                      <div className="space-y-1.5 text-xs text-slate-600 mt-2.5 bg-slate-50 p-3 rounded-xl border border-slate-200 font-mono">
                        <div className="flex justify-between"><span>Rated Capacity:</span><strong className="text-slate-900">{consumerHierarchy.transformer.capacity_kva} kVA</strong></div>
                        <div className="flex justify-between"><span>Feeder Connection:</span><strong className="text-slate-900">{consumerHierarchy.transformer.feeder_id}</strong></div>
                        {consumerHierarchy.transformer.latitude && consumerHierarchy.transformer.longitude && (
                          <div className="flex justify-between"><span>Coordinates:</span><strong className="text-slate-900">{Number(consumerHierarchy.transformer.latitude).toFixed(4)}, {Number(consumerHierarchy.transformer.longitude).toFixed(4)}</strong></div>
                        )}
                      </div>
                    )}
                  </div>
                  <div className="pt-2.5 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
                    <span>Status: <strong className="text-emerald-700">{consumerHierarchy.transformer.status}</strong></span>
                    {onSelectOnMap && consumerHierarchy.transformer.transformer_id && (
                      <button type="button" onClick={() => onSelectOnMap('transformer', consumerHierarchy.transformer!.transformer_id)} className="text-xs text-sky-700 hover:text-sky-900 flex items-center gap-1 font-semibold">
                        <MapPin className="w-3.5 h-3.5" /> View Map
                      </button>
                    )}
                  </div>
                </div>
              ) : (
                <div className="bg-rose-50/50 border border-dashed border-rose-300 rounded-2xl p-5 space-y-2">
                  <div className="text-xs font-bold text-rose-700 flex items-center gap-1.5"><AlertTriangle className="w-4 h-4" /> Stage 3: Transformer Unmapped</div>
                  <p className="text-xs text-slate-600">No distribution transformer linked.</p>
                </div>
              )}

              {consumerHierarchy.pole ? (
                <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs flex flex-col justify-between">
                  <div>
                    <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                      <span className="text-xs font-bold text-emerald-700 flex items-center gap-1.5">
                        <span className="w-5 h-5 rounded-full bg-emerald-50 border border-emerald-200 flex items-center justify-center text-[10px] font-mono">4</span>
                        <span>Physical Distribution Pole</span>
                      </span>
                      <span className="text-[10px] bg-slate-100 px-2 py-0.5 rounded-full font-mono text-slate-600">
                        {consumerHierarchy.pole.pole_id}
                      </span>
                    </div>
                    <h4 className="text-sm font-bold text-slate-900 mt-2.5">Tag: {consumerHierarchy.pole.pole_code}</h4>
                    {viewMode === 'simple' ? (
                      <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
                        Physical street support pole holding low-tension overhead wires and the weatherhead drop cables to the consumer premise.
                      </p>
                    ) : (
                      <div className="space-y-1.5 text-xs text-slate-600 mt-2.5 bg-slate-50 p-3 rounded-xl border border-slate-200 font-mono">
                        <div className="flex justify-between"><span>Pole Type:</span><strong className="text-slate-900">{consumerHierarchy.pole.pole_type}</strong></div>
                        <div className="flex justify-between"><span>Mapping Status:</span><strong className="text-slate-900">{consumerHierarchy.pole.mapping_status}</strong></div>
                        <div className="flex justify-between"><span>Transformer Link:</span><strong className="text-slate-900">{consumerHierarchy.pole.transformer_id || 'Direct'}</strong></div>
                      </div>
                    )}
                  </div>
                  <div className="pt-2.5 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
                    <span>Status: <strong className="text-emerald-700">{consumerHierarchy.pole.status}</strong></span>
                    <span className="text-[11px] font-mono text-slate-400">{consumerHierarchy.pole.pole_type}</span>
                  </div>
                </div>
              ) : (
                <div className="bg-amber-50/70 border border-dashed border-amber-300 rounded-2xl p-5 space-y-2">
                  <div className="text-xs font-bold text-amber-800 flex items-center gap-1.5"><AlertTriangle className="w-4 h-4" /> Stage 4: Physical Pole Pending</div>
                  <p className="text-xs text-slate-600">The consumer service connection exists in CIS but has not been assigned a physical GIS distribution pole.</p>
                  <span className="text-[10px] font-mono text-amber-800 bg-amber-100 px-2.5 py-0.5 rounded-full border border-amber-300 inline-block">
                    Discontinuity State: GAP_PENDING_POLE
                  </span>
                </div>
              )}

              {consumerHierarchy.service_connection ? (
                <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs flex flex-col justify-between">
                  <div>
                    <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                      <span className="text-xs font-bold text-amber-800 flex items-center gap-1.5">
                        <span className="w-5 h-5 rounded-full bg-amber-50 border border-amber-200 flex items-center justify-center text-[10px] font-mono">5</span>
                        <span>Service Drop & Revenue Meter</span>
                      </span>
                      <span className="text-[10px] bg-slate-100 px-2 py-0.5 rounded-full font-mono text-slate-600">
                        {consumerHierarchy.service_connection.connection_id}
                      </span>
                    </div>
                    <h4 className="text-sm font-bold text-slate-900 mt-2.5 font-mono">Meter #{consumerHierarchy.service_connection.meter_number}</h4>
                    {viewMode === 'simple' ? (
                      <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
                        Physical weatherhead cable and revenue meter recording kWh electricity consumption and phase allocation.
                      </p>
                    ) : (
                      <div className="space-y-1.5 text-xs text-slate-600 mt-2.5 bg-slate-50 p-3 rounded-xl border border-slate-200 font-mono">
                        <div className="flex justify-between"><span>Phase Configuration:</span><strong className="text-slate-900">{consumerHierarchy.service_connection.phase_type}</strong></div>
                        <div className="flex justify-between"><span>Customer Reference:</span><strong className="text-slate-900">{consumerHierarchy.service_connection.customer_id}</strong></div>
                        <div className="flex justify-between"><span>Connected Pole:</span><strong className="text-slate-900">{consumerHierarchy.service_connection.pole_id || 'None'}</strong></div>
                      </div>
                    )}
                  </div>
                  <div className="pt-2.5 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
                    <span>Status: <strong className="text-emerald-700">{consumerHierarchy.service_connection.connection_status}</strong></span>
                    <span className="text-[11px] font-mono text-amber-800 font-semibold">{consumerHierarchy.service_connection.phase_type}</span>
                  </div>
                </div>
              ) : (
                <div className="bg-amber-50/70 border border-dashed border-amber-300 rounded-2xl p-5 space-y-2">
                  <div className="text-xs font-bold text-amber-800 flex items-center gap-1.5"><AlertTriangle className="w-4 h-4" /> Stage 5: Service Connection Missing</div>
                  <p className="text-xs text-slate-600">Consumer record exists in CIS without an energized service connection.</p>
                  <span className="text-[10px] font-mono text-amber-800 bg-amber-100 px-2.5 py-0.5 rounded-full border border-amber-300 inline-block">
                    Discontinuity State: GAP_NO_SERVICE_CONNECTION
                  </span>
                </div>
              )}

              <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3 shadow-xs flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                    <span className="text-xs font-bold text-indigo-700 flex items-center gap-1.5">
                      <span className="w-5 h-5 rounded-full bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[10px] font-mono">6</span>
                      <span>Consumer Delivery Point</span>
                    </span>
                    <span className="text-[10px] bg-slate-100 px-2 py-0.5 rounded-full font-mono text-slate-600">
                      {consumerHierarchy.consumer.customer_id}
                    </span>
                  </div>
                  <h4 className="text-sm font-bold text-slate-900 mt-2.5">
                    {consumerHierarchy.consumer.customer_name || 'Consumer (Name Redacted)'}
                  </h4>
                  {viewMode === 'simple' ? (
                    <div className="space-y-1.5 text-xs text-slate-600 mt-1.5">
                      <p className="leading-relaxed">End-use customer receiving electric utility power under active utility service contract.</p>
                      <div className="pt-1 flex flex-wrap items-center gap-2 text-slate-700">
                        <span>Category: <strong>{consumerHierarchy.consumer.consumer_category || 'DOMESTIC'}</strong></span>
                        <span>•</span>
                        <span>Sanctioned: <strong>{consumerHierarchy.consumer.sanctioned_load_kw ? `${consumerHierarchy.consumer.sanctioned_load_kw} kW` : 'N/A'}</strong></span>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-1.5 text-xs text-slate-600 mt-2.5 bg-slate-50 p-3 rounded-xl border border-slate-200 font-mono">
                      <div className="flex justify-between"><span>Tariff Category:</span><strong className="text-slate-900">{consumerHierarchy.consumer.consumer_category || 'N/A'}</strong></div>
                      <div className="flex justify-between"><span>Sanctioned Load:</span><strong className="text-slate-900">{consumerHierarchy.consumer.sanctioned_load_kw ? `${consumerHierarchy.consumer.sanctioned_load_kw} kW` : 'N/A'}</strong></div>
                      <div className="flex justify-between"><span>Premises Address:</span><strong className="text-slate-900 truncate max-w-[140px]">{consumerHierarchy.consumer.billing_address || 'Redacted (Privacy)'}</strong></div>
                    </div>
                  )}
                </div>

                <div className="pt-2.5 border-t border-slate-100 space-y-2">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>Account: <strong className="text-emerald-700">{consumerHierarchy.consumer.account_status}</strong></span>
                    <span className="font-mono text-[10px] text-slate-400">CIS Record</span>
                  </div>
                  {onQueryOutage && (
                    <button
                      onClick={() => onQueryOutage(consumerHierarchy.consumer.customer_id)}
                      className="w-full py-2 bg-indigo-50 hover:bg-indigo-600 text-indigo-700 hover:text-white border border-indigo-200 rounded-xl text-xs font-semibold transition-colors"
                    >
                      Check Live Outage Status
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* 2. Substation Downstream Tree View */}
        {activeTab === 'substation' && substationTree && (
          <div className="bg-white border border-slate-200 rounded-2xl p-6 shadow-xs space-y-5">
            <div className="flex items-center justify-between border-b border-slate-100 pb-4 flex-wrap gap-3">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-violet-50 border border-violet-100 flex items-center justify-center text-violet-600">
                  <Building className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-bold text-slate-900">{substationTree.substation.substation_name}</h3>
                    <span className="text-[11px] font-mono bg-violet-50 text-violet-700 border border-violet-200 px-2.5 py-0.5 rounded-full">
                      {substationTree.substation.substation_id}
                    </span>
                  </div>
                  <span className="text-xs text-slate-500 mt-0.5 block">
                    {substationTree.substation.voltage_kv} kV Transmission Step-down • Rated Capacity: {substationTree.substation.capacity_mva} MVA
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <div className="bg-slate-50 border border-slate-200 px-3.5 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Feeders</span>
                  <strong className="text-indigo-700 text-sm">{substationTree.total_feeders}</strong>
                </div>
                <div className="bg-slate-50 border border-slate-200 px-3.5 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Transformers</span>
                  <strong className="text-sky-700 text-sm">{substationTree.total_transformers}</strong>
                </div>
                <div className="bg-slate-50 border border-slate-200 px-3.5 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Poles</span>
                  <strong className="text-emerald-700 text-sm">{substationTree.total_poles}</strong>
                </div>
                <div className="bg-slate-50 border border-slate-200 px-3.5 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Connected Consumers</span>
                  <strong className="text-violet-700 text-sm">{substationTree.total_consumers}</strong>
                </div>
              </div>
            </div>

            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={treeSearchFilter}
                onChange={(e) => setTreeSearchFilter(e.target.value)}
                placeholder="Search feeders, transformers, or codes in this downstream tree..."
                className="w-full bg-slate-50 border border-slate-200 rounded-xl pl-9 pr-3 py-2 text-xs text-slate-900 font-mono placeholder-slate-400 focus:outline-none focus:bg-white focus:border-indigo-500"
              />
            </div>

            <div className="space-y-3">
              {substationTree.feeders
                .filter((feederNode) => {
                  if (!treeSearchFilter.trim()) return true;
                  const query = treeSearchFilter.toLowerCase();
                  const fMatch =
                    feederNode.feeder.feeder_name.toLowerCase().includes(query) ||
                    feederNode.feeder.feeder_id.toLowerCase().includes(query);
                  if (fMatch) return true;
                  return feederNode.transformers.some(
                    (t) =>
                      t.transformer.transformer_code.toLowerCase().includes(query) ||
                      t.transformer.transformer_id.toLowerCase().includes(query)
                  );
                })
                .map((feederNode) => {
                  const isFeederOpen = expandedNodes[feederNode.feeder.feeder_id];
                  return (
                    <div
                      key={feederNode.feeder.feeder_id}
                      className="bg-slate-50 border border-slate-200 rounded-xl overflow-hidden"
                    >
                      <button
                        onClick={() => toggleNode(feederNode.feeder.feeder_id)}
                        className="w-full p-3.5 flex items-center justify-between hover:bg-white transition-colors text-left"
                      >
                        <div className="flex items-center gap-2.5">
                          {isFeederOpen ? <ChevronDown className="w-4 h-4 text-slate-500" /> : <ChevronRight className="w-4 h-4 text-slate-500" />}
                          <Zap className="w-4 h-4 text-indigo-600" />
                          <span className="font-semibold text-xs text-slate-900">{feederNode.feeder.feeder_name}</span>
                          <span className="font-mono text-[10px] text-slate-500">({feederNode.feeder.feeder_id})</span>
                        </div>
                        <div className="text-xs font-mono text-slate-500 flex items-center gap-3">
                          <span>{feederNode.feeder.operating_voltage_kv} kV</span>
                          <span>•</span>
                          <span>Transformers: <strong className="text-slate-900">{feederNode.total_transformer_count}</strong></span>
                          <span>•</span>
                          <span>Consumers: <strong className="text-indigo-700">{feederNode.total_consumer_count}</strong></span>
                        </div>
                      </button>

                      {isFeederOpen && (
                        <div className="p-3 pl-8 border-t border-slate-200 space-y-2 bg-white">
                          {feederNode.transformers.map((trNode) => {
                            const isTrOpen = expandedNodes[trNode.transformer.transformer_id];
                            return (
                              <div key={trNode.transformer.transformer_id} className="bg-slate-50 border border-slate-200 rounded-xl overflow-hidden">
                                <button
                                  onClick={() => toggleNode(trNode.transformer.transformer_id)}
                                  className="w-full p-2.5 flex items-center justify-between hover:bg-slate-100/70 transition-colors text-left"
                                >
                                  <div className="flex items-center gap-2">
                                    {isTrOpen ? <ChevronDown className="w-3.5 h-3.5 text-slate-500" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-500" />}
                                    <Box className="w-3.5 h-3.5 text-sky-600" />
                                    <span className="font-semibold text-xs text-slate-900">{trNode.transformer.transformer_code}</span>
                                    <span className="font-mono text-[10px] text-slate-500">({trNode.transformer.transformer_id})</span>
                                  </div>
                                  <div className="text-[11px] font-mono text-slate-600 flex items-center gap-3">
                                    <span className="text-sky-700 font-semibold">{trNode.transformer.capacity_kva} kVA</span>
                                    <span>Poles: {trNode.total_pole_count}</span>
                                    <span>Consumers: {trNode.total_consumer_count}</span>
                                  </div>
                                </button>

                                {isTrOpen && (
                                  <div className="p-2.5 pl-6 border-t border-slate-200 bg-white space-y-1.5">
                                    {trNode.poles.map((pNode) => (
                                      <div key={pNode.pole.pole_id} className="flex items-center justify-between p-2 rounded-lg bg-slate-50 border border-slate-200 text-xs">
                                        <div className="flex items-center gap-2">
                                          <MapPin className="w-3 h-3 text-emerald-600" />
                                          <span className="font-mono text-slate-800">{pNode.pole.pole_code} ({pNode.pole.pole_id})</span>
                                          <span className="text-[10px] px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-600 font-mono">{pNode.pole.pole_type}</span>
                                        </div>
                                        <span className="text-[11px] text-slate-500 font-mono">
                                          Connected Consumers: <strong className="text-slate-900">{pNode.connected_consumer_count}</strong>
                                        </span>
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
            </div>
          </div>
        )}

        {/* Active View: Feeder Downstream Tree */}
        {activeTab === 'feeder' && feederTree && (
          <div data-testid="topology-feeder-tree" className="bg-white border border-slate-200 rounded-2xl p-6 shadow-xs space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-slate-100">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-indigo-50 border border-indigo-100 flex items-center justify-center text-indigo-600">
                  <Zap className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-bold text-slate-900">{feederTree.feeder.feeder_name}</h3>
                    <span className="text-[11px] font-mono bg-indigo-50 text-indigo-700 border border-indigo-200 px-2.5 py-0.5 rounded-full">
                      {feederTree.feeder.feeder_id}
                    </span>
                  </div>
                  <span className="text-xs text-slate-500 mt-0.5 block">
                    {feederTree.feeder.operating_voltage_kv} kV Primary Feeder • Upstream Substation:{' '}
                    <strong className="font-mono text-slate-900">{feederTree.upstream_substation?.substation_id || feederTree.feeder.substation_id}</strong>
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <div className="bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Transformers</span>
                  <strong className="text-sky-700 text-sm">{feederTree.total_transformers}</strong>
                </div>
                <div className="bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Poles</span>
                  <strong className="text-emerald-700 text-sm">{feederTree.total_poles}</strong>
                </div>
                <div className="bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Consumers</span>
                  <strong className="text-indigo-700 text-sm">{feederTree.total_consumers}</strong>
                </div>
                {onQueryOutage && (
                  <button
                    type="button"
                    onClick={() => onQueryOutage(`Check outages and affected assets on feeder ${feederTree.feeder.feeder_id}`)}
                    className="px-3.5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold"
                  >
                    Ask AI
                  </button>
                )}
              </div>
            </div>
            <div className="space-y-2">
              {feederTree.transformers.map((trNode) => (
                <div
                  key={trNode.transformer.transformer_id}
                  className="bg-slate-50 border border-slate-200 rounded-xl p-3 flex items-center justify-between text-xs"
                >
                  <div className="flex items-center gap-2">
                    <Box className="w-4 h-4 text-sky-600" />
                    <span className="font-mono font-bold text-slate-900">{trNode.transformer.transformer_id}</span>
                    <span className="text-slate-500">({trNode.transformer.transformer_code})</span>
                  </div>
                  <div className="flex items-center gap-3 font-mono text-slate-600">
                    <span className="text-sky-700 font-semibold">{trNode.transformer.capacity_kva} kVA</span>
                    <span>Poles: <strong className="text-slate-900">{trNode.total_pole_count}</strong></span>
                    <span>Consumers: <strong className="text-indigo-700">{trNode.total_consumer_count}</strong></span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Active View: Transformer Hierarchy */}
        {activeTab === 'transformer' && transformerHierarchy && (
          <div data-testid="topology-transformer-hierarchy" className="bg-white border border-slate-200 rounded-2xl p-6 shadow-xs space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-slate-100">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-sky-50 border border-sky-100 flex items-center justify-center text-sky-600">
                  <Box className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-bold text-slate-900">{transformerHierarchy.transformer.transformer_code}</h3>
                    <span className="text-[11px] font-mono bg-sky-50 text-sky-700 border border-sky-200 px-2.5 py-0.5 rounded-full">
                      {transformerHierarchy.transformer.transformer_id}
                    </span>
                  </div>
                  <span className="text-xs text-slate-500 mt-0.5 block">
                    {transformerHierarchy.transformer.capacity_kva} kVA • Upstream Feeder:{' '}
                    <strong className="font-mono text-slate-900">{transformerHierarchy.upstream_feeder?.feeder_id || transformerHierarchy.transformer.feeder_id}</strong>
                    {transformerHierarchy.upstream_substation && (
                      <> → Substation <strong className="font-mono text-slate-900">{transformerHierarchy.upstream_substation.substation_id}</strong></>
                    )}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <div className="bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Poles</span>
                  <strong className="text-emerald-700 text-sm">{transformerHierarchy.total_poles}</strong>
                </div>
                <div className="bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-xl text-xs font-mono text-center">
                  <span className="text-[10px] text-slate-400 block uppercase">Consumers</span>
                  <strong className="text-indigo-700 text-sm">{transformerHierarchy.total_consumers}</strong>
                </div>
                {onSelectOnMap && (
                  <button
                    type="button"
                    onClick={() => onSelectOnMap('transformer', transformerHierarchy.transformer.transformer_id)}
                    className="px-3 py-2 bg-white hover:bg-slate-50 text-slate-700 border border-slate-200 rounded-xl text-xs font-semibold"
                  >
                    Locate on Map
                  </button>
                )}
                {onQueryOutage && (
                  <button
                    type="button"
                    onClick={() => onQueryOutage(`Inspect outage and work orders for transformer ${transformerHierarchy.transformer.transformer_id}`)}
                    className="px-3.5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold"
                  >
                    Ask AI
                  </button>
                )}
              </div>
            </div>
            <div className="space-y-1.5">
              {transformerHierarchy.poles.map((pNode) => (
                <div
                  key={pNode.pole.pole_id}
                  className="flex items-center justify-between p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs"
                >
                  <div className="flex items-center gap-2">
                    <MapPin className="w-3.5 h-3.5 text-emerald-600" />
                    <span className="font-mono font-semibold text-slate-900">{pNode.pole.pole_code} ({pNode.pole.pole_id})</span>
                    <span className="text-[10px] px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-600 font-mono">{pNode.pole.pole_type}</span>
                  </div>
                  <span className="text-[11px] font-mono text-slate-500">
                    Consumers: <strong className="text-slate-900">{pNode.connected_consumer_count}</strong>
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
