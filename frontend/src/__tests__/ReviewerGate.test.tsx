import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { LoginPage } from '../components/LoginPage';
import { api } from '../services/api';

describe('Hosted Reviewer Access Code Gate', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    api.logout();
  });

  it('displays reviewer access code input in gated mode and passes entered code on sign-in', async () => {
    const mockFetch = vi.fn().mockImplementation((url: string, options?: any) => {
      if (url.includes('/api/v1/auth/session-mode')) {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              app_env: 'production',
              demo_auth_enabled: false,
              reviewer_gate_enabled: true,
              requires_access_code: true,
            }),
        });
      }
      if (url.includes('/api/v1/auth/reviewer-session')) {
        const body = JSON.parse(options.body);
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              access_token: 'reviewer-jwt-token',
              token_type: 'bearer',
              expires_in: 3600,
              profile: {
                profile_id: body.profile_id,
                display_name: 'Control Room Operator',
                role: 'control_room',
                division_scope: 'ALL',
                description: 'Control Room',
              },
            }),
        });
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });
    global.fetch = mockFetch;

    const onAuth = vi.fn().mockImplementation(async (key, code) => {
      await api.switchDemoProfile(key, code);
    });

    render(<LoginPage onBackToLanding={() => {}} onAuthenticateProfile={onAuth} />);

    const codeInput = await screen.findByLabelText(/Programme Reviewer Access Code/i);
    expect(codeInput).toBeInTheDocument();

    const btn = screen.getByRole('button', { name: /Continue as Control Room Operator/i });
    fireEvent.click(btn);
    expect(await screen.findByText(/Please enter the Programme Reviewer Access Code/i)).toBeInTheDocument();
    expect(onAuth).not.toHaveBeenCalled();

    fireEvent.change(codeInput, { target: { value: 'TechBharat-Eval-2026!' } });
    fireEvent.click(btn);

    await waitFor(() => {
      expect(onAuth).toHaveBeenCalledWith('control_room_operator', 'TechBharat-Eval-2026!');
    });

    const revCall = mockFetch.mock.calls.find((c) => c[0].includes('/api/v1/auth/reviewer-session'));
    expect(revCall).toBeTruthy();
    expect(JSON.parse(revCall![1].body)).toEqual({
      profile_id: 'control_room_operator',
      access_code: 'TechBharat-Eval-2026!',
    });
  });
});
