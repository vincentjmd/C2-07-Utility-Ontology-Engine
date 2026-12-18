import React from 'react';
import { Database, ShieldCheck, CheckCircle2, Clock, Server, AlertCircle } from 'lucide-react';
import { ProvenanceSourcesResponse } from '../types/dashboard';

interface SourceHealthPanelProps {
  sourcesData: ProvenanceSourcesResponse | null;
  isLoading: boolean;
  onRefresh?: () => void;
  selectedSchema?: string | null;
  onSelectSchema?: (schemaName: string | null) => void;
  onAskAiSchema?: (schemaName: string) => void;
}

export const SourceHealthPanel: React.FC<SourceHealthPanelProps> = ({
  sourcesData,
  isLoading,
  onRefresh,
  selectedSchema,
  onSelectSchema,
  onAskAiSchema,
}) => {
  if (isLoading && !sourcesData) {
    return (
      <div className="bg-white border border-slate-200 rounded-2xl p-6 flex items-center justify-center shadow-sm">
        <div className="flex items-center gap-2 text-slate-500 text-xs font-medium">
          <Database className="w-4 h-4 animate-spin text-brand-600" />
          <span>Polling logical database schema health...</span>
        </div>
      </div>
    );
  }

  if (!sourcesData) {
    return (
      <div className="bg-white border border-rose-200 rounded-2xl p-4 text-xs text-rose-700 flex items-center gap-2 shadow-sm">
        <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
        <span>Unable to reach PostgreSQL source health endpoint.</span>
      </div>
    );
  }

  return (
    <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-sm flex flex-col gap-4">
      {/* Header & Status */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-100">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-brand-50 border border-brand-200 flex items-center justify-center text-brand-600">
            <Server className="w-4 h-4" />
          </div>
          <h3 className="font-bold text-sm text-[#172630]">
            PostgreSQL Data Tier & Logical Schema Health
          </h3>
        </div>
        <div className="flex items-center gap-2">
          <span className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-emerald-50 border border-emerald-200 text-emerald-700">
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
            <span>Database Connected (PostgreSQL 16)</span>
          </span>
          {onRefresh && (
            <button
              onClick={onRefresh}
              disabled={isLoading}
              className="text-xs font-medium text-slate-700 hover:text-slate-900 px-3 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 transition-colors"
            >
              Refresh
            </button>
          )}
        </div>
      </div>

      {/* Truthful Architecture Notice */}
      <div className="bg-sky-50 border border-sky-200 rounded-xl p-3 text-xs text-sky-900 flex items-start gap-2.5">
        <ShieldCheck className="w-4 h-4 text-sky-600 shrink-0 mt-0.5" />
        <div>
          <span className="font-semibold text-sky-950">Truthful System Architecture Disclosure: </span>
          <span className="text-sky-900">{sourcesData.system_architecture_disclosure}</span>
        </div>
      </div>

      {/* Schemas Grid (Auto-responsive so cards never crush in 3-pane layout) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-5 gap-3">
        {sourcesData.schemas.map((schema) => {
          const isSelected = Boolean(
            selectedSchema && selectedSchema.toLowerCase() === schema.schema_name.toLowerCase()
          );
          return (
            <div
              key={schema.schema_name}
              onClick={() => onSelectSchema?.(isSelected ? null : schema.schema_name)}
              data-schema-name={schema.schema_name}
              data-selected={isSelected ? 'true' : 'false'}
              className={`border rounded-xl p-3.5 flex flex-col justify-between transition-all ${
                onSelectSchema ? 'cursor-pointer' : ''
              } ${
                isSelected
                  ? 'bg-brand-50/70 border-brand-500 ring-1 ring-brand-400 shadow-xs'
                  : 'bg-slate-50/80 border-[#d7e1e7] hover:border-brand-300 hover:bg-white'
              }`}
            >
              <div>
                <div className="flex items-center justify-between mb-1.5 gap-1">
                  <span className="font-mono text-xs text-brand-700 font-bold uppercase truncate">
                    {schema.schema_name}
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[9px] font-bold border shrink-0 ${
                      isSelected
                        ? 'bg-brand-100 text-brand-800 border-brand-300'
                        : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                    }`}
                  >
                    {isSelected ? 'INSPECTED' : schema.status}
                  </span>
                </div>
                <p className="text-xs font-semibold text-slate-800 leading-snug min-h-[2rem]" title={schema.display_name}>
                  {schema.display_name}
                </p>
              </div>

              <div className="mt-3 pt-2.5 border-t border-slate-200/80 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px] text-slate-600">
                <div>
                  <span>Records: </span>
                  <strong className="text-slate-900 font-mono">{schema.total_records.toLocaleString()}</strong>
                </div>
                <div>
                  <span>Tables: </span>
                  <strong className="text-slate-900 font-mono">{schema.table_count}</strong>
                </div>
              </div>

              {schema.last_source_update && (
                <div className="mt-2 flex items-center justify-between gap-1 text-[10px] text-slate-500">
                  <div className="flex items-center gap-1 min-w-0">
                    <Clock className="w-3 h-3 shrink-0 text-slate-400" />
                    <span className="truncate" title={`Last updated: ${schema.last_source_update}`}>
                      {new Date(schema.last_source_update).toLocaleTimeString([], {
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </span>
                  </div>
                  {onAskAiSchema && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onAskAiSchema(schema.schema_name);
                      }}
                      className="px-2 py-0.5 rounded-lg bg-white hover:bg-brand-600 text-brand-700 hover:text-white border border-brand-200 text-[10px] font-semibold shrink-0 transition-colors"
                    >
                      Ask AI
                    </button>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
