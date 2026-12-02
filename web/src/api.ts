export type Currency = 'CNY' | 'USD' | 'GBP'

export interface CaseSummary {
  currency: Currency
  sources: {label: string; url: string}[]
  case_id: string
  order_id: string
  domain_type: 'goods' | 'billing'
  title: string
  customer_claim: string
  requested_cents: number
  status: 'open' | 'investigating' | 'held' | 'review' | 'stale' | 'approved' | 'rejected' | 'executing' | 'executed'
  fulfillment_state: "unexecuted" | "in_progress" | "fulfilled"
  dispute_state: "investigation" | "needs_evidence" | "review" | "fulfillment" | "chargeback" | "closed"
  hold_reason: string | null
}

export interface Limits {
  paid_cents: number
  refunded_cents: number
  policy_cap_cents: number
}

export interface Evidence {
  origin?: string
  evidence_id: string
  source_type: 'POLICY' | 'TOOL' | 'MEDIA'
  norm_text_utf8_lf: string
  content_hash: string
}

export interface Span {
  evidence_id: string
  start: number
  end: number
  quote: string
}

export interface Revision {
  revision_id: string
  rev_number: number
  run_id: string
  policy_epoch: number
  applied_clauses: string[]
  rejected_clauses: { clause_id: string; reason: string }[]
  review_note: string
  remember_precedent: boolean
  diff_from_prev: { field: string; before: number | string; after: number | string }[]
  used_precedents: PrecedentCard[]
  proposal: { refund_cents: number; compensation_cents: number; rationale: string; clause_id: string; citation: Span; limits: Limits }
}

export interface PrecedentCard {
  precedent_id: string
  source_case_id: string
  scenario_summary: string
  ruling_principle: string
  refund_cents: number
}

export interface Precedent extends PrecedentCard {
  currency: Currency
  source_revision_id: string
  revoked: boolean
  created_at: string
}

export interface Publication {
  policy_epoch: number
  clause_id: string
  impact: { overrides: string[]; rationale: string }
  affected_case_ids: string[]
  cases: {case_id: string; affected: boolean; reason: string}[]
  skipped_cases: number
}

export interface VisualCheck {
  media_id: string
  status: 'matched' | 'mismatch' | 'unreadable'
  extracted: Record<string, string>
  compared: Record<string, string | null>
}

export interface Dossier {
  case: CaseSummary
  limits: Limits
  evidence: Evidence[]
  revision: Revision | null
  media_ids: string[]
  visual_checks: VisualCheck[]
  active_run_id: string | null
  external_freeze_flag: boolean
  actions: { action_key: string; tool_name: string; status: string; attempts: number; receipt_json?: {receipt_id?: string; amount_cents?: number} | null }[]
}

export interface TraceEvent {
  run_id: string
  seq: number
  node_name: string
  detail: {
    mode?: string
    code?: string
    usage?: { total_tokens: number }
    thinking_mode?: string
    tool_name?: string
    raw_context_bytes?: number
    compacted_context_bytes?: number
    raw_tokens?: number
    compacted_tokens?: number
    latency_ms?: number
  }
  created_at: string
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string, readonly latest?: Dossier) {
    super(message)
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init)
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string | { code?: string; latest?: Dossier } } | null
    const detail = body?.detail
    if (typeof detail === 'string') throw new ApiError(response.status, detail)
    throw new ApiError(response.status, detail?.code ?? `HTTP ${response.status}`, detail?.latest)
  }
  return response.json() as Promise<T>
}

export const casePath = (id: string) => `/cases/${encodeURIComponent(id)}`

export const post = <T>(path: string, body: object) => api<T>(path, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})

export function disputeAxis(item: CaseSummary) {
  return {investigation:'待研判',needs_evidence:'待人工补件',review:'待审批',fulfillment:'待履约完成',chargeback:'事后拒付跟进',closed:'已结案'}[item.dispute_state]
}
