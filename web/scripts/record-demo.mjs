import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium, expect } from '@playwright/test'

const baseURL = process.env.CLAIMLEDGER_BASE_URL ?? 'http://127.0.0.1:8460'
const output = process.argv[2]
if (!output) throw new Error('Pass a directory for the Playwright screenshots.')
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ channel: process.env.CLAIMLEDGER_BROWSER_CHANNEL })

try {
  const context = await browser.newContext({ baseURL, viewport: { width: 1500, height: 1040 }, deviceScaleFactor: 2 })
  const page = await context.newPage()
  page.setDefaultTimeout(120_000)
  const assert = expect.configure({ timeout: 120_000 })
  assert(['live','replay']).toContain((await (await context.request.get('/api/health')).json()).provider)
  await page.goto('/')

  async function investigate(title, caseId) {
    await page.getByRole('button', { name: title }).click()
    const response = page.waitForResponse((item) =>
      new URL(item.url()).pathname === `/api/cases/${caseId}/runs` && item.request().method() === 'POST',
    )
    await page.getByRole('button', { name: '运行研判' }).click()
    const run = await response
    assert(run.ok()).toBe(true)
    return run.json()
  }

  async function screenshot(name, source = page) {
    await source.evaluate(() => document.fonts.ready)
    await source.screenshot({ path: join(output, `${name}.png`), animations: 'disabled' })
  }

  await page.getByRole('button',{name:'导入/新建工单'}).click()
  await assert(page.getByLabel('订单 JSON · 金额单位为分')).toHaveValue(/ERP-600/)
  await screenshot('intake')
  await page.getByRole('button',{name:'创建工单'}).click()
  assert((await investigate(/BlendJet 2 · 英镑订单退货复核/,'CL-600')).proposal.refund_cents).toBe(5500)

  const first = await investigate(/Shopify Plus · BlendJet 2 便携榨汁机/, 'CL-1001')
  assert(first.visual_checks?.[0]?.status, JSON.stringify(first)).toBe('matched')
  assert(first.proposal?.refund_cents, first.proposal?.rationale).toBe(6400)
  await assert(page.getByTestId('proposed-refund')).toHaveText('$64.00')
  await screenshot('investigation')

  const mismatch = await investigate(/Amazon US · Tristar FR-6964BS 破损退件/, 'CL-1003')
  assert(mismatch.proposal.refund_cents).toBe(11000)
  const obscured = await context.request.post('/api/cases/CL-1004/runs', { timeout: 120_000 })
  assert((await obscured.json()).reason).toBe('unreadable_evidence')

  await page.getByRole('button',{name:/TikTok Shop · Southern Arbor 退件核验/}).click()
  await page.getByText('补传证据 / 录入人工核验').click()
  await page.getByLabel('核验人').fill('仓检专员')
  await page.getByLabel('实物序列号').fill('WH-QM01-01')
  await page.getByLabel('核验说明').fill('已当面核对退件序列号与外观。')
  await page.getByRole('button',{name:'保存补件'}).click()
  await page.getByRole('button',{name:'同案重算'}).click()
  await assert(page.getByText('Revision 2',{exact:true})).toBeVisible()
  await screenshot('supplement')

  await investigate(/Amazon US · Tristar FR-6964BS 破损退件/, 'CL-1003')
  await assert(page.getByTestId('proposed-refund')).toHaveText('$110.00')
  await page.getByRole('button', { name: '批准裁定' }).click()
  await assert(page.getByRole('list', { name: '履约回执' }).getByText('已完成')).toHaveCount(2)
  await screenshot('fulfillment')

  await investigate(/Shopify Payments · 订阅退款与事后拒付/, 'CL-1002')
  await assert(page.getByTestId('proposed-refund')).toHaveText('$120.00')
  const stale = await context.newPage()
  await stale.goto('/')
  await stale.getByRole('button', { name: /Shopify Payments · 订阅退款与事后拒付/ }).click()
  await assert(stale.getByRole('button', { name: '批准裁定' })).toBeEnabled()
  await stale.getByRole('button', { name: '暂停接收' }).click()
  await page.getByRole('button', { name: '批准裁定' }).click()
  await assert(page.getByRole('list', { name: '履约回执' }).getByText('已完成')).toHaveCount(2)
  await page.getByRole('button', { name: '注入拒付冻结' }).click()
  await assert(page.getByText('案件已冻结', { exact: true })).toBeVisible()
  await stale.getByRole('button', { name: '批准裁定' }).click()
  await assert(stale.getByTestId('approval-error')).toContainText('409 冲突')
  await screenshot('approval-conflict', stale)
  await stale.close()

  await page.getByRole('button', { name: /Shopify Plus · BlendJet 2 便携榨汁机/ }).click()
  const publication = page.waitForResponse((item) =>
    new URL(item.url()).pathname === '/api/policies/publish' && item.request().method() === 'POST',
  )
  await page.getByRole('button', { name: '发布新规' }).click()
  await page.getByRole('button', {name:'预览影响'}).click()
  await assert(page.getByRole('button',{name:'确认发布'})).toBeVisible()
  await screenshot('preview')
  await page.getByRole('button', {name:'确认发布'}).click()
  const published = await publication
  assert(published.ok(), await published.text()).toBe(true)
  await assert(page.getByTestId('proposed-refund')).toHaveText('$69.00')
  await assert(page.getByTestId('revision-diff')).toBeVisible()
  await screenshot('policy-impact')

  const independent = await investigate(/相似订阅账单争议/, 'CL-1007')
  assert(independent.used_precedents, JSON.stringify(independent)).toEqual([])
  await investigate(/归档账单的边缘争议/, 'CL-1006')
  await assert(page.getByTestId('proposed-refund')).toHaveText('¥120.00')
  await page.getByRole('button', { name: '调整裁定' }).click()
  await page.getByLabel('退款金额（元）').fill('110.00')
  await page.getByLabel('改判理由').fill('10 元为已履约项目，按已复核的重复扣费 110 元退款。')
  await page.getByLabel('沉淀判例并加入候选样本').check()
  await page.getByRole('button', { name: '批准人工改判' }).click()
  await page.getByRole('button', { name: '查看判例库' }).click()
  await assert(page.getByRole('dialog').getByText('CL-1006')).toBeVisible()
  await page.getByRole('button', { name: '关闭' }).click()
  const similar = await investigate(/相似订阅账单争议/, 'CL-1007')
  assert(similar.proposal?.refund_cents, similar.proposal?.rationale).toBe(11000)
  await assert(page.getByTestId('recalled-precedent')).toContainText('CL-1006')
  await assert(page.getByTestId('proposed-refund')).toHaveText('¥110.00')
  await screenshot('precedent')
} finally {
  await browser.close()
}
