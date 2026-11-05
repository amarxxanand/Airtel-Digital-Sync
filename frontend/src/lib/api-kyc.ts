/**
 * Typed KYC calls (mirrors backend/app/schemas/kyc.py + kyc/router.py).
 * Uses the shared helpers from api.ts; upload uses XHR so we can show real progress.
 */
import { ApiError, apiUrl, get, post } from './api';
import type { OrderSummary } from './types';

export type KycDecision = 'PENDING' | 'APPROVED' | 'REJECTED' | 'NEEDS_REUPLOAD' | 'MANUAL_REVIEW';
export type DocType = 'gst_certificate' | 'udyam_certificate' | 'signatory_id' | 'address_proof';
export const DOC_ORDER: DocType[] = ['gst_certificate', 'udyam_certificate', 'signatory_id', 'address_proof'];
export type Severity = 'INFO' | 'CORRECTION' | 'MANUAL_REVIEW' | 'NEEDS_REUPLOAD' | 'REJECT';

export interface ConsentPurpose { id: string; required: boolean; label: string }
export interface ConsentNotice {
  version: string;
  language: string;
  title: string;
  intro: string;
  purpose: string;
  data_collected: string[];
  retention: string;
  retention_days: number;
  masking: string;
  rights: string[];
  grievance: string;
  accept_label: string;
  withdraw_label: string;
  purposes: ConsentPurpose[];
  marketing_use: boolean;
}

export interface KycDocument {
  doc_type: DocType;
  detected_type?: string | null;
  type_confidence?: number | null;
  readable: boolean;
  error?: string | null;
  quality: { is_blurry?: boolean; low_resolution?: boolean; deskewed?: boolean; flags?: string[]; [k: string]: unknown };
  fields: Record<string, string | null>;
  confidence: Record<string, number>;
  size_bytes?: number | null;
  mime?: string | null;
  retained_for_review?: boolean;
}

export interface GstinSuggestion {
  gstin_masked?: string;
  changes?: { position: number; from: string; to: string }[];
  legal_name?: string | null;
  status?: string | null;
  same_business?: boolean;
  // UDYAM_AUTOFILLED / UDYAM_DOC_MISSING
  udyam_masked?: string;
  enterprise_name?: string;
  city?: string;
  state?: string;
  match_score?: number;
  // ADDRESS_PROOF_EXPIRED
  min_bill_date?: string;
  detected_type?: string;
}

export interface KycAnomaly {
  code: string;
  severity: Severity;
  message: string;
  remediation: string;
  doc_type?: DocType | null;
  field?: string | null;
  suggestion?: GstinSuggestion | null;
}

export interface KycCheck { id: string; label: string; status: 'pass' | 'fail' | 'warn' | 'info' | 'skipped'; detail?: string }

export interface KycVerified {
  business_name?: string | null; legal_name?: string | null; constitution?: string | null;
  signatory_name?: string | null; signatory_designation?: string | null;
  gstin_masked?: string | null; udyam_masked?: string | null;
  installation_address?: string | null; pin_code?: string | null; city?: string | null; state?: string | null;
}

export interface KycReport {
  decision: KycDecision;
  decision_text: string;
  reasons: string[];
  anomalies: KycAnomaly[];
  checks: KycCheck[];
  verified?: KycVerified;
  registry?: { gst?: { status?: string | null; legal_name?: string | null } | null } & Record<string, unknown>;
  timings?: { ocr_total_ms?: number; verify_ms?: number };
}

export interface KycApplication {
  application_id: string;
  journey_id?: string | null;
  quote_id?: string | null;
  language: string;
  status: string;
  decision: KycDecision;
  decision_text: string;
  decision_reasons: string[];
  consent?: { notice_version: string; accepted_at: string; withdrawn_at?: string | null; active: boolean; purposes: string[] } | null;
  documents: KycDocument[];
  missing_documents: DocType[];
  report?: KycReport | null;
  verified_at?: string | null;
}

export interface Specimen {
  applicant_id: string;
  business_name: string;
  documents: DocType[];
  missing_documents: DocType[];
  expected_decision: KycDecision;
  planted_problem: string;
}

const enc = encodeURIComponent;

export const kycApi = {
  notice: (lang: string) => get<ConsentNotice>('/kyc/consent/notice', { lang }),
  create: (b: { journey_id?: string | null; quote_id?: string | null; language: string; consent: { accepted: true; notice_version: string; purposes: string[] } }) =>
    post<KycApplication>('/kyc/applications', b),
  get: (id: string) => get<KycApplication>(`/kyc/applications/${enc(id)}`),
  verify: (id: string) => post<KycApplication>(`/kyc/applications/${enc(id)}/verify`, undefined, { timeoutMs: 90_000 }),
  withdraw: (id: string) => post<KycApplication>(`/kyc/applications/${enc(id)}/withdraw-consent`),
  specimens: () => get<{ specimens: Specimen[] }>('/kyc/specimens'),
  runSpecimen: (id: string, b: { journey_id?: string | null; quote_id?: string | null; language: string }) =>
    post<KycApplication>(`/kyc/specimens/${enc(id)}/run`, b, { timeoutMs: 90_000 }),
  createOrder: (b: { quote_id: string; kyc_application_id: string; contact_phone?: string }) => post<OrderSummary>('/orders', b),
  acceptQuote: (id: string) => post(`/quotes/${enc(id)}/accept`),
};

/** multipart upload with progress (fetch has no upload progress events). */
export function uploadDocument(appId: string, docType: DocType, file: File, onProgress: (pct: number) => void): Promise<KycDocument> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', apiUrl(`/kyc/applications/${enc(appId)}/documents`));
    xhr.timeout = 60_000;
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(Math.min(99, Math.round((e.loaded / e.total) * 100))); };
    xhr.onload = () => {
      let body: unknown;
      try { body = JSON.parse(xhr.responseText); } catch { /* not json */ }
      if (xhr.status >= 200 && xhr.status < 300) { onProgress(100); resolve(body as KycDocument); return; }
      const d = body && typeof body === 'object' && 'detail' in body ? (body as { detail: unknown }).detail : null;
      reject(new ApiError(xhr.status, typeof d === 'string' ? d : xhr.statusText || `HTTP ${xhr.status}`, body));
    };
    xhr.onerror = () => reject(new ApiError(0, 'Network error: cannot reach the server'));
    xhr.ontimeout = () => reject(new ApiError(-1, 'Request timed out'));
    const fd = new FormData();
    fd.append('doc_type', docType);
    fd.append('file', file);
    xhr.send(fd);
  });
}

/** Server timestamps are naive UTC. */
export function parseServerDate(s: string | null | undefined): Date | null {
  if (!s) return null;
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : `${s}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
export const ACCEPTED_MIME = ['image/png', 'image/jpeg', 'image/webp', 'application/pdf'];
