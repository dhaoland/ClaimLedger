import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { api, casePath, post } from './api'

async function attachment(file: File) {
  if (file.size >= 5_000_000) throw new Error('单张图片须小于 5 MB')
  const url = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(new Error('图片读取失败'))
    reader.readAsDataURL(file)
  })
  return { kind: 'photo', image_base64: url.split(',')[1] }
}

type Preview = {preview_key:string; cases: {case_id: string; affected: boolean; reason: string}[]}

export function IntakeEditor({ mode, close, select, publish }: {
  mode: 'policy' | 'order'; close: () => void; select: (id: string) => void; publish: (data: object) => Promise<void>
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {dialog.current?.showModal()}, [])
  const cache = useQueryClient()
  const templates = useQuery({queryKey:['policy-templates'],queryFn:() => api<Record<string,string>>('/policies/templates'),enabled:mode==='policy'})
  const [template,setTemplate] = useState('blendjet-recall')
  const orders = useQuery({queryKey:['order-examples'],queryFn:() => api<Record<string,Record<string,unknown>>>('/cases/examples/orders'),enabled:mode==='order'})
  const [example,setExample] = useState('blendjet')
  const [draft,setDraft] = useState<string | null>(null)
  const [file,setFile] = useState<File>()
  const [preview,setPreview] = useState<Preview>()
  const {attachment: samplePhoto, ...ledger} = orders.data?.[example] ?? {}
  const [includePhoto,setIncludePhoto] = useState(true)
  const source = draft ?? (mode === 'order' ? JSON.stringify(ledger,null,2) : templates.data?.[template] ?? '')
  const metadata = /<!-- (.+?) -->/.exec(source)
  let rule: {effective_from?:string;effective_to?:string|null;refund_cap_cents?:number;amount_rule?:{operator:string;fee_bps?:number;amount_cents?:number}} | null = null
  try { if (metadata) rule=JSON.parse(metadata[1]) } catch { /* The Markdown editor can contain an incomplete draft. */ }
  function updateRule(values: object) {
    if (!metadata || !rule) return
    setDraft(source.replace(metadata[0], '<!-- ' + JSON.stringify({...rule,...values}) + ' -->'))
    setPreview(undefined)
  }
  const submit = useMutation({mutationFn:async () => {
    if (mode === 'order') {
      const payload = JSON.parse(source)
      if (samplePhoto && includePhoto) payload.attachment = samplePhoto
      if (file) payload.attachment = await attachment(file)
      const created = await post<{case_id:string}>('/cases',payload)
      await cache.invalidateQueries({queryKey:['cases']})
      select(created.case_id)
      close()
    } else {
      const data = {doc_id:template, markdown:source}
      if (preview) {
        try { await publish({...data,expected_preview:preview.preview_key}) }
        catch (error) { setPreview(undefined); throw error }
      }
      else setPreview(await post<Preview>('/policies/preview',data))
    }
  }})
  return <dialog ref={dialog} className="precedent-dialog intake-dialog" onClose={close} aria-label={mode === 'order' ? '导入工单' : '发布条款'}>
    <header className="dialog-head"><h2>{mode === 'order' ? '导入 ERP 订单台账' : '发布新规'}</h2><button onClick={close}>关闭</button></header>
    <div className="dialog-body">
      {mode === 'order' && <label>台账样例<select value={example} onChange={e=>{setExample(e.target.value);setDraft(null)}}><option value="blendjet">Shopify · BlendJet 2</option><option value="damaged">Amazon 破损退件</option><option value="wrong_item">Amazon A-to-z 错件</option><option value="safe_t">Amazon SAFE-T</option><option value="return_dispute">TikTok Shop 退件争议</option></select></label>}
      {mode === 'policy' && <label>规则模板<select value={template} onChange={e => {setTemplate(e.target.value);setDraft(null);setPreview(undefined)}}>
        <option value="blendjet-recall">BlendJet 2 批次召回</option><option value="safe-t-30">Amazon SAFE-T 60d → 30d</option></select></label>}
      {mode === 'policy' && rule && <fieldset className="rule-fields" disabled={submit.isPending}><legend>适用时间与现金护栏</legend>
        <label>生效时间（含时区）<input value={rule.effective_from ?? ''} onChange={e=>updateRule({effective_from:e.target.value})}/></label>
        <label>失效时间（留空为长期）<input value={rule.effective_to ?? ''} onChange={e=>updateRule({effective_to:e.target.value || null})}/></label>
        <label>金额公式<select value={rule.amount_rule?.operator ?? (rule.refund_cap_cents === undefined ? 'balance':'absolute_cap')} onChange={e=>{
          const operator=e.target.value
          updateRule({refund_cap_cents:undefined,amount_rule:operator==='balance'?undefined:operator==='absolute_cap'?{operator,amount_cents:0}:operator==='percentage_deduction'?{operator,fee_bps:5000}:{operator}})
        }}><option value="balance">实付可退余额</option><option value="absolute_cap">绝对上限</option><option value="fixed_deduction">余额减拆封赠品</option><option value="percentage_deduction">按商品价扣费</option></select></label>
        {(rule.amount_rule?.operator==='absolute_cap' || rule.refund_cap_cents!==undefined) && <label>上限（分）<input type="number" min="0" value={rule.amount_rule?.amount_cents ?? rule.refund_cap_cents} onChange={e=>updateRule({refund_cap_cents:undefined,amount_rule:{operator:'absolute_cap',amount_cents:Number(e.target.value)}})}/></label>}
        {rule.amount_rule?.operator==='percentage_deduction' && <label>扣费基点（100 = 1%）<input type="number" min="0" max="10000" value={rule.amount_rule.fee_bps} onChange={e=>updateRule({amount_rule:{operator:'percentage_deduction',fee_bps:Number(e.target.value)}})}/></label>}
      </fieldset>}
      <label>{mode === 'order' ? '订单 JSON · 金额单位为分' : 'Markdown 条款 · 生效时间与金额公式'}
        <textarea rows={16} value={source} disabled={submit.isPending} onChange={e => {setDraft(e.target.value);setPreview(undefined)}} /></label>
      {mode === 'order' && !!samplePhoto && <label><input type="checkbox" checked={includePhoto} onChange={e=>setIncludePhoto(e.target.checked)}/>随单附上样例照片</label>}
      {mode === 'order' && <label>随单图片（可选）<input type="file" accept="image/jpeg,image/png" onChange={e => setFile(e.target.files?.[0])}/></label>}
      {preview && <section><h3>在途案件影响预览</h3>{preview.cases.length === 0 && <p>当前没有待审或调查中的案件。</p>}
        {preview.cases.map(row => <p key={row.case_id}><code>{row.case_id}</code> · {row.affected ? '受影响' : '沿用旧规'} · {row.reason}</p>)}</section>}
      {(submit.error || templates.error) && <p role="alert">{(submit.error || templates.error)?.message}</p>}
    </div><footer className="dialog-foot"><Button disabled={submit.isPending || !source || (mode === 'order' && orders.isPending)} onClick={() => submit.mutate()}>{mode === 'order' ? '创建工单' : preview ? '确认发布' : '预览影响'}</Button></footer>
  </dialog>
}

export function Supplement({ id, refresh }: {id: string; refresh: () => Promise<void>}) {
  const [kind,setKind] = useState('human_verified')
  const [file,setFile] = useState<File>()
  const [reviewer,setReviewer] = useState('')
  const [note,setNote] = useState('')
  const [serial,setSerial] = useState('')
  const submit = useMutation({mutationFn:async () => {
    if (kind === 'photo' && !file) throw new Error('请选择清晰的铭牌或面单图片')
    await post(casePath(id)+'/evidence',kind==='photo' && file ? await attachment(file) : {kind,reviewer,note,serial_number:serial})
    await refresh()
  }})
  return <details className="card intake-dialog supplement"><summary>补传证据 / 录入人工核验</summary>
    <div className="dialog-body"><select aria-label="补件方式" value={kind} onChange={e => setKind(e.target.value)}><option value="human_verified">人工/仓库核验</option><option value="photo">补传清晰图片</option></select>
    {kind === 'photo' ? <><a href="/api/examples/hot-bottle.jpg" download>下载 Southern Arbor 清晰原图</a><input type="file" accept="image/png,image/jpeg" onChange={e=>setFile(e.target.files?.[0])}/></> :
    <><label>核验人<input value={reviewer} onChange={e=>setReviewer(e.target.value)}/></label><label>实物序列号<input value={serial} onChange={e=>setSerial(e.target.value)}/></label>
    <label>核验说明<textarea value={note} onChange={e=>setNote(e.target.value)}/></label></>}
    <Button disabled={submit.isPending || (kind === 'photo' ? !file : !reviewer.trim() || !note.trim() || !serial.trim())} onClick={()=>submit.mutate()}>保存补件</Button>
    {submit.error && <p role="alert">{submit.error.message}</p>}</div></details>
}
