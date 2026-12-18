import React from 'react';
import { ShieldAlert, LogOut, Lock } from 'lucide-react';
import { AuthSession } from '../../types/auth';

interface UnauthorizedViewProps {
  session: AuthSession;
  targetPath: string;
  onNavigateAuthorized: () => void;
  onLogout: () => void;
}

export const UnauthorizedView: React.FC<UnauthorizedViewProps> = ({
  session,
  targetPath,
  onNavigateAuthorized,
  onLogout,
}) => {
  return (
    <div className="min-h-[75vh] flex items-center justify-center p-6 bg-[#f4f6fb]">
      <div className="max-w-lg w-full bg-white border border-rose-200 rounded-2xl p-8 shadow-xl text-center">
        <div className="w-16 h-16 rounded-2xl bg-rose-50 border border-rose-200 text-rose-600 flex items-center justify-center mx-auto mb-6 shadow-xs">
          <ShieldAlert className="w-8 h-8" />
        </div>

        <span className="inline-block bg-rose-50 text-rose-700 border border-rose-200 px-3 py-1 rounded-full text-xs font-mono font-bold uppercase tracking-wider mb-3">
          HTTP 403 · Access Restricted
        </span>

        <h2 className="text-2xl font-bold text-slate-900 mb-3">Unauthorized Workspace Boundary</h2>

        <p className="text-sm text-slate-600 leading-relaxed mb-6">
          You are authenticated as <strong className="text-slate-900">{session.user_id}</strong> with role{' '}
          <span className="font-mono text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-full border border-indigo-200">
            {session.user_role}
          </span>{' '}
          and division scope{' '}
          <span className="font-mono text-teal-700 bg-teal-50 px-2 py-0.5 rounded-full border border-teal-200">
            {session.division_scope}
          </span>
          .
        </p>

        <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 text-xs text-left mb-6 font-mono text-slate-600 space-y-1">
          <div className="flex items-center gap-2 text-rose-700 font-semibold">
            <Lock className="w-3.5 h-3.5" />
            <span>Policy Decision: DENY</span>
          </div>
          <div>Requested Route: {targetPath}</div>
          <div>Enforcement: Fail-Closed Role & Division Boundary</div>
        </div>

        <div className="flex flex-col sm:flex-row items-center justify-center gap-3">
          <button
            onClick={onNavigateAuthorized}
            className="w-full sm:w-auto flex items-center justify-center gap-2 bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-xs px-5 py-2.5 rounded-xl transition-all shadow-sm"
          >
            <span>Return to Authorized Workspace</span>
          </button>
          <button
            onClick={onLogout}
            className="w-full sm:w-auto flex items-center justify-center gap-2 bg-white hover:bg-slate-50 text-slate-700 font-semibold text-xs px-5 py-2.5 rounded-xl border border-slate-200 transition-all"
          >
            <LogOut className="w-3.5 h-3.5 text-slate-500" />
            <span>Switch Persona</span>
          </button>
        </div>
      </div>
    </div>
  );
};
