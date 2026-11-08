'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, BadgeCheck, Camera, CheckCheck, ExternalLink, FileText, List, Paperclip, Phone, RotateCcw, SendHorizonal, Video, X } from 'lucide-react';
import { useI18n } from '@/i18n';
import { useJourney } from '@/lib/journey';
import { post, get, ApiError, errorKey } from '@/lib/api';
import { Button, Card, ErrorBanner, Toggle } from '@/components/ui';
import { cn } from '@/lib/utils';

type Payload = Record<string, any>; // Cloud API shapes are loose by nature

interface WaMsg {
  id: string;
  dir: 'in' | 'out'; // 'in' = from the bot to the user (rendered left), 'out' = sent by the user (right)
  ts: string;
  payload: Payload;
}
interface Exchange { id: string; request: Payload; response: Payload[] }

const WA_KEY = 'udyam.waid';
let seq = 0;
const nid = () => `w${Date.now().toString(36)}${seq++}`;

function genWaId(): string {
  const tail = Array.from({ length: 8 }, () => Math.floor(Math.random() * 10)).join('');
  return `91${['98', '97', '99', '96'][Math.floor(Math.random() * 4)]}${tail}`;
}
function loadWaId(): string {
  try {
    const v = window.localStorage.getItem(WA_KEY);
    if (v && /^\d{10,15}$/.test(v)) return v;
    const n = genWaId();
    window.localStorage.setItem(WA_KEY, n);
    return n;
  } catch { return genWaId(); }
}
const mask = (id: string) => `+${id.slice(0, 2)} ${id.slice(2, 4)}••• ••${id.slice(-3)}`;
const hhmm = (d: Date | string) => {
  const x = typeof d === 'string' ? new Date(d) : d;
  return Number.isNaN(x.getTime()) ? '' : x.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false });
};

/** *bold* and bare URLs, as WhatsApp renders them. */
function Rich({ text }: { text: string }) {
  const parts = text.split(/(\*[^*\n]+\*|https?:\/\/[^\s]+)/g);
  return (
    <>
      {parts.map((p, i) => {
        if (/^\*[^*\n]+\*$/.test(p)) return <strong key={i}>{p.slice(1, -1)}</strong>;
        if (/^https?:\/\//.test(p)) return <a key={i} href={p} target="_blank" rel="noreferrer" className="break-all text-[#027EB5] underline">{p}</a>;
        return <span key={i}>{p}</span>;
      })}
    </>
  );
}

function bodyText(p: Payload): string {
  if (p.type === 'text') return p.text?.body ?? '';
  if (p.type === 'interactive') return p.interactive?.body?.text ?? '';
  if (p.type === 'document') return p.document?.caption ?? '';
  return '';
}

function Bubble({ m, last, busy, onReply, onOpenList, openLabel, pdfLabel, openDocLabel }: {
  m: WaMsg; last: boolean; busy: boolean; onReply: (id: string, title: string) => void; onOpenList: (p: Payload) => void; openLabel: string; pdfLabel: string; openDocLabel: string;
}) {
  const mine = m.dir === 'out';
  const p = m.payload;
  const inter = p.type === 'interactive' ? p.interactive : null;
  const buttons: { id: string; title: string }[] = inter?.type === 'button' ? (inter.action?.buttons ?? []).map((b: Payload) => b.reply) : [];
  const listBtn: string | undefined = inter?.type === 'list' ? inter.action?.button : undefined;
  return (
    <div className={cn('flex flex-col', mine ? 'items-end' : 'items-start')}>
      <div className={cn('relative max-w-[85%] rounded-lg px-2.5 pb-1.5 pt-1.5 text-[14.5px] leading-snug text-[#111B21] shadow-[0_1px_0.5px_rgba(11,20,26,.13)]',
        mine ? 'rounded-tr-none bg-[#D9FDD3]' : 'rounded-tl-none bg-white')}>
        {p.type === 'document' && (
          <div className="mb-1.5 flex items-center gap-3 rounded-md bg-black/[.05] p-2.5">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-md bg-[#E53935] text-white"><FileText className="h-5 w-5" aria-hidden /></span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13.5px] font-semibold">{p.document?.filename}</p>
              <p className="text-xs text-[#667781]">{pdfLabel}</p>
            </div>
            <a href={p.document?.link} target="_blank" rel="noreferrer" aria-label={`${openDocLabel} ${p.document?.filename ?? ''}`}
              className="inline-flex min-h-[36px] items-center gap-1 rounded-full bg-white px-3 text-xs font-bold text-[#027EB5] shadow-sm">
              {openLabel}<ExternalLink className="h-3 w-3" aria-hidden />
            </a>
          </div>
        )}
        <p className="whitespace-pre-line break-words"><Rich text={bodyText(p)} /></p>
        <span className="float-right -mb-0.5 ml-3 mt-1 inline-flex items-center gap-0.5 text-[11px] text-[#667781]">
          {hhmm(m.ts)}
          {mine && <CheckCheck className="h-4 w-4 text-[#53BDEB]" aria-hidden />}
        </span>
        <span className="clear-both block" />
      </div>
      {buttons.length > 0 && (
        <div className="mt-1 flex w-full max-w-[85%] flex-col gap-1">
          {buttons.map((b) => (
            <button key={b.id} type="button" disabled={busy || !last} onClick={() => onReply(b.id, b.title)}
              className="min-h-[44px] rounded-lg bg-white px-3 text-center text-[14.5px] font-semibold text-[#027EB5] shadow-[0_1px_0.5px_rgba(11,20,26,.13)] transition-colors hover:bg-slate-50 disabled:cursor-default disabled:text-[#027EB5]/50">
              {b.title}
            </button>
          ))}
        </div>
      )}
      {listBtn && (
        <button type="button" disabled={busy || !last} onClick={() => onOpenList(p)}
          className="mt-1 flex min-h-[44px] w-full max-w-[85%] items-center justify-center gap-2 rounded-lg bg-white px-3 text-[14.5px] font-semibold text-[#027EB5] shadow-[0_1px_0.5px_rgba(11,20,26,.13)] hover:bg-slate-50 disabled:cursor-default disabled:text-[#027EB5]/50">
          <List className="h-4 w-4" aria-hidden />{listBtn}
        </button>
      )}
    </div>
  );
}

const wrap = (to: string, payload: Payload): Payload => ({ messaging_product: 'whatsapp', recipient_type: 'individual', to, ...payload });

export default function WhatsAppSim() {
  const { t, lang } = useI18n();
  const journey = useJourney();
  const [waId, setWaId] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<WaMsg[]>([]);
  const [log, setLog] = useState<Exchange[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<{ e: unknown; retry: () => void } | null>(null);
  const [input, setInput] = useState('');
  const [listFor, setListFor] = useState<Payload | null>(null);
  const [attach, setAttach] = useState(false);
  const [showApi, setShowApi] = useState(false);
  const [booted, setBooted] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const partner = journey.partnerCode;

  const exchange = useCallback(async (id: string, body: { text?: string; reply_id?: string }, shownUser?: string) => {
    setBusy(true); setErr(null);
    const sent = new Date().toISOString();
    if (shownUser) setMsgs((p) => [...p, { id: nid(), dir: 'out', ts: sent, payload: { type: 'text', text: { body: shownUser } } }]);
    try {
      const res = await post<{ messages: Payload[] }>('/whatsapp/inbound', { wa_id: id, ...body, partner_code: partner || undefined });
      const now = new Date().toISOString();
      setMsgs((p) => [...p, ...res.messages.map((payload) => ({ id: nid(), dir: 'in' as const, ts: now, payload }))]);
      setLog((p) => [...p.slice(-3), {
        id: nid(),
        request: { from: mask(id), type: body.reply_id ? 'interactive' : 'text', ...(body.reply_id ? { interactive: { type: 'button_reply', button_reply: { id: body.reply_id, title: shownUser } } } : { text: { body: body.text } }) },
        response: res.messages.map((m) => wrap(mask(id), m)),
      }]);
    } catch (e) {
      setErr({ e, retry: () => { void exchange(id, body); } });
    } finally { setBusy(false); }
  }, [partner]);

  // Boot: restore history for this demo number, or greet with "Hi".
  useEffect(() => {
    if (!journey.ready || booted) return;
    setBooted(true);
    const id = loadWaId();
    setWaId(id);
    (async () => {
      try {
        const conv = await get<{ messages: { dir: string; ts: string; payload: Payload }[] }>(`/whatsapp/conversations/${id}`);
        const titles = new Map<string, string>();
        for (const h of conv.messages) {
          const ix = h.payload?.interactive;
          for (const r of ix?.action?.sections?.flatMap((s: Payload) => s.rows) ?? []) titles.set(r.id, r.title);
          for (const b of ix?.action?.buttons ?? []) titles.set(b.reply.id, b.reply.title);
        }
        const restored: WaMsg[] = conv.messages.map((h) => h.dir === 'out'
          ? { id: nid(), dir: 'in' as const, ts: h.ts, payload: h.payload }
          : { id: nid(), dir: 'out' as const, ts: h.ts, payload: { type: 'text', text: { body: h.payload.text ?? titles.get(h.payload.reply_id) ?? h.payload.reply_id ?? '' } } });
        if (restored.length) { setMsgs(restored); return; }
      } catch (e) {
        if (!(e instanceof ApiError && e.isNotFound)) { setErr({ e, retry: () => window.location.reload() }); return; }
      }
      void exchange(id, { text: 'Hi' }, 'Hi');
    })();
  }, [journey.ready, booted, exchange]);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [msgs, busy, err]);

  const reply = (rid: string, title: string) => { if (waId) { setListFor(null); void exchange(waId, { reply_id: rid }, title); } };
  const submit = () => {
    const v = input.trim();
    if (!v || !waId || busy) return;
    setInput('');
    void exchange(waId, { text: v }, v);
  };
  const reset = () => {
    const n = genWaId();
    try { window.localStorage.setItem(WA_KEY, n); } catch { /* ignore */ }
    setWaId(n); setMsgs([]); setLog([]); setErr(null); setListFor(null);
    void exchange(n, { text: 'Hi' }, 'Hi');
  };

  const lastBot = [...msgs].reverse().find((m) => m.dir === 'in');
  const listRows: { id: string; title: string; description?: string }[][] = (listFor?.interactive?.action?.sections ?? []).map((s: Payload) => s.rows);

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[auto_minmax(0,1fr)] lg:gap-10">
      {/* Phone */}
      <div className="theme-light mx-auto w-full sm:max-w-[390px] sm:rounded-[2.6rem] sm:bg-ink sm:p-2.5 sm:shadow-pop">
        <div className="relative flex h-[calc(100dvh-11rem)] min-h-[480px] flex-col overflow-hidden rounded-2xl ring-1 ring-slate-300 sm:h-[min(720px,calc(100dvh-8rem))] sm:rounded-[2.1rem] sm:ring-0">
          <header className="flex shrink-0 items-center gap-2 bg-[#075E54] px-2.5 py-2.5 text-white sm:pt-4">
            <Link href="/" aria-label="Accel Business" className="grid h-9 w-7 place-items-center"><ArrowLeft className="h-5 w-5" aria-hidden /></Link>
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-white text-brand" aria-hidden><span className="text-lg font-black">A</span></span>
            <div className="min-w-0 flex-1 leading-tight">
              <p className="flex items-center gap-1 text-[16px] font-semibold"><span className="truncate">Accel Business</span><BadgeCheck className="h-4 w-4 shrink-0 fill-[#25D366] text-[#075E54]" aria-label={t('whatsapp.verified')} /></p>
              <p className="text-xs text-white/80">{busy ? t('whatsapp.typing') : t('whatsapp.online')}</p>
            </div>
            <Video className="h-5 w-5 opacity-80" aria-hidden />
            <Phone className="h-5 w-5 opacity-80" aria-hidden />
            <button type="button" onClick={reset} aria-label={t('whatsapp.reset')} title={t('whatsapp.reset')} className="grid h-10 w-10 place-items-center rounded-full hover:bg-white/10"><RotateCcw className="h-5 w-5" /></button>
          </header>

          <div className="flex-1 space-y-1.5 overflow-y-auto bg-[#ECE5DD] px-3 py-3" aria-live="polite"
            style={{ backgroundImage: 'radial-gradient(rgba(0,0,0,.045) 1px, transparent 1px)', backgroundSize: '16px 16px' }}>
            <p className="mx-auto max-w-[92%] rounded-lg bg-[#FFF3C4] px-3 py-1.5 text-center text-[12px] leading-snug text-[#54492A]">{t('whatsapp.banner')}</p>
            {msgs.map((m) => (
              <Bubble key={m.id} m={m} last={m.id === lastBot?.id || (m.dir === 'in' && msgs[msgs.length - 1]?.id === m.id)} busy={busy}
                onReply={reply} onOpenList={setListFor} openLabel={t('whatsapp.doc.open')} openDocLabel={t('whatsapp.doc.open')} pdfLabel={t('whatsapp.doc.pdf')} />
            ))}
            {busy && (
              <div className="flex w-14 items-center justify-center gap-1 rounded-lg rounded-tl-none bg-white py-3 shadow-sm" role="status" aria-label={t('whatsapp.typing')}>
                {[0, 1, 2].map((i) => <span key={i} className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-400" style={{ animationDelay: `${i * 140}ms` }} />)}
              </div>
            )}
            {err && <ErrorBanner tone="warning" message={t('whatsapp.err.send')} detail={t(errorKey(err.e))} onRetry={err.retry} retryLabel={t('common.btn.retry')} />}
            <div ref={bottomRef} />
          </div>

          <form className="flex shrink-0 items-center gap-2 bg-[#F0F2F5] p-2 pb-safe" onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <div className="flex min-h-[46px] min-w-0 flex-1 items-center gap-1 rounded-full bg-white pl-4 pr-1">
              <input value={input} onChange={(e) => setInput(e.target.value)} placeholder={t('whatsapp.placeholder')} aria-label={t('whatsapp.placeholder')} maxLength={2000} autoComplete="off"
                className="min-w-0 flex-1 bg-transparent py-2 text-[16px] text-[#111B21] placeholder:text-[#667781] focus:outline-none" />
              <button type="button" onClick={() => setAttach(true)} aria-label={t('whatsapp.attach')} title={t('whatsapp.attach')} className="grid h-10 w-10 place-items-center rounded-full text-[#54656F] hover:bg-slate-100"><Paperclip className="h-5 w-5" /></button>
              <button type="button" onClick={() => setAttach(true)} aria-label={t('whatsapp.attach')} title={t('whatsapp.attach')} className="grid h-10 w-10 place-items-center rounded-full text-[#54656F] hover:bg-slate-100"><Camera className="h-5 w-5" /></button>
            </div>
            <button type="submit" disabled={busy || !input.trim() || !waId} aria-label={t('whatsapp.send')} title={t('whatsapp.send')}
              className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-[#00A884] text-white disabled:opacity-50"><SendHorizonal className="h-5 w-5" /></button>
          </form>

          {listFor && (
            <div className="absolute inset-0 z-20 flex items-end bg-black/40" onClick={() => setListFor(null)}>
              <div role="dialog" aria-modal="true" aria-label={listFor.interactive?.action?.button} onClick={(e) => e.stopPropagation()} className="flex max-h-[85%] w-full animate-slide-up flex-col rounded-t-2xl bg-white">
                <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-2">
                  <button type="button" onClick={() => setListFor(null)} aria-label={t('common.btn.close')} className="grid h-11 w-11 place-items-center rounded-full hover:bg-slate-100"><X className="h-5 w-5" /></button>
                  <p className="flex-1 font-semibold text-[#111B21]">{listFor.interactive?.action?.button}</p>
                </div>
                <div className="overflow-y-auto pb-safe">
                  {(listFor.interactive?.action?.sections ?? []).map((s: Payload, si: number) => (
                    <div key={si}>
                      {s.title && <p className="px-4 pb-1 pt-3 text-sm font-semibold text-[#00A884]">{s.title}</p>}
                      {listRows[si]?.map((r) => (
                        <button key={r.id} type="button" onClick={() => reply(r.id, r.title)} className="flex min-h-[52px] w-full items-center gap-3 px-4 py-2 text-left hover:bg-slate-50">
                          <span className="h-5 w-5 shrink-0 rounded-full border-2 border-[#8696A0]" aria-hidden />
                          <span className="min-w-0 flex-1"><span className="block text-[15px] text-[#111B21]">{r.title}</span>{r.description && <span className="block text-xs text-[#667781]">{r.description}</span>}</span>
                        </button>
                      ))}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {attach && (
            <div className="absolute inset-0 z-30 grid place-items-center bg-black/50 p-5" onClick={() => setAttach(false)}>
              <div role="dialog" aria-modal="true" aria-label={t('whatsapp.attach.title')} onClick={(e) => e.stopPropagation()} className="w-full rounded-2xl bg-white p-5 shadow-pop">
                <p className="text-lg font-bold text-ink">{t('whatsapp.attach.title')}</p>
                <p className="mt-2 text-sm leading-relaxed text-slate-600">{t('whatsapp.attach.body')}</p>
                <Button block className="mt-4" onClick={() => setAttach(false)}>{t('whatsapp.attach.ok')}</Button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Side panel */}
      <div className="min-w-0 space-y-4">
        <div>
          <h1 className="break-words text-2xl font-extrabold tracking-tight text-ink sm:text-3xl">{t('whatsapp.title')}</h1>
          <p className="mt-1 text-slate-600">{t('whatsapp.sub')}</p>
          {waId && <p className="mt-2 text-sm font-medium text-slate-500">{t('whatsapp.number', { n: mask(waId) })}</p>}
        </div>

        <Card className="hidden lg:block">
          <h2 className="mb-3 font-bold text-ink">{t('whatsapp.side.title')}</h2>
          <ol className="space-y-2.5">
            {(['s1', 's2', 's3', 's4'] as const).map((k, i) => (
              <li key={k} className="flex gap-3 text-sm text-slate-700">
                <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-[#DCF8C6] text-xs font-bold text-[#075E54]">{i + 1}</span>
                <span className="pt-0.5">{t(`whatsapp.side.${k}`)}</span>
              </li>
            ))}
          </ol>
        </Card>

        <Card>
          <Toggle checked={showApi} onChange={setShowApi} label={t('whatsapp.payloads.show')} />
          {showApi && (
            <div className="mt-4 space-y-3">
              <h2 className="text-sm font-bold text-ink">{t('whatsapp.payloads.title')}</h2>
              {log.length === 0 && <p className="text-sm text-slate-500">{t('whatsapp.payloads.empty')}</p>}
              {[...log].reverse().slice(0, 2).map((x) => (
                <div key={x.id} className="space-y-2">
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('whatsapp.payloads.in')}</p>
                  <pre className="max-h-40 overflow-auto rounded-xl bg-ink p-3 text-[12px] leading-relaxed text-emerald-200">{JSON.stringify(x.request, null, 2)}</pre>
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('whatsapp.payloads.out')}</p>
                  <pre className="max-h-72 overflow-auto rounded-xl bg-ink p-3 text-[12px] leading-relaxed text-sky-200">{JSON.stringify(x.response, null, 2)}</pre>
                </div>
              ))}
            </div>
          )}
        </Card>

        <div className="rounded-2xl bg-[#E7F6EE] p-4 text-sm text-[#075E54]">
          <p className="font-bold">{t('whatsapp.prod.title')}</p>
          <p className="mt-1 leading-relaxed">{t('whatsapp.prod.note')}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={reset} iconLeft={<RotateCcw className="h-4 w-4" aria-hidden />}>{t('whatsapp.reset')}</Button>
          <Link href="/advisor/" className="inline-flex min-h-[44px] items-center rounded-xl px-3 text-sm font-semibold text-brand-hover hover:underline">{t('whatsapp.cta.web')}</Link>
        </div>
      </div>
    </div>
  );
}
