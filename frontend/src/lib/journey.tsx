'use client';
/**
 * JourneyProvider: one journey id threads advisor -> quote -> KYC -> order.
 * Persisted in localStorage ('udyam.journey'). Also captures ?ref=PARTNERCODE
 * (and ?assisted=1) from any landing URL for omnichannel attribution.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

export interface JourneyState {
  journeyId: string | null;
  sessionId: string | null;
  quoteId: string | null;
  kycApplicationId: string | null;
  trackingToken: string | null;
  partnerCode: string | null;
  assisted: boolean;
}

export const JOURNEY_STORAGE_KEY = 'udyam.journey';
export const EMPTY_JOURNEY: JourneyState = {
  journeyId: null, sessionId: null, quoteId: null, kycApplicationId: null, trackingToken: null, partnerCode: null, assisted: false,
};

interface JourneyCtx extends JourneyState {
  /** false until localStorage has been read (avoid hydration flicker). */
  ready: boolean;
  /** true if there is anything worth resuming (ignores partner attribution alone). */
  hasJourney: boolean;
  update: (patch: Partial<JourneyState>) => void;
  /** Clear the journey. Partner attribution is kept unless keepPartner=false. */
  reset: (keepPartner?: boolean) => void;
}

const Ctx = createContext<JourneyCtx>({ ...EMPTY_JOURNEY, ready: false, hasJourney: false, update: () => {}, reset: () => {} });

function read(): JourneyState {
  try {
    const raw = window.localStorage.getItem(JOURNEY_STORAGE_KEY);
    return raw ? { ...EMPTY_JOURNEY, ...JSON.parse(raw) } : EMPTY_JOURNEY;
  } catch {
    return EMPTY_JOURNEY;
  }
}
function write(s: JourneyState) {
  try { window.localStorage.setItem(JOURNEY_STORAGE_KEY, JSON.stringify(s)); } catch { /* ignore */ }
}

export function JourneyProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<JourneyState>(EMPTY_JOURNEY);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let s = read();
    try {
      const sp = new URLSearchParams(window.location.search);
      const ref = sp.get('ref');
      if (ref && /^[A-Za-z0-9_-]{2,32}$/.test(ref)) s = { ...s, partnerCode: ref.toUpperCase() };
      if (sp.get('assisted') === '1') s = { ...s, assisted: true };
      if (ref || sp.get('assisted')) write(s);
    } catch { /* ignore */ }
    setState(s);
    setReady(true);
  }, []);

  const update = useCallback((patch: Partial<JourneyState>) => {
    setState((prev) => {
      const next = { ...prev, ...patch };
      write(next);
      return next;
    });
  }, []);

  const reset = useCallback((keepPartner = true) => {
    setState((prev) => {
      const next = { ...EMPTY_JOURNEY, partnerCode: keepPartner ? prev.partnerCode : null };
      write(next);
      return next;
    });
  }, []);

  const value = useMemo<JourneyCtx>(() => ({
    ...state,
    ready,
    hasJourney: !!(state.journeyId || state.sessionId || state.quoteId || state.kycApplicationId || state.trackingToken),
    update,
    reset,
  }), [state, ready, update, reset]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useJourney = () => useContext(Ctx);

/** Which journey step the stored state has reached, and where to resume. */
export function resumeTarget(j: JourneyState): { href: string; step: 'discover' | 'quote' | 'kyc' | 'track' } {
  if (j.trackingToken) return { href: `/track/?t=${encodeURIComponent(j.trackingToken)}`, step: 'track' };
  if (j.kycApplicationId) return { href: `/kyc/?app=${encodeURIComponent(j.kycApplicationId)}`, step: 'kyc' };
  if (j.quoteId) return { href: `/quote/?id=${encodeURIComponent(j.quoteId)}`, step: 'quote' };
  return { href: '/advisor/', step: 'discover' };
}
