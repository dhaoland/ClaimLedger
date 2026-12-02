import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight, BookMarked, CheckCircle2, CircleAlert, Download, FilePlus2, GitCompareArrows, LoaderCircle, Snowflake, Undo2, X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { api, casePath, post, type Currency, type Dossier, type Precedent, type Publication, type Revision } from './api'
import { IntakeEditor } from './intake'
import { money } from './lib/format'
import { Badge } from './ui'

const fieldNames: Record<string, string> = {
  refund_cents: '现金退款', compensation_cents: '补偿券', clause_id: '采纳条款',
  policy_cap_cents: '条款上限', rationale: '裁定理由',
}

export function RevisionDiff({ revision, currency }: { revision: Revision; currency: Currency }) {
  if (!revision.diff_from_prev.length) return null
  const value = (field: string, item: number | string) =>
    field === 'policy_cap_cents' && item === Number.MAX_SAFE_INTEGER ? '按实付可退余额' : typeof item === 'number' && field.endsWith('_cents') ? money(item, currency) : item
  return <section className="card revision-diff" aria-label="版本差异">
    <div className="card-head">
      <h3><GitCompareArrows size={14} aria-hidden="true" />版本差异</h3>
      <span className="diff-versions"><code>R{revision.rev_number - 1}</code><ArrowRight size={11} aria-hidden="true" /><code>R{revision.rev_number}</code></span>
    </div>
    <div className="diff-grid" data-testid="revision-diff">
      {revision.diff_from_prev.map((change) => {
        const before = value(change.field, change.before)
        const after = value(change.field, change.after)
        const long = String(before).length > 24 || String(after).length > 24
        return <div className="diff-row" key={change.field} data-long={long || undefined}>
          <span className="diff-field">{fieldNames[change.field] ?? change.field}</span>
          <div data-side="before"><s>{before}</s></div>
          <div data-side="after"><b>{after}</b></div>
        </div>
      })}
    </div>
  </section>
}

export function WorkbenchTools({ active, select }: { active: string | undefined; select: (id: string) => void }) {
  const cache = useQueryClient()
  const [show, setShow] = useState(false)
  const [notice, setNotice] = useState<{ tone: 'accent' | 'danger'; content: React.ReactNode; testId?: string } | null>(null)
  const [editor, setEditor] = useState<"policy" | "order" | null>(null)
  const publish = useMutation({
    mutationFn: (data: object) => post<Publication>('/policies/publish', data),
    onSuccess: (data) => {
      setEditor(null)
      void cache.invalidateQueries({ queryKey: ['cases'] })
      void cache.invalidateQueries({ queryKey: ['dossier'] })
      setNotice({
        tone: 'accent',
        testId: 'publication-summary',
        content: <>政策版本 <b>{data.policy_epoch}</b> · 重算 <b>{data.affected_case_ids.length}</b> · 跳过 <b>{data.skipped_cases}</b></>,
      })
    },
    onError: (err) => setNotice({ tone: 'danger', content: err.message }),
  })
  const freeze = useMutation({
    mutationFn: (id: string) => post<Dossier>(`${casePath(id)}/external-events`, { kind: 'chargeback' }),
    onSuccess: (fresh) => {
      cache.setQueryData(['dossier', fresh.case.case_id], fresh)
      void cache.invalidateQueries({ queryKey: ['cases'] })
    },
    onError: (err) => setNotice({ tone: 'danger', content: err.message }),
  })
  return <>
    <section className="workbench-tools" aria-label="演练操作">
      <Button variant="ghost" size="sm" onClick={() => setEditor("order")}>导入/新建工单</Button>
      <Button variant="ghost" size="sm" disabled={publish.isPending} onClick={() => setEditor("policy")}>
        {publish.isPending ? <LoaderCircle size={14} className="spin" aria-hidden="true" /> : <FilePlus2 size={14} aria-hidden="true" />}
        <span className="tool-text">发布新规</span>
      </Button>
      <Button variant="ghost" size="sm" disabled={!active || freeze.isPending} onClick={() => { if (active) freeze.mutate(active) }}>
        {freeze.isPending ? <LoaderCircle size={14} className="spin" aria-hidden="true" /> : <Snowflake size={14} aria-hidden="true" />}
        <span className="tool-text">注入拒付冻结</span>
      </Button>
      <Button variant="ghost" size="sm" onClick={() => setShow(true)}>
        <BookMarked size={14} aria-hidden="true" />
        <span className="tool-text">查看判例库</span>
      </Button>
    </section>
    {notice && <div className="toast" data-tone={notice.tone} role={notice.tone === 'danger' ? 'alert' : undefined}>
      {notice.tone === 'danger' ? <CircleAlert size={15} aria-hidden="true" /> : <CheckCircle2 size={15} aria-hidden="true" />}
      <p data-testid={notice.testId}>{notice.content}</p>
      <button type="button" className="icon-button" aria-label="收起提示" onClick={() => setNotice(null)}><X size={14} aria-hidden="true" /></button>
    </div>}
    {editor && <IntakeEditor mode={editor} close={() => setEditor(null)} select={select} publish={async data => { await publish.mutateAsync(data) }} />}
    {show && <PrecedentDialog close={() => setShow(false)} />}
  </>
}

function PrecedentDialog({ close }: { close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cache = useQueryClient()
  const list = useQuery({
    queryKey: ['precedents'], queryFn: () => api<Precedent[]>('/precedents'), refetchInterval: 1500,
  })
  const revoke = useMutation({
    mutationFn: (id: string) => post(`/precedents/${encodeURIComponent(id)}/revoke`, {}),
    onSuccess: () => cache.invalidateQueries({ queryKey: ['precedents'] }),
  })
  useEffect(() => { dialog.current?.showModal() }, [])
  const records = list.data ?? []
  const activeCount = records.filter((card) => !card.revoked).length
  return <dialog ref={dialog} className="precedent-dialog" aria-labelledby="precedent-title" onClose={close}>
    <header className="dialog-head">
      <div>
        <h2 id="precedent-title">判例库</h2>
        <p>由人工改判蒸馏沉淀的边缘争议判例与回归样本</p>
      </div>
      <button type="button" className="icon-button" aria-label="关闭" onClick={() => dialog.current?.close()}>
        <X size={16} aria-hidden="true" />
      </button>
    </header>
    <div className="dialog-body">
      {list.isPending && <p className="muted">正在查询判例…</p>}
      {list.error && <p role="alert" className="callout"><CircleAlert size={15} aria-hidden="true" />{list.error.message}</p>}
      {revoke.error && <p role="alert" className="callout"><CircleAlert size={15} aria-hidden="true" />{revoke.error.message}</p>}
      {list.data?.length === 0 && <p className="muted">尚无已审定判例。人工调整裁定并勾选沉淀后将自动入库。</p>}
      {records.map((card) => <article key={card.precedent_id} className="precedent-record" data-revoked={card.revoked || undefined}>
        <div className="precedent-record-head">
          <code>{card.source_case_id}</code>
          {card.revoked ? <Badge>已撤销</Badge> : <span className="amount">{money(card.refund_cents, card.currency)}</span>}
        </div>
        <p>{card.scenario_summary}</p>
        <p className="principle">{card.ruling_principle}</p>
        {!card.revoked && <div className="precedent-record-foot">
          <Button variant="outline" size="sm" disabled={revoke.isPending} onClick={() => revoke.mutate(card.precedent_id)}>
            <Undo2 size={13} aria-hidden="true" />撤销判例
          </Button>
        </div>}
      </article>)}
    </div>
    <footer className="dialog-foot">
      <span className="tabular">有效判例 {activeCount} / {records.length}</span>
      {activeCount > 0 && <a className="export-link" href="/api/precedents/export"><Download size={14} aria-hidden="true" />导出候选回归样本</a>}
    </footer>
  </dialog>
}
