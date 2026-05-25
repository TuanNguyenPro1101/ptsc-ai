import React from 'react';

interface MarkdownLiteProps {
  text: string;
  className?: string;
}

function renderInline(text: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const value = match[0].slice(2, -2);
    parts.push(
      <strong key={`${match.index}-${value}`} className="font-semibold text-slate-950">
        {value}
      </strong>,
    );
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}

function isSeparatorRow(line: string): boolean {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
}

function parseTable(lines: string[], startIndex: number): { node: React.ReactNode; nextIndex: number } | null {
  const headerLine = lines[startIndex];
  const separatorLine = lines[startIndex + 1];
  if (!headerLine?.includes('|') || !separatorLine || !isSeparatorRow(separatorLine)) {
    return null;
  }

  const tableLines: string[] = [headerLine, separatorLine];
  let cursor = startIndex + 2;
  while (cursor < lines.length && lines[cursor].includes('|') && lines[cursor].trim()) {
    tableLines.push(lines[cursor]);
    cursor += 1;
  }

  const rows = tableLines
    .filter((_, index) => index !== 1)
    .map((line) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim()));
  const [headers, ...bodyRows] = rows;
  if (!headers?.length || bodyRows.length === 0) {
    return null;
  }

  return {
    nextIndex: cursor,
    node: (
      <div key={`table-${startIndex}`} className="my-2 overflow-x-auto">
        <table className="min-w-full border border-slate-200 text-xs">
          <thead className="bg-slate-50">
            <tr>
              {headers.map((header, index) => (
                <th key={`${header}-${index}`} className="border border-slate-200 px-2 py-1.5 text-left font-semibold text-slate-700">
                  {renderInline(header)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {bodyRows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {headers.map((_, cellIndex) => (
                  <td key={cellIndex} className="border border-slate-200 px-2 py-1.5 align-top text-slate-700">
                    {renderInline(row[cellIndex] || '')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    ),
  };
}

export function MarkdownLite({ text, className = '' }: MarkdownLiteProps) {
  const lines = String(text || '').split(/\r?\n/);
  const nodes: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const table = parseTable(lines, i);
    if (table) {
      nodes.push(table.node);
      i = table.nextIndex;
      continue;
    }

    const line = lines[i].trim();
    if (!line) {
      i += 1;
      continue;
    }
    nodes.push(
      <p key={`p-${i}`} className="my-1">
        {renderInline(line)}
      </p>,
    );
    i += 1;
  }

  return <div className={className}>{nodes}</div>;
}
