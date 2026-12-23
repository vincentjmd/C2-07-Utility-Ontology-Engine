/**
 * GeoJSON and GIS Type Definitions.
 * Strictly adheres to RFC 7946 GeoJSON format.
 * Zero consumer PII in all asset property interfaces.
 */

export interface PointGeometry {
  type: 'Point';
  coordinates: [number, number]; // [longitude, latitude]
}

export interface PolygonGeometry {
  type: 'Polygon';
  coordinates: [number, number][][]; // Linear ring with [longitude, latitude]
}

export interface SubstationProperties {
  asset_id: string;
  asset_type: 'substation';
  substation_name: string;
  division_id: string;
  area_id: string;
  status: string;
  voltage_kv: number;
  capacity_mva: number;
  source_updated_at: string;
}

export interface TransformerProperties {
  asset_id: string;
  asset_type: 'transformer';
  transformer_code: string;
  division_id: string;
  feeder_id: string;
  area_id: string;
  status: string;
  capacity_kva: number;
  source_updated_at: string;
  active_outage_count?: number;
  restored_outage_count?: number;
  conflict_count?: number;
  outage_status?: 'CONFLICT' | 'ACTIVE' | 'RESTORED' | 'NONE' | string | null;
  latest_outage_id?: string | null;
}

export interface PoleProperties {
  asset_id: string;
  asset_type: 'pole';
  pole_code: string;
  division_id: string;
  transformer_id?: string;
  pole_type: string;
  status: string;
  mapping_status: string;
  source_updated_at: string;
}

export interface AreaBoundaryProperties {
  area_id: string;
  area_name: string;
  division_id: string;
  asset_type: 'area_boundary';
  center_latitude: number;
  center_longitude: number;
  source_updated_at: string;
}

export type AssetProperties =
  | SubstationProperties
  | TransformerProperties
  | PoleProperties
  | AreaBoundaryProperties
  | Record<string, unknown>;

export interface GeoJSONFeature {
  type: 'Feature';
  id: string;
  geometry: PointGeometry | PolygonGeometry;
  properties: AssetProperties;
}

export interface GeoJSONFeatureCollection {
  type: 'FeatureCollection';
  features: GeoJSONFeature[];
  metadata?: {
    area_name?: string;
    division_scope?: string;
    bounding_box?: {
      min_latitude: number;
      max_latitude: number;
      min_longitude: number;
      max_longitude: number;
    };
    total_features?: number;
    transformer_id?: string;
    transformer_code?: string;
    total_poles?: number;
  };
}
