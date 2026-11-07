'use client';
import { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  /** 'sheet' = slides up from the bottom on mobile, centered on md+. */
  variant?: 'center' | 'sheet';
  closeLabel?: string;
  className?: string;
}

export function Modal({ open, onClose, title, children, footer, variant = 'center', closeLabel = 'Close', className }: ModalProps) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();

  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
      if (e.key === 'Tab' && ref.current) {
        const f = ref.current.querySelectorAll<HTMLElement>('a[href],button:not([disabled]),input,select,textarea,[tabindex]:not([tabindex="-1"])');
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = overflow;
      prev?.focus?.();
    };
  }, [open, onClose]);

  if (!open || typeof document === 'undefined') return null;
  const sheet = variant === 'sheet';
  // Portal to <body>: an ancestor with backdrop-filter/transform (e.g. the blurred sticky header that holds the
  // language switcher) would otherwise become the containing block for `fixed`, pushing the dialog off-screen.
  return createPortal(
    <div className={cn('fixed inset-0 z-50 flex justify-center', sheet ? 'items-end md:items-center' : 'items-center', 'p-0 md:p-6')}>
      <div className="absolute inset-0 animate-fade-in bg-ink/50 backdrop-blur-[2px]" onClick={onClose} aria-hidden />
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        tabIndex={-1}
        className={cn(
          'relative flex max-h-[90dvh] w-full flex-col bg-white shadow-pop outline-none md:max-w-lg md:rounded-3xl',
          sheet ? 'animate-slide-up rounded-t-3xl md:animate-fade-in' : 'mx-4 animate-fade-in rounded-3xl md:mx-0',
          className,
        )}
      >
        {sheet && <div className="mx-auto mt-2.5 h-1.5 w-10 shrink-0 rounded-full bg-slate-300 md:hidden" aria-hidden />}
        <div className="flex items-start justify-between gap-4 px-5 pb-2 pt-4 sm:px-6">
          {title ? <h2 id={titleId} className="text-lg font-bold text-ink">{title}</h2> : <span />}
          <button type="button" onClick={onClose} aria-label={closeLabel} className="-mr-2 grid h-11 w-11 place-items-center rounded-full text-slate-600 hover:bg-slate-100">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="overflow-y-auto px-5 pb-5 sm:px-6">{children}</div>
        {footer && <div className="border-t border-slate-100 px-5 py-4 pb-safe sm:px-6">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function BottomSheet(props: Omit<ModalProps, 'variant'>) {
  return <Modal {...props} variant="sheet" />;
}
