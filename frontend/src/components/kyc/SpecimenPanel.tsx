'use client';
import { useEffect, useState } from 'react';
import { ChevronDown, FlaskConical, Play } from 'lucide-react';
import { Badge, Button, Card, ErrorBanner, Skeleton, statusVariant } from '@/components/ui';
import { useI18n } from '@/i18n';
import { errorKey } from '@/lib/api';
import { kycApi, type Specimen } from '@/lib/api-kyc';
import { cn } from '@/lib/utils';
import { firstSentence } from './helpers';

export function SpecimenPanel({ onRun, runningId, defaultOpen }: { onRun: (id: string) => void; runningId: string | null; defaultOpen?: boolean }) {
  const { t, tx } = useI18n();
  const [open, setOpen] = useState(!!defaultOpen);
  const [list, setList] = useState<Specimen[] | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!open || list) return;
    let live = true;
    setErr(null);
    kycApi.specimens().then((r) => { if (live) setList(r.specimens); }).catch((e) => { if (live) setErr(t(errorKey(e))); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, list]);

  return (
    <Card tone="brand" padded={false}>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex min-h-[64px] w-full items-center gap-3 rounded-2xl p-4 text-left sm:p-5">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-white text-brand shadow-sm"><FlaskConical className="h-5 w-5" aria-hidden /></span>
        <span className="min-w-0 flex-1">
          <span className="block text-base font-bold text-ink">{t('kyc.s.title')}</span>
          <span className="block text-sm text-slate-700">{t('kyc.s.sub')}</span>
        </span>
        <ChevronDown className={cn('h-5 w-5 shrink-0 text-slate-600 transition-transform', open && 'rotate-180')} aria-hidden />
      </button>
      {open && (
        <div className="border-t border-brand-ring/60 p-3 sm:p-4">
          {err && <ErrorBanner message={err} onRetry={() => { setList(null); setOpen(false); setTimeout(() => setOpen(true), 0); }} retryLabel={t('common.btn.retry')} />}
          {!err && !list && <div className="grid gap-2 sm:grid-cols-2">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-24" />)}</div>}
          {list && (
            <ul className="grid gap-2 sm:grid-cols-2">
              {list.map((s) => {
                const running = runningId === s.applicant_id;
                return (
                  <li key={s.applicant_id}>
                    <button type="button" disabled={!!runningId} onClick={() => onRun(s.applicant_id)} aria-label={`${t('kyc.s.run')} ${s.applicant_id}: ${s.business_name}`}
                      className="flex h-full min-h-[44px] w-full flex-col gap-1.5 rounded-xl bg-white p-3 text-left ring-1 ring-slate-200 transition hover:ring-brand disabled:opacity-60">
                      <span className="flex items-center gap-2">
                        <span className="rounded-md bg-ink px-1.5 py-0.5 font-mono text-xs font-bold text-white">{s.applicant_id}</span>
                        <span className="min-w-0 flex-1 truncate text-sm font-bold text-ink">{s.business_name}</span>
                        {running ? <span className="text-xs font-semibold text-brand">{t('kyc.s.running')}</span> : <Play className="h-4 w-4 shrink-0 text-brand" aria-hidden />}
                      </span>
                      <Badge variant={statusVariant(s.expected_decision)} className="w-fit">{tx(`kyc.dec.${s.expected_decision}`)}</Badge>
                      <span className="line-clamp-2 text-xs leading-relaxed text-slate-600">{firstSentence(s.planted_problem)}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {list && <p className="mt-3 text-xs text-slate-600">{t('kyc.s.note')}</p>}
        </div>
      )}
    </Card>
  );
}
