import '@fontsource-variable/inter'
import '@fontsource-variable/jetbrains-mono'
import { QueryClient, QueryClientProvider, useQuery, type UseQueryResult } from '@tanstack/react-query'
import { Inbox } from 'lucide-react'
import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { api, type CaseSummary } from './api'
import { ActiveCase } from './dossier'
import { money } from './lib/format'
import { ThemeToggle } from './theme'
import { Domain, LogoMark, StatusBadge } from './ui'
import { WorkbenchTools } from './workbench-tools'
import './index.css'

const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 15_000 } } })

function Queue({ cases, active, select }: {
  cases: UseQueryResult<CaseSummary[]>; active: string | undefined; select: (id: string) => void
}) {
  const data = cases.data ?? []
  const count = (statuses: CaseSummary['status'][]) => data.filter((item) => statuses.includes(item.status)).length
  return <nav className="queue" aria-label="争议队列">
    <div className="queue-head">
      <h2>争议队列</h2>
      {cases.data && <span className="queue-count">{data.length} 件</span>}
    </div>
    {cases.data && data.length > 0 && <dl className="queue-summary">
      <div><dt>待研判</dt><dd>{count(['open', 'stale'])}</dd></div>
      <div><dt>待人工</dt><dd>{count(['review', 'held'])}</dd></div>
      <div><dt>已结案</dt><dd>{data.filter(item => item.dispute_state === 'closed').length}</dd></div>
    </dl>}
    {cases.isPending && <div className="queue-list">{[0, 1, 2, 3].map((index) => <div key={index} className="skeleton" style={{ height: 76 }} />)}</div>}
    {cases.isError && <p role="alert" className="callout">案件加载失败 · {cases.error.message}</p>}
    {cases.data?.length === 0 && <p className="muted"><Inbox size={14} aria-hidden="true" /> 暂无案件</p>}
    <div className="queue-list">
      {data.map((item) => <button type="button" key={item.case_id} className="case-card"
        aria-pressed={item.case_id === active} onClick={() => select(item.case_id)}>
        <span className="case-card-top"><code>{item.case_id}</code>{item.hold_reason === 'chargeback' ? <span className="badge">拒付跟进</span> : <StatusBadge status={item.status} />}</span>
        <strong>{item.title}</strong>
        <span className="case-card-bottom"><Domain domain={item.domain_type} /><span className="amount">{money(item.requested_cents, item.currency)}</span></span>
      </button>)}
    </div>
  </nav>
}

function App() {
  const cases = useQuery({ queryKey: ['cases'], queryFn: () => api<CaseSummary[]>('/cases') })
  const health = useQuery({ queryKey: ['health'], queryFn: () => api<{ provider: 'replay' | 'live' }>('/health') })
  const [selection, setSelection] = useState<string>()
  const active = selection ?? cases.data?.[0]?.case_id
  const provider = health.data?.provider

  return <div className="app">
    <header className="masthead">
      <div className="brand">
        <LogoMark />
        <h1>ClaimLedger</h1>
        <span className="brand-sep" aria-hidden="true">/</span>
        <span className="brand-sub">争议研判工作台</span>
      </div>
      <div className="masthead-actions">
        <WorkbenchTools active={active} select={setSelection} />
        <span className="masthead-divider" aria-hidden="true" />
        {provider && <span className="mode-pill" data-mode={provider}>
          <span className="dot" aria-hidden="true" />
          {provider === 'replay' ? <><b>Replay</b>离线回放</> : <><b>Live</b>在线推理</>}
        </span>}
        <ThemeToggle />
      </div>
    </header>
    <div className="workbench">
      <Queue cases={cases} active={active} select={setSelection} />
      {active && <ActiveCase key={active} id={active} />}
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={client}><App /></QueryClientProvider>)
