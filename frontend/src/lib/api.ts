/**
 * Typed fetch wrapper + endpoint functions, grouped by backend module
 * (ARCHITECTURE.md section 5). Base URL: NEXT_PUBLIC_API_BASE (+ /api/v1).
 * Dev: http://localhost:8000. Prod: '' (same origin).
 */
import type {
  AdvisorTurn, BusinessProfile, CartLine, KycConsent, KycSummary, LanguageCode, LeadFeatures, LeadScore,
  Loose, OrderSummary, PartnerDashboard, Product, QuoteOut, Recommendation, TrackedOrder,
  PartnerInfo, TriageResponse, Commissions, ReferralLink,
  HealthStatus, EligibilityIssue, SegmentCode,
} from './types';

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? '').replace(/\/$/, '');
export const API_PREFIX = `${API_BASE}/api/v1`;
const DEFAULT_TIMEOUT_MS = 20_000;

export class ApiError extends Error {
  status: number;
  detail: string;
  body?: unknown;
  /** 0 = network failure / CORS / server down; -1 = client timeout. */
  constructor(status: number, detail: string, body?: unknown) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.body = body;
  }
  get isNetwork() { return this.status === 0; }
  get isTimeout() { return this.status === -1; }
  get isNotFound() { return this.status === 404; }
}

export interface RequestOpts {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
  headers?: Record<string, string>;
  timeoutMs?: number;
  signal?: AbortSignal;
}

function qs(query?: RequestOpts['query']): string {
  if (!query) return '';
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== '') p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : '';
}

function extractDetail(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) return d.map((e) => (e && typeof e === 'object' && 'msg' in e ? String((e as Loose).msg) : String(e))).join('; ');
    if (d) return JSON.stringify(d);
  }
  return fallback;
}

async function send<T>(path: string, init: RequestInit, opts: RequestOpts, parse: 'json' | 'blob' | 'text'): Promise<T> {
  const ctrl = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; ctrl.abort(); }, opts.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  opts.signal?.addEventListener('abort', () => ctrl.abort());
  try {
    const res = await fetch(`${API_PREFIX}${path}${qs(opts.query)}`, { ...init, signal: ctrl.signal });
    if (!res.ok) {
      let body: unknown;
      try { body = await res.json(); } catch { /* non-JSON error */ }
      throw new ApiError(res.status, extractDetail(body, res.statusText || `HTTP ${res.status}`), body);
    }
    if (res.status === 204) return undefined as T;
    if (parse === 'blob') return (await res.blob()) as T;
    if (parse === 'text') return (await res.text()) as T;
    return (await res.json()) as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (timedOut) throw new ApiError(-1, 'Request timed out');
    if (e instanceof DOMException && e.name === 'AbortError') throw new ApiError(-2, 'Request cancelled');
    throw new ApiError(0, 'Network error: cannot reach the server');
  } finally {
    clearTimeout(timer);
  }
}

export function request<T = Loose>(path: string, opts: RequestOpts = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json', ...opts.headers };
  let body: BodyInit | undefined;
  if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }
  return send<T>(path, { method: opts.method ?? 'GET', headers, body }, opts, 'json');
}

/** multipart/form-data upload (do not set Content-Type: the browser adds the boundary). */
export function upload<T = Loose>(path: string, fields: Record<string, string | Blob | File>, opts: RequestOpts = {}): Promise<T> {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) fd.append(k, v);
  return send<T>(path, { method: opts.method ?? 'POST', headers: { Accept: 'application/json', ...opts.headers }, body: fd }, { timeoutMs: 60_000, ...opts }, 'json');
}

export const get = <T = Loose>(path: string, query?: RequestOpts['query'], opts: RequestOpts = {}) => request<T>(path, { ...opts, query });
export const post = <T = Loose>(path: string, body?: unknown, opts: RequestOpts = {}) => request<T>(path, { ...opts, method: 'POST', body: body ?? {} });
export const patch = <T = Loose>(path: string, body?: unknown, opts: RequestOpts = {}) => request<T>(path, { ...opts, method: 'PATCH', body: body ?? {} });

/** URL for things the browser loads directly (PDF download, images). */
export const apiUrl = (path: string) => `${API_PREFIX}${path}`;

/** Friendly message key for an error: map to common.err.* in the UI. */
export function errorKey(e: unknown): 'common.err.network' | 'common.err.timeout' | 'common.err.generic' | 'common.err.notFound' {
  if (e instanceof ApiError) {
    if (e.isNetwork) return 'common.err.network';
    if (e.isTimeout) return 'common.err.timeout';
    if (e.isNotFound) return 'common.err.notFound';
  }
  return 'common.err.generic';
}

// ============================ system ============================
export const system = {
  health: () => get<HealthStatus>('/health'),
  meta: () => get<Loose>('/meta'),
  journey: (journeyId: string) => get<Loose>(`/journeys/${encodeURIComponent(journeyId)}`),
};

// ============================ catalogue ============================
export const catalogue = {
  products: (lang?: string) => get<Product[] | { products: Product[] }>(`/catalogue/products${lang && lang !== 'en' ? `?lang=${encodeURIComponent(lang)}` : ''}`),
  product: (id: string) => get<Product>(`/catalogue/products/${encodeURIComponent(id)}`),
  cities: () => get<Loose[]>('/catalogue/cities'),
  classify: (business_type: string) => post<{ segment: SegmentCode; segment_label: string; confidence: number }>('/catalogue/classify', { business_type }),
  eligibility: (profile: BusinessProfile, cart: CartLine[]) => post<{ valid: boolean; issues: EligibilityIssue[] }>('/catalogue/eligibility', { profile, cart }),
  recommend: (profile: BusinessProfile) => post<Recommendation>('/catalogue/recommend', { profile }),
};

// ============================ quotes ============================
export interface QuoteReq {
  journey_id?: string | null;
  profile: BusinessProfile;
  lines: CartLine[];
  contract_months?: number | null;
  partner_code?: string | null;
  /** Localizes quote line reasons (backend falls back to English). */
  language?: string | null;
}
export const quotes = {
  /** Not saved. Use for live repricing on every toggle. */
  preview: (req: Pick<QuoteReq, 'profile' | 'lines' | 'contract_months' | 'language'>, signal?: AbortSignal) => post<QuoteOut>('/quotes/preview', req, { signal }),
  create: (req: QuoteReq) => post<QuoteOut>('/quotes', req),
  get: (id: string, lang?: string) => get<QuoteOut>(`/quotes/${encodeURIComponent(id)}`, lang ? { lang } : undefined),
  update: (id: string, body: { lines?: CartLine[]; contract_months?: number; language?: string }) => patch<QuoteOut>(`/quotes/${encodeURIComponent(id)}`, body),
  accept: (id: string, lang?: string) => post<QuoteOut>(`/quotes/${encodeURIComponent(id)}/accept${lang ? `?lang=${encodeURIComponent(lang)}` : ''}`),
  shared: (token: string, lang?: string) => get<QuoteOut>(`/quotes/shared/${encodeURIComponent(token)}`, lang ? { lang } : undefined),
  /** PDF in the given UI language (backend falls back to English). */
  pdfUrl: (id: string, lang?: string) =>
    apiUrl(`/quotes/${encodeURIComponent(id)}/pdf${lang && lang !== 'en' ? `?lang=${encodeURIComponent(lang)}` : ''}`),
};

// ============================ advisor ============================
export interface AdvisorStartReq {
  language: LanguageCode;
  channel?: string;
  partner_code?: string | null;
  assisted?: boolean;
  prefill_profile?: BusinessProfile;
}
export const advisor = {
  languages: () => get<Loose>('/advisor/languages'),
  start: (req: AdvisorStartReq) => post<AdvisorTurn>('/advisor/sessions', req),
  send: (sessionId: string, msg: { text?: string; quick_reply_id?: string }) => post<AdvisorTurn>(`/advisor/sessions/${encodeURIComponent(sessionId)}/messages`, msg, { timeoutMs: 60_000 }),
  patchProfile: (sessionId: string, profile: BusinessProfile) => patch<AdvisorTurn>(`/advisor/sessions/${encodeURIComponent(sessionId)}/profile`, profile),
  resume: (sessionId: string) => get<AdvisorTurn>(`/advisor/sessions/${encodeURIComponent(sessionId)}`),
  explain: (product_id: string, language: LanguageCode) => post<{ text: string }>('/advisor/explain', { product_id, language }),
};

// ============================ kyc ============================
export const kyc = {
  consentNotice: (lang: string) => get<Loose>('/kyc/consent/notice', { lang }),
  createApplication: (req: { journey_id?: string | null; quote_id?: string | null; language: LanguageCode; consent: KycConsent }) => post<Loose & { application_id?: string; id?: string }>('/kyc/applications', req),
  uploadDocument: (appId: string, doc_type: string, file: File | Blob) => upload<Loose>(`/kyc/applications/${encodeURIComponent(appId)}/documents`, { doc_type, file }),
  verify: (appId: string) => post<Loose>(`/kyc/applications/${encodeURIComponent(appId)}/verify`, undefined, { timeoutMs: 90_000 }),
  getApplication: (appId: string) => get<Loose & Partial<KycSummary>>(`/kyc/applications/${encodeURIComponent(appId)}`),
  withdrawConsent: (appId: string) => post<Loose>(`/kyc/applications/${encodeURIComponent(appId)}/withdraw-consent`),
  gstinLookup: (gstin: string) => get<Loose>(`/kyc/gstin-lookup/${encodeURIComponent(gstin)}`),
  udyamLookup: (udyam: string) => get<Loose>(`/kyc/udyam-lookup/${encodeURIComponent(udyam)}`),
  specimens: () => get<Loose>('/kyc/specimens'),
  runSpecimen: (applicantId: string, body: { journey_id?: string | null; quote_id?: string | null } = {}) => post<Loose>(`/kyc/specimens/${encodeURIComponent(applicantId)}/run`, body, { timeoutMs: 90_000 }),
  benchmark: () => get<Loose>('/kyc/benchmark', undefined, { timeoutMs: 90_000 }),
};

// ============================ orders ============================
export const orders = {
  create: (req: { quote_id: string; kyc_application_id: string; contact_phone?: string; preferred_slot?: string }) => post<OrderSummary>('/orders', req),
  track: (token: string) => get<TrackedOrder>(`/orders/track/${encodeURIComponent(token)}`),
  slots: (token: string) => get<Loose>(`/orders/track/${encodeURIComponent(token)}/slots`),
  reschedule: (token: string, slot_id: string) => post<Loose>(`/orders/track/${encodeURIComponent(token)}/reschedule`, { slot_id }),
  /** Demo only. */
  advance: (orderId: string, adminToken: string) => post<TrackedOrder>(`/orders/${encodeURIComponent(orderId)}/advance`, undefined, { headers: { 'X-Admin-Token': adminToken } }),
  notifications: (orderId: string, adminToken: string) => get<Loose[]>(`/orders/${encodeURIComponent(orderId)}/notifications`, undefined, { headers: { 'X-Admin-Token': adminToken } }),
};

// ============================ leads / ML ============================
export const leads = {
  score: (features: LeadFeatures) => post<LeadScore>('/leads/propensity-score', features),
  scoreBatch: (items: LeadFeatures[]) => post<LeadScore[]>('/leads/propensity-score/batch', items),
  modelCard: () => get<Loose>('/leads/model-card'),
  insights: () => get<Loose>('/leads/insights'),
  get: (leadId: string) => get<Loose>(`/leads/${encodeURIComponent(leadId)}`),
};

// ============================ partner ============================
export type TriageAction = 'whatsapp' | 'call' | 'assist' | 'snooze' | 'won' | 'lost';
export const partner = {
  list: () => get<{ partners: PartnerInfo[] }>('/partner/partners'),
  one: (code: string) => get<PartnerInfo>(`/partner/partners/${encodeURIComponent(code)}`),
  dashboard: (partner_code: string) => get<PartnerDashboard>('/partner/dashboard', { partner_code }),
  triage: (q: { partner_code: string; segment?: string; city?: string; tier?: number | string; source?: 'historical' | 'live' | 'all'; limit?: number }) => get<TriageResponse>('/partner/triage', q),
  triageAction: (itemId: string, body: { action: TriageAction; note?: string }) => post<Loose>(`/partner/triage/${encodeURIComponent(itemId)}/action`, body),
  referralLink: (partner_code: string) => get<ReferralLink>('/partner/referral-link', { partner_code }),
  commissions: (partner_code: string) => get<Commissions>('/partner/commissions', { partner_code }),
};

// ============================ whatsapp simulator ============================
export const whatsapp = {
  inbound: (body: { wa_id: string; text?: string; reply_id?: string }) => post<{ messages: Loose[] }>('/whatsapp/inbound', body, { timeoutMs: 60_000 }),
  conversation: (waId: string) => get<Loose>(`/whatsapp/conversations/${encodeURIComponent(waId)}`),
};

export const api = { system, catalogue, quotes, advisor, kyc, orders, leads, partner, whatsapp };
export default api;
