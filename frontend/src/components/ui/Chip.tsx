import { cn } from '@/lib/utils';

export interface ChipProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  selected?: boolean;
  icon?: React.ReactNode;
}

/** Pill button for quick replies and filters. */
export function Chip({ selected, icon, className, children, type = 'button', ...rest }: ChipProps) {
  return (
    <button
      type={type}
      aria-pressed={selected}
      className={cn(
        'inline-flex min-h-[44px] items-center gap-2 rounded-full px-4 text-[15px] font-medium transition-colors',
        selected ? 'bg-brand text-white shadow-glow' : 'bg-white text-ink ring-1 ring-inset ring-slate-300 hover:bg-slate-50',
        'disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
}

/** Horizontally scrolling row of quick replies. */
export function QuickReplies({ items, onPick, disabled }: { items: { id: string; label: string }[]; onPick: (id: string, label: string) => void; disabled?: boolean }) {
  if (!items.length) return null;
  return (
    <div className="flex flex-wrap gap-2" role="group">
      {items.map((q) => (
        <Chip key={q.id} disabled={disabled} onClick={() => onPick(q.id, q.label)} className="ring-brand-ring text-brand-hover hover:bg-brand-soft">
          {q.label}
        </Chip>
      ))}
    </div>
  );
}
