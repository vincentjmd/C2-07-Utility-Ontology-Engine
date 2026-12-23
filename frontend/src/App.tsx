import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useAppRouter } from './services/router';
import { PublicLandingPage } from './components/PublicLandingPage';
import { LoginPage } from './components/LoginPage';
import { AppHeader } from './components/AppHeader';
import { ControlRoomWorkspace } from './components/workspaces/ControlRoomWorkspace';
import { FieldEngineerWorkspace } from './components/workspaces/FieldEngineerWorkspace';
import { CustomerServiceWorkspace } from './components/workspaces/CustomerServiceWorkspace';
import { AuditorWorkspace } from './components/workspaces/AuditorWorkspace';
import { UnauthorizedView } from './components/workspaces/UnauthorizedView';
import type { TopologySyncOutcome } from './components/TopologyExplorer';
import { UniversalAssistantDrawer } from './components/UniversalAssistantDrawer';
import { api } from './services/api';
import { AuthSession, DEMO_PROFILES, DemoProfileKey } from './types/auth';
import {
  ChatMessage,
  DiscussedEntity,
  GatewayQueryResponse,
  WorkspaceAction,
  WorkspaceActionResult,
  WorkspaceContext,
  WorkspaceSnapshot,
} from './types/gateway';
import { GeoJSONFeatureCollection } from './types/gis';

interface AppProps {
  initialPath?: string;
  initialSession?: AuthSession | null;
}

const canAccessGisRole = (role?: string): boolean =>
  role === 'control_room' || role === 'field_engineer';

export const App: React.FC<AppProps> = ({ initialPath, initialSession }) => {
  const { currentPath, navigate } = useAppRouter();
  const [activePath, setActivePath] = useState<string>(initialPath || currentPath);

  useEffect(() => {
    if (initialPath) {
      setActivePath(initialPath);
    }
  }, [initialPath]);

  const handleNavigate = useCallback((to: string) => {
    setActivePath(to);
    navigate(to);
  }, [navigate]);

  // Authentication & Session State
  const [currentSession, setCurrentSession] = useState<AuthSession | null>(
    () => initialSession || api.getInitialSession()
  );
  const [isSwitchingProfile, setIsSwitchingProfile] = useState(false);
  const [isApiHealthy, setIsApiHealthy] = useState(true);

  // Role-Specific Navigation Tabs State
  const [crTab, setCrTab] = useState<'console' | 'dashboard' | 'topology' | 'audit'>('dashboard');
  const [feTab, setFeTab] = useState<'overview' | 'gis' | 'topology' | 'workorders'>('overview');
  const [csTab, setCsTab] = useState<'lookup' | 'complaints' | 'connections' | 'supplypath'>('lookup');
  const [auditorTab, setAuditorTab] = useState<'audit_log' | 'governance' | 'provenance'>('audit_log');

  // Conversational & Operational State
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isGatewayLoading, setIsGatewayLoading] = useState(false);
  const [isAssistantOpen, setIsAssistantOpen] = useState(false);
  const [isInlineAssistantCollapsed, setIsInlineAssistantCollapsed] = useState(false);
  const [isAuditorChatOpen, setIsAuditorChatOpen] = useState(true);
  const [isEvidenceOpen, setIsEvidenceOpen] = useState(false);
  const [selectedResponse, setSelectedResponse] = useState<GatewayQueryResponse | null>(null);
  const [filterAuditRequestId, setFilterAuditRequestId] = useState<string | null>(null);
  const [selectedWorkOrderId, setSelectedWorkOrderId] = useState<string | null>(null);
  const [selectedComplaintId, setSelectedComplaintId] = useState<string | null>(null);
  const [selectedConsumerId, setSelectedConsumerId] = useState<string | null>(null);
  const selectedWorkOrderIdRef = useRef<string | null>(null);
  const selectedComplaintIdRef = useRef<string | null>(null);
  const selectedConsumerIdRef = useRef<string | null>(null);
  const filterAuditRequestIdRef = useRef<string | null>(null);
  const candidateConsumerIdsRef = useRef<string[]>([]);
  const candidateEntitiesRef = useRef<Array<{ entity_type: string; id: string }>>([]);
  const rejectedEntityIdsRef = useRef<string[]>([]);
  const lastDeniedContextRef = useRef<{
    request_id?: string | null;
    query?: string;
    policy_decision?: string;
    denial_reason?: string;
    resolved_intent?: string | null;
  } | null>(null);
  const syncVersionRef = useRef<number>(0);

  type GenericSyncOutcome = {
    version: number;
    ok: boolean;
    selectedId?: string | null;
    division?: string;
    statusFilter?: string;
    reason?: string;
  };
  const pendingComponentSyncsRef = useRef<
    Record<
      string,
      { version: number; resolve: (outcome: GenericSyncOutcome) => void; timer: ReturnType<typeof setTimeout> }
    >
  >({});

  const resolvePendingSync = useCallback((channel: string, outcome: GenericSyncOutcome) => {
    const entry = pendingComponentSyncsRef.current[channel];
    if (entry && entry.version === outcome.version) {
      clearTimeout(entry.timer);
      delete pendingComponentSyncsRef.current[channel];
      entry.resolve(outcome);
    }
  }, []);

  const createSyncWaiter = useCallback(
    (channel: string, version: number, timeoutMs: number = 4000): Promise<GenericSyncOutcome> =>
      new Promise((resolve) => {
        const prev = pendingComponentSyncsRef.current[channel];
        if (prev) {
          clearTimeout(prev.timer);
          prev.resolve({ version: prev.version, ok: false, reason: 'Superseded by a newer workspace sync request.' });
          delete pendingComponentSyncsRef.current[channel];
        }
        const timer = setTimeout(() => {
          const cur = pendingComponentSyncsRef.current[channel];
          if (cur && cur.version === version) {
            delete pendingComponentSyncsRef.current[channel];
            resolve({ version, ok: false, reason: `Timed out waiting for ${channel} workspace view synchronization.` });
          }
        }, timeoutMs);
        pendingComponentSyncsRef.current[channel] = { version, resolve, timer };
      }),
    []
  );

  const handleDashboardSyncOutcome = useCallback(
    (o: GenericSyncOutcome) => resolvePendingSync('dashboard', o),
    [resolvePendingSync]
  );
  const handleWorkOrderSyncOutcome = useCallback(
    (o: GenericSyncOutcome) => resolvePendingSync('workorders', o),
    [resolvePendingSync]
  );
  const handleAuditSyncOutcome = useCallback(
    (o: GenericSyncOutcome) => resolvePendingSync('audit', o),
    [resolvePendingSync]
  );
  const handleCsSyncOutcome = useCallback(
    (o: GenericSyncOutcome) => resolvePendingSync('cs', o),
    [resolvePendingSync]
  );

  const [dashboardRefreshVersion, setDashboardRefreshVersion] = useState(0);
  const [dashboardSync, setDashboardSync] = useState<{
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
  } | null>(null);
  const [topologySync, setTopologySync] = useState<{
    version: number;
    id: string;
    mode: 'consumer' | 'substation' | 'feeder' | 'transformer';
  } | null>(null);
  const pendingTopologySyncRef = useRef<{
    version: number;
    resolve: (outcome: TopologySyncOutcome) => void;
    timer: ReturnType<typeof setTimeout>;
  } | null>(null);

  const handleTopologySyncOutcome = useCallback((outcome: TopologySyncOutcome) => {
    const pending = pendingTopologySyncRef.current;
    if (pending && pending.version === outcome.version) {
      clearTimeout(pending.timer);
      pendingTopologySyncRef.current = null;
      pending.resolve(outcome);
    }
  }, []);

  const workspaceSnapshotsRef = useRef<Record<string, WorkspaceSnapshot>>({});
  const handleWorkspaceSnapshotChange = useCallback((snap: WorkspaceSnapshot) => {
    workspaceSnapshotsRef.current[snap.active_tab] = snap;
  }, []);
  const [auditSync, setAuditSync] = useState<{
    version: number;
    overall_status?: string;
    policy_decision?: string;
    user_role?: string;
    selected_id?: string | null;
    search?: string;
    time_hint?: string;
    require_detail_open?: boolean;
    clear?: boolean;
  } | null>(null);
  const [workOrderSync, setWorkOrderSync] = useState<{
    version: number;
    status?: string;
    priority?: string;
    locality?: string;
    search?: string;
    selected_id?: string | null;
    clear?: boolean;
  } | null>(null);
  const [csSyncDirective, setCsSyncDirective] = useState<{
    version: number;
    action_type: string;
    target_tab?: string | null;
    entity_type?: string | null;
    filters?: Record<string, any>;
    selected_id?: string | null;
    result_payload?: Record<string, any> | null;
    clear?: boolean;
  } | null>(null);
  const [permissionSync, setPermissionSync] = useState<{
    version: number;
    payload?: Record<string, any> | null;
    filters?: Record<string, any>;
    clear?: boolean;
  } | null>(null);
  const [provenanceSync, setProvenanceSync] = useState<{
    version: number;
    selectedSchema?: string | null;
    payload?: Record<string, any> | null;
    clear?: boolean;
  } | null>(null);

  const updateSelectedWorkOrderId = useCallback((id: string | null) => {
    selectedWorkOrderIdRef.current = id;
    setSelectedWorkOrderId(id);
  }, []);
  const updateSelectedComplaintId = useCallback((id: string | null) => {
    selectedComplaintIdRef.current = id;
    setSelectedComplaintId(id);
  }, []);
  const updateSelectedConsumerId = useCallback((id: string | null) => {
    selectedConsumerIdRef.current = id;
    setSelectedConsumerId(id);
  }, []);
  const updateFilterAuditRequestId = useCallback((id: string | null) => {
    filterAuditRequestIdRef.current = id;
    setFilterAuditRequestId(id);
  }, []);

  const handleCloseAssistantDrawer = useCallback(() => {
    setIsAssistantOpen(false);
    // Clear ephemeral row/candidate selection so reopening drawer starts clean
    updateSelectedWorkOrderId(null);
    updateSelectedComplaintId(null);
    updateSelectedConsumerId(null);
    updateFilterAuditRequestId(null);
    candidateConsumerIdsRef.current = [];
    candidateEntitiesRef.current = [];
    rejectedEntityIdsRef.current = [];
  }, [
    updateSelectedWorkOrderId,
    updateSelectedComplaintId,
    updateSelectedConsumerId,
    updateFilterAuditRequestId,
  ]);
  const [csDirectoryContext, setCsDirectoryContext] = useState<{
    search?: string;
    division?: string;
    locality?: string;
    connectionStatus?: string;
    supplyStatus?: string;
  }>({});

  // GIS & Map State
  const [selectedArea, setSelectedArea] = useState('Siripuram');
  const [assetCollection, setAssetCollection] = useState<GeoJSONFeatureCollection | null>(null);
  const assetCollectionRef = useRef<GeoJSONFeatureCollection | null>(null);
  const [poleCollection, setPoleCollection] = useState<GeoJSONFeatureCollection | null>(null);
  const poleCollectionRef = useRef<GeoJSONFeatureCollection | null>(null);
  const updatePoleCollection = useCallback((next: GeoJSONFeatureCollection | null) => {
    poleCollectionRef.current = next;
    setPoleCollection(next);
  }, []);
  const [selectedTransformer, setSelectedTransformer] = useState<string | null>(null);
  const [mapCenter, setMapCenter] = useState<[number, number]>([17.723, 83.318]);
  const [mapZoom, setMapZoom] = useState<number>(13);
  const [isMapLoading, setIsMapLoading] = useState(false);
  const [mapError, setMapError] = useState<string | null>(null);
  const [highlightedAssetIds, setHighlightedAssetIds] = useState<string[]>([]);
  const [highlightStatusMap, setHighlightStatusMap] = useState<Record<string, string>>({});
  const [gisOutageStatusFilter, setGisOutageStatusFilter] = useState<'ALL' | 'ACTIVE' | 'RESTORED'>('ALL');
  const gisOutageStatusFilterRef = useRef<'ALL' | 'ACTIVE' | 'RESTORED'>('ALL');
  const gisFilterSourceRef = useRef<'ai' | 'manual'>('manual');
  const updateGisOutageStatusFilter = useCallback(
    (f: 'ALL' | 'ACTIVE' | 'RESTORED', source: 'ai' | 'manual' = 'manual') => {
      gisFilterSourceRef.current = source;
      gisOutageStatusFilterRef.current = f;
      setGisOutageStatusFilter(f);
    },
    []
  );
  const handleManualGisStatusFilterChange = useCallback(
    (f: 'ALL' | 'ACTIVE' | 'RESTORED') => {
      setHighlightedAssetIds([]);
      setHighlightStatusMap({});
      updateGisOutageStatusFilter(f, 'manual');
    },
    [updateGisOutageStatusFilter]
  );

  const displayedAssetCollection = useMemo<GeoJSONFeatureCollection | null>(() => {
    if (!assetCollection || gisOutageStatusFilter === 'ALL') {
      return assetCollection;
    }
    const targetHighlight = gisOutageStatusFilter === 'ACTIVE' ? 'OUTAGE_ACTIVE' : 'RESTORED';
    const hlSet = new Set(highlightedAssetIds);
    const useAiSubsetOnly = gisFilterSourceRef.current === 'ai' && hlSet.size > 0;
    const filteredFeatures = (assetCollection.features || []).filter((f) => {
      if (f.geometry?.type === 'Polygon' || (f.properties as any)?.asset_type === 'area_boundary') {
        return true;
      }
      if (useAiSubsetOnly) {
        return (
          hlSet.has(f.id) &&
          (highlightStatusMap[f.id] === targetHighlight ||
            (gisOutageStatusFilter === 'ACTIVE' && highlightStatusMap[f.id] === 'CONFLICT_AMBER'))
        );
      }
      const props = (f.properties || {}) as Record<string, any>;
      if (gisOutageStatusFilter === 'ACTIVE') {
        return (
          Number(props.active_outage_count ?? 0) > 0 ||
          (hlSet.has(f.id) &&
            (highlightStatusMap[f.id] === 'OUTAGE_ACTIVE' || highlightStatusMap[f.id] === 'CONFLICT_AMBER'))
        );
      }
      return (
        Number(props.restored_outage_count ?? 0) > 0 ||
        (hlSet.has(f.id) && highlightStatusMap[f.id] === 'RESTORED')
      );
    });
    return {
      ...assetCollection,
      features: filteredFeatures,
    };
  }, [assetCollection, gisOutageStatusFilter, highlightedAssetIds, highlightStatusMap]);

  // Operational Overview Numbers
  const [operationalSummary, setOperationalSummary] = useState({
    active_outages: 70,
    restored_outages: 230,
    cancelled_outages: 0,
    conflicts_detected: 1,
  });

  const selectedAreaRef = useRef(selectedArea);
  useEffect(() => {
    selectedAreaRef.current = selectedArea;
  }, [selectedArea]);

  // Periodic API health check
  const checkHealth = useCallback(async () => {
    try {
      const healthy = await api.checkHealth();
      setIsApiHealthy(healthy);
    } catch {
      setIsApiHealthy(false);
    }
  }, []);

  useEffect(() => {
    checkHealth();
    const interval = setInterval(checkHealth, 15000);
    return () => clearInterval(interval);
  }, [checkHealth]);

  // Load GIS Assets for selected area
  const loadGisAssets = useCallback(async (area: string): Promise<boolean> => {
    setIsMapLoading(true);
    setMapError(null);
    setPoleCollection(null);
    setSelectedTransformer(null);

    try {
      const data = await api.getAreaAssets(area);
      assetCollectionRef.current = data;
      setAssetCollection(data);

      const LOCALITY_CENTERS: Record<string, { center: [number, number]; zoom: number }> = {
        'Siripuram': { center: [17.723, 83.318], zoom: 14 },
        'Waltair Uplands': { center: [17.731, 83.328], zoom: 14 },
        'Madhurawada': { center: [17.805, 83.355], zoom: 14 },
        'MVP Colony': { center: [17.744, 83.336], zoom: 14 },
        'Gajuwaka': { center: [17.695, 83.210], zoom: 14 },
        'Kurmannapalem': { center: [17.682, 83.170], zoom: 14 },
        'Visakhapatnam': { center: [17.740, 83.260], zoom: 11 },
      };

      if (LOCALITY_CENTERS[area]) {
        setMapCenter(LOCALITY_CENTERS[area].center);
        setMapZoom(LOCALITY_CENTERS[area].zoom);
      } else if (data.features && data.features.length > 0) {
        const first = data.features[0];
        if (first.geometry.type === 'Point') {
          setMapCenter([first.geometry.coordinates[1], first.geometry.coordinates[0]]);
          setMapZoom(14);
        }
      }
      return true;
    } catch (err: any) {
      setMapError(err.message || 'Failed to load GIS assets for area');
      assetCollectionRef.current = null;
      setAssetCollection(null);
      return false;
    } finally {
      setIsMapLoading(false);
    }
  }, []);

  const isAreaAuthorizedForScope = (scope: string | undefined, area: string): boolean => {
    const sc = (scope || 'ALL').toUpperCase();
    if (sc === 'ALL' || area === 'Visakhapatnam') return true;
    const northAreas = ['Madhurawada', 'MVP Colony'];
    const southAreas = ['Gajuwaka', 'Kurmannapalem'];
    const centralAreas = ['Siripuram', 'Waltair Uplands'];
    if (sc === 'VISAKHAPATNAM-NORTH') return northAreas.includes(area);
    if (sc === 'VISAKHAPATNAM-SOUTH') return southAreas.includes(area);
    if (sc === 'VISAKHAPATNAM-CENTRAL') return centralAreas.includes(area);
    return true;
  };

  // Auto-load GIS assets on mount or session restore only for GIS-authorized roles & scope
  useEffect(() => {
    if (
      currentSession &&
      canAccessGisRole(currentSession.user_role) &&
      isAreaAuthorizedForScope(currentSession.division_scope, selectedArea) &&
      !assetCollection &&
      !isMapLoading &&
      !mapError
    ) {
      loadGisAssets(selectedArea);
    }
  }, [currentSession, assetCollection, isMapLoading, mapError, selectedArea, loadGisAssets]);

  // CSV export for area assets (respects active GIS outage status filter)
  const exportAreaAssetsCsv = () => {
    const exportCollection = displayedAssetCollection || assetCollection;
    if (!exportCollection || !exportCollection.features || exportCollection.features.length === 0) return;
    const escapeCsv = (val: any) => {
      if (val === null || val === undefined) return '""';
      const s = String(val).replace(/"/g, '""');
      return `"${s}"`;
    };
    const headers = ['Asset ID', 'Code / Name', 'Type', 'Division', 'Area', 'Latitude', 'Longitude', 'Status', 'Outage Status', 'Active Outage Count', 'Restored Outage Count'];
    const rows = exportCollection.features.map((f) => {
      const p: any = f.properties || {};
      const coords = f.geometry?.type === 'Point' ? f.geometry.coordinates : [];
      return [
        p.asset_id || p.transformer_id || p.pole_id || f.id,
        p.asset_code || p.transformer_code || p.pole_code || p.substation_name || p.area_name || f.id,
        p.asset_type || 'N/A',
        p.division_id || 'N/A',
        p.area_name || selectedArea,
        coords[1] ?? p.center_latitude ?? '',
        coords[0] ?? p.center_longitude ?? '',
        p.status || 'IN_SERVICE',
        p.outage_status || 'N/A',
        p.active_outage_count ?? 0,
        p.restored_outage_count ?? 0,
      ];
    });
    const csvContent = [headers.map(escapeCsv).join(','), ...rows.map((r) => r.map(escapeCsv).join(','))].join('\r\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `area_assets_${selectedArea.replace(/\s+/g, '_')}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  // Get workspace route for a role
  const getWorkspacePathForRole = (role: string): string => {
    switch (role) {
      case 'control_room':
        return '/app/control-room';
      case 'field_engineer':
        return '/app/field-engineer';
      case 'customer_service':
        return '/app/customer-service';
      case 'auditor':
        return '/app/auditor';
      default:
        return '/app/control-room';
    }
  };

  // Authenticate demo profile via backend demo-session or gated reviewer-session endpoint
  const handleAuthenticateProfile = async (profileKey: DemoProfileKey, accessCode?: string) => {
    setIsSwitchingProfile(true);
    try {
      const session = await api.switchDemoProfile(profileKey, accessCode);
      setCurrentSession(session);
      setIsApiHealthy(true);

      // Clear previous query state & reset drilldowns before loading role-appropriate views
      setMessages([]);
      setSelectedResponse(null);
      setSelectedTransformer(null);
      setPoleCollection(null);
      setAssetCollection(null);
      setMapError(null);
      setHighlightedAssetIds([]);
      setHighlightStatusMap({});
      updateSelectedWorkOrderId(null);
      updateSelectedComplaintId(null);
      updateSelectedConsumerId(null);
      updateFilterAuditRequestId(null);
      candidateConsumerIdsRef.current = [];
      candidateEntitiesRef.current = [];
      rejectedEntityIdsRef.current = [];
      lastDeniedContextRef.current = null;
      workspaceSnapshotsRef.current = {};
      setCsDirectoryContext({});
      setIsEvidenceOpen(false);
      Object.entries(pendingComponentSyncsRef.current).forEach(([k, entry]) => {
        clearTimeout(entry.timer);
        entry.resolve({ version: entry.version, ok: false, reason: 'Session context reset before workspace synchronization completed.' });
        delete pendingComponentSyncsRef.current[k];
      });
      if (pendingTopologySyncRef.current) {
        clearTimeout(pendingTopologySyncRef.current.timer);
        pendingTopologySyncRef.current.resolve({
          version: pendingTopologySyncRef.current.version,
          ok: false,
          mode: 'consumer',
          expectedId: '',
          loadedId: null,
          reason: 'Session context reset before topology synchronization completed.',
        });
        pendingTopologySyncRef.current = null;
      }
      setTopologySync(null);
      setAuditSync(null);
      setWorkOrderSync(null);
      setCsSyncDirective(null);
      setDashboardSync(null);
      setPermissionSync(null);
      setProvenanceSync(null);
      updateGisOutageStatusFilter('ALL');
      lastDeniedContextRef.current = null;
      setIsAssistantOpen(false);

      // Only GIS-authorized map roles preload geographic asset boundaries
      if (canAccessGisRole(session.user_role)) {
        if (session.division_scope === 'VISAKHAPATNAM-NORTH') {
          setSelectedArea('Madhurawada');
          loadGisAssets('Madhurawada');
        } else if (session.division_scope === 'VISAKHAPATNAM-SOUTH') {
          setSelectedArea('Gajuwaka');
          loadGisAssets('Gajuwaka');
        } else {
          setSelectedArea('Siripuram');
          loadGisAssets('Siripuram');
        }
      }

      // Add system welcome message
      const targetProfile = DEMO_PROFILES.find((p) => p.key === profileKey)!;
      const welcomeMsg: ChatMessage = {
        id: `sys-${Date.now()}`,
        role: 'assistant',
        content: `Switched demo identity to ${targetProfile.label} (${targetProfile.role}). Scoped to: ${targetProfile.division_scope}. Deterministic policy engine and data minimization boundaries re-enforced.`,
        timestamp: new Date().toISOString(),
      };
      setMessages([welcomeMsg]);

      // Redirect to role-specific workspace
      const targetWorkspace = getWorkspacePathForRole(session.user_role);
      handleNavigate(targetWorkspace);
    } catch (err: any) {
      console.error('Failed to authenticate demo profile:', err);
      throw err;
    } finally {
      setIsSwitchingProfile(false);
    }
  };

  // Sign out action: clear session and return to public landing page
  const handleLogout = () => {
    api.logout();
    setCurrentSession(null);
    setMessages([]);
    setSelectedResponse(null);
    setIsEvidenceOpen(false);
    setSelectedTransformer(null);
    setPoleCollection(null);
    setAssetCollection(null);
    setHighlightedAssetIds([]);
    setHighlightStatusMap({});
    updateSelectedWorkOrderId(null);
    updateSelectedComplaintId(null);
    updateSelectedConsumerId(null);
    updateFilterAuditRequestId(null);
    candidateConsumerIdsRef.current = [];
    candidateEntitiesRef.current = [];
    rejectedEntityIdsRef.current = [];
    lastDeniedContextRef.current = null;
    workspaceSnapshotsRef.current = {};
    setCsDirectoryContext({});
    setTopologySync(null);
    setAuditSync(null);
    setWorkOrderSync(null);
    setCsSyncDirective(null);
    setDashboardSync(null);
    setPermissionSync(null);
    setProvenanceSync(null);
    setIsAssistantOpen(false);
    handleNavigate('/');
  };

  // Transformer drilldown
  const handleSelectTransformer = async (transformerId: string) => {
    setSelectedTransformer(transformerId);
    try {
      const poleData = await api.getTransformerPoles(transformerId);
      setPoleCollection(poleData);
      if (poleData.features.length > 0 && poleData.features[0].geometry.type === 'Point') {
        const pCoord = poleData.features[0].geometry.coordinates;
        setMapCenter([pCoord[1], pCoord[0]]);
        setMapZoom(16);
      }
    } catch (err) {
      console.error('Failed to load poles for transformer:', err);
    }
  };

  // Conversational query submission
  const handleSendMessage = async (queryText: string) => {
    const userMsg: ChatMessage = {
      id: `usr-${Date.now()}`,
      role: 'user',
      content: queryText,
      timestamp: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setIsGatewayLoading(true);

    try {
      const recentMsgs = messages.slice(-6).map((m) => ({
        role: m.role,
        content: m.content.slice(0, 400),
        resolved_intent: m.response?.resolved_intent,
        policy_decision: m.response?.policy_decision,
        denial_reason:
          m.response?.policy_decision === 'DENY'
            ? m.response?.explanation?.slice(0, 220)
            : undefined,
        workspace_action_status: m.workspace_action_result?.status,
        selected_id: m.workspace_action_result?.selected_id ?? undefined,
        entity_ids: Array.isArray(m.response?.evidence?.source_record_ids)
          ? m.response!.evidence!.source_record_ids.slice(0, 6)
          : undefined,
      }));
      const roleStr = currentSession?.user_role || 'control_room';
      const isCsRole = roleStr === 'customer_service';
      const currentTab =
        roleStr === 'control_room'
          ? crTab
          : roleStr === 'field_engineer'
          ? feTab
          : roleStr === 'customer_service'
          ? csTab
          : auditorTab;

      const lastAssistantResp = [...messages].reverse().find((m) => m.role === 'assistant' && m.response)?.response;
      const lastAreaName = isCsRole
        ? undefined
        : lastAssistantResp?.visualization?.area_name ||
          lastAssistantResp?.evidence?.data?.metadata?.area_name ||
          lastAssistantResp?.evidence?.data?.area_name ||
          lastAssistantResp?.evidence?.data?.affected_area_name ||
          undefined;
      const lastAssetId = isCsRole
        ? undefined
        : lastAssistantResp?.network_context?.transformer_id ||
          lastAssistantResp?.evidence?.data?.transformer?.transformer_id ||
          lastAssistantResp?.evidence?.data?.transformer_id ||
          lastAssistantResp?.evidence?.data?.network_path?.transformer_id ||
          lastAssistantResp?.evidence?.data?.substation?.substation_id ||
          lastAssistantResp?.evidence?.data?.substation_id ||
          lastAssistantResp?.evidence?.data?.feeder?.feeder_id ||
          lastAssistantResp?.evidence?.data?.feeder_id ||
          lastAssistantResp?.evidence?.data?.pole?.pole_id ||
          lastAssistantResp?.evidence?.data?.pole_id ||
          undefined;

      // Extract bounded entity coreference memory from recent responses (insertion order = recency)
      const entityMap = new Map<string, DiscussedEntity>();
      const pushEntity = (type: string, id?: string | null) => {
        if (!id || typeof id !== 'string') return;
        const clean = id.trim();
        if (!clean || (isCsRole && !clean.startsWith('CONS-') && !clean.startsWith('CMP-'))) return;
        entityMap.delete(clean);
        entityMap.set(clean, { type, id: clean });
      };
      if (!isCsRole) {
        pushEntity('transformer', selectedTransformer);
      }
      pushEntity('consumer', selectedConsumerIdRef.current);
      pushEntity('work_order', selectedWorkOrderIdRef.current);
      pushEntity('complaint', selectedComplaintIdRef.current);
      for (const m of messages.slice(-6)) {
        const respData = m.response?.evidence?.data;
        const srcIds: string[] = m.response?.evidence?.source_record_ids || [];
        if (srcIds.length <= 6) {
          for (const sid of srcIds) {
            if (sid.startsWith('DTS-') || sid.startsWith('TR-')) pushEntity('transformer', sid);
            else if (sid.startsWith('FDR-')) pushEntity('feeder', sid);
            else if (sid.startsWith('SUB-')) pushEntity('substation', sid);
            else if (sid.startsWith('POL-')) pushEntity('pole', sid);
            else if (sid.startsWith('CONS-')) pushEntity('consumer', sid);
            else if (sid.startsWith('WO-')) pushEntity('work_order', sid);
            else if (sid.startsWith('CMP-')) pushEntity('complaint', sid);
          }
        }
        if (respData?.transformer?.transformer_id) pushEntity('transformer', respData.transformer.transformer_id);
        if (respData?.transformer_id) pushEntity('transformer', respData.transformer_id);
        if (respData?.network_path?.transformer_id) pushEntity('transformer', respData.network_path.transformer_id);
        if (respData?.feeder?.feeder_id) pushEntity('feeder', respData.feeder.feeder_id);
        if (respData?.feeder_id) pushEntity('feeder', respData.feeder_id);
        if (respData?.substation?.substation_id) pushEntity('substation', respData.substation.substation_id);
        if (respData?.substation_id) pushEntity('substation', respData.substation_id);
        if (respData?.pole?.pole_id) pushEntity('pole', respData.pole.pole_id);
        if (respData?.customer?.customer_id) pushEntity('consumer', respData.customer.customer_id);
        if (respData?.work_order?.work_order_id) pushEntity('work_order', respData.work_order.work_order_id);
        if (respData?.outage?.outage_id) pushEntity('outage', respData.outage.outage_id);
        if (respData?.complaint?.complaint_id) pushEntity('complaint', respData.complaint.complaint_id);
        if (respData?.audit_case_analysis?.request_id || respData?.request?.request_id) {
          pushEntity('audit_log', respData.audit_case_analysis?.request_id || respData.request?.request_id);
        }
        const textMatches = (m.content || '').match(/\b(?:DTS-VSP-\d+|TR-\d+|FDR-VSP-\d+|SUB-VSP-\d+|CONS-[A-Z0-9-]+|WO-[A-Z0-9-]+|OUT-[A-Z0-9-]+|CMP-[A-Z0-9-]+)\b/gi) || [];
        for (const tm of textMatches) {
          const up = tm.toUpperCase();
          if (up.startsWith('DTS-') || up.startsWith('TR-')) pushEntity('transformer', up);
          else if (up.startsWith('FDR-')) pushEntity('feeder', up);
          else if (up.startsWith('SUB-')) pushEntity('substation', up);
          else if (up.startsWith('CONS-')) pushEntity('consumer', up);
          else if (up.startsWith('WO-')) pushEntity('work_order', up);
          else if (up.startsWith('OUT-')) pushEntity('outage', up);
          else if (up.startsWith('CMP-')) pushEntity('complaint', up);
        }
      }

      const recentToolNames: string[] = [];
      for (const m of [...messages].reverse()) {
        const tools = m.response?.tools_used?.length
          ? m.response.tools_used
          : m.response?.resolved_intent
          ? [m.response.resolved_intent]
          : [];
        for (const t of tools) {
          if (!recentToolNames.includes(t)) recentToolNames.push(t);
        }
        if (recentToolNames.length >= 4) break;
      }

      const workspaceContext: WorkspaceContext = {
        role: currentSession?.user_role,
        division: currentSession?.division_scope,
        active_tab: currentTab,
        last_discussed_entities: Array.from(entityMap.values()).slice(-10),
        recent_tool_names: recentToolNames,
        selected_consumer_id: selectedConsumerIdRef.current,
        candidate_consumer_ids: candidateConsumerIdsRef.current,
        candidate_entities: candidateEntitiesRef.current,
        rejected_entity_ids: rejectedEntityIdsRef.current,
        consumer_search: csDirectoryContext.search,
        selected_work_order_id: isCsRole ? undefined : selectedWorkOrderIdRef.current,
        selected_complaint_id: selectedComplaintIdRef.current,
        selected_audit_request_id: roleStr === 'auditor' || roleStr === 'control_room' ? filterAuditRequestIdRef.current : undefined,
        last_denied_context: lastDeniedContextRef.current,
        active_filters: isCsRole
          ? {
              division: csDirectoryContext.division,
              connection_status: csDirectoryContext.connectionStatus,
              supply_status: csDirectoryContext.supplyStatus,
            }
          : {
              entity_type: lastAssistantResp?.evidence?.data?.entity_type,
              status_filter: lastAssistantResp?.evidence?.data?.status_filter,
            },
        recent_messages: recentMsgs,
      };
      if (!isCsRole) {
        workspaceContext.locality = selectedArea;
        workspaceContext.selected_asset_id = selectedTransformer;
        workspaceContext.selected_asset_type = selectedTransformer ? 'transformer' : undefined;
        workspaceContext.last_area_name = lastAreaName;
        workspaceContext.last_asset_id = lastAssetId;
      }

      const rawFeatures = assetCollection?.features || [];
      const featureFeatures = displayedAssetCollection?.features || [];
      const rawPointCount = rawFeatures.filter((f) => f?.geometry?.type === 'Point').length;
      const shownPointIds = featureFeatures
        .filter((f) => f?.geometry?.type === 'Point')
        .map((f) => f.id);
      const countByType = (t: string) =>
        featureFeatures.filter((f) => String(f?.properties?.asset_type || '').toLowerCase() === t).length;
      if (!isCsRole && (currentTab === 'console' || currentTab === 'gis' || currentTab === 'overview')) {
        const baseSnap = currentTab === 'overview' ? workspaceSnapshotsRef.current['overview'] : undefined;
        const poleList = poleCollection?.features || [];
        const tapCount = Math.max(1, Math.floor(poleList.length * 0.2));
        const inlinePoleCount = poleList.length > 0 ? Math.max(0, poleList.length - tapCount) : 0;
        const tapOffPoleCount = poleList.length > 0 ? Math.min(poleList.length, tapCount) : 0;
        const hlEntries = Object.values(highlightStatusMap || {});
        const hlRed = hlEntries.filter((s) => s === 'OUTAGE_ACTIVE').length;
        const hlAmber = hlEntries.filter((s) => s === 'CONFLICT_AMBER').length;
        const hlGreen = hlEntries.filter((s) => s === 'RESTORED').length;
        const hlBlue = Math.max(0, highlightedAssetIds.length - hlRed - hlAmber - hlGreen);
        workspaceContext.workspace_snapshot = {
          ...(baseSnap || {}),
          active_tab: currentTab,
          role: currentSession?.user_role,
          division_scope: currentSession?.division_scope,
          selected_area: selectedArea,
          outage_status_filter: gisOutageStatusFilterRef.current,
          filters: {
            area_name: selectedArea,
            status_filter: gisOutageStatusFilterRef.current,
          },
          visible_asset_ids: shownPointIds.slice(0, 50),
          excluded_non_active_count:
            gisOutageStatusFilterRef.current !== 'ALL'
              ? Math.max(0, rawPointCount - shownPointIds.length)
              : 0,
          loading: isMapLoading || Boolean(baseSnap?.loading),
          error: mapError || baseSnap?.error || null,
          map_assets_count: featureFeatures.length,
          map_boundaries_count: countByType('area_boundary'),
          map_transformers_count: countByType('transformer'),
          map_feeders_count: countByType('feeder'),
          map_substations_count: countByType('substation'),
          map_poles_count: poleList.length,
          highlighted_count: highlightedAssetIds.length,
          selected_asset_id: selectedTransformer,
          operational_summary: operationalSummary,
          active_legend: [
            { color: 'Purple', label: '33/11kV Substation', category: 'marker', active_count: countByType('substation') },
            { color: 'Indigo Dashed', label: '11kV Feeder Route', category: 'line', active_count: countByType('feeder') },
            { color: 'Green', label: 'Distribution Transformer (DTS)', category: 'marker', active_count: countByType('transformer') },
            { color: 'Blue Solid Line', label: 'LT Conductor Corridor (pole drilldown)', category: 'line', active_count: poleList.length > 0 ? 1 : 0 },
            { color: 'Blue Circle', label: 'In-Line Routing Pole (pole drilldown)', category: 'marker', active_count: inlinePoleCount },
            { color: 'Amber Circle', label: 'Service Tap-Off Pole (~4-5 Cons)', category: 'marker', active_count: tapOffPoleCount },
            { color: 'Blue Dashed Polygon', label: 'Spatial Query Extent Boundary', category: 'polygon', active_count: countByType('area_boundary') },
            { color: 'Red', label: 'Active Outage (Red ⚡)', category: 'highlight', active_count: hlRed },
            { color: 'Amber', label: 'Data Conflict (Amber ⚠)', category: 'highlight', active_count: hlAmber },
            { color: 'Green Check', label: 'Restored Incident (Green ✓)', category: 'highlight', active_count: hlGreen },
            { color: 'Blue Star', label: 'Query Highlight (Blue ★)', category: 'highlight', active_count: hlBlue },
          ],
        };
      } else if (workspaceSnapshotsRef.current[currentTab]) {
        const storedSnap = { ...workspaceSnapshotsRef.current[currentTab] };
        if (isCsRole && currentTab !== 'supplypath') {
          delete storedSnap.selected_asset_id;
          delete storedSnap.selected_area;
          delete storedSnap.map_assets_count;
          delete storedSnap.map_transformers_count;
          delete storedSnap.map_feeders_count;
          delete storedSnap.map_substations_count;
          delete storedSnap.map_poles_count;
        }
        workspaceContext.workspace_snapshot = storedSnap;
      }

      const resp: GatewayQueryResponse = await api.queryGateway(queryText, workspaceContext);
      const msgId = `ast-${Date.now()}`;

      if (resp.policy_decision === 'DENY' || resp.overall_status === 'DENIED') {
        lastDeniedContextRef.current = {
          request_id: resp.request_id,
          query: queryText,
          policy_decision: resp.policy_decision,
          denial_reason: resp.explanation,
          resolved_intent: resp.resolved_intent,
        };
      }

      // Track ordinal candidates across CS / Audit / generic entities ("the second one")
      const candIds = resp.evidence?.data?.candidate_consumer_ids;
      if (Array.isArray(candIds) && candIds.length > 0) {
        candidateConsumerIdsRef.current = candIds.map((c: any) => String(c));
      } else if (
        resp.resolved_intent === 'get_consumer_outage_status' ||
        resp.resolved_intent === 'get_consumer_upstream_hierarchy'
      ) {
        candidateConsumerIdsRef.current = [];
      }
      const netCands = resp.network_context?.candidate_entities;
      const auditCands = resp.evidence?.data?.candidate_audit_ids;
      if (Array.isArray(netCands) && netCands.length > 0) {
        candidateEntitiesRef.current = netCands
          .filter((ce: any) => ce && ce.id && ce.entity_type)
          .map((ce: any) => ({ entity_type: String(ce.entity_type), id: String(ce.id) }));
      } else if (Array.isArray(auditCands) && auditCands.length > 0) {
        candidateEntitiesRef.current = auditCands.map((id: any) => ({ entity_type: 'audit_log', id: String(id) }));
      } else if (Array.isArray(candIds) && candIds.length > 0) {
        candidateEntitiesRef.current = candIds.map((id: any) => ({ entity_type: 'consumer', id: String(id) }));
      } else if (resp.resolved_intent && resp.resolved_intent !== 'search_consumer_directory' && !resp.evidence?.data?.clarification_needed) {
        candidateEntitiesRef.current = [];
      }
      const metaRejIds = resp.execution_trace?.semantic_meta?.rejected_entity_ids;
      if (Array.isArray(metaRejIds)) {
        rejectedEntityIdsRef.current = Array.from(
          new Set(metaRejIds.map((rid: any) => String(rid).trim().toUpperCase()).filter(Boolean))
        );
      }

      if (resp.detected_conflicts && resp.detected_conflicts.length > 0) {
        setOperationalSummary((prev) => ({
          ...prev,
          conflicts_detected: prev.conflicts_detected + resp.detected_conflicts!.length,
        }));
      }

      // Process structured visualization actions from gateway
      let gisSyncSucceeded = true;
      const waRaw = resp.workspace_action;
      const followStFilter = Array.isArray(waRaw?.follow_up_actions)
        ? waRaw!.follow_up_actions.find((f) => typeof f?.filters?.status_filter === 'string')?.filters?.status_filter
        : undefined;
      const rawVizStFilter =
        (typeof waRaw?.filters?.status_filter === 'string' && waRaw.filters.status_filter) ||
        followStFilter ||
        resp.visualization?.status_filter ||
        '';
      const normVizStFilter = rawVizStFilter.trim().toUpperCase();
      const targetGisOutageFilter: 'ALL' | 'ACTIVE' | 'RESTORED' =
        normVizStFilter === 'ACTIVE'
          ? 'ACTIVE'
          : normVizStFilter === 'RESTORED'
          ? 'RESTORED'
          : 'ALL';

      if (resp.policy_decision === 'DENY' || resp.overall_status === 'DENIED' || !resp.visualization) {
        setHighlightedAssetIds([]);
        setHighlightStatusMap({});
        if (resp.policy_decision !== 'DENY' && resp.overall_status !== 'DENIED' && !resp.visualization && waRaw?.action_type === 'CLEAR_RELEVANT_FILTERS') {
          updateGisOutageStatusFilter('ALL');
        }
      } else {
        const viz = resp.visualization;
        const styling = viz.status_styling || viz.status_map || {};
        const loadedFeatureIds = new Set((assetCollection?.features || []).map((f) => f.id));
        const hasAllTargetAssets =
          !viz.asset_ids ||
          viz.asset_ids.length === 0 ||
          viz.asset_ids.every((id) => loadedFeatureIds.has(id));

        const syncMapExtentIfAuthorized = async (targetArea?: string, forceWhenMissing: boolean = false) => {
          if (!targetArea || !canAccessGisRole(currentSession?.user_role)) {
            return;
          }
          if (targetArea !== selectedArea || (forceWhenMissing && !hasAllTargetAssets)) {
            setSelectedArea(targetArea);
            const ok = await loadGisAssets(targetArea);
            if (!ok) gisSyncSucceeded = false;
          }
        };

        if (viz.action === 'FOCUS_LOCALITY' && viz.area_name) {
          await syncMapExtentIfAuthorized(viz.area_name, false);
          updateGisOutageStatusFilter(targetGisOutageFilter, 'ai');
          setHighlightedAssetIds(viz.asset_ids || []);
          setHighlightStatusMap(styling);
        } else if (viz.action === 'HIGHLIGHT_ASSETS' || viz.action === 'HIGHLIGHT_AFFECTED_ASSETS') {
          await syncMapExtentIfAuthorized(viz.area_name, true);
          updateGisOutageStatusFilter(targetGisOutageFilter, 'ai');
          setHighlightedAssetIds(viz.asset_ids || []);
          setHighlightStatusMap(styling);
        } else if (viz.action === 'SHOW_TOPOLOGY_PATH') {
          await syncMapExtentIfAuthorized(viz.area_name, true);
          updateGisOutageStatusFilter('ALL', 'ai');
          setHighlightedAssetIds(viz.asset_ids || []);
          setHighlightStatusMap(styling);
        } else if (viz.action === 'SHOW_COMPARISON_CHART') {
          if (viz.asset_ids && viz.asset_ids.length > 0) {
            setHighlightedAssetIds(viz.asset_ids);
            setHighlightStatusMap(styling);
          } else {
            setHighlightedAssetIds([]);
            setHighlightStatusMap({});
          }
        }
      }

      const featureColl = resp.evidence?.data?.features ? resp.evidence.data : resp.evidence?.features ? resp.evidence : null;
      if (canAccessGisRole(currentSession?.user_role) && featureColl && featureColl.features?.length > 0) {
        const isPoleLayer =
          resp.visualization?.asset_type === 'pole' ||
          featureColl.features.some((f: any) => f.properties?.asset_type === 'pole');
        if (isPoleLayer) {
          updatePoleCollection(featureColl);
        } else {
          updatePoleCollection(null);
          assetCollectionRef.current = featureColl;
          setAssetCollection(featureColl);
        }
        const pointFeat = featureColl.features.find((f: any) => f.geometry?.type === 'Point');
        if (pointFeat && pointFeat.geometry?.coordinates) {
          setMapCenter([pointFeat.geometry.coordinates[1], pointFeat.geometry.coordinates[0]]);
          setMapZoom(15);
        }
      }

      // Execute typed backend WorkspaceAction directive and record truthful WorkspaceActionResult
      let activeTabCursor: string = currentTab;
      const navigateTabIfAuthorized = (
        targetTab?: string | null
      ): { ok: boolean; switched: boolean; deniedReason?: string } => {
        if (!targetTab) return { ok: true, switched: false };
        const role = currentSession?.user_role;
        let switchedToDrawerTab = false;
        let switched = false;
        if (role === 'control_room' && (['console', 'dashboard', 'topology', 'audit'] as const).includes(targetTab as any)) {
          if (targetTab !== activeTabCursor) {
            switched = true;
            switchedToDrawerTab = targetTab !== 'console';
          }
          activeTabCursor = targetTab;
          setCrTab(targetTab as any);
          if (switchedToDrawerTab) setIsAssistantOpen(true);
          return { ok: true, switched };
        }
        if (role === 'field_engineer' && (['overview', 'gis', 'topology', 'workorders'] as const).includes(targetTab as any)) {
          if (targetTab !== activeTabCursor) {
            switched = true;
            switchedToDrawerTab = targetTab !== 'overview';
          }
          activeTabCursor = targetTab;
          setFeTab(targetTab as any);
          if (switchedToDrawerTab) setIsAssistantOpen(true);
          return { ok: true, switched };
        }
        if (role === 'customer_service' && (['lookup', 'complaints', 'connections', 'supplypath'] as const).includes(targetTab as any)) {
          if (targetTab !== activeTabCursor) {
            switched = true;
            switchedToDrawerTab = targetTab !== 'lookup';
          }
          activeTabCursor = targetTab;
          setCsTab(targetTab as any);
          if (switchedToDrawerTab) setIsAssistantOpen(true);
          return { ok: true, switched };
        }
        if (role === 'auditor' && (['audit_log', 'governance', 'provenance'] as const).includes(targetTab as any)) {
          if (targetTab !== activeTabCursor) {
            switched = true;
          }
          activeTabCursor = targetTab;
          setAuditorTab(targetTab as any);
          return { ok: true, switched };
        }
        return {
          ok: false,
          switched: false,
          deniedReason: `Target view '${targetTab}' is not available under the '${role || 'unknown'}' profile.`,
        };
      };

      const waitForTabRender = async (targetTab?: string | null) => {
        if (!targetTab) return;
        for (let i = 0; i < 8; i++) {
          await new Promise<void>((r) => setTimeout(r, 15));
          if (workspaceSnapshotsRef.current[targetTab] !== undefined) {
            return;
          }
        }
      };

      const executeWorkspaceAction = async (
        wa?: WorkspaceAction | null
      ): Promise<WorkspaceActionResult> => {
        if (!wa || wa.outcome_expectation === 'NOT_REQUIRED') {
          return {
            status: 'NOT_REQUIRED',
            action_type: wa?.action_type || 'NONE',
            target_tab: wa?.target_tab,
            summary: wa?.reason || 'No workspace filter update required.',
          };
        }
        if (wa.outcome_expectation === 'CLARIFICATION_REQUIRED') {
          return {
            status: 'CLARIFICATION_REQUIRED',
            action_type: wa.action_type,
            target_tab: wa.target_tab,
            summary: wa.reason || 'Clarification required before mutating workspace view.',
          };
        }
        if (wa.outcome_expectation === 'DENIED') {
          return {
            status: 'DENIED',
            action_type: wa.action_type,
            target_tab: wa.target_tab,
            summary: wa.reason || 'Restricted by policy; workspace controls unchanged.',
          };
        }

        const nextVer = ++syncVersionRef.current;
        const flt = wa.filters || {};

        if (wa.outcome_expectation === 'FAILED') {
          // Ensure failed lookup never leaves a stale inspected consumer card visible
          if (currentSession?.user_role === 'customer_service') {
            setCsSyncDirective({
              version: nextVer,
              action_type: 'CLEAR_RELEVANT_FILTERS',
              target_tab: wa.target_tab,
              entity_type: 'consumer',
              clear: false,
            });
          }
          return {
            status: 'FAILED',
            action_type: wa.action_type,
            target_tab: wa.target_tab,
            summary: wa.reason || 'Entity lookup failed; stale inspection cleared.',
          };
        }

        const navRes = navigateTabIfAuthorized(wa.target_tab);
        if (!navRes.ok) {
          return {
            status: 'DENIED',
            action_type: wa.action_type,
            target_tab: wa.target_tab,
            summary: navRes.deniedReason || 'Unauthorized target workspace navigation.',
          };
        }
        if (navRes.switched) {
          await waitForTabRender(wa.target_tab);
        }

        if (wa.action_type === 'NAVIGATE_TO_FEATURE') {
          const destLabel = wa.destination_label || wa.target_tab || 'target feature';
          if (Array.isArray(wa.follow_up_actions) && wa.follow_up_actions.length > 0) {
            const subSummaries: string[] = [];
            for (const sub of wa.follow_up_actions) {
              const subRes = await executeWorkspaceAction(sub);
              subSummaries.push(subRes.summary);
              if (subRes.status === 'FAILED' || subRes.status === 'DENIED') {
                return {
                  status: subRes.status,
                  action_type: wa.action_type,
                  target_tab: subRes.target_tab || wa.target_tab,
                  summary: `Opened ${destLabel}, but follow-up sync reported ${subRes.status}: ${subRes.summary}`,
                  applied_filters: subRes.applied_filters,
                  selected_id: subRes.selected_id,
                  entity_ids: subRes.entity_ids,
                };
              }
            }
            const lastSub = wa.follow_up_actions[wa.follow_up_actions.length - 1];
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: `Opened ${destLabel}. ${subSummaries.join(' ')}`,
              applied_filters: lastSub?.filters || flt,
              selected_id: lastSub?.selected_id ?? wa.selected_id,
              entity_ids: lastSub?.entity_ids ?? wa.entity_ids,
            };
          }
          return {
            status: 'APPLIED',
            action_type: wa.action_type,
            target_tab: wa.target_tab,
            summary: wa.reason || `Navigated to ${destLabel}.`,
          };
        }

        switch (wa.action_type) {
          case 'APPLY_FILTERS':
          case 'SEARCH_ENTITY':
          case 'SELECT_ENTITY':
          case 'OPEN_DETAILS':
          case 'SYNC_CONSUMER_DIRECTORY':
          case 'SELECT_CONSUMER_LOOKUP': {
            if (wa.selected_id) {
              updateSelectedConsumerId(wa.selected_id);
            }
            setCsDirectoryContext({
              search: typeof flt.query === 'string' && flt.query ? flt.query : undefined,
              division: undefined,
              locality:
                typeof flt.locality === 'string' && flt.locality !== 'ALL'
                  ? flt.locality
                  : undefined,
              connectionStatus:
                typeof flt.connection_status === 'string' && flt.connection_status !== 'ALL'
                  ? flt.connection_status
                  : undefined,
              supplyStatus:
                typeof flt.supply_status === 'string' && flt.supply_status !== 'ALL'
                  ? flt.supply_status
                  : undefined,
            });
            const waitCs =
              currentSession?.user_role === 'customer_service'
                ? createSyncWaiter('cs', nextVer, 4000)
                : null;
            setCsSyncDirective({
              version: nextVer,
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              entity_type: wa.entity_type,
              filters: flt,
              selected_id: wa.selected_id,
              result_payload: wa.result_payload,
            });
            if (waitCs) {
              const out = await waitCs;
              if (!out.ok) {
                return {
                  status: 'FAILED',
                  action_type: wa.action_type,
                  target_tab: wa.target_tab,
                  summary: out.reason || 'Consumer view synchronization failed.',
                  applied_filters: flt,
                  selected_id: out.selectedId ?? null,
                };
              }
            }
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Synchronized Consumer Directory & Lookup state.',
              applied_filters: flt,
              selected_id: wa.selected_id,
              entity_ids: wa.entity_ids,
            };
          }
          case 'SYNC_COMPLAINT_LIST':
          case 'SYNC_TABLE_RESULTS':
          case 'SELECT_TABLE_ROW': {
            const isWorkOrder =
              wa.entity_type === 'work_order' ||
              wa.target_tab === 'workorders' ||
              currentSession?.user_role === 'field_engineer';
            if (isWorkOrder && (wa.entity_type === 'work_order' || wa.target_tab === 'workorders')) {
              const waitWo = createSyncWaiter('workorders', nextVer, 4000);
              setWorkOrderSync({
                version: nextVer,
                status: typeof flt.status === 'string' ? flt.status : 'ALL',
                priority: typeof flt.priority === 'string' ? flt.priority : 'ALL',
                locality: typeof flt.locality === 'string' ? flt.locality : 'ALL',
                search: typeof flt.search === 'string' ? flt.search : '',
                selected_id: wa.selected_id,
              });
              const out = await waitWo;
              if (!out.ok) {
                return {
                  status: 'FAILED',
                  action_type: wa.action_type,
                  target_tab: wa.target_tab,
                  summary: out.reason || 'Work Orders view failed to verify rendered row.',
                  applied_filters: flt,
                  selected_id: out.selectedId ?? null,
                };
              }
              return {
                status: 'APPLIED',
                action_type: wa.action_type,
                target_tab: wa.target_tab,
                summary: wa.reason || 'Synchronized Work Orders view.',
                applied_filters: flt,
                selected_id: out.selectedId ?? wa.selected_id,
                entity_ids: wa.entity_ids,
              };
            }
            const waitCmp =
              currentSession?.user_role === 'customer_service'
                ? createSyncWaiter('cs', nextVer, 4000)
                : null;
            setCsSyncDirective({
              version: nextVer,
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              entity_type: wa.entity_type || 'complaint',
              filters: flt,
              selected_id: wa.selected_id,
              result_payload: wa.result_payload,
            });
            if (waitCmp) {
              const out = await waitCmp;
              if (!out.ok) {
                return {
                  status: 'FAILED',
                  action_type: wa.action_type,
                  target_tab: wa.target_tab,
                  summary: out.reason || 'Complaint Dockets view failed to synchronize.',
                  applied_filters: flt,
                  selected_id: null,
                };
              }
            }
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Synchronized Complaint Dockets list.',
              applied_filters: flt,
              selected_id: wa.selected_id,
              entity_ids: wa.entity_ids,
            };
          }
          case 'SYNC_AUDIT_FILTERS': {
            const requireDetailOpen = Boolean(wa.result_payload?.require_detail_open);
            if (requireDetailOpen && !wa.selected_id) {
              return {
                status: 'FAILED',
                action_type: wa.action_type,
                target_tab: wa.target_tab,
                summary: 'Requested opening a specific audit record detail, but no matching record ID was resolved.',
                applied_filters: flt,
                selected_id: null,
              };
            }
            if (wa.selected_id) {
              updateFilterAuditRequestId(wa.selected_id);
            }
            const waitAud = createSyncWaiter('audit', nextVer, 4000);
            setAuditSync({
              version: nextVer,
              overall_status: typeof flt.overall_status === 'string' ? flt.overall_status : 'ALL',
              policy_decision: typeof flt.policy_decision === 'string' ? flt.policy_decision : 'ALL',
              user_role: typeof flt.user_role === 'string' ? flt.user_role : 'ALL',
              selected_id: wa.selected_id,
              search: typeof flt.search === 'string' ? flt.search : undefined,
              time_hint: typeof flt.time_hint === 'string' ? flt.time_hint : undefined,
              require_detail_open: requireDetailOpen,
            });
            const out = await waitAud;
            if (!out.ok || (requireDetailOpen && !out.selectedId)) {
              return {
                status: 'FAILED',
                action_type: wa.action_type,
                target_tab: wa.target_tab,
                summary: out.reason || 'Audit Log detail view failed to open requested record.',
                applied_filters: flt,
                selected_id: out.selectedId ?? null,
              };
            }
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Synchronized Audit Log filters.',
              applied_filters: flt,
              selected_id: out.selectedId ?? wa.selected_id,
              entity_ids: wa.entity_ids,
            };
          }
          case 'SELECT_WORK_ORDER': {
            const waitWo = createSyncWaiter('workorders', nextVer, 4000);
            setWorkOrderSync({
              version: nextVer,
              status: typeof flt.status === 'string' ? flt.status : 'ALL',
              priority: typeof flt.priority === 'string' ? flt.priority : 'ALL',
              locality: typeof flt.locality === 'string' ? flt.locality : 'ALL',
              search: typeof flt.search === 'string' ? flt.search : '',
              selected_id: wa.selected_id,
            });
            const out = await waitWo;
            if (!out.ok) {
              return {
                status: 'FAILED',
                action_type: wa.action_type,
                target_tab: wa.target_tab,
                summary: out.reason || 'Work Orders view failed to verify selection.',
                applied_filters: flt,
                selected_id: out.selectedId ?? null,
              };
            }
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Synchronized Work Orders view.',
              applied_filters: flt,
              selected_id: wa.selected_id,
            };
          }
          case 'SYNC_TOPOLOGY_VIEW': {
            if (!wa.selected_id) {
              return {
                status: 'NOT_REQUIRED',
                action_type: wa.action_type,
                summary: 'No target asset ID to load into Topology Explorer.',
              };
            }
            const upId = wa.selected_id.toUpperCase();
            const topoMode: 'consumer' | 'substation' | 'feeder' | 'transformer' =
              flt.mode === 'feeder' || upId.startsWith('FDR-')
                ? 'feeder'
                : flt.mode === 'transformer' || upId.startsWith('DTS-') || upId.startsWith('TR-')
                ? 'transformer'
                : flt.mode === 'substation' || upId.startsWith('SUB-')
                ? 'substation'
                : 'consumer';
            const role = currentSession?.user_role;
            if (role !== 'control_room' && role !== 'field_engineer' && role !== 'customer_service') {
              return {
                status: 'DENIED',
                action_type: wa.action_type,
                target_tab: wa.target_tab,
                summary: 'Topology Explorer is not available for the active role.',
                applied_filters: flt,
                selected_id: null,
              };
            }
            if (role === 'customer_service' && topoMode !== 'consumer') {
              return {
                status: 'DENIED',
                action_type: wa.action_type,
                target_tab: wa.target_tab,
                summary: 'Infrastructure topology view is restricted for Customer Service.',
                applied_filters: flt,
                selected_id: null,
              };
            }
            const requiredTopoTab = role === 'customer_service' ? 'supplypath' : 'topology';
            if (activeTabCursor !== requiredTopoTab) {
              const tabRes = navigateTabIfAuthorized(requiredTopoTab);
              if (!tabRes.ok) {
                return {
                  status: 'DENIED',
                  action_type: wa.action_type,
                  target_tab: requiredTopoTab,
                  summary: tabRes.deniedReason || 'Topology Explorer is not available for the active role.',
                  applied_filters: flt,
                  selected_id: null,
                };
              }
              await waitForTabRender(requiredTopoTab);
            }
            const expectedId = wa.selected_id;
            const waitForSync = new Promise<TopologySyncOutcome>((resolve) => {
              if (pendingTopologySyncRef.current) {
                clearTimeout(pendingTopologySyncRef.current.timer);
                pendingTopologySyncRef.current.resolve({
                  version: pendingTopologySyncRef.current.version,
                  ok: false,
                  mode: topoMode,
                  expectedId,
                  loadedId: null,
                  reason: 'Superseded by a newer topology sync request.',
                });
              }
              const timer = setTimeout(() => {
                if (pendingTopologySyncRef.current?.version === nextVer) {
                  pendingTopologySyncRef.current = null;
                  resolve({
                    version: nextVer,
                    ok: false,
                    mode: topoMode,
                    expectedId,
                    loadedId: null,
                    reason: `Timed out waiting for Topology Explorer to load ${expectedId}.`,
                  });
                }
              }, 8000);
              pendingTopologySyncRef.current = { version: nextVer, resolve, timer };
            });

            setTopologySync({
              version: nextVer,
              id: expectedId,
              mode: topoMode,
            });

            const syncOutcome = await waitForSync;
            if (!syncOutcome.ok) {
              return {
                status: 'FAILED',
                action_type: wa.action_type,
                target_tab: wa.target_tab,
                summary:
                  syncOutcome.reason ||
                  `Topology Explorer failed to synchronize ${expectedId}.`,
                applied_filters: flt,
                selected_id: syncOutcome.loadedId,
                entity_ids: wa.entity_ids,
              };
            }
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary:
                wa.reason ||
                `Synchronized Topology Explorer with ${syncOutcome.loadedId || expectedId}.`,
              applied_filters: flt,
              selected_id: syncOutcome.loadedId || expectedId,
              entity_ids: wa.entity_ids,
            };
          }
          case 'SYNC_DASHBOARD_METRICS':
          case 'SYNC_CHART_DATA':
          case 'REFRESH_DASHBOARD':
          case 'REFRESH_WORKSPACE': {
            const chartObj = wa.result_payload?.visualization?.chart_data || null;
            const divVal =
              typeof flt.division === 'string' && flt.division
                ? flt.division
                : wa.division_scope || undefined;
            const reqStFilter =
              typeof flt.status_filter === 'string' && flt.status_filter
                ? flt.status_filter.trim().toUpperCase()
                : undefined;
            const waitDash =
              currentSession?.user_role === 'control_room' &&
              (wa.target_tab === 'dashboard' || activeTabCursor === 'dashboard')
                ? createSyncWaiter('dashboard', nextVer, 4000)
                : null;
            setDashboardRefreshVersion((v) => v + 1);
            setDashboardSync({
              version: nextVer,
              division: divVal,
              statusFilter: reqStFilter || 'ALL',
              chartData: chartObj,
            });
            if (waitDash) {
              const out = await waitDash;
              const divMismatch = Boolean(divVal && divVal !== 'ALL' && out.division && out.division !== divVal);
              const statusMismatch = Boolean(
                reqStFilter && reqStFilter !== 'ALL' && out.statusFilter !== reqStFilter
              );
              if (!out.ok || divMismatch || statusMismatch) {
                return {
                  status: 'FAILED',
                  action_type: wa.action_type,
                  target_tab: wa.target_tab,
                  summary:
                    out.reason ||
                    (statusMismatch
                      ? `Dashboard status filter '${reqStFilter}' could not be verified (got '${out.statusFilter || 'ALL'}').`
                      : divMismatch
                      ? `Dashboard division filter '${divVal}' could not be verified (got '${out.division}').`
                      : 'Dashboard metrics failed to synchronize.'),
                  applied_filters: { ...flt, ...(out.statusFilter ? { status_filter: out.statusFilter } : {}) },
                };
              }
            }
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Synchronized dashboard metrics and analytics view.',
              applied_filters: { ...flt, ...(reqStFilter ? { status_filter: reqStFilter } : {}) },
            };
          }
          case 'SYNC_PERMISSION_VIEW': {
            setPermissionSync({
              version: nextVer,
              payload: wa.result_payload || null,
              filters: flt,
            });
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Synchronized Access Governance permission view.',
              applied_filters: flt,
            };
          }
          case 'SYNC_PROVENANCE_VIEW': {
            const sch = wa.selected_id || (typeof flt.schema_name === 'string' && flt.schema_name !== 'ALL' ? flt.schema_name : null);
            setDashboardRefreshVersion((v) => v + 1);
            setDashboardSync({
              version: nextVer,
              selectedSchema: sch,
            });
            setProvenanceSync({
              version: nextVer,
              selectedSchema: sch,
              payload: wa.result_payload || null,
            });
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Synchronized Data Provenance & Schema Health view.',
              applied_filters: flt,
              selected_id: sch,
            };
          }
          case 'CLEAR_RELEVANT_FILTERS': {
            if (wa.entity_type === 'work_order' || wa.target_tab === 'workorders') {
              updateSelectedWorkOrderId(null);
              setWorkOrderSync({ version: nextVer, clear: true });
            } else if (wa.entity_type === 'audit_log' || wa.target_tab === 'audit' || wa.target_tab === 'audit_log') {
              updateFilterAuditRequestId(null);
              setAuditSync({ version: nextVer, clear: true });
            } else if (wa.entity_type === 'complaint' || wa.entity_type === 'consumer') {
              updateSelectedComplaintId(null);
              updateSelectedConsumerId(null);
              setCsDirectoryContext({});
              setCsSyncDirective({
                version: nextVer,
                action_type: 'CLEAR_RELEVANT_FILTERS',
                target_tab: wa.target_tab,
                entity_type: wa.entity_type,
                clear: true,
              });
            } else {
              updateGisOutageStatusFilter('ALL');
              setDashboardSync({ version: nextVer, clear: true });
            }
            return {
              status: 'APPLIED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: wa.reason || 'Cleared relevant workspace filters.',
              applied_filters: flt,
            };
          }
          case 'SYNC_GIS_VIEW':
          case 'HIGHLIGHT_ASSETS': {
            if (!canAccessGisRole(currentSession?.user_role)) {
              return {
                status: 'DENIED',
                action_type: wa.action_type,
                summary: 'GIS map synchronization not authorized for caller role.',
              };
            }
            const reqGisSt =
              typeof flt.status_filter === 'string' && flt.status_filter
                ? flt.status_filter.trim().toUpperCase()
                : undefined;
            if (reqGisSt === 'ACTIVE' || reqGisSt === 'RESTORED') {
              if (gisOutageStatusFilterRef.current !== reqGisSt) {
                updateGisOutageStatusFilter(reqGisSt as 'ACTIVE' | 'RESTORED', 'ai');
              }
            }
            const filterVerified =
              !reqGisSt ||
              reqGisSt === 'ALL' ||
              gisOutageStatusFilterRef.current === reqGisSt;
            const rawPts = (assetCollectionRef.current?.features || []).filter((f) => f.geometry?.type === 'Point');
            const polePts = (poleCollectionRef.current?.features || []).filter((f) => f.geometry?.type === 'Point');
            const combinedPts = [...rawPts, ...polePts];
            const stMap = resp.visualization?.status_styling || resp.visualization?.status_map || {};
            const expectedHl = reqGisSt === 'RESTORED' ? 'RESTORED' : 'OUTAGE_ACTIVE';
            const hlIdSet = new Set(wa.entity_ids || []);
            const filteredVisibleIds =
              reqGisSt === 'ACTIVE' || reqGisSt === 'RESTORED'
                ? rawPts.filter((f) => hlIdSet.has(f.id) && stMap[f.id] === expectedHl).map((f) => f.id)
                : rawPts.map((f) => f.id);
            const excludedCnt =
              reqGisSt === 'ACTIVE' || reqGisSt === 'RESTORED'
                ? Math.max(0, rawPts.length - filteredVisibleIds.length)
                : 0;
            const targetAssetsMissing =
              (wa.entity_ids || []).length > 0 &&
              combinedPts.length > 0 &&
              !combinedPts.some((f) => hlIdSet.has(f.id));
            const ok = gisSyncSucceeded && filterVerified && !targetAssetsMissing;
            return {
              status: ok ? 'APPLIED' : 'FAILED',
              action_type: wa.action_type,
              target_tab: wa.target_tab,
              summary: !gisSyncSucceeded
                ? 'GIS map asset layer failed to load.'
                : targetAssetsMissing
                ? 'Expected GIS asset highlights did not match loaded map features.'
                : !filterVerified
                ? `GIS outage filter '${reqGisSt}' could not be applied.`
                : wa.reason || 'Synchronized GIS map highlight, extent & status filter.',
              applied_filters: {
                ...flt,
                status_filter: gisOutageStatusFilterRef.current,
                excluded_non_matching_count: excludedCnt,
              },
              selected_id: wa.selected_id,
              entity_ids: reqGisSt === 'ACTIVE' || reqGisSt === 'RESTORED' ? filteredVisibleIds : wa.entity_ids,
            };
          }
          default:
            return {
              status: 'NOT_REQUIRED',
              action_type: wa.action_type,
              summary: wa.reason || 'No workspace action required.',
            };
        }
      };

      const actionResult = await executeWorkspaceAction(resp.workspace_action);
      const assistantMsg: ChatMessage = {
        id: msgId,
        role: 'assistant',
        content: resp.answer || resp.explanation,
        timestamp: new Date().toISOString(),
        response: resp,
        workspace_action_result: actionResult,
      };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err: any) {
      const rawMsg = String(err?.message || '');
      const hasInternalDetails = /\[SQL:|INSERT\s+INTO|SELECT\s+|postgresql|psycopg|asyncpg|Traceback|\[parameters:|HTTP\s+500/i.test(rawMsg);
      const isPlannerUnavailable = /LLM intent resolution error|Conversational planner/i.test(rawMsg);
      const safeMsg = hasInternalDetails || !rawMsg.trim()
        ? 'The gateway could not complete your request due to a temporary internal error. No internal system details were exposed.'
        : isPlannerUnavailable
        ? `Unable to route query "${queryText.slice(0, 100)}" because the conversational planner is temporarily unavailable. No operational tools ran and no records were modified.`
        : rawMsg;
      const errMsg: ChatMessage = {
        id: `err-${Date.now()}`,
        role: 'assistant',
        content: safeMsg,
        timestamp: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, errMsg]);
    } finally {
      setIsGatewayLoading(false);
    }
  };

  const handleInspectEvidence = (response: GatewayQueryResponse) => {
    setSelectedResponse(response);
    setIsEvidenceOpen(true);
  };

  const handleLocateAsset = (_assetId: string, lat?: number, lon?: number) => {
    if (currentSession?.user_role === 'field_engineer') {
      setFeTab('gis');
    } else if (currentSession?.user_role === 'control_room') {
      setCrTab('console');
    }
    if (lat !== undefined && lon !== undefined) {
      setMapCenter([lat, lon]);
      setMapZoom(16);
    }
  };

  const handleSelectAuditLog = (requestId: string) => {
    updateFilterAuditRequestId(requestId);
    if (currentSession?.user_role === 'auditor') {
      setAuditorTab('audit_log');
    } else {
      setCrTab('audit');
    }
  };

  const focusInlineAssistantInput = () => {
    setTimeout(() => {
      const el = document.querySelector<HTMLInputElement>('[data-testid="assistant-chat-input"]');
      el?.focus();
    }, 30);
  };

  // ROUTE RESOLUTION
  const route = activePath.toLowerCase();

  // 1. Public Landing Page
  if (route === '/' || route === '') {
    return (
      <PublicLandingPage
        onNavigateLogin={() => handleNavigate('/login')}
      />
    );
  }

  // 2. Dedicated Login Page
  if (route === '/login') {
    return (
      <LoginPage
        onBackToLanding={() => handleNavigate('/')}
        onAuthenticateProfile={handleAuthenticateProfile}
      />
    );
  }

  // 3. Authenticated Application Workspaces (/app/*)
  if (route.startsWith('/app')) {
    // If not authenticated, redirect to login page
    if (!currentSession) {
      return (
        <LoginPage
          onBackToLanding={() => handleNavigate('/')}
          onAuthenticateProfile={handleAuthenticateProfile}
        />
      );
    }

    const userRole = currentSession.user_role;

    // Check Role vs Workspace Matching
    const isControlRoomRoute = route.includes('/app/control-room');
    const isFieldEngineerRoute = route.includes('/app/field-engineer');
    const isCustomerServiceRoute = route.includes('/app/customer-service');
    const isAuditorRoute = route.includes('/app/auditor');

    // Access Denied Check
    const isUnauthorized =
      (isControlRoomRoute && userRole !== 'control_room') ||
      (isFieldEngineerRoute && userRole !== 'field_engineer') ||
      (isCustomerServiceRoute && userRole !== 'customer_service') ||
      (isAuditorRoute && userRole !== 'auditor');

    if (isUnauthorized) {
      const authorizedPath = getWorkspacePathForRole(userRole);
      return (
        <div className="min-h-screen bg-[#f1f5f7] text-[#172630] flex flex-col font-sans">
          <AppHeader
            session={currentSession}
            activeTab="console"
            onTabChange={() => {}}
            onLogout={handleLogout}
            onProfileChange={handleAuthenticateProfile}
            isOnline={isApiHealthy}
            switchingProfile={isSwitchingProfile}
          />
          <UnauthorizedView
            session={currentSession}
            targetPath={route}
            onNavigateAuthorized={() => handleNavigate(authorizedPath)}
            onLogout={handleLogout}
          />
        </div>
      );
    }

    const activeProfile =
      DEMO_PROFILES.find((p) => p.key === currentSession.profileKey) || DEMO_PROFILES[0];

    const hasInlineAssistant =
      (userRole === 'control_room' && crTab === 'console') ||
      (userRole === 'field_engineer' && feTab === 'overview') ||
      (userRole === 'customer_service' && csTab === 'lookup') ||
      userRole === 'auditor';

    const isUnifiedAssistantOpen =
      userRole === 'auditor'
        ? isAuditorChatOpen
        : hasInlineAssistant
        ? !isInlineAssistantCollapsed
        : isAssistantOpen;

    const openUnifiedAssistant = () => {
      if (userRole === 'auditor') {
        setIsAuditorChatOpen(true);
      } else if (hasInlineAssistant) {
        setIsInlineAssistantCollapsed(false);
      } else {
        setIsAssistantOpen(true);
      }
      focusInlineAssistantInput();
    };

    const closeUnifiedAssistant = () => {
      if (userRole === 'auditor') {
        setIsAuditorChatOpen(false);
      } else if (hasInlineAssistant) {
        setIsInlineAssistantCollapsed(true);
      } else {
        handleCloseAssistantDrawer();
      }
    };

    const activeFeatureMeta = (() => {
      if (userRole === 'control_room') {
        const labels: Record<string, string> = {
          dashboard: 'Grid Dashboard',
          console: 'Operational Console',
          topology: 'Topology Explorer',
          audit: 'Governance & Audit Trace',
        };
        return {
          tab: crTab,
          label: labels[crTab] || 'Control Room',
          ctx: `${selectedArea}${selectedTransformer ? ` · ${selectedTransformer}` : ''}`,
        };
      }
      if (userRole === 'field_engineer') {
        const labels: Record<string, string> = {
          overview: 'Field Overview',
          gis: 'Local GIS',
          topology: 'Asset Topology',
          workorders: 'Work Orders',
        };
        return {
          tab: feTab,
          label: labels[feTab] || 'Field Operations',
          ctx: `${selectedArea}${selectedWorkOrderId ? ` · ${selectedWorkOrderId}` : selectedTransformer ? ` · ${selectedTransformer}` : ''}`,
        };
      }
      if (userRole === 'customer_service') {
        const labels: Record<string, string> = {
          lookup: 'Customer Lookup',
          complaints: 'Complaint History',
          connections: 'Consumer Directory',
          supplypath: 'Supply Path',
        };
        return {
          tab: csTab,
          label: labels[csTab] || 'Customer Support',
          ctx: selectedConsumerId
            ? `Consumer ${selectedConsumerId}`
            : selectedComplaintId
            ? `Complaint ${selectedComplaintId}`
            : 'PII Minimized Scope',
        };
      }
      const audLabels: Record<string, string> = {
        audit_log: 'Audit Overview',
        governance: 'Access Governance',
        provenance: 'Data Provenance',
      };
      return {
        tab: auditorTab,
        label: audLabels[auditorTab] || 'Auditor',
        ctx: filterAuditRequestId ? `Request ${filterAuditRequestId.slice(0, 8)}` : 'Circle-Wide Read-Only',
      };
    })();

    const handleHeaderAssistantToggle = () => {
      if (userRole === 'auditor') {
        setIsAuditorChatOpen((prev) => !prev);
      } else if (hasInlineAssistant) {
        setIsInlineAssistantCollapsed((prev) => !prev);
      } else {
        setIsAssistantOpen((prev) => {
          const next = !prev;
          if (next) focusInlineAssistantInput();
          return next;
        });
      }
    };

    const handleRoleTabChange = (nextTab: any) => {
      if (userRole === 'control_room') setCrTab(nextTab);
      else if (userRole === 'field_engineer') setFeTab(nextTab);
      else if (userRole === 'customer_service') setCsTab(nextTab);
      else setAuditorTab(nextTab);
    };

    // Unified Enterprise Shell: Horizontal Top Engineering Navigation + Full-Width Fluid Workspace + Collapsible Resizable Right AI Assistant
    return (
      <div className="flex flex-col h-screen w-screen bg-[#f1f5f7] text-[#172630] overflow-hidden font-sans">
        <div className="flex-1 flex flex-col min-w-0 h-full overflow-hidden">
          <AppHeader
            session={currentSession}
            activeTab={activeFeatureMeta.tab}
            onTabChange={handleRoleTabChange}
            onLogout={handleLogout}
            onProfileChange={handleAuthenticateProfile}
            isOnline={isApiHealthy}
            switchingProfile={isSwitchingProfile}
            isAssistantOpen={isUnifiedAssistantOpen}
            hasInlineAssistant={hasInlineAssistant}
            onToggleAssistant={handleHeaderAssistantToggle}
            hideNavTabs={false}
            activeFeatureLabel={activeFeatureMeta.label}
          />

          <div className="flex-1 flex overflow-hidden relative min-h-0">
            {/* Render Control Room Workspace */}
            {userRole === 'control_room' && (
              <ControlRoomWorkspace
                session={currentSession}
                activeTab={crTab}
                setActiveTab={setCrTab}
                messages={messages}
                isGatewayLoading={isGatewayLoading}
                onSendQuery={handleSendMessage}
                onInspectEvidence={handleInspectEvidence}
                onLocateAsset={handleLocateAsset}
                onSelectAuditLog={handleSelectAuditLog}
                selectedArea={selectedArea}
                onSelectArea={(area) => {
                  setHighlightedAssetIds([]);
                  setHighlightStatusMap({});
                  gisFilterSourceRef.current = 'manual';
                  setSelectedArea(area);
                  loadGisAssets(area);
                }}
                assetCollection={displayedAssetCollection}
                rawMapAssetsCount={(assetCollection?.features || []).filter((f) => f.geometry?.type === 'Point').length}
                gisStatusFilter={gisOutageStatusFilter}
                onChangeGisStatusFilter={handleManualGisStatusFilterChange}
                poleCollection={poleCollection}
                selectedTransformer={selectedTransformer}
                onSelectTransformer={handleSelectTransformer}
                onClearTransformerDrilldown={() => {
                  setSelectedTransformer(null);
                  setPoleCollection(null);
                }}
                mapCenter={mapCenter}
                mapZoom={mapZoom}
                isMapLoading={isMapLoading}
                mapError={mapError}
                highlightedAssetIds={highlightedAssetIds}
                highlightStatusMap={highlightStatusMap}
                onRefreshMap={() => loadGisAssets(selectedArea)}
                onExportCsv={exportAreaAssetsCsv}
                operationalSummary={operationalSummary}
                isEvidenceOpen={isEvidenceOpen}
                selectedResponse={selectedResponse}
                onCloseEvidence={() => setIsEvidenceOpen(false)}
                filterAuditRequestId={filterAuditRequestId}
                onClearAuditFilter={() => updateFilterAuditRequestId(null)}
                dashboardRefreshVersion={dashboardRefreshVersion}
                dashboardSync={dashboardSync}
                onDashboardSyncOutcome={handleDashboardSyncOutcome}
                topologySync={topologySync}
                onTopologySyncOutcome={handleTopologySyncOutcome}
                auditSync={auditSync}
                onAuditSyncOutcome={handleAuditSyncOutcome}
                onSelectAuditRequest={updateFilterAuditRequestId}
                onOpenAssistant={openUnifiedAssistant}
                onSnapshotChange={handleWorkspaceSnapshotChange}
                onQueryOutage={(target) => {
                  openUnifiedAssistant();
                  const clean = target.trim();
                  const q = /^CONS-/i.test(clean)
                    ? `What is the current outage status for consumer ${clean}?`
                    : clean;
                  handleSendMessage(q);
                }}
              />
            )}

            {/* Render Field Engineer Workspace */}
            {userRole === 'field_engineer' && (
              <FieldEngineerWorkspace
                session={currentSession}
                activeTab={feTab}
                onTabChange={(tab) => setFeTab(tab)}
                messages={messages}
                isGatewayLoading={isGatewayLoading}
                onSendQuery={handleSendMessage}
                onInspectEvidence={handleInspectEvidence}
                onLocateAsset={handleLocateAsset}
                selectedWorkOrderId={selectedWorkOrderId}
                onSelectWorkOrder={updateSelectedWorkOrderId}
                onOpenAssistant={openUnifiedAssistant}
                selectedArea={selectedArea}
                onSelectArea={(area) => {
                  setHighlightedAssetIds([]);
                  setHighlightStatusMap({});
                  gisFilterSourceRef.current = 'manual';
                  setSelectedArea(area);
                  loadGisAssets(area);
                }}
                assetCollection={displayedAssetCollection}
                rawMapAssetsCount={(assetCollection?.features || []).filter((f) => f.geometry?.type === 'Point').length}
                gisStatusFilter={gisOutageStatusFilter}
                onChangeGisStatusFilter={handleManualGisStatusFilterChange}
                poleCollection={poleCollection}
                selectedTransformer={selectedTransformer}
                onSelectTransformer={handleSelectTransformer}
                mapCenter={mapCenter}
                mapZoom={mapZoom}
                isMapLoading={isMapLoading}
                mapError={mapError}
                highlightedAssetIds={highlightedAssetIds}
                highlightStatusMap={highlightStatusMap}
                onRefreshMap={() => loadGisAssets(selectedArea)}
                onResetView={() => loadGisAssets(selectedArea)}
                isEvidenceOpen={isEvidenceOpen}
                selectedResponse={selectedResponse}
                onCloseEvidence={() => setIsEvidenceOpen(false)}
                dashboardRefreshVersion={dashboardRefreshVersion}
                dashboardSync={dashboardSync}
                workOrderSync={workOrderSync}
                onWorkOrderSyncOutcome={handleWorkOrderSyncOutcome}
                topologySync={topologySync}
                onTopologySyncOutcome={handleTopologySyncOutcome}
                onSnapshotChange={handleWorkspaceSnapshotChange}
              />
            )}

            {/* Render Customer Service Workspace */}
            {userRole === 'customer_service' && (
              <CustomerServiceWorkspace
                session={currentSession}
                activeTab={csTab}
                messages={messages}
                isGatewayLoading={isGatewayLoading}
                onSendQuery={handleSendMessage}
                onInspectEvidence={handleInspectEvidence}
                isEvidenceOpen={isEvidenceOpen}
                selectedResponse={selectedResponse}
                onCloseEvidence={() => setIsEvidenceOpen(false)}
                onTabChange={(tab) => setCsTab(tab)}
                onOpenAssistant={openUnifiedAssistant}
                selectedComplaintId={selectedComplaintId}
                selectedConsumerId={selectedConsumerId}
                onSelectComplaintId={updateSelectedComplaintId}
                onSelectConsumerId={updateSelectedConsumerId}
                onDirectoryContextChange={setCsDirectoryContext}
                syncDirective={csSyncDirective}
                onCsSyncOutcome={handleCsSyncOutcome}
                topologySync={topologySync}
                onTopologySyncOutcome={handleTopologySyncOutcome}
                onSnapshotChange={handleWorkspaceSnapshotChange}
              />
            )}

            {/* Render Regulatory Auditor Workspace */}
            {userRole === 'auditor' && (
              <AuditorWorkspace
                session={currentSession}
                activeTab={auditorTab}
                onTabChange={(tab) => setAuditorTab(tab)}
                filterAuditRequestId={filterAuditRequestId}
                onSelectAuditRequest={updateFilterAuditRequestId}
                messages={messages}
                isGatewayLoading={isGatewayLoading}
                onSendQuery={handleSendMessage}
                onInspectEvidence={handleInspectEvidence}
                isEvidenceOpen={isEvidenceOpen}
                selectedResponse={selectedResponse}
                onCloseEvidence={() => setIsEvidenceOpen(false)}
                isChatOpen={false}
                onToggleChat={handleHeaderAssistantToggle}
                auditSync={auditSync}
                onAuditSyncOutcome={handleAuditSyncOutcome}
                permissionSync={permissionSync}
                provenanceSync={provenanceSync}
                sourcesRefreshVersion={dashboardRefreshVersion}
                onSnapshotChange={handleWorkspaceSnapshotChange}
              />
            )}

            {/* Unified Independent Right-Side AI Assistant Panel across ALL 5 profiles & 19 views */}
            <UniversalAssistantDrawer
              isOpen={isUnifiedAssistantOpen}
              onClose={closeUnifiedAssistant}
              currentProfile={activeProfile}
              activeTab={activeFeatureMeta.tab}
              activeTabLabel={activeFeatureMeta.label}
              contextSummary={activeFeatureMeta.ctx}
              messages={messages}
              isLoading={isGatewayLoading}
              onSendMessage={handleSendMessage}
              onInspectEvidence={handleInspectEvidence}
              onLocateAsset={userRole === 'customer_service' ? undefined : handleLocateAsset}
              onSelectAuditLog={
                userRole === 'control_room' || userRole === 'auditor' ? handleSelectAuditLog : undefined
              }
              onNavigateFeature={(targetTab, selection) => {
                if (selection?.consumerId) updateSelectedConsumerId(selection.consumerId);
                if (selection?.workOrderId) updateSelectedWorkOrderId(selection.workOrderId);
                if (selection?.complaintId) updateSelectedComplaintId(selection.complaintId);
                if (selection?.assetId && userRole !== 'customer_service') {
                  setHighlightedAssetIds([selection.assetId]);
                }
                if (userRole === 'control_room' && ['dashboard', 'console', 'topology', 'audit'].includes(targetTab)) {
                  setCrTab(targetTab as any);
                } else if (userRole === 'field_engineer' && ['overview', 'gis', 'topology', 'workorders'].includes(targetTab)) {
                  setFeTab(targetTab as any);
                } else if (userRole === 'customer_service' && ['lookup', 'complaints', 'connections', 'supplypath'].includes(targetTab)) {
                  setCsTab(targetTab as any);
                } else if (userRole === 'auditor' && ['audit_log', 'governance', 'provenance'].includes(targetTab)) {
                  setAuditorTab(targetTab as any);
                }
              }}
            />
          </div>
        </div>
      </div>
    );
  }

  // Fallback / Unknown route -> Return to Landing Page
  return <PublicLandingPage onNavigateLogin={() => handleNavigate('/login')} />;
};

export default App;
