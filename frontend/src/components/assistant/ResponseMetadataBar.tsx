import React from 'react';
import { ShieldCheck, Database, Clock, KeyRound } from 'lucide-react';
import { EvidenceMetaModel, formatTimestampIST } from './responseAdapter';

interface ResponseMetadataBarProps {
  meta: EvidenceMetaModel;
  onSelectAuditLog?: (requestId: string) => void;
}

export const ResponseMetadataBar: React.FC<ResponseMetadataBarProps> = ({
  meta,
  onSelectAuditLog,
}) => {
  const formattedTs = formatTimestampIST(meta.retrievedAt);

  return (
    <div
      data-testid="response-evidence-metadata"
      className="bg-slate-50/90 border border-slate-200 rounded-xl px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11px]"
    >
      <span
        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-semibold border ${
          meta.grounded
            ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
            : 'bg-slate-100 text-slate-700 border-slate-200'
        }`}
      >
        <ShieldCheck className="w-3 h-3" />
        <span>
          {meta.grounded
            ? `Verified Facts${meta.recordsCount !== null ? ` (${meta.recordsCount} rec)` : ''}`
            : 'Policy Decision'}
        </span>
      </span>

      <span className="inline-flex items-center gap-1 text-slate-600 font-mono">
        <KeyRound className="w-3 h-3 text-slate-400" />
        <span
          className={
            meta.policyDecision === 'DENY'
              ? 'text-rose-700 font-bold'
              : 'text-emerald-700 font-semibold'
          }
        >
          {meta.policyDecision}
        </span>
        <span className="text-slate-300">·</span>
        <span
          className={
            meta.executionOutcome === 'FAILED'
              ? 'text-rose-700 font-bold'
              : meta.executionOutcome === 'DENIED'
              ? 'text-amber-800 font-bold'
              : 'text-sky-700 font-semibold'
          }
        >
          {meta.executionOutcome}
        </span>
      </span>

      <span className="inline-flex items-center gap-1 text-slate-600 font-mono">
        <Database className="w-3 h-3 text-slate-400" />
        <span>Scope: {meta.divisionScope}</span>
      </span>

      {meta.dataOrigin && (
        <span className="text-slate-500 font-mono text-[10px]">
          Source: {meta.dataOrigin}
        </span>
      )}

      {formattedTs && (
        <span className="inline-flex items-center gap-1 text-slate-500 font-mono text-[10px]">
          <Clock className="w-3 h-3 text-slate-400" />
          <span>{formattedTs}</span>
        </span>
      )}

      {meta.requestId && onSelectAuditLog && (
        <button
          type="button"
          onClick={() => onSelectAuditLog(meta.requestId!)}
          className="ml-auto text-[10px] font-mono text-brand-700 hover:text-brand-800 underline underline-offset-2"
        >
          Audit {meta.requestId.slice(0, 8)}
        </button>
      )}
    </div>
  );
};
