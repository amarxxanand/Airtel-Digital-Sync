'use client';
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { isLang, LANGS, type Lang } from './types';
import { lookup, type TKey } from './registry';

export { LANGS, isLang } from './types';
export type { Lang } from './types';
export type { TKey } from './registry';

export const LANG_STORAGE_KEY = 'udyam.lang';
export type TParams = Record<string, string | number>;

export function interpolate(s: string, params?: TParams): string {
  if (!params) return s;
  return s.replace(/\{(\w+)\}/g, (m, k: string) => (k in params ? String(params[k]) : m));
}

interface I18nCtx {
  lang: Lang;
  setLang: (l: Lang) => void;
  /** Typed lookup: t('common.btn.continue'). Falls back to English, then to the key. */
  t: (key: TKey, params?: TParams) => string;
  /** Untyped lookup for dynamic keys (e.g. `quote.cat.${category}`). */
  tx: (key: string, params?: TParams) => string;
}

const Ctx = createContext<I18nCtx>({
  lang: 'en',
  setLang: () => {},
  t: (k, p) => interpolate(lookup('en', k) ?? k, p),
  tx: (k, p) => interpolate(lookup('en', k) ?? k, p),
});

export function LanguageProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>('en');

  // First load: ?lang=xx wins, then localStorage, then English.
  useEffect(() => {
    let next: Lang = 'en';
    try {
      const q = new URLSearchParams(window.location.search).get('lang');
      const stored = window.localStorage.getItem(LANG_STORAGE_KEY);
      if (isLang(q)) {
        next = q;
        window.localStorage.setItem(LANG_STORAGE_KEY, q);
      } else if (isLang(stored)) next = stored;
    } catch {
      /* storage blocked: stay on English */
    }
    setLangState(next);
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      window.localStorage.setItem(LANG_STORAGE_KEY, l);
    } catch {
      /* ignore */
    }
  }, []);

  const value = useMemo<I18nCtx>(() => {
    const tx = (key: string, params?: TParams) => interpolate(lookup(lang, key) ?? key, params);
    return { lang, setLang, t: tx, tx };
  }, [lang, setLang]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useI18n = () => useContext(Ctx);
export const langMeta = (l: Lang) => LANGS.find((x) => x.code === l)!;
