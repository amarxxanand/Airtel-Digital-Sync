'use client';
import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

export type ToastVariant = 'success' | 'error' | 'info' | 'warning';
export interface ToastInput { title: string; description?: string; variant?: ToastVariant; durationMs?: number }
interface ToastItem extends ToastInput { id: number }

const Ctx = createContext<{ push: (t: ToastInput) => void }>({ push: () => {} });
export const useToast = () => useContext(Ctx);

const icons = { success: CheckCircle2, error: XCircle, info: Info, warning: AlertTriangle };
const tones = { success: 'text-success', error: 'text-danger', info: 'text-info', warning: 'text-warning' };

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const dismiss = useCallback((id: number) => setItems((p) => p.filter((t) => t.id !== id)), []);
  const push = useCallback((t: ToastInput) => {
    const id = nextId.current++;
    setItems((p) => [...p.slice(-3), { ...t, id }]);
    setTimeout(() => dismiss(id), t.durationMs ?? 4500);
  }, [dismiss]);
  const value = useMemo(() => ({ push }), [push]);

  return (
    <Ctx.Provider value={value}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-0 z-[60] flex flex-col items-center gap-2 px-4 pb-safe">
        {items.map((t) => {
          const v = t.variant ?? 'info';
          const Icon = icons[v];
          return (
            <div key={t.id} role={v === 'error' ? 'alert' : 'status'} className="pointer-events-auto flex w-full max-w-sm animate-toast-in items-start gap-3 rounded-2xl bg-ink p-4 text-white shadow-pop">
              <Icon className={cn('mt-0.5 h-5 w-5 shrink-0', tones[v])} />
              <div className="min-w-0 flex-1">
                <p className="font-semibold leading-snug">{t.title}</p>
                {t.description && <p className="mt-0.5 text-sm text-white/75">{t.description}</p>}
              </div>
              <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss" className="-m-2 grid h-10 w-10 place-items-center rounded-full text-white/70 hover:bg-white/10">
                <X className="h-4 w-4" />
              </button>
            </div>
          );
        })}
      </div>
    </Ctx.Provider>
  );
}
