'use client';
import { useEffect, useState } from 'react';
import { Ban, CheckCircle2, ChevronDown, Clock, Database, Lock, Scale, ShieldCheck, UserRound } from 'lucide-react';
import { Badge, Button, Card, ErrorBanner, Skeleton } from '@/components/ui';
import { useI18n } from '@/i18n';
import { errorKey } from '@/lib/api';
import { kycApi, type ConsentNotice } from '@/lib/api-kyc';

export function ConsentStep({ onAccept, busy, error }: { onAccept: (n: ConsentNotice, purposes: string[]) => void; busy: boolean; error?: string | null }) {
  const { lang, t } = useI18n();
  const [notice, setNotice] = useState<ConsentNotice | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let live = true;
    setNotice(null); setErr(null);
    kycApi.notice(lang).then((n) => { if (live) setNotice(n); }).catch((e) => { if (live) setErr(t(errorKey(e))); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lang, tick]);

  if (err) return <ErrorBanner message={err} onRetry={() => setTick((x) => x + 1)} retryLabel={t('common.btn.retry')} />;
  if (!notice) return (
    <div className="space-y-3" aria-busy>
      <Skeleton className="h-8 w-3/4" /><Skeleton className="h-24 w-full" /><Skeleton className="h-40 w-full" /><Skeleton className="h-14 w-full" />
    </div>
  );

  const required = notice.purposes.filter((p) => p.required);
  const allOk = required.every((p) => checked[p.id]);
  const chosen = notice.purposes.filter((p) => checked[p.id]).map((p) => p.id);

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-extrabold leading-snug text-ink sm:text-2xl">{notice.title}</h2>
        <p className="mt-1 text-slate-600">{notice.intro}</p>
      </div>

      <Card tone="soft" className="flex gap-3">
        <ShieldCheck className="mt-0.5 h-6 w-6 shrink-0 text-success" aria-hidden />
        <div className="min-w-0">
          <p className="font-semibold leading-relaxed text-ink">{notice.purpose}</p>
          {!notice.marketing_use && <Badge variant="success" className="mt-2" icon={<Ban className="h-3.5 w-3.5" />}>{t('kyc.c.noMarketing')}</Badge>}
        </div>
      </Card>

      <Card>
        <h3 className="flex items-center gap-2 text-base font-bold text-ink"><Database className="h-5 w-5 text-slate-500" aria-hidden />{t('kyc.c.what')}</h3>
        <ul className="mt-2 space-y-1.5 text-sm text-slate-700">
          {notice.data_collected.map((d) => <li key={d} className="flex gap-2"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden /><span>{d}</span></li>)}
        </ul>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="rounded-xl bg-slate-50 p-3 text-sm">
            <p className="flex items-center gap-2 font-bold text-ink"><Clock className="h-4 w-4 text-slate-500" aria-hidden />{t('kyc.c.retention')}</p>
            <p className="mt-1 text-slate-700">{notice.retention}</p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3 text-sm">
            <p className="flex items-center gap-2 font-bold text-ink"><Lock className="h-4 w-4 text-slate-500" aria-hidden />{t('kyc.c.masking')}</p>
            <p className="mt-1 text-slate-700">{notice.masking}</p>
          </div>
        </div>
        <details className="group mt-3 rounded-xl bg-slate-50 p-3 text-sm">
          <summary className="flex min-h-[32px] cursor-pointer list-none items-center gap-2 font-bold text-ink"><Scale className="h-4 w-4 text-slate-500" aria-hidden />{t('kyc.c.rights')}<ChevronDown className="ml-auto h-4 w-4 text-slate-500 transition group-open:rotate-180" aria-hidden /></summary>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-slate-700">{notice.rights.map((r) => <li key={r}>{r}</li>)}</ul>
        </details>
        <details className="group mt-3 rounded-xl bg-slate-50 p-3 text-sm">
          <summary className="flex min-h-[32px] cursor-pointer list-none items-center gap-2 font-bold text-ink"><UserRound className="h-4 w-4 text-slate-500" aria-hidden />{t('kyc.c.grievance')}<ChevronDown className="ml-auto h-4 w-4 text-slate-500 transition group-open:rotate-180" aria-hidden /></summary>
          <p className="mt-2 break-words text-slate-700">{notice.grievance}</p>
        </details>
      </Card>

      <Card>
        <fieldset>
          <legend className="text-base font-bold text-ink">{t('kyc.c.agreeTo')}</legend>
          <div className="mt-3 space-y-2">
            {notice.purposes.map((p) => (
              <label key={p.id} className="flex min-h-[48px] cursor-pointer items-start gap-3 rounded-xl p-2 ring-1 ring-slate-200 has-[:checked]:bg-brand-soft has-[:checked]:ring-brand-ring">
                <input type="checkbox" className="mt-0.5 h-6 w-6 shrink-0 accent-brand" checked={!!checked[p.id]} onChange={(e) => setChecked((c) => ({ ...c, [p.id]: e.target.checked }))} />
                <span className="text-sm leading-relaxed text-ink">{p.label} {p.required && <Badge className="ml-1 align-middle">{t('kyc.c.required')}</Badge>}</span>
              </label>
            ))}
          </div>
        </fieldset>
        {notice.accept_label && <p className="mt-4 text-sm font-medium text-slate-700">{notice.accept_label}</p>}
        {error && <ErrorBanner className="mt-4" message={error} />}
        <Button data-testid="consent-agree" block size="lg" className="mt-3" disabled={!allOk} loading={busy} onClick={() => onAccept(notice, chosen)}>{t('kyc.c.agree')}</Button>
        {!allOk && <p className="mt-2 text-center text-sm text-slate-600">{t('kyc.c.tickHint')}</p>}
      </Card>
    </div>
  );
}
