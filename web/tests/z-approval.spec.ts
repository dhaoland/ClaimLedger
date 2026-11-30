import { expect, test } from '@playwright/test'

test('approval updates the dossier and a stale tab receives a conflict', async ({ page, context }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /附账单凭证的重复计收/ }).click()
  const run = page.getByRole('button', { name: '运行研判' })
  if (await run.isVisible()) {
    await run.click()
    await expect(page.getByRole('button', { name: '批准裁定' })).toBeEnabled()
  }

  const stale = await context.newPage()
  await stale.goto('/')
  await stale.getByRole('button', { name: /附账单凭证的重复计收/ }).click()
  await expect(stale.getByRole('button', { name: '批准裁定' })).toBeEnabled()
  await stale.getByRole('button', { name: '暂停接收' }).click()

  await page.getByRole('button', { name: '调整裁定' }).click()
  await page.getByLabel('退款金额（元）').fill('110.00')
  await page.getByLabel('改判理由').fill('复核账单后调整当期退款。')
  await page.getByRole('button', { name: '批准人工改判' }).click()
  await expect(page.getByTestId('proposed-refund')).toHaveText('¥110.00')
  await expect(page.getByRole('list', { name: '履约回执' }).getByText('已完成')).toHaveCount(2)

  await stale.getByRole('button', { name: '批准裁定' }).click()
  await expect(stale.getByTestId('approval-error')).toContainText('409 冲突')
  await expect(stale.getByTestId('proposed-refund')).toHaveText('¥110.00')
})
