import { cn } from '@/lib/utils';

export interface Column<T> {
  key: string;
  header: string;
  render?: (row: T) => React.ReactNode;
  align?: 'left' | 'right' | 'center';
  /** On mobile (stacked cards) show this column as the card title. */
  primary?: boolean;
  className?: string;
}

/** Table on md+, stacked cards on mobile. Wrap rows' onClick via onRowClick. */
export function DataTable<T extends object>({ columns, rows, rowKey, onRowClick, empty, className }: { columns: Column<T>[]; rows: T[]; rowKey: (r: T, i: number) => string; onRowClick?: (r: T) => void; empty?: React.ReactNode; className?: string }) {
  const cell = (c: Column<T>, r: T) => (c.render ? c.render(r) : String((r as Record<string, unknown>)[c.key] ?? '–'));
  if (!rows.length && empty) return <>{empty}</>;
  const primary = columns.find((c) => c.primary) ?? columns[0];
  return (
    <div className={className}>
      {/* desktop */}
      <div className="hidden overflow-x-auto rounded-2xl bg-white shadow-card md:block">
        <table className="w-full text-left text-[15px]">
          <thead>
            <tr className="border-b border-slate-100 text-xs uppercase tracking-wide text-slate-500">
              {columns.map((c) => (
                <th key={c.key} scope="col" className={cn('px-4 py-3 font-semibold', c.align === 'right' && 'text-right', c.align === 'center' && 'text-center')}>{c.header}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r, i) => (
              <tr key={rowKey(r, i)} onClick={onRowClick ? () => onRowClick(r) : undefined} className={cn(onRowClick && 'cursor-pointer hover:bg-slate-50')}>
                {columns.map((c) => (
                  <td key={c.key} className={cn('px-4 py-3.5 align-middle', c.align === 'right' && 'text-right tabular-nums', c.align === 'center' && 'text-center', c.className)}>{cell(c, r)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {/* mobile */}
      <ul className="space-y-3 md:hidden">
        {rows.map((r, i) => (
          <li key={rowKey(r, i)}>
            <div onClick={onRowClick ? () => onRowClick(r) : undefined} className={cn('rounded-2xl bg-white p-4 shadow-card', onRowClick && 'cursor-pointer active:bg-slate-50')}>
              <div className="font-semibold text-ink">{cell(primary, r)}</div>
              <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
                {columns.filter((c) => c !== primary).map((c) => (
                  <div key={c.key} className="min-w-0">
                    <dt className="text-xs text-slate-500">{c.header}</dt>
                    <dd className="break-words text-ink">{cell(c, r)}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
