'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { CheckCircle2, ScanSearch } from 'lucide-react';
import { Button, Card, EmptyState, ErrorBanner, Skeleton, useToast } from '@/components/ui';
import { useI18n } from '@/i18n';
import { ApiError, errorKey } from '@/lib/api';
import { ACCEPTED_MIME, DOC_ORDER, MAX_UPLOAD_BYTES, kycApi, parseServerDate, uploadDocument, type ConsentNotice, type DocType, type KycApplication } from '@/lib/api-kyc';
import { useJourney } from '@/lib/journey';
import { ConsentStep } from './Consent';
import { DocCard, type UploadState } from './DocCard';
import { OrderPanel } from './OrderPanel';
import { PrivacyControls } from './PrivacyControls';
import { Anomalies, ChecksMatrix, DecisionBanner, VerifiedFacts } from './Report';
import { SpecimenPanel } from './SpecimenPanel';
import { REQUIRED_DOCS } from './helpers';

type Boot = 'loading' | 'ready' | 'notfound';

export function KycFlow({ sp }: { sp: URLSearchParams }) {
  const { lang, t } = useI18n();
  const router = useRouter();
  const toast = useToast();
  const journey = useJourney();
  const [app, setApp] = useState<KycApplication | null>(null);
  const [boot, setBoot] = useState<Boot>('loading');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [uploads, setUploads] = useState<Partial<Record<DocType, UploadState>>>({});
  const [previews, setPreviews] = useState<Partial<Record<DocType, string>>>({});
  const booted = useRef(false);

  const quoteParam = sp.get('quote');
  const quoteId = quoteParam ?? journey.quoteId;
  const journeyId = sp.get('journey') ?? journey.journeyId;

  const adopt = useCallback((a: KycApplication) => {
    setApp(a);
    journey.update({ kycApplicationId: a.application_id, ...(a.quote_id ? { quoteId: a.quote_id } : {}), ...(a.journey_id ? { journeyId: a.journey_id } : {}) });
    const q = a.quote_id ? `&quote=${encodeURIComponent(a.quote_id)}` : '';
    router.replace(`/kyc/?app=${encodeURIComponent(a.application_id)}${q}`, { scroll: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [router, journey.update]);

  const run = useCallback(async (id: string) => {
    setRunningId(id); setError(null);
    try {
      const a = await kycApi.runSpecimen(id, { journey_id: journeyId, quote_id: quoteId, language: lang });
      setPreviews({}); setUploads({});
      adopt(a);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (e) { setError(e instanceof ApiError && e.status < 500 && e.status > 0 ? e.detail : t(errorKey(e))); }
    finally { setRunningId(null); }
  }, [journeyId, quoteId, lang, adopt, t]);

  // ---- boot: resume an application, or auto-run a specimen
  useEffect(() => {
    if (!journey.ready || booted.current) return;
    booted.current = true;
    const specimen = (sp.get('specimen') ?? '').toUpperCase();
    if (/^K\d{2}$/.test(specimen)) { setBoot('ready'); void run(specimen); return; }
    const explicit = sp.get('app');
    const candidate = explicit ?? journey.kycApplicationId;
    if (!candidate) { setBoot('ready'); return; }
    kycApi.get(candidate).then((a) => {
      const stale = !explicit && !!quoteParam && !!a.quote_id && a.quote_id !== quoteParam;
      if (!stale) setApp(a);
      setBoot('ready');
    }).catch((e) => {
      if (explicit) setBoot('notfound'); else { journey.update({ kycApplicationId: null }); setBoot('ready'); }
      if (!(e instanceof ApiError && e.isNotFound)) setError(t(errorKey(e)));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [journey.ready]);

  // ---- consent
  const accept = async (n: ConsentNotice, purposes: string[]) => {
    setBusy(true); setError(null);
    try {
      const a = await kycApi.create({ journey_id: journeyId, quote_id: quoteId, language: lang, consent: { accepted: true, notice_version: n.version, purposes } });
      adopt(a);
    } catch (e) { setError(e instanceof ApiError && e.status >= 400 && e.status < 500 ? e.detail : t(errorKey(e))); }
    finally { setBusy(false); }
  };

  // ---- uploads
  const uploadDoc = async (type: DocType, file: File) => {
    if (!app) return;
    const setU = (u: UploadState | undefined) => setUploads((p) => ({ ...p, [type]: u }));
    if (file.size > MAX_UPLOAD_BYTES) { setU({ status: 'error', pct: 0, error: t('kyc.d.tooBig') }); return; }
    if (file.type && !ACCEPTED_MIME.includes(file.type)) { setU({ status: 'error', pct: 0, error: t('kyc.d.badType') }); return; }
    if (file.type.startsWith('image/')) setPreviews((p) => { if (p[type]) URL.revokeObjectURL(p[type]!); return { ...p, [type]: URL.createObjectURL(file) }; });
    else setPreviews((p) => { const { [type]: _gone, ...rest } = p; return rest; });
    setU({ status: 'uploading', pct: 0, name: file.name });
    try {
      await uploadDocument(app.application_id, type, file, (pct) => setU({ status: pct >= 99 ? 'reading' : 'uploading', pct, name: file.name }));
      const fresh = await kycApi.get(app.application_id);
      setApp(fresh);
      setU(undefined);
      if (app.decision !== 'PENDING') { toast.push({ title: t('kyc.r.uploadedVerify'), variant: 'success' }); window.scrollTo({ top: 0, behavior: 'smooth' }); }
    } catch (e) {
      setU({ status: 'error', pct: 0, error: e instanceof ApiError && e.status >= 400 && e.status < 500 ? e.detail : t(errorKey(e)) });
    }
  };

  const verify = async () => {
    if (!app) return;
    setVerifying(true); setError(null);
    try { const a = await kycApi.verify(app.application_id); setApp(a); window.scrollTo({ top: 0, behavior: 'smooth' }); }
    catch (e) { setError(e instanceof ApiError && e.status >= 400 && e.status < 500 ? e.detail : t(errorKey(e))); }
    finally { setVerifying(false); }
  };

  const withdraw = async () => {
    if (!app) return;
    try {
      const a = await kycApi.withdraw(app.application_id);
      setApp(a); setPreviews({}); setUploads({});
      journey.update({ kycApplicationId: null });
      toast.push({ title: t('kyc.p.done'), variant: 'success' });
    } catch (e) { toast.push({ title: t(errorKey(e)), variant: 'error' }); throw e; }
  };

  const startAgain = () => {
    setApp(null); setError(null);
    router.replace(quoteId ? `/kyc/?quote=${encodeURIComponent(quoteId)}` : '/kyc/', { scroll: false });
  };

  // ---- derive phase
  const withdrawn = !!app && !!app.consent && !app.consent.active;
  const phase = !app ? 'consent' : withdrawn ? 'withdrawn' : app.decision === 'PENDING' ? 'docs' : 'report';
  const stepIdx = phase === 'consent' ? 0 : phase === 'docs' ? 1 : phase === 'withdrawn' ? 0 : app?.decision === 'APPROVED' ? 3 : 2;
  const steps = [
    { key: 'consent', label: t('kyc.step.consent') }, { key: 'docs', label: t('kyc.step.docs') },
    { key: 'verify', label: t('kyc.step.verify') }, { key: 'order', label: t('kyc.step.order') },
  ];

  if (boot === 'loading') return <div className="mx-auto max-w-2xl space-y-4"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-72 w-full" /></div>;
  if (boot === 'notfound') return (
    <div className="mx-auto max-w-2xl"><EmptyState icon={<ScanSearch className="h-7 w-7" />} title={t('kyc.m.notFound')} action={<Button onClick={() => { setBoot('ready'); router.replace('/kyc/', { scroll: false }); }}>{t('kyc.p.start')}</Button>} /></div>
  );

  const docOf = (type: DocType) => app?.documents.find((d) => d.doc_type === type);
  const requiredDone = REQUIRED_DOCS.every((d) => docOf(d)?.readable);
  const anyBusy = Object.values(uploads).some((u) => u?.status === 'uploading' || u?.status === 'reading');
  const consentAt = parseServerDate(app?.consent?.accepted_at);
  const receipt = app?.consent && consentAt ? t('kyc.c.receipt', { time: consentAt.toLocaleString(lang === 'en' ? 'en-IN' : lang, { dateStyle: 'medium', timeStyle: 'short' }), version: app.consent.notice_version }) : null;

  return (
    <div className="mx-auto w-full max-w-5xl">
      <header className="mx-auto mb-6 max-w-2xl">
        <h1 className="text-2xl font-extrabold text-ink sm:text-3xl">{t('kyc.title')}</h1>
        <p className="mt-1 text-slate-600">{t('kyc.sub')}</p>
        <div className="mt-4" role="progressbar" aria-valuemin={1} aria-valuemax={4} aria-valuenow={Math.min(stepIdx + 1, 4)} aria-valuetext={steps[Math.min(stepIdx, 3)].label}>
          <div className="flex gap-1.5">{steps.map((s, i) => <span key={s.key} className={`h-1.5 flex-1 rounded-full ${i < stepIdx ? 'bg-success' : i === stepIdx ? 'bg-brand' : 'bg-slate-200'}`} />)}</div>
          <p className="mt-1.5 text-sm font-semibold text-slate-700">{Math.min(stepIdx + 1, 4)}/4 · {steps[Math.min(stepIdx, 3)].label}</p>
        </div>
      </header>

      {phase === 'consent' && <div className="mx-auto max-w-2xl"><ConsentStep onAccept={accept} busy={busy} error={error} /></div>}

      {phase === 'withdrawn' && (
        <div className="mx-auto max-w-2xl">
          <EmptyState icon={<CheckCircle2 className="h-7 w-7 text-success" />} title={t('kyc.p.withdrawnTitle')} description={t('kyc.p.withdrawnDesc')} action={<Button onClick={startAgain}>{t('kyc.p.start')}</Button>} />
        </div>
      )}

      {phase === 'docs' && app && (
        <div className="mx-auto max-w-2xl space-y-4">
          <div>
            <h2 className="text-xl font-extrabold text-ink">{t('kyc.d.title')}</h2>
            <p className="mt-1 text-slate-600">{t('kyc.d.sub')}</p>
          </div>
          {error && <ErrorBanner message={error} onRetry={() => setError(null)} retryLabel={t('common.btn.close')} />}
          <SpecimenPanel onRun={run} runningId={runningId} />
          <div className="space-y-3">
            {DOC_ORDER.map((d) => <DocCard key={d} type={d} doc={docOf(d)} state={uploads[d]} preview={previews[d]} onFile={(f) => void uploadDoc(d, f)} disabled={anyBusy || verifying} optional={d === 'udyam_certificate'} />)}
          </div>
          <Card tone="soft" className="space-y-3">
            <Button data-testid="kyc-verify" block size="lg" disabled={!requiredDone || anyBusy} loading={verifying} onClick={verify} iconLeft={<ScanSearch className="h-5 w-5" />}>{verifying ? t('kyc.d.verifying') : t('kyc.d.verify')}</Button>
            {!requiredDone && <p className="text-center text-sm text-slate-600">{t('kyc.d.verifyNeed')}</p>}
          </Card>
          {receipt && <p className="text-center text-xs text-slate-600">{receipt}</p>}
          <PrivacyControls onWithdraw={withdraw} />
        </div>
      )}

      {phase === 'report' && app && (
        <div className="space-y-5">
          <DecisionBanner app={app} />
          {error && <ErrorBanner message={error} />}
          <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
            <div className="min-w-0 space-y-5">
              {app.decision === 'APPROVED' && <OrderPanel app={app} />}
              {app.report && <Anomalies anomalies={app.report.anomalies} onReupload={(d, f) => void uploadDoc(d, f)} busy={anyBusy} />}
              {app.report && <ChecksMatrix checks={app.report.checks} />}
              <DocsSummary app={app} uploads={uploads} previews={previews} onFile={(d, f) => void uploadDoc(d, f)} busy={anyBusy} />
            </div>
            <aside className="min-w-0 space-y-5 lg:sticky lg:top-24">
              <VerifiedFacts app={app} />
              <SpecimenPanel onRun={run} runningId={runningId} />
              {receipt && <p className="px-1 text-xs text-slate-600">{receipt}</p>}
              <PrivacyControls onWithdraw={withdraw} />
            </aside>
          </div>
        </div>
      )}
    </div>
  );
}

function DocsSummary({ app, uploads, previews, onFile, busy }: { app: KycApplication; uploads: Partial<Record<DocType, UploadState>>; previews: Partial<Record<DocType, string>>; onFile: (d: DocType, f: File) => void; busy: boolean }) {
  const { t } = useI18n();
  return (
    <section aria-labelledby="kyc-docs-h">
      <h3 id="kyc-docs-h" className="mb-2 text-lg font-bold text-ink">{t('kyc.d.title')}</h3>
      <div className="grid gap-3 md:grid-cols-2">
        {DOC_ORDER.map((d) => {
          const doc = app.documents.find((x) => x.doc_type === d);
          if (!doc && !uploads[d] && d === 'udyam_certificate') return null;
          return <DocCard key={d} type={d} doc={doc} state={uploads[d]} preview={previews[d]} onFile={(f) => onFile(d, f)} disabled={busy} optional={d === 'udyam_certificate'} />;
        })}
      </div>
    </section>
  );
}
