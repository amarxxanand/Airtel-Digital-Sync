import type { DocType, KycDocument } from '@/lib/api-kyc';

export const REQUIRED_DOCS: DocType[] = ['gst_certificate', 'signatory_id', 'address_proof'];

/** Fields shown per document (keys of KycDocument.fields) -> label key suffix. */
export const DOC_FIELDS: Record<DocType, { key: string; label: string; also?: string }[]> = {
  gst_certificate: [
    { key: 'gstin', label: 'gstin' }, { key: 'legal_name', label: 'legal_name' }, { key: 'trade_name', label: 'business' },
    { key: 'constitution', label: 'constitution' }, { key: 'address', label: 'address' },
  ],
  udyam_certificate: [
    { key: 'udyam_number', label: 'udyam_number' }, { key: 'enterprise_name', label: 'business' },
    { key: 'major_activity', label: 'major_activity' }, { key: 'city', label: 'location', also: 'state' },
  ],
  signatory_id: [
    { key: 'name', label: 'name' }, { key: 'designation', label: 'designation' }, { key: 'for_business', label: 'business' },
    { key: 'id_number', label: 'id_number' }, { key: 'valid_till', label: 'valid_till' },
  ],
  address_proof: [
    { key: 'consumer_number', label: 'consumer_number' }, { key: 'billed_to', label: 'billed_to' },
    { key: 'supply_address', label: 'address' }, { key: 'bill_date', label: 'bill_date' },
  ],
};

export function fieldValue(doc: KycDocument, f: { key: string; also?: string }): string | null {
  const a = doc.fields[f.key];
  const b = f.also ? doc.fields[f.also] : null;
  const s = [a, b].filter(Boolean).join(', ');
  return s || null;
}

/** Identifiers in planted-problem text are shown masked (GSTIN 15 chars, first 5 + last 4). */
export function maskIds(text: string): string {
  return text.replace(/\b(\d{2}[A-Z]{3})[A-Z0-9]{6}([A-Z0-9]{4})\b/g, '$1******$2');
}

export function firstSentence(text: string, max = 150): string {
  const s = maskIds(text).split(/(?<=[.;])\s/)[0] ?? text;
  return s.length > max ? `${s.slice(0, max - 1).trimEnd()}…` : s;
}

export const SEVERITY_RANK: Record<string, number> = { REJECT: 0, NEEDS_REUPLOAD: 1, MANUAL_REVIEW: 2, CORRECTION: 3, INFO: 4 };

/** anomaly code -> localized title key suffix (kyc.a.<suffix>). */
export const ANOMALY_KEY: Record<string, string> = {
  GSTIN_CANCELLED: 'cancelled', GSTIN_SUSPENDED: 'suspended', GSTIN_TYPO_SUSPECTED: 'typo', GSTIN_CHECKSUM_FAIL: 'checksum',
  GSTIN_NOT_FOUND: 'notFound', GSTIN_OCR_CORRECTED: 'ocrFixed', GSTIN_INVALID_FORMAT: 'gstinBad', GSTIN_MISSING: 'gstinBad',
  GSTIN_STATE_MISMATCH: 'addr',
  UDYAM_NUMBER_MISSING: 'udyamMissing', UDYAM_DOC_MISSING: 'udyamDoc', UDYAM_AUTOFILLED: 'udyamFilled',
  UDYAM_DATE_DIFFERS: 'minor', UDYAM_ACTIVITY_DIFFERS: 'minor', UDYAM_INVALID_FORMAT: 'udyamBad', UDYAM_NOT_FOUND: 'udyamNotFound',
  UDYAM_REGISTRY_MISMATCH: 'registry', UDYAM_STATE_MISMATCH: 'addr',
  SIGNATORY_NOT_AUTHORISED: 'notAuth', SIGNATORY_ROLE_MISMATCH: 'roleMismatch', SIGNATORY_ID_EXPIRED: 'idExpired',
  SIGNATORY_ID_INVALID: 'unreadable', SIGNATORY_NAME_MISMATCH: 'nameDiff',
  ADDRESS_PROOF_EXPIRED: 'billOld', ADDRESS_PROOF_DATE_INVALID: 'billOld', ADDRESS_MISMATCH: 'addr', PIN_MISMATCH: 'addr', LOCATION_MISMATCH: 'addr',
  DOC_UNREADABLE_BLUR: 'blur', DOC_UNREADABLE: 'unreadable', FIELD_UNREADABLE: 'unreadable', DOC_LOW_RESOLUTION: 'lowres',
  DOC_ROTATED: 'rotated', WRONG_DOC_TYPE: 'wrongDoc', DOC_TYPE_UNRECOGNISED: 'wrongDoc',
  LEGAL_NAME_MISMATCH: 'legalName', BUSINESS_NAME_MISMATCH: 'nameDiff', REGISTRY_MISMATCH: 'registry',
  GST_DOC_MISSING: 'docMissing', SIGNATORY_DOC_MISSING: 'docMissing', ADDRESS_PROOF_MISSING: 'docMissing',
};
