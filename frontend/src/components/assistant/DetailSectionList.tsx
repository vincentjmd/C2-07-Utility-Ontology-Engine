import React from 'react';

export interface DetailFieldRow {
  label: string;
  value: React.ReactNode;
  mono?: boolean;
  tone?: 'default' | 'brand' | 'success' | 'danger' | 'warning';
}

interface DetailSectionListProps {
  title?: string;
  badge?: React.ReactNode;
  icon?: React.ReactNode;
  rows: DetailFieldRow[];
  className?: string;
  testId?: string;
}

const VALUE_TONE_CLASS: Record<NonNullable<DetailFieldRow['tone']>, string> = {
  default: 'text-[#172630]',
  brand: 'text-brand-700 font-semibold',
  success: 'text-emerald-700 font-semibold',
  danger: 'text-rose-700 font-semibold',
  warning: 'text-amber-800 font-semibold',
};

export const DetailSectionList: React.FC<DetailSectionListProps> = ({
  title,
  badge,
  icon,
  rows,
  className = '',
  testId,
}) => {
  const validRows = rows.filter(
    (r) => r.value !== null && r.value !== undefined && r.value !== ''
  );
  if (validRows.length === 0) return null;

  return (
    <div
      data-testid={testId}
      className={`bg-white border border-[#d7e1e7] rounded-xl overflow-hidden ${className}`}
    >
      {(title || badge) && (
        <div className="px-3 py-2 bg-[#f7fafb] border-b border-[#e3ebf0] flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <span className="w-1 h-3.5 rounded-full bg-brand-600 shrink-0" />
            {icon && <span className="text-brand-600 shrink-0">{icon}</span>}
            {title && (
              <h5 className="text-[11px] font-bold uppercase tracking-wider text-[#172630] truncate">
                {title}
              </h5>
            )}
          </div>
          {badge && <div className="shrink-0">{badge}</div>}
        </div>
      )}

      <dl className="divide-y divide-slate-100">
        {validRows.map((row, idx) => (
          <div
            key={`${row.label}-${idx}`}
            className="px-3 py-2 flex flex-col sm:flex-row sm:items-baseline sm:gap-3 text-xs"
          >
            <dt className="text-[11px] font-semibold text-[#475864] sm:w-32 shrink-0">
              {row.label}:
            </dt>
            <dd
              className={`min-w-0 flex-1 break-words leading-snug ${
                row.mono ? 'font-mono text-[11px]' : 'font-sans text-xs'
              } ${VALUE_TONE_CLASS[row.tone || 'default']}`}
            >
              {row.value}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
};
