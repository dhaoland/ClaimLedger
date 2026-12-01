import {
  Activity, BookMarked, Brain, CirclePause, CirclePlay, CircleX, Eye, FileWarning, FolderOpen, GitCommitHorizontal,
  Layers, Lock, Pause, Play, Receipt, Search, ShieldAlert, ShieldCheck, Sparkles, UserCheck, UserX, Wrench, Zap,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { TraceEvent } from './api'
import { duration, errorText, integer } from './lib/format'
import type { useTrace } from './use-trace'

const connectionLabel = { connecting: '连接中', connected: '已连接', retrying: '正在重连', paused: '已暂停' }

type Tone = 'ok' | 'warn' | 'danger' | 'fast' | 'vision' | 'reasoning' | 'neutral'

const events: Record<string, { label: string; icon: LucideIcon; tone?: Tone }> = {
  'run.started': { label: '开始研判', icon: CirclePlay },
  'case.loaded': { label: '已读取案卷', icon: FolderOpen },
  'provider.completed': { label: '模型已返回', icon: Sparkles },
  'guard.accepted': { label: '两项金额校验通过', icon: ShieldCheck, tone: 'ok' },
  'revision.saved': { label: '案卷版本已保存', icon: GitCommitHorizontal, tone: 'ok' },
  'run.rejected': { label: '校验拦截', icon: CircleX, tone: 'danger' },
  'run.failed': { label: '研判失败', icon: CircleX, tone: 'danger' },
  'tool.completed': { label: '取证工具完成', icon: Wrench },
  'context.prepared': { label: '已编排上下文', icon: Layers },
  'search.completed': { label: '条款检索完成', icon: Search },
  'guard.repair': { label: '触发护栏自修', icon: ShieldAlert, tone: 'warn' },
  'run.held': { label: '已挂起待人工调查', icon: CirclePause, tone: 'warn' },
  'review.approved': { label: '审批通过', icon: UserCheck, tone: 'ok' },
  'review.rejected': { label: '审批驳回', icon: UserX, tone: 'danger' },
  'case.frozen': { label: '收到外部冻结事件', icon: Lock, tone: 'danger' },
  'fulfillment.completed': { label: '履约动作已入账', icon: Receipt, tone: 'ok' },
  'fulfillment.retry': { label: '履约动作等待重试', icon: Receipt, tone: 'warn' },
  'fulfillment.blocked': { label: '履约动作已拦截', icon: Receipt, tone: 'danger' },
  'policy.affected': { label: '新规影响当前案卷', icon: FileWarning, tone: 'warn' },
  'precedent.saved': { label: '人工判例已入库', icon: BookMarked, tone: 'ok' },
}

const modeIcon: Record<string, LucideIcon> = { fast: Zap, vision: Eye, reasoning: Brain }
const modeLabel: Record<string, string> = { fast: 'Fast', vision: 'Vision', reasoning: 'Reasoning' }

type Group = { runId: string; mode?: string; items: TraceEvent[]; start: number; span: number }

function groupRuns(list: TraceEvent[]): Group[] {
  const groups: Group[] = []
  for (const event of list) {
    const last = groups.at(-1)
    if (last && last.runId === event.run_id) last.items.push(event)
    else groups.push({ runId: event.run_id, items: [event], start: 0, span: 0 })
  }
  for (const group of groups) {
    const ends = group.items.map((item) => Date.parse(item.created_at))
    const starts = group.items.map((item, index) => ends[index] - (item.detail.latency_ms ?? 0))
    group.start = Math.min(...starts)
    group.span = Math.max(...ends) - group.start
    group.mode = group.items.find((item) => item.detail.mode)?.detail.mode
  }
  return groups
}

function note(event: TraceEvent): { text: string; tone?: Tone } | undefined {
  const code = event.detail.code
  if (!code) return undefined
  if (event.node_name === 'tool.completed') return { text: code }
  if (event.node_name === 'policy.affected') return { text: `命中条款 ${code}`, tone: 'warn' }
  const tone = events[event.node_name]?.tone
  return { text: errorText(code), tone: tone === 'warn' || tone === 'danger' ? tone : undefined }
}

function TraceRow({ event, group }: { event: TraceEvent; group: Group }) {
  const meta = events[event.node_name] ?? { label: event.node_name, icon: Activity }
  const thinking = event.detail.thinking_mode
  const tone: Tone = meta.tone ?? (thinking as Tone | undefined) ?? 'neutral'
  const Icon = thinking && event.node_name === 'provider.completed' ? modeIcon[thinking] ?? meta.icon : meta.icon
  const ModeIcon = thinking ? modeIcon[thinking] : undefined
  const end = Date.parse(event.created_at)
  const latency = event.detail.latency_ms ?? undefined
  const offset = group.span > 0 ? ((end - (latency ?? 0) - group.start) / group.span) * 100 : 0
  const width = group.span > 0 && latency ? (latency / group.span) * 100 : 0
  const raw = (event.detail.raw_context_bytes ?? event.detail.raw_tokens)
  const compacted = (event.detail.compacted_context_bytes ?? event.detail.compacted_tokens)
  const remark = note(event)
  const barTone = thinking ?? (event.node_name === 'tool.completed' || event.node_name === 'search.completed' ? 'tool' : undefined)

  return <li data-seq={event.seq} data-event={event.node_name} data-thinking={thinking}>
    <span className="trace-icon" data-tone={tone}><Icon size={12} aria-hidden="true" /></span>
    <div className="trace-main">
      <div className="trace-line">
        <span className="trace-label">{meta.label}</span>
        <code className="trace-seq">#{event.seq}</code>
        <span className="grow" />
        {latency !== undefined && latency !== null && <span className="trace-latency">{duration(latency)}</span>}
      </div>
      {(thinking || event.detail.tool_name || event.detail.usage || (event.detail.mode && event.node_name !== 'run.started')) && <div className="trace-meta">
        {event.detail.mode && event.node_name !== 'run.started' && <span className="tchip" data-mode={event.detail.mode}>{event.detail.mode === 'replay' ? 'Replay' : 'Live'}</span>}
        {thinking && <span className="tchip" data-mode={thinking}>{ModeIcon && <ModeIcon size={10} aria-hidden="true" />}{modeLabel[thinking] ?? thinking}</span>}
        {event.detail.tool_name && <span className="tchip">{event.detail.tool_name}</span>}
        {event.detail.usage && <span className="tchip">{integer(event.detail.usage.total_tokens)} API tok</span>}
      </div>}
      {remark && <p className="trace-note" data-tone={remark.tone}>{remark.text}</p>}
      {typeof raw === 'number' && typeof compacted === 'number' && raw > 0 && <div className="compaction" title="上下文折叠：保留 / 原始 UTF-8 字节（视图估算）">
        <span>{integer(raw)} → {integer(compacted)} B</span>
        <span className="compaction-bar"><span style={{ width: `${(compacted / raw) * 100}%` }} /></span>
        <b>{raw === compacted ? '未折叠' : `−${Math.round((1 - compacted / raw) * 100)}%`}</b>
      </div>}
      {group.span > 0 && <div className="waterfall" aria-hidden="true">
        {width > 0
          ? <span data-tone={barTone} style={{ left: `${offset}%`, width: `${width}%` }} />
          : <span data-point="true" style={{ left: `${offset}%` }} />}
      </div>}
    </div>
  </li>
}

export function TracePanel({ trace }: { trace: ReturnType<typeof useTrace> }) {
  const groups = groupRuns(trace.events)
  const models = trace.events.filter((event) => event.node_name === 'provider.completed')
  const tokens = trace.events.reduce((sum, event) => sum + (event.detail.usage?.total_tokens ?? 0), 0)
  const contexts = trace.events.filter((event) => typeof (event.detail.raw_context_bytes ?? event.detail.raw_tokens) === 'number' && typeof (event.detail.compacted_context_bytes ?? event.detail.compacted_tokens) === 'number')
  const raw = contexts.reduce((sum, event) => sum + ((event.detail.raw_context_bytes ?? event.detail.raw_tokens) ?? 0), 0)
  const kept = contexts.reduce((sum, event) => sum + ((event.detail.compacted_context_bytes ?? event.detail.compacted_tokens) ?? 0), 0)
  const routing = models.reduce<Record<string, number>>((acc, event) => {
    const key = event.detail.thinking_mode ?? 'fast'
    acc[key] = (acc[key] ?? 0) + 1
    return acc
  }, {})

  return <section className="trace" aria-label="运行时间线">
    <header className="trace-head">
      <h2><Activity size={14} aria-hidden="true" />运行时间线</h2>
      <p className="connection" role="status"><span data-connected={trace.connection === 'connected'} />{connectionLabel[trace.connection]}</p>
      <button type="button" className="trace-toggle" onClick={trace.toggle}>
        {trace.paused ? <Play size={11} aria-hidden="true" /> : <Pause size={11} aria-hidden="true" />}
        {trace.paused ? '恢复接收' : '暂停接收'}
      </button>
    </header>
    {trace.events.length > 0 && <>
      <dl className="trace-stats">
        <div><dt>事件</dt><dd>{trace.events.length}</dd></div>
        <div><dt>模型调用</dt><dd>{models.length}</dd></div>
        <div><dt>API 实耗 Token（含回放记录）</dt><dd>{integer(tokens)}</dd></div>
        <div><dt>视图保留 · UTF-8 字节</dt><dd>{raw > 0 ? `${Math.round((kept / raw) * 100)}%` : '—'}</dd></div>
      </dl>
      {models.length > 0 && <div className="trace-routing" aria-label="思考模式路由">
        {Object.entries(routing).map(([mode, count]) => {
          const ModeIcon = modeIcon[mode]
          return <span key={mode} className="tchip" data-mode={mode}>{ModeIcon && <ModeIcon size={10} aria-hidden="true" />}{modeLabel[mode] ?? mode} × {count}</span>
        })}
      </div>}
    </>}
    <div className="trace-body">
      {trace.events.length === 0 && <div className="trace-empty"><Activity size={20} aria-hidden="true" /><span>等待运行事件。</span></div>}
      {groups.map((group) => <div key={`${group.runId}-${group.items[0].seq}`} className="run-group">
        <div className="run-head">
          <span>Run</span><code>{group.runId.slice(0, 8)}</code>
          {group.mode && <span className="run-mode">{group.mode === 'replay' ? 'Replay' : 'Live'}</span>}
          <span className="line" />
          {group.span > 0 && <span className="trace-latency">{duration(group.span)}</span>}
        </div>
        <ol className="trace-list">
          {group.items.map((event) => <TraceRow key={event.seq} event={event} group={group} />)}
        </ol>
      </div>)}
    </div>
  </section>
}
