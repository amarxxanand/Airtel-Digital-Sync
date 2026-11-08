'use client';
import { useEffect, useState } from 'react';
import { Check, Copy, Handshake, MessageCircle } from 'lucide-react';
import { Button, ButtonLink, Card, CardTitle, ErrorBanner, Skeleton, useToast } from '@/components/ui';
import { useI18n } from '@/i18n';
import { errorKey } from '@/lib/api';
import { partnerApi, type PartnerInfo, type ReferralLink } from '@/lib/api-partner';

export function ReferralCard({ partner }: { partner: PartnerInfo }) {
  const { t } = useI18n();
  const toast = useToast();
  const [ref, setRef] = useState<ReferralLink | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    setRef(null); setErr(null);
    partnerApi.referral(partner.code).then(setRef).catch((e) => setErr(t(errorKey(e))));
  }, [partner.code, t]);

  const copy = async () => {
    if (!ref) return;
    try { await navigator.clipboard.writeText(ref.url); setCopied(true); toast.push({ title: t('partner.ref.copied'), variant: 'success' }); setTimeout(() => setCopied(false), 2000); }
    catch { toast.push({ title: ref.url }); }
  };
  const waHref = ref ? `https://wa.me/?text=${encodeURIComponent(t('partner.ref.shareText', { url: ref.url }))}` : '#';

  return (
    <Card className="h-full">
      <CardTitle>{t('partner.ref.title')}</CardTitle>
      <p className="mt-1 text-sm text-slate-600">{t('partner.ref.sub')}</p>
      {err && <ErrorBanner className="mt-3" message={err} />}
      {!ref && !err && <Skeleton className="mt-4 h-48 w-full" />}
      {ref && (
        <div className="mt-4 flex flex-col items-center gap-4">
          <div role="img" aria-label={t('partner.ref.qr')} className="theme-light h-40 w-40 shrink-0 rounded-2xl border border-slate-200 bg-white p-2 [&>svg]:h-full [&>svg]:w-full" dangerouslySetInnerHTML={{ __html: ref.qr_svg }} />
          <code className="w-full break-all rounded-xl bg-slate-100 px-3 py-2 text-center text-xs text-slate-700">{ref.url}</code>
          <div className="grid w-full grid-cols-2 gap-2">
            <Button variant="secondary" iconLeft={copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} onClick={copy}>{t('partner.ref.copy')}</Button>
            <a href={waHref} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-3 text-sm font-semibold text-ink hover:bg-slate-50"><MessageCircle className="h-4 w-4" />{t('partner.ref.share')}</a>
          </div>
          <ButtonLink block href={`/advisor/?assisted=1&ref=${encodeURIComponent(partner.code)}`} iconLeft={<Handshake className="h-4 w-4" />}>{t('partner.ref.assist')}</ButtonLink>
        </div>
      )}
    </Card>
  );
}
