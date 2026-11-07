'use client';
import { useState } from 'react';
import { Check, Globe } from 'lucide-react';
import { cn } from '@/lib/utils';
import { LANGS, useI18n, type Lang } from '@/i18n';
import { BottomSheet } from './Modal';

/** Grid of the 10 languages in their native script. */
export function LanguagePicker({ value, onChange, className, columns = 'auto' }: { value?: Lang; onChange?: (l: Lang) => void; className?: string; columns?: 'auto' | 2 }) {
  const { lang, setLang } = useI18n();
  const current = value ?? lang;
  const pick = (l: Lang) => (onChange ? onChange(l) : setLang(l));
  return (
    <div role="radiogroup" aria-label="Language" className={cn('grid gap-2.5', columns === 2 ? 'grid-cols-2' : 'grid-cols-2 sm:grid-cols-3 md:grid-cols-5', className)}>
      {LANGS.map((l) => {
        const on = l.code === current;
        return (
          <button
            key={l.code}
            type="button"
            role="radio"
            aria-checked={on}
            lang={l.code}
            onClick={() => pick(l.code)}
            className={cn(
              'relative flex min-h-[56px] flex-col items-start justify-center rounded-2xl px-4 py-2 text-left transition',
              on ? 'bg-brand-soft ring-2 ring-brand' : 'bg-white ring-1 ring-slate-200 hover:ring-slate-400',
            )}
          >
            <span className="text-lg font-bold leading-tight text-ink">{l.native}</span>
            {l.code !== 'en' && <span className="text-xs text-slate-500">{l.english}</span>}
            {on && <Check className="absolute right-3 top-3 h-4 w-4 text-brand" strokeWidth={3} />}
          </button>
        );
      })}
    </div>
  );
}

/** Compact header control: globe + current native name, opens a sheet with the picker. */
export function LanguageSwitcher({ className }: { className?: string }) {
  const { lang, setLang, t } = useI18n();
  const [open, setOpen] = useState(false);
  const cur = LANGS.find((l) => l.code === lang)!;
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        aria-label={`${t('common.lang.label')}: ${cur.native}`}
        className={cn('inline-flex min-h-[44px] items-center gap-1.5 rounded-xl px-3 text-sm font-semibold text-ink ring-1 ring-inset ring-slate-300 hover:bg-slate-50', className)}
      >
        <Globe className="h-4 w-4 text-slate-500" />
        <span lang={cur.code}>{cur.native}</span>
      </button>
      <BottomSheet open={open} onClose={() => setOpen(false)} title={t('common.lang.choose')} closeLabel={t('common.btn.close')}>
        {/* p-1: room for the selected ring, which the sheet's scroll area would otherwise clip */}
        <LanguagePicker columns={2} className="p-1" onChange={(l) => { setLang(l); setOpen(false); }} />
      </BottomSheet>
    </>
  );
}
