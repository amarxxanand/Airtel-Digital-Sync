'use client';
import { useState } from 'react';
import { Check, Copy, FileDown, MessageCircle, Share2 } from 'lucide-react';
import { Button, Modal, buttonClasses } from '@/components/ui';
import { useI18n } from '@/i18n';
import { quotes } from '@/lib/api';
import { shareLink, type Quote } from '@/lib/api-quote';

/** Download PDF (new tab) + Share modal (copy link, WhatsApp). */
export function QuoteActions({ quote, className }: { quote: Quote; className?: string }) {
  const { t, lang } = useI18n();
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const link = shareLink(quote);
  const name = quote.profile.business_name ? ` ${quote.profile.business_name}` : '';
  const wa = `https://wa.me/?text=${encodeURIComponent(`${t('quote.share.msg')}${name} ${link}`)}`;

  const copy = async () => {
    try { await navigator.clipboard.writeText(link); } catch {
      const el = document.getElementById('quote-share-link') as HTMLInputElement | null;
      el?.select(); try { document.execCommand('copy'); } catch { /* ignore */ }
    }
    setCopied(true); setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className={className}>
      <div className="grid grid-cols-2 gap-2">
        <a href={quotes.pdfUrl(quote.quote_id, lang)} target="_blank" rel="noopener noreferrer" className={buttonClasses({ variant: 'secondary', size: 'sm', block: true })}>
          <FileDown className="h-4 w-4" aria-hidden />{t('quote.act.pdf')}
        </a>
        <Button variant="secondary" size="sm" block iconLeft={<Share2 className="h-4 w-4" aria-hidden />} onClick={() => setOpen(true)}>{t('quote.act.share')}</Button>
      </div>
      <Modal open={open} onClose={() => setOpen(false)} variant="sheet" title={t('quote.share.title')} closeLabel={t('common.btn.close')}>
        <p className="text-slate-600">{t('quote.share.desc')}</p>
        <input id="quote-share-link" readOnly value={link} onFocus={(e) => e.currentTarget.select()} aria-label={t('quote.share.title')}
          className="mt-4 h-12 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 text-sm text-slate-700" />
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          <Button variant="secondary" block onClick={copy} iconLeft={copied ? <Check className="h-5 w-5 text-success" aria-hidden /> : <Copy className="h-5 w-5" aria-hidden />}>
            {copied ? t('quote.share.copied') : t('quote.share.copy')}
          </Button>
          <a href={wa} target="_blank" rel="noopener noreferrer" className={buttonClasses({ block: true, className: '!bg-[#128C7E] hover:!bg-[#0e6e63]' })}>
            <MessageCircle className="h-5 w-5" aria-hidden />{t('quote.share.whatsapp')}
          </a>
        </div>
      </Modal>
    </div>
  );
}
