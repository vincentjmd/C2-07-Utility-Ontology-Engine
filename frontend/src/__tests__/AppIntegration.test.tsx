import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within, cleanup } from '@testing-library/react';
import { App } from '../App';
import { api } from '../services/api';
import { AuthSession } from '../types/auth';

// Mock react-leaflet
vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: any) => <div data-testid="map-container">{children}</div>,
  TileLayer: () => <div data-testid="tile-layer" />,
  Marker: ({ children, position, eventHandlers }: any) => (
    <div
      data-testid="map-marker"
      data-position={JSON.stringify(position)}
      onClick={eventHandlers?.click}
    >
      {children}
    </div>
  ),
  Polygon: ({ children }: any) => <div data-testid="map-polygon">{children}</div>,
  Polyline: ({ children }: any) => <div data-testid="map-polyline">{children}</div>,
  Popup: ({ children }: any) => <div data-testid="map-popup">{children}</div>,
  Tooltip: ({ children }: any) => <div data-testid="map-tooltip">{children}</div>,
  useMap: () => ({ setView: vi.fn() }),
}));

// Mock API service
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
    getSubstationHierarchy: vi.fn(),
    getDashboardMetrics: vi.fn(),
    getProvenanceSources: vi.fn(),
    searchConsumers: vi.fn().mockResolvedValue({
      items: [],
      total: 0,
      limit: 20,
      offset: 0,
      division_scope: 'ALL',
      total_accounts: 12001,
      connected_count: 12000,
      pending_count: 1,
    }),
    getConsumerComplaints: vi.fn().mockResolvedValue([]),
  },
}));

describe('App Integration & End-to-End Enterprise Journey', () => {
  const mockCrSession: AuthSession = {
    profileKey: 'control_room_operator',
    token: 'mock-jwt-control-room',
    user_id: 'usr_control_01',
    user_role: 'control_room',
    division_scope: 'ALL',
    expires_at: Math.floor(Date.now() / 1000) + 3600,
  };

  const mockFeNorthSession: AuthSession = {
    profileKey: 'field_engineer_north',
    token: 'mock-jwt-fe-north',
    user_id: 'usr_fe_north_01',
    user_role: 'field_engineer',
    division_scope: 'VISAKHAPATNAM-NORTH',
    expires_at: Math.floor(Date.now() / 1000) + 3600,
  };

  const mockCsSession: AuthSession = {
    profileKey: 'customer_service_agent',
    token: 'mock-jwt-customer-service',
    user_id: 'usr_cs_agent_01',
    user_role: 'customer_service',
    division_scope: 'ALL',
    expires_at: Math.floor(Date.now() / 1000) + 3600,
  };

  const mockAuditorSession: AuthSession = {
    profileKey: 'regulatory_auditor',
    token: 'mock-jwt-regulatory-auditor',
    user_id: 'usr_reg_audit_01',
    user_role: 'auditor',
    division_scope: 'ALL',
    expires_at: Math.floor(Date.now() / 1000) + 3600,
  };

  beforeEach(() => {
    vi.clearAllMocks();
    (api.checkHealth as any).mockResolvedValue(true);
    (api.getInitialSession as any).mockReturnValue(null);
    (api.switchDemoProfile as any).mockResolvedValue(mockCrSession);
    (api.getAreaAssets as any).mockResolvedValue({
      type: 'FeatureCollection',
      features: [],
    });
    (api.listAuditLogs as any).mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 });
    (api.getConsumerHierarchy as any).mockResolvedValue({
      consumer: { consumer_id: 'CONS-VSP-0000001' },
      hierarchy_path: [],
    });
    (api.getDashboardMetrics as any).mockResolvedValue({
      division_scope: 'ALL',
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
        active_outages: 70,
        restored_outages: 230,
        total_outages: 300,
        open_work_orders: 140,
        completed_work_orders: 160,
        total_work_orders: 300,
        active_complaints: 120,
        total_complaints: 550,
        conflicts_detected: 1,
      },
      reliability_indices: {
        saifi: 2.14,
        saidi: 142.8,
        caidi: 66.7,
        is_synthetic_demonstration: true,
        demonstration_disclosure:
          'Demonstration metrics derived from simulated event intervals in synthetic test database.',
      },
      consumer_categories: {
        domestic: 9601,
        commercial: 1440,
        industrial: 600,
        agricultural: 360,
      },
      provenance: {
        data_origin: 'SYNTHETIC_TEST_GRID',
        is_live_telemetry: false,
        division_scope: 'ALL',
        retrieved_at: new Date().toISOString(),
        database_connected: true,
      },
    });
    (api.getProvenanceSources as any).mockResolvedValue({
      overall_status: 'HEALTHY',
      database_connected: true,
      system_architecture_disclosure:
        'All utility operational systems are hosted as logical PostgreSQL schemas within the Utility Ontology Engine database rather than live external enterprise utility servers.',
      schemas: [
        {
          schema_name: 'network_gis',
          display_name: 'Network GIS Assets',
          table_count: 5,
          total_records: 13825,
          last_source_update: null,
          status: 'ONLINE',
        },
        {
          schema_name: 'cis',
          display_name: 'Customer Information System',
          table_count: 3,
          total_records: 24552,
          last_source_update: null,
          status: 'ONLINE',
        },
        {
          schema_name: 'oms',
          display_name: 'Outage Management System',
          table_count: 2,
          total_records: 300,
          last_source_update: null,
          status: 'ONLINE',
        },
        {
          schema_name: 'wfm',
          display_name: 'Workforce Management',
          table_count: 2,
          total_records: 300,
          last_source_update: null,
          status: 'ONLINE',
        },
        {
          schema_name: 'audit',
          display_name: 'Audit & Governance Trace',
          table_count: 1,
          total_records: 7,
          last_source_update: null,
          status: 'ONLINE',
        },
      ],
      retrieved_at: new Date().toISOString(),
    });
  });

  // Test 1: Public Landing Page
  it('renders Public Landing Page by default when unauthenticated at /', async () => {
    render(<App initialPath="/" />);

    expect(screen.getAllByText(/Utility Ontology Engine/i).length).toBeGreaterThanOrEqual(1);
    expect(
      screen.getByText(/Unified Intelligence for Electrical Distribution Networks/i)
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Access Demonstration Portal/i })).toBeInTheDocument();
    expect(screen.getByText(/Deterministic Security & Safety Guardrails/i)).toBeInTheDocument();
    expect(screen.getByText(/Strictly Read-Only \(Phase 1\)/i)).toBeInTheDocument();
  });

  // Test 2: Login Page & Profile Selection
  it('navigates to Login Page and displays all 5 demo persona cards', async () => {
    render(<App initialPath="/login" />);

    expect(screen.getByText(/Operational Gateway Sign In/i)).toBeInTheDocument();
    expect(screen.getByText(/Simulated Demonstration Access/i)).toBeInTheDocument();

    // Verify all 5 profiles are rendered
    expect(screen.getByText('Control Room Operator')).toBeInTheDocument();
    expect(screen.getByText(/Field Engineer — North/i)).toBeInTheDocument();
    expect(screen.getByText(/Field Engineer — South/i)).toBeInTheDocument();
    expect(screen.getByText('Customer Service Agent')).toBeInTheDocument();
    expect(screen.getByText('Regulatory Auditor')).toBeInTheDocument();
  });

  // Test 3: Authenticate as Control Room Operator and verify workspace
  it('authenticates as Control Room Operator and renders Control Room Workspace', async () => {
    (api.switchDemoProfile as any).mockResolvedValue(mockCrSession);

    render(<App initialSession={mockCrSession} initialPath="/app/control-room" />);

    // Header claims
    expect(await screen.findByText('usr_control_01')).toBeInTheDocument();
    expect(screen.getByText('control_room')).toBeInTheDocument();
    expect(screen.getByText('ALL')).toBeInTheDocument();

    // Tabs
    expect(screen.getByRole('button', { name: /Grid Dashboard/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Operational Console/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Topology Explorer/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Governance & Audit Trace/i })).toBeInTheDocument();

    // Default tab is Grid Dashboard
    expect(await screen.findByText(/Control Room Operator Workspace/i)).toBeInTheDocument();
  });

  // Test 4: Switch tabs in Control Room Workspace & inspect Evidence Drawer
  it('switches to Operational Console and opens Evidence Drawer on query response', async () => {
    const mockGatewayResponse = {
      request_id: 'req-evidence-test-01',
      user_query: 'Check outage for CONS-VSP-0000001',
      resolved_intent: 'get_consumer_outage_status',
      policy_decision: 'PERMIT',
      explanation: 'Outage verified on transformer DTS-VSP-0001 with active work order.',
      tools_used: ['get_consumer_outage_status'],
      grounded: true,
      execution_time_ms: 55,
      evidence: {
        outage_status: {
          has_active_outage: true,
          active_outages_count: 1,
          restored_outages_count: 0,
          cancelled_outages_count: 0,
          conflicts_detected: [],
        },
        source_record_ids: ['OUT-001', 'WO-001'],
      },
    };

    (api.queryGateway as any).mockResolvedValue(mockGatewayResponse);

    render(<App initialSession={mockCrSession} initialPath="/app/control-room" />);

    // Switch to Operational Console tab
    const consoleTab = screen.getByRole('button', { name: /Operational Console/i });
    fireEvent.click(consoleTab);

    expect(await screen.findByText(/Conversational Operations Assistant/i)).toBeInTheDocument();

    // Submit query
    const input = screen.getByPlaceholderText(/Ask a power grid operational question/i);
    fireEvent.change(input, { target: { value: 'Check outage for CONS-VSP-0000001' } });

    const sendBtn = screen.getByRole('button', { name: /Send query/i });
    fireEvent.click(sendBtn);

    // Assistant response arrives
    expect(
      await screen.findByText('Outage verified on transformer DTS-VSP-0001 with active work order.')
    ).toBeInTheDocument();

    // Click "Inspect Evidence"
    const evidenceBtn = screen.getByRole('button', { name: /Inspect Evidence/i });
    fireEvent.click(evidenceBtn);

    // Drawer is open
    expect(await screen.findByText(/Source Evidence & Provenance/i)).toBeInTheDocument();
    expect(screen.getByText('req-evid')).toBeInTheDocument();
  });

  // Test 5: Field Engineer Workspace (North Division Scope)
  it('renders Field Engineer Workspace with VISAKHAPATNAM-NORTH scope and work orders', async () => {
    render(<App initialSession={mockFeNorthSession} initialPath="/app/field-engineer" />);

    expect(await screen.findByText('usr_fe_north_01')).toBeInTheDocument();
    expect(screen.getByText(/Visakhapatnam North \(VISAKHAPATNAM-NORTH\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Test Cross-Division RBAC/i)).toBeInTheDocument();

    // Switch to Work Orders tab
    const woTab = screen.getByRole('button', { name: /Work Orders/i });
    fireEvent.click(woTab);

    expect(screen.getByText(/Active Maintenance Work Orders \(Visakhapatnam North\)/i)).toBeInTheDocument();
    expect(screen.getByText('WO-VSP-N-0101')).toBeInTheDocument();
    expect(screen.getByText('TR-0091 (DTS-VSP-0091)')).toBeInTheDocument();
  });

  // Test 6: Customer Service Workspace
  it('renders Customer Service Workspace with consumer lookup and complaint dockets', async () => {
    render(<App initialSession={mockCsSession} initialPath="/app/customer-service" />);

    expect(await screen.findByText('usr_cs_agent_01')).toBeInTheDocument();
    expect(screen.getByText(/Customer Operations Desk:/i)).toBeInTheDocument();
    expect(screen.getByText(/Consumer Account Status & Outage Verification/i)).toBeInTheDocument();

    // Switch to Complaints tab
    const compTab = screen.getByRole('button', { name: /Complaint History/i });
    fireEvent.click(compTab);

    expect(await screen.findByText(/Customer Operational Complaint Dockets/i)).toBeInTheDocument();
    expect(screen.getByText('CMP-2026-000101')).toBeInTheDocument();
  });

  // Test 7: Regulatory Auditor Workspace
  it('renders Regulatory Auditor Workspace with governance trace and PostgreSQL source health', async () => {
    render(<App initialSession={mockAuditorSession} initialPath="/app/auditor" />);

    expect(await screen.findByText('usr_reg_audit_01')).toBeInTheDocument();
    expect(screen.getByText(/Governance, Risk & Compliance Workspace:/i)).toBeInTheDocument();
    expect(screen.getByText(/gateway_app_role: INSERT ONLY/i)).toBeInTheDocument();

    // Switch to Data Provenance tab
    const provTab = screen.getByRole('button', { name: /Data Provenance/i });
    fireEvent.click(provTab);

    expect(await screen.findByText(/PostgreSQL Data Tier & Logical Schema Health/i)).toBeInTheDocument();
  });

  // Test 8: Fail-Closed Unauthorized Workspace Guard
  it('displays UnauthorizedView when a user attempts to access an unauthorized workspace', async () => {
    // Field Engineer accessing /app/control-room
    render(<App initialSession={mockFeNorthSession} initialPath="/app/control-room" />);

    expect(await screen.findByText(/Unauthorized Workspace Boundary/i)).toBeInTheDocument();
    expect(screen.getByText(/HTTP 403 · Access Restricted/i)).toBeInTheDocument();
    expect(screen.getAllByText(/field_engineer/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/\/app\/control-room/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Return to Authorized Workspace/i })).toBeInTheDocument();
  });

  // Test 9: Sign Out returns user to Landing Page
  it('logs out and redirects cleanly to Public Landing Page', async () => {
    render(<App initialSession={mockCrSession} initialPath="/app/control-room" />);

    expect(await screen.findByText('usr_control_01')).toBeInTheDocument();

    const signOutBtn = screen.getByRole('button', { name: /Sign Out/i });
    fireEvent.click(signOutBtn);

    expect(api.logout).toHaveBeenCalled();
    expect(
      await screen.findByText(/Unified Intelligence for Electrical Distribution Networks/i)
    ).toBeInTheDocument();
  });

  // Test 10: Conversational GIS Synchronization for out-of-extent outage queries
  it('automatically syncs GIS spatial dropdown and highlights affected North transformers after outage query', async () => {
    (api.getAreaAssets as any).mockImplementation((area: string) => {
      if (area === 'Madhurawada') {
        return Promise.resolve({
          type: 'FeatureCollection',
          features: [
            {
              type: 'Feature',
              id: 'DTS-VSP-0091',
              geometry: { type: 'Point', coordinates: [83.355, 17.805] },
              properties: {
                asset_id: 'DTS-VSP-0091',
                transformer_code: 'TR-0091',
                asset_type: 'transformer',
                division_id: 'VISAKHAPATNAM-NORTH',
                area_id: 'AREA-VSP-MADHURAWADA',
                status: 'IN_SERVICE',
              },
            },
          ],
        });
      }
      return Promise.resolve({ type: 'FeatureCollection', features: [] });
    });

    (api.queryGateway as any).mockResolvedValue({
      request_id: 'req-gis-sync-north',
      user_query: 'Show active outage locations in North',
      resolved_intent: 'get_outage_breakdown',
      policy_decision: 'PERMIT',
      explanation: 'Operational Outage Breakdown: North (20 active, 75 restored, 95 total).',
      execution_time_ms: 120,
      visualization: {
        action: 'HIGHLIGHT_AFFECTED_ASSETS',
        area_name: 'Madhurawada',
        affected_area_names: ['Madhurawada'],
        asset_ids: ['DTS-VSP-0091'],
        status_styling: { 'DTS-VSP-0091': 'OUTAGE_ACTIVE' },
        status_map: { 'DTS-VSP-0091': 'OUTAGE_ACTIVE' },
      },
      evidence: {
        records_returned_count: 95,
        source_record_ids: ['VISAKHAPATNAM-NORTH'],
        data: {
          affected_area_name: 'Madhurawada',
          active_transformer_ids: ['DTS-VSP-0091'],
        },
      },
    });

    render(<App initialSession={mockCrSession} initialPath="/app/control-room" />);

    const consoleTab = screen.getByRole('button', { name: /Operational Console/i });
    fireEvent.click(consoleTab);
    expect(await screen.findByText(/Conversational Operations Assistant/i)).toBeInTheDocument();

    const areaSelectBefore = screen.getByLabelText(/Area:/i) as HTMLSelectElement;
    expect(areaSelectBefore.value).toBe('Siripuram');

    const input = screen.getByPlaceholderText(/Ask a power grid operational question/i);
    fireEvent.change(input, { target: { value: 'Show active outage locations in North' } });
    fireEvent.click(screen.getByRole('button', { name: /Send query/i }));

    expect(
      await screen.findByText(/Operational Outage Breakdown: North/i)
    ).toBeInTheDocument();

    expect(api.getAreaAssets).toHaveBeenCalledWith('Madhurawada');
    const areaSelectAfter = screen.getByLabelText(/Area:/i) as HTMLSelectElement;
    expect(areaSelectAfter.value).toBe('Madhurawada');
  });

  // Test 11: Customer Service never triggers automatic restricted GIS requests
  it('does not request GIS area assets on Customer Service restore or when switching from Control Room', async () => {
    // A. Direct mount / session restore under customer_service
    render(<App initialSession={mockCsSession} initialPath="/app/customer-service" />);
    expect(await screen.findByText(/Customer Operations Desk:/i)).toBeInTheDocument();
    expect(api.getAreaAssets).not.toHaveBeenCalled();

    cleanup();

    // B. Switching from Control Room to Customer Service via header persona dropdown
    vi.clearAllMocks();
    (api.checkHealth as any).mockResolvedValue(true);
    (api.getAreaAssets as any).mockResolvedValue({ type: 'FeatureCollection', features: [] });
    (api.switchDemoProfile as any).mockResolvedValue(mockCsSession);

    render(<App initialSession={mockCrSession} initialPath="/app/control-room" />);
    expect(await screen.findByText(/Control Room Operator Workspace/i)).toBeInTheDocument();
    expect(api.getAreaAssets).toHaveBeenCalledWith('Siripuram');

    (api.getAreaAssets as any).mockClear();

    const dropdownBtn = screen.getByText('Control Room Operator').closest('button')!;
    fireEvent.click(dropdownBtn);
    const menu = screen.getByRole('menu');
    const csOption = within(menu).getByText('Customer Service Agent').closest('button')!;
    fireEvent.click(csOption);

    expect(await screen.findByText(/Customer Operations Desk:/i)).toBeInTheDocument();
    expect(api.getAreaAssets).not.toHaveBeenCalled();
  });
});
