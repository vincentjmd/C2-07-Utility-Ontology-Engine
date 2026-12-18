import React, { useEffect, useState } from 'react';
import {
  Radio,
  Cpu,
  Users,
  ShieldAlert,
  ArrowLeft,
  ChevronRight,
  Lock,
  KeyRound,
  Loader2,
  MapPin,
  AlertTriangle,
} from 'lucide-react';
import { DemoProfileKey } from '../types/auth';
import { api } from '../services/api';

interface LoginPageProps {
  onBackToLanding: () => void;
  onAuthenticateProfile: (profileKey: DemoProfileKey, accessCode?: string) => Promise<void>;
}

interface DemoIdentityOption {
  key: DemoProfileKey;
  title: string;
  role: string;
  scope: string;
  description: string;
  badgeClass: string;
  iconBg: string;
  icon: React.ReactNode;
  workspacesHint: string;
}

const DEMO_IDENTITIES: DemoIdentityOption[] = [
  {
    key: 'control_room_operator',
    title: 'Control Room Operator',
    role: 'control_room',
    scope: 'Circle-Wide (ALL Divisions)',
    description:
      'Full circle-wide situational awareness, 4-substation monitoring, city-wide GIS grid map, IEEE 1366 reliability KPIs, and multi-division outage tracking.',
    badgeClass: 'bg-brand-50 text-brand-700 border-brand-200',
    iconBg: 'bg-brand-50 border-brand-200',
    icon: <Radio className="w-5 h-5 text-brand-600" />,
    workspacesHint: 'Workspace: /app/control-room',
  },
  {
    key: 'field_engineer_north',
    title: 'Field Engineer — North',
    role: 'field_engineer',
    scope: 'VISAKHAPATNAM-NORTH',
    description:
      'Field operations and physical asset inspection for North division (Madhurawada & MVP Colony). Scoped to Substation SUB-VSP-002 and 90 North transformers.',
    badgeClass: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    iconBg: 'bg-emerald-50 border-emerald-100',
    icon: <Cpu className="w-5 h-5 text-emerald-600" />,
    workspacesHint: 'Workspace: /app/field-engineer',
  },
  {
    key: 'field_engineer_south',
    title: 'Field Engineer — South',
    role: 'field_engineer',
    scope: 'VISAKHAPATNAM-SOUTH',
    description:
      'Field operations and physical asset inspection for South division (Gajuwaka & Kurmannapalem). Scoped to Substations SUB-VSP-003/004 and 120 South transformers.',
    badgeClass: 'bg-teal-50 text-teal-700 border-teal-200',
    iconBg: 'bg-teal-50 border-teal-100',
    icon: <Cpu className="w-5 h-5 text-teal-600" />,
    workspacesHint: 'Workspace: /app/field-engineer',
  },
  {
    key: 'customer_service_agent',
    title: 'Customer Service Agent',
    role: 'customer_service',
    scope: 'Circle-Wide Consumer Scope (PII Minimized)',
    description:
      'Consumer billing inquiries, current outage verification, non-synthesized restoration ETA banners, and complaint history dockets across all 12,001 consumers.',
    badgeClass: 'bg-sky-50 text-sky-700 border-sky-200',
    iconBg: 'bg-sky-50 border-sky-100',
    icon: <Users className="w-5 h-5 text-sky-600" />,
    workspacesHint: 'Workspace: /app/customer-service',
  },
  {
    key: 'regulatory_auditor',
    title: 'Regulatory Auditor',
    role: 'auditor',
    scope: 'Governance & Audit Trail (Read-Only)',
    description:
      'Independent governance inspection of gateway query audit logs, child tool traces, PERMIT/DENY decisions, cross-system conflicts, and schema provenance.',
    badgeClass: 'bg-amber-50 text-amber-800 border-amber-200',
    iconBg: 'bg-amber-50 border-amber-100',
    icon: <ShieldAlert className="w-5 h-5 text-amber-600" />,
    workspacesHint: 'Workspace: /app/auditor',
  },
];

export const LoginPage: React.FC<LoginPageProps> = ({ onBackToLanding, onAuthenticateProfile }) => {
  const [selectedKey, setSelectedKey] = useState<DemoProfileKey | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [requiresAccessCode, setRequiresAccessCode] = useState(false);
  const [accessCode, setAccessCode] = useState('');

  useEffect(() => {
    let mounted = true;
    if (typeof api.getSessionMode === 'function') {
      api.getSessionMode().then((mode) => {
        if (mounted) {
          setRequiresAccessCode(Boolean(mode.requires_access_code));
        }
      });
    }
    return () => {
      mounted = false;
    };
  }, []);

  const handleSelectProfile = async (key: DemoProfileKey) => {
    if (requiresAccessCode && !accessCode.trim()) {
      setAuthError('Please enter the Programme Reviewer Access Code before signing in.');
      return;
    }
    setSelectedKey(key);
    setIsLoading(true);
    setAuthError(null);

    try {
      await onAuthenticateProfile(key, requiresAccessCode ? accessCode.trim() : undefined);
    } catch (err: any) {
      setAuthError(err.message || 'Authentication failed. Please verify the backend service.');
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#f1f5f7] text-[#172630] flex flex-col font-sans">
      {/* Top Header */}
      <header className="border-b border-[#d7e1e7] bg-white px-6 py-4 flex items-center justify-between shadow-xs">
        <button
          onClick={onBackToLanding}
          className="flex items-center gap-2 text-sm font-medium text-[#60717d] hover:text-[#172630] transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          <span>Back to Overview</span>
        </button>

        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-tr from-brand-600 to-accent-500 flex items-center justify-center text-white">
            <Cpu className="w-4 h-4" />
          </div>
          <span className="font-bold text-sm tracking-tight text-[#172630]">Utility Ontology Engine</span>
          <span className="text-[11px] font-mono text-brand-700 bg-brand-50 border border-brand-200 px-2.5 py-0.5 rounded-full">
            Gateway Auth
          </span>
        </div>

        <div className="w-24" />
      </header>

      {/* Main Container */}
      <main className="flex-1 max-w-6xl mx-auto w-full px-6 py-12 flex flex-col justify-center">
        <div className="text-center max-w-2xl mx-auto mb-10">
          <div className="inline-flex items-center gap-2 bg-white border border-[#d7e1e7] px-3.5 py-1.5 rounded-full text-xs font-semibold text-brand-700 mb-4 shadow-xs">
            <Lock className="w-3.5 h-3.5" />
            <span>Server-Authoritative JWT Authentication</span>
          </div>
          <h1 className="text-3xl sm:text-4xl font-extrabold text-slate-900 tracking-tight mb-3">
            Operational Gateway Sign In
          </h1>
          <p className="text-slate-600 text-sm leading-relaxed">
            Select an authorized simulated demonstration identity below. The backend deterministically validates the
            profile and issues a cryptographically signed HMAC-SHA256 JWT containing role and division scope claims.
          </p>
        </div>

        {/* Demo Notice Banner */}
        <div className="bg-amber-50 border border-amber-200 p-4 rounded-2xl mb-8 flex items-start gap-3 shadow-xs">
          <ShieldAlert className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div className="text-xs text-amber-950 leading-relaxed">
            <strong className="text-amber-900 font-semibold">Simulated Demonstration Access:</strong> This portal
            models five distinct operational personas for evaluation. In production environments, corporate SSO (SAML
            2.0 / OpenID Connect) or utility identity providers govern access. Tokens are signed by the server; the
            client cannot forge trusted claims.
          </div>
        </div>

        {requiresAccessCode && (
          <div className="bg-white border border-brand-200 p-4 rounded-2xl mb-6 shadow-xs">
            <label
              htmlFor="reviewer-access-code"
              className="flex items-center gap-2 text-xs font-semibold text-[#172630] mb-2"
            >
              <KeyRound className="w-4 h-4 text-brand-600" />
              <span>Programme Reviewer Access Code (Required in Hosted Evaluation Mode)</span>
            </label>
            <input
              id="reviewer-access-code"
              type="password"
              value={accessCode}
              onChange={(e) => setAccessCode(e.target.value)}
              placeholder="Enter evaluator access code before selecting a persona"
              autoComplete="off"
              className="w-full sm:max-w-md px-3.5 py-2 text-sm border border-[#d7e1e7] rounded-xl focus:outline-none focus:ring-2 focus:ring-brand-500 bg-[#f8fafb]"
            />
          </div>
        )}

        {authError && (
          <div className="bg-rose-50 border border-rose-200 p-4 rounded-2xl mb-6 text-xs text-rose-800 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
            <span>{authError}</span>
          </div>
        )}

        {/* The 5 Profile Cards */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5 mb-10">
          {DEMO_IDENTITIES.map((identity) => {
            const isThisLoading = isLoading && selectedKey === identity.key;

            return (
              <div
                key={identity.key}
                className="bg-white border border-[#d7e1e7] hover:border-brand-300 rounded-2xl p-6 flex flex-col justify-between transition-all shadow-sm hover:shadow-md group"
              >
                <div>
                  <div className="flex items-center justify-between mb-4">
                    <div className={`w-11 h-11 rounded-xl border flex items-center justify-center ${identity.iconBg}`}>
                      {identity.icon}
                    </div>
                    <span className={`text-[11px] font-mono font-semibold px-2.5 py-0.5 rounded-full border ${identity.badgeClass}`}>
                      {identity.role}
                    </span>
                  </div>

                  <h3 className="font-bold text-base text-[#172630] group-hover:text-brand-700 transition-colors mb-1.5">
                    {identity.title}
                  </h3>

                  <div className="flex items-center gap-1.5 text-xs font-mono text-slate-500 mb-3">
                    <MapPin className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                    <span className="truncate">{identity.scope}</span>
                  </div>

                  <p className="text-xs text-slate-600 leading-relaxed mb-5">{identity.description}</p>
                </div>

                <div className="pt-4 border-t border-slate-100">
                  <div className="text-[11px] font-mono text-slate-400 mb-2.5">{identity.workspacesHint}</div>
                  <button
                    disabled={isLoading}
                    onClick={() => handleSelectProfile(identity.key)}
                    className="w-full flex items-center justify-center gap-2 bg-brand-600 hover:bg-brand-700 disabled:bg-slate-200 disabled:text-slate-400 text-white font-semibold text-xs py-2.5 px-4 rounded-xl transition-all shadow-xs disabled:cursor-not-allowed"
                  >
                    {isThisLoading ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin text-white" />
                        <span>Issuing JWT Session...</span>
                      </>
                    ) : (
                      <>
                        <span>
                          Continue as{' '}
                          {identity.key === 'field_engineer_north'
                            ? 'North Field Engineer'
                            : identity.key === 'field_engineer_south'
                            ? 'South Field Engineer'
                            : identity.title}
                        </span>
                        <ChevronRight className="w-4 h-4" />
                      </>
                    )}
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {/* Security Disclosures */}
        <div className="text-center text-xs text-slate-500 max-w-xl mx-auto">
          Phase 1 Read-Only: All authenticated profiles enforce least-privilege parameterized SQL. Zero write
          operations, breaker operations, or database modifications permitted.
        </div>
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-200 bg-white py-5 text-center text-xs text-slate-500">
        C2-07 Utility Ontology Engine · TechBharat AI CoE Cohort #2 · Server-Authoritative Gateway Auth
      </footer>
    </div>
  );
};
