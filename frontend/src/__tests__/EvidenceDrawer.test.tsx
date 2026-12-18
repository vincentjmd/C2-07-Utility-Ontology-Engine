import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { EvidenceDrawer } from '../components/EvidenceDrawer';
import { GatewayQueryResponse } from '../types/gateway';

describe('EvidenceDrawer Component', () => {
  const mockResponse: GatewayQueryResponse = {
    request_id: 'req-evidence-test-001',
    user_query: 'Trace upstream hierarchy for CONS-VSP-0000001',
    resolved_intent: 'get_consumer_hierarchy',
    policy_decision: 'PERMIT',
    explanation: 'Upstream hierarchy traced successfully.',
    execution_time_ms: 38,
    raw_tool_data: {
      consumer_id: 'CONS-VSP-0000001',
      feeder_id: 'FDR-VSP-001',
      substation_id: 'SUB-VSP-001',
    },
    grounded_response: {
      explanation: 'Upstream hierarchy traced successfully.',
      evidence_summary: {
        tool_invoked: 'get_consumer_hierarchy',
        records_returned_count: 5,
        source_record_ids: ['CONS-VSP-0000001', 'SUB-VSP-001', 'FDR-VSP-001'],
      },
      is_grounded: true,
    },
  };

  it('renders nothing when isOpen is false', () => {
    const { container } = render(
      <EvidenceDrawer
        isOpen={false}
        onClose={vi.fn()}
        queryResponse={mockResponse}
        userRole="control_room"
      />
    );

    expect(container.firstChild).toBeNull();
  });

  it('renders drawer with provenance details when open', () => {
    const handleClose = vi.fn();
    render(
      <EvidenceDrawer
        isOpen={true}
        onClose={handleClose}
        queryResponse={mockResponse}
        userRole="control_room"
      />
    );

    expect(screen.getByText(/Source Evidence & Provenance/i)).toBeInTheDocument();
    expect(screen.getByText(/req-evid/i)).toBeInTheDocument();
    expect(screen.getByText(/get_consumer_hierarchy/i)).toBeInTheDocument();
    expect(screen.getByText(/38 ms/i)).toBeInTheDocument();
    expect(screen.getByText('PERMIT')).toBeInTheDocument();

    // Source record IDs
    expect(screen.getByText('CONS-VSP-0000001')).toBeInTheDocument();
    expect(screen.getByText('SUB-VSP-001')).toBeInTheDocument();

    // Close button triggers onClose
    const buttons = screen.getAllByRole('button');
    fireEvent.click(buttons[0]);
    expect(handleClose).toHaveBeenCalled();
  });

  it('renders role-based data minimization indicator for customer_service', () => {
    render(
      <EvidenceDrawer
        isOpen={true}
        onClose={vi.fn()}
        queryResponse={mockResponse}
        userRole="customer_service"
      />
    );

    expect(
      screen.getByText(/Customer Service minimization active/i)
    ).toBeInTheDocument();
  });

  it('renders synthetic data disclosure banner and provenance schemas', () => {
    render(
      <EvidenceDrawer
        isOpen={true}
        onClose={vi.fn()}
        queryResponse={mockResponse}
        userRole="control_room"
      />
    );

    expect(screen.getByText(/Synthetic Utility Data Environment:/i)).toBeInTheDocument();
    expect(screen.getByText(/No real customer Personally Identifiable Information/i)).toBeInTheDocument();
    expect(screen.getByText('network_gis')).toBeInTheDocument();
    expect(screen.getByText('oms')).toBeInTheDocument();
  });

  it('explains empty source records clearly without raw empty code structures', () => {
    const emptyResponse: GatewayQueryResponse = {
      ...mockResponse,
      policy_decision: 'DENY',
      overall_status: 'DENIED',
      grounded_response: {
        explanation: 'Division scope access violation.',
        evidence_summary: {
          tool_invoked: 'get_consumer_hierarchy',
          records_returned_count: 0,
          source_record_ids: [],
        },
        is_grounded: false,
      },
    };

    render(
      <EvidenceDrawer
        isOpen={true}
        onClose={vi.fn()}
        queryResponse={emptyResponse}
        userRole="field_engineer"
      />
    );

    expect(screen.getByText(/No underlying source records returned/i)).toBeInTheDocument();
    expect(
      screen.getByText(/blocked by gateway policy before database query execution/i)
    ).toBeInTheDocument();
  });

  it('keeps raw JSON collapsed by default and expands on click', () => {
    render(
      <EvidenceDrawer
        isOpen={true}
        onClose={vi.fn()}
        queryResponse={mockResponse}
        userRole="control_room"
      />
    );

    expect(screen.getByText(/Advanced Technical Details \(JSON Payload\)/i)).toBeInTheDocument();
    expect(screen.getByText('Expand')).toBeInTheDocument();

    // Click to expand
    fireEvent.click(screen.getByText(/Advanced Technical Details \(JSON Payload\)/i));
    expect(screen.getByText('Collapse')).toBeInTheDocument();
    expect(screen.getByText(/Raw unmodified payload from repository execution/i)).toBeInTheDocument();
  });

  it('renders control_room privilege description within synthetic read-only environment without live telemetry claims', () => {
    render(
      <EvidenceDrawer
        isOpen={true}
        onClose={vi.fn()}
        queryResponse={mockResponse}
        userRole="control_room"
      />
    );

    expect(
      screen.getByText(/System-wide grid visibility across all divisions within the synthetic, read-only demonstration environment/i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/operational telemetry projection/i)).not.toBeInTheDocument();
  });
});
