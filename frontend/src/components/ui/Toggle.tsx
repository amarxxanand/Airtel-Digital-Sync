'use client';
import { useId } from 'react';
import { cn } from '@/lib/utils';

export interface ToggleProps {
  checked: boolean;
  onChange: (v: boolean) => void;
  label?: React.ReactNode;
  description?: React.ReactNode;
  disabled?: boolean;
  className?: string;
  'aria-label'?: string;
}

/** Accessible switch (role=switch). Whole row is tappable when a label is given. */
export function Toggle({ checked, onChange, label, description, disabled, className, ...aria }: ToggleProps) {
  const id = useId();
  const sw = (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={aria['aria-label']}
      aria-describedby={description ? `${id}-d` : undefined}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-8 w-[3.25rem] shrink-0 items-center rounded-full transition-colors duration-200',
        'before:absolute before:-inset-2 before:content-[""]', // 44px+ hit area
        checked ? 'bg-success' : 'bg-slate-300',
        disabled && 'cursor-not-allowed opacity-50',
      )}
    >
      <span className={cn('inline-block h-6 w-6 rounded-full bg-white shadow transition-transform duration-200', checked ? 'translate-x-[1.5rem]' : 'translate-x-1')} />
    </button>
  );
  if (!label) return <span className={className}>{sw}</span>;
  return (
    <div className={cn('flex items-center justify-between gap-4', className)}>
      <label htmlFor={id} className="min-w-0 flex-1 cursor-pointer">
        <span className="block font-semibold text-ink">{label}</span>
        {description && <span id={`${id}-d`} className="mt-0.5 block text-sm text-slate-600">{description}</span>}
      </label>
      {sw}
    </div>
  );
}
