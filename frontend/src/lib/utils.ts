import clsx, { type ClassValue } from 'clsx';

export const cn = (...a: ClassValue[]) => clsx(a);

const inr = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
const inr2 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** 1234567 -> "₹12,34,567". Pass {decimals:true} for paise. */
export function formatINR(n: number | null | undefined, opts: { decimals?: boolean; symbol?: boolean } = {}): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '–';
  const sym = opts.symbol === false ? '' : '₹';
  const body = opts.decimals ? inr2.format(Math.abs(n)) : inr.format(Math.abs(n));
  return `${n < 0 ? '-' : ''}${sym}${body}`;
}

export const formatNumber = (n: number) => inr.format(n);

export function formatDate(d: string | Date | null | undefined, lang = 'en-IN'): string {
  if (!d) return '–';
  const dt = typeof d === 'string' ? new Date(d) : d;
  if (Number.isNaN(dt.getTime())) return String(d);
  return dt.toLocaleDateString(lang, { day: 'numeric', month: 'short', year: 'numeric' });
}

export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
