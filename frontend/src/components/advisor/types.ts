import type { AdvisorTurn, EligibilityIssue, QuoteOut, Recommendation } from '@/lib/types';

/** Backend AdvisorTurn also carries these (types.ts mirror is slightly behind). */
export interface RecX extends Recommendation {
  nudges?: string[];
}
export interface TurnX extends Omit<AdvisorTurn, 'recommendation'> {
  recommendation?: RecX | null;
  reasons_localized?: Record<string, string>;
  quote_preview?: QuoteOut | null;
}

export interface ChatItem {
  id: string;
  role: 'assistant' | 'user';
  text: string;
  kind: string;
  /** Snapshot attached to a recommendation message so the rich card can render. */
  rec?: { recommendation: RecX; reasons: Record<string, string> };
}

export type Blocked = EligibilityIssue;
