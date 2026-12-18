import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StructuredResultView } from '../components/StructuredResultView';
import { DemoProfile } from '../types/auth';
import { GatewayQueryResponse } from '../types/gateway';

const csProfile: DemoProfile = {
  key: 'customer_service_agent',
  label: 'Customer Service Agent',
  role: 'customer_service',
  division_scope: 'ALL',
  description: 'Consumer directory and outage support',
  badgeColor: 'bg-teal-50 text-teal-700 border-teal-200',
};

describe('StructuredResultView Consumer Directory Supply Filter Badge', () => {
  it('displays No Active Upstream Outage applied filter badge for negated outage results', () => {
    const resp: GatewayQueryResponse = {
      request_id: 'req-neg-1',
      query: 'Can you show me the consumers where no outage is detected?',
      resolved_intent: 'search_consumer_directory',
      policy_decision: 'PERMIT',
      execution_time_ms: 42,
      grounded: true,
      explanation:
        "Consumer Directory matched 8,760 account(s) in scope 'ALL' [supply_status=NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED] (8,760 connected, 0 pending pole allocation, 8,760 with no active upstream outage detected).",
      raw_tool_data: {
        division_scope: 'ALL',
        supply_status_filter: 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED',
        total_matching: 8760,
        items: [
          {
            customer_id: 'CONS-VSP-0000002',
            division_id: 'VISAKHAPATNAM-CENTRAL',
            locality: 'Siripuram',
            connection_status: 'CONNECTED',
            supply_status: 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED',
          },
        ],
      },
    };

    render(<StructuredResultView response={resp} currentProfile={csProfile} />);

    expect(screen.getByText(/Consumer Directory Results/)).toBeTruthy();
    expect(screen.getByText('8,760 total matched')).toBeTruthy();
    expect(screen.getByText('Applied filter:')).toBeTruthy();
    expect(screen.getByText('No Active Upstream Outage')).toBeTruthy();
    expect(screen.queryByText('Upstream Outage Detected')).toBeNull();
  });

  it('displays Upstream Outage Detected applied filter badge for positive outage results', () => {
    const resp: GatewayQueryResponse = {
      request_id: 'req-pos-1',
      query: 'Show consumers with an active upstream outage.',
      resolved_intent: 'search_consumer_directory',
      policy_decision: 'PERMIT',
      execution_time_ms: 40,
      grounded: true,
      explanation:
        "Consumer Directory matched 3,240 account(s) in scope 'ALL' [supply_status=UPSTREAM_OUTAGE_DETECTED] (3,240 connected, 0 pending pole allocation, 3,240 with active upstream outage).",
      raw_tool_data: {
        division_scope: 'ALL',
        supply_status_filter: 'UPSTREAM_OUTAGE_DETECTED',
        total_matching: 3240,
        items: [
          {
            customer_id: 'CONS-VSP-0000003',
            division_id: 'VISAKHAPATNAM-CENTRAL',
            locality: 'Siripuram',
            connection_status: 'CONNECTED',
            supply_status: 'UPSTREAM_OUTAGE_DETECTED',
          },
        ],
      },
    };

    render(<StructuredResultView response={resp} currentProfile={csProfile} />);

    expect(screen.getByText('3,240 total matched')).toBeTruthy();
    expect(screen.getByText('Upstream Outage Detected')).toBeTruthy();
  });
});
