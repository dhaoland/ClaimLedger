import { Package, Receipt } from 'lucide-react'
import type { CaseSummary } from './api'
import { domainLabel, statusLabel, statusTone, type Tone } from './lib/format'

export function Badge({ tone = 'neutral', children }: { tone?: Tone; children: React.ReactNode }) {
  return <span className="badge" data-tone={tone}>{children}</span>
}

export function StatusBadge({ status }: { status: CaseSummary['status'] }) {
  return <span className="badge case-status" data-status={status} data-tone={statusTone[status]}>{statusLabel[status]}</span>
}

export function DomainIcon({ domain, size = 13 }: { domain: CaseSummary['domain_type']; size?: number }) {
  return domain === 'goods' ? <Package size={size} aria-hidden="true" /> : <Receipt size={size} aria-hidden="true" />
}

export function Domain({ domain }: { domain: CaseSummary['domain_type'] }) {
  return <span className="domain"><DomainIcon domain={domain} />{domainLabel[domain]}</span>
}

export function LogoMark() {
  return <svg className="brand-mark" viewBox="0 0 28 28" aria-hidden="true">
    <rect width="28" height="28" rx="7" fill="currentColor" />
    <path d="M8 9h12M8 14h7M8 19h12" stroke="var(--accent-fg)" strokeWidth="2.2" strokeLinecap="round" />
    <circle cx="20" cy="14" r="2.2" fill="var(--accent-fg)" />
  </svg>
}
