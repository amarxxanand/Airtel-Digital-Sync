'use client';
import Link from 'next/link';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, BookOpen, Check, Copy, Cpu, ExternalLink, FileText, Gauge, Handshake, MessageCircle, MessagesSquare, Play, RefreshCw, ScanText, ScrollText, ShieldCheck, Timer, Wallet } from 'lucide-react';
import { useI18n } from '@/i18n';
import { useJourney } from '@/lib/journey';
import { ApiError, errorKey } from '@/lib/api';
import { API_DOCS_URL, ADMIN_TOKEN_KEY, DEFAULT_ADMIN_TOKEN, demoApi, readAdminToken, saveAdminToken, trackApi, type Benchmark, type BenchRow, type HealthInfo, type Tracker } from '@/lib/api-track';
import { cn } from '@/lib/utils';
import { AdvisorBenchmarkSection } from './AdvisorBenchmark';
import { Badge, Button, ButtonLink, Card, DataTable, ErrorBanner, Skeleton, StatCard, statusVariant, useToast, type BadgeVariant, type Column } from '@/components/ui';

const decisionVariant = (d: string): BadgeVariant => (d === 'APPROVED' ? 'success' : d === 'REJECTED' ? 'danger' : 'warning');

export function DemoConsole() {
  const { t } = useI18n();
  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-2xl font-extrabold text-ink sm:text-3xl">{t('demo.title')}</h1>
        <p className="mt-1 text-slate-600">{t('demo.sub')}</p>
      </header>
      <StatusStrip />
      <BenchmarkSection />
      <AdvisorBenchmarkSection />
      <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
        <Simulator />
        <Prompts />
      </div>
      <QuickLinks />
    </div>
  );
}

/* ------------------------------------------------------------------ status */
function StatusStrip() {
  const { t } = useI18n();
  const [h, setH] = useState<HealthInfo | null>(null);
  const [down, setDown] = useState(false);
  const load = useCallback(async () => {
    try { setH(await demoApi.health()); setDown(false); } catch { setDown(true); }
  }, []);
  useEffect(() => { load(); }, [load]);

  if (down) return <ErrorBanner message={t('demo.st.down')} onRetry={load} retryLabel={t('demo.st.retry')} />;
  if (!h) return <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-24" />)}</div>;

  const llmOn = !!h.llm?.available;
  const llmName = h.llm?.provider && h.llm.provider !== 'none' ? `${h.llm.provider}${h.llm.model ? ` / ${h.llm.model}` : ''}` : t('demo.st.llm.rules');
  const lat = h.llm?.last_latency_ms;
  const llmLat = typeof lat === 'number' && Number.isFinite(lat) ? (lat < 10 ? lat.toFixed(1) : Math.round(lat)) : null;
  return (
    <section aria-label={t('demo.st.title')}>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatCard icon={<Activity className="h-5 w-5" />} label={t('demo.st.api')} value={<span className="text-success">{t('demo.st.ok')}</span>} hint={h.version ? `v${h.version}` : undefined} />
        <StatCard icon={<MessagesSquare className="h-5 w-5" />} label={t('demo.st.llm')} value={<span className="text-lg leading-tight">{llmOn ? t('demo.st.llm.on') : t('demo.st.llm.off')}</span>} hint={llmLat != null ? `${llmName} · ${t('demo.st.llm.lat', { ms: llmLat })}` : llmName} />
        <StatCard icon={<ScanText className="h-5 w-5" />} label={t('demo.st.ocr')} value={<span className={cn('text-xl capitalize', h.ocr_engine === 'unavailable' && 'text-danger')}>{h.ocr_engine === 'unavailable' ? t('demo.st.ocr.off') : h.ocr_engine ?? '–'}</span>} />
        <StatCard icon={<Cpu className="h-5 w-5" />} label={t('demo.st.ml')} value={<span className="text-lg">{h.ml?.roc_auc ? t('demo.st.auc', { auc: h.ml.roc_auc.toFixed(2) }) : '–'}</span>} hint={h.ml?.version} />
        <StatCard className="col-span-2 lg:col-span-1" icon={<Timer className="h-5 w-5" />} label={t('demo.st.ref')} value={<span className="text-xl tabular-nums">{h.reference_date ?? '–'}</span>} />
      </div>
    </section>
  );
}

/* --------------------------------------------------------------- benchmark */
function BenchmarkSection() {
  const { t, tx } = useI18n();
  const [b, setB] = useState<Benchmark | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [running, setRunning] = useState(true);
  const [err, setErr] = useState<unknown>(null);

  const run = useCallback(async () => {
    setRunning(true); setErr(null);
    try { setB(await demoApi.benchmark()); } catch (e) { setErr(e); } finally { setRunning(false); }
  }, []);
  useEffect(() => {
    run();
    demoApi.specimens().then((r) => setNames(Object.fromEntries(r.specimens.map((s) => [s.applicant_id, s.business_name])))).catch(() => {});
  }, [run]);

  const dec = (d: string) => <Badge variant={decisionVariant(d)} className="whitespace-nowrap">{tx(`demo.dec.${d}`) === `demo.dec.${d}` ? d : tx(`demo.dec.${d}`)}</Badge>;
  const cols: Column<BenchRow>[] = [
    { key: 'applicant_id', header: t('demo.c.id'), primary: true, render: (r) => <span><span className="font-mono font-bold text-brand">{r.applicant_id}</span>{names[r.applicant_id] && <span className="ml-2 font-semibold text-ink">{names[r.applicant_id]}</span>}</span> },
    { key: 'planted_problem', header: t('demo.c.prob'), className: 'min-w-[16rem] max-w-[26rem] text-xs leading-relaxed text-slate-600', render: (r) => <span className="line-clamp-4 md:line-clamp-5" title={r.planted_problem}>{r.planted_problem}</span> },
    { key: 'expected_decision', header: t('demo.c.exp'), render: (r) => dec(r.expected_decision) },
    { key: 'actual_decision', header: t('demo.c.act'), render: (r) => dec(r.actual_decision) },
    { key: 'anomaly_codes', header: t('demo.c.anom'), className: 'max-w-[14rem]', render: (r) => r.anomaly_codes.length ? <span className="flex flex-wrap gap-1">{r.anomaly_codes.map((c) => <code key={c} className="max-w-full break-all rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700">{c}</code>)}</span> : <span className="text-slate-400">{t('demo.b.none')}</span> },
    { key: 'elapsed_ms', header: t('demo.c.ms'), align: 'right', className: 'whitespace-nowrap', render: (r) => `${r.elapsed_ms} ms` },
    { key: 'pass', header: t('demo.c.res'), align: 'center', render: (r) => r.pass ? <Badge variant="success" icon={<Check className="h-3.5 w-3.5" />}>{t('demo.r.pass')}</Badge> : <Badge variant="danger">{t('demo.r.fail')}</Badge> },
    { key: 'open', header: '', align: 'right', render: (r) => <Link href={`/kyc/?specimen=${encodeURIComponent(r.applicant_id)}`} className="inline-flex min-h-[44px] items-center gap-1 whitespace-nowrap rounded-lg px-2 text-sm font-semibold text-brand hover:underline">{t('demo.b.open')}<ExternalLink className="h-3.5 w-3.5" /></Link> },
  ];

  return (
    <section className="space-y-4" aria-labelledby="bench-h">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0 max-w-3xl">
          <h2 id="bench-h" className="flex items-center gap-2 text-xl font-bold text-ink"><ShieldCheck className="h-5 w-5 text-brand" />{t('demo.b.title')}</h2>
          <p className="mt-1 text-sm text-slate-600">{t('demo.b.desc')}</p>
        </div>
        <Button variant="secondary" loading={running} iconLeft={<RefreshCw className="h-4 w-4" />} onClick={run}>{running ? t('demo.b.running') : t('demo.b.run')}</Button>
      </div>
      {err ? <ErrorBanner message={t('demo.b.err')} detail={err instanceof ApiError ? err.detail : undefined} onRetry={run} retryLabel={t('common.btn.retry')} /> : (
        <>
          <div data-testid="bench-stats" data-passed={b?.passed} data-total={b?.total} className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <StatCard icon={<Gauge className="h-5 w-5" />} label={t('demo.b.acc')} value={b ? `${Math.round(b.decision_accuracy * 100)}%` : <Skeleton className="h-8 w-16" />} hint={b ? t('demo.b.pass', { p: b.passed, n: b.total }) : undefined} />
            <StatCard icon={<FileText className="h-5 w-5" />} label={t('demo.b.fld')} value={b ? `${Math.round(b.field_accuracy * 100)}%` : <Skeleton className="h-8 w-16" />} />
            <StatCard className="col-span-2 sm:col-span-2" icon={<Timer className="h-5 w-5" />} label={t('demo.b.avg')} value={b ? `${(b.avg_ms / 1000).toFixed(1)} s` : <Skeleton className="h-8 w-16" />} />
          </div>
          {!b ? <div className="space-y-2">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-14 w-full" />)}</div>
            : <div className={cn(running && 'opacity-60 transition-opacity')}><DataTable columns={cols} rows={b.rows} rowKey={(r) => r.applicant_id} /></div>}
        </>
      )}
    </section>
  );
}

/* --------------------------------------------------------------- simulator */
function Simulator() {
  const { t, tx, lang } = useI18n();
  const journey = useJourney();
  const toast = useToast();
  const [token, setToken] = useState('');
  const [admin, setAdmin] = useState(DEFAULT_ADMIN_TOKEN);
  const [order, setOrder] = useState<Tracker | null>(null);
  const [loading, setLoading] = useState(false);
  const [advancing, setAdvancing] = useState(false);
  const [notFound, setNotFound] = useState(false);

  useEffect(() => { const a = readAdminToken(); if (a) setAdmin(a); }, []);
  useEffect(() => { if (journey.ready && journey.trackingToken) setToken((cur) => cur || journey.trackingToken!); }, [journey.ready, journey.trackingToken]);

  const clean = (v: string) => { const m = v.match(/[?&]t=([^&\s]+)/); return decodeURIComponent((m ? m[1] : v).trim()); };
  const load = async () => {
    const tk = clean(token);
    if (!tk) return;
    setLoading(true); setNotFound(false);
    try { setOrder(await trackApi.track(tk)); setToken(tk); } catch (e) {
      setOrder(null);
      if (e instanceof ApiError && e.isNotFound) setNotFound(true); else toast.push({ title: t(errorKey(e)), variant: 'error' });
    } finally { setLoading(false); }
  };
  const msTitle = (k: string, fb: string) => (tx(`track.ms.${k}.t`) === `track.ms.${k}.t` ? fb : tx(`track.ms.${k}.t`));
  const advance = async () => {
    if (!order) return;
    setAdvancing(true);
    try {
      const d = await trackApi.advance(order.order_id, admin.trim());
      saveAdminToken(admin.trim()); setOrder(d);
      const cur = d.milestones.find((m) => m.status === 'current') ?? d.milestones[d.milestones.length - 1];
      toast.push({ title: t('demo.sim.ok', { ms: msTitle(cur.key, cur.title) }), variant: 'success' });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) { try { window.localStorage.removeItem(ADMIN_TOKEN_KEY); } catch { /* ignore */ } toast.push({ title: t('demo.sim.bad'), variant: 'error' }); }
      else toast.push({ title: t(errorKey(e)), description: e instanceof ApiError ? e.detail : undefined, variant: 'error' });
    } finally { setAdvancing(false); }
  };
  const done = order?.status === 'activated' || order?.status === 'cancelled';
  const cur = order?.milestones.find((m) => m.status === 'current');
  const input = 'mt-1 min-h-[44px] w-full rounded-xl border-2 border-slate-200 bg-white px-3 font-mono text-sm focus:border-brand focus:outline-none';
  const etaFmt = order ? new Date(`${order.eta_date}T00:00:00Z`).toLocaleDateString(`${lang}-IN`, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '';

  return (
    <Card className="space-y-4">
      <div>
        <h2 className="flex items-center gap-2 text-xl font-bold text-ink"><Play className="h-5 w-5 text-brand" />{t('demo.sim.title')}</h2>
        <p className="mt-1 text-sm text-slate-600">{t('demo.sim.desc')}</p>
      </div>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <div>
          <label htmlFor="sim-token" className="text-sm font-semibold text-ink">{t('demo.sim.tok')}</label>
          <input id="sim-token" className={input} value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" spellCheck={false} placeholder="zZjvjAigy8Gw..." />
        </div>
        <div>
          <label htmlFor="sim-admin" className="text-sm font-semibold text-ink">{t('demo.sim.adm')}</label>
          <input id="sim-admin" className={input} value={admin} onChange={(e) => setAdmin(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
        <Button type="submit" variant="secondary" block loading={loading} disabled={!token.trim()}>{t('demo.sim.load')}</Button>
      </form>
      {notFound && <p className="rounded-xl p-3 text-sm font-medium text-danger-strong ring-1 ring-danger/45" role="alert">{t('demo.sim.nf')}</p>}
      {!order && !notFound && <p className="rounded-xl bg-slate-50 p-3 text-sm text-slate-600">{t('demo.sim.none')}</p>}
      {order && (
        <div className="space-y-3 rounded-2xl bg-slate-50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0"><p className="truncate font-bold text-ink">{order.business_name}</p><p className="font-mono text-xs text-slate-500">{order.order_id}</p></div>
            <Badge variant={statusVariant(order.status)}>{order.status}</Badge>
          </div>
          <div className="flex gap-1" aria-hidden>{order.milestones.map((m) => <span key={m.key} className={cn('h-2 flex-1 rounded-full', m.status === 'done' ? 'bg-success' : m.status === 'current' ? 'bg-brand' : 'bg-slate-200')} />)}</div>
          <p className="text-sm text-slate-700">{cur ? <><span className="text-slate-500">{t('demo.sim.cur')}: </span><b>{msTitle(cur.key, cur.title)}</b></> : t('demo.sim.done')}</p>
          <p className="text-xs text-slate-500">{t('demo.sim.eta', { date: etaFmt })}</p>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Button className="sm:flex-1" loading={advancing} disabled={done} onClick={advance}>{t('demo.sim.adv')}</Button>
            <ButtonLink className="sm:flex-1" variant="secondary" href={`/track/?t=${encodeURIComponent(token)}&demo=1`} iconRight={<ExternalLink className="h-4 w-4" />}>{t('demo.sim.open')}</ButtonLink>
          </div>
        </div>
      )}
    </Card>
  );
}

/* ----------------------------------------------------------------- prompts */
const PROMPTS: { lang: string; text: string }[] = [
  { lang: 'English', text: 'I run a pharmacy in Indore with 3 billing counters and 6 staff, no GST, budget 3000 a month' },
  { lang: 'Hinglish', text: 'Mera Pune mein kapde ka showroom hai, 2 floor aur 10 log kaam karte hain. Fast internet aur CCTV chahiye, budget 5000 tak.' },
  { lang: 'हिन्दी', text: 'मेरा जयपुर में एक छोटा रेस्टोरेंट है, 8 कर्मचारी हैं। UPI पेमेंट और होम डिलीवरी के लिए भरोसेमंद इंटरनेट चाहिए।' },
  { lang: 'தமிழ்', text: 'கோயம்புத்தூரில் எனக்கு ஒரு சிறிய ஜவுளி உற்பத்தி யூனிட் உள்ளது, 25 பேர் வேலை செய்கிறார்கள். வேகமான இணையம் மற்றும் 5 மொபைல் லைன்கள் வேண்டும்.' },
  { lang: 'मराठी', text: 'माझे नाशिकमध्ये एक डेंटल क्लिनिक आहे, ४ कर्मचारी आहेत. रुग्णांसाठी वाय-फाय आणि बिलिंगसाठी स्थिर इंटरनेट हवे आहे.' },
  { lang: 'বাংলা', text: 'কলকাতায় আমার একটি ছোট ট্রাভেল এজেন্সি আছে, ৫ জন কর্মী। দ্রুত ইন্টারনেট আর ৩টি মোবাইল লাইন দরকার, মাসে ৪০০০ টাকার মধ্যে।' },
];

async function copyText(s: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(s); return true; } catch {
    try {
      const ta = document.createElement('textarea'); ta.value = s; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select(); const ok = document.execCommand('copy'); document.body.removeChild(ta); return ok;
    } catch { return false; }
  }
}

function Prompts() {
  const { t } = useI18n();
  const [copied, setCopied] = useState<number | null>(null);
  const copy = async (i: number) => { if (await copyText(PROMPTS[i].text)) { setCopied(i); setTimeout(() => setCopied((c) => (c === i ? null : c)), 1800); } };
  return (
    <Card className="space-y-4">
      <div>
        <h2 className="flex items-center gap-2 text-xl font-bold text-ink"><MessageCircle className="h-5 w-5 text-brand" />{t('demo.p.title')}</h2>
        <p className="mt-1 text-sm text-slate-600">{t('demo.p.desc')}</p>
      </div>
      <ul className="space-y-3">
        {PROMPTS.map((p, i) => (
          <li key={p.lang} className="rounded-2xl bg-slate-50 p-3.5">
            <Badge variant="neutral">{p.lang}</Badge>
            <p className="mt-2 text-[15px] leading-relaxed text-ink">{p.text}</p>
            <div className="mt-2.5 flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" iconLeft={copied === i ? <Check className="h-4 w-4 text-success" /> : <Copy className="h-4 w-4" />} onClick={() => copy(i)} aria-live="polite">{copied === i ? t('demo.p.copied') : t('demo.p.copy')}</Button>
              <ButtonLink size="sm" variant="ghost" href={`/advisor/?q=${encodeURIComponent(p.text)}`} iconRight={<ExternalLink className="h-4 w-4" />}>{t('demo.p.open')}</ButtonLink>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/* ------------------------------------------------------------- quick links */
function QuickLinks() {
  const { t } = useI18n();
  const items = useMemo(() => [
    { href: '/advisor/', k: 'advisor', icon: <MessagesSquare className="h-6 w-6" /> },
    { href: '/quote/', k: 'quote', icon: <Wallet className="h-6 w-6" /> },
    { href: '/whatsapp/', k: 'wa', icon: <MessageCircle className="h-6 w-6" /> },
    { href: '/partner/', k: 'partner', icon: <Handshake className="h-6 w-6" /> },
    { href: '/privacy/', k: 'privacy', icon: <ScrollText className="h-6 w-6" /> },
    { href: API_DOCS_URL, k: 'api', icon: <BookOpen className="h-6 w-6" />, ext: true },
  ] as const, []);
  return (
    <section aria-labelledby="ql-h" className="space-y-3">
      <h2 id="ql-h" className="text-xl font-bold text-ink">{t('demo.links.title')}</h2>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((it) => {
          const body = (
            <Card interactive className="flex h-full items-center gap-4 !p-4">
              <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl text-brand ring-1 ring-brand/40">{it.icon}</span>
              <span className="min-w-0 flex-1"><span className="block font-bold text-ink">{t(`demo.l.${it.k}.t` as 'demo.l.api.t')}</span><span className="block text-sm text-slate-600">{t(`demo.l.${it.k}.d` as 'demo.l.api.d')}</span></span>
              {'ext' in it && <ExternalLink className="h-4 w-4 shrink-0 text-slate-400" />}
            </Card>
          );
          return 'ext' in it
            ? <a key={it.k} href={it.href} target="_blank" rel="noopener noreferrer" className="block rounded-2xl">{body}</a>
            : <Link key={it.k} href={it.href} className="block rounded-2xl">{body}</Link>;
        })}
      </div>
    </section>
  );
}
