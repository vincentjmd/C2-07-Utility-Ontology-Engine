import { describe, it, expect, vi, beforeEach } from 'vitest';
import { api } from '../services/api';

describe('Identity Switching and Token Lifecycle', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('obtains new token, notifies subscribers, and updates authorization header', async () => {
    const mockControlToken = 'jwt-control-room-token-111';
    const mockFetch = vi.fn().mockImplementation((url: string, options?: any) => {
      if (url.includes('/api/v1/auth/demo-session')) {
        const body = JSON.parse(options.body);
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              access_token: body.profile_id === 'control_room_operator' ? mockControlToken : 'jwt-north-token-222',
              token_type: 'bearer',
              expires_in: 3600,
              profile: {
                profile_id: body.profile_id,
                display_name: 'Test Profile',
                role: body.profile_id === 'control_room_operator' ? 'control_room' : 'field_engineer',
                division_scope: body.profile_id === 'control_room_operator' ? 'ALL' : 'VISAKHAPATNAM-NORTH',
                description: 'Test',
              },
            }),
        });
      }
      if (url.includes('/api/v1/gateway/query')) {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              request_id: 'req-test',
              user_query: 'test query',
              policy_decision: 'PERMIT',
              explanation: 'OK',
              execution_time_ms: 10,
            }),
        });
      }
      return Promise.reject(new Error(`Unhandled URL: ${url}`));
    });

    global.fetch = mockFetch;

    // 1. Subscribe to session change
    const sessionChanges: any[] = [];
    const unsubscribe = api.subscribeSession((s) => sessionChanges.push(s));

    // 2. Switch to Control Room Operator
    const session1 = await api.switchDemoProfile('control_room_operator');
    expect(session1.token).toBe(mockControlToken);
    expect(session1.user_role).toBe('control_room');
    expect(session1.division_scope).toBe('ALL');
    expect(sessionChanges.length).toBe(1);

    // 3. Verify in-flight and subsequent API calls send Control Room token
    await api.queryGateway('Status check');
    const gatewayCall1 = mockFetch.mock.calls.find((call) => call[0].includes('/api/v1/gateway/query'));
    expect(gatewayCall1[1].headers['Authorization']).toBe(`Bearer ${mockControlToken}`);

    // 4. Switch to Field Engineer (North)
    const session2 = await api.switchDemoProfile('field_engineer_north');
    expect(session2.token).toBe('jwt-north-token-222');
    expect(session2.user_role).toBe('field_engineer');
    expect(session2.division_scope).toBe('VISAKHAPATNAM-NORTH');
    expect(sessionChanges.length).toBe(2);

    // 5. Verify subsequent call immediately uses North token (old token is NEVER reused)
    mockFetch.mockClear();
    await api.queryGateway('North check');
    const gatewayCall2 = mockFetch.mock.calls.find((call) => call[0].includes('/api/v1/gateway/query'));
    expect(gatewayCall2[1].headers['Authorization']).toBe('Bearer jwt-north-token-222');
    expect(gatewayCall2[1].headers['Authorization']).not.toBe(`Bearer ${mockControlToken}`);

    unsubscribe();
  });

  it('handles authentication failure gracefully without corrupting session', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 400,
      json: () => Promise.resolve({ detail: 'Invalid profile_id' }),
    });

    await expect(api.switchDemoProfile('invalid_profile' as any)).rejects.toThrow(
      'Invalid profile_id'
    );
  });

  it('checks API health status via GET /health probe', async () => {
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ status: 'healthy', service: 'utility-ontology-engine' }),
    });

    const isHealthy = await api.checkHealth();
    expect(isHealthy).toBe(true);

    global.fetch = vi.fn().mockRejectedValueOnce(new Error('Network error'));
    const isUnhealthy = await api.checkHealth();
    expect(isUnhealthy).toBe(false);
  });
});
