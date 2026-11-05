'use client';
import { useState } from 'react';
import { Lock, Trash2 } from 'lucide-react';
import Link from 'next/link';
import { Button, Card, Modal } from '@/components/ui';
import { useI18n } from '@/i18n';

export function PrivacyControls({ onWithdraw }: { onWithdraw: () => Promise<void> }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await onWithdraw(); setOpen(false); } finally { setBusy(false); } };
  return (
    <Card tone="soft" className="space-y-3">
      <h3 className="flex items-center gap-2 text-base font-bold text-ink"><Lock className="h-5 w-5 text-slate-500" aria-hidden />{t('kyc.p.title')}</h3>
      <p className="text-sm leading-relaxed text-slate-700">{t('kyc.p.note')}</p>
      <Button variant="secondary" size="sm" block iconLeft={<Trash2 className="h-4 w-4" />} onClick={() => setOpen(true)}>{t('kyc.p.withdraw')}</Button>
      <Link href="/privacy/" className="inline-flex min-h-[44px] items-center text-sm font-semibold text-ink underline underline-offset-4">{t('kyc.p.policy')}</Link>
      <Modal open={open} onClose={() => !busy && setOpen(false)} title={t('kyc.p.confirmTitle')} closeLabel={t('common.btn.close')} variant="sheet"
        footer={<div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="secondary" onClick={() => setOpen(false)} disabled={busy}>{t('common.btn.cancel')}</Button>
          <Button variant="danger" loading={busy} onClick={go}>{t('kyc.p.confirm')}</Button>
        </div>}>
        <p className="leading-relaxed text-slate-700">{t('kyc.p.confirmBody')}</p>
      </Modal>
    </Card>
  );
}
