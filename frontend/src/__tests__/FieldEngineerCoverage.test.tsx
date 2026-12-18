import { render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { FieldEngineerWorkspace } from '../components/workspaces/FieldEngineerWorkspace';
import { AuthSession } from '../types/auth';
import { api } from '../services/api';

vi.mock('../services/api', () => ({
  api: {
    getDashboardMetrics: vi.fn(),
    getAssignedCoverage: vi.fn(),
    listWorkOrders: vi.fn(),
    getConsumerUpstreamHierarchy: vi.fn(),
    getSubstationDownstreamTree: vi.fn(),
    getFeederDownstreamTree: vi.fn(),
    getTransformerHierarchy: vi.fn(),
  },
}));

const baseProps = {
  activeTab: 'overview' as const,
  messages: [],
  isGatewayLoading: false,
  onSendQuery: vi.fn().mockResolvedValue(undefined),
  onInspectEvidence: vi.fn(),
  selectedArea: 'Madhurawada',
  onSelectArea: vi.fn(),
  assetCollection: null,
  poleCollection: null,
  selectedTransformer: null,
  onSelectTransformer: vi.fn(),
  mapCenter: [17.78, 83.34] as [number, number],
  mapZoom: 12,
  isMapLoading: false,
  mapError: null,
  onRefreshMap: vi.fn(),
  onResetView: vi.fn(),
  isEvidenceOpen: false,
  selectedResponse: null,
  onCloseEvidence: vi.fn(),
};

const northSession: AuthSession = {
  token: 'tok-north',
  user_id: 'usr_fe_north_01',
  user_role: 'field_engineer',
  division_scope: 'VISAKHAPATNAM-NORTH',
  display_name: 'Field Engineer (North Division)',
  expires_at: 9999999999,
};

const southSession: AuthSession = {
  token: 'tok-south',
  user_id: 'usr_fe_south_01',
  user_role: 'field_engineer',
  division_scope: 'VISAKHAPATNAM-SOUTH',
  display_name: 'Field Engineer (South Division)',
  expires_at: 9999999999,
};

describe('Field Engineer My Assigned Coverage card', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getDashboardMetrics).mockResolvedValue({
      division_scope: 'VISAKHAPATNAM-NORTH',
      grid_inventory: {
        substations_count: 1,
        feeders_count: 6,
        transformers_count: 90,
        poles_count: 4050,
        in_line_poles_count: 3250,
        tap_off_poles_count: 800,
        consumers_count: 3600,
        connections_count: 3600,
      },
      operational_status: {
        active_outages: 20,
        restored_outages: 75,
        total_outages: 95,
        open_work_orders: 20,
        completed_work_orders: 75,
        total_work_orders: 95,
        active_complaints: 165,
        total_complaints: 165,
        conflicts_detected: 0,
      },
      reliability_indices: {
        saifi: 0.5,
        saidi: 90,
        caidi: 180,
        is_synthetic_demonstration: true,
        demonstration_disclosure: 'Synthetic',
      },
      consumer_categories: { domestic: 2600, commercial: 650, industrial: 200, agricultural: 150 },
      provenance: {
        data_origin: 'SYNTHETIC_TEST_GRID',
        is_live_telemetry: false,
        division_scope: 'VISAKHAPATNAM-NORTH',
        retrieved_at: '2026-12-16T05:30:00Z',
        database_connected: true,
      },
    });
    vi.mocked(api.listWorkOrders).mockResolvedValue({
      total_matching: 0,
      open_count: 0,
      completed_count: 0,
      conflict_count: 0,
      division_scope: 'VISAKHAPATNAM-NORTH',
      items: [],
      retrieved_at: '2026-12-16T05:30:00Z',
    });
  });

  it('displays North Field Engineer division, consumer count, contiguous range, and scope explanation', async () => {
    vi.mocked(api.getAssignedCoverage).mockResolvedValue({
      division_id: 'VISAKHAPATNAM-NORTH',
      division_label: 'Visakhapatnam North',
      localities: ['Madhurawada', 'MVP Colony'],
      accessible_consumers_count: 3600,
      consumer_id_ranges: [{ start_id: 'CONS-VSP-0003601', end_id: 'CONS-VSP-0007200', count: 3600 }],
      additional_ranges_count: 0,
      is_contiguous: true,
      has_sufficient_range_data: true,
      coverage_description: 'Single contiguous range covering all 3,600 authorized consumer accounts.',
      scope_explanation: 'Consumers shown above belong to Visakhapatnam North and fall within your authorized topology inspection scope.',
      retrieved_at: '2026-12-16T05:30:00Z',
    });

    render(<FieldEngineerWorkspace {...baseProps} session={northSession} />);

    expect(screen.getByText('My Assigned Coverage')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText('CONS-VSP-0003601 – CONS-VSP-0007200')).toBeInTheDocument();
    });
    const card = screen.getByTestId('fe-assigned-coverage-card');
    expect(card).toHaveTextContent('Visakhapatnam North');
    expect(card).toHaveTextContent('3,600');
    expect(card).toHaveTextContent('authorized topology inspection scope');
  });

  it('displays South Field Engineer multi-range non-contiguous identifiers without inventing continuity', async () => {
    vi.mocked(api.getAssignedCoverage).mockResolvedValue({
      division_id: 'VISAKHAPATNAM-SOUTH',
      division_label: 'Visakhapatnam South',
      localities: ['Gajuwaka', 'Kurmannapalem'],
      accessible_consumers_count: 4800,
      consumer_id_ranges: [
        { start_id: 'CONS-VSP-0007201', end_id: 'CONS-VSP-0009000', count: 1800 },
        { start_id: 'CONS-VSP-0009050', end_id: 'CONS-VSP-0012049', count: 3000 },
      ],
      additional_ranges_count: 0,
      is_contiguous: false,
      has_sufficient_range_data: true,
      coverage_description: 'Consumers span 2 non-contiguous identifier ranges across 4,800 accounts.',
      scope_explanation: 'Consumers shown above belong to Visakhapatnam South and fall within your authorized topology inspection scope.',
      retrieved_at: '2026-12-16T05:30:00Z',
    });

    render(<FieldEngineerWorkspace {...baseProps} session={southSession} selectedArea="Gajuwaka" />);

    await waitFor(() => {
      expect(screen.getByText('CONS-VSP-0007201 – CONS-VSP-0009000')).toBeInTheDocument();
      expect(screen.getByText('CONS-VSP-0009050 – CONS-VSP-0012049')).toBeInTheDocument();
    });
    expect(screen.getByTestId('fe-assigned-coverage-card')).toHaveTextContent('Visakhapatnam South');
    expect(screen.getByTestId('fe-assigned-coverage-card')).toHaveTextContent('4,800');
  });

  it('renders empty and error states gracefully without inventing IDs', async () => {
    vi.mocked(api.getAssignedCoverage).mockResolvedValueOnce({
      division_id: 'VISAKHAPATNAM-NORTH',
      division_label: 'Visakhapatnam North',
      localities: [],
      accessible_consumers_count: 0,
      consumer_id_ranges: [],
      additional_ranges_count: 0,
      is_contiguous: true,
      has_sufficient_range_data: false,
      coverage_description: 'No consumer accounts are currently assigned to this division.',
      scope_explanation: 'Consumers shown above belong to Visakhapatnam North and fall within your authorized topology inspection scope.',
      retrieved_at: '2026-12-16T05:30:00Z',
    });

    const { rerender } = render(<FieldEngineerWorkspace {...baseProps} session={northSession} />);
    await waitFor(() => {
      expect(screen.getByText('No consumers mapped to this division.')).toBeInTheDocument();
    });

    vi.mocked(api.getAssignedCoverage).mockRejectedValueOnce(new Error('Coverage lookup temporarily unavailable'));
    rerender(<FieldEngineerWorkspace {...baseProps} session={southSession} selectedArea="Gajuwaka" />);
    await waitFor(() => {
      expect(screen.getByText('Coverage lookup temporarily unavailable')).toBeInTheDocument();
    });
  });

  it('never fetches or displays coverage card when session role is not field_engineer', () => {
    const csSession: AuthSession = {
      ...northSession,
      user_role: 'customer_service',
      division_scope: 'ALL',
    };
    render(<FieldEngineerWorkspace {...baseProps} session={csSession} />);
    expect(screen.queryByTestId('fe-assigned-coverage-card')).not.toBeInTheDocument();
    expect(api.getAssignedCoverage).not.toHaveBeenCalled();
  });
});
