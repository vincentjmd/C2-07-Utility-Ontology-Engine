import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { App } from '../App';
import { api } from '../services/api';
import { AuthSession } from '../types/auth';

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
    getSubstationHierarchy: vi.fn(),
    getDashboardMetrics: vi.fn(),
    getProvenanceSources: vi.fn(),
    searchConsumers: vi.fn(),
    getConsumerComplaints: vi.fn(),
  },
}));

const makeSession = (overrides: Partial<AuthSession>): AuthSession => ({
  profileKey: 'control_room_operator',
  token: 'mock-jwt',
  user_id: 'usr_test',
  user_role: 'control_room',
  division_scope: 'ALL',
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  ...overrides,
});

describe('Universal Contextual Assistant (19-Feature Accessibility)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.checkHealth as any).mockResolvedValue(true);
    (api.getAreaAssets as any).mockResolvedValue({ type: 'FeatureCollection', features: [] });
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
        pending_pole_allocation: 1,
      },
      operational_status: {
        active_outages: 70,
        restored_outages: 230,
        total_outages: 300,
        open_work_orders: 90,
        completed_work_orders: 210,
        total_work_orders: 300,
        active_complaints: 275,
        total_complaints: 550,
        conflicts_detected: 1,
      },
      reliability_indices: { saifi: 1.2, saidi: 45, caidi: 37.5, is_synthetic_demonstration: true, demonstration_disclosure: 'Synthetic' },
      consumer_categories: { domestic: 9601, commercial: 1440, industrial: 600, agricultural: 360 },
      provenance: { data_origin: 'SYNTHETIC_TEST_GRID', is_live_telemetry: false, division_scope: 'ALL', retrieved_at: new Date().toISOString(), database_connected: true },
    });
    (api.searchConsumers as any).mockResolvedValue({
      items: [{
        customer_id: 'CONS-VSP-0000001',
        customer_name: 'Ravi Kumar',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        locality: 'Siripuram',
        phone_number: '+91-98XXX-XXXXX',
        account_status: 'ACTIVE',
        connection_status: 'CONNECTED',
        supply_status: 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED',
        active_outage_id: null,
        pole_id: 'POL-VSP-00001',
        meter_number: 'MTR-00001',
      }],
      total: 1,
      limit: 20,
      offset: 0,
      division_scope: 'ALL',
      total_accounts: 12001,
      connected_count: 12000,
      pending_count: 1,
    });
    (api.getConsumerComplaints as any).mockResolvedValue([]);
    (api.listAuditLogs as any).mockResolvedValue({ total: 0, limit: 50, offset: 0, items: [] });
    (api.getProvenanceSources as any).mockResolvedValue({ schemas: [], synthetic_data_notice: 'synthetic' });
    (api.queryGateway as any).mockResolvedValue({
      request_id: 'req-1234',
      user_query: 'ok',
      resolved_intent: 'get_dashboard_kpis',
      policy_decision: 'PERMIT',
      explanation: 'Grounded response',
      execution_time_ms: 15,
      evidence: { data: { division_scope: 'ALL', operational_status: { active_outages: 70, restored_outages: 230 }, grid_inventory: { transformers_count: 300, poles_count: 13500 } } },
    });
  });

  it('opens universal assistant drawer on Control Room Dashboard, Topology, and Audit tabs with active_tab context', async () => {
    render(<App initialPath="/app/control-room" initialSession={makeSession({})} />);

    // Default tab is Grid Dashboard -> drawer initially closed, toggle button visible
    expect(screen.queryByTestId('universal-assistant-drawer')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    expect(screen.getByTestId('universal-assistant-drawer')).toBeInTheDocument();

    // Send query right from Grid Dashboard
    const input = screen.getByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Summarize dashboard KPIs' } });
    fireEvent.submit(input.closest('form')!);
    await waitFor(() => expect(api.queryGateway).toHaveBeenCalled());
    const ctx1 = (api.queryGateway as any).mock.calls[0][1];
    expect(ctx1.active_tab).toBe('dashboard');
    expect(ctx1.locality).toBe('Siripuram');

    // Switch to Topology Explorer and Audit tabs — drawer persists without leaving tab!
    fireEvent.click(screen.getByText('Topology Explorer'));
    expect(screen.getByTestId('universal-assistant-drawer')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Governance & Audit Trace'));
    expect(screen.getByTestId('universal-assistant-drawer')).toBeInTheDocument();

    // Esc closes drawer
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('universal-assistant-drawer')).not.toBeInTheDocument();
  });

  it('syncs Field Overview inline map preview and allows assistant on GIS, Topology, and Work Orders', async () => {
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-fe-1',
      user_query: 'Show active outages',
      resolved_intent: 'get_outage_breakdown',
      policy_decision: 'PERMIT',
      explanation: 'Madhurawada outage active',
      execution_time_ms: 20,
      visualization: {
        action: 'HIGHLIGHT_AFFECTED_ASSETS',
        area_name: 'Madhurawada',
        asset_ids: ['DTS-VSP-0091'],
        status_styling: { 'DTS-VSP-0091': 'OUTAGE_ACTIVE' },
      },
      evidence: { data: {}, source_record_ids: ['DTS-VSP-0091'] },
    });

    render(
      <App
        initialPath="/app/field-engineer"
        initialSession={makeSession({
          profileKey: 'field_engineer_north',
          user_id: 'usr_fe_n',
          user_role: 'field_engineer',
          division_scope: 'VISAKHAPATNAM-NORTH',
        })}
      />
    );

    const input = screen.getByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Total active outages in north' } });
    fireEvent.submit(input.closest('form')!);
    await waitFor(() => expect(screen.getByTestId('fe-overview-synced-map')).toBeInTheDocument());

    // Open drawer on Work Orders and click Inspect in AI
    fireEvent.click(screen.getByText('Work Orders (Read-Only)'));
    fireEvent.click(screen.getAllByText('Inspect in AI')[0]);
    expect(screen.getByTestId('universal-assistant-drawer')).toBeInTheDocument();
    await waitFor(() => expect(api.queryGateway).toHaveBeenCalledTimes(2));
    expect((api.queryGateway as any).mock.calls[1][1].selected_work_order_id).toBe('WO-VSP-N-0101');
  });

  it('opens drawer in-place on Customer Service Consumer Directory modal and strips all GIS fields from context', async () => {
    render(
      <App
        initialPath="/app/customer-service"
        initialSession={makeSession({
          profileKey: 'customer_service_agent',
          user_id: 'usr_cs_01',
          user_role: 'customer_service',
          division_scope: 'ALL',
        })}
      />
    );

    fireEvent.click(screen.getByText('Consumer Directory'));
    await waitFor(() => expect(screen.getByText('CONS-VSP-0000001')).toBeInTheDocument());
    fireEvent.click(screen.getByText('CONS-VSP-0000001'));
    await waitFor(() => expect(screen.getByText('Verify Outage in Assistant')).toBeInTheDocument());
    fireEvent.click(screen.getByText('Verify Outage in Assistant'));

    // Stays on Consumer Directory with drawer open instead of navigating away!
    expect(screen.getByTestId('universal-assistant-drawer')).toBeInTheDocument();
    expect(screen.getByText('Filter Consumer Directory')).toBeInTheDocument();
    await waitFor(() => expect(api.queryGateway).toHaveBeenCalled());
    const csCtx = (api.queryGateway as any).mock.calls[0][1];
    expect(csCtx.active_tab).toBe('connections');
    expect(csCtx.selected_consumer_id).toBe('CONS-VSP-0000001');
    expect(csCtx.locality).toBeUndefined();
    expect(csCtx.selected_asset_id).toBeUndefined();
  });

  it('switches AuditorWorkspace to Audit Overview tab when Inspect Audit Trace is clicked from Data Provenance', async () => {
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-aud-9999',
      user_query: 'Show denied queries',
      resolved_intent: 'get_audit_analytics',
      policy_decision: 'PERMIT',
      explanation: 'Found 3 denied queries',
      execution_time_ms: 12,
      evidence: {
        data: {
          total_matching_queries: 10,
          denied_queries_count: 3,
          recent_entries: [
            {
              request_id: 'req-aud-entry-1',
              user_role: 'field_engineer',
              overall_policy_decision: 'DENY',
              resolved_intent: 'get_transformer_details',
              raw_user_query: 'Inspect central transformer',
            },
          ],
        },
      },
    });

    render(
      <App
        initialPath="/app/auditor"
        initialSession={makeSession({
          profileKey: 'regulatory_auditor',
          user_id: 'usr_aud_01',
          user_role: 'auditor',
          division_scope: 'ALL',
        })}
      />
    );

    fireEvent.click(screen.getByText('Data Provenance'));
    expect(screen.getByText(/System Provenance & Logical Schemas/i)).toBeInTheDocument();

    const input = screen.getByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Show denied queries' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => expect(screen.getByText(/Inspect Trace/i)).toBeInTheDocument());
    fireEvent.click(screen.getByText(/Inspect Trace/i));

    await waitFor(() => expect(screen.getByText(/Regulatory Audit Log Explorer/i)).toBeInTheDocument());
  });

  it('initializes Field Engineer North and South Asset Topology on division-authorized IDs and sanitizes raw SQL errors (F-01, F-07)', async () => {
    render(
      <App
        initialPath="/app/field-engineer"
        initialSession={makeSession({
          profileKey: 'field_engineer_north',
          user_id: 'usr_fe_n',
          user_role: 'field_engineer',
          division_scope: 'VISAKHAPATNAM-NORTH',
        })}
      />
    );

    fireEvent.click(screen.getByText('Asset Topology'));
    await waitFor(() => expect(api.getConsumerHierarchy).toHaveBeenCalledWith('CONS-VSP-0003601'));
    expect(api.getConsumerHierarchy).not.toHaveBeenCalledWith('CONS-VSP-0000001');

    // Simulate backend error text containing SQL fragment; frontend must sanitize before display
    (api.queryGateway as any).mockRejectedValueOnce(
      new Error('500: Audit durability failure [SQL: INSERT INTO audit.gateway_query_audit_log] [parameters: secret]')
    );
    fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    const input = screen.getByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Check status' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => expect(screen.getByText(/temporary internal error/i)).toBeInTheDocument());
    expect(screen.queryByText(/INSERT INTO/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/\[SQL:/i)).not.toBeInTheDocument();
  });
});
