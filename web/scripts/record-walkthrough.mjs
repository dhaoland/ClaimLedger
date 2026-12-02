import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium, expect } from '@playwright/test'

const output = process.argv[2]
if (!output) throw new Error('Pass an output directory and point CLAIMLEDGER_BASE_URL at a fresh Replay stack.')
await mkdir(output, { recursive: true })
const browser = await chromium.launch({channel:process.env.CLAIMLEDGER_BROWSER_CHANNEL})
try {
  const context = await browser.newContext({
    baseURL: process.env.CLAIMLEDGER_BASE_URL ?? 'http://127.0.0.1:8460',
    viewport: {width:1500,height:1040},
    recordVideo: {dir:output,size:{width:1500,height:1040}},
  })
  const page = await context.newPage()
  const video = page.video()
  const start = performance.now()
  const at = second => new Promise(resolve => setTimeout(resolve, Math.max(0, start + second*1000 - performance.now())))
  const button = name => page.getByRole('button',{name}).click()
  await page.goto('/')
  await at(2)
  await button('导入/新建工单')
  await expect(page.getByLabel('订单 JSON · 金额单位为分')).toHaveValue(/ERP-600/)
  await at(7)
  await button('创建工单')
  await button('运行研判')
  await expect(page.getByTestId('proposed-refund')).toHaveText('£55.00')
  await at(14)
  await button(/TikTok Shop · Southern Arbor 退件核验/)
  await button('运行研判')
  await expect(page.getByTestId('hold-reason')).toBeVisible()
  await at(19)
  await page.getByText('补传证据 / 录入人工核验').click()
  await page.getByLabel('核验人').fill('仓检专员')
  await page.getByLabel('实物序列号').fill('WH-QM01-01')
  await page.getByLabel('核验说明').fill('已当面核对退件序列号与外观。')
  await at(26)
  await button('保存补件')
  await button('同案重算')
  await expect(page.getByText('Revision 2',{exact:true})).toBeVisible()
  await at(35)
  await button(/Shopify Plus · BlendJet 2 便携榨汁机/)
  await button('运行研判')
  await expect(page.getByTestId('proposed-refund')).toHaveText('$64.00')
  await at(41)
  await button('发布新规')
  await button('预览影响')
  await expect(page.getByRole('button',{name:'确认发布'})).toBeVisible()
  await at(50)
  await button('确认发布')
  await expect(page.getByTestId('proposed-refund')).toHaveText('$69.00')
  await expect(page.getByTestId('revision-diff')).toBeVisible()
  await at(60)
  await context.close()
  await video.saveAs(join(output,'claimledger-v1.2.webm'))
  await video.delete()
} finally {
  await browser.close()
}
