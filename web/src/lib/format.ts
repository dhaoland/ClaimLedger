import type { CaseSummary, Currency } from '../api'

export const currencySymbol: Record<Currency, string> = { CNY: '¥', USD: '$', GBP: '£' }

export function money(cents: number, currency: Currency = 'CNY') {
  const value = BigInt(cents)
  const sign = value < 0n ? '-' : ''
  const abs = value < 0n ? -value : value
  return `${sign}${currencySymbol[currency]}${(abs / 100n).toLocaleString('zh-CN')}.${(abs % 100n).toString().padStart(2, '0')}`
}

export const statusLabel: Record<CaseSummary['status'], string> = {
  open: '待研判', investigating: '取证中', held: '待人工调查', review: '待审批',
  stale: '待重新研判', approved: '已批准', rejected: '已驳回', executing: '履约中', executed: '已履约',
}

export type Tone = 'neutral' | 'accent' | 'warn' | 'danger' | 'info' | 'progress'

export const statusTone: Record<CaseSummary['status'], Tone> = {
  open: 'neutral', investigating: 'progress', held: 'warn', review: 'accent',
  stale: 'warn', approved: 'info', rejected: 'danger', executing: 'progress', executed: 'info',
}

export const domainLabel: Record<CaseSummary['domain_type'], string> = { goods: '实物售后', billing: '订阅账单' }

const errorLabel: Record<string, string> = {
  ledger_balance: '建议金额超过账本剩余余额',
  policy_cap: '建议金额超过现行条款上限',
  wrong_clause: '引用了其他条款',
  invalid_evidence_quote: '引用无法在原文唯一定位',
  invalid_proposal: '模型建议不符合结构约定',
  policy_inactive: '条款当前未生效',
  policy_evidence_mismatch: '条款与证据原文不一致',
  inputs_changed: '研判期间条款或金额发生变化',
  market_policy_unavailable: '当前平台规则集适用于美国站，请按实际站点人工复核',
  new_order_requires_live: '新导入订单使用 Live 模式研判。公开案例可在 Replay 模式逐案复跑',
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

export const errorText = (code: string) => code.split(',').map((part) => errorLabel[part] ?? part).join('、')

export const exclusion: Record<string, string> = {
  superseded: '已废止', expired: '已过有效期', not_yet_effective: '尚未生效',
  lower_priority: '优先级较低', outside_scope: '适用条件不符',
}

export const integer = (value: number) => value.toLocaleString('zh-CN')

export function duration(ms: number) {
  return ms >= 1000 ? `${(ms / 1000).toFixed(ms >= 10_000 ? 1 : 2)} s` : `${ms} ms`
}
