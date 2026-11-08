'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Bot, Mic, RotateCcw, SendHorizonal, SlidersHorizontal, UserCog, Volume2, VolumeX } from 'lucide-react';
import { motion } from 'framer-motion';
import { LANGS, useI18n } from '@/i18n';
import { useJourney } from '@/lib/journey';
import { api, ApiError, errorKey } from '@/lib/api';
import type { BusinessProfile } from '@/lib/types';
import { BottomSheet, Card, Chip, ErrorBanner, Skeleton, useToast } from '@/components/ui';
import { cn } from '@/lib/utils';
import { RecommendationCard } from './RecommendationCard';
import { ProfilePanel, profileCount } from './ProfilePanel';
import { useVoice } from './useVoice';
import type { ChatItem, TurnX } from './types';

let seq = 0;
const nid = () => `m${Date.now().toString(36)}${seq++}`;
const HIDDEN_CHIPS = /^(act:quote|act:cheaper|add:|remove:)/;

function Avatar() {
  return (
    <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand text-white shadow-sm" aria-hidden>
      <Bot className="h-5 w-5" />
    </span>
  );
}

function Typing({ label }: { label: string }) {
  return (
    <div className="flex items-end gap-2" role="status" aria-label={label}>
      <Avatar />
      <div className="flex animate-msg-in items-center gap-1.5 rounded-2xl rounded-bl-md bg-white px-4 py-3.5 ring-1 ring-brand/30">
        {[0, 1, 2].map((i) => <span key={i} className="h-2 w-2 animate-dot-bounce rounded-full bg-brand" style={{ animationDelay: `${i * 160}ms` }} />)}
      </div>
    </div>
  );
}

export default function AdvisorChat() {
  const { t, lang } = useI18n();
  const router = useRouter();
  const sp = useSearchParams();
  const toast = useToast();
  const journey = useJourney();
  const speechLang = LANGS.find((l) => l.code === lang)?.speech ?? 'en-IN';
  const voice = useVoice(speechLang);

  const [items, setItems] = useState<ChatItem[]>([]);
  const [turn, setTurn] = useState<TurnX | null>(null);
  const [phase, setPhase] = useState<'loading' | 'ready' | 'error'>('loading');
  const [startErr, setStartErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const [sendErr, setSendErr] = useState<{ err: unknown; retry: () => void } | null>(null);
  const [input, setInput] = useState('');
  const [voiceHeard, setVoiceHeard] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const [speakOn, setSpeakOn] = useState(false);
  const [sheet, setSheet] = useState(false);

  const sessionRef = useRef<string | null>(null);
  const langRef = useRef(lang);
  const startedRef = useRef(false);
  const qDone = useRef(false);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const speakRef = useRef(false);
  speakRef.current = speakOn;

  const assisted = journey.assisted;
  const partner = journey.partnerCode;
  const q = sp.get('q');

  /** Fold a backend turn into local state. Only NEW assistant messages come from POST/PATCH. */
  const applyTurn = useCallback((tr: TurnX, opts: { replace?: boolean } = {}) => {
    const msgs = (tr.messages ?? []).filter((m) => m.role !== 'system');
    const lastRec = (() => { for (let i = msgs.length - 1; i >= 0; i--) if (msgs[i].kind === 'recommendation') return i; return -1; })();
    const mapped: ChatItem[] = msgs.map((m, i) => ({
      id: nid(), role: m.role as 'assistant' | 'user', text: m.text, kind: m.kind ?? 'text',
      rec: i === lastRec && tr.recommendation ? { recommendation: tr.recommendation, reasons: tr.reasons_localized ?? {} } : undefined,
    }));
    setItems((prev) => (opts.replace ? mapped : [...prev, ...mapped]));
    setTurn(tr);
    sessionRef.current = tr.session_id;
    journey.update({ sessionId: tr.session_id, journeyId: tr.journey_id ?? journey.journeyId });
    if (speakRef.current) {
      const a = [...msgs].reverse().find((m) => m.role === 'assistant');
      if (a) voice.speak(a.kind === 'recommendation' ? a.text.split('\n')[0] : a.text);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [journey.update, journey.journeyId, voice.speak]);

  const start = useCallback(async (fresh: boolean) => {
    setPhase('loading'); setStartErr(null); setSendErr(null);
    try {
      if (!fresh && journey.sessionId) {
        try {
          const tr = (await api.advisor.resume(journey.sessionId)) as TurnX;
          applyTurn(tr, { replace: true });
          if ((tr.messages?.length ?? 0) > 1) toast.push({ title: t('advisor.resumed'), variant: 'info' });
          langRef.current = lang;
          setPhase('ready');
          return;
        } catch (e) {
          if (!(e instanceof ApiError && (e.isNotFound || e.status === 422))) throw e;
        }
      }
      const tr = (await api.advisor.start({ language: lang, channel: assisted ? 'assisted' : 'web', partner_code: partner, assisted })) as TurnX;
      applyTurn(tr, { replace: true });
      setPhase('ready');
    } catch (e) {
      setStartErr(e); setPhase('error');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [journey.sessionId, lang, assisted, partner, applyTurn]);

  const run = useCallback(async (call: () => Promise<TurnX>, userText?: string) => {
    setBusy(true); setSendErr(null); voice.cancelSpeech();
    if (userText) setItems((p) => [...p, { id: nid(), role: 'user', text: userText, kind: 'text' }]);
    try {
      const tr = await call();
      applyTurn(tr);
    } catch (e) {
      setSendErr({ err: e, retry: () => { void run(call); } });
    } finally {
      setBusy(false);
    }
  }, [applyTurn, voice]);

  const send = useCallback((msg: { text?: string; quick_reply_id?: string }, shown?: string) => {
    const sid = sessionRef.current;
    if (!sid) return;
    void run(() => api.advisor.send(sid, msg) as Promise<TurnX>, shown ?? msg.text);
  }, [run]);

  // Initial start (once the journey has been read from localStorage).
  useEffect(() => {
    if (!journey.ready || startedRef.current) return;
    startedRef.current = true;
    void start(!!q);
  }, [journey.ready, start, q]);

  // ?q= prompt: auto-send once after the session starts.
  useEffect(() => {
    if (phase !== 'ready' || !q || qDone.current || !sessionRef.current) return;
    qDone.current = true;
    try { window.history.replaceState(null, '', window.location.pathname + (assisted && partner ? `?ref=${partner}&assisted=1` : '')); } catch { /* ignore */ }
    send({ text: q });
  }, [phase, q, send, assisted, partner]);

  // Language switched mid-chat: tell the advisor (no user bubble).
  useEffect(() => {
    if (phase !== 'ready' || langRef.current === lang) return;
    langRef.current = lang;
    if (turn && turn.language === lang) return;
    const sid = sessionRef.current;
    if (sid) void run(() => api.advisor.send(sid, { quick_reply_id: `lang:${lang}` }) as Promise<TurnX>);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lang, phase]);

  useEffect(() => {
    const sc = scrollerRef.current;
    if (!sc) return;
    const last = items[items.length - 1];
    const el = last?.rec && !busy ? document.getElementById(last.id) : null;
    sc.scrollTo({ top: el ? Math.max(0, el.offsetTop - 12) : sc.scrollHeight, behavior: 'smooth' });
  }, [items, busy, sendErr, voice.interim]);

  const createQuote = useCallback(async () => {
    const rec = turn?.recommendation;
    if (!rec || !turn) return;
    setCreating(true);
    try {
      const quote = await api.quotes.create({
        journey_id: turn.journey_id ?? journey.journeyId,
        profile: { ...turn.profile, preferred_language: lang },
        lines: rec.lines.map((l) => ({ product_id: l.product_id, quantity: l.quantity })),
        contract_months: rec.contract_months,
        partner_code: partner,
        language: lang,
      });
      journey.update({ quoteId: quote.quote_id });
      router.push(`/quote/?id=${encodeURIComponent(quote.quote_id)}`);
    } catch (e) {
      setCreating(false);
      toast.push({ title: t('advisor.err.quote'), description: t(errorKey(e)), variant: 'error' });
    }
  }, [turn, journey, lang, partner, router, toast, t]);

  const onPick = (id: string, label: string) => {
    if (id === 'act:quote') { void createQuote(); return; }
    send({ quick_reply_id: id }, label);
  };

  const submitText = (text: string) => {
    const v = text.trim();
    if (!v || busy || phase !== 'ready') return;
    setInput('');
    setVoiceHeard(false);
    send({ text: v });
  };

  // Speech-to-text mishears ("4 to 6 people" -> "426 people", "I am audible"), so the transcript goes into the
  // box for the owner to check and send, instead of being sent straight away.
  const takeTranscript = (text: string) => {
    setInput((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text));
    setVoiceHeard(true);
    requestAnimationFrame(() => inputRef.current?.focus());
  };

  const toggleMic = () => {
    if (!voice.sttSupported) { toast.push({ title: t('advisor.micOff'), variant: 'warning' }); return; }
    if (voice.listening) { voice.stopListening(); return; }
    voice.cancelSpeech();
    voice.listen(takeTranscript, (code) => {
      if (code === 'not-allowed' || code === 'service-not-allowed' || code === 'language-not-supported') toast.push({ title: t('advisor.micOff'), variant: 'warning' });
    });
  };

  const toggleSpeaker = () => {
    if (!voice.ttsSupported) { toast.push({ title: t('advisor.speakNone'), variant: 'warning' }); return; }
    if (speakOn) voice.cancelSpeech();
    setSpeakOn(!speakOn);
  };

  const saveProfile = (patch: BusinessProfile, recommendNow: boolean) => {
    const sid = sessionRef.current;
    if (!sid) return;
    setSheet(false);
    void run(async () => {
      const tr = (await api.advisor.patchProfile(sid, { ...patch, recommend_now: recommendNow } as BusinessProfile)) as TurnX;
      toast.push({ title: t('advisor.profile.saved'), variant: 'success' });
      return tr;
    });
  };

  const latestRecId = [...items].reverse().find((i) => i.rec)?.id;
  const lastItem = items[items.length - 1];
  const chips = (turn?.quick_replies ?? []).filter((c) => !(latestRecId && HIDDEN_CHIPS.test(c.id)) || c.id === 'act:quote' && !latestRecId);
  const showChips = phase === 'ready' && !busy && lastItem?.role === 'assistant' && chips.length > 0;
  const prof = turn?.profile ?? {};
  const profileBody = (
    <ProfilePanel profile={prof} segmentLabel={turn?.recommendation?.segment_label} editable={assisted} busy={busy} onSave={saveProfile} />
  );

  const micTitle = voice.sttSupported ? (voice.listening ? t('advisor.micStop') : t('advisor.mic')) : t('advisor.micOff');
  const spkTitle = voice.ttsSupported ? (speakOn ? t('advisor.speakOff') : t('advisor.speakOn')) : t('advisor.speakNone');

  return (
    <div className="space-y-3">
      {assisted && (
        <div className="flex items-center gap-2 rounded-2xl bg-info-soft px-4 py-2.5 text-sm font-semibold text-info ring-1 ring-info/20" role="status">
          <UserCog className="h-4 w-4 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1">{partner ? t('advisor.assisted.banner', { code: partner }) : t('advisor.assisted.generic')}</span>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <section aria-label={t('advisor.title')} className="flex h-[calc(100dvh-12.5rem)] min-h-[460px] flex-col overflow-hidden rounded-3xl bg-slate-50 shadow-sm ring-1 ring-slate-200 lg:h-[calc(100dvh-11rem)]">
          <header className="flex items-center gap-3 border-b border-slate-200 bg-white px-3 py-2.5 sm:px-4">
            <Avatar />
            <div className="min-w-0 flex-1 leading-tight">
              <h1 className="truncate text-base font-bold text-ink" title={t('advisor.title')}>Udyam Sathi</h1>
              <p className="flex items-center gap-1.5 truncate text-xs text-slate-500"><span className="h-1.5 w-1.5 rounded-full bg-success" aria-hidden />{t('advisor.role')}</p>
            </div>
            <button type="button" onClick={toggleSpeaker} aria-pressed={speakOn} title={spkTitle} aria-label={spkTitle}
              className={cn('grid h-11 w-11 place-items-center rounded-full hover:bg-slate-100', speakOn ? 'bg-brand-soft text-brand' : 'text-slate-600', !voice.ttsSupported && 'opacity-50')}>
              {speakOn ? <Volume2 className="h-5 w-5" /> : <VolumeX className="h-5 w-5" />}
            </button>
            <button type="button" onClick={() => setSheet(true)} aria-label={t('advisor.profile.title')} title={t('advisor.profile.title')}
              className="relative grid h-11 w-11 place-items-center rounded-full text-slate-600 hover:bg-slate-100 lg:hidden">
              <SlidersHorizontal className="h-5 w-5" />
              {profileCount(prof) > 0 && <span className="absolute right-1 top-1 grid h-4 min-w-4 place-items-center rounded-full bg-brand px-1 text-[10px] font-bold text-white">{profileCount(prof)}</span>}
            </button>
            <button type="button" onClick={() => { journey.update({ sessionId: null, quoteId: null }); voice.cancelSpeech(); sessionRef.current = null; void start(true); }}
              aria-label={t('advisor.newChat')} title={t('advisor.newChat')} className="grid h-11 w-11 place-items-center rounded-full text-slate-600 hover:bg-slate-100">
              <RotateCcw className="h-5 w-5" />
            </button>
          </header>

          <div ref={scrollerRef} className="relative flex-1 space-y-3 overflow-y-auto px-3 py-4 sm:px-4" aria-live="polite">
            {phase === 'loading' && (
              <div className="space-y-3" aria-busy="true">
                <div className="flex gap-2"><Skeleton className="h-9 w-9 rounded-full" /><Skeleton className="h-20 w-3/4" /></div>
                <div className="flex gap-2"><Skeleton className="h-9 w-9 rounded-full" /><Skeleton className="h-12 w-2/3" /></div>
              </div>
            )}
            {phase === 'error' && <ErrorBanner message={t('advisor.err.start')} detail={startErr ? t(errorKey(startErr)) : undefined} onRetry={() => void start(true)} retryLabel={t('common.btn.retry')} />}

            {items.map((m) => (
              <motion.div key={m.id} id={m.id} initial={{ opacity: 0, y: 14, x: m.role === 'user' ? 18 : -18, scale: 0.97 }}
                animate={{ opacity: 1, y: 0, x: 0, scale: 1 }} transition={{ type: 'spring', stiffness: 380, damping: 30 }}
                className={cn('flex items-end gap-2', m.role === 'user' && 'justify-end')}>
                {m.role === 'assistant' && <Avatar />}
                <div className={cn('min-w-0', m.rec ? 'w-full max-w-[min(100%,34rem)]' : 'max-w-[85%]')}>
                  <div className={cn('whitespace-pre-line break-words rounded-2xl px-4 py-2.5 text-[15px] leading-relaxed',
                    m.role === 'user' ? 'rounded-br-md bg-gradient-to-br from-brand to-[#a30000] text-white shadow-glow' : 'rounded-bl-md bg-white text-ink ring-1 ring-slate-200',
                    m.kind === 'error' && 'bg-danger-soft text-danger ring-danger/20')}>
                    {m.rec ? m.text.split('\n')[0] : m.text}
                  </div>
                  {m.rec && (
                    <RecommendationCard
                      rec={m.rec.recommendation} reasons={m.rec.reasons} interactive={m.id === latestRecId} assisted={assisted} busy={busy} creating={creating}
                      onAdd={(pid, name) => send({ quick_reply_id: `add:${pid}` }, `${t('advisor.rec.add')} ${name}`)}
                      onWhy={(pid, name) => send({ quick_reply_id: `explain:${pid}` }, `${t('advisor.rec.why')} ${name}`)}
                      onCheaper={() => send({ quick_reply_id: 'act:cheaper' }, t('advisor.rec.cheaper'))}
                      onQuote={() => void createQuote()}
                    />
                  )}
                </div>
              </motion.div>
            ))}

            {busy && <Typing label={t('advisor.typing')} />}
            {sendErr && <ErrorBanner tone="warning" message={t(errorKey(sendErr.err))} onRetry={sendErr.retry} retryLabel={t('common.btn.retry')} />}
          </div>

          {showChips && (
            <div className="border-t border-slate-200 bg-white/80 px-3 py-2.5 sm:px-4">
              <div className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-0.5 sm:flex-wrap sm:overflow-visible" role="group">
                {chips.map((c, i) => (
                  <Chip key={c.id} disabled={busy || creating} onClick={() => onPick(c.id, c.label)} style={{ animationDelay: `${i * 45}ms` }}
                    className="shrink-0 animate-msg-in whitespace-nowrap text-brand-hover ring-brand-ring hover:bg-brand-soft hover:shadow-glow">{c.label}</Chip>
                ))}
              </div>
            </div>
          )}

          <form className="border-t border-slate-200 bg-white p-2.5 pb-safe sm:p-3" onSubmit={(e) => { e.preventDefault(); submitText(input); }}>
            {voice.listening && (
              <p className="mb-2 flex items-center gap-2 px-1 text-sm font-medium text-brand" role="status">
                <span className="relative flex h-2.5 w-2.5"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-brand opacity-70" /><span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-brand" /></span>
                {voice.interim || t('advisor.listening')}
              </p>
            )}
            {!voice.listening && voiceHeard && input.trim() && (
              <p className="mb-2 px-1 text-sm text-slate-600" role="status">{t('advisor.voiceCheck')}</p>
            )}
            <div className="flex items-center gap-2">
              <button type="button" onClick={toggleMic} title={micTitle} aria-label={micTitle} aria-pressed={voice.listening}
                className={cn('relative grid h-12 w-12 shrink-0 place-items-center rounded-full transition-colors',
                  voice.listening ? 'bg-brand text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200', !voice.sttSupported && 'opacity-50')}>
                {voice.listening && <span className="absolute inset-0 animate-ping rounded-full bg-brand/40" aria-hidden />}
                <Mic className="relative h-5 w-5" />
              </button>
              <input
                ref={inputRef}
                value={voice.listening && voice.interim ? voice.interim : input}
                onChange={(e) => { setInput(e.target.value); if (!e.target.value.trim()) setVoiceHeard(false); }}
                placeholder={t('advisor.placeholder')}
                aria-label={t('advisor.placeholder')}
                disabled={phase !== 'ready'}
                maxLength={2000}
                autoComplete="off"
                className="min-h-[48px] min-w-0 flex-1 rounded-full border border-slate-300 bg-white px-4 text-[16px] text-ink placeholder:text-slate-400 disabled:bg-slate-50"
              />
              <button type="submit" disabled={busy || phase !== 'ready' || !input.trim()} aria-label={t('advisor.send')} title={t('advisor.send')}
                className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-brand text-white transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-40">
                <SendHorizonal className="h-5 w-5" />
              </button>
            </div>
          </form>
        </section>

        <aside className="hidden lg:block" aria-label={t('advisor.profile.title')}>
          <Card className="sticky top-24">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h2 className="text-base font-bold text-ink">{t('advisor.profile.title')}</h2>
              {profileCount(prof) > 0 && <span className="text-xs font-semibold text-slate-500">{t('advisor.profile.count', { n: profileCount(prof) })}</span>}
            </div>
            <div className="max-h-[calc(100dvh-14rem)] overflow-y-auto">{profileBody}</div>
          </Card>
        </aside>
      </div>

      <BottomSheet open={sheet} onClose={() => setSheet(false)} title={t('advisor.profile.title')} closeLabel={t('common.btn.close')}>
        {profileBody}
      </BottomSheet>
    </div>
  );
}
