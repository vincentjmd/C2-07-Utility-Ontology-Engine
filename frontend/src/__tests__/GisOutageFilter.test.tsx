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
    getAssignedCoverage: vi.fn(),
  },
}));

const crSession: AuthSession = {
  profileKey: 'control_room_operator',
  token: 'mock-jwt',
  user_id: 'usr_cr_test',
  user_role: 'control_room',
  division_scope: 'ALL',
  expires_at: Math.floor(Date.now() / 1000) + 3600,
};

const siripuramAssets = {
  type: 'FeatureCollection',
  features: [
    {
      id: 'AREA-VSP-SIRIPURAM',
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [[[83.30, 17.71], [83.33, 17.71], [83.33, 17.73], [83.30, 17.73], [83.30, 17.71]]],
      },
      properties: {
        asset_type: 'area_boundary',
        area_id: 'AREA-VSP-SIRIPURAM',
        area_name: 'Siripuram',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        center_latitude: 17.72,
        center_longitude: 83.315,
        source_updated_at: '2026-01-01T00:00:00Z',
      },
    },
    {
      id: 'SUB-VSP-001',
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [83.315, 17.72] },
      properties: {
        asset_type: 'substation',
        asset_id: 'SUB-VSP-001',
        substation_name: 'Siripuram 33/11kV',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        area_id: 'AREA-VSP-SIRIPURAM',
        status: 'ACTIVE',
        voltage_kv: 33,
        capacity_mva: 20,
        source_updated_at: '2026-01-01T00:00:00Z',
      },
    },
    {
      id: 'DTS-VSP-0001',
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [83.316, 17.721] },
      properties: {
        asset_type: 'transformer',
        asset_id: 'DTS-VSP-0001',
        transformer_code: 'TR-0001',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        area_id: 'AREA-VSP-SIRIPURAM',
        feeder_id: 'FDR-VSP-001',
        status: 'IN_SERVICE',
        capacity_kva: 100,
        source_updated_at: '2026-01-01T00:00:00Z',
        active_outage_count: 1,
        restored_outage_count: 1,
        conflict_count: 1,
        outage_status: 'CONFLICT',
        latest_outage_id: 'OUT-VSP-0001',
      },
    },
    {
      id: 'DTS-VSP-0002',
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [83.317, 17.722] },
      properties: {
        asset_type: 'transformer',
        asset_id: 'DTS-VSP-0002',
        transformer_code: 'TR-0002',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        area_id: 'AREA-VSP-SIRIPURAM',
        feeder_id: 'FDR-VSP-001',
        status: 'IN_SERVICE',
        capacity_kva: 100,
        source_updated_at: '2026-01-01T00:00:00Z',
        active_outage_count: 1,
        restored_outage_count: 0,
        conflict_count: 0,
        outage_status: 'ACTIVE',
        latest_outage_id: 'OUT-VSP-0002',
      },
    },
    {
      id: 'DTS-VSP-0003',
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [83.318, 17.723] },
      properties: {
        asset_type: 'transformer',
        asset_id: 'DTS-VSP-0003',
        transformer_code: 'TR-0003',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        area_id: 'AREA-VSP-SIRIPURAM',
        feeder_id: 'FDR-VSP-001',
        status: 'IN_SERVICE',
        capacity_kva: 100,
        source_updated_at: '2026-01-01T00:00:00Z',
        active_outage_count: 0,
        restored_outage_count: 1,
        conflict_count: 0,
        outage_status: 'RESTORED',
        latest_outage_id: 'OUT-VSP-0003',
      },
    },
  ],
};

const waltairAssets = {
  type: 'FeatureCollection',
  features: [
    {
      id: 'AREA-VSP-WALTAIR',
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [[[83.31, 17.72], [83.34, 17.72], [83.34, 17.74], [83.31, 17.74], [83.31, 17.72]]],
      },
      properties: {
        asset_type: 'area_boundary',
        area_id: 'AREA-VSP-WALTAIR',
        area_name: 'Waltair Uplands',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        center_latitude: 17.73,
        center_longitude: 83.325,
        source_updated_at: '2026-01-01T00:00:00Z',
      },
    },
    {
      id: 'DTS-VSP-0050',
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [83.325, 17.73] },
      properties: {
        asset_type: 'transformer',
        asset_id: 'DTS-VSP-0050',
        transformer_code: 'TR-0050',
        division_id: 'VISAKHAPATNAM-CENTRAL',
        area_id: 'AREA-VSP-WALTAIR',
        feeder_id: 'FDR-VSP-004',
        status: 'IN_SERVICE',
        capacity_kva: 100,
        source_updated_at: '2026-01-01T00:00:00Z',
        active_outage_count: 0,
        restored_outage_count: 1,
        conflict_count: 0,
        outage_status: 'RESTORED',
      },
    },
  ],
};

describe('Manual GIS Outage Status Filter Regressions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.checkHealth as any).mockResolvedValue(true);
    (api.getAreaAssets as any).mockImplementation((area: string) =>
      Promise.resolve(area === 'Waltair Uplands' ? waltairAssets : siripuramAssets)
    );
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
        open_work_orders: 75,
        completed_work_orders: 225,
        total_work_orders: 300,
        active_complaints: 550,
        total_complaints: 550,
        conflicts_detected: 1,
      },
      reliability_indices: {
        saifi: 0.774,
        saidi: 116.17,
        caidi: 150.12,
        is_synthetic_demonstration: true,
        demonstration_disclosure: 'Synthetic demo',
      },
      consumer_categories: { domestic: 9600, commercial: 1800, industrial: 350, agricultural: 251 },
      provenance: {
        data_origin: 'SYNTHETIC_TEST_GRID',
        is_live_telemetry: false,
        division_scope: 'ALL',
        retrieved_at: new Date().toISOString(),
        database_connected: true,
      },
    });
    (api.listAuditLogs as any).mockResolvedValue({ items: [], total_count: 0 });
  });

  it('filters Active Outages Only, Restored Only, empty areas, and preserves filter on Refresh', async () => {
    render(<App initialSession={crSession} initialPath="/app/control-room" />);
    const consoleTab = await screen.findByRole('button', { name: /Operational Console/i });
    fireEvent.click(consoleTab);

    await waitFor(() => {
      expect(screen.getAllByTestId('map-marker')).toHaveLength(4);
    });

    const filterSelect = screen.getByLabelText('GIS outage status filter');

    // Switch to Active Outages Only -> 2 active transformers (DTS-VSP-0001, DTS-VSP-0002), 2 excluded (SUB + DTS-0003)
    fireEvent.change(filterSelect, { target: { value: 'ACTIVE' } });
    const badgeActive = await screen.findByTestId('gis-active-filter-badge');
    expect(badgeActive).toHaveTextContent(/ACTIVE Outages Only — 2 shown \(2 non-matching excluded\)/i);
    expect(badgeActive).toHaveTextContent(/multi-incident transformers appear in both/i);
    expect(screen.getAllByTestId('map-marker')).toHaveLength(2);

    // Click Refresh -> preserves ACTIVE filter and still displays 2 markers
    fireEvent.click(screen.getByTitle('Reload area assets'));
    await waitFor(() => {
      expect(screen.getAllByTestId('map-marker')).toHaveLength(2);
    });

    // Switch to Restored Only -> DTS-VSP-0001 & DTS-VSP-0003 (2 matching)
    fireEvent.change(filterSelect, { target: { value: 'RESTORED' } });
    expect(await screen.findByTestId('gis-active-filter-badge')).toHaveTextContent(
      /RESTORED Outages Only — 2 shown \(2 non-matching excluded\)/i
    );
    expect(screen.getAllByTestId('map-marker')).toHaveLength(2);

    // Switch area to Waltair Uplands + Active Outages Only -> clear 0-match empty message
    fireEvent.change(filterSelect, { target: { value: 'ACTIVE' } });
    const areaSelect = screen.getAllByRole('combobox')[0];
    fireEvent.change(areaSelect, { target: { value: 'Waltair Uplands' } });
    await waitFor(() => {
      expect(screen.getByTestId('gis-active-filter-badge')).toHaveTextContent(
        /0 shown — no active outages recorded in Waltair Uplands/i
      );
    });
    expect(screen.queryAllByTestId('map-marker')).toHaveLength(0);

    // Show All Assets restores all loaded points
    fireEvent.click(screen.getByRole('button', { name: /Show All Assets/i }));
    await waitFor(() => {
      expect(screen.getAllByTestId('map-marker')).toHaveLength(1);
    });
  });
});
