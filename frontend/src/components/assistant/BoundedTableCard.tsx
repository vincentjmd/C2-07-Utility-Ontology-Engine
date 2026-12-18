import React, { useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';

interface BoundedTableCardProps {
  title: string;
  count: number;
  icon?: React.ReactNode;
  headerActions?: React.ReactNode;
  initialLimit?: number;
  children: (limit: number) => React.ReactNode;
  emptyMessage?: string;
}

export const BoundedTableCard: React.FC<BoundedTableCardProps> = ({
  title,
  count,
  icon,
  headerActions,
  initialLimit = 6,
  children,
  emptyMessage = 'No matching records found.',
}) => {
  const [expanded, setExpanded] = useState(false);
  const activeLimit = expanded ? count : Math.min(initialLimit, count);

  return (
    <div className="bg-slate-50 border border-slate-200 rounded-2xl p-3.5 space-y-2.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
        <div className="flex items-center gap-1.5 font-bold text-slate-900 uppercase tracking-wider text-[11px]">
          {icon}
          <span>
            {title} ({count})
          </span>
        </div>
        {headerActions && <div className="flex items-center gap-2">{headerActions}</div>}
      </div>

      {count === 0 ? (
        <div className="bg-white border border-slate-200 rounded-xl p-3 text-slate-500 text-xs italic">
          {emptyMessage}
        </div>
      ) : (
        <>
          <div className="overflow-x-auto max-h-64 overflow-y-auto bg-white border border-slate-200 rounded-xl">
            {children(activeLimit)}
          </div>

          {count > initialLimit && (
            <div className="flex items-center justify-between text-[11px] text-slate-500 pt-0.5">
              <span>
                Showing {Math.min(activeLimit, count)} of {count} records
              </span>
              <button
                type="button"
                onClick={() => setExpanded((prev) => !prev)}
                className="inline-flex items-center gap-1 font-semibold text-brand-600 hover:text-brand-700"
              >
                {expanded ? (
                  <>
                    <ChevronUp className="w-3.5 h-3.5" />
                    <span>Show compact ({initialLimit})</span>
                  </>
                ) : (
                  <>
                    <ChevronDown className="w-3.5 h-3.5" />
                    <span>Show all {count}</span>
                  </>
                )}
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
};
