'use client';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Check, Clock, Gauge, Languages, RefreshCw, ScanSearch, ShieldAlert, X } from 'lucide-react';
import { LANGS, useI18n } from '@/i18n';
import { ApiError } from '@/lib/api';
import { demoApi, type AdvisorBenchmark, type AdvProvider } from '@/lib/api-track';
import { cn } from '@/lib/utils';
import { Badge, Button, DataTable, EmptyState, ErrorBanner, Skeleton, StatCard, type Column } from '@/components/ui';

/** Provider rows in display order: none and local_nlu always get a row, hosted ones only when present in the report. */
const PROVIDER_ORDER = ['none', 'local_nlu', 'ollama', 'gemini', 'anthropic', 'bedrock'];
const CMD = 'make advisor-eval';

type Row = { name: string; p?: AdvProvider };

const ok = (p?: AdvProvider): p is AdvProvider => !!p && p.status === 'ok';
const num = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const pct = (v: number | null | undefined) => (num(v) ? `${(v * 100).toFixed(1)}%` : '–');
const ms = (v: number | null | undefined) => (num(v) ? (v < 10 ? v.toFixed(1) : String(Math.round(v))) : '–');

/** Worst end-to-end hallucination rate over the unstated-slot checks (gst, udyam, needs). */
function worstHallucination(p: AdvProvider): number | null {
  const rates = Object.values(p.hallucination ?? {}).map((h) => h?.rate).filter(num);
  return rates.length ? Math.max(...rates) : null;
}
/** Provider-call p95 when the provider ran, else the p95 of the whole turn (the deterministic baseline has no call). */
function p95Of(p: AdvProvider): { value: number | null; call: boolean } {
  const call = p.latency_ms?.provider;
  if (call && (call.n ?? 0) > 0 && num(call.p95)) return { value: call.p95, call: true };
  const turn = p.latency_ms?.turn?.p95;
  return { value: num(turn) ? turn : null, call: false };
}

export function AdvisorBenchmarkSection() {
  const { t, tx, lang } = useI18n();
  const [r, setR] = useState<AdvisorBenchmark | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try { setR(await demoApi.advisorBenchmark()); } catch (e) { setErr(e); } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const providers = r?.providers;
  const activeName = r?.active?.provider;
  const rows: Row[] = useMemo(() => {
    const names = Object.keys(providers ?? {});
    const ordered = [...PROVIDER_ORDER.filter((n) => n === 'none' || n === 'local_nlu' || names.includes(n)), ...names.filter((n) => !PROVIDER_ORDER.includes(n))];
    return ordered.map((name) => ({ name, p: providers?.[name] }));
  }, [providers]);

  const headName = activeName && ok(providers?.[activeName]) ? activeName : ok(providers?.local_nlu) ? 'local_nlu' : ok(providers?.none) ? 'none' : null;
  const head = headName ? providers?.[headName] : undefined;
  const provLabel = (n: string) => (n === 'none' ? t('demo.n.p.none') : n);

  const cols: Column<Row>[] = [
    { key: 'name', header: t('demo.n.c.prov'), primary: true, render: (x) => <span className="inline-flex flex-wrap items-center gap-2"><span className="font-mono font-bold text-brand">{provLabel(x.name)}</span>{x.name === activeName && <Badge variant="brand">{t('demo.n.active')}</Badge>}</span> },
    { key: 'f1', header: t('demo.n.c.f1'), align: 'right', render: (x) => (ok(x.p) ? pct(x.p.slot_micro_f1) : '–') },
    { key: 'oov', header: t('demo.n.c.oov'), align: 'right', render: (x) => (ok(x.p) ? pct(x.p.oov?.slot_micro_f1) : '–') },
    { key: 'par', header: t('demo.n.c.par'), align: 'right', render: (x) => (ok(x.p) ? pct(x.p.bundle_parity) : '–') },
    { key: 'hal', header: t('demo.n.c.hal'), align: 'right', render: (x) => (ok(x.p) ? pct(worstHallucination(x.p)) : '–') },
    { key: 'cha', header: t('demo.n.c.cha'), align: 'right', render: (x) => (ok(x.p) ? pct(x.p.chatter_rejection?.rate) : '–') },
    { key: 'p95', header: t('demo.n.c.p95'), align: 'right', className: 'whitespace-nowrap', render: (x) => (ok(x.p) ? ms(p95Of(x.p).value) : '–') },
    {
      key: 'status', header: t('demo.n.c.st'), className: 'min-w-[9rem] max-w-[16rem]',
      render: (x) => {
        if (x.p?.status === 'ok') return <Badge variant="success" icon={<Check className="h-3.5 w-3.5" />}>{t('demo.n.st.ok')}</Badge>;
        if (x.p) return <span className="block"><Badge variant="warning">{t('demo.n.st.skip')}</Badge><span className="mt-1 block break-words text-xs text-slate-500" title={x.p.skip_reason}>{x.p.skip_reason || t('demo.n.skip.none')}</span></span>;
        return <Badge variant="neutral">{t('demo.n.st.none')}</Badge>;
      },
    },
  ];

  const gates = Object.entries(r?.gates ?? {});
  const evaluated = gates.filter(([, g]) => typeof g.pass === 'boolean');
  const hidden = gates.length - evaluated.length;
  const gateName = (k: string) => (tx(`demo.n.g.${k}`) === `demo.n.g.${k}` ? k : tx(`demo.n.g.${k}`));

  const at = r?.generated_at ? new Date(r.generated_at) : null;
  const atFmt = at && !Number.isNaN(at.getTime()) ? at.toLocaleString(`${lang}-IN`, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : r?.generated_at;

  return (
    <section className="space-y-4" aria-labelledby="advnlu-h" data-testid="advisor-nlu-benchmark">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0 max-w-3xl">
          <h2 id="advnlu-h" className="flex items-center gap-2 text-xl font-bold text-ink"><ScanSearch className="h-5 w-5 shrink-0 text-brand" />{t('demo.n.title')}</h2>
          <p className="mt-1 text-sm text-slate-600">{r?.available && num(r.fixture?.cases) ? t('demo.n.desc', { n: r.fixture.cases }) : t('demo.n.desc0')}</p>
        </div>
        <Button variant="secondary" loading={loading} iconLeft={<RefreshCw className="h-4 w-4" />} onClick={load}>{t('demo.st.retry')}</Button>
      </div>

      {err ? <ErrorBanner message={t('demo.n.err')} detail={err instanceof ApiError ? err.detail : undefined} onRetry={load} retryLabel={t('common.btn.retry')} />
        : !r ? (
          <div className="space-y-3"><div className="grid grid-cols-2 gap-3 sm:grid-cols-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div><Skeleton className="h-48 w-full" /></div>
        ) : !r.available ? (
          <EmptyState icon={<ShieldAlert className="h-6 w-6" />} title={t('demo.n.empty.t')} description={t('demo.n.empty.d', { cmd: CMD })} />
        ) : (
          <div className={cn('space-y-4', loading && 'opacity-60 transition-opacity')}>
            {head && headName && (
              <>
                <p className="text-sm font-semibold text-slate-600">{t('demo.n.head', { provider: provLabel(headName) })}</p>
                <div data-testid="advisor-nlu-stats" data-provider={headName} className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <StatCard icon={<Gauge className="h-5 w-5" />} label={t('demo.n.s.parity')} value={pct(head.bundle_parity)} hint={t('demo.n.s.parity.h')} />
                  <StatCard icon={<ScanSearch className="h-5 w-5" />} label={t('demo.n.s.oov')} value={pct(head.oov?.slot_micro_f1)} hint={t('demo.n.s.oov.h')} />
                  <StatCard icon={<ShieldAlert className="h-5 w-5" />} label={t('demo.n.s.hall')} value={pct(worstHallucination(head))} hint={t('demo.n.s.hall.h')} />
                  <StatCard icon={<Clock className="h-5 w-5" />} label={t('demo.n.s.p95')} value={<>{ms(p95Of(head).value)}<span className="ml-1 text-base font-bold text-slate-500">ms</span></>} hint={p95Of(head).call ? t('demo.n.s.p95.call') : t('demo.n.s.p95.turn')} />
                </div>
              </>
            )}

            <div data-testid="advisor-nlu-table"><DataTable columns={cols} rows={rows} rowKey={(x) => x.name} /></div>

            {evaluated.length > 0 && (
              <div data-testid="advisor-nlu-gates" className="space-y-2">
                <h3 className="text-sm font-bold text-ink">{t('demo.n.g.title')}</h3>
                <ul className="flex flex-wrap gap-2">
                  {evaluated.map(([k, g]) => (
                    <li key={k}>
                      <Badge variant={g.pass ? 'success' : 'danger'} title={g.detail} icon={g.pass ? <Check className="h-3.5 w-3.5" /> : <X className="h-3.5 w-3.5" />} className="max-w-full whitespace-normal py-1.5 leading-tight">
                        {gateName(k)}<span className="sr-only">: {g.pass ? t('demo.n.g.pass') : t('demo.n.g.fail')}</span>
                      </Badge>
                    </li>
                  ))}
                </ul>
                {hidden > 0 && <p className="text-xs text-slate-500">{t('demo.n.g.hidden', { n: hidden })}</p>}
              </div>
            )}

            <LangParity providers={providers} />

            <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
              {atFmt && <span>{t('demo.n.gen', { at: atFmt })}</span>}
              {r.source && <span>{t('demo.n.src')}: <code className="break-all rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700">{r.source}</code></span>}
            </p>
          </div>
        )}
    </section>
  );
}

/** Compact bundle-parity-by-language grid for the providers that have per-language numbers (none vs local_nlu). */
function LangParity({ providers }: { providers?: Record<string, AdvProvider> }) {
  const { t } = useI18n();
  const cols = ['none', 'local_nlu'].filter((n) => ok(providers?.[n]) && providers?.[n]?.by_lang);
  if (!cols.length) return null;
  const codes: { code: string; label: string }[] = [...LANGS.map((l) => ({ code: l.code as string, label: l.native })), { code: 'hi-Latn', label: 'Hinglish' }];
  // Keep the app's language order but slot Hinglish after Hindi.
  const hi = codes.findIndex((c) => c.code === 'hi');
  codes.splice(hi + 1, 0, codes.pop()!);
  const present = codes.filter((c) => cols.some((n) => providers?.[n]?.by_lang?.[c.code]));
  if (!present.length) return null;
  const val = (n: string, code: string) => providers?.[n]?.by_lang?.[code]?.bundle_parity;
  const cases = (code: string) => cols.map((n) => providers?.[n]?.by_lang?.[code]?.cases).find(num);
  return (
    <div data-testid="advisor-nlu-langs" className="space-y-2">
      <h3 className="flex items-center gap-2 text-sm font-bold text-ink"><Languages className="h-4 w-4 text-brand" />{t('demo.n.l.title')}<span className="text-xs font-normal text-slate-500">({t('demo.n.l.cases')})</span></h3>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {present.map((c) => {
          const base = val('none', c.code);
          return (
            <li key={c.code} className="rounded-xl bg-white px-3 py-2.5 shadow-card">
              <div className="flex items-baseline justify-between gap-2">
                <span className="truncate text-sm font-bold text-ink">{c.label}</span>
                <span className="shrink-0 text-xs tabular-nums text-slate-500">{cases(c.code) ?? '–'}</span>
              </div>
              <dl className="mt-1.5 space-y-0.5 text-sm">
                {cols.map((n) => {
                  const v = val(n, c.code);
                  const worse = n !== 'none' && num(v) && num(base) && v < base;
                  const better = n !== 'none' && num(v) && num(base) && v > base;
                  return (
                    <div key={n} className="flex items-baseline justify-between gap-2">
                      <dt className="truncate font-mono text-[11px] text-slate-500">{n}</dt>
                      <dd className={cn('tabular-nums', worse ? 'font-semibold text-danger' : better ? 'font-semibold text-success' : 'text-ink')}>{pct(v)}</dd>
                    </div>
                  );
                })}
              </dl>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
