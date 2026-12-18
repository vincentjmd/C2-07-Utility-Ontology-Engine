import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { DashboardView } from '../components/DashboardView';
import { api } from '../services/api';
import { AuthSession } from '../types/auth';
import { DashboardMetricsResponse, ProvenanceSourcesResponse } from '../types/dashboard';

vi.mock('../services/api', () => ({
  api: {
    getDashboardMetrics: vi.fn(),
    getProvenanceSources: vi.fn(),
  },
}));

const mockControlRoomSession: AuthSession = {
  profileKey: 'control_room_operator',
  token: 'mock-jwt-cr',
  user_id: 'usr_control_01',
  user_role: 'control_room',
  division_scope: 'ALL',
  expires_at: Math.floor(Date.now() / 1000) + 3600,
};

const mockFieldEngineerSession: AuthSession = {
  profileKey: 'field_engineer_north',
  token: 'mock-jwt-fe',
  user_id: 'usr_fe_north_01',
  user_role: 'field_engineer',
  division_scope: 'VISAKHAPATNAM-NORTH',
  expires_at: Math.floor(Date.now() / 1000) + 3600,
};

const mockMetrics: DashboardMetricsResponse = {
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
    saifi: 0.981,
    saidi: 115.78,
    caidi: 150.12,
    is_synthetic_demonstration: true,
    demonstration_disclosure: 'Demonstration metrics derived from simulated event intervals in synthetic test database.',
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
};

const mockSources: ProvenanceSourcesResponse = {
  overall_status: 'HEALTHY',
  database_connected: true,
  system_architecture_disclosure:
    'All utility operational systems (network_gis, cis, oms, wfm, audit) are hosted as logical PostgreSQL schemas within the Utility Ontology Engine database rather than live external enterprise utility servers.',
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
};

describe('DashboardView Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.getDashboardMetrics as any).mockResolvedValue(mockMetrics);
    (api.getProvenanceSources as any).mockResolvedValue(mockSources);
  });

  it('renders workspace banner and KPI summary', async () => {
    render(<DashboardView session={mockControlRoomSession} />);

    expect(
      await screen.findByText(/Control Room Operator Workspace/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Role: control_room/i)).toBeInTheDocument();

    // Assert grid inventory counts
    expect(screen.getByText('4')).toBeInTheDocument(); // Substations
    expect(screen.getByText('20')).toBeInTheDocument(); // Feeders
    expect(screen.getAllByText('300').length).toBeGreaterThanOrEqual(1); // DTS
    expect(screen.getByText('13,501')).toBeInTheDocument(); // Poles
    expect(screen.getAllByText('12,001').length).toBeGreaterThanOrEqual(1); // Consumers & Connections
  });

  it('renders IEEE 1366 reliability indices with synthetic disclosure', async () => {
    render(<DashboardView session={mockControlRoomSession} />);

    expect(await screen.findByText('0.981')).toBeInTheDocument();
    expect(screen.getByText('SAIFI')).toBeInTheDocument();
    expect(screen.getByText('SAIDI')).toBeInTheDocument();
    expect(screen.getByText('115.78')).toBeInTheDocument();
    expect(screen.getByText('CAIDI')).toBeInTheDocument();
    expect(screen.getByText('150.12')).toBeInTheDocument();

    expect(
      screen.getByText(/Demonstration metrics derived from simulated event intervals/i)
    ).toBeInTheDocument();
  });

  it('renders operational disturbance snapshot and conflict banner', async () => {
    render(<DashboardView session={mockControlRoomSession} />);

    expect(await screen.findByText('70')).toBeInTheDocument(); // Active outages
    expect(screen.getByText('230')).toBeInTheDocument(); // Restored outages
    expect(screen.getAllByText('300').length).toBeGreaterThanOrEqual(1); // Total work orders
    expect(screen.getByText('550')).toBeInTheDocument(); // Complaints

    // Conflict banner
    expect(
      screen.getByText(/Cross-System Discrepancy Detected:/i)
    ).toBeInTheDocument();
  });

  it('renders APERC tariff breakdown cards', async () => {
    render(<DashboardView session={mockControlRoomSession} />);

    expect(await screen.findByText('9,601')).toBeInTheDocument();
    expect(screen.getByText(/Domestic \(Cat I\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Commercial \(Cat II\)/i)).toBeInTheDocument();
    expect(screen.getByText('1,440')).toBeInTheDocument();
    expect(screen.getByText(/Industrial \(Cat III\)/i)).toBeInTheDocument();
    expect(screen.getByText('600')).toBeInTheDocument();
  });

  it('renders SourceHealthPanel with architectural transparency', async () => {
    render(<DashboardView session={mockControlRoomSession} />);

    expect(
      await screen.findByText(/PostgreSQL Data Tier & Logical Schema Health/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/All utility operational systems \(network_gis, cis, oms, wfm, audit\) are hosted as logical PostgreSQL schemas/i)
    ).toBeInTheDocument();
    expect(screen.getByText('network_gis')).toBeInTheDocument();
    expect(screen.getByText('cis')).toBeInTheDocument();
    expect(screen.getByText('oms')).toBeInTheDocument();
    expect(screen.getByText('wfm')).toBeInTheDocument();
    expect(screen.getByText('audit')).toBeInTheDocument();
  });

  it('handles refresh button click smoothly', async () => {
    render(<DashboardView session={mockControlRoomSession} />);

    // Await initial async fetch to complete
    await screen.findByText('70');

    const refreshBtn = screen.getAllByRole('button', { name: /Refresh/i })[0];
    fireEvent.click(refreshBtn);

    await waitFor(() => {
      expect(api.getDashboardMetrics).toHaveBeenCalledTimes(2);
      expect(api.getProvenanceSources).toHaveBeenCalledTimes(2);
    });
  });

  it('displays role-specific contextual banner for field engineer', async () => {
    render(<DashboardView session={mockFieldEngineerSession} />);

    expect(
      await screen.findByText(/Field Engineer \(North\) Workspace/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Role: field_engineer/i)).toBeInTheDocument();
  });
});
