import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { App } from '../App';
import { AuditTraceViewer } from '../components/AuditTraceViewer';
import { ConversationalPanel } from '../components/ConversationalPanel';
import { api } from '../services/api';
import { AuthSession, DEMO_PROFILES } from '../types/auth';

vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: any) => <div data-testid="map-container">{children}</div>,
  TileLayer: () => <div data-testid="tile-layer" />,
  Marker: ({ children }: any) => <div data-testid="map-marker">{children}</div>,
  Polygon: ({ children }: any) => <div data-testid="map-polygon">{children}</div>,
  Polyline: ({ children }: any) => <div data-testid="map-polyline">{children}</div>,
  Popup: ({ children }: any) => <div data-testid="map-popup">{children}</div>,
  Tooltip: ({ children }: any) => <div data-testid="map-tooltip">{children}</div>,
  useMap: () => ({ setView: vi.fn() }),
}));

vi.mock('../services/api', () => ({
  api: {
    checkHealth: vi.fn(),
    switchDemoProfile: vi.fn(),
    getInitialSession: vi.fn(),
    logout: vi.fn(),
    getAreaAssets: vi.fn(),
    getTransformerPoles: vi.fn(),
    queryGateway: vi.fn(),
    listAuditLogs: vi.fn(),
    getAuditDetail: vi.fn(),
    searchTopology: vi.fn(),
    getNodeDetails: vi.fn(),
    getNodePoles: vi.fn(),
    getConsumerHierarchy: vi.fn(),
    getFeederDownstreamTree: vi.fn(),
    getTransformerHierarchy: vi.fn(),
    getSubstationDownstreamTree: vi.fn(),
    getDashboardMetrics: vi.fn(),
    getProvenanceSources: vi.fn(),
    searchConsumers: vi.fn(),
    getConsumerComplaints: vi.fn(),
    listWorkOrders: vi.fn(),
    listComplaints: vi.fn(),
  },
}));

const makeSession = (overrides: Partial<AuthSession>): AuthSession => ({
  profileKey: 'control_room_operator',
  token: 'mock-jwt',
  user_id: 'usr_cmd_test',
  user_role: 'control_room',
  division_scope: 'ALL',
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  ...overrides,
});

describe('Universal Conversational Command Centre Acceptance Tests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.checkHealth as any).mockResolvedValue(true);
    (api.getAreaAssets as any).mockResolvedValue({ type: 'FeatureCollection', features: [] });
    (api.getConsumerComplaints as any).mockResolvedValue([]);
    (api.getDashboardMetrics as any).mockImplementation((div?: string) =>
      Promise.resolve({
        division_scope: div || 'ALL',
        grid_inventory: {
          substations_count: 4,
          feeders_count: 20,
          transformers_count: 300,
          poles_count: 13501,
          in_line_poles_count: 10800,
          tap_off_poles_count: 2700,
          consumers_count: 12001,
          connections_count: 12001,
        },
        operational_status: {
          active_outages: div === 'VISAKHAPATNAM-NORTH' ? 20 : 70,
          restored_outages: div === 'VISAKHAPATNAM-NORTH' ? 75 : 230,
          total_outages: div === 'VISAKHAPATNAM-NORTH' ? 95 : 300,
          open_work_orders: 45,
          completed_work_orders: 255,
          total_work_orders: 300,
          active_complaints: 110,
          total_complaints: 550,
          conflicts_detected: 1,
        },
        reliability_indices: {
          saifi: 1.85,
          saidi: 142.4,
          caidi: 76.9,
          is_synthetic_demonstration: true,
          demonstration_disclosure: 'Synthetic demo',
        },
        consumer_categories: { domestic: 9600, commercial: 1800, industrial: 350, agricultural: 251 },
        provenance: {
          data_origin: 'SYNTHETIC_TEST_GRID',
          is_live_telemetry: false,
          division_scope: div || 'ALL',
          retrieved_at: new Date().toISOString(),
          database_connected: true,
        },
      })
    );
    (api.getProvenanceSources as any).mockResolvedValue({
      database_engine: 'PostgreSQL 16',
      system_architecture_disclosure: 'Synthetic grid fixture',
      schemas: [
        { schema_name: 'network_gis', display_name: 'Network GIS', total_records: 13832, table_count: 5, status: 'HEALTHY', last_source_update: new Date().toISOString() },
      ],
    });
    (api.searchConsumers as any).mockResolvedValue({
      items: [
        {
          customer_id: 'CONS-VSP-0004132',
          customer_name: 'Consumer 4132',
          division_id: 'VISAKHAPATNAM-NORTH',
          locality: 'Madhurawada',
          account_status: 'ACTIVE',
          connection_status: 'CONNECTED',
          supply_status: 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED',
        },
      ],
      total: 1,
      total_accounts: 12001,
      connected_count: 12000,
      pending_count: 1,
    });
    (api.listWorkOrders as any).mockResolvedValue({
      total_matching: 1,
      open_count: 1,
      completed_count: 0,
      conflict_count: 0,
      division_scope: 'VISAKHAPATNAM-NORTH',
      items: [
        {
          work_order_id: 'WO-VSP-0103',
          division_id: 'VISAKHAPATNAM-NORTH',
          outage_id: 'OUT-VSP-ACT-0100',
          assigned_crew_id: 'CREW-NORTH-04',
          priority: 'HIGH',
          status: 'ON_SITE',
          restoration_status: 'REPAIRING',
          affected_transformer_id: 'DTS-VSP-0091',
          affected_transformer_code: 'TR-0091',
          area_name: 'Madhurawada',
          has_conflict: false,
        },
      ],
      retrieved_at: new Date().toISOString(),
    });
    (api.listComplaints as any).mockResolvedValue({ total_matching: 0, open_count: 0, closed_count: 0, division_scope: 'ALL', items: [] });
    (api.listAuditLogs as any).mockResolvedValue({
      items: [
        {
          request_id: 'd4f19e8e-b623-42a9-b90b-41d14d18ef81',
          session_id: 'sess_1',
          user_id: 'usr_cr',
          user_role: 'control_room',
          division_scope: 'ALL',
          raw_user_query: 'What am I looking at?',
          resolved_intent: null,
          overall_policy_decision: 'DENY',
          overall_status: 'FAILED',
          denial_reason: 'LLM planner failure',
          total_execution_time_ms: 1200,
          retrieved_at: new Date().toISOString(),
        },
      ],
      total: 1,
    });
    (api.getAuditDetail as any).mockResolvedValue({
      parent: {
        request_id: 'd4f19e8e-b623-42a9-b90b-41d14d18ef81',
        session_id: 'sess_1',
        user_id: 'usr_cr',
        user_role: 'control_room',
        division_scope: 'ALL',
        raw_user_query: 'What am I looking at?',
        resolved_intent: null,
        overall_policy_decision: 'DENY',
        overall_status: 'FAILED',
        denial_reason: 'LLM planner failure',
        error_summary: 'ReadTimeout',
        total_execution_time_ms: 1200,
        retrieved_at: new Date().toISOString(),
      },
      traces: [],
    });
    (api.getConsumerHierarchy as any).mockResolvedValue({
      customer_id: 'CONS-VSP-0003601',
      customer_name: 'Consumer 3601',
      division_id: 'VISAKHAPATNAM-NORTH',
      topology_status: 'CONNECTED',
      consumer: { customer_id: 'CONS-VSP-0003601', division_id: 'VISAKHAPATNAM-NORTH', account_status: 'ACTIVE' },
      service_connection: { connection_id: 'CONN-3601', meter_number: 'MTR-3601', connection_status: 'CONNECTED' },
      pole: { pole_id: 'POL-3601', pole_code: 'P-3601' },
      transformer: { transformer_id: 'DTS-VSP-0091', transformer_code: 'TR-0091' },
      feeder: { feeder_id: 'FDR-VSP-008', feeder_name: 'Feeder 8' },
      substation: { substation_id: 'SUB-VSP-002', substation_name: 'Madhurawada SS' },
    });
  });

  it('NAVIGATE_TO_FEATURE executes composite follow_up_actions sequentially and awaits Dashboard API settlement before APPLIED', async () => {
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-nav-combo',
      user_query: 'Open Grid Dashboard and filter North Division',
      resolved_intent: 'get_dashboard_kpis',
      policy_decision: 'PERMIT',
      explanation: 'Opened Grid Dashboard and synchronized North Division KPIs.',
      evidence: { data: { division_scope: 'VISAKHAPATNAM-NORTH' } },
      execution_time_ms: 40,
      workspace_action: {
        action_type: 'NAVIGATE_TO_FEATURE',
        target_tab: 'dashboard',
        destination_label: 'Grid Dashboard',
        outcome_expectation: 'APPLY',
        follow_up_actions: [
          {
            action_type: 'SYNC_DASHBOARD_METRICS',
            target_tab: 'dashboard',
            outcome_expectation: 'APPLY',
            filters: { division: 'VISAKHAPATNAM-NORTH', focus: 'overview' },
            division_scope: 'VISAKHAPATNAM-NORTH',
            reason: 'Synchronize Grid Dashboard for North Division.',
          },
        ],
        reason: 'Navigate to Grid Dashboard and execute synchronized operation.',
      },
    });

    render(<App initialSession={makeSession({})} initialPath="/app/control-room" />);
    fireEvent.click(screen.getByRole('button', { name: /Operational Console/i }));

    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Open Grid Dashboard and filter North Division' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(api.getDashboardMetrics).toHaveBeenCalledWith('VISAKHAPATNAM-NORTH');
    });
    expect(await screen.findByText(/Workspace Sync: APPLIED/i)).toBeInTheDocument();
  });

  it('Reports DENIED on cross-profile NAVIGATE_TO_FEATURE and FAILED when follow-up Work Orders API fails', async () => {
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-cross-nav',
      user_query: 'Open Audit Overview',
      resolved_intent: null,
      policy_decision: 'DENY',
      explanation: '**Audit Overview** is not available under Customer Service Agent; provided by Regulatory Auditor.',
      execution_time_ms: 4,
      workspace_action: {
        action_type: 'NONE',
        target_tab: null,
        outcome_expectation: 'DENIED',
        authorization_decision: 'DENY',
        reason: 'Restricted cross-profile navigation.',
      },
    });

    const { unmount } = render(
      <App
        initialSession={makeSession({ profileKey: 'customer_service_agent', user_role: 'customer_service' })}
        initialPath="/app/customer-service"
      />
    );
    const csInput = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(csInput, { target: { value: 'Open Audit Overview' } });
    fireEvent.submit(csInput.closest('form')!);
    expect(await screen.findByText(/Workspace Sync: DENIED/i)).toBeInTheDocument();
    unmount();

    // Now FE Work Orders follow-up failure -> MUST report FAILED, not APPLIED
    (api.listWorkOrders as any).mockRejectedValue(new Error('503 WFM unavailable'));
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-wo-fail-sync',
      user_query: 'Open Work Orders and inspect 0103',
      resolved_intent: 'get_work_order_details',
      policy_decision: 'PERMIT',
      explanation: 'Retrieved WO-VSP-0103.',
      execution_time_ms: 15,
      workspace_action: {
        action_type: 'NAVIGATE_TO_FEATURE',
        target_tab: 'workorders',
        destination_label: 'Work Orders',
        outcome_expectation: 'APPLY',
        follow_up_actions: [
          {
            action_type: 'SELECT_TABLE_ROW',
            target_tab: 'workorders',
            entity_type: 'work_order',
            selected_id: 'WO-VSP-0103',
            filters: { status: 'ALL', priority: 'ALL', locality: 'ALL', search: 'WO-VSP-0103' },
            outcome_expectation: 'APPLY',
          },
        ],
      },
    });

    render(
      <App
        initialSession={makeSession({ profileKey: 'field_engineer_north', user_role: 'field_engineer', division_scope: 'VISAKHAPATNAM-NORTH' })}
        initialPath="/app/field-engineer"
      />
    );
    const feInput = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(feInput, { target: { value: 'Open Work Orders and inspect 0103' } });
    fireEvent.submit(feInput.closest('form')!);
    expect(await screen.findByText(/Workspace Sync: FAILED/i)).toBeInTheDocument();
  });

  it('AuditTraceViewer renders safely for unauthorized roles (no hooks error), supports policy_decision filter & Ask AI trigger', async () => {
    // 1. Unauthorized role renders without React Hooks crash
    const { rerender } = render(<AuditTraceViewer userRole="customer_service" />);
    expect(screen.getByText(/Audit Governance Access Restricted/i)).toBeInTheDocument();

    // 2. Authorized auditor selects row, filters policy_decision, and triggers Ask AI
    const onSelectRequestId = vi.fn();
    const onAskAiAboutRequest = vi.fn();
    rerender(
      <AuditTraceViewer
        userRole="auditor"
        onSelectRequestId={onSelectRequestId}
        onAskAiAboutRequest={onAskAiAboutRequest}
      />
    );

    const policySelect = screen.getByLabelText(/Filter by policy decision/i);
    fireEvent.change(policySelect, { target: { value: 'DENY' } });
    await waitFor(() => {
      expect(api.listAuditLogs).toHaveBeenCalledWith(50, 0, expect.objectContaining({ policy_decision: 'DENY' }));
    });

    const rowBtn = await screen.findByText(/d4f19e8e/i);
    fireEvent.click(rowBtn);
    expect(onSelectRequestId).toHaveBeenCalledWith('d4f19e8e-b623-42a9-b90b-41d14d18ef81');

    const askBtn = await screen.findByRole('button', { name: /Ask AI/i });
    fireEvent.click(askBtn);
    expect(onAskAiAboutRequest).toHaveBeenCalledWith('d4f19e8e-b623-42a9-b90b-41d14d18ef81');
  });

  it('Enforces quickChips RBAC/division parity and Consumer Directory row Ask AI trigger', async () => {
    const csProfile = DEMO_PROFILES.find((p) => p.role === 'customer_service')!;
    const feSouthProfile = DEMO_PROFILES.find((p) => p.key === 'field_engineer_south')!;

    const { rerender } = render(
      <ConversationalPanel
        currentProfile={csProfile}
        activeTab="supplypath"
        messages={[]}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={vi.fn()}
      />
    );
    expect(screen.queryByText(/DTS-VSP/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/FDR-VSP/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Supply Path CONS-VSP-0000001/i })).toBeInTheDocument();

    rerender(
      <ConversationalPanel
        currentProfile={feSouthProfile}
        activeTab="topology"
        messages={[]}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={vi.fn()}
      />
    );
    expect(screen.getByRole('button', { name: /Trace CONS-VSP-0007201/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Trace CONS-VSP-0000001/i })).not.toBeInTheDocument();
  });

  it('CustomerServiceWorkspace renders per-row Ask AI button in Consumer Directory & wraps FE Topology outage button cleanly', async () => {
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-dir-row',
      user_query: 'Check outage status and supply continuity for consumer CONS-VSP-0004132',
      resolved_intent: 'get_consumer_outage_status',
      policy_decision: 'PERMIT',
      explanation: 'Consumer CONS-VSP-0004132 checked.',
      execution_time_ms: 15,
      workspace_action: { action_type: 'NONE', outcome_expectation: 'NOT_REQUIRED' },
    });

    render(
      <App
        initialSession={makeSession({ profileKey: 'customer_service_agent', user_role: 'customer_service' })}
        initialPath="/app/customer-service"
      />
    );
    fireEvent.click(await screen.findByRole('button', { name: /Consumer Directory/i }));
    const askRowBtn = await screen.findByRole('button', { name: 'Ask AI' });
    fireEvent.click(askRowBtn);

    await waitFor(() => {
      expect(api.queryGateway).toHaveBeenCalledWith(
        'Check outage status and supply continuity for consumer CONS-VSP-0004132',
        expect.anything()
      );
    });
  });

  it('Enforces require_detail_open FAILED verdict when audit detail cannot open, emits visible_row_ids/active_legend, and honors do_not_navigate', async () => {
    const onSnapshot = vi.fn();
    const onOutcome = vi.fn();
    const { unmount } = render(
      <AuditTraceViewer
        userRole="auditor"
        onSnapshotChange={onSnapshot}
        onSyncOutcome={onOutcome}
        externalSync={{
          version: 1,
          policy_decision: 'DENY',
          overall_status: 'FAILED',
          selected_id: null,
          require_detail_open: true,
        }}
      />
    );

    await waitFor(() => {
      expect(onSnapshot).toHaveBeenCalledWith(
        expect.objectContaining({
          visible_row_ids: ['d4f19e8e-b623-42a9-b90b-41d14d18ef81'],
        })
      );
      expect(onOutcome).toHaveBeenCalledWith(
        expect.objectContaining({
          version: 1,
          ok: false,
          selectedId: null,
        })
      );
    });
    unmount();

    // Verify App fails cleanly if backend returned APPLY with require_detail_open=true but selected_id=null
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-top-fail',
      user_query: 'Can you open the top one in the denied records?',
      resolved_intent: 'get_audit_analytics',
      policy_decision: 'PERMIT',
      explanation: 'Filtered denied audit logs.',
      execution_time_ms: 12,
      workspace_action: {
        action_type: 'SYNC_AUDIT_FILTERS',
        target_tab: 'audit_log',
        entity_type: 'audit_log',
        selected_id: null,
        filters: { policy_decision: 'DENY', overall_status: 'DENIED' },
        result_payload: { require_detail_open: true },
        outcome_expectation: 'APPLY',
      },
    });

    const { unmount: unmountAud } = render(
      <App
        initialSession={makeSession({ profileKey: 'regulatory_auditor', user_role: 'auditor' })}
        initialPath="/app/auditor"
      />
    );
    const audInput = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(audInput, { target: { value: 'Can you open the top one in the denied records?' } });
    fireEvent.submit(audInput.closest('form')!);
    expect(await screen.findByText(/Workspace Sync: FAILED/i)).toBeInTheDocument();
    unmountAud();

    // Verify Console active_legend in workspace_snapshot & do_not_navigate non-switching
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-saidi-no-nav',
      user_query: "Please don't open the dashboard; just tell me what SAIDI stands for.",
      resolved_intent: null,
      policy_decision: 'PERMIT',
      explanation: 'SAIDI measures average outage minutes per customer.',
      execution_time_ms: 10,
      workspace_action: {
        action_type: 'NONE',
        target_tab: null,
        outcome_expectation: 'NOT_REQUIRED',
      },
    });
    render(<App initialSession={makeSession({})} initialPath="/app/control-room" />);
    fireEvent.click(screen.getByRole('button', { name: /Operational Console/i }));
    const crInput = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(crInput, { target: { value: "Please don't open the dashboard; just tell me what SAIDI stands for." } });
    fireEvent.submit(crInput.closest('form')!);

    await waitFor(() => {
      expect(api.queryGateway).toHaveBeenCalledWith(
        "Please don't open the dashboard; just tell me what SAIDI stands for.",
        expect.objectContaining({
          workspace_snapshot: expect.objectContaining({
            active_tab: 'console',
            active_legend: expect.arrayContaining([
              expect.objectContaining({ label: 'Query Highlight (Blue ★)' }),
            ]),
          }),
        })
      );
    });
    expect(await screen.findByText(/Workspace Sync: NOT_REQUIRED/i)).toBeInTheDocument();
    expect(screen.getByText(/Visakhapatnam GIS Spatial Filter/i)).toBeInTheDocument();
  });

  it('Enforces Dashboard and Local GIS active-only composite filter propagation and excludes restored/healthy records before APPLIED', async () => {
    // 1. Dashboard North + ACTIVE outages excludes Restored (24h) card and passes statusFilter='ACTIVE'
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-dash-active-north',
      user_query: 'Take me to the dashboard, but only show active outages in the North Division.',
      resolved_intent: 'get_dashboard_kpis+get_outage_breakdown',
      policy_decision: 'PERMIT',
      explanation: 'Opened Grid Dashboard filtered to ACTIVE outages in North Division (20 active; restored excluded).',
      evidence: { data: { division_scope: 'VISAKHAPATNAM-NORTH', status_filter: 'ACTIVE' } },
      execution_time_ms: 25,
      workspace_action: {
        action_type: 'NAVIGATE_TO_FEATURE',
        target_tab: 'dashboard',
        destination_label: 'Grid Dashboard',
        outcome_expectation: 'APPLY',
        follow_up_actions: [
          {
            action_type: 'SYNC_DASHBOARD_METRICS',
            target_tab: 'dashboard',
            outcome_expectation: 'APPLY',
            division_scope: 'VISAKHAPATNAM-NORTH',
            filters: { division: 'VISAKHAPATNAM-NORTH', focus: 'outages', status_filter: 'ACTIVE' },
            reason: 'Synchronize active-only dashboard view.',
          },
        ],
      },
    });

    const { unmount } = render(<App initialSession={makeSession({})} initialPath="/app/control-room" />);
    fireEvent.click(screen.getByRole('button', { name: /Operational Console/i }));
    const dashInput = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(dashInput, { target: { value: 'Take me to the dashboard, but only show active outages in the North Division.' } });
    fireEvent.submit(dashInput.closest('form')!);

    await waitFor(() => {
      expect(api.getDashboardMetrics).toHaveBeenCalledWith('VISAKHAPATNAM-NORTH', 'ACTIVE');
    });
    expect(await screen.findByTestId('dashboard-active-filter-badge')).toHaveTextContent(/ACTIVE Only/i);
    expect(screen.getByTestId('dashboard-active-outages-card')).toBeInTheDocument();
    expect(screen.queryByTestId('dashboard-restored-outages-card')).not.toBeInTheDocument();
    expect(await screen.findByText(/Workspace Sync: APPLIED/i)).toBeInTheDocument();
    unmount();

    // 2. Local GIS Madhurawada + ACTIVE outages excludes restored & non-active map assets from DOM markers
    (api.getAreaAssets as any).mockResolvedValue({
      type: 'FeatureCollection',
      features: [
        {
          id: 'AREA-VSP-01',
          type: 'Feature',
          geometry: { type: 'Polygon', coordinates: [[[83.34, 17.79], [83.37, 17.79], [83.37, 17.82], [83.34, 17.82], [83.34, 17.79]]] },
          properties: { asset_type: 'area_boundary', area_id: 'AREA-VSP-01', area_name: 'Madhurawada', division_id: 'VISAKHAPATNAM-NORTH', center_latitude: 17.805, center_longitude: 83.355, source_updated_at: '2026-01-01T00:00:00Z' },
        },
        {
          id: 'SUB-VSP-002',
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [83.35, 17.80] },
          properties: { asset_type: 'substation', substation_name: 'Madhurawada SS', division_id: 'VISAKHAPATNAM-NORTH', area_id: 'AREA-VSP-01', status: 'ACTIVE', voltage_kv: 33, capacity_mva: 20, source_updated_at: '2026-01-01T00:00:00Z' },
        },
        {
          id: 'DTS-VSP-0091',
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [83.355, 17.805] },
          properties: { asset_type: 'transformer', transformer_code: 'TR-0091', division_id: 'VISAKHAPATNAM-NORTH', area_id: 'AREA-VSP-01', feeder_id: 'FDR-VSP-007', status: 'IN_SERVICE', capacity_kva: 100, source_updated_at: '2026-01-01T00:00:00Z' },
        },
        {
          id: 'DTS-VSP-0092',
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [83.356, 17.806] },
          properties: { asset_type: 'transformer', transformer_code: 'TR-0092', division_id: 'VISAKHAPATNAM-NORTH', area_id: 'AREA-VSP-01', feeder_id: 'FDR-VSP-007', status: 'IN_SERVICE', capacity_kva: 100, source_updated_at: '2026-01-01T00:00:00Z' },
        },
      ],
    });
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-gis-active-madhurawada',
      user_query: 'Open Local GIS and show active outages in Madhurawada.',
      resolved_intent: 'count_utility_entities+get_outage_affected_transformers',
      policy_decision: 'PERMIT',
      explanation: 'Opened Local GIS with ACTIVE outages in Madhurawada (DTS-VSP-0091).',
      evidence: { data: { status_filter: 'ACTIVE', area_name: 'Madhurawada' } },
      visualization: {
        action: 'HIGHLIGHT_AFFECTED_ASSETS',
        area_name: 'Madhurawada',
        status_filter: 'ACTIVE',
        asset_ids: ['DTS-VSP-0091'],
        status_styling: { 'DTS-VSP-0091': 'OUTAGE_ACTIVE' },
        status_map: { 'DTS-VSP-0091': 'OUTAGE_ACTIVE' },
      },
      execution_time_ms: 22,
      workspace_action: {
        action_type: 'NAVIGATE_TO_FEATURE',
        target_tab: 'gis',
        destination_label: 'Local GIS',
        outcome_expectation: 'APPLY',
        follow_up_actions: [
          {
            action_type: 'HIGHLIGHT_ASSETS',
            target_tab: 'gis',
            outcome_expectation: 'APPLY',
            entity_ids: ['DTS-VSP-0091'],
            filters: { area_name: 'Madhurawada', status_filter: 'ACTIVE' },
            reason: 'Filter Local GIS to active outages in Madhurawada.',
          },
        ],
      },
    });

    render(
      <App
        initialSession={makeSession({
          profileKey: 'field_engineer_north',
          user_role: 'field_engineer',
          division_scope: 'VISAKHAPATNAM-NORTH',
        })}
        initialPath="/app/field-engineer"
      />
    );
    const feInput = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(feInput, { target: { value: 'Open Local GIS and show active outages in Madhurawada.' } });
    fireEvent.submit(feInput.closest('form')!);

    const gisBadge = await screen.findByTestId('gis-active-filter-badge');
    expect(gisBadge).toHaveTextContent(/ACTIVE Only — 1 matching asset\(s\) shown \(2 restored\/healthy excluded\)/i);
    // Only the 1 active-outage transformer marker should be mounted inside MapContainer (SUB-VSP-002 & DTS-VSP-0092 excluded!)
    expect(screen.getAllByTestId('map-marker')).toHaveLength(1);
    expect(await screen.findByText(/Workspace Sync: APPLIED/i)).toBeInTheDocument();
  });
});
