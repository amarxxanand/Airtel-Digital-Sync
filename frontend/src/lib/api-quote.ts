import type { BusinessProfile, CartLine, EligibilityIssue, Product, QuoteLineOut, QuoteOut } from './types';

/** QuoteOut plus additive backend fields not yet in lib/types.ts. */
export type Quote = QuoteOut & { share_url?: string | null; discount_note?: string | null; quote_date?: string | null };

/** /catalogue/products returns a bare list of ProductOut (Product + rules). */
export type CatalogueProduct = Product & { rules?: string[] };

/** One row of the builder cart. `on=false` keeps the row visible so it can be switched back on. */
export interface CartRow {
  product_id: string;
  quantity: number;
  on: boolean;
}

/** Display metadata for a product, from quote lines and/or the catalogue. */
export interface LineMeta {
  product_id: string;
  product_name: string;
  category: string;
  unit: string;
  unit_price_inr: number;
  one_time_inr: number; // per unit
  min_contract_months: number;
  reason?: string | null;
}

export const BASE_IDS = ['P01', 'P02', 'P03', 'P04', 'P05', 'P06'];
export const CONTRACT_OPTIONS = [1, 3, 6, 12, 24] as const;
export const COUNTABLE = ['line', 'user', 'camera', 'device', 'counter', 'vehicle', 'site', 'number', 'channel'];

export const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '');
export const unitWord = (unit: string) => slug(unit.replace(/^per\s+/i, ''));
export const isCountable = (unit: string) => COUNTABLE.includes(unitWord(unit));

export function metaFromLine(l: QuoteLineOut): LineMeta {
  const q = Math.max(1, l.quantity);
  return {
    product_id: l.product_id, product_name: l.product_name, category: l.category, unit: l.unit,
    unit_price_inr: l.unit_price_inr, one_time_inr: Math.round(l.one_time_inr / q),
    min_contract_months: l.min_contract_months, reason: l.reason,
  };
}

/** List price = middle of the catalogue band, rounded half-up (same rule as backend quote/pricing.py). */
export const listUnitPrice = (p: Pick<Product, 'price_min_inr' | 'price_max_inr'>) => Math.round((p.price_min_inr + p.price_max_inr) / 2);

export function metaFromProduct(p: CatalogueProduct): LineMeta {
  return {
    product_id: p.product_id, product_name: p.product_name, category: p.category, unit: p.unit,
    unit_price_inr: listUnitPrice(p), one_time_inr: p.setup_fee_inr, min_contract_months: p.min_contract_months,
    reason: p.description,
  };
}

export const toCartLines = (rows: CartRow[]): CartLine[] => rows.filter((r) => r.on).map((r) => ({ product_id: r.product_id, quantity: r.quantity }));

/** Is a catalogue product a sensible extra for this business? */
export function isSensibleExtra(p: CatalogueProduct, profile: BusinessProfile, enabledIds: Set<string>): boolean {
  if (profile.segment && p.target_segments.length && !p.target_segments.includes(profile.segment)) return false;
  if (profile.city_tier && p.city_tiers.length && !p.city_tiers.includes(profile.city_tier)) return false;
  if (profile.employee_count && p.min_employees > profile.employee_count) return false;
  if (profile.num_sites && p.min_sites > profile.num_sites) return false;
  if (p.requires_one_of.length && !p.requires_one_of.some((id) => enabledIds.has(id))) return false;
  return true;
}

/** Dependents = products flagged REQUIRES_BASE. */
export function dependentIds(issues: EligibilityIssue[] | undefined): string[] {
  return Array.from(new Set((issues ?? []).filter((i) => i.code === 'REQUIRES_BASE').map((i) => i.product_id)));
}

export const hasBlockingIssue = (q: Pick<QuoteOut, 'issues'> | null) => !!q?.issues?.some((i) => (i.severity ?? 'error') === 'error');

export function shareLink(q: Quote): string {
  if (q.share_url) return q.share_url;
  if (typeof window === 'undefined') return `/q/?t=${q.share_token}`;
  return `${window.location.origin}/q/?t=${encodeURIComponent(q.share_token)}`;
}
