import React from 'react';

interface PageHeaderProps {
  title: string;
  description?: string;
  icon?: React.ReactNode;
  badges?: React.ReactNode;
  actions?: React.ReactNode;
}

export const PageHeader: React.FC<PageHeaderProps> = ({
  title,
  description,
  icon,
  badges,
  actions,
}) => (
  <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4 pb-3 border-b border-[#d7e1e7]">
    <div className="flex items-start gap-3.5 min-w-0">
      {icon && (
        <div className="w-10 h-10 rounded-xl bg-white border border-[#c8d6df] shadow-2xs flex items-center justify-center text-brand-600 shrink-0">
          {icon}
        </div>
      )}
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="hidden sm:inline-block w-1 h-5 rounded-full bg-brand-600 shrink-0" />
          <h2 className="text-xl sm:text-2xl font-bold tracking-tight text-[#172630]">
            {title}
          </h2>
          {badges}
        </div>
        {description && (
          <p className="text-sm text-[#475864] mt-1 leading-relaxed max-w-4xl">
            {description}
          </p>
        )}
      </div>
    </div>

    {actions && (
      <div className="flex flex-wrap items-center gap-2.5 shrink-0">
        {actions}
      </div>
    )}
  </div>
);
