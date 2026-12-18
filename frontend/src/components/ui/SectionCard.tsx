import React from 'react';

interface SectionCardProps {
  title?: string;
  subtitle?: string;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  noPadding?: boolean;
  className?: string;
  testId?: string;
}

export const SectionCard: React.FC<SectionCardProps> = ({
  title,
  subtitle,
  icon,
  actions,
  children,
  footer,
  noPadding = false,
  className = '',
  testId,
}) => (
  <section
    data-testid={testId}
    className={`bg-white border border-[#d7e1e7] rounded-xl shadow-2xs overflow-hidden ${className}`}
  >
    {(title || actions) && (
      <div className="px-5 py-3.5 border-b border-[#e3ebf0] flex flex-wrap items-center justify-between gap-3 bg-[#fcfdfe]">
        <div className="flex items-center gap-2.5 min-w-0">
          {icon && (
            <div className="w-8 h-8 rounded-lg bg-brand-50 border border-brand-200 flex items-center justify-center text-brand-600 shrink-0">
              {icon}
            </div>
          )}
          <div className="min-w-0">
            {title && (
              <h3 className="text-sm sm:text-base font-bold text-[#172630] tracking-tight leading-snug">
                {title}
              </h3>
            )}
            {subtitle && (
              <p className="text-xs text-[#4e606c] mt-0.5 leading-snug">
                {subtitle}
              </p>
            )}
          </div>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2 min-w-0 max-w-full">{actions}</div>}
      </div>
    )}

    <div className={noPadding ? '' : 'p-5'}>{children}</div>

    {footer && (
      <div className="px-5 py-3 border-t border-slate-100 bg-slate-50/70">
        {footer}
      </div>
    )}
  </section>
);
