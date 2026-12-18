import React from 'react';
import { AlertTriangle, Info } from 'lucide-react';

interface MarkdownTextProps {
  content: string;
  variant?: 'light' | 'dark';
  className?: string;
}

/**
 * Render inline Markdown (**bold**, *italic*, _italic_, `code`, [label](url))
 * without leaving raw markdown delimiters or breaking snake_case identifiers.
 */
function renderInlineTokens(
  text: string,
  variant: 'light' | 'dark',
  keyPrefix: string
): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRegex =
    /(`[^`]+`|\[[^\]]+\]\([^)]+\)|\*\*[^*\n]+\*\*|__[^_\n]+__|(?<![A-Za-z0-9*])\*[^*\n]+\*(?![A-Za-z0-9*])|(?<![A-Za-z0-9_])_[^_\n]+_(?![A-Za-z0-9_]))/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-${idx++}`;

    if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(
        <code
          key={key}
          className={
            variant === 'dark'
              ? 'px-1.5 py-0.5 rounded bg-white/15 font-mono text-[12px] text-white [overflow-wrap:anywhere]'
              : 'px-1.5 py-0.5 rounded bg-slate-100 border border-[#d7e1e7] font-mono text-[12px] text-brand-700 [overflow-wrap:anywhere]'
          }
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith('[') && token.includes('](') && token.endsWith(')')) {
      const splitIdx = token.indexOf('](');
      const label = token.slice(1, splitIdx);
      const href = token.slice(splitIdx + 2, -1);
      const isSafeHref = /^https?:\/\//i.test(href) || href.startsWith('/');
      if (isSafeHref) {
        nodes.push(
          <a
            key={key}
            href={href}
            target={href.startsWith('http') ? '_blank' : undefined}
            rel={href.startsWith('http') ? 'noopener noreferrer' : undefined}
            className={
              variant === 'dark'
                ? 'underline font-medium text-accent-100 hover:text-white'
                : 'underline font-medium text-brand-600 hover:text-brand-700'
            }
          >
            {label}
          </a>
        );
      } else {
        nodes.push(label);
      }
    } else if (
      (token.startsWith('**') && token.endsWith('**')) ||
      (token.startsWith('__') && token.endsWith('__'))
    ) {
      nodes.push(
        <strong
          key={key}
          className={variant === 'dark' ? 'font-bold text-white' : 'font-semibold text-[#172630]'}
        >
          {renderInlineTokens(token.slice(2, -2), variant, `${key}-b`)}
        </strong>
      );
    } else if (
      (token.startsWith('*') && token.endsWith('*')) ||
      (token.startsWith('_') && token.endsWith('_'))
    ) {
      nodes.push(
        <em key={key} className="italic">
          {renderInlineTokens(token.slice(1, -1), variant, `${key}-i`)}
        </em>
      );
    } else {
      nodes.push(token);
    }

    lastIndex = tokenRegex.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }

  // Strip stray unbalanced ** markers so raw markers never leak visibly
  return nodes.map((n, nIdx) =>
    typeof n === 'string' ? (
      <React.Fragment key={`${keyPrefix}-t-${nIdx}`}>
        {n.replace(/\*\*/g, '')}
      </React.Fragment>
    ) : (
      n
    )
  );
}

interface MarkdownBlock {
  type: 'heading' | 'ul' | 'ol' | 'code' | 'callout' | 'table' | 'hr' | 'lines';
  level?: number;
  tone?: 'warning' | 'info';
  language?: string;
  items?: string[];
  lines?: string[];
  headers?: string[];
  rows?: string[][];
  text?: string;
}

function isTableRowLine(line: string): boolean {
  const trimmed = line.trim();
  return trimmed.startsWith('|') && trimmed.endsWith('|') && trimmed.slice(1, -1).includes('|');
}

function isTableSeparatorLine(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes('|') || !trimmed.includes('-')) return false;
  return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(trimmed);
}

function splitTableCells(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((c) => c.trim());
}

function isSpecialBlockStart(trimmed: string): boolean {
  return (
    !trimmed ||
    trimmed.startsWith('```') ||
    /^(#{1,5})\s+/.test(trimmed) ||
    /^([-*_])\1{2,}$/.test(trimmed) ||
    trimmed.startsWith('>') ||
    /^\d+[.)]\s+/.test(trimmed) ||
    /^([-*•+])\s+/.test(trimmed) ||
    /^(Caution|Warning|Safety Notice|Operational Note)\s*:/i.test(trimmed) ||
    isTableRowLine(trimmed)
  );
}

function parseMarkdownBlocks(raw: string): MarkdownBlock[] {
  const lines = raw.replace(/\r\n/g, '\n').split('\n');
  const blocks: MarkdownBlock[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith('```')) {
      const language = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length && lines[i].trim().startsWith('```')) {
        i += 1;
      }
      blocks.push({ type: 'code', language, text: codeLines.join('\n') });
      continue;
    }

    // Horizontal divider
    if (/^([-*_])\1{2,}$/.test(trimmed)) {
      blocks.push({ type: 'hr' });
      i += 1;
      continue;
    }

    // Heading (# .. #####)
    const headingMatch = trimmed.match(/^(#{1,5})\s+(.+)$/);
    if (headingMatch) {
      blocks.push({
        type: 'heading',
        level: headingMatch[1].length,
        text: headingMatch[2].trim(),
      });
      i += 1;
      continue;
    }

    // Markdown table
    if (isTableRowLine(trimmed) && i + 1 < lines.length && isTableSeparatorLine(lines[i + 1])) {
      const headers = splitTableCells(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && isTableRowLine(lines[i])) {
        rows.push(splitTableCells(lines[i]));
        i += 1;
      }
      blocks.push({ type: 'table', headers, rows });
      continue;
    }

    // Blockquote / caution note
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push({
        type: 'callout',
        tone: /caution|warning|safety|prohibit|never synthesized|restricted/i.test(quoteLines.join(' '))
          ? 'warning'
          : 'info',
        lines: quoteLines,
      });
      continue;
    }

    // Ordered list (1. ... / 2) ...)
    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        items.push(lines[i].trim().replace(/^\d+[.)]\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ol', items });
      continue;
    }

    // Unordered list (- ... / * ... / • ... / + ...)
    if (/^([-*•+])\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*([-*•+])\s+/.test(lines[i])) {
        items.push(lines[i].trim().replace(/^([-*•+])\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ul', items });
      continue;
    }

    // Explicit Safety/Caution prefix line
    if (/^(Caution|Warning|Safety Notice|Operational Note)\s*:/i.test(trimmed)) {
      const isWarn = /^(Caution|Warning|Safety Notice)/i.test(trimmed);
      blocks.push({ type: 'callout', tone: isWarn ? 'warning' : 'info', lines: [trimmed] });
      i += 1;
      continue;
    }

    // Preserve intended line breaks inside contiguous text blocks
    const blockLines: string[] = [trimmed];
    i += 1;
    while (i < lines.length) {
      const nextTrimmed = lines[i].trim();
      if (isSpecialBlockStart(nextTrimmed)) {
        break;
      }
      blockLines.push(nextTrimmed);
      i += 1;
    }
    blocks.push({ type: 'lines', lines: blockLines });
  }

  return blocks;
}

export const MarkdownText: React.FC<MarkdownTextProps> = ({
  content,
  variant = 'light',
  className = '',
}) => {
  const blocks = parseMarkdownBlocks(content || '');

  if (blocks.length === 0) {
    return null;
  }

  return (
    <div
      className={`space-y-2 text-[13px] leading-relaxed font-sans [overflow-wrap:anywhere] ${
        variant === 'dark' ? 'text-white' : 'text-[#172630]'
      } ${className}`}
    >
      {blocks.map((block, bIdx) => {
        if (block.type === 'hr') {
          return <hr key={`b-${bIdx}`} className="border-t border-[#d7e1e7]" />;
        }

        if (block.type === 'heading') {
          const sizeClass =
            block.level === 1 || block.level === 2
              ? 'text-sm font-bold'
              : 'text-[13px] font-bold';
          return (
            <h4
              key={`b-${bIdx}`}
              className={`${sizeClass} tracking-tight pt-0.5 ${
                variant === 'dark' ? 'text-white' : 'text-[#172630]'
              }`}
            >
              {renderInlineTokens(block.text || '', variant, `h-${bIdx}`)}
            </h4>
          );
        }

        if (block.type === 'code') {
          return (
            <pre
              key={`b-${bIdx}`}
              className="rounded-xl bg-slate-900 text-slate-100 p-3 text-xs font-mono overflow-x-auto border border-slate-800 whitespace-pre-wrap"
            >
              <code>{block.text}</code>
            </pre>
          );
        }

        if (block.type === 'table' && block.headers) {
          return (
            <div key={`b-${bIdx}`} className="overflow-x-auto rounded-xl border border-[#d7e1e7] bg-white">
              <table className="w-full text-left border-collapse text-xs">
                <thead className="bg-[#f7fafb] border-b border-[#d7e1e7] text-[10px] uppercase text-[#475864]">
                  <tr>
                    {block.headers.map((h, hIdx) => (
                      <th key={hIdx} className="py-1.5 px-2.5 font-semibold">
                        {renderInlineTokens(h, 'light', `th-${bIdx}-${hIdx}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(block.rows || []).map((row, rIdx) => (
                    <tr key={rIdx} className="hover:bg-slate-50">
                      {row.map((cell, cIdx) => (
                        <td key={cIdx} className="py-1.5 px-2.5 text-[#172630]">
                          {renderInlineTokens(cell, 'light', `td-${bIdx}-${rIdx}-${cIdx}`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        if (block.type === 'callout') {
          const isWarn = block.tone === 'warning';
          const calloutLines = block.lines || (block.text ? [block.text] : []);
          return (
            <div
              key={`b-${bIdx}`}
              className={`rounded-xl border p-2.5 text-xs flex items-start gap-2 ${
                variant === 'dark'
                  ? 'bg-white/10 border-white/20 text-white'
                  : isWarn
                  ? 'bg-amber-50 border-amber-200 text-amber-950'
                  : 'bg-sky-50 border-sky-200 text-sky-950'
              }`}
            >
              {isWarn ? (
                <AlertTriangle
                  className={`w-3.5 h-3.5 shrink-0 mt-0.5 ${
                    variant === 'dark' ? 'text-amber-200' : 'text-amber-600'
                  }`}
                />
              ) : (
                <Info
                  className={`w-3.5 h-3.5 shrink-0 mt-0.5 ${
                    variant === 'dark' ? 'text-sky-200' : 'text-sky-600'
                  }`}
                />
              )}
              <div className="space-y-1 leading-relaxed min-w-0">
                {calloutLines.map((ln, lIdx) => (
                  <div key={`cl-${bIdx}-${lIdx}`}>
                    {renderInlineTokens(ln, variant, `c-${bIdx}-${lIdx}`)}
                  </div>
                ))}
              </div>
            </div>
          );
        }

        if (block.type === 'ol' && block.items) {
          return (
            <ol key={`b-${bIdx}`} className="space-y-1.5 pl-0.5">
              {block.items.map((item, iIdx) => (
                <li key={`ol-${bIdx}-${iIdx}`} className="flex items-start gap-2.5">
                  <span
                    className={`w-5 h-5 rounded-full text-[11px] font-mono font-bold flex items-center justify-center shrink-0 mt-0.5 ${
                      variant === 'dark'
                        ? 'bg-white/20 text-white'
                        : 'bg-brand-50 text-brand-700 border border-brand-200'
                    }`}
                  >
                    {iIdx + 1}
                  </span>
                  <span className="flex-1 min-w-0">
                    {renderInlineTokens(item, variant, `ol-${bIdx}-${iIdx}`)}
                  </span>
                </li>
              ))}
            </ol>
          );
        }

        if (block.type === 'ul' && block.items) {
          return (
            <ul key={`b-${bIdx}`} className="space-y-1.5 pl-1">
              {block.items.map((item, iIdx) => (
                <li key={`ul-${bIdx}-${iIdx}`} className="flex items-start gap-2">
                  <span
                    className={`w-1.5 h-1.5 rounded-full shrink-0 mt-2 ${
                      variant === 'dark' ? 'bg-accent-200' : 'bg-brand-600'
                    }`}
                  />
                  <span className="flex-1 min-w-0">
                    {renderInlineTokens(item, variant, `ul-${bIdx}-${iIdx}`)}
                  </span>
                </li>
              ))}
            </ul>
          );
        }

        const textLines = block.lines || (block.text ? [block.text] : []);
        return (
          <div key={`b-${bIdx}`} className="space-y-1 leading-relaxed">
            {textLines.map((ln, lIdx) => (
              <p key={`p-${bIdx}-${lIdx}`} className="leading-relaxed">
                {renderInlineTokens(ln, variant, `p-${bIdx}-${lIdx}`)}
              </p>
            ))}
          </div>
        );
      })}
    </div>
  );
};
