import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Button } from '@/components/ui/button'
import { api, casePath, type CaseSummary, type Dossier, type Evidence, type Revision, type Span } from './api'
import { ApprovalPanel } from './approval-panel'
import { useTrace } from './use-trace'
import { RevisionDiff, WorkbenchTools } from './workbench-tools'
import './index.css'

const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 15_000 } } })
const statusLabel: Record<CaseSummary['status'], string> = {
  open: '待研判', investigating: '取证中', held: '待人工调查', review: '待审批',
  stale: '待重新研判', approved: '已批准', rejected: '已驳回', executing: '履约中', executed: '已履约',
}
const domainLabel = { goods: '实物售后', billing: '订阅账单' }
const connectionLabel = { connecting: '连接中', connected: '已连接', retrying: '正在重连', paused: '已暂停' }
const eventLabel: Record<string, string> = {
  'run.started': '开始研判',
  'case.loaded': '已读取案卷',
  'provider.completed': '模型已返回',
  'guard.accepted': '两项金额校验通过',
  'revision.saved': '案卷版本已保存',
  'run.rejected': '校验拦截',
  'run.failed': '研判失败',
  'tool.completed': '取证工具完成',
  'context.prepared': '已编排上下文',
  'search.completed': '条款检索完成',
  'guard.repair': '触发护栏自修',
  'run.held': '已挂起待人工调查',
  'review.approved': '审批通过',
  'review.rejected': '审批驳回',
  'case.frozen': '收到外部冻结事件',
  'fulfillment.completed': '履约动作已入账',
  'fulfillment.retry': '履约动作等待重试',
  'fulfillment.blocked': '履约动作已拦截',
  'policy.affected': '新规影响当前案卷',
  'precedent.saved': '人工判例已入库',
}

const errorLabel: Record<string, string> = {
  ledger_balance: '建议金额超过账本剩余余额',
  policy_cap: '建议金额超过现行条款上限',
  wrong_clause: '引用了其他条款',
  invalid_evidence_quote: '引用无法在原文唯一定位',
  invalid_proposal: '模型建议不符合结构约定',
  policy_inactive: '条款当前未生效',
  policy_evidence_mismatch: '条款与证据原文不一致',
  inputs_changed: '研判期间条款或金额发生变化',
  provider_error: '模型服务或回放请求失败',
  internal_error: '研判遇到内部错误',
  identity_mismatch: '凭证标识与台账错配',
  unreadable_evidence: '凭证不可读，证据不足',
  step_budget_exhausted: '调查步数预算已用尽',
  review_limit: '超过自动研判额度',
  case_not_available: '案件当前无法运行研判',
  chargeback: '收到拒付事件，案件已冻结',
  withdrawal: '申请已撤回',
  order_balance_exhausted: '订单剩余额度不足',
  policy_change: '新规已生效，正在重新研判',
}

const errorText = (code: string) => code.split(',').map((part) => errorLabel[part] ?? part).join('、')
const exclusion: Record<string, string> = {
  superseded: '已废止', expired: '已过有效期', not_yet_effective: '尚未生效',
  lower_priority: '优先级较低', outside_scope: '适用条件不符',
}

function money(cents: number) {
  const value = BigInt(cents)
  return `¥${(value / 100n).toLocaleString('zh-CN')}.${(value % 100n).toString().padStart(2, '0')}`
}

function EvidenceCard({ item, citation }: { item: Evidence; citation?: Span }) {
  const points = Array.from(item.norm_text_utf8_lf)
  const matching = citation?.evidence_id === item.evidence_id ? citation : undefined
  return <details className="evidence" open={matching !== undefined}>
    <summary>{item.source_type === 'POLICY' ? '条款原文' : '取证记录'} <code>{item.evidence_id}</code></summary>
    <pre>{matching ? <>{points.slice(0, matching.start).join('')}<mark>{points.slice(matching.start, matching.end).join('')}</mark>{points.slice(matching.end).join('')}</> : item.norm_text_utf8_lf}</pre>
    {matching && <p className="evidence-offset">原文区间 <code>[{matching.start}, {matching.end})</code> · Unicode 码点</p>}
  </details>
}

function ActiveCase({ id }: { id: string }) {
  const cache = useQueryClient()
  const dossier = useQuery({ queryKey: ['dossier', id], queryFn: () => api<Dossier>(casePath(id)) })
  const trace = useTrace(id)
  const run = useMutation({
    mutationFn: (resume: string | null) => api<Revision>(
      `${casePath(id)}/runs${resume ? `?resume=${encodeURIComponent(resume)}` : ''}`, { method: 'POST' },
    ),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: ['dossier', id] }),
        cache.invalidateQueries({ queryKey: ['cases'] }),
      ])
    },
  })
  const data = dossier.data
  const proposal = data?.revision?.proposal

  return <>
    <main className="panel dossier" aria-busy={dossier.isPending}>
      {dossier.isPending && <p>正在加载案卷</p>}
      {dossier.isError && <p role="alert" className="error">案卷加载失败 · {dossier.error.message}</p>}
      {data && <>
        <div className="heading-row">
          <div><p className="case-reference"><code>{data.case.case_id}</code> <span>{domainLabel[data.case.domain_type]}</span></p>
            <h2>{data.case.title}</h2></div>
          {!data.external_freeze_flag && !['approved', 'rejected', 'executing', 'executed'].includes(data.case.status) &&
            <Button onClick={() => run.mutate(data.case.status === 'held' ? data.active_run_id : null)} disabled={run.isPending || data.case.status === 'investigating' || (data.case.status === 'held' && !data.active_run_id)}>
              {run.isPending ? '研判中…' : data.case.status === 'held' ? '重新检查证据' : '运行研判'}
            </Button>}
        </div>
        <p className="claim">{data.case.customer_claim}</p>
        {run.isError && <p role="alert" className="error">{errorText(run.error.message)}</p>}
        {data.case.hold_reason && <p role="alert" className="error" data-testid="hold-reason">{errorText(data.case.hold_reason)}</p>}
        <dl className="money-grid">
          <div><dt>客户申请</dt><dd>{money(data.case.requested_cents)}</dd></div>
          <div><dt>账本剩余</dt><dd>{money(data.limits.paid_cents - data.limits.refunded_cents)}</dd></div>
          <div><dt>条款上限</dt><dd>{proposal ? money(data.limits.policy_cap_cents) : '待研判'}</dd></div>
        </dl>
        {proposal && <p className="ledger-stamp">
          拆账校验 · 裁定时实付 {money(proposal.limits.paid_cents)} · 已退 {money(proposal.limits.refunded_cents)}
        </p>}
        <section className="proposal">
          <div className="heading-row"><h3>退款建议</h3>{data.revision && <code>Revision {data.revision.rev_number}</code>}</div>
          {proposal ? <>
            <p className="refund" data-testid="proposed-refund">{money(proposal.refund_cents)}</p>
            {proposal.compensation_cents > 0 && <p className="coupon-amount" data-testid="compensation">补偿券 {money(proposal.compensation_cents)}</p>}
            <p>{proposal.rationale}</p>
            <p className="evidence-offset">引用条款 <code>{proposal.clause_id}</code> · 规则版本 {data.revision?.policy_epoch}</p>
          </> : <p className="muted">运行研判后查看金额、依据与案卷版本。</p>}
        </section>
        {data.revision && <section className="decision-chain" aria-label="裁定依据">
          <h3>裁定依据</h3>
          <ul>
            {data.revision.applied_clauses.map((clause) => <li key={clause}><span className="decision-tag">采纳</span><code>{clause}</code></li>)}
            {data.revision.rejected_clauses.map(({ clause_id, reason }) => <li key={clause_id}><span className="decision-tag secondary">排除</span><code>{clause_id}</code><span className="muted">{exclusion[reason] ?? reason}</span></li>)}
          </ul>
          {data.revision.used_precedents.map((card) => <article key={card.precedent_id} className="precedent-reference" data-testid="recalled-precedent">
            <small>参考判例 · <code>{card.source_case_id}</code></small>
            <p>{card.scenario_summary}</p>
          </article>)}
        </section>}
        {data.media_ids.length > 0 && <section className="media-grid" aria-label="视觉证据">
          {data.media_ids.map((mediaId) => {
            const result = data.visual_checks.find((item) => item.media_id === mediaId)
            return <figure className="visual-card" key={mediaId}>
              <img src={`/api${casePath(id)}/media/${encodeURIComponent(mediaId)}`} alt="随案凭证" />
              <figcaption>
                <strong>{result ? { matched: '凭证与台账吻合', mismatch: '凭证与台账错配', unreadable: '凭证不可读' }[result.status] : '待核验'}</strong>
                {result && Object.entries(result.extracted).map(([field, value]) => <div key={field}>
                  <code>{field}</code> · {value}{result.compared[field] && result.compared[field] !== value ? `（台账 ${result.compared[field]}）` : ''}
                </div>)}
              </figcaption>
            </figure>
          })}
        </section>}
        <section className="evidence-list" aria-label="原始证据">
          <h3>原始证据</h3>
          {data.evidence.map((item) => <EvidenceCard key={`${item.evidence_id}/${data.revision?.revision_id ?? ''}`} item={item} citation={proposal?.citation} />)}
        </section>
      </>}
    </main>
    <aside className="panel timeline" aria-label="运行时间线">
      {data?.revision && <RevisionDiff revision={data.revision} />}
      {data && <ApprovalPanel dossier={data} />}
      <div className="heading-row"><h2>运行时间线</h2>
        <Button variant="outline" onClick={trace.toggle}>{trace.paused ? '恢复接收' : '暂停接收'}</Button>
      </div>
      <p className="connection" role="status"><span data-connected={trace.connection === 'connected'} />{connectionLabel[trace.connection]}</p>
      {trace.events.length === 0 && <p className="muted">等待运行事件。</p>}
      <ol className="trace-list">
        {trace.events.map((event) => <li key={event.seq} data-seq={event.seq} data-event={event.node_name}>
          <div><code>#{event.seq}</code><span>{eventLabel[event.node_name] ?? event.node_name}</span></div>
          <small>{new Date(event.created_at).toLocaleTimeString('zh-CN')} · {event.run_id.slice(0, 8)}
            {event.detail.mode && ` · ${event.detail.mode === 'replay' ? 'Replay' : 'Live'}`}
            {event.detail.usage && ` · ${event.detail.usage.total_tokens} tokens`}
            {event.detail.thinking_mode && ` · ${event.detail.thinking_mode}`}
            {event.detail.tool_name && ` · ${event.detail.tool_name}`}
            {event.detail.latency_ms !== undefined && event.detail.latency_ms !== null && ` · ${event.detail.latency_ms} ms`}
            {event.detail.raw_tokens && ` · ${event.detail.raw_tokens} → ${event.detail.compacted_tokens} tokens`}
            {event.detail.code && ` · ${errorText(event.detail.code)}`}</small>
          {event.detail.raw_tokens && typeof event.detail.compacted_tokens === 'number' && <progress
            aria-label="保留上下文比例" value={event.detail.compacted_tokens} max={event.detail.raw_tokens} />}
        </li>)}
      </ol>
    </aside>
  </>
}

function App() {
  const cases = useQuery({ queryKey: ['cases'], queryFn: () => api<CaseSummary[]>('/cases') })
  const health = useQuery({ queryKey: ['health'], queryFn: () => api<{ provider: 'replay' | 'live' }>('/health') })
  const [selection, setSelection] = useState<string>()
  const active = selection ?? cases.data?.[0]?.case_id

  return <>
    <header className="masthead">
      <div className="wordmark"><span aria-hidden="true">CL</span><h1>ClaimLedger</h1></div>
      {health.data && <span className="mode">{health.data.provider === 'replay' ? 'Replay · 离线回放' : 'Live · 在线推理'}</span>}
    </header>
    <div className="workbench">
      <nav className="panel queue" aria-label="争议队列">
        <h2>争议队列</h2>
        <WorkbenchTools active={active} />
        {cases.isPending && <p className="muted">正在加载案件</p>}
        {cases.isError && <p role="alert" className="error">案件加载失败 · {cases.error.message}</p>}
        {cases.data?.length === 0 && <p className="muted">暂无案件</p>}
        {cases.data?.map((item) => <button type="button" key={item.case_id} className="case-card"
          aria-pressed={item.case_id === active} onClick={() => setSelection(item.case_id)}>
          <span className="card-meta"><code>{item.case_id}</code><span className="case-status" data-status={item.status}>{statusLabel[item.status]}</span></span>
          <strong>{item.title}</strong>
          <span className="card-meta">{domainLabel[item.domain_type]}<span>{money(item.requested_cents)}</span></span>
        </button>)}
      </nav>
      {active && <ActiveCase key={active} id={active} />}
    </div>
  </>
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={client}><App /></QueryClientProvider>)
