import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import {
  AuditTraceViewer,
  isRouteLikeRequest,
  formatAuditRequestDescription,
} from '../components/AuditTraceViewer';
import { api } from '../services/api';

describe('AuditTraceViewer Component', () => {
  beforeEach(() => {
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({
      total: 0,
      limit: 50,
      offset: 0,
      items: [],
    });
  });

  it('blocks unauthorized roles with access restriction warning', () => {
    render(
      <AuditTraceViewer
        userRole="customer_service"
      />
    );

    expect(screen.getByText(/Audit Governance Access Restricted/i)).toBeInTheDocument();
    expect(
      screen.getByText(/is not authorized to inspect gateway audit logs/i)
    ).toBeInTheDocument();
    expect(screen.getByText('customer_service')).toBeInTheDocument();
  });

  it('blocks field_engineer role from audit governance view', () => {
    render(
      <AuditTraceViewer
        userRole="field_engineer"
      />
    );

    expect(screen.getByText(/Audit Governance Access Restricted/i)).toBeInTheDocument();
    expect(screen.getByText('field_engineer')).toBeInTheDocument();
  });

  it('renders audit governance interface for auditor role', async () => {
    render(
      <AuditTraceViewer
        userRole="auditor"
      />
    );

    expect(await screen.findByText(/Append-Only Governance & Audit Trail/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Search by query, intent, ID/i)).toBeInTheDocument();
  });

  it('renders audit governance interface for control_room role', async () => {
    render(
      <AuditTraceViewer
        userRole="control_room"
      />
    );

    expect(await screen.findByText(/Append-Only Governance & Audit Trail/i)).toBeInTheDocument();
  });

  it('renders correlated parent request and child tool trace with key/value parameter table', async () => {
    const mockDetail = {
      parent: {
        request_id: 'req-audit-test-12345678',
        session_id: 'sess-001',
        user_id: 'usr_control_01',
        user_role: 'control_room',
        division_scope: 'VISAKHAPATNAM-CENTRAL',
        raw_user_query: 'Check feeder load for FDR-VSP-001',
        resolved_intent: 'get_consumer_upstream_hierarchy',
        overall_policy_decision: 'PERMIT' as const,
        overall_status: 'SUCCESS' as const,
        total_execution_time_ms: 45,
        retrieved_at: '2026-11-23T20:00:00Z',
      },
      traces: [
        {
          trace_id: 'trace-001',
          request_id: 'req-audit-test-12345678',
          step_index: 1,
          tool_name: 'get_consumer_upstream_hierarchy',
          tool_parameters: { customer_id: 'CONS-VSP-0000001', division_scope: 'VISAKHAPATNAM-CENTRAL' },
          tool_policy_decision: 'PERMIT' as const,
          execution_status: 'SUCCESS' as const,
          records_returned_count: 6,
          source_record_ids: ['CONS-VSP-0000001', 'SUB-VSP-001'],
          execution_time_ms: 22,
          executed_at: '2026-11-23T20:00:00Z',
        },
      ],
    };

    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({
      total: 1,
      limit: 50,
      offset: 0,
      items: [mockDetail.parent],
    });
    vi.spyOn(api, 'getAuditDetail').mockResolvedValue(mockDetail);

    render(
      <AuditTraceViewer
        userRole="auditor"
        selectedRequestId="req-audit-test-12345678"
      />
    );

    // Friendly Operation Name
    expect((await screen.findAllByText(/Trace Supply Source \(Consumer Upstream Hierarchy\)/i)).length).toBeGreaterThanOrEqual(1);

    // Friendly Role & Division Name
    expect(screen.getByText('Control Room Operator')).toBeInTheDocument();
    expect(screen.getByText('Visakhapatnam Central Division')).toBeInTheDocument();

    // Key/Value Parameter Table
    expect(screen.getByText('Tool Parameters (Key / Value)')).toBeInTheDocument();
    expect(screen.getByText('customer_id')).toBeInTheDocument();
    expect(screen.getAllByText('CONS-VSP-0000001').length).toBeGreaterThanOrEqual(1);

    // Records returned & duration
    expect(screen.getByText('6 records')).toBeInTheDocument();
    expect(screen.getByText('22 ms')).toBeInTheDocument();
  });

  it('labels automated test activity appropriately and displays denial explanation', async () => {
    const mockDeniedDetail = {
      parent: {
        request_id: 'req-test-denied-001',
        user_id: 'test_runner_fe',
        user_role: 'field_engineer',
        division_scope: 'VISAKHAPATNAM-NORTH',
        raw_user_query: 'req-evidence-test out of scope asset',
        resolved_intent: 'get_consumer_upstream_hierarchy',
        overall_policy_decision: 'DENY' as const,
        denial_reason: "Access denied: Asset belongs to division 'VISAKHAPATNAM-CENTRAL', outside caller authorized scope 'VISAKHAPATNAM-NORTH'.",
        overall_status: 'DENIED' as const,
        total_execution_time_ms: 12,
        retrieved_at: '2026-11-23T20:00:00Z',
      },
      traces: [],
    };

    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({
      total: 1,
      limit: 50,
      offset: 0,
      items: [mockDeniedDetail.parent],
    });
    vi.spyOn(api, 'getAuditDetail').mockResolvedValue(mockDeniedDetail);

    render(
      <AuditTraceViewer
        userRole="auditor"
        selectedRequestId="req-test-denied-001"
      />
    );

    // Automated test label
    expect(await screen.findByText(/Automated Test Activity/i)).toBeInTheDocument();

    // Human-readable denial explanation
    expect(screen.getByText(/Geographic Division Boundary Policy Rejection/i)).toBeInTheDocument();
    expect(screen.getByText(/Access denied: Asset belongs to division 'VISAKHAPATNAM-CENTRAL'/i)).toBeInTheDocument();
  });

  describe('Route-like String Detection & Masking', () => {
    it('accurately distinguishes route-like requests from natural operator queries', () => {
      expect(isRouteLikeRequest('GET /api/v1/gis/area/Siripuram/assets')).toBe(true);
      expect(isRouteLikeRequest('POST /api/v1/hierarchy/consumer/trace')).toBe(true);
      expect(isRouteLikeRequest('DELETE /api/v1/session/123')).toBe(true);

      expect(isRouteLikeRequest('Check feeder load for FDR-VSP-001')).toBe(false);
      expect(isRouteLikeRequest('Show me outage status for consumer CONS-001')).toBe(false);
      expect(isRouteLikeRequest('GET voltage details for Substation-01')).toBe(false);
    });

    it('formats route-like requests into human-readable operation summaries', () => {
      // When resolved intent is available, derives description from resolved intent
      expect(
        formatAuditRequestDescription('GET /api/v1/gis/area/Siripuram/assets', 'get_gis_area_assets')
      ).toBe('Search GIS Assets by Geographic Area');

      // When resolved intent is null/empty, derives description from route path
      expect(
        formatAuditRequestDescription('GET /api/v1/gis/area/Siripuram/assets', null)
      ).toBe('GIS Network Assets Query (Siripuram)');

      expect(
        formatAuditRequestDescription('POST /api/v1/network/consumer/CONS-001/hierarchy', null)
      ).toBe('Trace Supply Source (Consumer Upstream Hierarchy)');

      // Fallback neutral label when no reliable operation description exists
      expect(
        formatAuditRequestDescription('GET /api/v1/unknown/endpoint', null)
      ).toBe('System-generated API event');
    });

    it('hides raw HTTP routes from default interface and reveals them in collapsed technical details', async () => {
      const mockRouteDetail = {
        parent: {
          request_id: 'req-route-mask-001',
          session_id: 'sess-002',
          user_id: 'usr_control_01',
          user_role: 'control_room',
          division_scope: 'VISAKHAPATNAM-CENTRAL',
          raw_user_query: 'GET /api/v1/gis/area/Siripuram/assets',
          resolved_intent: null,
          overall_policy_decision: 'PERMIT' as const,
          overall_status: 'SUCCESS' as const,
          total_execution_time_ms: 38,
          retrieved_at: '2026-11-23T20:00:00Z',
        },
        traces: [],
      };

      vi.spyOn(api, 'listAuditLogs').mockResolvedValue({
        total: 1,
        limit: 50,
        offset: 0,
        items: [mockRouteDetail.parent],
      });
      vi.spyOn(api, 'getAuditDetail').mockResolvedValue(mockRouteDetail);

      render(
        <AuditTraceViewer
          userRole="auditor"
          selectedRequestId="req-route-mask-001"
        />
      );

      // Verify human-friendly operation description is rendered in both list and detail card
      const matches = await screen.findAllByText('GIS Network Assets Query (Siripuram)');
      expect(matches.length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('System-Generated Route')).toBeInTheDocument();

      // Raw route string should NOT be visible in the default interface
      expect(screen.queryByText('GET /api/v1/gis/area/Siripuram/assets')).not.toBeInTheDocument();
      expect(screen.queryByText('Original Invoked API Route')).not.toBeInTheDocument();

      // Expand the collapsed Advanced Technical Trace section
      const technicalToggleBtn = screen.getByText(/Advanced Technical Trace \(JSON\)/i);
      fireEvent.click(technicalToggleBtn);

      // Raw route string MUST now be present in the technical details section
      expect(await screen.findByText('Original Invoked API Route')).toBeInTheDocument();
      expect(screen.getByText('GET /api/v1/gis/area/Siripuram/assets')).toBeInTheDocument();
    });
  });

  describe('Conservative Automated-Test Identification', () => {
    it('identifies genuine automated test records via machine tokens', async () => {
      const testCases = [
        {
          desc: 'recognized test runner user identity',
          parent: {
            request_id: 'req-live-001',
            user_id: 'test_runner_fe',
            user_role: 'field_engineer',
            division_scope: 'VISAKHAPATNAM-NORTH',
            raw_user_query: 'Trace feeder FDR-001',
            resolved_intent: null,
            overall_policy_decision: 'PERMIT' as const,
            overall_status: 'SUCCESS' as const,
            total_execution_time_ms: 10,
            retrieved_at: '2026-11-23T20:00:00Z',
          },
        },
        {
          desc: 'explicit test request prefix',
          parent: {
            request_id: 'req-test-eval-888',
            user_id: 'usr_operator_1',
            user_role: 'control_room',
            division_scope: 'VISAKHAPATNAM-CENTRAL',
            raw_user_query: 'Trace feeder FDR-002',
            resolved_intent: null,
            overall_policy_decision: 'PERMIT' as const,
            overall_status: 'SUCCESS' as const,
            total_execution_time_ms: 10,
            retrieved_at: '2026-11-23T20:00:00Z',
          },
        },
        {
          desc: 'explicit test session prefix',
          parent: {
            request_id: 'req-live-002',
            session_id: 'test-session-suite-9',
            user_id: 'usr_operator_2',
            user_role: 'control_room',
            division_scope: 'VISAKHAPATNAM-CENTRAL',
            raw_user_query: 'Trace feeder FDR-003',
            resolved_intent: null,
            overall_policy_decision: 'PERMIT' as const,
            overall_status: 'SUCCESS' as const,
            total_execution_time_ms: 10,
            retrieved_at: '2026-11-23T20:00:00Z',
          },
        },
      ];

      for (const tc of testCases) {
        vi.spyOn(api, 'listAuditLogs').mockResolvedValue({
          total: 1,
          limit: 50,
          offset: 0,
          items: [tc.parent],
        });
        vi.spyOn(api, 'getAuditDetail').mockResolvedValue({
          parent: tc.parent,
          traces: [],
        });

        const { unmount } = render(
          <AuditTraceViewer
            userRole="auditor"
            selectedRequestId={tc.parent.request_id}
          />
        );

        expect(
          await screen.findByText(/Automated Test Activity/i),
          `Failed for test case: ${tc.desc}`
        ).toBeInTheDocument();

        unmount();
      }
    });

    it('does NOT label genuine operator queries containing words like "test", "automated", or "cons-invalid"', async () => {
      const genuineOperatorCases = [
        {
          desc: 'operator query with word test',
          parent: {
            request_id: 'req-prod-001',
            session_id: 'sess-prod-001',
            user_id: 'usr_control_01',
            user_role: 'control_room',
            division_scope: 'VISAKHAPATNAM-CENTRAL',
            raw_user_query: 'Test feeder load for FDR-VSP-001',
            resolved_intent: 'get_feeder_status',
            overall_policy_decision: 'PERMIT' as const,
            overall_status: 'SUCCESS' as const,
            total_execution_time_ms: 15,
            retrieved_at: '2026-11-23T20:00:00Z',
          },
        },
        {
          desc: 'operator query with word automated',
          parent: {
            request_id: 'req-prod-002',
            session_id: 'sess-prod-002',
            user_id: 'usr_control_01',
            user_role: 'control_room',
            division_scope: 'VISAKHAPATNAM-CENTRAL',
            raw_user_query: 'Show automated switching log history',
            resolved_intent: 'get_switching_history',
            overall_policy_decision: 'PERMIT' as const,
            overall_status: 'SUCCESS' as const,
            total_execution_time_ms: 18,
            retrieved_at: '2026-11-23T20:00:00Z',
          },
        },
        {
          desc: 'operator query with word cons-invalid',
          parent: {
            request_id: 'req-prod-003',
            session_id: 'sess-prod-003',
            user_id: 'usr_field_north',
            user_role: 'field_engineer',
            division_scope: 'VISAKHAPATNAM-NORTH',
            raw_user_query: 'Trace account for cons-invalid-lookup',
            resolved_intent: 'get_consumer_upstream_hierarchy',
            overall_policy_decision: 'PERMIT' as const,
            overall_status: 'SUCCESS' as const,
            total_execution_time_ms: 14,
            retrieved_at: '2026-11-23T20:00:00Z',
          },
        },
      ];

      for (const tc of genuineOperatorCases) {
        vi.spyOn(api, 'listAuditLogs').mockResolvedValue({
          total: 1,
          limit: 50,
          offset: 0,
          items: [tc.parent],
        });
        vi.spyOn(api, 'getAuditDetail').mockResolvedValue({
          parent: tc.parent,
          traces: [],
        });

        const { unmount } = render(
          <AuditTraceViewer
            userRole="auditor"
            selectedRequestId={tc.parent.request_id}
          />
        );

        // Friendly operation / request description should render
        const matches = await screen.findAllByText(new RegExp(tc.parent.raw_user_query, 'i'));
        expect(matches.length).toBeGreaterThanOrEqual(1);

        // Automated Test Activity badge MUST NOT be displayed
        expect(
          screen.queryByText(/Automated Test Activity/i),
          `Unexpectedly labelled as automated test for: ${tc.desc}`
        ).not.toBeInTheDocument();

        unmount();
      }
    });
  });
});
