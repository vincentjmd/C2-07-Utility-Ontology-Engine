import React from 'react';

export type KpiTone = 'indigo' | 'emerald' | 'amber' | 'rose' | 'sky' | 'violet' | 'slate';

const TONE_CLASSES: Record<KpiTone, { iconBg: string; iconText: string; valueText: string; badge: string }> = {
  indigo: {
    iconBg: 'bg-brand-50 border-brand-200',
    iconText: 'text-brand-600',
    valueText: 'text-[#172630]',
    badge: 'bg-brand-50 text-brand-700 border-brand-200',
  },
  violet: {
    iconBg: 'bg-accent-50 border-accent-200',
    iconText: 'text-accent-600',
    valueText: 'text-[#172630]',
    badge: 'bg-accent-50 text-accent-600 border-accent-200',
  },
  emerald: {
    iconBg: 'bg-emerald-50 border-emerald-100',
    iconText: 'text-emerald-600',
    valueText: 'text-emerald-700',
    badge: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  },
  amber: {
    iconBg: 'bg-amber-50 border-amber-100',
    iconText: 'text-amber-600',
    valueText: 'text-amber-700',
    badge: 'bg-amber-50 text-amber-800 border-amber-200',
  },
  rose: {
    iconBg: 'bg-rose-50 border-rose-100',
    iconText: 'text-rose-600',
    valueText: 'text-rose-700',
    badge: 'bg-rose-50 text-rose-700 border-rose-200',
  },
  sky: {
    iconBg: 'bg-sky-50 border-sky-100',
    iconText: 'text-sky-600',
    valueText: 'text-sky-700',
    badge: 'bg-sky-50 text-sky-700 border-sky-200',
  },
  slate: {
    iconBg: 'bg-slate-100 border-[#d7e1e7]',
    iconText: 'text-[#60717d]',
    valueText: 'text-[#172630]',
    badge: 'bg-slate-100 text-[#172630] border-[#d7e1e7]',
  },
};

export interface KpiCardProps {
  label: string;
  value: string | number;
  subtitle?: string;
  badge?: string;
  icon?: React.ReactNode;
  tone?: KpiTone;
  onClick?: () => void;
  testId?: string;
  className?: string;
}

export const KpiCard: React.FC<KpiCardProps> = ({
  label,
  value,
  subtitle,
  badge,
  icon,
  tone = 'indigo',
  onClick,
  testId,
  className = '',
}) => {
  const styles = TONE_CLASSES[tone];
  const interactive = Boolean(onClick);

  return (
    <div
      data-testid={testId}
      onClick={onClick}
      role={interactive ? 'button' : undefined}
      tabIndex={interactive ? 0 : undefined}
      onKeyDown={
        interactive
          ? (e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onClick?.();
              }
            }
          : undefined
      }
      className={`min-w-0 bg-white border border-slate-200/90 rounded-2xl p-5 shadow-sm flex flex-col justify-between transition-all ${
        interactive ? 'cursor-pointer hover:border-indigo-300 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-indigo-500/30' : ''
      } ${className}`}
    >
      <div className="flex items-start justify-between gap-3 min-w-0">
        <span className="min-w-0 break-words text-[11px] font-semibold uppercase tracking-wider text-slate-500 leading-snug">
          {label}
        </span>
        {icon && (
          <div className={`w-9 h-9 rounded-xl border flex items-center justify-center shrink-0 ${styles.iconBg} ${styles.iconText}`}>
            {icon}
          </div>
        )}
      </div>

      <div className="mt-3 flex items-baseline justify-between gap-2">
        <span className={`text-2xl sm:text-3xl font-bold tracking-tight tabular-nums ${styles.valueText}`}>
          {typeof value === 'number' ? value.toLocaleString() : value}
        </span>
        {badge && (
          <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${styles.badge}`}>
            {badge}
          </span>
        )}
      </div>

      {subtitle && (
        <p className="mt-2 text-xs text-slate-500 leading-snug">
          {subtitle}
        </p>
      )}
    </div>
  );
};
