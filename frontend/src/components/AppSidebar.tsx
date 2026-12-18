import React from 'react';
import {
  Zap,
  Radio,
  LayoutDashboard,
  Layers,
  FileCheck2,
  Activity,
  MapPin,
  Wrench,
  Search,
  Users,
  ShieldAlert,
  Database,
  ChevronLeft,
  ChevronRight,
  X,
} from 'lucide-react';
import { AuthSession, DEMO_PROFILES } from '../types/auth';

export interface SidebarNavItem {
  id: string;
  label: string;
  badge?: string;
  group: string;
  icon: React.ReactNode;
}

export function getNavItemsForRole(role: string): SidebarNavItem[] {
  if (role === 'control_room') {
    return [
      { id: 'dashboard', label: 'Grid Dashboard', badge: 'KPI', group: 'Operations', icon: <LayoutDashboard className="w-4 h-4 shrink-0" /> },
      { id: 'console', label: 'Operational Console', badge: 'GIS', group: 'Operations', icon: <Radio className="w-4 h-4 shrink-0" /> },
      { id: 'topology', label: 'Topology Explorer', badge: 'GRID', group: 'Network', icon: <Layers className="w-4 h-4 shrink-0" /> },
      { id: 'audit', label: 'Governance & Audit Trace', badge: 'LOG', group: 'Compliance', icon: <FileCheck2 className="w-4 h-4 shrink-0" /> },
    ];
  }
  if (role === 'field_engineer') {
    return [
      { id: 'overview', label: 'Field Overview', badge: 'HOME', group: 'Field Operations', icon: <Activity className="w-4 h-4 shrink-0" /> },
      { id: 'gis', label: 'Local GIS', badge: 'MAP', group: 'Field Operations', icon: <MapPin className="w-4 h-4 shrink-0" /> },
      { id: 'topology', label: 'Asset Topology', badge: 'GRID', group: 'Engineering', icon: <Layers className="w-4 h-4 shrink-0" /> },
      { id: 'workorders', label: 'Work Orders (Read-Only)', badge: 'WFM', group: 'Engineering', icon: <Wrench className="w-4 h-4 shrink-0" /> },
    ];
  }
  if (role === 'customer_service') {
    return [
      { id: 'lookup', label: 'Customer Lookup', badge: 'CARE', group: 'Customer Care', icon: <Search className="w-4 h-4 shrink-0" /> },
      { id: 'complaints', label: 'Complaint History', badge: 'CIS', group: 'Customer Care', icon: <FileCheck2 className="w-4 h-4 shrink-0" /> },
      { id: 'connections', label: 'Consumer Directory', badge: '12K', group: 'Directory & Supply', icon: <Users className="w-4 h-4 shrink-0" /> },
      { id: 'supplypath', label: 'Supply Path', badge: 'SAFE', group: 'Directory & Supply', icon: <Layers className="w-4 h-4 shrink-0" /> },
    ];
  }
  return [
    { id: 'audit_log', label: 'Audit Overview', badge: 'TRAIL', group: 'Audit & Risk', icon: <FileCheck2 className="w-4 h-4 shrink-0" /> },
    { id: 'governance', label: 'Access Governance', badge: 'RBAC', group: 'Audit & Risk', icon: <ShieldAlert className="w-4 h-4 shrink-0" /> },
    { id: 'provenance', label: 'Data Provenance', badge: 'SCHEMA', group: 'Lineage', icon: <Database className="w-4 h-4 shrink-0" /> },
  ];
}

interface AppSidebarProps {
  session: AuthSession | null;
  activeTab: string;
  onTabChange: (tab: any) => void;
  onLogout?: () => void;
  isCollapsed: boolean;
  onToggleCollapse: () => void;
  isMobileOpen: boolean;
  onCloseMobile: () => void;
}

export const AppSidebar: React.FC<AppSidebarProps> = ({
  session,
  activeTab,
  onTabChange,
  onLogout: _onLogout,
  isCollapsed,
  onToggleCollapse,
  isMobileOpen,
  onCloseMobile,
}) => {
  const role = session?.user_role || 'control_room';
  const currentProfile =
    DEMO_PROFILES.find((p) => p.key === session?.profileKey) || DEMO_PROFILES[0];
  const items = getNavItemsForRole(role);
  const groups = Array.from(new Set(items.map((item) => item.group)));

  const initials = currentProfile.label
    .split(/\s+/)
    .filter((w) => /[A-Za-z]/.test(w))
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join('');

  const sidebarBody = (collapsed: boolean, mobile: boolean) => (
    <div
      className={`h-full flex flex-col bg-gradient-to-b from-[#14232d] via-[#101d26] to-[#0d1820] text-slate-100 border-r border-[#1f3442] select-none ${
        collapsed && !mobile ? 'w-[76px]' : 'w-[244px] 2xl:w-[256px]'
      } transition-all duration-200 shrink-0`}
    >
      {/* Brand Identity */}
      <div className={`px-4 py-4 flex items-center justify-between border-b border-white/10 ${collapsed && !mobile ? 'justify-center px-2' : ''}`}>
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-brand-600 to-accent-500 flex items-center justify-center shadow-lg shadow-black/30 border border-white/15 shrink-0">
            <Zap className="w-5 h-5 text-white" />
          </div>
          {(!collapsed || mobile) && (
            <div className="min-w-0">
              <div className="font-bold text-sm tracking-tight text-white truncate">
                Utility Ontology
              </div>
              <div className="text-[10px] font-semibold uppercase tracking-widest text-accent-400 truncate">
                C2-07 Grid Portal
              </div>
            </div>
          )}
        </div>

        {mobile ? (
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
            className="p-1.5 rounded-lg text-slate-300 hover:text-white hover:bg-white/10"
          >
            <X className="w-4 h-4" />
          </button>
        ) : (
          <button
            type="button"
            data-testid="sidebar-collapse-btn"
            onClick={onToggleCollapse}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            className={`p-1.5 rounded-lg text-slate-300/80 hover:text-white hover:bg-white/10 transition-colors ${
              collapsed ? 'hidden' : ''
            }`}
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
        )}
      </div>

      {collapsed && !mobile && (
        <div className="px-2 pt-2 flex justify-center">
          <button
            type="button"
            data-testid="sidebar-expand-btn"
            onClick={onToggleCollapse}
            aria-label="Expand sidebar"
            title="Expand navigation"
            className="w-10 h-8 rounded-lg text-slate-300 hover:text-white hover:bg-white/10 flex items-center justify-center transition-colors"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Navigation Groups */}
      <nav
        aria-label="Primary Workspace Navigation"
        className="flex-1 overflow-y-auto dark-scrollbar px-3 py-4 space-y-5"
      >
        {groups.map((group) => (
          <div key={group} className="space-y-1">
            {(!collapsed || mobile) && (
              <div className="px-3 pb-1 text-[10px] font-bold uppercase tracking-widest text-slate-400">
                {group}
              </div>
            )}
            {items
              .filter((item) => item.group === group)
              .map((item) => {
                const active = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      onTabChange(item.id);
                      if (mobile) onCloseMobile();
                    }}
                    title={collapsed && !mobile ? item.label : undefined}
                    className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-xs font-semibold transition-all ${
                      collapsed && !mobile ? 'justify-center px-2' : 'justify-between'
                    } ${
                      active
                        ? 'bg-gradient-to-r from-brand-600 to-brand-700 text-white shadow-md shadow-black/30 border border-accent-400/30'
                        : 'text-slate-200/85 hover:text-white hover:bg-white/10 border border-transparent'
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className={active ? 'text-accent-200' : 'text-accent-400'}>
                        {item.icon}
                      </span>
                      {(!collapsed || mobile) && (
                        <span className="text-left leading-snug">{item.label}</span>
                      )}
                    </div>
                    {(!collapsed || mobile) && item.badge && (
                      <span
                        className={`px-1.5 py-0.5 rounded text-[9px] font-mono font-bold tracking-wider shrink-0 ${
                          active
                            ? 'bg-white/20 text-white'
                            : 'bg-white/10 text-slate-300'
                        }`}
                      >
                        {item.badge}
                      </span>
                    )}
                  </button>
                );
              })}
          </div>
        ))}
      </nav>

      {/* Footer Persona Identity Summary (Profile switcher & Sign Out live in top bar) */}
      <div className="p-3 border-t border-white/10 bg-black/20">
        <div className={`flex items-center gap-2.5 ${collapsed && !mobile ? 'justify-center' : ''}`}>
          <div className="w-8 h-8 rounded-full bg-gradient-to-tr from-brand-600 to-accent-500 flex items-center justify-center text-xs font-bold text-white shrink-0 border border-white/20">
            {initials || 'OP'}
          </div>
          {(!collapsed || mobile) && (
            <div className="min-w-0">
              <div className="text-xs font-semibold text-white truncate">
                Verified Portal Session
              </div>
              <div className="text-[10px] font-mono text-accent-400/90 truncate">
                {`Scope: ${session?.division_scope || 'ALL'}`}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop persistent left rail */}
      <aside data-testid="app-sidebar" className="hidden lg:flex h-full shrink-0">
        {sidebarBody(isCollapsed, false)}
      </aside>

      {/* Mobile slide-over drawer */}
      {isMobileOpen && (
        <div className="fixed inset-0 z-[1500] flex lg:hidden">
          <div
            data-testid="mobile-sidebar-backdrop"
            className="fixed inset-0 bg-slate-950/50 backdrop-blur-[1px]"
            onClick={onCloseMobile}
          />
          <aside className="relative z-10 h-full shadow-2xl">
            {sidebarBody(false, true)}
          </aside>
        </div>
      )}
    </>
  );
};
