import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Ban, Check, CheckCircle2, CircleAlert, Clock, Pencil, RotateCw, ShieldCheck, Snowflake, Sparkles, X,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { api, ApiError, casePath, type Dossier } from './api'

import { currencySymbol, money } from './lib/format'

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

function ActionIcon({ status }: { status: string }) {
  if (status === 'succeeded') return <CheckCircle2 size={14} aria-hidden="true" />
  if (status === 'blocked') return <Ban size={14} aria-hidden="true" />
  if (status === 'retry') return <RotateCw size={14} aria-hidden="true" />
  return <Clock size={14} aria-hidden="true" />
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
  const cancelEdit = () => {
    setEditing(false)
    setExpected(undefined)
    setError('')
  }

  return <section className="card approval" aria-label="人工审批">
    <div className="card-head">
      <h3><ShieldCheck size={14} aria-hidden="true" />人工审批</h3>
      <code className="rev-tag">R{revision.rev_number}</code>
    </div>
    <div className="approval-body">
      {dossier.external_freeze_flag && <div className="callout"><Snowflake size={15} aria-hidden="true" /><p><strong>案件已冻结</strong></p></div>}
      {error && <div role="alert" className="callout" data-testid="approval-error"><CircleAlert size={15} aria-hidden="true" /><p>{error}</p></div>}
      {revision.review_note && <p className="review-note">{revision.review_note}</p>}
      {pending && <>
        {changed && <div className="callout" data-tone="warn">
          <CircleAlert size={15} aria-hidden="true" />
          <p>案卷已更新至 R{revision.rev_number}，需同步后再提交。</p>
        </div>}
        {changed && <Button variant="outline" size="sm" onClick={() => setExpected(revision.revision_id)}>采用当前版本审阅</Button>}
        {editing ? <div className="approval-form">
          <div className="field">
            <label htmlFor={`refund-${id}`}>退款金额（{dossier.case.currency === 'CNY' ? '元' : dossier.case.currency}）</label>
            <div className="input-wrap"><span aria-hidden="true">{currencySymbol[dossier.case.currency]}</span><input id={`refund-${id}`} value={refund} inputMode="decimal" onChange={(event) => setRefund(event.target.value)} /></div>
          </div>
          <div className="field">
            <label htmlFor={`coupon-${id}`}>补偿金额（{dossier.case.currency === 'CNY' ? '元' : dossier.case.currency}）</label>
            <div className="input-wrap"><span aria-hidden="true">{currencySymbol[dossier.case.currency]}</span><input id={`coupon-${id}`} value={coupon} inputMode="decimal" onChange={(event) => setCoupon(event.target.value)} /></div>
          </div>
          <div className="field wide">
            <label htmlFor={`note-${id}`}>改判理由</label>
            <textarea id={`note-${id}`} placeholder="说明人工复核依据与折算口径…" value={note} onChange={(event) => setNote(event.target.value)} />
          </div>
          <label className="review-check">
            <input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} />
            <span>沉淀判例并加入候选样本</span>
            <Sparkles size={14} aria-hidden="true" />
          </label>
          <div className="form-actions">
            <Button variant="ghost" size="sm" disabled={review.isPending} onClick={cancelEdit}>取消</Button>
            <Button size="sm" disabled={review.isPending || changed} onClick={submitEdit}>批准人工改判</Button>
          </div>
        </div> : <div className="approval-actions">
          <Button disabled={review.isPending} onClick={() => review.mutate({ decision: 'approve' })}><Check size={15} aria-hidden="true" />批准裁定</Button>
          <Button variant="outline" size="sm" disabled={review.isPending} onClick={() => {
            setExpected(revision.revision_id)
            setRefund((revision.proposal.refund_cents / 100).toFixed(2))
            setCoupon((revision.proposal.compensation_cents / 100).toFixed(2))
            setEditing(true)
          }}><Pencil size={13} aria-hidden="true" />调整裁定</Button>
          <Button variant="danger" size="sm" disabled={review.isPending} onClick={() => review.mutate({ decision: 'reject' })}><X size={14} aria-hidden="true" />驳回升级</Button>
        </div>}
      </>}
      {!pending && editing && note && <details className="evidence"><summary>未提交草稿</summary><p className="review-note">{note}</p></details>}
      {dossier.actions.length > 0 && <>
        <div className="receipts-title"><span>履约回执</span><span className="tabular">{dossier.actions.length} 项</span></div>
        <ul className="action-list" aria-label="履约回执">
          {dossier.actions.map((action) => <li key={action.action_key} data-status={action.status}>
            <ActionIcon status={action.status} />
            <span>{actions[action.tool_name] ?? action.tool_name}{action.receipt_json?.receipt_id && <small className="receipt-ref"><code>{action.receipt_json.receipt_id}</code>{typeof action.receipt_json.amount_cents === "number" && <> · {money(action.receipt_json.amount_cents, dossier.case.currency)}</>}</small>}</span>
            <strong>{statuses[action.status] ?? action.status}</strong>
          </li>)}
        </ul>
      </>}
    </div>
  </section>
}
