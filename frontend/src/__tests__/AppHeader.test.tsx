import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { AppHeader } from '../components/AppHeader';
import { AuthSession } from '../types/auth';

const mockSession: AuthSession = {
  token: 'mock-jwt-token',
  user_id: 'usr-control-01',
  user_role: 'control_room',
  division_scope: 'ALL',
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  profileKey: 'control_room_operator',
};

describe('AppHeader Component', () => {
  it('renders synthetic data disclaimer banner', () => {
    render(
      <AppHeader
        session={mockSession}
        activeTab="console"
        onTabChange={vi.fn()}
        onProfileChange={vi.fn()}
        isOnline={true}
        switchingProfile={false}
      />
    );

    expect(
      screen.getByText(/DEMO ENVIRONMENT — SYNTHETIC DATA/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Simulated Session Active/i)).toBeInTheDocument();
  });

  it('renders navigation tabs and triggers onTabChange', () => {
    const handleTabChange = vi.fn();
    render(
      <AppHeader
        session={mockSession}
        activeTab="console"
        onTabChange={handleTabChange}
        onProfileChange={vi.fn()}
        isOnline={true}
        switchingProfile={false}
      />
    );

    const dashboardTab = screen.getByRole('button', { name: /Grid Dashboard/i });
    fireEvent.click(dashboardTab);
    expect(handleTabChange).toHaveBeenCalledWith('dashboard');

    const topologyTab = screen.getByRole('button', { name: /Topology Explorer/i });
    fireEvent.click(topologyTab);
    expect(handleTabChange).toHaveBeenCalledWith('topology');

    const auditTab = screen.getByRole('button', { name: /Governance & Audit Trace/i });
    fireEvent.click(auditTab);
    expect(handleTabChange).toHaveBeenCalledWith('audit');
  });

  it('opens profile switcher dropdown and triggers onProfileChange', () => {
    const handleProfileChange = vi.fn();
    render(
      <AppHeader
        session={mockSession}
        activeTab="console"
        onTabChange={vi.fn()}
        onProfileChange={handleProfileChange}
        isOnline={true}
        switchingProfile={false}
      />
    );

    // Click profile dropdown toggle
    const dropdownBtn = screen.getByText(/Control Room Operator/i).closest('button')!;
    fireEvent.click(dropdownBtn);

    // Profile options should be visible
    expect(screen.getByText(/Customer Service Agent/i)).toBeInTheDocument();
    expect(screen.getByText(/Compliance Auditor/i)).toBeInTheDocument();

    // Click compliance auditor
    fireEvent.click(screen.getByText(/Compliance Auditor/i).closest('button')!);
    expect(handleProfileChange).toHaveBeenCalledWith('compliance_auditor');
  });

  it('displays active online status indicator', () => {
    render(
      <AppHeader
        session={mockSession}
        activeTab="console"
        onTabChange={vi.fn()}
        onProfileChange={vi.fn()}
        isOnline={true}
        switchingProfile={false}
      />
    );

    expect(screen.getByText(/API: ONLINE/i)).toBeInTheDocument();
  });

  it('displays offline status indicator when isOnline is false', () => {
    render(
      <AppHeader
        session={mockSession}
        activeTab="console"
        onTabChange={vi.fn()}
        onProfileChange={vi.fn()}
        isOnline={false}
        switchingProfile={false}
      />
    );

    expect(screen.getByText(/API: OFFLINE/i)).toBeInTheDocument();
  });

  it('closes profile dropdown when clicking the transparent backdrop', () => {
    render(
      <AppHeader
        session={mockSession}
        activeTab="console"
        onTabChange={vi.fn()}
        onProfileChange={vi.fn()}
        isOnline={true}
        switchingProfile={false}
      />
    );

    // Open dropdown
    const dropdownBtn = screen.getByText(/Control Room Operator/i).closest('button')!;
    fireEvent.click(dropdownBtn);
    expect(screen.getByRole('menu')).toBeInTheDocument();

    // Click backdrop
    const backdrop = screen.getByTestId('profile-dropdown-backdrop');
    expect(backdrop).toBeInTheDocument();
    fireEvent.click(backdrop);

    // Dropdown menu should be closed
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('keeps navigation bar and Sign Out control rendered in non-hidden wrapping containers for smaller desktop widths', () => {
    render(
      <AppHeader
        session={mockSession}
        activeTab="console"
        onTabChange={vi.fn()}
        onProfileChange={vi.fn()}
        onLogout={vi.fn()}
        isOnline={true}
        switchingProfile={false}
      />
    );

    const nav = screen.getByRole('navigation');
    expect(nav.className).toContain('flex-wrap');
    expect(nav.className).not.toContain('hidden');

    const signOutBtn = screen.getByRole('button', { name: /Sign Out/i });
    expect(signOutBtn).toBeInTheDocument();
    expect(signOutBtn.className).toContain('shrink-0');
    expect(signOutBtn.className).toContain('whitespace-nowrap');
  });

  it('organizes Control Room features into grouped horizontal top navigation with active aria-current indicator', () => {
    render(
      <AppHeader
        session={mockSession}
        activeTab="audit"
        onTabChange={vi.fn()}
        onProfileChange={vi.fn()}
        isOnline={true}
        switchingProfile={false}
      />
    );

    expect(screen.getByText('Operations')).toBeInTheDocument();
    expect(screen.getByText('Network')).toBeInTheDocument();
    expect(screen.getAllByText('Compliance').length).toBeGreaterThanOrEqual(1);

    const auditTab = screen.getByRole('button', { name: /Governance & Audit Trace/i });
    expect(auditTab).toHaveAttribute('aria-current', 'page');
  });
});
