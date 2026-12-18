import React, { useEffect, useMemo, useState } from 'react';
import {
  ShieldAlert,
  Zap,
  ChevronDown,
  UserCheck,
  Building2,
  MapPin,
  RefreshCw,
  LogOut,
  MessageSquare,
  Menu,
  X,
} from 'lucide-react';
import { AuthSession, DEMO_PROFILES, DemoProfileKey } from '../types/auth';
import { getNavItemsForRole, groupNavItems } from './navigation';

interface AppHeaderProps {
  session: AuthSession | null;
  activeTab: any;
  onTabChange: (tab: any) => void;
  onProfileChange?: (key: DemoProfileKey) => void;
  onLogout?: () => void;
  isOnline: boolean;
  switchingProfile?: boolean;
  isAssistantOpen?: boolean;
  onToggleAssistant?: () => void;
  hasInlineAssistant?: boolean;
  hideNavTabs?: boolean;
  activeFeatureLabel?: string;
  onOpenMobileNav?: () => void;
}

export const AppHeader: React.FC<AppHeaderProps> = ({
  session,
  activeTab,
  onTabChange,
  onProfileChange,
  onLogout,
  isOnline,
  switchingProfile = false,
  isAssistantOpen = false,
  onToggleAssistant,
  hasInlineAssistant: _hasInlineAssistant = false,
  hideNavTabs = false,
  activeFeatureLabel,
  onOpenMobileNav,
}) => {
  const [profileDropdownOpen, setProfileDropdownOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState(() => {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return window.matchMedia('(max-width: 767px)').matches;
    }
    return false;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(max-width: 767px)');
    const onChange = (e: MediaQueryListEvent) => {
      setIsMobileViewport(e.matches);
      if (!e.matches) setMobileNavOpen(false);
    };
    setIsMobileViewport(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    if (!profileDropdownOpen && !mobileNavOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setProfileDropdownOpen(false);
        setMobileNavOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [profileDropdownOpen, mobileNavOpen]);

  const currentProfile =
    DEMO_PROFILES.find((p) => p.key === session?.profileKey) || DEMO_PROFILES[0];

  const role = session?.user_role || 'control_room';
  const navItems = useMemo(() => getNavItemsForRole(role), [role]);
  const groupedNav = useMemo(() => groupNavItems(navItems), [navItems]);
  const activeNavItem = navItems.find((item) => item.id === activeTab) || navItems[0];

  return (
    <header className="bg-white border-b border-[#d7e1e7] text-[#172630] flex flex-col sticky top-0 z-[1100] shadow-xs shrink-0">
      {/* Synthetic Data and Simulated Identity Disclosure Banner */}
      <div className="bg-amber-50 border-b border-amber-200/90 px-3 sm:px-5 py-1.5 text-xs text-amber-950 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <ShieldAlert className="w-3.5 h-3.5 text-amber-600 shrink-0" />
          <span className="font-medium tracking-wide truncate">
            DEMO ENVIRONMENT — SYNTHETIC DATA: Assets, consumers, and GIS coordinates are synthetic demonstration fixtures.
            No live APEPDCL grid data is accessed.
          </span>
        </div>
        <div className="flex items-center gap-2.5 shrink-0">
          <span className="bg-amber-100 text-amber-900 border border-amber-300 px-2 py-0.5 rounded-md text-[10px] font-bold uppercase tracking-wider whitespace-nowrap">
            Simulated Session Active
          </span>
          <div className="flex items-center gap-1.5 whitespace-nowrap">
            <span
              className={`w-2 h-2 rounded-full ${
                isOnline ? 'bg-emerald-500 animate-pulse' : 'bg-rose-500'
              }`}
            />
            <span className="text-[11px] font-mono font-semibold text-[#172630]">
              API: {isOnline ? 'ONLINE' : 'OFFLINE'}
            </span>
          </div>
        </div>
      </div>

      {/* Row 1: Graphite/Navy Engineering Application Bar */}
      <div className="bg-gradient-to-r from-[#14232d] via-[#111f28] to-[#0d1820] text-slate-100 border-b border-[#223745] px-3 sm:px-5 py-2.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-2 min-w-0">
        {/* Left: Brand Identity + Mobile Menu Trigger */}
        <div className="flex items-center gap-2.5 min-w-0">
          {!hideNavTabs && (
            <button
              type="button"
              onClick={() => {
                if (onOpenMobileNav) onOpenMobileNav();
                setMobileNavOpen((prev) => !prev);
              }}
              aria-label="Toggle navigation menu"
              aria-expanded={mobileNavOpen}
              aria-controls="c207-primary-nav"
              data-testid="mobile-nav-toggle"
              className="md:hidden p-2 rounded-lg border border-[#2a4252] bg-[#192c38] text-slate-100 hover:bg-[#213847] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-400 shrink-0"
            >
              {mobileNavOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
            </button>
          )}

          <div className="w-9 h-9 rounded-lg bg-gradient-to-tr from-brand-600 to-accent-500 flex items-center justify-center border border-accent-400/40 shadow-sm shrink-0">
            <Zap className="w-4 h-4 text-white" />
          </div>

          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="font-bold text-sm sm:text-base tracking-tight text-white truncate">
                Utility Ontology Engine
              </h1>
              <span className="px-2 py-0.5 rounded-md bg-[#182d39] border border-accent-500/40 text-accent-300 font-mono text-[10px] font-bold uppercase tracking-wider whitespace-nowrap">
                C2-07 Grid Portal
              </span>
            </div>
            <div className="hidden sm:flex items-center gap-1.5 text-[11px] text-slate-300 font-mono mt-0.5 truncate">
              <span className="text-accent-400">{activeNavItem?.group || 'Operations'}</span>
              <span className="text-slate-500">/</span>
              <span className="text-slate-200 truncate">
                {activeFeatureLabel || activeNavItem?.label || 'Workspace'}
              </span>
            </div>
          </div>
        </div>

        {/* Right Controls: Verified Claims, AI Assistant Toggle, Profile Switcher, Sign Out */}
        <div className="flex flex-wrap items-center justify-end gap-2 min-w-0 max-w-full ml-auto">
          {/* Verified Session Claims Pill */}
          <div className="hidden xl:flex items-center gap-2 bg-[#182b36] border border-[#2a4353] px-2.5 py-1.5 rounded-lg text-xs shrink-0">
            <div className="flex items-center gap-1.5 text-slate-100">
              <UserCheck className="w-3.5 h-3.5 text-accent-400 shrink-0" />
              <span className="font-mono text-[11px] font-medium max-w-[130px] truncate">
                {session?.user_id || 'usr_init'}
              </span>
            </div>
            <div className="h-3.5 w-px bg-[#2d4858]" />
            <div className="flex items-center gap-1.5">
              <span className="text-[10px] uppercase font-bold text-slate-400">Role:</span>
              <span className="px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold bg-brand-600/25 text-accent-200 border border-brand-500/40 whitespace-nowrap">
                {session?.user_role}
              </span>
            </div>
            <div className="h-3.5 w-px bg-[#2d4858]" />
            <div className="flex items-center gap-1 text-slate-200 whitespace-nowrap">
              <MapPin className="w-3.5 h-3.5 text-accent-400 shrink-0" />
              <span className="text-[11px] font-mono font-medium">
                {session?.division_scope}
              </span>
            </div>
          </div>

          {onToggleAssistant && (
            <button
              type="button"
              data-testid="toggle-assistant-btn"
              onClick={onToggleAssistant}
              aria-pressed={isAssistantOpen}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap transition-colors border shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-400 ${
                isAssistantOpen
                  ? 'bg-[#193340] border-accent-400 text-accent-200 hover:bg-[#1f3e4d]'
                  : 'bg-brand-600 hover:bg-brand-700 border-brand-500 text-white shadow-xs'
              }`}
              title={
                isAssistantOpen
                  ? 'Collapse Grid AI Assistant drawer'
                  : 'Open Grid AI Assistant drawer'
              }
            >
              <MessageSquare className="w-3.5 h-3.5 shrink-0" />
              <span>{isAssistantOpen ? 'Hide AI' : 'AI Assistant'}</span>
            </button>
          )}

          {/* Profile Switcher Dropdown */}
          {onProfileChange && (
            <div className="relative shrink-0">
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={profileDropdownOpen}
                onClick={() => setProfileDropdownOpen((prev) => !prev)}
                disabled={switchingProfile}
                className="flex items-center gap-1.5 bg-[#192b36] hover:bg-[#203644] border border-[#2c4656] text-slate-100 px-2.5 sm:px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors disabled:opacity-50 max-w-[140px] sm:max-w-[215px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-400"
              >
                <Building2 className="w-3.5 h-3.5 text-accent-400 shrink-0" />
                <span className="truncate">{currentProfile.label}</span>
                {switchingProfile ? (
                  <RefreshCw className="w-3 h-3 text-slate-300 animate-spin shrink-0" />
                ) : (
                  <ChevronDown className="w-3 h-3 text-slate-300 shrink-0" />
                )}
              </button>

              {profileDropdownOpen && (
                <>
                  <div
                    data-testid="profile-dropdown-backdrop"
                    className="fixed inset-0 z-[1150]"
                    onClick={() => setProfileDropdownOpen(false)}
                  />
                  <div
                    className="absolute right-0 mt-2 w-72 bg-white border border-[#d7e1e7] rounded-xl shadow-xl z-[1200] p-1.5 text-[#172630]"
                    role="menu"
                  >
                    <div className="px-3 py-2 text-[11px] font-semibold text-[#4e606c] border-b border-slate-100">
                      Switch Simulated Demo Profile
                    </div>
                    <div className="py-1 space-y-1">
                      {DEMO_PROFILES.map((profile) => (
                        <button
                          key={profile.key}
                          type="button"
                          role="menuitem"
                          onClick={(e) => {
                            e.stopPropagation();
                            onProfileChange(profile.key);
                            setProfileDropdownOpen(false);
                          }}
                          className={`w-full text-left px-3 py-2 rounded-lg transition-all flex flex-col gap-0.5 ${
                            session?.profileKey === profile.key
                              ? 'bg-brand-50 border border-brand-200'
                              : 'hover:bg-slate-50 border border-transparent'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-xs text-[#172630]">
                              {profile.label}
                            </span>
                            <span
                              className={`text-[10px] px-2 py-0.5 rounded-md font-mono border ${profile.badgeColor}`}
                            >
                              {profile.role}
                            </span>
                          </div>
                          <div className="text-[11px] text-[#4e606c] flex items-center gap-1">
                            <MapPin className="w-3 h-3 text-[#60717d]" />
                            <span>Scope: {profile.division_scope}</span>
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </div>
          )}

          {/* Sign Out Button */}
          {onLogout && (
            <button
              type="button"
              onClick={onLogout}
              title="Sign out and return to public portal"
              className="flex items-center gap-1.5 bg-[#192b36] hover:bg-rose-500/20 border border-[#2c4656] hover:border-rose-400/60 text-slate-100 hover:text-rose-100 px-2.5 sm:px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap shrink-0 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
            >
              <LogOut className="w-3.5 h-3.5 shrink-0" />
              <span className="hidden md:inline">Sign Out</span>
            </button>
          )}
        </div>
      </div>

      {/* Row 2: Horizontal Grouped Feature Navigation */}
      {!hideNavTabs && (
        <div className="bg-[#f8fbfc] border-b border-[#d7e1e7] px-3 sm:px-5">
          {/* Mobile Compact Context Bar (<768px) */}
          {isMobileViewport && (
            <div className="py-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0 text-xs">
                <span className="px-2 py-0.5 rounded bg-brand-50 text-brand-700 border border-brand-200 font-mono text-[10px] font-bold uppercase shrink-0">
                  {activeNavItem?.group}
                </span>
                <span className="font-semibold text-[#172630] truncate">
                  {activeNavItem?.label}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setMobileNavOpen((prev) => !prev)}
                className="px-2.5 py-1 rounded-lg bg-white border border-[#d7e1e7] text-xs font-semibold text-brand-700 shrink-0"
              >
                {mobileNavOpen ? 'Hide Views' : 'All Views'}
              </button>
            </div>
          )}

          {(!isMobileViewport || mobileNavOpen) && (
            <nav
              id="c207-primary-nav"
              aria-label="Primary Workspace Navigation"
              className="flex flex-wrap items-stretch gap-x-4 gap-y-1 py-1 min-w-0"
            >
              {groupedNav.map((groupBlock, gIdx) => (
                <div
                  key={groupBlock.group}
                  className={`flex flex-wrap items-center gap-1 py-0.5 ${
                    gIdx < groupedNav.length - 1
                      ? 'md:pr-4 md:border-r md:border-[#d7e1e7]'
                      : ''
                  }`}
                >
                  <span className="text-[10px] font-mono font-bold uppercase tracking-wider text-[#526470] mr-1.5 select-none">
                    {groupBlock.group}
                  </span>

                  <div className="flex flex-wrap items-center gap-1">
                    {groupBlock.items.map((item) => {
                      const isActive = activeTab === item.id;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          aria-current={isActive ? 'page' : undefined}
                          onClick={() => {
                            onTabChange(item.id);
                            setMobileNavOpen(false);
                          }}
                          className={`relative flex items-center gap-1.5 px-3 py-1.5 rounded-t-lg text-xs font-semibold whitespace-nowrap transition-colors border-b-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 ${
                            isActive
                              ? 'border-brand-600 text-brand-700 bg-white shadow-2xs'
                              : 'border-transparent text-[#495b67] hover:text-[#172630] hover:bg-white/80 hover:border-[#b9cad4]'
                          }`}
                        >
                          <span className={isActive ? 'text-brand-600' : 'text-[#60717d]'}>
                            {item.icon}
                          </span>
                          <span>{item.label}</span>
                          {item.badge && (
                            <span
                              className={`text-[9px] font-mono font-bold px-1.5 py-0.2 rounded border ${
                                isActive
                                  ? 'bg-brand-50 text-brand-700 border-brand-200'
                                  : 'bg-slate-100 text-[#526470] border-[#d7e1e7]'
                              }`}
                            >
                              {item.badge}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </nav>
          )}
        </div>
      )}
    </header>
  );
};
