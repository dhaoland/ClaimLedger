import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BookMarked, Check, ChevronRight, CircleAlert, FileSearch, FileText, Gavel, Hash, Image as ImageIcon,
  Landmark, LoaderCircle, Minus, Play, Quote, RotateCw, Scale, ScanSearch, ShieldCheck, ShieldX, Snowflake, Wallet, Wrench, X,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { api, disputeAxis, casePath, type Currency, type Dossier, type Evidence, type Limits, type Revision, type Span, type VisualCheck } from './api'
import { ApprovalPanel } from './approval-panel'
import { domainLabel, errorText, exclusion, money } from './lib/format'
import { TracePanel } from './trace-panel'
import { Badge, DomainIcon, StatusBadge } from './ui'
import { useTrace } from './use-trace'
import { Supplement } from './intake'
import { RevisionDiff } from './workbench-tools'

const evidenceType = {
  POLICY: { label: '条款原文', icon: FileText },
  TOOL: { label: 'ERP / 物流台账', icon: Wrench },
  MEDIA: { label: 'VLM 视觉提取', icon: ImageIcon },
} as const

const visualStatus: Record<VisualCheck['status'], { label: string; tone: 'accent' | 'danger' | 'warn' }> = {
  matched: { label: '凭证与台账吻合', tone: 'accent' },
  mismatch: { label: '凭证与台账错配', tone: 'danger' },
  unreadable: { label: '凭证不可读', tone: 'warn' },
}

const fieldLabel: Record<string, string> = {
  visual_form: '商品外观', batch_code: '批次', serial: '序列号', serial_number: '序列号', sn: '序列号', model: '型号',
  invoice_id: '账单号', invoice: '账单号', bill_number: '账单号', order_id: '订单号', amount: '金额', sku: 'SKU',
}

function EvidenceCard({ item, citation }: { item: Evidence; citation?: Span }) {
  const points = Array.from(item.norm_text_utf8_lf)
  const matching = citation?.evidence_id === item.evidence_id ? citation : undefined
  const type = evidenceType[item.source_type]
  const Icon = type.icon
  return <details className="evidence" open={matching !== undefined}>
    <summary>
      <ChevronRight size={14} className="chev" aria-hidden="true" />
      <span className="ev-type"><Icon size={14} aria-hidden="true" />{item.origin === "human_verified" ? "人工 / 仓库核验" : item.origin === "attachment" ? "上传原图" : type.label} <code>{item.evidence_id}</code></span>
      {matching ? <span className="cited"><Quote size={11} aria-hidden="true" />已引用</span> : <span />}
      <code title={item.content_hash}>{item.content_hash.replace(/^sha256:/, '').slice(0, 8)}</code>
    </summary>
    <pre>{matching ? <>{points.slice(0, matching.start).join('')}<mark>{points.slice(matching.start, matching.end).join('')}</mark>{points.slice(matching.end).join('')}</> : item.norm_text_utf8_lf}</pre>
    {matching && <p className="evidence-offset">原文区间 <code>[{matching.start}, {matching.end})</code> · Unicode 码点</p>}
  </details>
}

function GuardMeter({ requested, refund, limits, currency }: { currency: Currency; requested: number; refund: number; limits: Limits }) {
  const ledger = limits.paid_cents - limits.refunded_cents
  const cap = limits.policy_cap_cents === Number.MAX_SAFE_INTEGER ? ledger : limits.policy_cap_cents
  const scale = Math.max(requested, ledger, cap, refund, 1)
  const pct = (value: number) => `${Math.min(100, (value / scale) * 100)}%`
  const withinLedger = refund <= ledger
  const withinCap = refund <= cap
  const ok = withinLedger && withinCap
  return <div className="guard" aria-label="双层金额护栏">
    <div className="guard-title">
      <span>双层金额护栏</span>
      <strong data-ok={ok}>{ok ? <ShieldCheck size={13} aria-hidden="true" /> : <ShieldX size={13} aria-hidden="true" />}{ok ? '两项校验通过' : '超出护栏'}</strong>
    </div>
    <div className="guard-track" aria-hidden="true">
      <div className="guard-fill" style={{ width: pct(refund) }} />
      <span className="guard-tick" data-kind="ledger" style={{ left: pct(ledger) }} title={`账本剩余 ${money(ledger, currency)}`} />
      <span className="guard-tick" data-kind="cap" style={{ left: pct(cap) }} title={`条款上限 ${money(cap, currency)}`} />
      <span className="guard-tick" data-kind="claim" style={{ left: pct(requested) }} title={`客户申请 ${money(requested, currency)}`} />
    </div>
    <div className="guard-legend">
      <div><span><i data-kind="refund" />建议退款</span><b>{money(refund, currency)}</b></div>
      <div><span><i data-kind="ledger" />账本剩余余额{withinLedger && <em className="check"><Check size={11} aria-hidden="true" />未超出</em>}</span><b>{money(ledger, currency)}</b></div>
      <div><span><i data-kind="cap" />现行条款上限{withinCap && <em className="check"><Check size={11} aria-hidden="true" />未超出</em>}</span><b>{money(cap, currency)}</b></div>
      <div><span><i data-kind="claim" />客户申请</span><b>{money(requested, currency)}</b></div>
    </div>
    <p className="ledger-stamp">拆账校验 · 裁定时实付 {money(limits.paid_cents, currency)} · 已退 {money(limits.refunded_cents, currency)}</p>
  </div>
}

function Verdict({ data }: { data: Dossier }) {
  const revision = data.revision as Revision
  const proposal = revision.proposal
  return <section className="card verdict" aria-label="退款建议">
    <div className="verdict-grid">
      <div>
        <div className="eyebrow">退款建议 <code className="rev-tag">Revision {revision.rev_number}</code></div>
        <p className="refund" data-testid="proposed-refund">{money(proposal.refund_cents, data.case.currency)}</p>
        {proposal.compensation_cents > 0 && <p className="coupon-amount" data-testid="compensation">补偿券 {money(proposal.compensation_cents, data.case.currency)}</p>}
        <div className="verdict-chips">
          <span className="chip"><Gavel size={12} aria-hidden="true" />引用条款 <code>{proposal.clause_id}</code></span>
          <span className="chip"><Hash size={12} aria-hidden="true" />规则版本 {revision.policy_epoch}</span>
          {revision.used_precedents.length > 0 && <span className="chip"><BookMarked size={12} aria-hidden="true" />参考判例 {revision.used_precedents.length}</span>}
        </div>
      </div>
      <GuardMeter currency={data.case.currency} requested={data.case.requested_cents} refund={proposal.refund_cents} limits={proposal.limits} />
    </div>
    <p className="rationale"><span className="rationale-label">裁定理由</span>{proposal.rationale}</p>
  </section>
}

function DecisionChain({ revision }: { revision: Revision }) {
  return <section className="card decision-chain" aria-label="裁定依据">
    <div className="card-head"><h3><Scale size={14} aria-hidden="true" />裁定依据</h3>
      <span className="muted">采纳 {revision.applied_clauses.length} · 排除 {revision.rejected_clauses.length}</span></div>
    <div className="card-body">
      <ul className="clause-list">
        {revision.applied_clauses.map((clause) => <li key={clause} data-kind="applied">
          <span className="decision-tag" title="采纳"><Check size={12} aria-label="采纳" /></span><code>{clause}</code><span className="clause-reason">现行优先</span>
        </li>)}
        {revision.rejected_clauses.map(({ clause_id, reason }) => <li key={clause_id} data-kind="rejected">
          <span className="decision-tag secondary" title="排除"><Minus size={12} aria-label="排除" /></span><code>{clause_id}</code><span className="clause-reason">{exclusion[reason] ?? reason}</span>
        </li>)}
      </ul>
      {revision.used_precedents.map((card) => <article key={card.precedent_id} className="precedent-reference" data-testid="recalled-precedent">
        <small><BookMarked size={12} aria-hidden="true" />参考判例 · <code>{card.source_case_id}</code></small>
        <p>{card.scenario_summary}</p>
      </article>)}
    </div>
  </section>
}

function VisualEvidence({ data, id }: { data: Dossier; id: string }) {
  return <section className="card" aria-label="视觉证据">
    <div className="card-head"><h3><ScanSearch size={14} aria-hidden="true" />视觉证据</h3><span className="muted">{data.media_ids.length} 张</span></div>
    {data.media_ids.map((mediaId) => {
      const result = data.visual_checks.find((item) => item.media_id === mediaId)
      const status = result ? visualStatus[result.status] : undefined
      return <figure className="visual-card" key={mediaId}>
        <div className="visual-frame">
          <img src={`/api${casePath(id)}/media/${encodeURIComponent(mediaId)}`} alt="随案凭证" />
          {status ? <Badge tone={status.tone}><strong>{status.label}</strong></Badge> : <Badge>待核验</Badge>}
        </div>
        {result && Object.keys(result.extracted).length > 0 && <figcaption>
          <table className="visual-table">
            <thead><tr><th>字段</th><th>图像提取</th><th>出库台账</th><th className="verdict-cell"><span className="sr-only">核验</span></th></tr></thead>
            <tbody>
              {Object.entries(result.extracted).map(([field, value]) => {
                const ledger = result.compared[field]
                const match = ledger === undefined || ledger === null ? undefined : ledger === value
                return <tr key={field} data-match={match}>
                  <td>{fieldLabel[field] ?? field}</td>
                  <td><code>{value}</code></td>
                  <td>{ledger ? <code>{ledger}</code> : <span className="muted">—</span>}</td>
                  <td className="verdict-cell">{match === true && <Check size={14} className="match-ok" aria-label="一致" />}{match === false && <X size={14} className="match-bad" aria-label="不一致" />}</td>
                </tr>
              })}
            </tbody>
          </table>
        </figcaption>}
      </figure>
    })}
  </section>
}

function DossierSkeleton() {
  return <div className="dossier-inner" aria-hidden="true">
    <div className="skeleton" style={{ height: 14, width: 180 }} />
    <div className="skeleton" style={{ height: 30, width: '55%' }} />
    <div className="skeleton" style={{ height: 52 }} />
    <div className="skeleton" style={{ height: 210 }} />
    <div className="skeleton" style={{ height: 160 }} />
  </div>
}

export function ActiveCase({ id }: { id: string }) {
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
  const runnable = data && !data.external_freeze_flag && !['approved', 'rejected', 'executing', 'executed'].includes(data.case.status)
  const held = data?.case.status === 'held'

  return <>
    <main className="dossier" aria-busy={dossier.isPending}>
      {dossier.isPending && <><p className="sr-only">正在加载案卷</p><DossierSkeleton /></>}
      {dossier.isError && <p role="alert" className="callout"><CircleAlert size={15} aria-hidden="true" />案卷加载失败 · {dossier.error.message}</p>}
      {data && <div className="dossier-inner">
        <header>
          <div className="dossier-meta">
            <code>{data.case.case_id}</code>
            <span className="meta-sep" />
            <span className="meta-item"><DomainIcon domain={data.case.domain_type} />{domainLabel[data.case.domain_type]}</span>
            <span className="meta-sep" />
            <span className="meta-item">订单 <code>{data.case.order_id}</code></span>
            <StatusBadge status={data.case.status} /><Badge>履约 · {{unexecuted:"未执行",in_progress:"执行中",fulfilled:"已退款/发券"}[data.case.fulfillment_state]}</Badge><Badge>争议 · {disputeAxis(data.case)}</Badge>
            {data.external_freeze_flag && <Badge tone="danger"><Snowflake size={11} aria-hidden="true" />外部冻结</Badge>}
          </div>
          <div className="dossier-title-row">
            <h2>{data.case.title}</h2>
            {runnable && <Button onClick={() => run.mutate(held ? data.active_run_id : null)}
              disabled={run.isPending || data.case.status === 'investigating' || (held && !data.active_run_id)}>
              {run.isPending ? <LoaderCircle size={15} className="spin" aria-hidden="true" /> : held ? <RotateCw size={15} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}
              {run.isPending ? '研判中…' : held ? '重新检查证据' : data.case.hold_reason === 'evidence_added' ? '同案重算' : '运行研判'}
            </Button>}
          </div>
          {!!data.case.sources.length && <details><summary>原型出处与照片归属</summary>
            <p>交易订单台账为基于公开事件脱敏构建的演练账本，商品实物图与规则出处取自公开官方资料。</p>
            {data.case.sources.filter(s => s.url.startsWith('https://')).map(s => <p key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.label}</a></p>)}
            {data.media_ids.length > 0 && <p>公告商品照 © Crown copyright · UK OPSS · <a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/">OGL v3.0</a></p>}
          </details>}
          <p className="claim"><Quote size={14} aria-hidden="true" /><span>客户陈述 · {data.case.customer_claim}</span></p>
        </header>

        {runnable && (held || data.case.status === 'review') && <Supplement id={id} refresh={async () => {await Promise.all([cache.invalidateQueries({queryKey:['dossier',id]}),cache.invalidateQueries({queryKey:['cases']})])}} />}
        {run.isError && <p role="alert" className="callout"><CircleAlert size={15} aria-hidden="true" /><span>{errorText(run.error.message)}</span></p>}
        {data.case.hold_reason && <div className="callout" data-tone="warn"><CircleAlert size={15} aria-hidden="true" />
          <p>{data.case.hold_reason === "chargeback" ? "拒付冻结 · Shopify Payments 美国站费用 $15，举证期限以银行通知为准（通常 7–21 天）" : data.case.hold_reason === "evidence_added" ? "已归档补件，可同案重算" : "已挂起待人工调查"} · <strong role="alert" data-testid="hold-reason">{errorText(data.case.hold_reason)}</strong></p></div>}

        <dl className="kpis">
          <div><dt><Wallet size={12} aria-hidden="true" />客户申请</dt><dd>{money(data.case.requested_cents, data.case.currency)}</dd></div>
          <div><dt><Landmark size={12} aria-hidden="true" />账本剩余</dt><dd>{money(data.limits.paid_cents - data.limits.refunded_cents, data.case.currency)}</dd></div>
          <div><dt><Gavel size={12} aria-hidden="true" />条款上限</dt>{proposal ? <dd>{data.limits.policy_cap_cents === Number.MAX_SAFE_INTEGER ? "按实付可退余额" : money(data.limits.policy_cap_cents, data.case.currency)}</dd> : <dd className="pending">待研判</dd>}</div>
        </dl>

        {data.revision ? <Verdict data={data} /> : <div className="empty-verdict">
          <FileSearch size={26} aria-hidden="true" />
          <strong>{held ? '已挂起等待人工核查' : '尚无裁定建议'}</strong>
          <span className="muted">{held ? '取证阶段发现异常，未生成自动退款建议；核验下方凭证后可重新检查证据。' : '运行研判后查看金额、依据与案卷版本。'}</span>
        </div>}

        {(data.revision || data.media_ids.length > 0) && <div className="split">
          {data.revision && <DecisionChain revision={data.revision} />}
          {data.media_ids.length > 0 && <VisualEvidence data={data} id={id} />}
        </div>}

        <section className="card" aria-label="原始证据">
          <div className="card-head"><h3><FileText size={14} aria-hidden="true" />原始证据</h3><span className="muted">{data.evidence.length} 条 · 不可变</span></div>
          <div className="evidence-list"><details className="evidence"><summary>客户陈述 · customer_statement</summary><p>{data.case.customer_claim}</p></details>
            {data.evidence.map((item) => <EvidenceCard key={`${item.evidence_id}/${data.revision?.revision_id ?? ''}`} item={item} citation={proposal?.citation} />)}
            {data.evidence.length === 0 && <p className="muted" style={{ padding: '0.8rem 1rem' }}>运行研判后在此归档取证原文。</p>}
          </div>
        </section>
      </div>}
    </main>
    <aside className="rail" aria-label="审阅与运行链路">
      {data && <ApprovalPanel dossier={data} />}
      {data?.revision && <RevisionDiff currency={data.case.currency} revision={data.revision} />}
      <TracePanel trace={trace} />
    </aside>
  </>
}
