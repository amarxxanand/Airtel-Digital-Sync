'use client';
import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { ArrowRight, Pencil, Smartphone } from 'lucide-react';
import { Button, Card, ButtonLink, ErrorBanner } from '@/components/ui';
import { useI18n } from '@/i18n';
import { ApiError, errorKey } from '@/lib/api';
import { kycApi, type KycApplication } from '@/lib/api-kyc';
import { useJourney } from '@/lib/journey';

const maskPhone = (d: string) => `${d.slice(0, 2)}${'*'.repeat(6)}${d.slice(-2)}`;

export function OrderPanel({ app }: { app: KycApplication }) {
  const { t } = useI18n();
  const router = useRouter();
  const journey = useJourney();
  const [raw, setRaw] = useState('');
  const [editing, setEditing] = useState(true);
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const quoteId = app.quote_id ?? null;
  const digits = raw.replace(/\D/g, '').replace(/^91(?=\d{10}$)/, '');
  const valid = /^[6-9]\d{9}$/.test(digits);

  if (!quoteId) {
    return (
      <Card tone="soft" className="space-y-3">
        <h3 className="text-lg font-bold text-ink">{t('kyc.o.noQuote')}</h3>
        <p className="text-sm leading-relaxed text-slate-700">{t('kyc.o.noQuoteDesc')}</p>
        <ButtonLink href="/advisor/" block iconRight={<ArrowRight className="h-4 w-4" />}>{t('kyc.o.noQuoteCta')}</ButtonLink>
      </Card>
    );
  }

  const place = async () => {
    if (raw && !valid) { setBad(true); setEditing(true); return; }
    setBusy(true); setErr(null);
    const body = { quote_id: quoteId, kyc_application_id: app.application_id, ...(valid ? { contact_phone: `+91${digits}` } : {}) };
    try {
      let order;
      try { order = await kycApi.createOrder(body); }
      catch (e) {
        // The quote must be accepted before ordering; accept it on the customer's behalf (they just completed KYC) and retry once.
        if (e instanceof ApiError && e.status === 409 && /accepted/i.test(e.detail)) { await kycApi.acceptQuote(quoteId); order = await kycApi.createOrder(body); }
        else throw e;
      }
      journey.update({ trackingToken: order.tracking_token });
      router.push(`/track/?t=${encodeURIComponent(order.tracking_token)}`);
    } catch (e) {
      setErr(e instanceof ApiError && e.status >= 400 && e.status < 500 ? e.detail : t(errorKey(e)));
      setBusy(false);
    }
  };

  return (
    <Card className="space-y-4 ring-2 ring-success/30">
      <div>
        <h3 className="text-lg font-bold text-ink">{t('kyc.o.title')}</h3>
        <p className="mt-1 text-sm leading-relaxed text-slate-700">{t('kyc.o.sub')}</p>
      </div>
      <div>
        <label htmlFor="kyc-phone" className="mb-1.5 block text-sm font-semibold text-ink">{t('kyc.o.phone')}</label>
        {valid && !editing ? (
          <div className="flex min-h-[48px] items-center justify-between gap-3 rounded-xl bg-slate-50 px-4 ring-1 ring-slate-200">
            <span className="flex items-center gap-2 font-mono font-semibold text-ink"><Smartphone className="h-4 w-4 text-slate-500" aria-hidden />+91 {maskPhone(digits)}</span>
            <button type="button" onClick={() => setEditing(true)} className="inline-flex min-h-[44px] items-center gap-1 text-sm font-semibold text-brand"><Pencil className="h-4 w-4" />{t('kyc.o.edit')}</button>
          </div>
        ) : (
          <div className="flex min-h-[48px] items-center rounded-xl bg-white ring-1 ring-slate-300 focus-within:ring-2 focus-within:ring-brand">
            <span className="pl-4 font-semibold text-slate-600">+91</span>
            <input id="kyc-phone" type="tel" inputMode="numeric" autoComplete="tel-national" maxLength={14} value={raw} aria-invalid={bad} aria-describedby="kyc-phone-hint"
              onChange={(e) => { setRaw(e.target.value); setBad(false); }}
              onBlur={() => { if (!raw) return; if (valid) setEditing(false); else setBad(true); }}
              className="min-h-[48px] w-full bg-transparent px-3 text-base outline-none" placeholder="98765 43210" />
          </div>
        )}
        <p id="kyc-phone-hint" className={bad ? 'mt-1.5 text-sm font-medium text-danger' : 'mt-1.5 text-xs text-slate-600'}>{bad ? t('kyc.o.phoneBad') : t('kyc.o.phoneHint')}</p>
      </div>
      {err && <ErrorBanner message={err} />}
      <Button data-testid="order-place" block size="lg" loading={busy} onClick={place} iconRight={<ArrowRight className="h-5 w-5" />}>{t('kyc.o.place')}</Button>
    </Card>
  );
}
