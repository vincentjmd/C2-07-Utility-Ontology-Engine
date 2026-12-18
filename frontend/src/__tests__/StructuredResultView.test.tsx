import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { StructuredResultView } from '../components/StructuredResultView';
import { DEMO_PROFILES } from '../types/auth';
import { GatewayQueryResponse } from '../types/gateway';

describe('StructuredResultView Component', () => {
  const profile = DEMO_PROFILES[0]; // Control Room Operator

  it('renders consumer outage query with clear operational cards and null ETA handling', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-outage-001',
      user_query: 'Outage for CONS-VSP-0000001',
      resolved_intent: 'get_consumer_outage_status',
      policy_decision: 'PERMIT',
      overall_status: 'SUCCESS',
      explanation: 'Active outage on DTS-VSP-0001.',
      execution_time_ms: 18,
      raw_tool_data: {
        customer: { customer_id: 'CONS-VSP-0000001', customer_name: 'Consumer 1', division_id: 'VISAKHAPATNAM-CENTRAL' },
        service_connection: { connection_id: 'CONN-VSP-0000001', meter_number: 'MTR-VSP-0000001' },
        network_path: { feeder_name: 'Feeder 1', transformer_code: 'TR-0001', pole_code: 'P-00001' },
        has_active_outage: true,
        outages: [
          {
            outage_id: 'OUT-VSP-ACT-0001',
            status: 'ACTIVE',
            cause_code: 'EQUIPMENT_FAILURE',
            outage_start_at: '2026-11-07T23:30:44Z',
            restoration_at: null,
            estimated_restoration: null,
            work_orders: [
              { work_order_id: 'WO-VSP-0001', assigned_crew_id: 'CREW-01', status: 'ON_SITE', restoration_status: 'REPAIRING' },
            ],
          },
        ],
      },
    };

    render(
      <StructuredResultView
        response={response}
        currentProfile={profile}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText('PERMIT')).toBeInTheDocument();
    expect(screen.getByText('OUTAGE ACTIVE')).toBeInTheDocument();
    expect(screen.getByText('Consumer 1')).toBeInTheDocument();
    expect(screen.getByText('TR-0001')).toBeInTheDocument();
    expect(screen.getByText('OUT-VSP-ACT-0001')).toBeInTheDocument();
    expect(screen.getByText(/Not estimated \/ Unavailable/i)).toBeInTheDocument();
    expect(screen.getByText('WO-VSP-0001')).toBeInTheDocument();
  });

  it('renders GIS asset queries with counts, search filter, and export button', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-gis-001',
      user_query: 'Show assets in Siripuram',
      resolved_intent: 'search_assets_by_geographic_area',
      policy_decision: 'PERMIT',
      overall_status: 'SUCCESS',
      explanation: 'Found 2 assets in Siripuram.',
      execution_time_ms: 22,
      raw_tool_data: {
        features: [
          {
            id: 'SUB-VSP-001',
            properties: { asset_id: 'SUB-VSP-001', asset_code: 'Siripuram Substation', asset_type: 'substation', division_id: 'VISAKHAPATNAM-CENTRAL', status: 'IN_SERVICE' },
            geometry: { type: 'Point', coordinates: [83.318, 17.723] },
          },
          {
            id: 'DTS-VSP-0001',
            properties: { asset_id: 'DTS-VSP-0001', asset_code: 'TR-0001', asset_type: 'transformer', division_id: 'VISAKHAPATNAM-CENTRAL', status: 'IN_SERVICE' },
            geometry: { type: 'Point', coordinates: [83.319, 17.724] },
          },
        ],
      },
    };

    render(
      <StructuredResultView
        response={response}
        currentProfile={profile}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText(/Geographic Grid Assets \(2\)/i)).toBeInTheDocument();
    expect(screen.getByText('1 substations')).toBeInTheDocument();
    expect(screen.getByText('1 transformers')).toBeInTheDocument();
    expect(screen.getByText('Export Displayed CSV')).toBeInTheDocument();
    expect(screen.getByText('Siripuram Substation')).toBeInTheDocument();
    expect(screen.getByText('TR-0001')).toBeInTheDocument();
  });

  it('renders access-denied response with clear policy explanation and zero data leakage', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-denied-001',
      user_query: 'Show assets in Gajuwaka',
      resolved_intent: 'search_assets_by_geographic_area',
      policy_decision: 'DENY',
      overall_status: 'DENIED',
      explanation: "Access denied: Area 'Gajuwaka' is located in division 'VISAKHAPATNAM-SOUTH', which is outside your authorized division scope 'VISAKHAPATNAM-NORTH'.",
      execution_time_ms: 4,
    };

    const northProfile = DEMO_PROFILES[2]; // Field Engineer North

    render(
      <StructuredResultView
        response={response}
        currentProfile={northProfile}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText(/Security Policy Boundary Enforced/i)).toBeInTheDocument();
    expect(screen.getByText(/outside your authorized division scope/i)).toBeInTheDocument();
    expect(screen.getByText('VISAKHAPATNAM-NORTH')).toBeInTheDocument();
    expect(screen.getByText(/Zero restricted database records or internal identifiers were exposed/i)).toBeInTheDocument();
  });

  it('renders nested feeder downstream transformer rows without blank cells or fabricated capacity (F-02)', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-feeder-001',
      user_query: 'Walk downstream from feeder FDR-VSP-007',
      resolved_intent: 'get_feeder_downstream_tree',
      policy_decision: 'PERMIT',
      overall_status: 'SUCCESS',
      explanation: 'Feeder FDR-VSP-007 feeds 2 transformers.',
      execution_time_ms: 15,
      raw_tool_data: {
        feeder: { feeder_id: 'FDR-VSP-007', feeder_name: 'Madhurawada Feeder 1', substation_id: 'SUB-VSP-002' },
        total_transformers: 2,
        total_poles: 88,
        total_consumers: 72,
        transformers: [
          {
            transformer: {
              transformer_id: 'DTS-VSP-0091',
              transformer_code: 'TR-0091',
              division_id: 'VISAKHAPATNAM-NORTH',
              capacity_kva: 25,
              status: 'IN_SERVICE',
            },
            total_pole_count: 44,
            total_consumer_count: 36,
          },
          {
            transformer: {
              transformer_id: 'DTS-VSP-0092',
              transformer_code: 'TR-0092',
              division_id: 'VISAKHAPATNAM-NORTH',
              capacity_kva: null,
              status: 'MAINTENANCE',
            },
            total_pole_count: 44,
            total_consumer_count: 36,
          },
        ],
      },
    };

    render(
      <StructuredResultView
        response={response}
        currentProfile={profile}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText('TR-0091')).toBeInTheDocument();
    expect(screen.getByText('25 kVA')).toBeInTheDocument();
    expect(screen.getAllByText('VISAKHAPATNAM-NORTH').length).toBe(2);
    expect(screen.getByText('TR-0092')).toBeInTheDocument();
    expect(screen.getByText('N/A')).toBeInTheDocument();
    expect(screen.queryByText('100 kVA')).not.toBeInTheDocument();
  });

  it('renders outage-affected distribution transformers card with distinct vs outage counts and unresolved disclosure', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-ops-affected-tx-1',
      user_query: 'How many transformers are affected in Siripuram?',
      resolved_intent: 'get_outage_affected_transformers',
      policy_decision: 'PERMIT',
      explanation: 'Distinct affected transformers: 22 across 25 outage records out of 46 total.',
      grounded: true,
      execution_time_ms: 14,
      raw_tool_data: {
        status_filter: 'ACTIVE',
        division_scope: 'ALL',
        area_name: 'Siripuram',
        distinct_affected_transformers_count: 22,
        matching_outage_records_count: 25,
        total_transformers_in_scope: 46,
        unresolved_outage_count: 1,
        division_summary: [
          {
            division_id: 'VISAKHAPATNAM-CENTRAL',
            distinct_affected_transformers_count: 22,
            matching_outage_records_count: 25,
            areas: ['Siripuram'],
          },
        ],
        affected_transformers: [
          {
            transformer_id: 'DTS-VSP-0001',
            transformer_code: 'TR-0001',
            division_id: 'VISAKHAPATNAM-CENTRAL',
            area_name: 'Siripuram',
            outage_count: 4,
          },
          {
            transformer_id: 'DTS-VSP-0002',
            transformer_code: 'TR-0002',
            division_id: 'VISAKHAPATNAM-CENTRAL',
            area_name: 'Siripuram',
            outage_count: 1,
          },
        ],
      },
    };

    render(
      <StructuredResultView
        response={response}
        currentProfile={profile}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText(/Outage-Affected Distribution Transformers/i)).toBeInTheDocument();
    expect(screen.getByText('22')).toBeInTheDocument();
    expect(screen.getByText('25')).toBeInTheDocument();
    expect(screen.getByText('46')).toBeInTheDocument();
    expect(screen.getByText(/DTS-VSP-0001 \(TR-0001\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Unresolved transformer associations: 1 matching outage record/i)).toBeInTheDocument();
  });

  it('extracts step-2 transformer metrics in multi-step count_utility_entities+get_outage_affected_transformers responses without zeroing counts', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-multi-tx',
      user_query: 'Open Local GIS and show active outages in Madhurawada',
      resolved_intent: 'count_utility_entities+get_outage_affected_transformers',
      policy_decision: 'PERMIT',
      explanation: '20 active outages across 20 transformers in Madhurawada.',
      evidence: {
        data: { count: 20, area_name: 'Madhurawada', status_filter: 'ACTIVE' },
        records_returned_count: 40,
        source_record_ids: ['DTS-VSP-0091'],
        summary: '20 distinct affected transformers',
        steps: [
          {
            step_index: 1,
            tool_name: 'count_utility_entities',
            result: { data: { entity_type: 'outage', count: 20, area_name: 'Madhurawada', status_filter: 'ACTIVE' } },
          },
          {
            step_index: 2,
            tool_name: 'get_outage_affected_transformers',
            result: {
              data: {
                area_name: 'Madhurawada',
                status_filter: 'ACTIVE',
                distinct_affected_transformers_count: 20,
                matching_outage_records_count: 20,
                total_transformers_in_scope: 45,
                affected_transformers: [{ transformer_id: 'DTS-VSP-0091', transformer_code: 'TR-0091', division_id: 'VISAKHAPATNAM-NORTH', area_name: 'Madhurawada', outage_count: 1 }],
              },
            },
          },
        ],
      } as any,
      raw_tool_data: { data: { count: 20, area_name: 'Madhurawada', status_filter: 'ACTIVE' } },
    };

    render(<StructuredResultView response={response} currentProfile={profile} />);

    expect(screen.getByText(/Outage-Affected Distribution Transformers \(Madhurawada\)/i)).toBeInTheDocument();
    expect(screen.getAllByText('20').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('45')).toBeInTheDocument();
    expect(screen.queryByText(/^0$/)).not.toBeInTheDocument();
  });

  it('renders Audit Case Investigation card for single-record get_audit_analytics without zeroed summary counters', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-audit-case',
      user_query: 'Why was this rejected?',
      resolved_intent: 'get_audit_analytics',
      policy_decision: 'PERMIT',
      explanation: 'Blocked by PolicyEngine due to RBAC profile restriction.',
      evidence: {
        data: {
          audit_record: { request_id: 'db1cfec4-a225-44c4-83cd-0edc77697508', user_role: 'customer_service', division_scope: 'ALL', overall_policy_decision: 'DENY' },
          audit_case_analysis: {
            request_id: 'db1cfec4-a225-44c4-83cd-0edc77697508',
            denial_cause_category: 'ROLE_OR_CAPABILITY_POLICY',
            user_role: 'customer_service',
            division_scope: 'ALL',
            authorization_reason: 'Audit Overview is restricted to Regulatory Auditor.',
          },
          traces: [],
        },
        records_returned_count: 1,
        source_record_ids: ['db1cfec4-a225-44c4-83cd-0edc77697508'],
        summary: 'Single record audit trace',
      },
      raw_tool_data: {
        audit_record: { request_id: 'db1cfec4-a225-44c4-83cd-0edc77697508' },
        audit_case_analysis: { denial_cause_category: 'ROLE_OR_CAPABILITY_POLICY' },
        traces: [],
      },
    };

    render(<StructuredResultView response={response} currentProfile={profile} />);

    expect(screen.getByText(/Audit Case Investigation/i)).toBeInTheDocument();
    expect(screen.queryByText(/Total: 0 · Denied: 0/i)).not.toBeInTheDocument();
  });

  it('scopes get_dashboard_kpis card to ACTIVE ONLY metrics matching DashboardView when status_filter is ACTIVE', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-kpi-active-only',
      user_query: 'Show active outages in North Division',
      resolved_intent: 'get_dashboard_kpis',
      policy_decision: 'PERMIT',
      explanation: 'Active outages in North: 20.',
      execution_time_ms: 15,
      raw_tool_data: {
        division_scope: 'VISAKHAPATNAM-NORTH',
        status_filter: 'ACTIVE',
        grid_inventory: { transformers_count: 90, poles_count: 4200 },
        operational_status: {
          active_outages: 20,
          restored_outages: 75,
          active_complaints: 32,
          total_complaints: 150,
          open_work_orders: 12,
          completed_work_orders: 88,
        },
        reliability_indices: { saifi: 1.5, saidi: 95.2, caidi: 63.4 },
      },
    };

    render(<StructuredResultView response={response} currentProfile={profile} />);

    expect(screen.getByTestId('assistant-kpi-status-filter-badge')).toHaveTextContent('ACTIVE ONLY');
    expect(screen.getByText('Active Outages')).toBeInTheDocument();
    expect(screen.getByText('20')).toBeInTheDocument();
    expect(screen.queryByText('Active / Restored Outages')).not.toBeInTheDocument();
    expect(screen.queryByText('Open Complaints')).not.toBeInTheDocument();
    expect(screen.queryByText('Work Orders (Open/Done)')).not.toBeInTheDocument();
  });

  it('disambiguates filtered area count (0) from enclosing division scope total (95) on count_utility_entities cards', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-cnt-mvp-disambig',
      user_query: 'How many active outages are in MVP Colony?',
      resolved_intent: 'count_utility_entities',
      policy_decision: 'PERMIT',
      explanation: "Counted 0 active outages in 'MVP Colony' (0 active, 45 restored; Enclosing division VISAKHAPATNAM-NORTH total: 95).",
      evidence: {
        data: {
          entity_type: 'outage',
          count: 0,
          active_count: 0,
          restored_count: 45,
          area_name: 'MVP Colony',
          division_scope: 'VISAKHAPATNAM-NORTH',
          status_filter: 'ACTIVE',
          total_domain_records: 95,
        },
        records_returned_count: 0,
        source_record_ids: [],
        summary: '0 active outages in MVP Colony',
      },
      raw_tool_data: {
        entity_type: 'outage',
        count: 0,
        active_count: 0,
        restored_count: 45,
        area_name: 'MVP Colony',
        division_scope: 'VISAKHAPATNAM-NORTH',
        status_filter: 'ACTIVE',
        total_domain_records: 95,
      },
    };

    render(<StructuredResultView response={response} currentProfile={profile} />);

    expect(screen.getByText(/Utility Entity Count \(MVP Colony\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Status: ACTIVE/i)).toBeInTheDocument();
    expect(screen.getByText(/Active: 0 · Restored: 45/i)).toBeInTheDocument();
    expect(screen.getByText(/Enclosing Division Scope Total: 95/i)).toBeInTheDocument();
    expect(screen.getByText(/^0$/)).toBeInTheDocument();
  });
});
