'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { BadgeCheck, CalendarClock, Check, CheckCircle2, MapPin, MessageCircle, MessageSquare, PhoneOff, RefreshCw, Sparkles, Star, Wrench } from 'lucide-react';
import { useI18n } from '@/i18n';
import { useJourney } from '@/lib/journey';
import { ApiError, errorKey } from '@/lib/api';
import { ADMIN_TOKEN_KEY, DEFAULT_ADMIN_TOKEN, readAdminToken, saveAdminToken, trackApi, type InstallSlot, type SlotsOut, type Tracker } from '@/lib/api-track';
import { cn, formatINR } from '@/lib/utils';
import { BottomSheet, Badge, Button, ButtonLink, Card, EmptyState, ErrorBanner, Modal, Skeleton, Timeline, useToast, type TimelineItem } from '@/components/ui';

const POLL_MS = 15_000;
const loc = (lang: string) => `${lang}-IN`;
const dateOnly = (iso: string, lang: string) => new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString(loc(lang), { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const shortDate = (iso: string, lang: string) => new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString(loc(lang), { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
const clock = (iso: string, lang: string) => new Date(iso).toLocaleTimeString(loc(lang), { hour: 'numeric', minute: '2-digit' });
/** Full date + time for notifications (business dates are the 2026-07-15 reference date, so show the day). */
const stamp = (iso: string, lang: string) => new Date(iso).toLocaleString(loc(lang), { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'UTC' });

export function TrackView({ token: tokenParam, demo }: { token: string | null; demo: boolean }) {
  const { t, lang } = useI18n();
  const journey = useJourney();
  const toast = useToast();
  const token = tokenParam ?? (journey.ready ? journey.trackingToken : null);

  const [data, setData] = useState<Tracker | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [celebrate, setCelebrate] = useState(false);
  const prevStatus = useRef<string | null>(null);
  const savedToken = useRef<string | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!token) return;
    if (silent) setRefreshing(true);
    try {
      const d = await trackApi.track(token, lang);
      if (prevStatus.current && prevStatus.current !== 'activated' && d.status === 'activated') setCelebrate(true);
      prevStatus.current = d.status;
      setData(d); setError(null); setUpdatedAt(new Date());
      if (savedToken.current !== token) { savedToken.current = token; journey.update({ trackingToken: token }); }
    } catch (e) {
      // keep showing the last good data on a failed background refresh
      if (!silent) setError(e);
    } finally { setLoading(false); setRefreshing(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, lang]);

  useEffect(() => {
    if (!token) { if (journey.ready) setLoading(false); return; }
    setLoading(true); load();
    const id = setInterval(() => { if (!document.hidden) load(true); }, POLL_MS);
    return () => clearInterval(id);
  }, [token, load, journey.ready]);

  const [showDemo, setShowDemo] = useState(demo);
  useEffect(() => { if (!demo && readAdminToken()) setShowDemo(true); }, [demo]);

  if (!token && (loading && !journey.ready)) return <Skeletons />;
  if (!token) {
    return <EmptyState icon={<MapPin className="h-8 w-8" />} title={t('track.empty.t')} description={t('track.empty.d')} action={<ButtonLink href="/advisor/">{t('track.empty.cta')}</ButtonLink>} />;
  }
  if (loading && !data) return <Skeletons />;
  if (!data) {
    const nf = error instanceof ApiError && error.isNotFound;
    return nf
      ? <EmptyState icon={<MapPin className="h-8 w-8" />} title={t('track.nf.t')} description={t('track.nf.d')} action={<ButtonLink href="/">{t('common.notfound.cta')}</ButtonLink>} />
      : <ErrorBanner message={t(errorKey(error))} onRetry={() => { setLoading(true); load(); }} retryLabel={t('common.btn.retry')} />;
  }

  return (
    <div className="space-y-5">
      <AnimatePresence>{celebrate && <Celebration onDone={() => setCelebrate(false)} />}</AnimatePresence>
      {showDemo && <DemoControl order={data} onAdvanced={(d) => { if (d.status === 'activated') setCelebrate(true); prevStatus.current = d.status; setData(d); setUpdatedAt(new Date()); }} />}
      <div className="grid gap-5 lg:grid-cols-[1fr_380px] lg:items-start">
        <div className="space-y-5">
          <Hero d={data} updatedAt={updatedAt} refreshing={refreshing} onRefresh={() => load(true)} />
          <NoCall />
          <Journey d={data} />
        </div>
        <div className="space-y-5">
          <EngineerCard d={data} />
          <SlotCard d={data} token={token} onChanged={(nd) => { setData(nd); setUpdatedAt(new Date()); }} />
          <BundleCard d={data} />
          <Messages d={data} />
        </div>
      </div>
    </div>
  );
}

function Skeletons() {
  return (
    <div className="space-y-5" aria-busy="true">
      <Skeleton className="h-44 w-full rounded-3xl" />
      <Skeleton className="h-20 w-full" />
      <Skeleton className="h-72 w-full" />
    </div>
  );
}

function Hero({ d, updatedAt, refreshing, onRefresh }: { d: Tracker; updatedAt: Date | null; refreshing: boolean; onRefresh: () => void }) {
  const { t, lang } = useI18n();
  const live = d.status === 'activated';
  const days = live ? t('track.live') : d.status === 'cancelled' ? t('track.cancelled') : d.days_remaining <= 0 ? t('track.days.today') : d.days_remaining === 1 ? t('track.days.one') : t('track.days', { n: d.days_remaining });
  return (
    <section className="overflow-hidden rounded-3xl bg-gradient-to-br from-black via-[#2a0507] to-[#6b0a12] p-5 text-white shadow-glow ring-1 ring-brand/30 sm:p-6" aria-label={t('track.order', { id: d.order_id })}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-white/70">{t('track.order', { id: d.order_id })}</p>
          <h1 className="mt-1 text-xl font-bold leading-snug sm:text-2xl">{d.business_name ?? t('track.title')}</h1>
        </div>
        <Badge variant={live ? 'success' : 'brand'} className="shrink-0" icon={live ? <CheckCircle2 className="h-3.5 w-3.5" /> : <CalendarClock className="h-3.5 w-3.5" />}>{days}</Badge>
      </div>
      <p className="mt-4 text-lg font-semibold">{live ? t('track.liveSince', { date: dateOnly(d.milestones.find((m) => m.key === 'activated')?.completed_at ?? d.eta_date, lang) }) : t('track.expected', { date: dateOnly(d.eta_date, lang) })}</p>
      <div className="mt-3" role="progressbar" aria-label={t('track.progress')} aria-valuemin={0} aria-valuemax={100} aria-valuenow={d.progress_pct}>
        <div className="h-3 overflow-hidden rounded-full bg-white/15">
          <motion.div className="h-full rounded-full bg-gradient-to-r from-[#ff6b6b] to-[#4ade80]" initial={false} animate={{ width: `${d.progress_pct}%` }} transition={{ duration: 0.7, ease: 'easeOut' }} />
        </div>
        <div className="mt-1.5 flex justify-between text-xs text-white/70"><span>{t('track.progress')}</span><span className="font-semibold tabular-nums text-white">{d.progress_pct}%</span></div>
      </div>
      <div className="mt-3 flex items-center justify-between gap-3 text-xs text-white/60">
        <span>{d.installation_address && <span className="inline-flex items-center gap-1"><MapPin className="h-3.5 w-3.5 shrink-0" /><span className="line-clamp-1">{d.installation_address}</span></span>}</span>
        <button type="button" onClick={onRefresh} className="-m-2 inline-flex min-h-[44px] shrink-0 items-center gap-1.5 rounded-lg p-2 font-semibold text-white/80 hover:text-white" aria-label={t('track.refresh')}>
          <RefreshCw className={cn('h-3.5 w-3.5', refreshing && 'animate-spin')} />
          {updatedAt ? t('track.upd', { time: clock(updatedAt.toISOString(), lang) }) : t('track.refresh')}
        </button>
      </div>
    </section>
  );
}

function NoCall() {
  const { t } = useI18n();
  return (
    <Card tone="brand" className="flex items-start gap-4 !p-4 sm:!p-5">
      <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-brand text-white"><PhoneOff className="h-6 w-6" /></span>
      <div className="min-w-0">
        <h2 className="text-lg font-bold text-ink">{t('track.nocall.t')}</h2>
        <p className="mt-0.5 text-[15px] text-ink-soft">{t('track.nocall.d')}</p>
        <div className="mt-2 flex gap-2">
          <Badge variant="success" icon={<MessageCircle className="h-3.5 w-3.5" />}>{t('track.msg.wa')}</Badge>
          <Badge variant="info" icon={<MessageSquare className="h-3.5 w-3.5" />}>{t('track.msg.sms')}</Badge>
        </div>
      </div>
    </Card>
  );
}

function Journey({ d }: { d: Tracker }) {
  const { t, tx, lang } = useI18n();
  const items: TimelineItem[] = d.milestones.map((m) => ({
    id: m.key,
    status: m.status,
    title: tx(`track.ms.${m.key}.t`) === `track.ms.${m.key}.t` ? m.title : tx(`track.ms.${m.key}.t`),
    description: tx(`track.ms.${m.key}.d`) === `track.ms.${m.key}.d` ? m.description : tx(`track.ms.${m.key}.d`),
    time: m.status === 'done' && m.completed_at ? <span className="text-success">{t('track.tl.done', { date: dateOnly(m.completed_at, lang) })}</span> : t('track.tl.target', { date: dateOnly(m.target_date, lang) }),
  }));
  return (
    <Card>
      <h2 className="mb-4 text-lg font-bold text-ink">{t('track.tl.title')}</h2>
      <Timeline items={items} />
    </Card>
  );
}

function EngineerCard({ d }: { d: Tracker }) {
  const { t } = useI18n();
  const e = d.engineer;
  if (!e) return null;
  return (
    <Card>
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">{t('track.eng.title')}</h2>
      <div className="flex items-center gap-4">
        <span className="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-ink text-lg font-bold text-white ring-4 ring-brand/15" aria-hidden>{e.initials}</span>
        <div className="min-w-0">
          <p className="truncate text-lg font-bold text-ink">{e.name}</p>
          <p className="text-sm text-slate-600">{t('track.eng.badge', { id: e.badge_id })}</p>
          <p className="text-sm text-slate-600">{t('track.eng.phone', { phone: e.phone_masked })}</p>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Badge variant="success" icon={<BadgeCheck className="h-3.5 w-3.5" />}>{t('track.eng.verified')}</Badge>
        <Badge variant="warning" icon={<Star className="h-3.5 w-3.5 fill-current" />}>{t('track.eng.rating', { rating: e.rating.toFixed(1) })}</Badge>
      </div>
    </Card>
  );
}

function SlotCard({ d, token, onChanged }: { d: Tracker; token: string; onChanged: (d: Tracker) => void }) {
  const { t, lang } = useI18n();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [slots, setSlots] = useState<SlotsOut | null>(null);
  const [slotErr, setSlotErr] = useState<unknown>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const installDone = d.milestones.find((m) => m.key === 'installation')?.status === 'done';
  const locked = installDone || !d.can_reschedule || d.status === 'cancelled';
  const slot = d.install_slot;
  const label = (s: InstallSlot) => `${shortDate(s.date, lang)}, ${s.window.replace('-', ' - ')}`;

  const openSheet = async () => {
    setOpen(true); setSel(null); setSlotErr(null);
    try { setSlots(await trackApi.slots(token)); } catch (e) { setSlotErr(e); }
  };
  const confirm = async () => {
    if (!sel) return;
    setSaving(true);
    try {
      const nd = await trackApi.reschedule(token, sel, lang);
      onChanged(nd); setOpen(false);
      toast.push({ title: t('track.slot.ok'), description: t('track.slot.okd'), variant: 'success' });
    } catch (e) { toast.push({ title: t(errorKey(e)), description: e instanceof ApiError ? e.detail : undefined, variant: 'error' }); }
    finally { setSaving(false); }
  };
  const groups = useMemo(() => {
    const m = new Map<string, InstallSlot[]>();
    for (const s of slots?.slots ?? []) m.set(s.date, [...(m.get(s.date) ?? []), s]);
    return [...m.entries()];
  }, [slots]);

  return (
    <Card>
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">{t('track.slot.title')}</h2>
      <div className="flex items-center gap-3">
        <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-info-soft text-info"><Wrench className="h-6 w-6" /></span>
        <div className="min-w-0">
          {slot ? (<><p className="font-bold text-ink">{shortDate(slot.date, lang)}</p><p className="text-sm text-slate-600">{slot.window.replace('-', ' - ')}</p></>) : <p className="text-sm text-slate-600">{t('track.slot.unset')}</p>}
        </div>
      </div>
      {locked ? (
        installDone && <p className="mt-3 flex items-start gap-2 rounded-xl bg-slate-50 p-3 text-sm text-slate-600"><Check className="mt-0.5 h-4 w-4 shrink-0 text-success" />{t('track.slot.locked')}</p>
      ) : (
        <Button variant="secondary" block className="mt-4" iconLeft={<CalendarClock className="h-5 w-5" />} onClick={openSheet}>{t('track.slot.btn')}</Button>
      )}
      <BottomSheet open={open} onClose={() => setOpen(false)} title={t('track.slot.sheet')} closeLabel={t('common.btn.close')}
        footer={<Button block disabled={!sel} loading={saving} onClick={confirm}>{t('track.slot.confirm')}</Button>}>
        {slotErr ? <ErrorBanner message={t(errorKey(slotErr))} onRetry={openSheet} retryLabel={t('common.btn.retry')} />
          : !slots ? <div className="space-y-3"><Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-full" /></div>
          : groups.length === 0 ? <p className="py-6 text-center text-slate-600">{t('track.slot.none')}</p>
          : (
            <div className="space-y-4" role="radiogroup" aria-label={t('track.slot.sheet')}>
              {groups.map(([date, list]) => (
                <div key={date}>
                  <p className="mb-2 text-sm font-semibold text-ink">{shortDate(date, lang)}</p>
                  <div className="grid grid-cols-1 gap-2 min-[420px]:grid-cols-3">
                    {list.map((s) => {
                      const current = slots.current?.slot_id === s.slot_id;
                      return (
                        <button key={s.slot_id} type="button" role="radio" aria-checked={sel === s.slot_id} disabled={current} onClick={() => setSel(s.slot_id)}
                          className={cn('min-h-[44px] rounded-xl border-2 px-2 py-2 text-sm font-semibold transition', sel === s.slot_id ? 'border-brand bg-brand-soft text-brand-hover' : 'border-slate-200 text-ink hover:border-slate-300', current && 'cursor-not-allowed opacity-50')}>
                          {s.window.replace('-', ' - ')}
                          {current && <span className="block text-xs font-medium text-slate-500">{t('track.slot.current')}</span>}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}
      </BottomSheet>
    </Card>
  );
}

function BundleCard({ d }: { d: Tracker }) {
  const { t } = useI18n();
  return (
    <Card>
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">{t('track.bundle.title')}</h2>
      <ul className="divide-y divide-slate-100">
        {d.lines.map((l) => (
          <li key={l.product_id} className="flex items-start justify-between gap-3 py-2.5">
            <div className="min-w-0"><p className="font-semibold text-ink">{l.product_name}</p><p className="text-xs text-slate-500">{t('track.bundle.qty', { n: l.quantity })} · {l.unit}</p></div>
            <div className="shrink-0 text-right text-sm tabular-nums"><p className="font-semibold text-ink">{formatINR(l.monthly_inr)}<span className="text-xs font-normal text-slate-500">{t('track.bundle.mo')}</span></p>{l.one_time_inr > 0 && <p className="text-xs text-slate-500">+ {formatINR(l.one_time_inr)}</p>}</div>
          </li>
        ))}
      </ul>
      <dl className="mt-3 space-y-1.5 rounded-xl bg-slate-50 p-3 text-sm">
        <div className="flex justify-between gap-3"><dt className="text-slate-600">{t('track.bundle.monthly')}</dt><dd className="font-bold tabular-nums text-ink">{formatINR(d.monthly_total_inr)}</dd></div>
        <div className="flex justify-between gap-3"><dt className="text-slate-600">{t('track.bundle.once')}</dt><dd className="font-bold tabular-nums text-ink">{formatINR(d.one_time_total_inr)}</dd></div>
      </dl>
    </Card>
  );
}

function Messages({ d }: { d: Tracker }) {
  const { t, lang } = useI18n();
  return (
    <Card padded={false} className="overflow-hidden">
      <h2 className="px-5 pb-3 pt-5 text-sm font-semibold uppercase tracking-wide text-slate-500">{t('track.msg.title')}</h2>
      <div className="theme-light max-h-[480px] space-y-3 overflow-y-auto bg-[#ECE5DD] p-3 sm:p-4" tabIndex={0} aria-label={t('track.msg.title')}>
        {d.notifications.length === 0 && <p className="py-6 text-center text-sm text-slate-600">{t('track.msg.empty')}</p>}
        {d.notifications.map((n) => {
          const wa = n.channel === 'whatsapp';
          return (
            <div key={n.id} className={cn('relative max-w-[92%] rounded-2xl rounded-tl-sm px-3.5 py-2.5 shadow-sm', wa ? 'bg-[#DCF8C6]' : 'bg-white')}>
              <div className="mb-1 flex items-center justify-between gap-3 text-xs font-semibold">
                <span className={cn('inline-flex items-center gap-1', wa ? 'text-success-strong' : 'text-info')}>
                  {wa ? <MessageCircle className="h-3.5 w-3.5" /> : <MessageSquare className="h-3.5 w-3.5" />}
                  {wa ? t('track.msg.wa') : t('track.msg.sms')}
                </span>
                <span className="text-slate-500">{t('track.msg.to', { to: n.to_masked })}</span>
              </div>
              <p className="break-words text-[14px] leading-snug text-ink">{n.message}</p>
              <p className="mt-1 text-right text-[11px] text-slate-500">{stamp(n.created_at, lang)}{wa && <span className="ml-1 text-info">✓✓</span>}</p>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function DemoControl({ order, onAdvanced }: { order: Tracker; onAdvanced: (d: Tracker) => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(false);
  const [val, setVal] = useState(DEFAULT_ADMIN_TOKEN);
  const done = order.status === 'activated' || order.status === 'cancelled';

  const run = async (adminToken: string) => {
    setBusy(true);
    try {
      const d = await trackApi.advance(order.order_id, adminToken);
      saveAdminToken(adminToken);
      onAdvanced(d);
      toast.push({ title: t('track.demo.adv'), variant: 'success' });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        try { window.localStorage.removeItem(ADMIN_TOKEN_KEY); } catch { /* ignore */ }
        toast.push({ title: t('track.demo.bad'), variant: 'error' }); setAsk(true);
      } else toast.push({ title: t(errorKey(e)), variant: 'error' });
    } finally { setBusy(false); }
  };
  const click = () => { const tk = readAdminToken(); if (tk) run(tk); else setAsk(true); };

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border-2 border-dashed border-warning/60 bg-warning-soft p-4">
      <div className="min-w-0">
        <p className="flex items-center gap-2 font-bold text-ink"><Sparkles className="h-4 w-4 text-warning" />{t('track.demo.title')}</p>
        <p className="text-xs text-slate-600">{t('track.demo.hint')}</p>
      </div>
      <Button data-testid="track-advance" data-status={order.status} size="sm" loading={busy} disabled={done} onClick={click}>{done ? t('track.demo.done') : t('track.demo.next')}</Button>
      <Modal open={ask} onClose={() => setAsk(false)} title={t('track.demo.tok.t')} closeLabel={t('common.btn.close')}
        footer={<Button data-testid="admin-token-save" block onClick={() => { setAsk(false); run(val.trim() || DEFAULT_ADMIN_TOKEN); }}>{t('track.demo.tok.save')}</Button>}>
        <p className="mb-3 text-sm text-slate-600">{t('track.demo.tok.d')}</p>
        <label className="block text-sm font-semibold text-ink" htmlFor="adm-tok">{t('track.demo.tok.l')}</label>
        <input id="adm-tok" value={val} onChange={(e) => setVal(e.target.value)} autoComplete="off" spellCheck={false} className="mt-1 min-h-[44px] w-full rounded-xl border-2 border-slate-200 px-3 font-mono text-sm focus:border-brand focus:outline-none" />
      </Modal>
    </div>
  );
}

const CONFETTI = ['#E40000', '#0F9D58', '#F59E0B', '#2563EB', '#FFFFFF'];
function Celebration({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const reduce = useReducedMotion();
  useEffect(() => { const id = setTimeout(onDone, 5500); return () => clearTimeout(id); }, [onDone]);
  const pieces = useMemo(() => Array.from({ length: 36 }, (_, i) => ({ i, x: (Math.random() - 0.5) * 520, y: 160 + Math.random() * 260, r: Math.random() * 540 - 270, c: CONFETTI[i % CONFETTI.length], d: Math.random() * 0.25, w: 6 + Math.random() * 6 })), []);
  return (
    <motion.div initial={{ opacity: 0, y: -12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="relative" role="status">
      <div className="relative overflow-hidden rounded-3xl bg-success p-5 text-white shadow-pop">
        <div className="flex items-center gap-4">
          <motion.span initial={reduce ? false : { scale: 0 }} animate={{ scale: 1 }} transition={{ type: 'spring', stiffness: 260, damping: 14 }} className="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-white text-success"><Check className="h-8 w-8" strokeWidth={3} /></motion.span>
          <div className="min-w-0"><p className="text-xl font-bold">{t('track.celebrate')}</p><p className="text-sm text-white/90">{t('track.celebrate.d')}</p></div>
        </div>
        {!reduce && (
          <div aria-hidden className="pointer-events-none absolute left-1/2 top-4">
            {pieces.map((p) => (
              <motion.span key={p.i} className="absolute rounded-sm" style={{ background: p.c, width: p.w, height: p.w * 0.6 }}
                initial={{ x: 0, y: 0, opacity: 1, rotate: 0 }} animate={{ x: p.x, y: p.y, opacity: 0, rotate: p.r }} transition={{ duration: 1.8, delay: p.d, ease: 'easeOut' }} />
            ))}
          </div>
        )}
      </div>
    </motion.div>
  );
}
