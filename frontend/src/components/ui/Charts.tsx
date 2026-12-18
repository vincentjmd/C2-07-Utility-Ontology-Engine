import React from 'react';

export interface DonutSegment {
  label: string;
  value: number;
  color: string;
}

interface DonutChartProps {
  segments: DonutSegment[];
  centerLabel?: string;
  centerValue?: string | number;
  size?: number;
}

export const DonutChart: React.FC<DonutChartProps> = ({
  segments,
  centerLabel = 'TOTAL',
  centerValue,
  size = 156,
}) => {
  const total = segments.reduce((acc, s) => acc + Math.max(0, s.value), 0);
  const displayTotal = centerValue !== undefined ? centerValue : total.toLocaleString();
  const radius = 56;
  const strokeWidth = 18;
  const circumference = 2 * Math.PI * radius;

  let cumulativeOffset = 0;

  return (
    <div className="flex flex-col items-center gap-4">
      <div className="relative flex items-center justify-center" style={{ width: size, height: size }}>
        <svg viewBox="0 0 148 148" className="w-full h-full -rotate-90">
          <circle
            cx="74"
            cy="74"
            r={radius}
            fill="transparent"
            stroke="#e2e8f0"
            strokeWidth={strokeWidth}
          />
          {total > 0 &&
            segments.map((seg, idx) => {
              const val = Math.max(0, seg.value);
              if (val === 0) return null;
              const dashLen = (val / total) * circumference;
              const dashOffset = -cumulativeOffset;
              cumulativeOffset += dashLen;
              return (
                <circle
                  key={`${seg.label}-${idx}`}
                  cx="74"
                  cy="74"
                  r={radius}
                  fill="transparent"
                  stroke={seg.color}
                  strokeWidth={strokeWidth}
                  strokeDasharray={`${dashLen} ${circumference - dashLen}`}
                  strokeDashoffset={dashOffset}
                  strokeLinecap="butt"
                />
              );
            })}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center pointer-events-none">
          <span className="text-2xl font-bold text-slate-900 tabular-nums leading-none">
            {displayTotal}
          </span>
          <span className="text-[10px] font-semibold uppercase tracking-widest text-slate-500 mt-1">
            {centerLabel}
          </span>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1.5 text-xs">
        {segments.map((seg, idx) => (
          <div key={`${seg.label}-leg-${idx}`} className="flex items-center gap-1.5">
            <span
              className="w-2.5 h-2.5 rounded-full shrink-0"
              style={{ backgroundColor: seg.color }}
            />
            <span className="text-slate-600 font-medium">
              {seg.label} <strong className="text-slate-900 tabular-nums">({seg.value.toLocaleString()})</strong>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

interface HorizontalBarItem {
  label: string;
  value: number;
  colorClass?: string;
  secondaryValue?: number;
  secondaryColorClass?: string;
  meta?: string;
}

export const HorizontalBarChart: React.FC<{
  items: HorizontalBarItem[];
  emptyMessage?: string;
}> = ({ items, emptyMessage = 'No data available' }) => {
  if (!items || items.length === 0) {
    return <p className="text-xs text-slate-500 italic py-4 text-center">{emptyMessage}</p>;
  }
  const maxTotal = Math.max(
    ...items.map((item) => item.value + (item.secondaryValue ?? 0)),
    1
  );

  return (
    <div className="space-y-3">
      {items.map((item, idx) => {
        const primaryPct = Math.round((item.value / maxTotal) * 100);
        const secondaryPct = item.secondaryValue
          ? Math.round((item.secondaryValue / maxTotal) * 100)
          : 0;
        return (
          <div key={`${item.label}-${idx}`} className="space-y-1.5">
            <div className="flex items-center justify-between text-xs gap-2">
              <span className="font-semibold text-slate-800 truncate">{item.label}</span>
              <span className="text-slate-600 font-mono tabular-nums shrink-0">
                {item.meta || item.value.toLocaleString()}
              </span>
            </div>
            <div className="h-2.5 w-full bg-slate-100 rounded-full overflow-hidden flex">
              <div
                className={`h-full transition-all ${item.colorClass || 'bg-brand-600'}`}
                style={{ width: `${Math.max(item.value > 0 ? 3 : 0, primaryPct)}%` }}
              />
              {item.secondaryValue !== undefined && item.secondaryValue > 0 && (
                <div
                  className={`h-full transition-all ${item.secondaryColorClass || 'bg-emerald-500'}`}
                  style={{ width: `${Math.max(3, secondaryPct)}%` }}
                />
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
};
