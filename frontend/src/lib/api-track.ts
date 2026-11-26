/** Typed calls for the tracker + judge console (verified against backend/app/schemas/orders.py). */
import { get, post, API_BASE } from './api';

export type MilestoneKey = 'placed' | 'kyc_verified' | 'feasibility' | 'dispatch' | 'installation' | 'activated';
export interface Milestone { seq: number; key: MilestoneKey; title: string; description: string; status: 'done' | 'current' | 'upcoming'; target_date: string; completed_at: string | null; progress_pct: number }
export interface Engineer { name: string; badge_id: string; phone_masked: string; rating: number; initials: string }
export interface InstallSlot { date: string; window: string; slot_id: string; label?: string | null }
export interface TrackNotification { id: number; channel: 'sms' | 'whatsapp'; to_masked: string; template: string; milestone_key?: string | null; message: string; created_at: string }
export interface OrderLine { product_id: string; product_name: string; category: string; quantity: number; unit: string; monthly_inr: number; one_time_inr: number; install_days: number }
export interface Tracker {
  order_id: string; status: string; placed_on: string; eta_date: string; days_remaining: number; progress_pct: number;
  business_name?: string | null; contact_phone_masked?: string | null; installation_address?: string | null; city?: string | null;
  milestones: Milestone[]; engineer?: Engineer | null; install_slot?: InstallSlot | null; can_reschedule: boolean;
  lines: OrderLine[]; monthly_total_inr: number; one_time_total_inr: number; notifications: TrackNotification[]; tracking_url: string; support_note?: string;
}
export interface SlotsOut { current?: InstallSlot | null; slots: InstallSlot[] }

const tok = (t: string) => encodeURIComponent(t);
export const trackApi = {
  track: (token: string, lang?: string) => get<Tracker>(`/orders/track/${tok(token)}`, lang ? { lang } : undefined),
  slots: (token: string) => get<SlotsOut>(`/orders/track/${tok(token)}/slots`),
  reschedule: (token: string, slot_id: string, lang?: string) => post<Tracker>(`/orders/track/${tok(token)}/reschedule${lang ? `?lang=${encodeURIComponent(lang)}` : ''}`, { slot_id }),
  advance: (orderId: string, adminToken: string) => post<Tracker>(`/orders/${encodeURIComponent(orderId)}/advance`, undefined, { headers: { 'X-Admin-Token': adminToken } }),
};

export const ADMIN_TOKEN_KEY = 'udyam.adminToken';
export const DEFAULT_ADMIN_TOKEN = 'demo-admin-token';
export function readAdminToken(): string { try { return window.localStorage.getItem(ADMIN_TOKEN_KEY) ?? ''; } catch { return ''; } }
export function saveAdminToken(v: string) { try { window.localStorage.setItem(ADMIN_TOKEN_KEY, v); } catch { /* ignore */ } }

// ---- judge console ----
export interface HealthInfo {
  status?: string; version?: string; reference_date?: string; llm_provider?: string; ocr_engine?: string;
  llm?: { provider?: string; model?: string | null; available?: boolean; last_latency_ms?: number | null } | null;
  ml?: { loaded?: boolean; available?: boolean; version?: string; roc_auc?: number } | null;
}
export interface BenchRow {
  applicant_id: string; expected_decision: string; actual_decision: string; anomaly_codes: string[]; fields_checked: number;
  pass: boolean; elapsed_ms: number; planted_problem: string; field_mismatches: unknown[];
}
export interface Benchmark { total: number; passed: number; decision_accuracy: number; field_accuracy: number; avg_ms: number; rows: BenchRow[] }

// ---- advisor NLU benchmark (GET /advisor/benchmark?detail=summary; only the fields the console reads) ----
export interface AdvLatency { n?: number; p50?: number | null; p95?: number | null }
export interface AdvLangRow { cases?: number; slot_micro_f1?: number | null; bundle_parity?: number | null }
export interface AdvHallRow { rate?: number | null; model_added?: number | null }
export interface AdvProvider {
  /** 'ok' when evaluated; 'skipped' (with skip_reason) when the provider was unavailable. */
  status: string; skip_reason?: string; model?: string | null;
  slot_micro_f1?: number | null; bundle_parity?: number | null;
  oov?: { slot_micro_f1?: number | null; bundle_parity?: number | null } | null;
  hallucination?: Partial<Record<'has_gstin' | 'has_udyam' | 'needs', AdvHallRow>> | null;
  chatter_rejection?: { n?: number; rate?: number | null } | null;
  latency_ms?: { turn?: AdvLatency; provider?: AdvLatency } | null;
  by_lang?: Record<string, AdvLangRow> | null;
}
export interface AdvGate { pass: boolean | null; detail?: string }
export interface AdvisorBenchmark {
  available: boolean; error?: string; generated_at?: string; source?: string;
  fixture?: { cases?: number; languages?: Record<string, number> };
  providers?: Record<string, AdvProvider>;
  gates?: Record<string, AdvGate>;
  active?: { provider?: string; available?: boolean; model?: string | null } | null;
}
export interface Specimen { applicant_id: string; business_name: string }
export const demoApi = {
  health: () => get<HealthInfo>('/health'),
  benchmark: () => get<Benchmark>('/kyc/benchmark', undefined, { timeoutMs: 120_000 }),
  advisorBenchmark: () => get<AdvisorBenchmark>('/advisor/benchmark', { detail: 'summary' }),
  specimens: () => get<{ specimens: Specimen[] }>('/kyc/specimens'),
};

/** Swagger UI URL: dev API origin, or same-origin '/api/docs' in prod. */
export const API_DOCS_URL = `${API_BASE}/api/docs`;
