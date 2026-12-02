import { expect, test } from './workbench-test'

test('approval updates the dossier and a stale tab receives a conflict', async ({ page, context }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /Amazon US · Tristar FR-6964BS 破损退件/ }).click()
  const run = page.getByRole('button', { name: '运行研判' })
  await run.click()
  await expect(page.getByRole('button', { name: '批准裁定' })).toBeEnabled()

  const stale = await context.newPage()
  await stale.goto('/')
  await stale.getByRole('button', { name: /Amazon US · Tristar FR-6964BS 破损退件/ }).click()
  await expect(stale.getByRole('button', { name: '批准裁定' })).toBeEnabled()
  await stale.getByRole('button', { name: '暂停接收' }).click()

  await page.getByRole('button', { name: '调整裁定' }).click()
  await page.getByLabel('退款金额（USD）').fill('109.00')
  await page.getByLabel('改判理由').fill('复核账单后调整当期退款。')
  await page.getByRole('button', { name: '批准人工改判' }).click()
  await expect(page.getByTestId('proposed-refund')).toHaveText('$109.00')
  await expect(page.getByRole('list', { name: '履约回执' }).getByText('已完成')).toHaveCount(2)

  await stale.getByRole('button', { name: '批准裁定' }).click()
  await expect(stale.getByTestId('approval-error')).toContainText('409 冲突')
  await expect(stale.getByTestId('proposed-refund')).toHaveText('$109.00')
})
