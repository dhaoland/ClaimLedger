export interface CaseSummary {
  case_id: string
  order_id: string
  domain_type: 'goods' | 'billing'
  title: string
  customer_claim: string
  requested_cents: number
  status: 'open' | 'review'
}

export interface Limits {
  paid_cents: number
  refunded_cents: number
  policy_cap_cents: number
}

export interface Evidence {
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
  proposal: { refund_cents: number; rationale: string; clause_id: string; citation: Span; limits: Limits }
}

export interface Dossier {
  case: CaseSummary
  limits: Limits
  evidence: Evidence[]
  revision: Revision | null
}

export interface TraceEvent {
  run_id: string
  seq: number
  node_name: string
  detail: { mode?: string; code?: string; usage?: { total_tokens: number } }
  created_at: string
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init)
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null
    throw new Error(typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`)
  }
  return response.json() as Promise<T>
}

export const casePath = (id: string) => `/cases/${encodeURIComponent(id)}`
