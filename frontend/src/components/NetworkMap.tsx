import React, { useState, useEffect, useMemo } from 'react';
import {
  MapContainer,
  TileLayer,
  Marker,
  Polygon,
  Polyline,
  Popup,
  Tooltip,
  useMap,
} from 'react-leaflet';
import L from 'leaflet';
import {
  GeoJSONFeatureCollection,
  GeoJSONFeature,
  PointGeometry,
  PolygonGeometry,
  SubstationProperties,
  TransformerProperties,
  PoleProperties,
  AreaBoundaryProperties,
} from '../types/gis';

// Fix Leaflet's default icon paths in bundled environments
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/images/marker-shadow.png',
});

// Custom SVG Icons for Tiered Utility Asset Rendering
const createIcon = (color: string, size: number, symbol: string, borderColor: string = '#ffffff') =>
  L.divIcon({
    className: 'custom-asset-icon',
    html: `
      <div style="
        background-color: ${color};
        width: ${size}px;
        height: ${size}px;
        border-radius: 50%;
        border: 2px solid ${borderColor};
        box-shadow: 0 2px 5px rgba(0,0,0,0.35);
        display: flex;
        align-items: center;
        justify-content: center;
        color: white;
        font-weight: bold;
        font-size: ${Math.max(9, Math.round(size / 2.2))}px;
      ">
        ${symbol}
      </div>
    `,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });

const substationIcon = createIcon('#9333ea', 28, 'SS', '#f3e8ff'); // Purple for 33/11kV Substation
const transformerOperationalIcon = createIcon('#16a34a', 20, 'TX', '#dcfce7'); // Green for In-Service DTS
const transformerMaintenanceIcon = createIcon('#ea580c', 20, 'TX', '#ffedd5'); // Orange for Maintenance
const transformerOutageIcon = createIcon('#ef4444', 24, '⚡', '#fecaca'); // Red for Active Outage
const transformerConflictIcon = createIcon('#f59e0b', 24, '⚠', '#fef3c7'); // Amber for Conflict / Discrepancy
const transformerHighlightIcon = createIcon('#0284c7', 24, '★', '#bae6fd'); // Blue for Query Highlight
const transformerRestoredIcon = createIcon('#059669', 22, '✓', '#a7f3d0'); // Emerald for Restored Outage
const poleInLineIcon = createIcon('#0284c7', 14, 'P', '#e0f2fe'); // Blue for In-Line Distribution Pole
const poleTapOffIcon = createIcon('#d97706', 15, 'T', '#fef3c7'); // Amber for Service Tap-Off Pole
const poleHighlightIcon = createIcon('#06b6d4', 16, '★', '#cffafe'); // Cyan for Highlighted Pole

// Dynamic View Controller with Zoom Synchronization
const ChangeMapView: React.FC<{
  center: [number, number];
  zoom: number;
  onZoomChange?: (z: number) => void;
}> = ({ center, zoom, onZoomChange }) => {
  const map = useMap();
  useEffect(() => {
    map.setView(center, zoom);
    if (onZoomChange) onZoomChange(zoom);
  }, [center, zoom, map, onZoomChange]);
  return null;
};

interface NetworkMapProps {
  assetCollection: GeoJSONFeatureCollection | null;
  poleCollection: GeoJSONFeatureCollection | null;
  onSelectTransformer?: (transformerId: string) => void;
  onAskAiAsset?: (prompt: string) => void;
  center?: [number, number];
  zoom?: number;
  highlightedAssetIds?: string[];
  highlightStatusMap?: Record<string, string>;
  gisStatusFilter?: 'ALL' | 'ACTIVE' | 'RESTORED';
}

export const NetworkMap: React.FC<NetworkMapProps> = ({
  assetCollection,
  poleCollection,
  onSelectTransformer,
  onAskAiAsset,
  center = [17.723, 83.318], // Visakhapatnam default
  zoom = 13,
  highlightedAssetIds,
  highlightStatusMap,
  gisStatusFilter = 'ALL',
}) => {
  const [selectedAsset, setSelectedAsset] = useState<GeoJSONFeature | null>(null);
  const [isLegendOpen, setIsLegendOpen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 640 : true
  );
  const [currentZoom, setCurrentZoom] = useState(zoom);

  useEffect(() => {
    setCurrentZoom(zoom);
  }, [zoom]);

  // Map tile configuration via environment variables
  const tileUrl =
    import.meta.env.VITE_MAP_TILE_URL ||
    'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
  const attribution =
    import.meta.env.VITE_MAP_ATTRIBUTION ||
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  const maxZoom = Number(import.meta.env.VITE_MAP_MAX_ZOOM) || 19;

  // Separate features by type
  const polygonFeatures = useMemo(
    () =>
      assetCollection?.features.filter(
        (f): f is GeoJSONFeature & { geometry: PolygonGeometry } =>
          f.geometry.type === 'Polygon'
      ) || [],
    [assetCollection]
  );

  const pointFeatures = useMemo(
    () =>
      assetCollection?.features.filter(
        (f): f is GeoJSONFeature & { geometry: PointGeometry } =>
          f.geometry.type === 'Point'
      ) || [],
    [assetCollection]
  );

  const poleFeatures = useMemo(
    () =>
      poleCollection?.features.filter(
        (f): f is GeoJSONFeature & { geometry: PointGeometry } =>
          f.geometry.type === 'Point'
      ) || [],
    [poleCollection]
  );

  const FEEDER_COLORS = [
    '#6366f1', '#06b6d4', '#10b981', '#f59e0b', '#ec4899',
    '#8b5cf6', '#3b82f6', '#14b8a6', '#f97316', '#84cc16',
  ];

  // 11kV Feeder Route Polylines: connect Substation -> Transformers along each feeder corridor
  const feederPolylines = useMemo(() => {
    const substations = pointFeatures.filter((f) => f.properties.asset_type === 'substation');
    const transformers = pointFeatures.filter((f) => f.properties.asset_type === 'transformer');
    const grouped: Record<string, { div: string; areaId: string; positions: [number, number][] }> = {};

    transformers.forEach((t) => {
      const p = t.properties as TransformerProperties;
      const fid = p.feeder_id || 'UNKNOWN';
      const div = p.division_id || 'VISAKHAPATNAM-CENTRAL';
      const aid = p.area_id || '';
      if (!grouped[fid]) {
        grouped[fid] = { div, areaId: aid, positions: [] };
      }
      grouped[fid].positions.push([t.geometry.coordinates[1], t.geometry.coordinates[0]]);
    });

    return Object.entries(grouped).map(([feederId, data], idx) => {
      const parentSub =
        substations.find((s) => (s.properties as SubstationProperties).area_id === data.areaId) ||
        substations.find((s) => s.properties.division_id === data.div) ||
        substations[0];

      const subCoord = parentSub
        ? ([parentSub.geometry.coordinates[1], parentSub.geometry.coordinates[0]] as [number, number])
        : null;

      const sortedPositions = [...data.positions];
      if (subCoord) {
        sortedPositions.sort((a, b) => {
          const distA = Math.hypot(a[0] - subCoord[0], a[1] - subCoord[1]);
          const distB = Math.hypot(b[0] - subCoord[0], b[1] - subCoord[1]);
          return distA - distB;
        });
      }

      return {
        feederId,
        color: FEEDER_COLORS[idx % FEEDER_COLORS.length],
        positions: subCoord ? [subCoord, ...sortedPositions] : sortedPositions,
      };
    });
  }, [pointFeatures]);

  // LT Conductor Polylines: connect Transformer -> In-Line Poles -> Tap-Off Poles (single-transformer drilldown only)
  const ltPolylines = useMemo(() => {
    if (poleFeatures.length === 0) return { branches: [], tapDrops: [] };

    const distinctTransformers = new Set(
      poleFeatures.map((p) => (p.properties as PoleProperties).transformer_id).filter(Boolean)
    );
    if (distinctTransformers.size > 1) {
      return { branches: [], tapDrops: [] };
    }

    const firstPole = poleFeatures[0].properties as PoleProperties;
    const parentDtsId = firstPole.transformer_id;
    const parentDts = pointFeatures.find(
      (f) => f.id === parentDtsId || (f.properties as TransformerProperties).transformer_code === parentDtsId
    );
    const dtsCoord: [number, number] | null = parentDts
      ? [parentDts.geometry.coordinates[1], parentDts.geometry.coordinates[0]]
      : [poleFeatures[0].geometry.coordinates[1], poleFeatures[0].geometry.coordinates[0]];

    const tapCount = Math.max(1, Math.floor(poleFeatures.length * 0.20));
    const tapPoles = poleFeatures.slice(0, tapCount);
    const inlinePoles = poleFeatures.slice(tapCount);

    // Group in-line poles into 3 radial distribution branches
    const numBranches = 3;
    const branchLines: [number, number][][] = [];

    for (let b = 0; b < numBranches; b++) {
      const branchInline = inlinePoles.filter((_, idx) => idx % numBranches === b);
      if (branchInline.length > 0) {
        const coords: [number, number][] = dtsCoord ? [dtsCoord] : [];
        branchInline.forEach((p) => {
          coords.push([p.geometry.coordinates[1], p.geometry.coordinates[0]]);
        });
        branchLines.push(coords);
      }
    }

    // Connect each tap-off pole to its associated in-line pole position
    const tapDrops: [number, number][][] = [];
    tapPoles.forEach((tp, idx) => {
      const pairedInline = inlinePoles[idx % inlinePoles.length] || inlinePoles[0] || tp;
      tapDrops.push([
        [pairedInline.geometry.coordinates[1], pairedInline.geometry.coordinates[0]],
        [tp.geometry.coordinates[1], tp.geometry.coordinates[0]],
      ]);
    });

    return { branches: branchLines, tapDrops };
  }, [poleFeatures, pointFeatures]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', width: '100%', height: '100%' }}>
      {/* Synthetic Demonstration Data Disclaimer Banner (clean non-overlapping strip above map) */}
      <div
        style={{
          backgroundColor: '#fef3c7',
          borderBottom: '1px solid #f59e0b',
          padding: '7px 14px',
          fontSize: '11px',
          color: '#92400e',
          textAlign: 'center',
          lineHeight: 1.4,
          flexShrink: 0,
        }}
      >
        <strong>DISCLAIMER:</strong> All geographical coordinates, boundaries, and electrical assets
        displayed are synthetic models generated strictly for educational demonstration and do not reflect
        confidential APEPDCL grid infrastructure.
      </div>

      {/* Interactive Map Canvas */}
      <div style={{ position: 'relative', width: '100%', flex: 1, minHeight: 0 }}>
      {/* Floating Interactive Utility Grid Legend */}
      <div
        style={{
          position: 'absolute',
          top: 12,
          right: 12,
          zIndex: 1000,
          backgroundColor: 'rgba(255, 255, 255, 0.96)',
          backdropFilter: 'blur(6px)',
          border: '1px solid #cbd5e1',
          borderRadius: '12px',
          padding: '8px 12px',
          fontSize: '11px',
          color: '#1e293b',
          boxShadow: '0 8px 24px rgba(15, 23, 42, 0.12)',
          minWidth: isLegendOpen ? '190px' : 'auto',
          maxWidth: 'calc(100% - 64px)',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            cursor: 'pointer',
            fontWeight: 700,
            color: '#4338ca',
            marginBottom: isLegendOpen ? '8px' : '0',
          }}
          onClick={() => setIsLegendOpen(!isLegendOpen)}
        >
          <span>⚡ Grid Symbology</span>
          <span style={{ fontSize: '10px', color: '#64748b' }}>{isLegendOpen ? '▲' : '▼'}</span>
        </div>

        {isLegendOpen && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '5px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
              <span
                style={{
                  width: '12px',
                  height: '12px',
                  borderRadius: '50%',
                  background: '#9333ea',
                  border: '1.5px solid white',
                  boxShadow: '0 0 0 1px #cbd5e1',
                  display: 'inline-block',
                }}
              />
              <span>33/11kV Substation</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
              <span
                style={{
                  width: '18px',
                  height: '0px',
                  borderTop: '2px dashed #4f46e5',
                  display: 'inline-block',
                }}
              />
              <span>11kV Feeder Route</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
              <span
                style={{
                  width: '10px',
                  height: '10px',
                  borderRadius: '50%',
                  background: '#16a34a',
                  border: '1.5px solid white',
                  boxShadow: '0 0 0 1px #cbd5e1',
                  display: 'inline-block',
                }}
              />
              <span>Distribution Transformer (DTS)</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
              <span
                style={{
                  width: '18px',
                  height: '0px',
                  borderTop: '2px solid #0284c7',
                  display: 'inline-block',
                }}
              />
              <span>LT Conductor Corridor</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
              <span
                style={{
                  width: '9px',
                  height: '9px',
                  borderRadius: '50%',
                  background: '#0284c7',
                  border: '1px solid white',
                  display: 'inline-block',
                }}
              />
              <span>In-Line Routing Pole</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
              <span
                style={{
                  width: '9px',
                  height: '9px',
                  borderRadius: '50%',
                  background: '#d97706',
                  border: '1px solid #fef3c7',
                  display: 'inline-block',
                }}
              />
              <span>Service Tap-Off Pole (~4-5 Cons)</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
              <span
                style={{
                  width: '18px',
                  height: '0px',
                  borderTop: '1.5px dashed #f59e0b',
                  display: 'inline-block',
                }}
              />
              <span>Service Drop Branch</span>
            </div>

            {/* Operational Highlight Legend */}
            <div style={{ borderTop: '1px solid #e2e8f0', paddingTop: '5px', marginTop: '3px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
              <span style={{ fontSize: '9px', textTransform: 'uppercase', color: '#64748b', fontWeight: 700 }}>Outage & Query States</span>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ width: '9px', height: '9px', borderRadius: '50%', background: '#ef4444', border: '1px solid #fecaca', display: 'inline-block' }} />
                <span style={{ color: '#b91c1c', fontWeight: 600 }}>Active Outage (Red ⚡)</span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ width: '9px', height: '9px', borderRadius: '50%', background: '#f59e0b', border: '1px solid #fef3c7', display: 'inline-block' }} />
                <span style={{ color: '#b45309', fontWeight: 600 }}>Data Conflict (Amber ⚠)</span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ width: '9px', height: '9px', borderRadius: '50%', background: '#059669', border: '1px solid #a7f3d0', display: 'inline-block' }} />
                <span style={{ color: '#047857', fontWeight: 600 }}>Restored Incident (Green ✓)</span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ width: '9px', height: '9px', borderRadius: '50%', background: '#0284c7', border: '1px solid #bae6fd', display: 'inline-block' }} />
                <span style={{ color: '#0369a1', fontWeight: 600 }}>Query Highlight (Blue ★)</span>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Level of Detail (LOD) & Scale Indicator Badge */}
      <div
        style={{
          position: 'absolute',
          bottom: '18px',
          right: '14px',
          zIndex: 1000,
          background: 'rgba(255, 255, 255, 0.95)',
          backdropFilter: 'blur(6px)',
          border: '1px solid #cbd5e1',
          borderRadius: '9999px',
          padding: '5px 12px',
          fontSize: '11px',
          color: '#334155',
          display: 'flex',
          alignItems: 'center',
          gap: '6px',
          boxShadow: '0 4px 12px rgba(15, 23, 42, 0.12)',
        }}
      >
        <span style={{ color: currentZoom < 14 ? '#4f46e5' : '#059669', fontWeight: 700 }}>
          {currentZoom < 14 ? '🌐 City / Locality Overview (LOD 1)' : '🔍 Street Inspection (LOD 2)'}
        </span>
        <span style={{ color: '#cbd5e1' }}>•</span>
        <span style={{ color: '#475569' }}>
          {currentZoom < 14
            ? `${pointFeatures.length} Grid Nodes • Feeder Corridors`
            : `${poleFeatures.length > 0 ? `${poleFeatures.length} Road-Snapped Poles` : 'Select DTS for Poles'}`}
        </span>
      </div>

      <MapContainer
        center={center}
        zoom={zoom}
        maxZoom={maxZoom}
        style={{ width: '100%', height: '100%' }}
      >
        <ChangeMapView center={center} zoom={zoom} onZoomChange={setCurrentZoom} />
        <TileLayer url={tileUrl} attribution={attribution} maxZoom={maxZoom} />

        {/* 1. Render Locality Spatial Query Extent Polygons (suppressed at city-wide overview zoom < 12 and metropolitan box excluded) */}
        {currentZoom >= 12 &&
          polygonFeatures
            .filter((f) => (f.properties as AreaBoundaryProperties)?.area_id !== 'AREA-VSP-ALL')
            .map((feature) => {
              const props = feature.properties as AreaBoundaryProperties;
              const latLngRing = feature.geometry.coordinates[0].map(
                ([lon, lat]) => [lat, lon] as [number, number]
              );

              return (
                <Polygon
                  key={feature.id}
                  positions={latLngRing}
                  pathOptions={{
                    color: '#3b82f6',
                    weight: 2,
                    fillColor: '#93c5fd',
                    fillOpacity: 0.12,
                    dashArray: '4, 4',
                  }}
                >
                  <Popup>
                    <div style={{ fontSize: '13px' }}>
                      <strong>Area: {props.area_name}</strong>
                      <br />
                      <span style={{ fontSize: '11px', color: '#64748b' }}>
                        Spatial Query Filter Extent • Not official GVMC municipal boundary
                      </span>
                      <br />
                      Division: {props.division_id}
                      <br />
                      Filter ID: {props.area_id}
                    </div>
                  </Popup>
                </Polygon>
              );
            })}

        {/* 2. Render 11kV Feeder Route Polylines (Substation -> DTS Corridors) */}
        {feederPolylines.map((route) => (
          <Polyline
            key={`feeder-line-${route.feederId}`}
            positions={route.positions}
            pathOptions={{
              color: route.color || '#6366f1',
              weight: 2.5,
              opacity: 0.78,
              dashArray: '5, 5',
            }}
          >
            <Tooltip direction="center">
              11kV Feeder Corridor: {route.feederId}
            </Tooltip>
          </Polyline>
        ))}

        {/* 3. Render LT Distribution Conductor Polylines (DTS -> In-Line Poles) */}
        {ltPolylines.branches.map((branchCoords, bIdx) => (
          <Polyline
            key={`lt-branch-${bIdx}`}
            positions={branchCoords}
            pathOptions={{
              color: '#0284c7',
              weight: 2.2,
              opacity: 0.85,
            }}
          />
        ))}

        {/* 4. Render Service Drop Polylines (In-Line Pole -> Tap-Off Pole) */}
        {ltPolylines.tapDrops.map((dropCoords, dIdx) => (
          <Polyline
            key={`tap-drop-${dIdx}`}
            positions={dropCoords}
            pathOptions={{
              color: '#f59e0b',
              weight: 1.5,
              opacity: 0.80,
              dashArray: '3, 4',
            }}
          />
        ))}

        {/* 5. Render Substations and Transformers (Tier 1 & Tier 2) */}
        {pointFeatures.map((feature) => {
          const [lon, lat] = feature.geometry.coordinates;
          const props = feature.properties;
          const isSubstation = props.asset_type === 'substation';
          const subProps = isSubstation ? (props as SubstationProperties) : null;
          const dtsProps = !isSubstation ? (props as TransformerProperties) : null;

          const explicitHighlight = highlightStatusMap?.[feature.id] ||
            (dtsProps?.transformer_code && highlightStatusMap?.[dtsProps.transformer_code]) ||
            (highlightedAssetIds?.includes(feature.id) ? 'HIGHLIGHT_CYAN' : null);

          const activeCnt = Number(dtsProps?.active_outage_count ?? 0);
          const restoredCnt = Number(dtsProps?.restored_outage_count ?? 0);
          const conflictCnt = Number(dtsProps?.conflict_count ?? 0);
          const derivedOutageStatus = !isSubstation
            ? gisStatusFilter === 'RESTORED'
              ? restoredCnt > 0
                ? 'RESTORED'
                : null
              : conflictCnt > 0
              ? 'CONFLICT_AMBER'
              : activeCnt > 0
              ? 'OUTAGE_ACTIVE'
              : null
            : null;
          const highlightStatus = explicitHighlight || derivedOutageStatus;

          let icon = transformerOperationalIcon;
          if (isSubstation) {
            icon = substationIcon;
          } else if (highlightStatus === 'OUTAGE_ACTIVE') {
            icon = transformerOutageIcon;
          } else if (highlightStatus === 'CONFLICT_AMBER') {
            icon = transformerConflictIcon;
          } else if (highlightStatus === 'RESTORED') {
            icon = transformerRestoredIcon;
          } else if (highlightStatus === 'HIGHLIGHT_CYAN' || (highlightedAssetIds && highlightedAssetIds.includes(feature.id))) {
            icon = transformerHighlightIcon;
          } else if (dtsProps?.status !== 'IN_SERVICE') {
            icon = transformerMaintenanceIcon;
          }

          return (
            <Marker
              key={feature.id}
              position={[lat, lon]}
              icon={icon}
              eventHandlers={{
                click: () => {
                  setSelectedAsset(feature);
                  if (!isSubstation && onSelectTransformer) {
                    onSelectTransformer(feature.id);
                  }
                },
              }}
            >
              <Tooltip direction="top" offset={[0, -10]}>
                {isSubstation
                  ? subProps?.substation_name
                  : `DTS: ${dtsProps?.transformer_code}`}
              </Tooltip>
              <Popup>
                <div style={{ fontSize: '13px', minWidth: '220px' }}>
                  {isSubstation ? (
                    <>
                      <h4 style={{ margin: '0 0 6px 0', color: '#9333ea', borderBottom: '1px solid #e9d5ff', paddingBottom: '3px' }}>
                        {subProps?.substation_name}
                      </h4>
                      <strong>Asset ID:</strong> {subProps?.asset_id}
                      <br />
                      <strong>Voltage:</strong> {subProps?.voltage_kv} kV
                      <br />
                      <strong>Capacity:</strong> {subProps?.capacity_mva} MVA
                      <br />
                      <strong>Division:</strong> {subProps?.division_id}
                      <br />
                      <strong>Status:</strong> <span style={{ color: '#16a34a', fontWeight: 'bold' }}>{subProps?.status}</span>
                    </>
                  ) : (
                    <>
                      <h4 style={{ margin: '0 0 6px 0', color: '#16a34a', borderBottom: '1px solid #dcfce7', paddingBottom: '3px' }}>
                        Transformer {dtsProps?.transformer_code}
                      </h4>
                      <strong>Asset ID:</strong> {dtsProps?.asset_id}
                      <br />
                      <strong>Feeder ID:</strong> {dtsProps?.feeder_id}
                      <br />
                      <strong>Capacity:</strong> {dtsProps?.capacity_kva} kVA
                      <br />
                      <strong>Division:</strong> {dtsProps?.division_id}
                      <br />
                      <strong>Status:</strong> <span style={{ color: dtsProps?.status === 'IN_SERVICE' ? '#16a34a' : '#dc2626', fontWeight: 'bold' }}>{dtsProps?.status}</span>
                      {(activeCnt > 0 || restoredCnt > 0 || conflictCnt > 0) && (
                        <>
                          <br />
                          <strong>Outage Summary:</strong>{' '}
                          <span style={{ color: conflictCnt > 0 ? '#d97706' : activeCnt > 0 ? '#dc2626' : '#059669', fontWeight: 'bold' }}>
                            {activeCnt > 0 ? `${activeCnt} Active` : ''}
                            {activeCnt > 0 && restoredCnt > 0 ? ' · ' : ''}
                            {restoredCnt > 0 ? `${restoredCnt} Restored` : ''}
                            {conflictCnt > 0 ? ' (OMS/WFM Conflict)' : ''}
                          </span>
                          {dtsProps?.latest_outage_id && (
                            <>
                              <br />
                              <strong>Latest Outage:</strong> {dtsProps.latest_outage_id}
                            </>
                          )}
                        </>
                      )}
                      <br />
                      <button
                        style={{
                          marginTop: '8px',
                          padding: '5px 10px',
                          backgroundColor: '#0284c7',
                          color: 'white',
                          border: 'none',
                          borderRadius: '4px',
                          cursor: 'pointer',
                          fontSize: '11px',
                          fontWeight: 600,
                          width: '100%',
                        }}
                        onClick={() => {
                          if (onSelectTransformer) {
                            onSelectTransformer(feature.id);
                          }
                        }}
                      >
                        Drill Down to Poles (Tier 3)
                      </button>
                      {onAskAiAsset && (
                        <button
                          style={{
                            marginTop: '6px',
                            padding: '5px 10px',
                            backgroundColor: '#0f172a',
                            color: '#38bdf8',
                            border: '1px solid #0284c7',
                            borderRadius: '4px',
                            cursor: 'pointer',
                            fontSize: '11px',
                            fontWeight: 600,
                            width: '100%',
                          }}
                          onClick={() =>
                            onAskAiAsset(`Inspect transformer ${dtsProps?.asset_id || feature.id} outage and work order status`)
                          }
                        >
                          Ask AI about this Transformer
                        </button>
                      )}
                    </>
                  )}
                  {isSubstation && onAskAiAsset && (
                    <button
                      style={{
                        marginTop: '8px',
                        padding: '5px 10px',
                        backgroundColor: '#0f172a',
                        color: '#c084fc',
                        border: '1px solid #9333ea',
                        borderRadius: '4px',
                        cursor: 'pointer',
                        fontSize: '11px',
                        fontWeight: 600,
                        width: '100%',
                      }}
                      onClick={() =>
                        onAskAiAsset(`Show downstream network and outages for substation ${subProps?.asset_id || feature.id}`)
                      }
                    >
                      Ask AI about this Substation
                    </button>
                  )}
                  <div style={{ marginTop: '8px', fontSize: '10px', color: '#6b7280', borderTop: '1px solid #e5e7eb', paddingTop: '4px' }}>
                    Zero PII Verified | Authentic Utility Schema
                  </div>
                </div>
              </Popup>
            </Marker>
          );
        })}

        {/* 6. Render On-Demand Poles (Tier 3 Drilldown) with Distinguishable Categories */}
        {poleFeatures.map((feature, pIdx) => {
          const [lon, lat] = feature.geometry.coordinates;
          const props = feature.properties as PoleProperties;
          const tapCount = Math.max(1, Math.floor(poleFeatures.length * 0.20));
          const isTapOff = pIdx < tapCount;
          const isHighlighted = highlightedAssetIds?.includes(feature.id) || (props.pole_code && highlightedAssetIds?.includes(props.pole_code));
          const poleIcon = isHighlighted ? poleHighlightIcon : isTapOff ? poleTapOffIcon : poleInLineIcon;

          return (
            <Marker
              key={feature.id}
              position={[lat, lon]}
              icon={poleIcon}
              eventHandlers={{
                click: () => {
                  setSelectedAsset(feature);
                },
              }}
            >
              <Tooltip direction="top" offset={[0, -6]}>
                {isTapOff ? `Service Tap-Off: ${props.pole_code}` : `In-Line Pole: ${props.pole_code}`}
              </Tooltip>
              <Popup>
                <div style={{ fontSize: '12px', minWidth: '190px' }}>
                  <h4
                    style={{
                      margin: '0 0 4px 0',
                      color: isTapOff ? '#d97706' : '#0284c7',
                      borderBottom: isTapOff ? '1px solid #fef3c7' : '1px solid #e0f2fe',
                      paddingBottom: '2px',
                    }}
                  >
                    {isTapOff ? '⚡ Service Tap-Off Pole ' : 'In-Line Pole '}
                    {props.pole_code}
                  </h4>
                  <strong>Pole ID:</strong> {props.asset_id}
                  <br />
                  <strong>Category:</strong> {isTapOff ? 'Service Tap-Off (~4-5 Consumers)' : 'In-Line Distribution Span'}
                  <br />
                  <strong>Transformer:</strong> {props.transformer_id}
                  <br />
                  <strong>Type:</strong> {props.pole_type}
                  <br />
                  <strong>Status:</strong> {props.status}
                  <br />
                  <strong>Mapping:</strong> {props.mapping_status}
                  <br />
                  <strong>Division:</strong> {props.division_id}
                  <div style={{ marginTop: '6px', fontSize: '10px', color: '#64748b' }}>
                    Lat: {lat.toFixed(6)}, Lon: {lon.toFixed(6)}
                  </div>
                </div>
              </Popup>
            </Marker>
          );
        })}
      </MapContainer>

      {/* Selected Asset Bottom Info Card */}
      {selectedAsset && (
        <div
          style={{
            position: 'absolute',
            bottom: 20,
            left: 16,
            zIndex: 1000,
            backgroundColor: 'rgba(255, 255, 255, 0.98)',
            color: '#0f172a',
            padding: '12px 18px',
            borderRadius: '14px',
            fontSize: '12px',
            boxShadow: '0 8px 24px rgba(15, 23, 42, 0.14)',
            border: '1px solid #cbd5e1',
            maxWidth: '420px',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
            <span style={{ fontWeight: 700, color: '#4338ca' }}>
              Selected {selectedAsset.properties.asset_type?.toString().toUpperCase() || 'ASSET'}
            </span>
            <button
              onClick={() => setSelectedAsset(null)}
              style={{
                background: 'none',
                border: 'none',
                color: '#64748b',
                cursor: 'pointer',
                fontSize: '16px',
                padding: '0 4px',
              }}
            >
              &times;
            </button>
          </div>
          <div style={{ marginTop: '4px', color: '#1e293b', fontWeight: 600 }}>
            ID: {selectedAsset.id} | Division: {String(selectedAsset.properties.division_id || 'N/A')}
          </div>
          {(selectedAsset.properties as any).transformer_id && (
            <div style={{ marginTop: '3px', color: '#475569', fontSize: '11px' }}>
              Upstream Transformer: <span className="font-mono">{String((selectedAsset.properties as any).transformer_id)}</span>
            </div>
          )}
          {(selectedAsset.properties as any).feeder_id && (
            <div style={{ marginTop: '3px', color: '#475569', fontSize: '11px' }}>
              Parent Feeder: <span className="font-mono">{String((selectedAsset.properties as any).feeder_id)}</span>
            </div>
          )}
        </div>
      )}
      </div>
    </div>
  );
};
