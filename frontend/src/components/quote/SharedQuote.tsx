'use client';
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { ArrowRight, Eye, FileText } from 'lucide-react';
import { ButtonLink, EmptyState, ErrorBanner } from '@/components/ui';
import { useI18n } from '@/i18n';
import { ApiError, errorKey, quotes } from '@/lib/api';
import { slug, type Quote } from '@/lib/api-quote';
import { ReadOnlyLine, SoftNote } from './LineCard';
import { QuoteHeader, QuoteLoading } from './QuoteBuilder';
import { QuoteActions } from './QuoteActions';
import { QuoteSummary } from './QuoteSummary';

/** /q/?t=<share_token>: read-only quote + CTA to the advisor. */
export default function SharedQuote() {
  const { t, tx, lang } = useI18n();
  const token = useSearchParams().get('t');
  const [quote, setQuote] = useState<Quote | null>(null);
  const [err, setErr] = useState<unknown>(null);

  const load = useCallback(() => {
    if (!token) return;
    setErr(null);
    quotes.shared(token, lang).then((q) => setQuote(q as Quote)).catch(setErr);
  }, [token, lang]);
  useEffect(load, [load]);

  const cta = (
    <div className="rounded-2xl bg-brand-soft p-4 ring-1 ring-brand-ring/60">
      <p className="text-sm text-slate-700">{t('quote.shared.ctaSub')}</p>
      <ButtonLink href="/advisor/" size="lg" block className="mt-3" iconRight={<ArrowRight className="h-5 w-5" aria-hidden />}>{t('quote.shared.cta')}</ButtonLink>
    </div>
  );

  if (!token || (err instanceof ApiError && err.isNotFound)) {
    return <EmptyState icon={<FileText className="h-7 w-7" />} title={t('quote.err.notFound')} description={t('quote.shared.invalid')} action={<ButtonLink href="/advisor/" size="lg">{t('quote.shared.cta')}</ButtonLink>} />;
  }
  if (err) return <ErrorBanner message={t(errorKey(err))} onRetry={load} retryLabel={t('common.btn.retry')} />;
  if (!quote) return <QuoteLoading />;

  const groups = new Map<string, Quote['lines']>();
  quote.lines.forEach((l) => groups.set(l.category, [...(groups.get(l.category) ?? []), l]));

  return (
    <div>
      <SoftNote tone="info" className="mb-5"><span className="inline-flex items-center gap-2"><Eye className="h-4 w-4" aria-hidden />{t('quote.shared.banner')}</span></SoftNote>
      <QuoteHeader quote={quote} />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="min-w-0 space-y-6">
          {Array.from(groups.entries()).map(([cat, ls]) => (
            <div key={cat}>
              <h3 className="mb-2 text-sm font-bold uppercase tracking-wide text-slate-500">{tx(`quote.cat.${slug(cat)}`) === `quote.cat.${slug(cat)}` ? cat : tx(`quote.cat.${slug(cat)}`)}</h3>
              <ul className="space-y-3">{ls.map((l) => <ReadOnlyLine key={l.product_id} line={l} />)}</ul>
            </div>
          ))}
          <div className="lg:hidden">{cta}</div>
        </div>
        <aside className="space-y-4 lg:sticky lg:top-24">
          <QuoteSummary quote={quote}><QuoteActions quote={quote} /></QuoteSummary>
          <div className="hidden lg:block">{cta}</div>
        </aside>
      </div>
    </div>
  );
}
