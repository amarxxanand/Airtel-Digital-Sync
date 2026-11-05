/**
 * Namespace registry. To add a namespace: create dict-<name>.ts (see README.md),
 * import it here and add ONE line to `namespaces`.
 */
import { common } from './dict-common';
import { landing } from './dict-landing';
import { privacy } from './dict-privacy';
import { advisor } from './dict-advisor';
import { quote } from './dict-quote';
import { kyc } from './dict-kyc';
import { track } from './dict-track';
import { partner } from './dict-partner';
import { whatsapp } from './dict-whatsapp';
import { demo } from './dict-demo';
import type { Lang, NsDict } from './types';

export const namespaces = {
  common,
  landing,
  privacy,
  advisor,
  quote,
  kyc,
  track,
  partner,
  whatsapp,
  demo,
} as const;

type Namespaces = typeof namespaces;
export type NsName = keyof Namespaces;
/** All valid "namespace.key" strings, derived from each namespace's English dictionary. */
export type TKey = {
  [N in keyof Namespaces]: `${N & string}.${keyof Namespaces[N]['en'] & string}`;
}[keyof Namespaces];

export function lookup(lang: Lang, fullKey: string): string | undefined {
  const dot = fullKey.indexOf('.');
  if (dot < 0) return undefined;
  const ns = (namespaces as Record<string, NsDict<Record<string, string>>>)[fullKey.slice(0, dot)];
  if (!ns) return undefined;
  const k = fullKey.slice(dot + 1);
  return ns[lang as Exclude<Lang, 'en'>]?.[k] ?? ns.en[k];
}
