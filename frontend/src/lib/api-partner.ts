/** Partner portal API (backend/app/partner + ml). Shapes verified against the live backend. */
import { get, post } from './api';
import type { LanguageCode } from './types';

export interface PartnerInfo {
  code: string;
  name: string;
  type: 'channel_partner' | 'field_rep' | string;
  city: string | null;
  state?: string | null;
  languages?: string[];
  commission_rate_pct?: number;
}

export interface FunnelStage {
  stage: string;
  count: number;
  pct_of_previous: number | null;
  cumulative_pct: number;
  historical_cumulative_pct?: number;
}

export interface PartnerKpis {
  digital_journeys: number;
  quotes: number;
  orders: number;
  activations: number;
  conversion_pct: number;
  historical_conversion_pct: number;
  avg_hours_to_activation: number | null;
  historical_avg_days_to_activation: number | null;
  commission_earned_inr: number;
  commission_retention_held_inr?: number; // retention half, paid once the customer stays 6 months
  commission_pending_inr: number;
}

export interface PartnerDashboardData {
  partner: PartnerInfo;
  kpis: PartnerKpis;
  digital_funnel: FunnelStage[];
  historical_funnel: FunnelStage[];
  territory_funnel: FunnelStage[] | null;
  territory?: string | null;
}

export interface CommissionEvent {
  event: 'lead' | 'quote' | 'order' | 'activation' | string;
  journey_id: string;
  value_inr: number;
  commission_inr: number;
  pending_inr: number;
  status: string | null;
  ts: string;
  partner_code?: string | null;
}
export interface Commissions { earned_inr: number; pending_inr: number; activations: number; rule: string; events: CommissionEvent[] }

export interface ReferralLink { url: string; qr_svg: string; partner_code: string; partner_name: string }

export interface Factor { feature: string; label: string; impact: number }

export type RiskTier = 'High Propensity' | 'Medium Risk' | 'High Risk';

export interface QueueItem {
  id: string;
  source: 'historical' | 'live';
  lead_id: string | null;
  journey_id: string | null;
  business_name: string;
  segment: string | null;
  segment_code: string | null;
  city: string | null;
  city_tier: number | null;
  language: string | null;
  language_code: string | null;
  lead_source: string | null;
  stage: string;
  drop_reason: string | null;
  drop_point: string;
  category: string | null;
  propensity: number;
  stage_adjusted_propensity: number;
  risk_tier: RiskTier;
  top_risk_factors: string[];
  top_positive_factors: string[];
  recommended_action: string;
  additional_actions: string[];
  recoverability: number;
  est_monthly_value_inr: number;
  expected_value_inr: number;
  idle_minutes: number | null;
  created_date: string | null;
  contact: { name: string | null; role: string | null; phone_masked: string | null };
  actions: {
    whatsapp?: { url: string | null; message?: string; resume_link?: string };
    call?: { href: string | null; note?: string };
    assist?: { url: string };
  };
  last_action: { action: string; recorded_at?: string } | string | null;
}

export interface QueueResponse {
  total: number;
  limit: number;
  offset: number;
  territory: string | null;
  summary: { total_expected_value_inr: number; live: number; historical: number; high_propensity: number };
  items: QueueItem[];
}

export interface QueueQuery {
  partner_code?: string;
  segment?: string;
  city?: string;
  tier?: number | string;
  source?: 'all' | 'live' | 'historical';
  risk_tier?: string;
  limit?: number;
  offset?: number;
}

export interface OddsModelCard {
  model_version: string;
  metrics: { roc_auc_mean: number; roc_auc_sd: number; lift_top10: number; capture_top10: number; base_rate: number; act_rate_top10: number };
  odds_ratios: Record<string, number>;
  tiers_oof: Record<string, { share: number; n: number; activation_rate: number }>;
}

export interface LeadScoreFull {
  propensity_score: number;
  risk_tier: RiskTier;
  top_risk_factors: Factor[];
  top_positive_factors: Factor[];
  recommended_action: string;
  model_version: string;
  base_rate: number;
  expected_vs_base: number | null;
}

export interface LeadDetailData {
  lead: Record<string, string | number | null>;
  score: LeadScoreFull;
  recovery: { category: string; recoverability: number; digitally_fixable: boolean; play: string };
}

export interface JourneyEvent { ts: string; stage: string; event: string; actor: string; detail: Record<string, unknown> }
export interface JourneyData {
  journey_id: string;
  language: string;
  partner_code: string | null;
  business_name: string | null;
  segment: string | null;
  city: string | null;
  current_stage: string;
  funnel_stage: string;
  stage_detail: string | null;
  status: string;
  quote_id: string | null;
  order_id: string | null;
  contact_phone_masked: string | null;
  last_event_at: string | null;
  events: JourneyEvent[];
}

export interface ScoreInput {
  lead_source?: string;
  segment?: string;
  has_gstin?: boolean;
  has_udyam?: boolean;
  city_tier?: number;
  preferred_language?: LanguageCode | string;
  current_provider?: string;
}

export const partnerApi = {
  list: async (): Promise<PartnerInfo[]> => (await get<{ partners: PartnerInfo[] }>('/partner/partners')).partners ?? [],
  dashboard: (partner_code: string) => get<PartnerDashboardData>('/partner/dashboard', { partner_code }),
  commissions: (partner_code: string) => get<Commissions>('/partner/commissions', { partner_code }),
  referral: (partner_code: string) => get<ReferralLink>('/partner/referral-link', { partner_code }),
  modelCard: () => get<OddsModelCard>('/leads/model-card'),
  queue: (q: QueueQuery, signal?: AbortSignal) => get<QueueResponse>('/partner/triage', { ...q } as Record<string, string | number>, { signal }),
  action: (itemId: string, body: { action: string; note?: string; partner_code?: string }) =>
    post<{ item_id: string; action: string; next?: unknown }>(`/partner/triage/${encodeURIComponent(itemId)}/action`, body),
  seed: (token: string) => post<{ created: number; journeys: string[] }>('/partner/demo/seed', {}, { headers: { 'X-Admin-Token': token } }),
  lead: (leadId: string) => get<LeadDetailData>(`/leads/${encodeURIComponent(leadId)}`),
  journey: (id: string) => get<JourneyData>(`/journeys/${encodeURIComponent(id)}`),
  score: (f: ScoreInput) => post<LeadScoreFull>('/leads/propensity-score', f),
};

/** Backend timestamps may lack a timezone; treat those as UTC. */
export function parseTs(ts: string | null | undefined): Date | null {
  if (!ts) return null;
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function timeAgo(ts: string | null | undefined, lang: string): string {
  const d = parseTs(ts);
  if (!d) return '';
  const mins = Math.round((d.getTime() - Date.now()) / 60000);
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: 'auto' });
  const abs = Math.abs(mins);
  if (abs < 60) return rtf.format(mins, 'minute');
  if (abs < 60 * 24) return rtf.format(Math.round(mins / 60), 'hour');
  return rtf.format(Math.round(mins / 1440), 'day');
}
