import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ConversationalPanel } from '../components/ConversationalPanel';
import { StructuredResultView } from '../components/StructuredResultView';
import { MarkdownText } from '../components/assistant/MarkdownText';
import { DEMO_PROFILES } from '../types/auth';
import { ChatMessage, GatewayQueryResponse } from '../types/gateway';

describe('Section 12 Rich Conversational Response UI', () => {
  const controlProfile = DEMO_PROFILES[0];

  it('renders Markdown headings, lists, bold text, and code without leaking raw ** or ### markers', () => {
    const rawMarkdown = [
      '### Outage Isolation Checklist',
      '',
      'Verify **Feeder FDR-VSP-001** telemetry before switching.',
      '',
      '1. Check `DTS-VSP-0001` upstream status.',
      '2. Confirm field crew dispatch.',
      '',
      'Caution: Never synthesize unconfirmed restoration ETAs.',
    ].join('\n');

    const { container } = render(<MarkdownText content={rawMarkdown} />);

    expect(screen.getByText('Outage Isolation Checklist')).toBeInTheDocument();
    expect(screen.getByText('Feeder FDR-VSP-001')).toBeInTheDocument();
    expect(screen.getByText('DTS-VSP-0001')).toBeInTheDocument();
    expect(container.textContent).not.toContain('**');
    expect(container.textContent).not.toContain('###');
  });

  it('renders natural-language-only responses without forcing KPI cards or tables', () => {
    const messages: ChatMessage[] = [
      {
        id: 'm-nl-1',
        role: 'assistant',
        content: '**Phase 1** operates in read-only mode to protect grid safety.',
        timestamp: new Date().toISOString(),
      },
    ];

    const { container } = render(
      <ConversationalPanel
        currentProfile={controlProfile}
        messages={messages}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText('Phase 1')).toBeInTheDocument();
    expect(container.textContent).not.toContain('**');
    expect(screen.queryByTestId('response-evidence-metadata')).not.toBeInTheDocument();
  });

  it('renders individual Asset Inspection card (12.B.5) with Open on Map control (12.D)', () => {
    const onLocateAsset = vi.fn();
    const response: GatewayQueryResponse = {
      request_id: 'req-asset-001',
      user_query: 'Show details for transformer DTS-VSP-0091',
      resolved_intent: 'get_asset_details',
      policy_decision: 'PERMIT',
      overall_status: 'SUCCESS',
      explanation: 'Transformer DTS-VSP-0091 is in service in Madhurawada.',
      execution_time_ms: 14,
      raw_tool_data: {
        transformer: {
          transformer_id: 'DTS-VSP-0091',
          transformer_code: 'TR-0091',
          division_id: 'VISAKHAPATNAM-NORTH',
          area_name: 'Madhurawada',
          capacity_kva: 100,
          status: 'IN_SERVICE',
          feeder_id: 'FDR-VSP-007',
          latitude: 17.805,
          longitude: 83.355,
        },
        total_consumers: 36,
      },
    };

    render(
      <StructuredResultView
        response={response}
        currentProfile={controlProfile}
        onLocateAsset={onLocateAsset}
        onSendFollowUp={vi.fn()}
      />
    );

    expect(screen.getByText(/Distribution Transformer: TR-0091/i)).toBeInTheDocument();
    expect(screen.getByText('100 kVA')).toBeInTheDocument();
    expect(screen.getByText('Madhurawada')).toBeInTheDocument();
    expect(screen.getByText('FDR-VSP-007')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Open on Map/i }));
    expect(onLocateAsset).toHaveBeenCalledWith('DTS-VSP-0091', 17.805, 83.355);
  });

  it('renders Range Query bounds with unit & inclusive/exclusive notation and bounded Complaints pagination', () => {
    const response: GatewayQueryResponse = {
      request_id: 'req-cmp-range',
      user_query: 'Show complaints for consumers between 10 and 50 kW',
      resolved_intent: 'get_complaint_details',
      policy_decision: 'PERMIT',
      overall_status: 'SUCCESS',
      explanation: 'Found 8 matching complaint dockets.',
      execution_time_ms: 21,
      raw_tool_data: {
        total_count: 8,
        range_filter: {
          attribute: 'Sanctioned Load',
          unit: 'kW',
          min_load_kw: 10,
          max_load_kw: 50,
          lower_inclusive: true,
          upper_inclusive: false,
        },
        complaints: Array.from({ length: 8 }, (_, idx) => ({
          complaint_id: `CMP-2026-010${idx}`,
          customer_id: `CONS-VSP-000010${idx}`,
          category: 'NO_POWER',
          priority: 'HIGH',
          status: idx % 2 === 0 ? 'REGISTERED' : 'RESOLVED',
          locality: 'Siripuram',
          complaint_text: `Complaint sample ${idx + 1}`,
        })),
      },
    };

    render(
      <StructuredResultView
        response={response}
        currentProfile={controlProfile}
        onSendFollowUp={vi.fn()}
      />
    );

    const rangeBox = screen.getByTestId('range-constraint-summary');
    expect(rangeBox).toHaveTextContent('Range Filter (Sanctioned Load):');
    expect(rangeBox).toHaveTextContent('[10 kW to 50 kW)');
    expect(screen.getByText('Showing 6 of 8 records')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Show all 8/i }));
    expect(screen.getByText('CMP-2026-0107')).toBeInTheDocument();
  });

  it('renders Audit Case Investigation correlated child traces table and Inspect Audit Trace action', () => {
    const onSelectAuditLog = vi.fn();
    const response: GatewayQueryResponse = {
      request_id: 'req-audit-rich-1',
      user_query: 'Explain request req-parent-1234',
      resolved_intent: 'get_audit_analytics',
      policy_decision: 'PERMIT',
      overall_status: 'SUCCESS',
      explanation: 'Parent query executed 2 child tools.',
      execution_time_ms: 19,
      raw_tool_data: {
        audit_record: {
          request_id: 'req-parent-1234',
          user_role: 'control_room',
          division_scope: 'ALL',
          overall_policy_decision: 'PERMIT',
          overall_status: 'SUCCESS',
        },
        traces: [
          { step_index: 1, tool_name: 'get_outage_details', policy_decision: 'PERMIT', execution_status: 'SUCCESS', records_returned_count: 1 },
          { step_index: 2, tool_name: 'get_work_order_details', policy_decision: 'PERMIT', execution_status: 'SUCCESS', records_returned_count: 2 },
        ],
      },
    };

    render(
      <StructuredResultView
        response={response}
        currentProfile={controlProfile}
        onSelectAuditLog={onSelectAuditLog}
      />
    );

    expect(screen.getByText('get_outage_details')).toBeInTheDocument();
    expect(screen.getByText('get_work_order_details')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Inspect Audit Trace/i }));
    expect(onSelectAuditLog).toHaveBeenCalledWith('req-parent-1234');
  });

  it('preserves intended line breaks and snake_case identifiers in MarkdownText without collapsing or leaking **', () => {
    const multiLine = [
      '**Intent:** `search_assets_by_geographic_area`',
      'Applied tool: get_audit_analytics in VISAKHAPATNAM_NORTH',
      '**Decision:** PERMIT',
    ].join('\n');

    const { container } = render(<MarkdownText content={multiLine} />);
    expect(container.textContent).not.toContain('**');
    expect(screen.getByText('search_assets_by_geographic_area')).toBeInTheDocument();
    expect(container.textContent).toContain('get_audit_analytics');
    expect(container.textContent).toContain('VISAKHAPATNAM_NORTH');
    const paragraphs = container.querySelectorAll('p');
    expect(paragraphs.length).toBeGreaterThanOrEqual(3);
  });

  it('formats Governance Audit Investigation into separated labelled sections and suppresses concatenated parent summary paragraphs', () => {
    const messages: ChatMessage[] = [
      {
        id: 'm-audit-struct-1',
        role: 'assistant',
        content: 'Audit Case c9d38362-b937-4676-80cc-fdfa94f9f564',
        timestamp: new Date().toISOString(),
        response: {
          request_id: 'audit-reply-1',
          user_query: 'Explain request c9d38362',
          resolved_intent: 'get_audit_analytics',
          policy_decision: 'PERMIT',
          overall_status: 'SUCCESS',
          explanation:
            'Audit Case `c9d38362-b937-4676-80cc-fdfa94f9f564` (at 06 Dec 2026, caller `usr_cr_01` / role `control_room`, scope `ALL`): User query="GET /api/v1/gis/area/Siripuram/assets". Resolved intent: `search_assets_by_geographic_area`. Classification: **PERMIT_SUCCESS** (policy=PERMIT, status=SUCCESS).',
          execution_time_ms: 9,
          raw_tool_data: {
            audit_case_analysis: {
              request_id: 'c9d38362-b937-4676-80cc-fdfa94f9f564',
              retrieved_at: '2026-12-06T11:45:00Z',
              user_id: 'usr_cr_01',
              user_role: 'control_room',
              division_scope: 'ALL',
              raw_user_query: 'GET /api/v1/gis/area/Siripuram/assets',
              resolved_intent: 'search_assets_by_geographic_area',
              authorization_decision: 'PERMIT',
              authorization_reason: 'Permitted by PolicyEngine',
              execution_status: 'SUCCESS',
              classification_quadrant: 'PERMIT_SUCCESS',
            },
            audit_record: {
              request_id: 'c9d38362-b937-4676-80cc-fdfa94f9f564',
              execution_time_ms: 9,
            },
            traces: [
              {
                step_index: 1,
                tool_name: 'search_assets_by_geographic_area',
                policy_decision: 'PERMIT',
                execution_status: 'SUCCESS',
                records_returned_count: 47,
                execution_time_ms: 9,
              },
            ],
          },
        },
      },
    ];

    const { container } = render(
      <ConversationalPanel
        currentProfile={controlProfile}
        messages={messages}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText('Request Details')).toBeInTheDocument();
    expect(screen.getByText('Authorization')).toBeInTheDocument();
    expect(screen.getByText('Execution')).toBeInTheDocument();
    expect(screen.getByText('usr_cr_01')).toBeInTheDocument();
    expect(screen.getByText('Control Room Operator')).toBeInTheDocument();
    expect(screen.getByText('GET /api/v1/gis/area/Siripuram/assets')).toBeInTheDocument();
    expect(screen.getByText('Permitted by PolicyEngine')).toBeInTheDocument();
    expect(screen.getAllByText('9 ms').length).toBeGreaterThanOrEqual(1);
    // Concatenated flat narrative paragraph must be replaced cleanly
    expect(container.textContent).not.toContain('Classification: PERMIT_SUCCESS (policy=PERMIT, status=SUCCESS).');
  });
});
