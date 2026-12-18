import { DemoProfile } from '../../types/auth';
import { GatewayQueryResponse } from '../../types/gateway';

export interface EvidenceMetaModel {
  grounded: boolean;
  recordsCount: number | null;
  sourceTools: string[];
  dataOrigin: string | null;
  requestId: string | null;
  policyDecision: string;
  executionOutcome: string;
  divisionScope: string;
  retrievedAt: string | null;
  executionTimeMs: number | null;
}

export interface RangeConstraintModel {
  attribute: string;
  unit: string | null;
  lowerBound: string | number | null;
  lowerInclusive: boolean;
  upperBound: string | number | null;
  upperInclusive: boolean;
  minCustomerId: string | null;
  maxCustomerId: string | null;
  totalMatches: number | null;
  observedMin: string | number | null;
  observedMax: string | number | null;
}

export interface AssetInspectionModel {
  assetId: string;
  codeOrName: string;
  assetType: string;
  capacityOrVoltage: string | null;
  divisionId: string | null;
  locality: string | null;
  status: string;
  latitude: number | null;
  longitude: number | null;
  parentRef: string | null;
  downstreamCountLabel: string | null;
  activeOutageId: string | null;
}

export function extractRawToolData(response: GatewayQueryResponse): any {
  return response.raw_tool_data?.data ?? response.raw_tool_data ?? response.evidence?.data ?? response.evidence;
}

export function resolveToolName(response: GatewayQueryResponse): string {
  return response.resolved_intent || response.grounded_response?.evidence_summary?.tool_invoked || '';
}

export function findStepData(response: GatewayQueryResponse, prefix: string, fallbackData: any): any {
  const steps: any[] = Array.isArray(response.evidence?.steps) ? response.evidence.steps : [];
  const found = steps.find((s: any) => typeof s?.tool_name === 'string' && s.tool_name.includes(prefix));
  return found?.result?.data ?? found?.data ?? fallbackData;
}

export function formatTimestampIST(ts?: string | null): string | null {
  if (!ts) return null;
  try {
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return ts;
    return d.toLocaleString('en-IN', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return ts;
  }
}

export function formatRoleLabel(role?: string | null): string | null {
  if (!role) return null;
  const r = String(role).trim().toLowerCase();
  if (r === 'control_room') return 'Control Room Operator';
  if (r === 'field_engineer') return 'Field Engineer';
  if (r === 'customer_service') return 'Customer Service Agent';
  if (r === 'auditor' || r === 'regulatory_auditor' || r === 'compliance_auditor') {
    return 'Regulatory / Compliance Auditor';
  }
  return String(role);
}

/**
 * Keep concise introductory narratives verbatim while replacing redundant
 * backend attribute dumps (when dedicated typed detail cards below present all
 * real fields cleanly as separate rows).
 */
export function getConciseExplanationText(
  cleanAnswer: string,
  response?: GatewayQueryResponse | null,
  rawData?: any
): string {
  const trimmed = (cleanAnswer || '').trim();
  if (!trimmed || !response || !rawData || typeof rawData !== 'object') {
    return trimmed;
  }

  const intent = resolveToolName(response);
  if (
    intent.includes('get_audit_analytics') &&
    (rawData.audit_case_analysis || rawData.audit_record) &&
    /^Audit Case\s+`?[0-9a-f-]+`?\s*\(/i.test(trimmed)
  ) {
    return 'Correlated parent gateway authorization and child tool execution record from the immutable audit trail.';
  }

  return trimmed;
}

export function extractEvidenceMeta(
  response: GatewayQueryResponse,
  currentProfile: DemoProfile,
  rawData: any
): EvidenceMetaModel {
  const tools =
    Array.isArray(response.tools_used) && response.tools_used.length > 0
      ? response.tools_used
      : response.grounded_response?.evidence_summary?.tool_invoked
      ? [response.grounded_response.evidence_summary.tool_invoked]
      : response.resolved_intent
      ? [response.resolved_intent]
      : [];

  const recordsCount =
    response.grounded_response?.evidence_summary?.records_returned_count ??
    response.evidence?.records_returned_count ??
    (typeof rawData?.records_returned_count === 'number' ? rawData.records_returned_count : null);

  const policyDecision = String(response.policy_decision || 'PERMIT').toUpperCase();
  const executionOutcome =
    response.overall_status ||
    response.execution_trace?.execution_status ||
    (policyDecision === 'DENY' ? 'DENIED' : 'SUCCESS');

  const retrievedAt =
    response.provenance?.retrieved_at ||
    rawData?.provenance?.retrieved_at ||
    rawData?.retrieved_at ||
    null;

  const dataOrigin =
    response.provenance?.data_origin ||
    rawData?.provenance?.data_origin ||
    null;

  return {
    grounded: Boolean(response.grounded && response.evidence !== null),
    recordsCount: typeof recordsCount === 'number' ? recordsCount : null,
    sourceTools: tools,
    dataOrigin: dataOrigin ? String(dataOrigin) : null,
    requestId: response.request_id || null,
    policyDecision,
    executionOutcome: String(executionOutcome).toUpperCase(),
    divisionScope:
      response.provenance?.division_scope ||
      rawData?.division_scope ||
      rawData?.division_id ||
      currentProfile.division_scope,
    retrievedAt: retrievedAt ? String(retrievedAt) : null,
    executionTimeMs: typeof response.execution_time_ms === 'number' ? response.execution_time_ms : null,
  };
}

export function extractRangeModel(response: GatewayQueryResponse, rawData: any): RangeConstraintModel | null {
  const sem = response.execution_trace?.semantic_meta || {};
  const rc = rawData?.range_filter || sem?.range_constraints;

  const startDate = rawData?.start_date ?? rc?.start_date ?? null;
  const endDate = rawData?.end_date ?? rc?.end_date ?? null;
  const minLoad = rawData?.min_load_kw ?? rc?.min_load_kw ?? null;
  const maxLoad = rawData?.max_load_kw ?? rc?.max_load_kw ?? null;
  const minVal = rc?.min_value ?? rc?.lower_bound ?? null;
  const maxVal = rc?.max_value ?? rc?.upper_bound ?? null;
  const minId = rawData?.min_customer_id ?? rc?.min_customer_id ?? null;
  const maxId = rawData?.max_customer_id ?? rc?.max_customer_id ?? null;

  const hasRangeData =
    startDate !== null ||
    endDate !== null ||
    minLoad !== null ||
    maxLoad !== null ||
    minVal !== null ||
    maxVal !== null ||
    minId !== null ||
    maxId !== null;

  if (!hasRangeData) return null;

  const isDateRange = startDate !== null || endDate !== null;
  const isLoadRange = minLoad !== null || maxLoad !== null;
  const isIdRange = minId !== null || maxId !== null;

  const lowerInclusive = rc?.lower_inclusive !== undefined ? Boolean(rc.lower_inclusive) : true;
  const upperInclusive = rc?.upper_inclusive !== undefined ? Boolean(rc.upper_inclusive) : true;

  const attribute =
    rc?.attribute ||
    (isDateRange ? 'Event Timestamp Window' : isLoadRange ? 'Sanctioned Load' : isIdRange ? 'Consumer Account ID' : 'Filtered Metric');

  const unit = rc?.unit || (isLoadRange ? 'kW' : null);

  return {
    attribute,
    unit,
    lowerBound: startDate ?? minLoad ?? minVal ?? null,
    lowerInclusive,
    upperBound: endDate ?? maxLoad ?? maxVal ?? null,
    upperInclusive,
    minCustomerId: minId,
    maxCustomerId: maxId,
    totalMatches:
      rawData?.total_matching ??
      rawData?.total_count ??
      rawData?.count ??
      (Array.isArray(rawData?.items) ? rawData.items.length : null),
    observedMin: rawData?.observed_min ?? minId ?? null,
    observedMax: rawData?.observed_max ?? maxId ?? null,
  };
}

export function extractAssetInspection(toolName: string, rawData: any): AssetInspectionModel | null {
  if (!rawData || typeof rawData !== 'object') return null;

  // Exclude downstream tree, geographic collections, and consumer outage payloads which have their own specialized views
  if (
    toolName === 'get_substation_downstream_tree' ||
    toolName === 'get_feeder_downstream_tree' ||
    toolName === 'get_consumer_upstream_hierarchy' ||
    toolName === 'get_consumer_outage_status' ||
    toolName === 'get_outage_affected_transformers' ||
    Array.isArray(rawData.features)
  ) {
    return null;
  }

  const asset =
    rawData.transformer ||
    rawData.substation ||
    rawData.feeder ||
    rawData.pole ||
    rawData.asset ||
    (rawData.transformer_id || rawData.substation_id || rawData.feeder_id || rawData.pole_id || rawData.asset_id
      ? rawData
      : null);

  if (!asset) return null;

  const isAssetIntent =
    toolName.includes('asset') ||
    toolName.includes('transformer') ||
    toolName.includes('substation') ||
    toolName.includes('feeder') ||
    toolName.includes('pole');

  if (!isAssetIntent && !rawData.transformer && !rawData.substation && !rawData.feeder && !rawData.pole && !rawData.asset) {
    return null;
  }

  const assetId =
    asset.transformer_id ||
    asset.substation_id ||
    asset.feeder_id ||
    asset.pole_id ||
    asset.asset_id ||
    rawData.asset_id;

  if (!assetId) return null;

  const assetType =
    asset.asset_type ||
    (asset.transformer_id ? 'Distribution Transformer' : asset.substation_id ? '33/11 kV Substation' : asset.feeder_id ? '11 kV Primary Feeder' : asset.pole_id ? 'LT Distribution Pole' : 'Grid Asset');

  const capacityOrVoltage =
    asset.capacity_kva !== undefined && asset.capacity_kva !== null
      ? `${asset.capacity_kva} kVA`
      : asset.capacity_mva !== undefined && asset.capacity_mva !== null
      ? `${asset.capacity_mva} MVA`
      : asset.voltage_kv !== undefined && asset.voltage_kv !== null
      ? `${asset.voltage_kv} kV`
      : asset.operating_voltage_kv !== undefined && asset.operating_voltage_kv !== null
      ? `${asset.operating_voltage_kv} kV`
      : asset.pole_type || null;

  const parentRef =
    asset.substation_id && asset.feeder_id
      ? asset.substation_id
      : asset.feeder_id && asset.transformer_id
      ? asset.feeder_id
      : asset.transformer_id && asset.pole_id
      ? asset.transformer_id
      : rawData.parent_asset_id || null;

  const downstreamCount =
    rawData.total_poles ??
    rawData.total_consumers ??
    rawData.connected_consumers_count ??
    rawData.connected_consumers ??
    rawData.poles_count ??
    rawData.transformers_count ??
    null;

  const latNum = asset.latitude !== null && asset.latitude !== undefined ? Number(asset.latitude) : NaN;
  const lonNum = asset.longitude !== null && asset.longitude !== undefined ? Number(asset.longitude) : NaN;

  return {
    assetId: String(assetId),
    codeOrName: String(
      asset.transformer_code ||
        asset.substation_name ||
        asset.feeder_name ||
        asset.pole_code ||
        asset.asset_code ||
        assetId
    ),
    assetType,
    capacityOrVoltage,
    divisionId: asset.division_id || rawData.division_id || null,
    locality: asset.area_name || asset.locality || rawData.area_name || null,
    status: String(asset.status || rawData.status || 'UNKNOWN'),
    latitude: Number.isFinite(latNum) ? latNum : null,
    longitude: Number.isFinite(lonNum) ? lonNum : null,
    parentRef,
    downstreamCountLabel:
      downstreamCount !== null ? `${Number(downstreamCount).toLocaleString()} linked records` : null,
    activeOutageId: rawData.active_outage?.outage_id || asset.active_outage_id || null,
  };
}

export function getResponseHeading(
  response: GatewayQueryResponse,
  rawData: any
): { title: string; subtitle?: string } | null {
  if (response.policy_decision === 'DENY' || response.overall_status === 'DENIED') {
    return { title: 'Access Policy Enforced', subtitle: 'Request blocked cleanly by deterministic authorization rules' };
  }
  if (response.operational_status === 'NOT_FOUND' || response.workspace_action?.execution_status === 'NOT_FOUND') {
    return { title: 'Record Not Found', subtitle: 'No matching entity found within your authorized scope' };
  }
  if (response.overall_status === 'FAILED') {
    return { title: 'Execution Error', subtitle: 'The requested operational lookup could not be completed' };
  }
  if (
    response.operational_status === 'CLARIFICATION_REQUIRED' ||
    response.workspace_action?.outcome_expectation === 'CLARIFICATION_REQUIRED'
  ) {
    return { title: 'Clarification Needed', subtitle: 'More detail required before querying operational data' };
  }
  if (response.operational_status === 'DATA_UNAVAILABLE' && !resolveToolName(response)) {
    return { title: 'Data Availability & Limitations', subtitle: 'Requested live telemetry is not available in PostgreSQL' };
  }

  const intent = resolveToolName(response);
  if (!intent && (!rawData || typeof rawData !== 'object')) {
    // Pure natural-language conversational / conceptual reply -> no boxed header needed
    return null;
  }

  if (intent === 'get_consumer_outage_status') return { title: 'Consumer Outage & Supply Status' };
  if (intent === 'get_consumer_upstream_hierarchy') return { title: 'Upstream Network Supply Path' };
  if (intent === 'get_outage_details') return { title: 'Outage Investigation Report' };
  if (intent === 'get_outage_breakdown') return { title: 'Division Outage Comparison' };
  if (intent === 'get_outage_affected_transformers') return { title: 'Outage-Affected Distribution Transformers' };
  if (intent.includes('get_work_order_details')) return { title: 'Field Maintenance Work Orders' };
  if (intent.includes('get_complaint_details')) return { title: 'Customer Complaint Dockets' };
  if (intent.includes('search_consumer_directory')) return { title: 'Consumer Directory Search' };
  if (intent === 'search_assets_by_geographic_area' || intent === 'get_poles_by_transformer') {
    return { title: 'Geospatial Grid Assets' };
  }
  if (intent.includes('lookup_session_permissions')) return { title: 'Authorized Session Scope' };
  if (intent.includes('get_audit_analytics')) return { title: 'Governance Audit Investigation' };
  if (intent.includes('get_system_provenance')) return { title: 'System Data Lineage & Provenance' };
  if (intent.includes('get_dashboard_kpis')) return { title: 'Operational KPIs & Reliability Snapshot' };
  if (intent.includes('count_utility_entities')) return { title: 'Scoped Utility Entity Count' };
  if (intent === 'get_substation_downstream_tree' || intent === 'get_feeder_downstream_tree') {
    return { title: 'Downstream Distribution Topology' };
  }
  if (extractAssetInspection(intent, rawData)) return { title: 'Grid Asset Inspection' };

  return null;
}
