'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowRight, Check, ChevronUp, FileText, MapPin, Users } from 'lucide-react';
import { Badge, BottomSheet, Button, ButtonLink, Card, EmptyState, ErrorBanner, Skeleton, statusVariant, useToast, formatINR } from '@/components/ui';
import { useI18n } from '@/i18n';
import { ApiError, catalogue, errorKey, quotes } from '@/lib/api';
import {
  BASE_IDS, dependentIds, hasBlockingIssue, isSensibleExtra, metaFromLine, metaFromProduct, slug, toCartLines,
  type CartRow, type CatalogueProduct, type LineMeta, type Quote,
} from '@/lib/api-quote';
import { useJourney } from '@/lib/journey';
import { formatDate } from '@/lib/utils';
import type { LanguageCode } from '@/lib/types';
import { AddonCard, LineCard, ReadOnlyLine, SoftNote } from './LineCard';
import { ContractPicker } from './ContractPicker';
import { QuoteActions } from './QuoteActions';
import { QuoteSummary } from './QuoteSummary';

const CAT_ORDER = ['connectivity', 'communication', 'cloudproductivity', 'security', 'iotphysical'];
const catRank = (c: string) => { const i = CAT_ORDER.indexOf(slug(c)); return i < 0 ? 99 : i; };

export function QuoteLoading() {
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_380px]" aria-busy>
      <div className="space-y-4"><Skeleton className="h-24 w-full" /><Skeleton className="h-36 w-full" /><Skeleton className="h-36 w-full" /><Skeleton className="h-36 w-full" /></div>
      <Skeleton className="hidden h-96 w-full lg:block" />
    </div>
  );
}

export function QuoteHeader({ quote }: { quote: Quote }) {
  const { t, tx, lang } = useI18n();
  const p = quote.profile;
  const seg = p.segment ? tx(`quote.seg.${p.segment}`) : null;
  return (
    <header className="mb-6">
      <div className="flex flex-wrap items-center gap-2">
        {seg && <Badge variant="brand">{seg}</Badge>}
        <Badge variant={statusVariant(quote.status)}>{tx(`quote.status.${quote.status}`)}</Badge>
      </div>
      <h1 className="mt-2 break-words text-2xl font-extrabold leading-tight text-ink sm:text-3xl">{p.business_name || t('quote.title')}</h1>
      <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-600">
        {p.city && <span className="inline-flex items-center gap-1"><MapPin className="h-4 w-4" aria-hidden />{p.city}</span>}
        {p.employee_count ? <span className="inline-flex items-center gap-1"><Users className="h-4 w-4" aria-hidden />{t('quote.meta.people', { n: p.employee_count })}</span> : null}
        <span className="inline-flex items-center gap-1"><FileText className="h-4 w-4" aria-hidden />{quote.quote_id}</span>
        <span>{t('quote.valid', { date: formatDate(quote.valid_until, lang === 'en' ? 'en-IN' : lang) })}</span>
      </p>
    </header>
  );
}

export default function QuoteBuilder() {
  const { t, tx, lang } = useI18n();
  const sp = useSearchParams();
  const router = useRouter();
  const toast = useToast();
  const journey = useJourney();
  const idParam = sp.get('id');
  const id = idParam ?? (journey.ready ? journey.quoteId : null);

  const [quote, setQuote] = useState<Quote | null>(null);
  const [loadErr, setLoadErr] = useState<unknown>(null);
  const [rows, setRows] = useState<CartRow[]>([]);
  const [metas, setMetas] = useState<Record<string, LineMeta>>({});
  const [months, setMonths] = useState(12);
  const [priced, setPriced] = useState<Quote | null>(null);
  const [updating, setUpdating] = useState(false);
  const [priceErr, setPriceErr] = useState(false);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [products, setProducts] = useState<CatalogueProduct[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [accepting, setAccepting] = useState(false);
  const touched = useRef(false);
  const latest = useRef({ rows, months });
  const pricedRef = useRef<Quote | null>(null);
  latest.current = { rows, months };

  // ---- load quote + catalogue
  const load = useCallback(async () => {
    if (!id) return;
    setLoadErr(null); setQuote(null);
    try {
      const q = (await quotes.get(id, lang)) as Quote;
      setQuote(q); setPriced(q); setMonths(q.contract_months);
      setRows(q.lines.map((l) => ({ product_id: l.product_id, quantity: l.quantity, on: true })));
      setMetas(Object.fromEntries(q.lines.map((l) => [l.product_id, metaFromLine(l)])));
      touched.current = false;
    } catch (e) { setLoadErr(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    catalogue.products(lang).then((r) => setProducts(Array.isArray(r) ? r : r.products)).catch(() => setProducts([]));
  }, [lang]);
  useEffect(() => {
    if (!quote) return;
    journey.update({ quoteId: quote.quote_id, ...(journey.journeyId || !quote.journey_id ? {} : { journeyId: quote.journey_id }) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quote?.quote_id]);

  const editable = quote?.status === 'draft';
  const enabled = useMemo(() => rows.filter((r) => r.on), [rows]);
  const empty = enabled.length === 0;

  // ---- live repricing (debounced 250ms)
  useEffect(() => {
    if (!quote || !editable) return;
    if (empty) { setUpdating(false); return; }
    const ac = new AbortController();
    setUpdating(true);
    const timer = setTimeout(async () => {
      try {
        const r = (await quotes.preview({ profile: { ...quote.profile, preferred_language: lang as LanguageCode }, lines: toCartLines(rows), contract_months: months, language: lang }, ac.signal)) as Quote;
        if (ac.signal.aborted) return;
        setPriced(r); setPriceErr(false);
        setMetas((m) => ({ ...m, ...Object.fromEntries(r.lines.map((l) => [l.product_id, { ...metaFromLine(l), reason: l.reason ?? m[l.product_id]?.reason }])) }));
        if (r.contract_months !== months) setMonths(r.contract_months);
      } catch { if (!ac.signal.aborted) setPriceErr(true); }
      finally { if (!ac.signal.aborted) setUpdating(false); }
    }, 250);
    return () => { clearTimeout(timer); ac.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, months, quote?.quote_id, editable, lang]);

  // ---- persist draft (debounced 800ms)
  const persist = useCallback(async () => {
    if (!quote) return;
    const { rows: r, months: m } = latest.current;
    const lines = toCartLines(r);
    if (!lines.length || hasBlockingIssue(pricedRef.current)) return; // never persist an invalid cart
    setSaveState('saving');
    try { await quotes.update(quote.quote_id, { lines, contract_months: m, language: lang }); setSaveState('saved'); }
    catch (e) { setSaveState('error'); throw e; }
  }, [quote]);
  useEffect(() => {
    if (!quote || !editable || !touched.current) return;
    const timer = setTimeout(() => { persist().catch(() => {}); }, 800);
    return () => clearTimeout(timer);
  }, [rows, months, quote, editable, persist]);

  /** Save unsaved edits now (before the PDF or share link is used); errors leave the last saved version in place. */
  const flushEdits = useCallback(async () => {
    if (editable && touched.current) { try { await persist(); } catch { /* the PDF shows the last saved version */ } }
  }, [editable, persist]);

  // ---- edits
  const edit = (fn: (r: CartRow[]) => CartRow[]) => { touched.current = true; setRows(fn); };
  const setOn = (pid: string, on: boolean) => edit((r) => r.map((x) => (x.product_id === pid ? { ...x, on } : x)));
  const setQty = (pid: string, quantity: number) => edit((r) => r.map((x) => (x.product_id === pid ? { ...x, quantity } : x)));
  const addProduct = (p: CatalogueProduct) => {
    setMetas((m) => ({ ...m, [p.product_id]: metaFromProduct(p) }));
    edit((r) => [...r, { product_id: p.product_id, quantity: 1, on: true }]);
  };
  const changeMonths = (m: number) => { touched.current = true; setMonths(m); };

  pricedRef.current = priced;
  const issues = priced?.issues ?? [];
  const deps = dependentIds(issues).filter((pid) => rows.some((r) => r.on && r.product_id === pid));
  const offBase = rows.filter((r) => !r.on && BASE_IDS.includes(r.product_id));
  const nameOf = (pid: string) => metas[pid]?.product_name ?? pid;
  const lineIssues = (pid: string) => issues.filter((i) => i.product_id === pid && i.code !== 'REQUIRES_BASE' && i.code !== 'CONTRACT_TOO_SHORT');

  const grouped = useMemo(() => {
    const g = new Map<string, CartRow[]>();
    rows.forEach((r) => { const c = metas[r.product_id]?.category ?? ''; g.set(c, [...(g.get(c) ?? []), r]); });
    return Array.from(g.entries()).sort((a, b) => catRank(a[0]) - catRank(b[0]));
  }, [rows, metas]);

  const extras = useMemo(() => {
    if (!quote) return [];
    const inCart = new Set(rows.map((r) => r.product_id));
    const on = new Set(rows.filter((r) => r.on).map((r) => r.product_id));
    const hasBase = rows.some((r) => BASE_IDS.includes(r.product_id)); // one primary connection is enough
    return products.filter((p) => !inCart.has(p.product_id) && !(hasBase && BASE_IDS.includes(p.product_id)) && isSensibleExtra(p, quote.profile, on));
  }, [products, rows, quote]);

  const driver = useMemo(() => {
    const ls = (priced?.lines ?? []).filter((l) => l.min_contract_months >= (priced?.min_contract_months_required ?? 99));
    return ls[0]?.product_name;
  }, [priced]);

  // ---- accept
  const blocked = hasBlockingIssue(priced) || empty || updating || priceErr;
  const accept = async () => {
    if (!quote) return;
    setAccepting(true);
    try {
      if (editable) {
        if (touched.current) await persist();
        const a = await quotes.accept(quote.quote_id, lang);
        setQuote(a as Quote);
      }
      journey.update({ quoteId: quote.quote_id });
      const jid = journey.journeyId ?? quote.journey_id;
      router.push(`/kyc/?quote=${encodeURIComponent(quote.quote_id)}${jid ? `&journey=${encodeURIComponent(jid)}` : ''}`);
    } catch (e) {
      setAccepting(false);
      toast.push({ title: t(errorKey(e)), description: e instanceof ApiError ? e.detail : undefined, variant: 'error' });
    }
  };

  // ---- states
  if (journey.ready === false && !idParam) return <QuoteLoading />;
  if (!id) {
    return (
      <EmptyState icon={<FileText className="h-7 w-7" />} title={t('quote.empty.title')} description={t('quote.empty.desc')}
        action={<ButtonLink href="/advisor/" size="lg" iconRight={<ArrowRight className="h-5 w-5" />}>{t('quote.empty.cta')}</ButtonLink>} />
    );
  }
  if (loadErr) {
    const nf = loadErr instanceof ApiError && loadErr.isNotFound;
    return nf ? (
      <EmptyState icon={<FileText className="h-7 w-7" />} title={t('quote.err.notFound')} description={t('quote.empty.desc')}
        action={<ButtonLink href="/advisor/" size="lg">{t('quote.empty.cta')}</ButtonLink>} />
    ) : <ErrorBanner message={t(errorKey(loadErr))} onRetry={load} retryLabel={t('common.btn.retry')} />;
  }
  if (!quote || !priced) return <QuoteLoading />;

  const hasGst = quote.profile.has_gstin;
  const shownExtras = showAll ? extras : extras.slice(0, 6);
  const ctaLabel = editable ? t('quote.act.accept') : t('quote.act.continueKyc');

  const acceptBtn = (short?: boolean) => (
    <Button data-testid="quote-accept" size="lg" block loading={accepting} disabled={editable && blocked} onClick={accept} iconRight={<ArrowRight className="h-5 w-5" aria-hidden />}>
      {short ? (editable ? t('quote.act.acceptShort') : t('quote.act.continueKyc')) : ctaLabel}
    </Button>
  );
  const summaryExtras = (
    <div className="space-y-3">
      {acceptBtn()}
      {editable && blocked && !empty && !updating && !priceErr && <p className="text-center text-sm text-warning">{t('quote.act.fix')}</p>}
      {/* The saved quote, not `priced`: live repricing returns an unsaved preview (quote_id "PREVIEW", no share token),
          which broke the PDF link and the share link. flushEdits saves pending edits first so both show the screen. */}
      <QuoteActions quote={quote} beforeOpen={flushEdits} />
    </div>
  );

  return (
    <div>
      <QuoteHeader quote={quote} />
      {!editable && <SoftNote tone="info" className="mb-5">{t('quote.locked.note', { status: tx(`quote.status.${quote.status}`).toLowerCase() })}</SoftNote>}
      {priceErr && <ErrorBanner className="mb-5" tone="warning" message={t('quote.err.price')} onRetry={() => setMonths((m) => m)} retryLabel={t('common.btn.retry')} />}

      <div className="grid items-start gap-6 pb-28 lg:grid-cols-[minmax(0,1fr)_380px] lg:pb-0">
        <div className="min-w-0 space-y-8">
          {/* Recommended */}
          <section aria-labelledby="reco-h">
            <h2 id="reco-h" className="text-xl font-bold text-ink">{t('quote.reco.title')}</h2>
            {editable && <p className="mt-1 text-slate-600">{t('quote.reco.sub')}</p>}

            {deps.length > 0 && (
              <SoftNote className="mt-4">
                <p className="font-semibold">{t('quote.dep.msg', { names: deps.map(nameOf).join(', ') })}</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" onClick={() => deps.forEach((d) => setOn(d, false))}>{t('quote.dep.remove')}</Button>
                  {offBase.length > 0 && <Button size="sm" onClick={() => setOn(offBase[0].product_id, true)}>{t('quote.dep.keep', { name: nameOf(offBase[0].product_id) })}</Button>}
                </div>
              </SoftNote>
            )}

            <div className="mt-5 space-y-6">
              {grouped.map(([cat, list]) => (
                <div key={cat}>
                  <h3 className="mb-2 text-sm font-bold uppercase tracking-wide text-slate-500">{tx(`quote.cat.${slug(cat)}`) === `quote.cat.${slug(cat)}` ? cat : tx(`quote.cat.${slug(cat)}`)}</h3>
                  <ul className="space-y-3">
                    {list.map((r) => {
                      const meta = metas[r.product_id];
                      if (!meta) return null;
                      const pl = priced.lines.find((l) => l.product_id === r.product_id);
                      return editable ? (
                        <LineCard key={r.product_id} meta={meta} quantity={r.quantity} on={r.on} priced={r.on ? pl : undefined} issues={lineIssues(r.product_id)}
                          onToggle={(v) => setOn(r.product_id, v)} onQty={(n) => setQty(r.product_id, n)} />
                      ) : pl ? <ReadOnlyLine key={r.product_id} line={pl} /> : null;
                    })}
                  </ul>
                </div>
              ))}
            </div>
          </section>

          {/* Add more */}
          {editable && (
            <section aria-labelledby="add-h">
              <h2 id="add-h" className="text-xl font-bold text-ink">{t('quote.add.title')}</h2>
              <p className="mt-1 text-slate-600">{t('quote.add.sub')}</p>
              {extras.length === 0 ? (
                <p className="mt-4 rounded-xl bg-slate-100 p-4 text-sm text-slate-600">{t('quote.add.none')}</p>
              ) : (
                <>
                  <ul className="mt-4 grid gap-3 md:grid-cols-2">
                    {shownExtras.map((p) => (
                      <AddonCard key={p.product_id} meta={metaFromProduct(p)} description={p.description} gated={p.requires_gstin && hasGst === false} onAdd={() => addProduct(p)} />
                    ))}
                  </ul>
                  {extras.length > 6 && (
                    <Button variant="ghost" className="mt-3" onClick={() => setShowAll((v) => !v)}>
                      {showAll ? t('quote.add.less') : t('quote.add.more', { n: extras.length - 6 })}
                    </Button>
                  )}
                </>
              )}
            </section>
          )}

          {/* Contract */}
          {editable && (
            <section aria-labelledby="ct-h">
              <h2 id="ct-h" className="text-xl font-bold text-ink">{t('quote.contract.title')}</h2>
              <p className="mb-4 mt-1 text-slate-600">{t('quote.contract.sub')}</p>
              <ContractPicker value={months} minRequired={priced.min_contract_months_required} driverName={driver} onChange={changeMonths}
                savings={Object.fromEntries((priced.term_options ?? []).map((o) => [o.months, o.discount_pct]))} />
            </section>
          )}
        </div>

        {/* Desktop summary */}
        <aside className="hidden lg:sticky lg:top-24 lg:block">
          <QuoteSummary quote={priced} updating={updating} empty={empty}>{summaryExtras}</QuoteSummary>
          {editable && saveState !== 'idle' && (
            <p className="mt-2 text-center text-xs text-slate-500" role="status">
              {saveState === 'saving' ? t('quote.saving') : saveState === 'saved' ? <span className="inline-flex items-center gap-1"><Check className="h-3 w-3 text-success" />{t('quote.saved')}</span> : t('quote.err.save')}
            </p>
          )}
        </aside>
      </div>

      {/* Mobile sticky bar + sheet */}
      <div className="fixed inset-x-0 bottom-0 z-40 border-t border-slate-200 bg-white/95 px-4 pt-3 pb-safe shadow-pop backdrop-blur lg:hidden">
        <div className="mx-auto flex max-w-2xl items-center gap-3">
          <button type="button" onClick={() => setSheet(true)} className="min-w-0 flex-1 text-left" aria-haspopup="dialog">
            <span className={`block text-2xl font-extrabold leading-none tabular-nums text-ink transition-opacity ${updating ? 'opacity-50' : ''}`}>{empty ? '–' : formatINR(priced.monthly_total_inr)}</span>
            <span className="mt-1 flex items-center gap-1 text-xs font-medium text-slate-600"><ChevronUp className="h-3.5 w-3.5" aria-hidden />{t('quote.sum.details')}</span>
          </button>
          <div className="w-[48%] max-w-[220px]">{acceptBtn(true)}</div>
        </div>
      </div>
      <BottomSheet open={sheet} onClose={() => setSheet(false)} title={t('quote.sum.title')} closeLabel={t('common.btn.close')}>
        <QuoteSummary quote={priced} updating={updating} empty={empty} className="!p-0 shadow-none">{summaryExtras}</QuoteSummary>
      </BottomSheet>
    </div>
  );
}
