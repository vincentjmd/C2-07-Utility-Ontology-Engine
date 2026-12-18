import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { TopologyExplorer } from '../components/TopologyExplorer';
import { api } from '../services/api';
import { ConsumerUpstreamHierarchyResponse } from '../types/network';

const mockHierarchy: ConsumerUpstreamHierarchyResponse = {
  customer_id: 'CONS-VSP-0000001',
  division_id: 'VISAKHAPATNAM-CENTRAL',
  topology_status: 'CONNECTED',
  missing_parent_entity: null,
  gap_reason: null,
  consumer: {
    customer_id: 'CONS-VSP-0000001',
    customer_name: 'Test Consumer',
    division_id: 'VISAKHAPATNAM-CENTRAL',
    account_status: 'ACTIVE',
    consumer_category: 'DOMESTIC',
    sanctioned_load_kw: 3.0,
    billing_address: 'Plot 1, Visakhapatnam',
    source_updated_at: '2026-10-01T00:00:00Z',
  },
  service_connection: {
    connection_id: 'CONN-VSP-0000001',
    customer_id: 'CONS-VSP-0000001',
    pole_id: 'POL-VSP-000001',
    division_id: 'VISAKHAPATNAM-CENTRAL',
    connection_status: 'CONNECTED',
    meter_number: 'MTR-VSP-0000001',
    phase_type: '1_PHASE',
    source_updated_at: '2026-10-01T00:00:00Z',
  },
  pole: {
    pole_id: 'POL-VSP-000001',
    transformer_id: 'DTS-VSP-0001',
    division_id: 'VISAKHAPATNAM-CENTRAL',
    pole_code: 'P-00001',
    pole_type: 'CONCRETE_PSCC',
    status: 'ACTIVE',
    mapping_status: 'MAPPED',
    source_updated_at: '2026-10-01T00:00:00Z',
  },
  transformer: {
    transformer_id: 'DTS-VSP-0001',
    feeder_id: 'FDR-VSP-001',
    division_id: 'VISAKHAPATNAM-CENTRAL',
    transformer_code: 'TR-0001',
    status: 'IN_SERVICE',
    capacity_kva: 100.0,
    source_updated_at: '2026-10-01T00:00:00Z',
  },
  feeder: {
    feeder_id: 'FDR-VSP-001',
    substation_id: 'SUB-VSP-001',
    division_id: 'VISAKHAPATNAM-CENTRAL',
    feeder_name: 'Siripuram 11kV Feeder 1',
    status: 'ENERGIZED',
    operating_voltage_kv: 11.0,
    max_capacity_amps: 400.0,
    source_updated_at: '2026-10-01T00:00:00Z',
  },
  substation: {
    substation_id: 'SUB-VSP-001',
    substation_name: 'Siripuram 33/11kV Substation',
    division_id: 'VISAKHAPATNAM-CENTRAL',
    area_id: 'AREA-VSP-SIRIPURAM',
    status: 'ACTIVE',
    voltage_kv: 33.0,
    capacity_mva: 15.0,
    source_updated_at: '2026-10-01T00:00:00Z',
  },
  path_summary: ['CONS-VSP-0000001', 'CONN-VSP-0000001', 'POL-VSP-000001', 'DTS-VSP-0001', 'FDR-VSP-001', 'SUB-VSP-001'],
  retrieved_at: '2026-11-08T00:00:00Z',
};

describe('TopologyExplorer Component', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders consumer upstream hierarchy path and entity cards', async () => {
    vi.spyOn(api, 'getConsumerHierarchy').mockResolvedValue(mockHierarchy);

    render(<TopologyExplorer initialCustomerId="CONS-VSP-0000001" />);

    await waitFor(() => {
      expect(screen.getAllByText('Siripuram 33/11kV Substation').length).toBeGreaterThanOrEqual(1);
    });

    expect(screen.getAllByText('Siripuram 11kV Feeder 1').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('TR-0001').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('P-00001').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('MTR-VSP-0000001').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('CONNECTED').length).toBeGreaterThanOrEqual(1);
  });

  it('renders gap status alert when topology is broken', async () => {
    const gapHierarchy: ConsumerUpstreamHierarchyResponse = {
      ...mockHierarchy,
      topology_status: 'GAP_PENDING_POLE',
      pole: null,
      gap_reason: 'Consumer service connection is missing physical pole allocation.',
    };
    vi.spyOn(api, 'getConsumerHierarchy').mockResolvedValue(gapHierarchy);

    render(<TopologyExplorer initialCustomerId="CONS-VSP-0000002" />);

    await waitFor(() => {
      expect(screen.getByText('GAP_PENDING_POLE')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Consumer service connection is missing physical pole allocation/i)
    ).toBeInTheDocument();
  });

  it('handles customer not found error gracefully', async () => {
    vi.spyOn(api, 'getConsumerHierarchy').mockRejectedValue(
      new Error("Consumer 'CONS-INVALID' not found")
    );

    render(<TopologyExplorer initialCustomerId="CONS-INVALID" />);

    await waitFor(() => {
      expect(screen.getByText(/Consumer 'CONS-INVALID' not found/i)).toBeInTheDocument();
    });
  });

  it('renders numbered stages and electricity supply question', async () => {
    vi.spyOn(api, 'getConsumerHierarchy').mockResolvedValue(mockHierarchy);

    render(<TopologyExplorer initialCustomerId="CONS-VSP-0000001" />);

    await waitFor(() => {
      expect(screen.getByText(/How does electricity reach this customer\?/i)).toBeInTheDocument();
      expect(screen.getByText(/Physical Power Supply Journey/i)).toBeInTheDocument();
    });

    expect(screen.getByText(/Downstream Electricity Flow/i)).toBeInTheDocument();

    // Check renamed tabs and orientation text
    expect(screen.getByRole('button', { name: /Trace Supply Source/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Explore Connected Customers/i })).toBeInTheDocument();
    expect(screen.getByText(/Trace Supply Source \(Upstream Flow\):/i)).toBeInTheDocument();
  });

  it('toggles between Simple View and Technical View cleanly', async () => {
    vi.spyOn(api, 'getConsumerHierarchy').mockResolvedValue(mockHierarchy);

    render(<TopologyExplorer initialCustomerId="CONS-VSP-0000001" />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Simple View/i })).toBeInTheDocument();
    });

    // In Simple View, check plain-language explanation with nominal reference clarification
    expect(
      await screen.findByText(/Receives bulk transmission power \(typical nominal 33 kV reference\)/i)
    ).toBeInTheDocument();

    // Switch to Technical View
    const techBtn = screen.getByRole('button', { name: /Technical View/i });
    fireEvent.click(techBtn);

    // In Technical View, check technical specs
    expect(screen.getByText(/Operating Voltage:/i)).toBeInTheDocument();
    expect(screen.getByText(/Max Capacity:/i)).toBeInTheDocument();
    expect(screen.getByText('400 A')).toBeInTheDocument();
  });

  it('switches to Explore Connected Customers mode and renders downstream tree with aggregate metrics', async () => {
    const mockDownstreamTree = {
      substation: {
        substation_id: 'SUB-VSP-001',
        substation_name: 'Siripuram 33/11kV Substation',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        area_id: 'AREA-VSP-SIRIPURAM',
        status: 'ACTIVE',
        voltage_kv: 33.0,
        capacity_mva: 15.0,
        source_updated_at: '2026-10-01T00:00:00Z',
      },
      feeders: [
        {
          feeder: {
            feeder_id: 'FDR-VSP-001',
            substation_id: 'SUB-VSP-001',
            division_id: 'VISAKHAPATNAM-CENTRAL',
            feeder_name: 'Siripuram 11kV Feeder 1',
            status: 'ENERGIZED',
            operating_voltage_kv: 11.0,
            max_capacity_amps: 400.0,
            source_updated_at: '2026-10-01T00:00:00Z',
          },
          transformers: [
            {
              transformer: {
                transformer_id: 'DTS-VSP-0001',
                feeder_id: 'FDR-VSP-001',
                division_id: 'VISAKHAPATNAM-CENTRAL',
                area_id: 'AREA-VSP-SIRIPURAM',
                transformer_code: 'TR-0001',
                status: 'IN_SERVICE',
                capacity_kva: 100.0,
                source_updated_at: '2026-10-01T00:00:00Z',
              },
              poles: [
                {
                  pole: {
                    pole_id: 'POL-VSP-000001',
                    division_id: 'VISAKHAPATNAM-CENTRAL',
                    pole_code: 'P-00001',
                    pole_type: 'CONCRETE_PSCC',
                    status: 'ACTIVE',
                    mapping_status: 'MAPPED',
                    source_updated_at: '2026-10-01T00:00:00Z',
                  },
                  connected_consumer_count: 5,
                },
              ],
              total_pole_count: 1,
              total_consumer_count: 5,
            },
          ],
          total_transformer_count: 1,
          total_pole_count: 1,
          total_consumer_count: 5,
        },
      ],
      total_feeders: 1,
      total_transformers: 1,
      total_poles: 1,
      total_consumers: 5,
      retrieved_at: '2026-11-23T20:00:00Z',
    };

    vi.spyOn(api, 'getSubstationDownstreamTree').mockResolvedValue(mockDownstreamTree);

    render(<TopologyExplorer initialCustomerId="CONS-VSP-0000001" />);

    // Click Explore Connected Customers button
    const downstreamBtn = screen.getByRole('button', { name: /Explore Connected Customers/i });
    fireEvent.click(downstreamBtn);

    await waitFor(() => {
      expect(screen.getByText(/33 kV Transmission Step-down/i)).toBeInTheDocument();
    });

    expect(screen.getByText('Connected Consumers')).toBeInTheDocument();
    expect(screen.getAllByText('5').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Explore Connected Customers (Downstream Flow):')).toBeInTheDocument();
  });

  it('skips auto-fetch cleanly when initialized unselected (empty initialCustomerId) and uses authorized substation (F-01)', async () => {
    const consSpy = vi.spyOn(api, 'getConsumerHierarchy').mockResolvedValue(mockHierarchy);
    const subSpy = vi.spyOn(api, 'getSubstationDownstreamTree').mockResolvedValue({
      substation: {
        substation_id: 'SUB-VSP-002',
        substation_name: 'Madhurawada 33/11kV Substation',
        division_id: 'VISAKHAPATNAM-NORTH',
        voltage_kv: 33,
        capacity_mva: 20,
        status: 'ACTIVE',
        source_updated_at: '2026-10-01T00:00:00Z',
      },
      feeders: [],
      total_feeders: 0,
      total_transformers: 0,
      total_poles: 0,
      total_consumers: 0,
      retrieved_at: '2026-11-23T20:00:00Z',
    });

    render(<TopologyExplorer initialCustomerId="" authorizedDefaultSubstation="SUB-VSP-002" />);
    expect(consSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /Explore Connected Customers/i }));
    await waitFor(() => expect(subSpy).toHaveBeenCalledWith('SUB-VSP-002'));
  });
});
