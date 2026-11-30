import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { api, ApiError, casePath, type Dossier } from './api'

type Decision = 'approve' | 'override' | 'reject'

const actions: Record<string, string> = {
  refund: '原路退款', issue_compensation: '补偿券 / 抵扣额度', send_ruling: '发送裁定函',
}
const statuses: Record<string, string> = { queued: '已排队', retry: '等待重试', succeeded: '已完成', blocked: '已拦截' }

type Draft = { note: string; refund: string; coupon: string; expected?: string; remember: boolean }

function loadDraft(key: string): Draft | undefined {
  const raw = sessionStorage.getItem(key)
  try { return raw ? JSON.parse(raw) as Draft : undefined } catch { return undefined }
}

function parseCents(input: string) {
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(input.trim())
  return match ? Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0')) : NaN
}

export function ApprovalPanel({ dossier }: { dossier: Dossier }) {
  const cache = useQueryClient()
  const id = dossier.case.case_id
  const key = `claimledger-review-${id}`
  const [initial] = useState(() => loadDraft(key))
  const [note, setNote] = useState(initial?.note ?? '')
  const [refund, setRefund] = useState(initial?.refund ?? '')
  const [coupon, setCoupon] = useState(initial?.coupon ?? '')
  const [remember, setRemember] = useState(initial?.remember ?? false)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(Boolean(initial))
  const [expected, setExpected] = useState(initial?.expected)
  useEffect(() => {
    if (editing) sessionStorage.setItem(key, JSON.stringify({ note, refund, coupon, expected, remember }))
    else sessionStorage.removeItem(key)
  }, [key, note, refund, coupon, expected, editing, remember])
  const revision = dossier.revision
  const review = useMutation({
    mutationFn: ({ decision, cents, compensation }: { decision: Decision; cents?: number; compensation?: number }) => api<Dossier>(
      `${casePath(id)}/approval`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          expected_revision_id: expected ?? revision?.revision_id,
          decision,
          refund_cents: cents,
          compensation_cents: compensation,
          remember_precedent: decision === 'override' && remember,
          note,
        }),
      },
    ),
    onSuccess: (fresh) => {
      cache.setQueryData(['dossier', id], fresh)
      setEditing(false)
      setNote('')
      setRefund('')
      setCoupon('')
      setRemember(false)
      setExpected(undefined)
      setError('')
      void cache.invalidateQueries({ queryKey: ['cases'] })
    },
    onError: (failure) => {
      if (failure instanceof ApiError && failure.latest) {
        cache.setQueryData(['dossier', id], failure.latest)
        setError('409 冲突 · 案卷已刷新。请核对当前版本和案件状态。')
        void cache.invalidateQueries({ queryKey: ['cases'] })
      } else {
        setError(failure.message)
      }
    },
  })
  if (!revision) return null
  const pending = dossier.case.status === 'review'
  const changed = expected !== undefined && expected !== revision.revision_id
  const submitEdit = () => {
    const cents = parseCents(refund)
    const compensation = parseCents(coupon)
    if (!Number.isSafeInteger(cents) || !Number.isSafeInteger(compensation) || !note.trim()) {
      setError('请填写有效的退款、补偿金额和改判理由。')
      return
    }
    review.mutate({ decision: 'override', cents, compensation })
  }
  return <section className="approval" aria-label="人工审批">
    <h3>人工审批</h3>
    {revision.review_note && <p className="muted">{revision.review_note}</p>}
    {error && <p role="alert" className="error" data-testid="approval-error">{error}</p>}
    {dossier.external_freeze_flag && <p className="error">案件已冻结</p>}
    {pending && <div className="approval-controls">
      {changed && <Button variant="outline" onClick={() => setExpected(revision.revision_id)}>采用当前版本审阅</Button>}
      {editing ? <>
        <label>退款金额（元）<input value={refund} inputMode="decimal" onChange={(event) => setRefund(event.target.value)} /></label>
        <label>补偿金额（元）<input value={coupon} inputMode="decimal" onChange={(event) => setCoupon(event.target.value)} /></label>
        <label>改判理由<textarea value={note} onChange={(event) => setNote(event.target.value)} /></label>
        <label className="review-check"><input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} />沉淀判例并加入候选样本</label>
        <Button disabled={review.isPending || changed} onClick={submitEdit}>批准人工改判</Button>
      </> : <>
        <Button disabled={review.isPending} onClick={() => review.mutate({ decision: 'approve' })}>批准裁定</Button>
        <Button variant="outline" disabled={review.isPending} onClick={() => {
          setExpected(revision.revision_id)
          setRefund((revision.proposal.refund_cents / 100).toFixed(2))
          setCoupon((revision.proposal.compensation_cents / 100).toFixed(2))
          setEditing(true)
        }}>调整裁定</Button>
        <Button variant="outline" disabled={review.isPending} onClick={() => review.mutate({ decision: 'reject' })}>驳回升级</Button>
      </>}
    </div>}
    {!pending && editing && note && <details><summary>未提交草稿</summary><p>{note}</p></details>}
    {dossier.actions.length > 0 && <ul className="action-list" aria-label="履约回执">
      {dossier.actions.map((action) => <li key={action.action_key}>
        <span>{actions[action.tool_name] ?? action.tool_name}</span>
        <strong>{statuses[action.status] ?? action.status}</strong>
      </li>)}
    </ul>}
  </section>
}
