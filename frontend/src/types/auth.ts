export type DemoProfileKey =
  | 'control_room_operator'
  | 'customer_service_agent'
  | 'field_engineer_north'
  | 'field_engineer_south'
  | 'compliance_auditor'
  | 'regulatory_auditor';

export interface DemoProfileInfo {
  key: DemoProfileKey;
  label: string;
  role: string;
  division_scope: string;
  description: string;
  badgeColor: string;
}

export type DemoProfile = DemoProfileInfo;

export interface TokenClaims {
  sub: string;
  role: string;
  division_scope: string;
  exp: number;
  [key: string]: any;
}

export const DEMO_PROFILES: DemoProfileInfo[] = [
  {
    key: 'control_room_operator',
    label: 'Control Room Operator',
    role: 'control_room',
    division_scope: 'ALL',
    description: 'System-wide operational visibility, outage management & customer premises context.',
    badgeColor: 'bg-brand-50 text-brand-700 border-brand-200',
  },
  {
    key: 'customer_service_agent',
    label: 'Customer Service Agent',
    role: 'customer_service',
    division_scope: 'ALL',
    description: 'Consumer status & outage verification. Personal PII and engineering specs strictly minimized.',
    badgeColor: 'bg-sky-50 text-sky-700 border-sky-200',
  },
  {
    key: 'field_engineer_north',
    label: 'Field Engineer (North)',
    role: 'field_engineer',
    division_scope: 'VISAKHAPATNAM-NORTH',
    description: 'Technical grid topology, meter & phase data scoped to North division. Personal PII redacted.',
    badgeColor: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  },
  {
    key: 'field_engineer_south',
    label: 'Field Engineer (South)',
    role: 'field_engineer',
    division_scope: 'VISAKHAPATNAM-SOUTH',
    description: 'Technical grid topology, meter & phase data scoped to South division. Personal PII redacted.',
    badgeColor: 'bg-teal-50 text-teal-700 border-teal-200',
  },
  {
    key: 'compliance_auditor',
    label: 'Compliance Auditor',
    role: 'auditor',
    division_scope: 'ALL',
    description: 'Read-only access to audit logs, traces, evidence provenance, and operational records.',
    badgeColor: 'bg-amber-50 text-amber-800 border-amber-200',
  },
  {
    key: 'regulatory_auditor',
    label: 'Regulatory Auditor',
    role: 'auditor',
    division_scope: 'ALL',
    description: 'Read-only access to audit logs, traces, evidence provenance, and operational records.',
    badgeColor: 'bg-amber-50 text-amber-800 border-amber-200',
  },
];

export interface AuthSession {
  token: string;
  user_id: string;
  user_role: string;
  division_scope: string;
  expires_at: number;
  profileKey: DemoProfileKey;
}
