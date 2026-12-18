import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { NetworkMap } from '../components/NetworkMap';
import { GeoJSONFeatureCollection } from '../types/gis';

// Lightly mock react-leaflet for JSDOM testing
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
  Polygon: ({ children, positions }: any) => (
    <div data-testid="map-polygon" data-positions={JSON.stringify(positions)}>
      {children}
    </div>
  ),
  Polyline: ({ children, positions }: any) => (
    <div data-testid="map-polyline" data-positions={JSON.stringify(positions)}>
      {children}
    </div>
  ),
  Popup: ({ children }: any) => <div data-testid="map-popup">{children}</div>,
  Tooltip: ({ children }: any) => <div data-testid="map-tooltip">{children}</div>,
  useMap: () => ({ setView: vi.fn() }),
}));

describe('NetworkMap Component', () => {
  const mockAssetCollection: GeoJSONFeatureCollection = {
    type: 'FeatureCollection',
    features: [
      {
        id: 'area-siripuram-01',
        type: 'Feature',
        geometry: {
          type: 'Polygon',
          coordinates: [
            [
              [83.310, 17.720],
              [83.330, 17.720],
              [83.330, 17.735],
              [83.310, 17.735],
              [83.310, 17.720],
            ],
          ],
        },
        properties: {
          asset_type: 'area_boundary',
          area_id: 'AREA-VSP-001',
          area_name: 'Siripuram',
          division_id: 'VISAKHAPATNAM-CENTRAL',
        },
      },
      {
        id: 'SUB-VSP-001',
        type: 'Feature',
        geometry: {
          type: 'Point',
          coordinates: [83.3182, 17.7231],
        },
        properties: {
          asset_type: 'substation',
          asset_id: 'SUB-VSP-001',
          substation_name: 'Siripuram 33/11kV Substation',
          substation_code: 'SS-SRP-01',
          voltage_kv: 33.0,
          capacity_mva: 16.0,
          division_id: 'VISAKHAPATNAM-CENTRAL',
          status: 'OPERATIONAL',
        },
      },
      {
        id: 'DTS-VSP-0001',
        type: 'Feature',
        geometry: {
          type: 'Point',
          coordinates: [83.3195, 17.7245],
        },
        properties: {
          asset_type: 'transformer',
          asset_id: 'DTS-VSP-0001',
          transformer_code: 'DTS-SRP-01-01',
          feeder_id: 'FDR-VSP-001-01',
          capacity_kva: 250.0,
          division_id: 'VISAKHAPATNAM-CENTRAL',
          status: 'IN_SERVICE',
        },
      },
    ],
  };

  const mockPoleCollection: GeoJSONFeatureCollection = {
    type: 'FeatureCollection',
    features: [
      {
        id: 'POL-VSP-000001',
        type: 'Feature',
        geometry: {
          type: 'Point',
          coordinates: [83.3197, 17.7248],
        },
        properties: {
          asset_type: 'pole',
          asset_id: 'POL-VSP-000001',
          pole_code: 'POL-SRP-01-001',
          transformer_id: 'DTS-VSP-0001',
          pole_type: 'PSC_11M',
          status: 'GOOD',
          mapping_status: 'MAPPED',
          division_id: 'VISAKHAPATNAM-CENTRAL',
        },
      },
    ],
  };

  it('renders synthetic demonstration disclaimer banner', () => {
    render(<NetworkMap assetCollection={null} poleCollection={null} />);

    expect(
      screen.getByText(/All geographical coordinates, boundaries, and electrical assets displayed are synthetic models/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/strictly for educational demonstration/i)
    ).toBeInTheDocument();
  });

  it('renders area boundary polygon with division details', () => {
    render(<NetworkMap assetCollection={mockAssetCollection} poleCollection={null} />);

    const polygons = screen.getAllByTestId('map-polygon');
    expect(polygons.length).toBe(1);
    expect(screen.getByText(/Area: Siripuram/i)).toBeInTheDocument();
    expect(screen.getByText(/Division: VISAKHAPATNAM-CENTRAL/i)).toBeInTheDocument();
  });

  it('renders substation and transformer markers with zero PII notices', () => {
    render(<NetworkMap assetCollection={mockAssetCollection} poleCollection={null} />);

    const markers = screen.getAllByTestId('map-marker');
    expect(markers.length).toBe(2);

    expect(screen.getAllByText(/Siripuram 33\/11kV Substation/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Transformer DTS-SRP-01-01/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Zero PII Verified/i).length).toBeGreaterThan(0);
  });

  it('triggers onSelectTransformer callback when drilldown button is clicked', () => {
    const handleSelectTransformer = vi.fn();
    render(
      <NetworkMap
        assetCollection={mockAssetCollection}
        poleCollection={null}
        onSelectTransformer={handleSelectTransformer}
      />
    );

    const drilldownButton = screen.getByRole('button', { name: /Drill Down to Poles/i });
    expect(drilldownButton).toBeInTheDocument();

    fireEvent.click(drilldownButton);
    expect(handleSelectTransformer).toHaveBeenCalledWith('DTS-VSP-0001');
  });

  it('renders on-demand pole markers when poleCollection is provided', () => {
    render(
      <NetworkMap
        assetCollection={mockAssetCollection}
        poleCollection={mockPoleCollection}
      />
    );

    const markers = screen.getAllByTestId('map-marker');
    // 2 (substation + transformer) + 1 (pole) = 3 markers
    expect(markers.length).toBe(3);

    expect(screen.getByText(/Pole POL-SRP-01-001/i)).toBeInTheDocument();
    expect(screen.getByText(/PSC_11M/i)).toBeInTheDocument();
  });

  it('displays selected asset info card when a marker is clicked', () => {
    render(<NetworkMap assetCollection={mockAssetCollection} poleCollection={null} />);

    const markers = screen.getAllByTestId('map-marker');
    fireEvent.click(markers[1]); // Click transformer marker

    expect(screen.getByText(/Selected TRANSFORMER/i)).toBeInTheDocument();
    expect(screen.getByText(/ID: DTS-VSP-0001/i)).toBeInTheDocument();

    // Close selected asset card
    const closeBtn = screen.getByRole('button', { name: '×' });
    fireEvent.click(closeBtn);
    expect(screen.queryByText(/Selected TRANSFORMER/i)).not.toBeInTheDocument();
  });
});
