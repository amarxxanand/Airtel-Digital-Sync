'use client';
import { useRef, useState } from 'react';
import { AlertTriangle, Camera, CheckCircle2, FileText, FileUp, RefreshCw, ShieldCheck, XCircle } from 'lucide-react';
import { Badge, Button, Card } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/utils';
import type { DocType, KycDocument } from '@/lib/api-kyc';
import { DOC_FIELDS, fieldValue } from './helpers';

export interface UploadState { status: 'uploading' | 'reading' | 'error'; pct: number; name?: string; error?: string }

const ICONS: Record<DocType, typeof FileText> = { gst_certificate: FileText, udyam_certificate: FileText, signatory_id: ShieldCheck, address_proof: FileText };

export function ConfDot({ v }: { v: number | undefined }) {
  const { t } = useI18n();
  if (v === undefined) return null;
  const pct = Math.round(v * 100);
  const tone = v >= 0.85 ? 'text-success' : v >= 0.6 ? 'text-warning' : 'text-danger';
  return <span className={cn('whitespace-nowrap text-xs font-semibold tabular-nums', tone)} title={t('kyc.d.conf', { pct })}>{pct}%</span>;
}

export function DocCard({ type, doc, state, preview, onFile, disabled, optional }: {
  type: DocType; doc?: KycDocument; state?: UploadState; preview?: string; onFile: (f: File) => void; disabled?: boolean; optional?: boolean;
}) {
  const { t, tx } = useI18n();
  const cam = useRef<HTMLInputElement>(null);
  const pick = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const Icon = ICONS[type];
  const title = tx(`kyc.d.${type}`);
  const busy = state?.status === 'uploading' || state?.status === 'reading';
  const wrong = !!doc && !!doc.detected_type && doc.detected_type !== 'unknown' && doc.detected_type !== type;
  const bad = !!doc && (!doc.readable || !!doc.error || doc.quality?.is_blurry);
  const showFields = !!doc && doc.readable;

  const handle = (f: File | undefined | null) => { if (f) onFile(f); };
  const drop = (e: React.DragEvent) => { e.preventDefault(); setOver(false); if (!disabled && !busy) handle(e.dataTransfer.files?.[0]); };

  return (
    <Card
      className={cn('relative transition-colors', over && 'ring-2 ring-brand', wrong || bad ? 'ring-1 ring-warning/50' : '')}
      onDragOver={(e) => { e.preventDefault(); if (!disabled && !busy) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
      data-doc={type}
    >
      <div className="flex items-start gap-3">
        <div className="grid h-12 w-12 shrink-0 place-items-center overflow-hidden rounded-xl bg-slate-100 text-slate-500">
          {preview ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={preview} alt="" className="h-full w-full object-cover" /> : <Icon className="h-6 w-6" aria-hidden />}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-bold leading-snug text-ink">{title}</h3>
            {optional && !doc && <Badge>{t('kyc.d.optional')}</Badge>}
            {doc && !wrong && !bad && <Badge variant="success" icon={<CheckCircle2 className="h-3.5 w-3.5" />}>{t('kyc.d.readOk')}</Badge>}
          </div>
          {optional && !doc && <p className="mt-0.5 text-sm text-slate-600">{t('kyc.d.udyamHint')}</p>}
        </div>
      </div>

      {busy && (
        <div className="mt-4" role="status" aria-live="polite">
          <div className="mb-1.5 flex items-center justify-between text-sm font-medium text-slate-700">
            <span className="truncate">{state?.status === 'reading' ? t('kyc.d.reading') : t('kyc.d.uploading', { pct: state?.pct ?? 0 })}</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-slate-200">
            <div className={cn('h-full rounded-full bg-brand transition-all duration-300', state?.status === 'reading' && 'animate-pulse')} style={{ width: `${state?.status === 'reading' ? 100 : state?.pct ?? 0}%` }} />
          </div>
        </div>
      )}

      {state?.status === 'error' && (
        <p role="alert" className="mt-4 flex items-start gap-2 rounded-xl p-3 text-sm font-medium text-danger-strong ring-1 ring-danger/45"><XCircle className="mt-0.5 h-4 w-4 shrink-0" />{state.error}</p>
      )}

      {doc && !busy && (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap gap-2">
            {doc.quality?.is_blurry && <Badge variant="danger" icon={<AlertTriangle className="h-3.5 w-3.5" />}>{t('kyc.d.q.blur')}</Badge>}
            {doc.quality?.low_resolution && <Badge variant="warning">{t('kyc.d.q.lowres')}</Badge>}
            {doc.quality?.deskewed && <Badge variant="info">{t('kyc.d.q.deskew')}</Badge>}
            {!bad && !doc.quality?.low_resolution && !doc.quality?.deskewed && <Badge variant="success">{t('kyc.d.q.ok')}</Badge>}
            {doc.retained_for_review && <Badge variant="neutral">{t('kyc.d.retained')}</Badge>}
          </div>
          {wrong && (
            <p role="alert" className="flex items-start gap-2 rounded-xl p-3 text-sm font-medium text-warning-strong ring-1 ring-warning/50">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{t('kyc.d.wrong', { type: tx(`kyc.d.${doc.detected_type}`) })}
            </p>
          )}
          {(!doc.readable || doc.error) && (
            <p role="alert" className="flex items-start gap-2 rounded-xl p-3 text-sm font-medium text-danger-strong ring-1 ring-danger/45">
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" /><span>{t('kyc.d.unreadable')}{doc.error ? <span className="mt-0.5 block text-xs font-normal opacity-80">{doc.error}</span> : null}</span>
            </p>
          )}
          {showFields && (
            <dl className="divide-y divide-slate-100 rounded-xl bg-slate-50 px-3 text-sm">
              <dt className="sr-only">{t('kyc.d.read')}</dt>
              {DOC_FIELDS[type].map((f) => {
                const v = fieldValue(doc, f);
                return (
                  <div key={f.key} className="flex items-start justify-between gap-3 py-2">
                    <dt className="shrink-0 text-slate-600">{tx(`kyc.f.${f.label}`)}</dt>
                    <dd className="flex min-w-0 items-baseline gap-2 text-right font-semibold text-ink">
                      <span className={cn('break-words', !v && 'font-normal text-slate-500')}>{v ?? t('kyc.d.notRead')}</span>
                      {v && <ConfDot v={doc.confidence?.[f.key]} />}
                    </dd>
                  </div>
                );
              })}
            </dl>
          )}
        </div>
      )}

      {!busy && (
        <div className={cn('mt-4', !doc && 'rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 p-3 text-center', over && 'border-brand bg-brand-soft')}>
          <div className={cn('flex flex-wrap gap-2', !doc && 'justify-center')}>
            <Button variant={doc ? 'secondary' : 'primary'} size="sm" disabled={disabled} iconLeft={doc ? <RefreshCw className="h-4 w-4" /> : <Camera className="h-4 w-4" />} onClick={() => cam.current?.click()} aria-label={`${doc ? t('kyc.d.replace') : t('kyc.d.photo')}: ${title}`}>
              {doc ? t('kyc.d.replace') : t('kyc.d.photo')}
            </Button>
            <Button variant="secondary" size="sm" disabled={disabled} iconLeft={<FileUp className="h-4 w-4" />} onClick={() => pick.current?.click()} aria-label={`${t('kyc.d.upload')}: ${title}`}>
              {t('kyc.d.upload')}
            </Button>
          </div>
          {!doc && <p className="mt-2 text-xs text-slate-600">{t('kyc.d.drop')} · {t('kyc.d.formats')}</p>}
        </div>
      )}
      <input ref={cam} type="file" accept="image/*" capture="environment" className="sr-only" tabIndex={-1} onChange={(e) => { handle(e.target.files?.[0]); e.target.value = ''; }} />
      <input ref={pick} data-testid={`upload-${type}`} type="file" accept="image/png,image/jpeg,image/webp,application/pdf" className="sr-only" tabIndex={-1} onChange={(e) => { handle(e.target.files?.[0]); e.target.value = ''; }} />
    </Card>
  );
}
