import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ConversationalPanel } from '../components/ConversationalPanel';
import { DEMO_PROFILES } from '../types/auth';
import { ChatMessage, GatewayQueryResponse } from '../types/gateway';

describe('ConversationalPanel Component', () => {
  const profile = DEMO_PROFILES[0]; // Control Room Operator

  it('renders initial welcome state and boundary notice when empty', () => {
    render(
      <ConversationalPanel
        currentProfile={profile}
        messages={[]}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText(/Visakhapatnam Power Grid Assistant/i)).toBeInTheDocument();
    expect(screen.getByText(/Operational Boundary Notice:/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Phase 1 operates strictly in read-only analysis mode/i)
    ).toBeInTheDocument();
  });

  it('renders quick query chips and populates input on click', () => {
    render(
      <ConversationalPanel
        currentProfile={profile}
        messages={[]}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={vi.fn()}
      />
    );

    const chip = screen.getByRole('button', { name: /Trace CONS-VSP-0000001/i });
    expect(chip).toBeInTheDocument();

    fireEvent.click(chip);
    const input = screen.getByPlaceholderText(/Ask a power grid operational question/i) as HTMLInputElement;
    expect(input.value).toBe('Trace upstream network path for consumer CONS-VSP-0000001');
  });

  it('renders grounded assistant message with tool badges and evidence button', () => {
    const handleInspectEvidence = vi.fn();
    const mockResponse: GatewayQueryResponse = {
      request_id: 'req-test-12345678-abcd',
      user_query: 'Trace upstream path',
      resolved_intent: 'get_consumer_hierarchy',
      policy_decision: 'PERMIT',
      explanation: 'Consumer CONS-VSP-0000001 is energized via DTS-VSP-001-01-010.',
      tools_used: ['get_consumer_hierarchy'],
      grounded: true,
      execution_time_ms: 42,
      evidence: {
        consumer: { consumer_id: 'CONS-VSP-0000001' },
        source_record_ids: ['CONS-VSP-0000001', 'DTS-VSP-001-01-010'],
      },
    };

    const messages: ChatMessage[] = [
      {
        id: 'msg-1',
        role: 'user',
        content: 'Trace upstream path',
        timestamp: new Date().toISOString(),
      },
      {
        id: 'msg-2',
        role: 'assistant',
        content: 'Consumer CONS-VSP-0000001 is energized via DTS-VSP-001-01-010.',
        timestamp: new Date().toISOString(),
        response: mockResponse,
      },
    ];

    render(
      <ConversationalPanel
        currentProfile={profile}
        messages={messages}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={handleInspectEvidence}
      />
    );

    expect(screen.getByText(/Consumer CONS-VSP-0000001 is energized/i)).toBeInTheDocument();
    expect(screen.getByText('get_consumer_hierarchy')).toBeInTheDocument();
    expect(screen.getByText(/Grounded Evidence/i)).toBeInTheDocument();

    const inspectBtn = screen.getByRole('button', { name: /Inspect Evidence/i });
    fireEvent.click(inspectBtn);
    expect(handleInspectEvidence).toHaveBeenCalledWith(mockResponse);
  });

  it('renders cross-system conflict alert banner when inconsistency is detected', () => {
    const mockResponse: GatewayQueryResponse = {
      request_id: 'req-conflict-999',
      user_query: 'Outage status for CONS-VSP-0000001',
      resolved_intent: 'get_consumer_outage_status',
      policy_decision: 'PERMIT',
      explanation: 'Conflicting state detected between OMS and WFM systems.',
      tools_used: ['get_consumer_outage_status'],
      grounded: true,
      execution_time_ms: 55,
      detected_conflicts: [
        {
          type: 'OMS_WFM_STATUS_CONFLICT',
          description: 'OMS indicates outage is RESTORED but WFM crew work-order is ON_SITE (REPAIRING)',
        },
      ],
      evidence: {
        data: {
          has_active_outage: true,
          estimated_restoration: null,
        },
      },
    };

    const messages: ChatMessage[] = [
      {
        id: 'msg-1',
        role: 'assistant',
        content: 'Conflicting state detected.',
        timestamp: new Date().toISOString(),
        response: mockResponse,
      },
    ];

    render(
      <ConversationalPanel
        currentProfile={profile}
        messages={messages}
        isLoading={false}
        onSendMessage={vi.fn()}
        onInspectEvidence={vi.fn()}
      />
    );

    expect(screen.getByText(/Cross-System Inconsistency Detected/i)).toBeInTheDocument();
    expect(screen.getByText(/OMS_WFM_STATUS_CONFLICT/i)).toBeInTheDocument();
    expect(
      screen.getByText(/In compliance with safety standards, estimated restoration times are never synthesized/i)
    ).toBeInTheDocument();
  });
});
