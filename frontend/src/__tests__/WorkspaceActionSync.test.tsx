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
  profileKey: 'customer_service_agent',
  token: 'mock-jwt',
  user_id: 'usr_sync_test',
  user_role: 'customer_service',
  division_scope: 'ALL',
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  ...overrides,
});

describe('Typed WorkspaceAction Synchronization & Contextual Triggers', () => {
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
      },
      operational_status: {
        active_outages: 70,
        restored_outages: 230,
        total_outages: 300,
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
      consumer_categories: {
        domestic: 9600,
        commercial: 1800,
        industrial: 350,
        agricultural: 251,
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
      database_engine: 'PostgreSQL 16',
      schemas: [],
      system_architecture_disclosure: 'Synthetic demo',
    });
    (api.searchConsumers as any).mockResolvedValue({
      total: 12001,
      total_accounts: 12001,
      connected_count: 12000,
      pending_count: 1,
      items: [],
    });
    (api.listAuditLogs as any).mockResolvedValue({
      items: [
        {
          request_id: '11111111-1111-1111-1111-111111111111',
          user_id: 'usr_audit_01',
          user_role: 'auditor',
          division_scope: 'ALL',
          raw_user_query: 'How many have failed?',
          resolved_intent: 'get_audit_analytics',
          overall_policy_decision: 'PERMIT',
          overall_status: 'FAILED',
          denial_reason: null,
          total_execution_time_ms: 15,
          retrieved_at: new Date().toISOString(),
        },
      ],
      total: 327,
    });
    (api.listWorkOrders as any).mockResolvedValue({
      total_matching: 90,
      open_count: 20,
      completed_count: 70,
      conflict_count: 0,
      division_scope: 'VISAKHAPATNAM-NORTH',
      items: [
        {
          work_order_id: 'WO-VSP-0100',
          division_id: 'VISAKHAPATNAM-NORTH',
          outage_id: 'OUT-VSP-ACT-0097',
          assigned_crew_id: 'CREW-NORTH-A',
          priority: 'HIGH',
          status: 'ON_SITE',
          restoration_status: 'CREW_ON_SITE',
          affected_transformer_id: 'DTS-VSP-0091',
          affected_transformer_code: 'TR-0091',
          area_name: 'Madhurawada',
          has_conflict: false,
        },
      ],
      retrieved_at: new Date().toISOString(),
    });
    (api.listComplaints as any).mockResolvedValue({
      total_matching: 549,
      open_count: 100,
      closed_count: 449,
      division_scope: 'ALL',
      items: [
        {
          complaint_id: 'CMP-VSP-00001',
          customer_id: 'CONS-VSP-0000001',
          division_id: 'VISAKHAPATNAM-CENTRAL',
          locality: 'Siripuram',
          related_outage_id: 'OUT-CONFLICT-01',
          category: 'NO_POWER',
          status: 'REGISTERED',
          complaint_text: 'No supply reported.',
          complaint_created_at: new Date().toISOString(),
        },
      ],
    });
  });

  it('D1: SYNC_CONSUMER_DIRECTORY updates Consumer Directory locality filter and count', async () => {
    render(
      <App
        initialSession={makeSession({ user_role: 'customer_service', profileKey: 'customer_service_agent' })}
        initialPath="/app/customer-service"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Consumer Directory/i }));
    await waitFor(() => expect(api.searchConsumers).toHaveBeenCalled());

    (api.searchConsumers as any).mockResolvedValueOnce({
      total: 1600,
      total_accounts: 12001,
      connected_count: 12000,
      pending_count: 1,
      items: [],
    });
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-cs-madhurawada',
      user_query: 'Show me consumers in Madhurawada',
      resolved_intent: 'search_consumer_directory',
      policy_decision: 'PERMIT',
      explanation: 'Consumer Directory matched 1,600 account(s) in Madhurawada.',
      evidence: { data: { total_matching: 1600, locality_filter: 'Madhurawada' } },
      execution_time_ms: 25,
      workspace_action: {
        action_type: 'APPLY_FILTERS',
        target_tab: 'connections',
        entity_type: 'consumer',
        outcome_expectation: 'APPLY',
        filters: { query: '', locality: 'Madhurawada', connection_status: 'ALL', supply_status: 'ALL' },
        selected_id: null,
        reason: 'Synced Consumer Directory to Madhurawada.',
      },
    });

    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Show me consumers in Madhurawada' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(api.searchConsumers).toHaveBeenCalledWith(
        expect.objectContaining({ locality: 'Madhurawada' })
      );
    });
    expect(await screen.findByText(/Workspace Sync: APPLIED/i)).toBeInTheDocument();
  });

  it('D3: Field Engineer live work orders and Inspect in AI passes WO-* + OUT-* and clears stale selection on drawer close', async () => {
    (api.queryGateway as any).mockResolvedValue({
      request_id: 'req-wo-inspect',
      user_query: 'Inspect work order WO-VSP-0100 and linked outage OUT-VSP-ACT-0097',
      resolved_intent: 'get_work_order_details+get_outage_details',
      policy_decision: 'PERMIT',
      explanation: 'Work Order WO-VSP-0100 is ON_SITE on linked outage OUT-VSP-ACT-0097.',
      evidence: { data: { work_order: { work_order_id: 'WO-VSP-0100' } } },
      execution_time_ms: 35,
      workspace_action: {
        action_type: 'SELECT_WORK_ORDER',
        target_tab: 'workorders',
        outcome_expectation: 'APPLY',
        filters: { status: 'ALL' },
        selected_id: 'WO-VSP-0100',
        reason: 'Highlighted WO-VSP-0100.',
      },
    });

    render(
      <App
        initialSession={makeSession({
          user_role: 'field_engineer',
          profileKey: 'field_engineer_north',
          division_scope: 'VISAKHAPATNAM-NORTH',
        })}
        initialPath="/app/field-engineer"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Work Orders/i }));
    expect(await screen.findByText('WO-VSP-0100')).toBeInTheDocument();
    expect(screen.getByText('OUT-VSP-ACT-0097')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Inspect in AI/i }));
    await waitFor(() => {
      expect(api.queryGateway).toHaveBeenCalledWith(
        'Inspect work order WO-VSP-0100 and linked outage OUT-VSP-ACT-0097',
        expect.objectContaining({ selected_work_order_id: 'WO-VSP-0100' })
      );
    });

    // Close drawer -> clears stale selected_work_order_id before next query
    fireEvent.click(await screen.findByTestId('close-assistant-drawer-btn'));
    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Summary of work orders' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(api.queryGateway).toHaveBeenLastCalledWith(
        'Summary of work orders',
        expect.objectContaining({ selected_work_order_id: null })
      );
    });
  });

  it('D4: Auditor SYNC_AUDIT_FILTERS passes overall_status=FAILED to backend /audit/logs', async () => {
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-audit-fail',
      user_query: 'How many have failed?',
      resolved_intent: 'get_audit_analytics',
      policy_decision: 'PERMIT',
      explanation: '327 logged gateway request(s) with execution overall_status=FAILED.',
      evidence: { data: { failed_queries_count: 327, total_matching_queries: 327 } },
      execution_time_ms: 20,
      workspace_action: {
        action_type: 'SYNC_AUDIT_FILTERS',
        target_tab: 'audit_log',
        outcome_expectation: 'APPLY',
        filters: { overall_status: 'FAILED', user_role: 'ALL' },
        selected_id: null,
        reason: 'Filtered Audit Log to FAILED records.',
      },
    });

    render(
      <App
        initialSession={makeSession({
          user_role: 'auditor',
          profileKey: 'regulatory_auditor',
          division_scope: 'ALL',
        })}
        initialPath="/app/auditor"
      />
    );

    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'How many have failed?' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(api.listAuditLogs).toHaveBeenCalledWith(
        50,
        0,
        expect.objectContaining({ overall_status: 'FAILED' })
      );
    });
    expect(await screen.findByText(/Workspace Sync: APPLIED/i)).toBeInTheDocument();
  });

  it('Universal Sync: Auditor SYNC_PERMISSION_VIEW and SYNC_PROVENANCE_VIEW update Governance & Provenance panels', async () => {
    (api.queryGateway as any)
      .mockResolvedValueOnce({
        request_id: 'req-aud-perm',
        user_query: 'Can I delete audit logs?',
        resolved_intent: 'lookup_session_permissions',
        policy_decision: 'PERMIT',
        explanation: 'Gateway is read-only; write/delete denied.',
        execution_time_ms: 12,
        workspace_action: {
          action_type: 'SYNC_PERMISSION_VIEW',
          target_tab: 'governance',
          entity_type: 'permission',
          outcome_expectation: 'APPLY',
          result_payload: {
            caller_role: 'auditor',
            division_scope: 'ALL',
            check_action: 'write',
            write_permitted: false,
          },
          reason: 'Updated Governance permission check panel.',
        },
      })
      .mockResolvedValueOnce({
        request_id: 'req-aud-prov',
        user_query: 'Inspect oms schema provenance',
        resolved_intent: 'get_system_provenance',
        policy_decision: 'PERMIT',
        explanation: 'Schema oms has 2 tables.',
        execution_time_ms: 15,
        workspace_action: {
          action_type: 'SYNC_PROVENANCE_VIEW',
          target_tab: 'provenance',
          entity_type: 'schema',
          selected_id: 'oms',
          outcome_expectation: 'APPLY',
          filters: { schema_name: 'oms' },
          result_payload: {
            schemas: [{ schema_name: 'oms', tables: ['outage', 'outage_event'], total_records: 300 }],
          },
          reason: 'Highlighted oms schema in Provenance panel.',
        },
      });

    render(
      <App
        initialSession={makeSession({
          user_role: 'auditor',
          profileKey: 'regulatory_auditor',
          division_scope: 'ALL',
        })}
        initialPath="/app/auditor"
      />
    );

    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Can I delete audit logs?' } });
    fireEvent.submit(input.closest('form')!);

    expect(await screen.findByTestId('governance-permission-sync')).toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'Inspect oms schema provenance' } });
    fireEvent.submit(input.closest('form')!);

    expect(await screen.findByTestId('provenance-schema-detail')).toHaveTextContent('oms');
  });

  it('Universal Sync: Dashboard SYNC_CHART_DATA renders comparison chart', async () => {
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-cr-chart',
      user_query: 'Compare Madhurawada and Siripuram active outages',
      resolved_intent: 'count_utility_entities',
      policy_decision: 'PERMIT',
      explanation: 'Madhurawada vs Siripuram comparison.',
      execution_time_ms: 20,
      workspace_action: {
        action_type: 'SYNC_CHART_DATA',
        target_tab: 'dashboard',
        outcome_expectation: 'APPLY',
        result_payload: {
          visualization: {
            action: 'SHOW_COMPARISON_CHART',
            chart_data: {
              type: 'bar',
              title: 'Active Outages Comparison',
              labels: ['Madhurawada', 'Siripuram'],
              series: [12, 25],
            },
          },
        },
        reason: 'Rendered comparison chart.',
      },
    });

    render(
      <App
        initialSession={makeSession({
          user_role: 'control_room',
          profileKey: 'control_room_operator',
          division_scope: 'ALL',
        })}
        initialPath="/app/control-room"
      />
    );

    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Compare Madhurawada and Siripuram active outages' } });
    fireEvent.submit(input.closest('form')!);

    expect(await screen.findByTestId('dashboard-synced-chart')).toHaveTextContent('Active Outages Comparison');
  });

  it('Topology Sync: SYNC_TOPOLOGY_VIEW updates CONS-VSP-0000001 to CONS-VSP-0003671 and only reports APPLIED after verified load', async () => {
    (api.getConsumerHierarchy as any).mockImplementation(async (cid: string) => ({
      customer_id: cid,
      division_id: cid === 'CONS-VSP-0003671' ? 'DIV-VSP-NORTH' : 'DIV-VSP-SOUTH',
      topology_status: 'CONNECTED',
      consumer: {
        customer_id: cid,
        customer_name: cid === 'CONS-VSP-0003671' ? 'Consumer 3671' : 'Consumer 1',
        division_id: cid === 'CONS-VSP-0003671' ? 'DIV-VSP-NORTH' : 'DIV-VSP-SOUTH',
        account_status: 'ACTIVE',
        billing_address: cid === 'CONS-VSP-0003671' ? 'Madhurawada' : 'Siripuram',
        source_updated_at: '2026-01-01T00:00:00Z',
      },
      substation: { substation_id: 'SUB-VSP-002', substation_name: 'Madhurawada 33/11kV', division_id: 'DIV-VSP-NORTH', area_id: 'AREA-001', status: 'ACTIVE', voltage_kv: 33, capacity_mva: 20, source_updated_at: '2026-01-01T00:00:00Z' },
      feeder: { feeder_id: 'FDR-VSP-006', substation_id: 'SUB-VSP-002', division_id: 'DIV-VSP-NORTH', feeder_name: 'FDR-06', status: 'ACTIVE', operating_voltage_kv: 11, max_capacity_amps: 400, source_updated_at: '2026-01-01T00:00:00Z' },
      transformer: { transformer_id: 'DTS-VSP-0100', feeder_id: 'FDR-VSP-006', transformer_code: 'DTS-VSP-0100', division_id: 'DIV-VSP-NORTH', area_id: 'AREA-001', status: 'ACTIVE', capacity_kva: 250, source_updated_at: '2026-01-01T00:00:00Z' },
      pole: { pole_id: 'POLE-3671', division_id: 'DIV-VSP-NORTH', pole_code: 'P-3671', pole_type: 'RCC', status: 'ACTIVE', mapping_status: 'VERIFIED', source_updated_at: '2026-01-01T00:00:00Z' },
      service_connection: { connection_id: 'CONN-3671', customer_id: cid, pole_id: 'POLE-3671', division_id: 'DIV-VSP-NORTH', connection_status: 'CONNECTED', meter_number: 'MTR-3671', phase_type: '1P', source_updated_at: '2026-01-01T00:00:00Z' },
      path_summary: [],
      retrieved_at: '2026-01-01T00:00:00Z',
    }));

    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-topo-3671',
      user_query: 'Show me the details of consumer 3671',
      resolved_intent: 'search_consumer_directory+get_consumer_upstream_hierarchy',
      policy_decision: 'PERMIT',
      explanation: 'Consumer CONS-VSP-0003671 in Madhurawada is CONNECTED.',
      execution_time_ms: 25,
      workspace_action: {
        action_type: 'SYNC_TOPOLOGY_VIEW',
        target_tab: 'topology',
        entity_type: 'consumer',
        selected_id: 'CONS-VSP-0003671',
        entity_ids: ['CONS-VSP-0003671'],
        outcome_expectation: 'APPLY',
        filters: { mode: 'consumer', query: 'CONS-VSP-0003671' },
        reason: 'Synchronized Network Topology Explorer for CONS-VSP-0003671.',
      },
    });

    render(
      <App
        initialSession={makeSession({
          user_role: 'control_room',
          profileKey: 'control_room_operator',
          division_scope: 'ALL',
        })}
        initialPath="/app/control-room"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Topology Explorer/i }));
    await waitFor(() => {
      expect(screen.getByTestId('topology-consumer-hierarchy')).toHaveAttribute(
        'data-selected-customer-id',
        'CONS-VSP-0000001'
      );
    });

    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'Show me the details of consumer 3671' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(api.getConsumerHierarchy).toHaveBeenCalledWith('CONS-VSP-0003671');
    });
    expect(await screen.findByText(/Workspace Sync: APPLIED/i)).toBeInTheDocument();
    expect(screen.getByTestId('topology-search-input')).toHaveValue('CONS-VSP-0003671');
    expect(screen.getByTestId('topology-consumer-hierarchy')).toHaveAttribute(
      'data-selected-customer-id',
      'CONS-VSP-0003671'
    );
  });

  it('Topology Sync: reports FAILED (never APPLIED) if hierarchy API fails or returns stale customer', async () => {
    (api.getConsumerHierarchy as any).mockImplementation(async (cid: string) => {
      if (cid === 'CONS-VSP-0007201') {
        throw new Error('403 Forbidden: Cross-division access denied');
      }
      // Also return stale CONS-VSP-0000001 even when requested for CONS-VSP-0003671
      return {
        customer_id: 'CONS-VSP-0000001',
        division_id: 'DIV-VSP-SOUTH',
        topology_status: 'CONNECTED',
        consumer: {
          customer_id: 'CONS-VSP-0000001',
          customer_name: 'Consumer 1',
          division_id: 'DIV-VSP-SOUTH',
          account_status: 'ACTIVE',
          source_updated_at: '2026-01-01T00:00:00Z',
        },
        path_summary: [],
        retrieved_at: '2026-01-01T00:00:00Z',
      };
    });

    (api.queryGateway as any)
      .mockResolvedValueOnce({
        request_id: 'req-topo-err',
        user_query: 'Show consumer 7201',
        resolved_intent: 'get_consumer_upstream_hierarchy',
        policy_decision: 'PERMIT',
        explanation: 'Loading 7201.',
        execution_time_ms: 20,
        workspace_action: {
          action_type: 'SYNC_TOPOLOGY_VIEW',
          target_tab: 'topology',
          entity_type: 'consumer',
          selected_id: 'CONS-VSP-0007201',
          outcome_expectation: 'APPLY',
          filters: { mode: 'consumer' },
          reason: 'Sync 7201.',
        },
      })
      .mockResolvedValueOnce({
        request_id: 'req-topo-stale',
        user_query: 'Show consumer 3671',
        resolved_intent: 'get_consumer_upstream_hierarchy',
        policy_decision: 'PERMIT',
        explanation: 'Loading 3671.',
        execution_time_ms: 20,
        workspace_action: {
          action_type: 'SYNC_TOPOLOGY_VIEW',
          target_tab: 'topology',
          entity_type: 'consumer',
          selected_id: 'CONS-VSP-0003671',
          outcome_expectation: 'APPLY',
          filters: { mode: 'consumer' },
          reason: 'Sync 3671.',
        },
      });

    render(
      <App
        initialSession={makeSession({
          user_role: 'control_room',
          profileKey: 'control_room_operator',
          division_scope: 'ALL',
        })}
        initialPath="/app/control-room"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Topology Explorer/i }));
    await waitFor(() => {
      expect(screen.getByTestId('topology-consumer-hierarchy')).toHaveAttribute(
        'data-selected-customer-id',
        'CONS-VSP-0000001'
      );
    });

    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');

    fireEvent.change(input, { target: { value: 'Show consumer 7201' } });
    fireEvent.submit(input.closest('form')!);
    expect(await screen.findByText(/Workspace Sync: FAILED/i)).toBeInTheDocument();
    expect(screen.queryByText(/Workspace Sync: APPLIED/i)).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'Show consumer 3671' } });
    fireEvent.submit(input.closest('form')!);
    await waitFor(() => {
      expect(screen.getAllByText(/Workspace Sync: FAILED/i)).toHaveLength(2);
    });
    expect(screen.queryByText(/Workspace Sync: APPLIED/i)).not.toBeInTheDocument();
  });

  it('Page-Aware Snapshot: Grid Dashboard sends live rendered metrics snapshot & handles NOT_REQUIRED + planner error fallback cleanly', async () => {
    (api.queryGateway as any)
      .mockResolvedValueOnce({
        request_id: 'req-dash-explain',
        user_query: 'What am I looking at?',
        resolved_intent: null,
        policy_decision: 'PERMIT',
        explanation: 'You are viewing Grid Dashboard filtered to ALL with 300 transformers.',
        execution_time_ms: 8,
        tools_used: [],
        workspace_action: {
          action_type: 'NONE',
          outcome_expectation: 'NOT_REQUIRED',
          reason: 'Explained active visible workspace without mutating state.',
        },
      })
      .mockRejectedValueOnce(new Error('LLM intent resolution error: Conversational planner is unavailable.'));

    render(
      <App
        initialSession={makeSession({
          user_role: 'control_room',
          profileKey: 'control_room_operator',
          division_scope: 'ALL',
        })}
        initialPath="/app/control-room"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Grid Dashboard/i }));
    await waitFor(() => {
      expect(api.getDashboardMetrics).toHaveBeenCalled();
    });

    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'What am I looking at?' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(api.queryGateway).toHaveBeenCalledWith(
        'What am I looking at?',
        expect.objectContaining({
          active_tab: 'dashboard',
          workspace_snapshot: expect.objectContaining({
            active_tab: 'dashboard',
            selected_division: 'ALL',
            metrics: expect.objectContaining({
              grid_inventory: expect.objectContaining({ transformers_count: 300 }),
            }),
          }),
        })
      );
    });
    expect(await screen.findByText(/Workspace Sync: NOT_REQUIRED/i)).toBeInTheDocument();
    expect(screen.queryByText(/Workspace Sync: APPLIED/i)).not.toBeInTheDocument();

    // Planner failure preserves query text and clearly indicates no tools ran
    fireEvent.change(input, { target: { value: 'Show failed outages' } });
    fireEvent.submit(input.closest('form')!);
    expect(await screen.findByText(/Unable to route query "Show failed outages"/i)).toBeInTheDocument();
    expect(screen.getByText(/No operational tools ran/i)).toBeInTheDocument();
  });

  it('Page-Aware Snapshot: Customer Service Consumer Directory sends PII-minimized counts without GIS fields', async () => {
    (api.searchConsumers as any).mockResolvedValue({
      items: [
        {
          customer_id: 'CONS-VSP-0003671',
          customer_name: 'Private Name',
          division_id: 'VISAKHAPATNAM-NORTH',
          account_status: 'ACTIVE',
          consumer_category: 'DOMESTIC',
          sanctioned_load_kw: 4.5,
          billing_address: 'Secret Street 1',
          locality: 'Madhurawada',
          supply_status: 'ENERGIZED',
        },
      ],
      total: 1600,
      limit: 20,
      offset: 0,
      division_scope: 'ALL',
      total_accounts: 12001,
      connected_count: 12000,
      pending_count: 1,
    });
    (api.queryGateway as any).mockResolvedValueOnce({
      request_id: 'req-cs-dir-explain',
      user_query: 'What is this table showing?',
      resolved_intent: null,
      policy_decision: 'PERMIT',
      explanation: 'Consumer Directory shows 1 visible row out of 1,600 matching accounts.',
      execution_time_ms: 8,
      tools_used: [],
      workspace_action: {
        action_type: 'NONE',
        outcome_expectation: 'NOT_REQUIRED',
        reason: 'Explained active visible workspace without mutating state.',
      },
    });

    render(
      <App
        initialSession={makeSession({
          user_role: 'customer_service',
          profileKey: 'customer_service_agent',
          division_scope: 'ALL',
        })}
        initialPath="/app/customer-service"
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /Consumer Directory/i }));
    await waitFor(() => {
      expect(api.searchConsumers).toHaveBeenCalled();
    });

    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');
    fireEvent.change(input, { target: { value: 'What is this table showing?' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(api.queryGateway).toHaveBeenCalledWith(
        'What is this table showing?',
        expect.objectContaining({
          active_tab: 'connections',
          workspace_snapshot: expect.objectContaining({
            active_tab: 'connections',
            displayed_count: 1,
            total_count: 1600,
            baseline_total: 12001,
          }),
        })
      );
    });
    const sentCtx = (api.queryGateway as any).mock.calls[0][1];
    expect(sentCtx.workspace_snapshot.selected_area).toBeUndefined();
    expect(sentCtx.workspace_snapshot.selected_asset_id).toBeUndefined();
    expect(await screen.findByText(/Workspace Sync: NOT_REQUIRED/i)).toBeInTheDocument();
  });

  it('State Persistence: tracks rejected_entity_ids across subsequent assistant turns', async () => {
    (api.queryGateway as any)
      .mockResolvedValueOnce({
        request_id: 'req-rej-1',
        user_query: 'Ignore the second candidate and check the first',
        resolved_intent: 'get_consumer_outage_status',
        policy_decision: 'PERMIT',
        explanation: 'Excluded CONS-VSP-0004132 and inspected CONS-VSP-0000001.',
        execution_time_ms: 11,
        tools_used: ['get_consumer_outage_status'],
        execution_trace: {
          semantic_meta: {
            rejected_entity_ids: ['CONS-VSP-0004132'],
            chosen_alternative_id: 'CONS-VSP-0000001',
          },
        },
        workspace_action: {
          action_type: 'NONE',
          outcome_expectation: 'NOT_REQUIRED',
          reason: 'Candidate exclusion applied.',
        },
      })
      .mockResolvedValueOnce({
        request_id: 'req-rej-2',
        user_query: 'What about the remaining alternative?',
        resolved_intent: 'get_consumer_outage_status',
        policy_decision: 'PERMIT',
        explanation: 'Kept CONS-VSP-0004132 excluded.',
        execution_time_ms: 9,
        tools_used: ['get_consumer_outage_status'],
        workspace_action: {
          action_type: 'NONE',
          outcome_expectation: 'NOT_REQUIRED',
          reason: 'Follow-up executed with exclusions.',
        },
      });

    render(
      <App
        initialSession={makeSession({
          user_role: 'customer_service',
          profileKey: 'customer_service_agent',
          division_scope: 'ALL',
        })}
        initialPath="/app/customer-service"
      />
    );

    if (!screen.queryByTestId('assistant-chat-input')) {
      fireEvent.click(screen.getByTestId('toggle-assistant-btn'));
    }
    const input = await screen.findByTestId('assistant-chat-input');

    fireEvent.change(input, { target: { value: 'Ignore the second candidate and check the first' } });
    fireEvent.submit(input.closest('form')!);
    expect(await screen.findByText(/Excluded CONS-VSP-0004132/i)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'What about the remaining alternative?' } });
    fireEvent.submit(input.closest('form')!);
    expect(await screen.findByText(/Kept CONS-VSP-0004132 excluded/i)).toBeInTheDocument();

    const secondCallCtx = (api.queryGateway as any).mock.calls[1][1];
    expect(secondCallCtx.rejected_entity_ids).toEqual(['CONS-VSP-0004132']);
  });
});
