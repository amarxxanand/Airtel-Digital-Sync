/**
 * Types mirroring backend/app/schemas/*.py (field names copied exactly).
 * Fields the backend has not frozen yet are optional. Treat unknown shapes as `Loose`.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Loose = Record<string, any>;

export type LanguageCode = 'en' | 'hi' | 'mr' | 'gu' | 'ta' | 'te' | 'kn' | 'bn' | 'pa' | 'ml';
export type SegmentCode = 'micro' | 'prof' | 'multi' | 'mfg';

// ---- schemas/common.py ----
export interface Product {
  product_id: string;
  category: string;
  product_name: string;
  description: string;
  unit: string;
  price_min_inr: number;
  price_max_inr: number;
  setup_fee_inr: number;
  min_contract_months: number;
  city_tiers: number[];
  min_employees: number;
  min_sites: number;
  requires_gstin: boolean;
  requires_one_of: string[];
  install_days: number;
  target_segments: string[];
}

export interface BusinessProfile {
  business_name?: string | null;
  business_type?: string | null;
  segment?: SegmentCode | null;
  city?: string | null;
  state?: string | null;
  city_tier?: 1 | 2 | null;
  employee_count?: number | null;
  num_sites?: number | null;
  has_gstin?: boolean | null;
  has_udyam?: boolean | null;
  monthly_budget_inr?: number | null;
  current_internet?: string | null;
  current_monthly_spend_inr?: number | null;
  pincode?: string | null; // site pincode, for the fibre feasibility check
  needs?: string[];
  pain_points?: string[];
  quantities?: Record<string, number>;
  preferred_language?: LanguageCode;
}

export interface CartLine {
  product_id: string;
  quantity: number;
}

export interface EligibilityIssue {
  product_id: string;
  /** CITY_TIER | MIN_EMPLOYEES | MIN_SITES | REQUIRES_GSTIN | REQUIRES_BASE | UNKNOWN_PRODUCT | CONTRACT_TOO_SHORT | QUANTITY */
  code: string;
  message: string;
  severity?: 'error' | 'warning';
}

// ---- schemas/commerce.py ----
export interface RecommendedLine {
  product_id: string;
  product_name: string;
  category: string;
  unit: string;
  quantity: number;
  unit_price_inr: number;
  monthly_inr: number;
  one_time_inr: number;
  min_contract_months: number;
  install_days: number;
  reason: string;
  reason_key?: string | null;
  optional?: boolean;
  locked_reason?: string | null;
}

export interface Recommendation {
  segment: SegmentCode;
  segment_label: string;
  lines: RecommendedLine[];
  addons?: RecommendedLine[];
  blocked?: EligibilityIssue[];
  monthly_total_inr: number; // core lines at list price, before contract discount/GST
  one_time_total_inr: number;
  contract_months: number;
  monthly_contract_inr?: number | null; // core lines on the recommended plan, before GST
  feasibility?: Feasibility | null; // fibre coverage at the owner's pincode
  spend?: SpendComparison | null; // owner's current monthly spend vs this bundle
  within_budget?: boolean | null;
  budget_note?: string | null;
  peer_insight?: string | null;
  summary: string;
  assumptions?: string[];
  business_type_canonical?: string | null;
  nudges?: string[];
}

export interface Feasibility {
  pincode: string;
  fibre_available: boolean;
  fibre_install_days?: number | null;
  airfiber_install_days: number;
  source: 'mock_coverage_map';
}

export interface SpendComparison {
  current_monthly_inr: number;
  bundle_monthly_inr: number; // recommended plan, with GST
  delta_inr: number; // bundle - current; negative = the owner saves
  per_day_inr: number;
  yearly_inr: number;
  services: number;
}

export interface QuoteLineOut {
  product_id: string;
  product_name: string;
  category: string;
  unit: string;
  quantity: number;
  unit_price_inr: number;
  monthly_inr: number;
  one_time_inr: number;
  min_contract_months: number;
  install_days: number;
  optional?: boolean;
  reason?: string | null;
  reason_key?: string | null;
}

export type QuoteStatus = 'draft' | 'accepted' | 'ordered' | 'expired';

export interface QuoteOut {
  quote_id: string;
  journey_id?: string | null;
  share_token: string;
  status: QuoteStatus;
  profile: BusinessProfile;
  lines: QuoteLineOut[];
  contract_months: number;
  min_contract_months_required: number;
  monthly_subtotal_inr: number; // list prices (middle of each catalogue band) x qty
  discount_pct: number; // contract saving vs list price, 0.05 = 5%; depends on the cart
  discount_inr: number;
  monthly_after_discount_inr: number;
  gst_rate: number;
  monthly_gst_inr: number;
  monthly_total_inr: number;
  one_time_subtotal_inr: number;
  one_time_gst_inr: number;
  one_time_total_inr: number;
  first_bill_inr: number;
  total_contract_value_inr: number;
  install_eta_days: number;
  issues?: EligibilityIssue[];
  valid: boolean;
  partner_code?: string | null;
  created_at: string;
  valid_until: string;
  quote_date?: string | null; // business date the quote was issued
  share_url?: string | null; // {public_base_url}/q/?t=<share_token>
  discount_note?: string | null;
  term_options?: TermOption[]; // allowed contract lengths for this cart
}

export interface TermOption {
  months: number;
  monthly_after_discount_inr: number; // before GST
  discount_pct: number; // saving vs list price, 0.08 = 8%
}

// ---- advisor (ARCHITECTURE.md section 5) ----
export interface AdvisorMessage {
  role: 'assistant' | 'user' | 'system';
  text: string;
  kind?: string;
}
export interface QuickReply {
  id: string;
  label: string;
}
export interface AdvisorTurn {
  session_id: string;
  journey_id: string | null;
  language: LanguageCode;
  state: string;
  messages: AdvisorMessage[];
  quick_replies: QuickReply[];
  profile: BusinessProfile;
  missing_slots: string[];
  recommendation?: Recommendation | null;
  reasons_localized?: Record<string, string>;
  quote_preview?: QuoteOut | null;
  done: boolean;
  llm_used?: boolean;
}

// ---- schemas/kyc.py ----
export type KycDecision = 'PENDING' | 'APPROVED' | 'REJECTED' | 'NEEDS_REUPLOAD' | 'MANUAL_REVIEW';
export type DocType = 'gst_certificate' | 'udyam_certificate' | 'signatory_id' | 'address_proof';
export const DOC_TYPES: DocType[] = ['gst_certificate', 'udyam_certificate', 'signatory_id', 'address_proof'];

export interface KycSummary {
  application_id: string;
  journey_id?: string | null;
  quote_id?: string | null;
  decision: KycDecision;
  decision_reasons?: string[];
  business_name?: string | null;
  legal_name?: string | null;
  constitution?: string | null;
  signatory_name?: string | null;
  gstin_masked?: string | null;
  udyam_masked?: string | null;
  installation_address?: string | null;
  pin_code?: string | null;
  city?: string | null;
  state?: string | null;
  verified_at?: string | null;
}

export interface KycConsent {
  accepted: true;
  notice_version: string;
  purposes: string[];
}

// ---- schemas/leads.py ----
export type RiskTier = 'High Propensity' | 'Medium Risk' | 'High Risk';
export interface LeadFeatures {
  lead_source?: string | null;
  city_tier?: number | null;
  segment?: string | null;
  business_type?: string | null;
  employee_count?: number | null;
  num_sites?: number | null;
  annual_turnover_band?: string | null;
  has_gstin?: boolean | null;
  has_udyam?: boolean | null;
  current_internet?: string | null;
  current_provider?: string | null;
  monthly_telecom_spend_inr?: number | null;
  preferred_language?: string | null;
  contact_role?: string | null;
  state?: string | null;
  city?: string | null;
  products_of_interest?: string[];
  stage_reached?: string | null;
}
export interface Factor {
  feature: string;
  label: string;
  impact: number;
}
export interface LeadScore {
  propensity_score: number; // 0..1
  risk_tier: RiskTier;
  top_risk_factors?: Factor[];
  top_positive_factors?: Factor[];
  recommended_action: string;
  model_version: string;
}

// ---- schemas/orders.py ----
export type OrderStatus = 'placed' | 'kyc_verified' | 'feasibility' | 'dispatch' | 'installation' | 'activated' | 'cancelled';
export interface OrderSummary {
  order_id: string;
  journey_id?: string | null;
  quote_id: string;
  kyc_application_id: string;
  status: OrderStatus;
  tracking_token: string;
  tracking_url: string;
  eta_date: string;
  created_at: string;
}

// ---- tracker / partner: canonical shapes live next to their API clients ----
export type { Tracker as TrackedOrder } from './api-track';
export type Milestone = import('./api-track').Tracker['milestones'][number];
export type { PartnerDashboardData as PartnerDashboard, QueueItem as TriageItem, QueueResponse as TriageResponse, PartnerInfo, Commissions, ReferralLink } from './api-partner';
export interface WhatsAppMessage extends Loose {}
export interface HealthStatus extends Loose { status?: string }
