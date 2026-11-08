'use client';
import { useCallback, useEffect, useState } from 'react';
import { ArrowLeftRight, Building2, MapPin, ShieldCheck, UserRound } from 'lucide-react';
import { PartnerShell } from '@/components/PartnerShell';
import { Badge, Button, Card, ErrorBanner, Skeleton } from '@/components/ui';
import { useI18n } from '@/i18n';
import { errorKey } from '@/lib/api';
import { partnerApi, type PartnerInfo } from '@/lib/api-partner';

const KEY = 'udyam.partner';

function readSaved(): PartnerInfo | null {
  try {
    const raw = window.localStorage.getItem(KEY);
    const p = raw ? (JSON.parse(raw) as PartnerInfo) : null;
    return p && p.code ? p : null;
  } catch { return null; }
}
function writeSaved(p: PartnerInfo | null) {
  try {
    if (p) window.localStorage.setItem(KEY, JSON.stringify(p)); else window.localStorage.removeItem(KEY);
  } catch { /* storage blocked: selection lasts for this page view */ }
}

function Picker({ onPick }: { onPick: (p: PartnerInfo) => void }) {
  const { t } = useI18n();
  const [list, setList] = useState<PartnerInfo[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    setErr(null); setList(null);
    partnerApi.list().then(setList).catch((e) => setErr(t(errorKey(e))));
  }, [t]);
  useEffect(load, [load]);

  return (
    <div className="mx-auto max-w-4xl">
      <div className="mb-6 flex flex-col gap-2">
        <h1 className="text-2xl font-extrabold tracking-tight text-ink sm:text-3xl">{t('partner.pick.title')}</h1>
        <p className="text-slate-600">{t('partner.pick.sub')}</p>
        <p className="inline-flex w-fit items-center gap-2 rounded-full px-3 py-1.5 text-sm font-medium text-info ring-1 ring-info/45">
          <ShieldCheck className="h-4 w-4 shrink-0" />{t('partner.pick.demo')}
        </p>
      </div>
      {err && <ErrorBanner message={err} onRetry={load} retryLabel={t('common.btn.retry')} />}
      <ul className="grid gap-3 sm:grid-cols-2">
        {list === null && !err && Array.from({ length: 6 }).map((_, i) => <li key={i}><Skeleton className="h-24 w-full" /></li>)}
        {list?.map((p) => (
          <li key={p.code}>
            <button data-testid="partner-pick" type="button" onClick={() => onPick(p)} className="group flex min-h-[44px] w-full items-center gap-4 rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-card transition hover:border-brand-ring hover:shadow-pop">
              <span className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-ink text-lg font-bold text-white">{p.name.slice(0, 1)}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold text-ink">{p.name}</span>
                <span className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-500">
                  <span className="inline-flex items-center gap-1"><MapPin className="h-3.5 w-3.5" />{p.city}</span>
                  <span className="font-mono text-xs">{p.code}</span>
                </span>
                <Badge className="mt-2" variant={p.type === 'field_rep' ? 'info' : 'brand'} icon={p.type === 'field_rep' ? <UserRound className="h-3.5 w-3.5" /> : <Building2 className="h-3.5 w-3.5" />}>
                  {p.type === 'field_rep' ? t('partner.type.field_rep') : t('partner.type.channel_partner')}
                </Badge>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * Wraps a partner route: resolves the saved demo partner (localStorage 'udyam.partner'),
 * shows the picker when none, otherwise renders children inside PartnerShell.
 */
export function PartnerPage({ children }: { children: (p: PartnerInfo) => React.ReactNode }) {
  const { t } = useI18n();
  const [partner, setPartner] = useState<PartnerInfo | null>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    // Deep link for demos: /partner/?partner=CP-PUNE-014 signs in as that partner.
    const want = new URLSearchParams(window.location.search).get('partner');
    const saved = readSaved();
    if (want && want !== saved?.code) {
      partnerApi.list().then((l) => { const p = l.find((x) => x.code === want); if (p) { writeSaved(p); setPartner(p); } }).catch(() => {}).finally(() => setReady(true));
      return;
    }
    setPartner(saved); setReady(true);
  }, []);

  const pick = (p: PartnerInfo) => { writeSaved(p); setPartner(p); };
  const clear = () => { writeSaved(null); setPartner(null); };

  return (
    <PartnerShell partner={partner ? { name: partner.name, code: partner.code } : undefined}>
      {!ready ? (
        <Skeleton className="h-64 w-full" />
      ) : !partner ? (
        <Picker onPick={pick} />
      ) : (
        <>
          <Card className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-2 !py-3">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-ink text-sm font-bold text-white">{partner.name.slice(0, 1)}</span>
            <div className="min-w-0 flex-1 basis-48 leading-tight">
              <p className="truncate font-semibold text-ink">{partner.name}</p>
              <p className="truncate text-sm text-slate-500">{partner.code} · {t('partner.territory', { city: partner.city ?? '-' })}</p>
            </div>
            <Button variant="secondary" size="sm" iconLeft={<ArrowLeftRight className="h-4 w-4" />} onClick={clear}>{t('partner.switch')}</Button>
          </Card>
          {children(partner)}
        </>
      )}
    </PartnerShell>
  );
}
