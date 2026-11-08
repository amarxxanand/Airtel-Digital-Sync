'use client';
import { useRef } from 'react';
import { AlertOctagon, AlertTriangle, CheckCircle2, ChevronDown, FileWarning, Info, MinusCircle, RefreshCw, ShieldCheck, Sparkles, XCircle } from 'lucide-react';
import { Badge, Card, Button } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn, formatDate } from '@/lib/utils';
import type { DocType, GstinSuggestion, KycAnomaly, KycApplication, KycCheck, KycDecision } from '@/lib/api-kyc';
import { ANOMALY_KEY, SEVERITY_RANK } from './helpers';

function useTr() {
  const { tx } = useI18n();
  return (key: string, fallback: string) => { const v = tx(key); return v === key ? fallback : v; };
}

// ---------------------------------------------------------------- decision banner
const BANNER: Record<Exclude<KycDecision, 'PENDING'>, { box: string; icon: typeof CheckCircle2; iconBox: string }> = {
  APPROVED: { box: 'bg-success-soft ring-success/40', icon: CheckCircle2, iconBox: 'bg-success text-white' },
  MANUAL_REVIEW: { box: 'bg-warning-soft ring-warning/50', icon: AlertTriangle, iconBox: 'bg-warning text-white' },
  NEEDS_REUPLOAD: { box: 'bg-orange-50 ring-orange-400/50', icon: FileWarning, iconBox: 'bg-orange-500 text-white' },
  REJECTED: { box: 'bg-danger-soft ring-danger/40', icon: AlertOctagon, iconBox: 'bg-danger text-white' },
};

export function DecisionBanner({ app }: { app: KycApplication }) {
  const { lang, tx } = useI18n();
  const d = app.decision === 'PENDING' ? 'MANUAL_REVIEW' : app.decision;
  const b = BANNER[d];
  const Icon = b.icon;
  const hint = d === 'MANUAL_REVIEW' ? tx('kyc.dec.h.MANUAL_REVIEW') : null;
  return (
    <section aria-labelledby="kyc-decision" data-testid="kyc-decision" data-decision={app.decision} className={cn('flex gap-4 rounded-3xl p-5 ring-2 sm:p-7', b.box)} role="status">
      <span className={cn('grid h-14 w-14 shrink-0 place-items-center rounded-2xl sm:h-16 sm:w-16', b.iconBox)}><Icon className="h-8 w-8" aria-hidden /></span>
      <div className="min-w-0">
        <p className="text-xs font-bold uppercase tracking-wide text-slate-600">{app.application_id}</p>
        <h2 id="kyc-decision" className="mt-0.5 text-2xl font-extrabold leading-tight text-ink sm:text-3xl">{tx(`kyc.dec.${d}`)}</h2>
        <p className="mt-1.5 text-base leading-relaxed text-slate-800">{lang === 'en' && app.decision_text ? app.decision_text : tx(`kyc.dec.t.${d}`)}</p>
        {hint && <p className="mt-1 text-sm leading-relaxed text-slate-700">{hint}</p>}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- GSTIN diff
function GstinDiff({ s }: { s: GstinSuggestion }) {
  const { t } = useI18n();
  const masked = s.gstin_masked ?? '';
  const ch = new Map((s.changes ?? []).map((c) => [c.position, c]));
  const row = (kind: 'from' | 'to') => (
    <div className="grid gap-0.5" style={{ gridTemplateColumns: 'repeat(15, minmax(0, 1fr))' }} aria-hidden>
      {Array.from({ length: 15 }, (_, i) => {
        const c = ch.get(i + 1);
        const v = c ? c[kind] : masked[i] === '*' || !masked[i] ? '•' : masked[i];
        return (
          <span key={i} className={cn('grid h-8 place-items-center rounded font-mono text-[11px] font-bold sm:h-9 sm:text-sm',
            c ? (kind === 'from' ? 'bg-danger text-white ring-2 ring-danger/30' : 'bg-success text-white ring-2 ring-success/30') : 'bg-white text-slate-600 ring-1 ring-slate-200')}>{v}</span>
        );
      })}
    </div>
  );
  const pos = (s.changes ?? []).map((c) => c.position).join(', ');
  return (
    <div className="mt-3 space-y-3 rounded-xl bg-white p-3 ring-1 ring-slate-200">
      <p className="text-sm font-bold text-ink">{t('kyc.r.gd.title')}</p>
      <div className="space-y-1">
        <p className="text-xs font-semibold text-slate-600">{t('kyc.r.gd.printed')}</p>
        {row('from')}
        <p className="pt-1 text-xs font-semibold text-slate-600">{t('kyc.r.gd.suggested')}</p>
        {row('to')}
      </div>
      <p className="sr-only">{t('kyc.r.gd.pos', { pos })}</p>
      <p className="text-xs font-semibold text-danger">{t('kyc.r.gd.pos', { pos })}</p>
      {s.legal_name && (
        <p className="text-sm text-slate-700">
          <span className="font-semibold text-ink">{t('kyc.r.gd.reg')}:</span> {s.legal_name}
          {s.status && <Badge variant={s.status === 'Active' ? 'success' : 'warning'} className="ml-2">{s.status}</Badge>}
        </p>
      )}
    </div>
  );
}

function UdyamFill({ s }: { s: GstinSuggestion }) {
  const { t } = useI18n();
  return (
    <div className="mt-3 flex gap-3 rounded-xl bg-white p-3 ring-1 ring-slate-200">
      <Sparkles className="mt-0.5 h-5 w-5 shrink-0 text-brand" aria-hidden />
      <div className="min-w-0 text-sm">
        <p className="font-bold text-ink">{t('kyc.r.uf.title')}</p>
        <p className="mt-0.5 break-all font-mono text-base font-bold text-ink">{s.udyam_masked}</p>
        <p className="text-slate-700">{[s.enterprise_name, [s.city, s.state].filter(Boolean).join(', ')].filter(Boolean).join(' · ')}</p>
        <p className="mt-1 text-xs text-slate-600">{t('kyc.r.uf.sub')}</p>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- anomalies
const SEV = {
  REJECT: { icon: XCircle, box: 'bg-danger-soft ring-danger/30', ic: 'text-danger' },
  NEEDS_REUPLOAD: { icon: FileWarning, box: 'bg-orange-50 ring-orange-300/60', ic: 'text-orange-600' },
  MANUAL_REVIEW: { icon: AlertTriangle, box: 'bg-warning-soft ring-warning/40', ic: 'text-warning' },
  CORRECTION: { icon: AlertTriangle, box: 'bg-warning-soft ring-warning/40', ic: 'text-warning' },
  INFO: { icon: Info, box: 'bg-slate-50 ring-slate-200', ic: 'text-info' },
} as const;

export function ReuploadButton({ docType, onFile, disabled, variant = 'secondary' }: { docType: DocType; onFile: (d: DocType, f: File) => void; disabled?: boolean; variant?: 'secondary' | 'primary' }) {
  const { t, tx } = useI18n();
  const ref = useRef<HTMLInputElement>(null);
  return (
    <>
      <Button size="sm" variant={variant} disabled={disabled} iconLeft={<RefreshCw className="h-4 w-4" />} onClick={() => ref.current?.click()} aria-label={t('kyc.r.reuploadDoc', { doc: tx(`kyc.d.${docType}`) })}>
        {t('kyc.r.reupload')}: {tx(`kyc.d.${docType}`)}
      </Button>
      <input ref={ref} type="file" accept="image/png,image/jpeg,image/webp,application/pdf" className="sr-only" tabIndex={-1} onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(docType, f); e.target.value = ''; }} />
    </>
  );
}

function AnomalyCard({ a, onReupload, busy }: { a: KycAnomaly; onReupload: (d: DocType, f: File) => void; busy: boolean }) {
  const { t } = useI18n();
  const tr = useTr();
  const sev = SEV[a.severity] ?? SEV.INFO;
  const Icon = sev.icon;
  const sg = a.suggestion;
  const key = ANOMALY_KEY[a.code];
  const title = key ? tr(`kyc.a.${key}`, a.message) : a.message;
  const showMsg = title !== a.message;
  return (
    <li className={cn('rounded-2xl p-4 ring-1', sev.box)}>
      <div className="flex gap-3">
        <Icon className={cn('mt-0.5 h-5 w-5 shrink-0', sev.ic)} aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="font-bold leading-snug text-ink">{title}</p>
          {showMsg && <p className="mt-1 text-sm leading-relaxed text-slate-700">{a.message}</p>}
          {a.remediation && a.severity !== 'INFO' && (
            <p className="mt-2 rounded-lg bg-white/70 p-2.5 text-sm leading-relaxed text-ink"><span className="font-semibold">{t('kyc.r.fix')}: </span>{a.remediation}</p>
          )}
          {a.code === 'GSTIN_TYPO_SUSPECTED' && sg?.changes && <GstinDiff s={sg} />}
          {(a.code === 'UDYAM_AUTOFILLED' || a.code === 'UDYAM_DOC_MISSING') && sg?.udyam_masked && <UdyamFill s={sg} />}
          {a.code === 'ADDRESS_PROOF_EXPIRED' && sg?.min_bill_date && <p className="mt-2 text-sm font-semibold text-ink">{t('kyc.r.bill', { date: formatDate(sg.min_bill_date) })}</p>}
          {a.doc_type && a.severity !== 'INFO' && a.code !== 'GSTIN_OCR_CORRECTED' && (
            <div className="mt-3"><ReuploadButton docType={a.doc_type} onFile={onReupload} disabled={busy} variant={a.severity === 'NEEDS_REUPLOAD' ? 'primary' : 'secondary'} /></div>
          )}
        </div>
      </div>
    </li>
  );
}

export function Anomalies({ anomalies, onReupload, busy }: { anomalies: KycAnomaly[]; onReupload: (d: DocType, f: File) => void; busy: boolean }) {
  const { t } = useI18n();
  const sorted = [...anomalies].sort((a, b) => (SEVERITY_RANK[a.severity] ?? 9) - (SEVERITY_RANK[b.severity] ?? 9));
  const major = sorted.filter((a) => a.severity !== 'INFO');
  const minor = sorted.filter((a) => a.severity === 'INFO');
  return (
    <div className="space-y-4">
      {major.length > 0 && (
        <section aria-labelledby="kyc-attn">
          <h3 id="kyc-attn" className="mb-2 text-lg font-bold text-ink">{t('kyc.r.attention')}</h3>
          <ul className="space-y-3">{major.map((a) => <AnomalyCard key={a.code + (a.doc_type ?? '')} a={a} onReupload={onReupload} busy={busy} />)}</ul>
        </section>
      )}
      {major.length === 0 && (
        <p className="flex items-center gap-2 rounded-2xl p-4 font-semibold text-success-strong ring-1 ring-success/45"><ShieldCheck className="h-5 w-5" aria-hidden />{t('kyc.r.noIssues')}</p>
      )}
      {minor.length > 0 && (
        <details className="rounded-2xl bg-white p-4 shadow-card">
          <summary className="flex min-h-[32px] cursor-pointer list-none items-center justify-between gap-2 font-bold text-ink">
            <span className="flex items-center gap-2"><Info className="h-5 w-5 text-info" aria-hidden />{t('kyc.r.minor')} ({minor.length})</span><ChevronDown className="h-4 w-4 text-slate-500" aria-hidden />
          </summary>
          <ul className="mt-3 space-y-3">{minor.map((a) => <AnomalyCard key={a.code + (a.doc_type ?? '')} a={a} onReupload={onReupload} busy={busy} />)}</ul>
        </details>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- checks matrix
const CHK = {
  pass: { icon: CheckCircle2, cls: 'text-success' },
  warn: { icon: AlertTriangle, cls: 'text-warning' },
  fail: { icon: XCircle, cls: 'text-danger' },
  info: { icon: Info, cls: 'text-info' },
  skipped: { icon: MinusCircle, cls: 'text-slate-400' },
} as const;

export function ChecksMatrix({ checks }: { checks: KycCheck[] }) {
  const { t } = useI18n();
  const tr = useTr();
  const group = (re: RegExp, id: string): KycCheck[] => {
    const g = checks.filter((c) => re.test(c.id));
    if (!g.length) return [];
    const bad = g.filter((c) => c.status === 'fail' || c.status === 'warn');
    return [{ id, label: '', status: bad.some((c) => c.status === 'fail') ? 'fail' : bad.length ? 'warn' : 'pass', detail: bad.map((c) => c.label).join('; ') }];
  };
  const rows: KycCheck[] = [
    ...group(/\.(present|quality|type)$/, 'docs'),
    ...checks.filter((c) => !/\.(present|quality|type)$/.test(c.id) && !c.id.startsWith('name.')),
    ...group(/^name\./, 'names'),
  ];
  const passed = rows.filter((r) => r.status === 'pass').length;
  const counted = rows.filter((r) => r.status !== 'skipped').length;
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-lg font-bold text-ink">{t('kyc.r.checks')}</h3>
        <Badge variant={passed === counted ? 'success' : 'neutral'}>{t('kyc.r.passed', { n: passed, m: counted })}</Badge>
      </div>
      <ul className="mt-3 divide-y divide-slate-100">
        {rows.map((r) => {
          const c = CHK[r.status] ?? CHK.info;
          const Icon = c.icon;
          return (
            <li key={r.id} className="flex items-start gap-3 py-2.5">
              <Icon className={cn('mt-0.5 h-5 w-5 shrink-0', c.cls)} aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold leading-snug text-ink">{tr(`kyc.r.chk.${r.id}`, r.label)}<span className="sr-only"> - {t(`kyc.r.s.${r.status === 'info' ? 'pass' : r.status}` as 'kyc.r.s.pass')}</span></p>
                {r.detail && r.status !== 'pass' && <p className="break-words text-xs text-slate-600">{r.detail}</p>}
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

// ---------------------------------------------------------------- verified facts
export function VerifiedFacts({ app }: { app: KycApplication }) {
  const { t, tx } = useI18n();
  const v = app.report?.verified;
  if (!v) return null;
  const rows: [string, string | null | undefined][] = [
    ['business', v.business_name], ['legal_name', v.legal_name], ['constitution', v.constitution],
    ['signatory', [v.signatory_name, v.signatory_designation].filter(Boolean).join(' · ')],
    ['gstin', v.gstin_masked], ['udyam_number', v.udyam_masked],
    ['address', [v.installation_address].filter(Boolean).join('')],
  ];
  const shown = rows.filter(([, val]) => !!val);
  if (!shown.length) return null;
  return (
    <Card>
      <h3 className="flex items-center gap-2 text-lg font-bold text-ink"><ShieldCheck className="h-5 w-5 text-success" aria-hidden />{t('kyc.r.verified')}</h3>
      <dl className="mt-3 space-y-2.5 text-sm">
        {shown.map(([k, val]) => (
          <div key={k}>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{tx(`kyc.f.${k}`)}</dt>
            <dd className={cn('mt-0.5 break-words font-semibold text-ink', (k === 'gstin' || k === 'udyam_number') && 'font-mono')}>{val}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
