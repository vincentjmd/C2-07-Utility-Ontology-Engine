import React from 'react';
import {
  LayoutDashboard,
  Radio,
  Layers,
  FileCheck2,
  Activity,
  MapPin,
  Wrench,
  Search,
  Users,
  ShieldAlert,
  Database,
} from 'lucide-react';

export interface NavItemConfig {
  id: string;
  label: string;
  badge?: string;
  group: string;
  icon: React.ReactNode;
}

export function getNavItemsForRole(role: string): NavItemConfig[] {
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

export function groupNavItems(items: NavItemConfig[]): Array<{ group: string; items: NavItemConfig[] }> {
  const groups: Array<{ group: string; items: NavItemConfig[] }> = [];
  for (const item of items) {
    const existing = groups.find((g) => g.group === item.group);
    if (existing) {
      existing.items.push(item);
    } else {
      groups.push({ group: item.group, items: [item] });
    }
  }
  return groups;
}
