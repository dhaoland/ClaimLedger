import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { api, casePath, post, type Dossier, type Precedent, type Publication, type Revision } from './api'

const money = (cents: number) => `¥${(cents / 100).toFixed(2)}`
const fieldNames: Record<string, string> = {
  refund_cents: '现金退款', compensation_cents: '补偿券', clause_id: '采纳条款',
  policy_cap_cents: '条款上限', rationale: '裁定理由',
}

export function RevisionDiff({ revision }: { revision: Revision }) {
  if (!revision.diff_from_prev.length) return null
  const value = (field: string, item: number | string) =>
    typeof item === 'number' && field.endsWith('_cents') ? money(item) : item
  return <section className="revision-diff" aria-label="版本差异">
    <h3>版本差异</h3>
    <div className="diff-grid" data-testid="revision-diff">
      <strong>原版本 · R{revision.rev_number - 1}</strong><strong>当前 · R{revision.rev_number}</strong>
      {revision.diff_from_prev.map((change) => <div className="diff-row" key={change.field}>
        <div data-side="before"><small>{fieldNames[change.field] ?? change.field}</small><s>{value(change.field, change.before)}</s></div>
        <div data-side="after"><small>{fieldNames[change.field] ?? change.field}</small><b>{value(change.field, change.after)}</b></div>
      </div>)}
    </div>
  </section>
}

export function WorkbenchTools({ active }: { active: string | undefined }) {
  const cache = useQueryClient()
  const [show, setShow] = useState(false)
  const publish = useMutation({
    mutationFn: () => post<Publication>('/policies/publish', {}),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: ['cases'] })
      void cache.invalidateQueries({ queryKey: ['dossier'] })
    },
  })
  const freeze = useMutation({
    mutationFn: (id: string) => post<Dossier>(`${casePath(id)}/external-events`, { kind: 'chargeback' }),
    onSuccess: (fresh) => {
      cache.setQueryData(['dossier', fresh.case.case_id], fresh)
      void cache.invalidateQueries({ queryKey: ['cases'] })
    },
  })
  return <section className="workbench-tools" aria-label="演练操作">
    <Button variant="outline" disabled={publish.isPending} onClick={() => publish.mutate()}>发布新规</Button>
    <Button variant="outline" disabled={!active || freeze.isPending} onClick={() => { if (active) freeze.mutate(active) }}>注入拒付冻结</Button>
    <Button variant="outline" onClick={() => setShow(true)}>查看判例库</Button>
    {publish.data && <p className="muted" data-testid="publication-summary">
      政策版本 {publish.data.policy_epoch} · 重算 {publish.data.affected_case_ids.length} · 跳过 {publish.data.skipped_cases}
    </p>}
    {publish.error && <p role="alert" className="error">{publish.error.message}</p>}
    {freeze.error && <p role="alert" className="error">{freeze.error.message}</p>}
    {show && <PrecedentDialog close={() => setShow(false)} />}
  </section>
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
  return <dialog ref={dialog} className="precedent-dialog" aria-labelledby="precedent-title" onClose={close}>
    <header className="heading-row">
      <h2 id="precedent-title">判例库</h2>
      <Button variant="outline" onClick={() => dialog.current?.close()}>关闭</Button>
    </header>
    {list.isPending && <p className="muted">正在查询判例</p>}
    {list.error && <p role="alert" className="error">{list.error.message}</p>}
    {revoke.error && <p role="alert" className="error">{revoke.error.message}</p>}
    {list.data?.length === 0 && <p className="muted">尚无已审定判例。</p>}
    {list.data?.map((card) => <article key={card.precedent_id} className="precedent-record">
      <div className="heading-row"><code>{card.source_case_id}</code><span>{card.revoked ? '已撤销' : money(card.refund_cents)}</span></div>
      <p>{card.scenario_summary}</p><p className="muted">{card.ruling_principle}</p>
      {!card.revoked && <Button variant="outline" disabled={revoke.isPending} onClick={() => revoke.mutate(card.precedent_id)}>撤销判例</Button>}
    </article>)}
    {list.data?.some((card) => !card.revoked) && <a className="export-link" href="/api/precedents/export">导出候选回归样本</a>}
  </dialog>
}
