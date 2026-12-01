import { expect, test } from './workbench-test'

test('uses the bundled TikTok return photos and previews a standalone SAFE-T change', async ({ page, request }) => {
  await page.goto('/')
  async function importExample(example: string) {
    await page.getByRole('button', { name: '导入/新建工单' }).click()
    await page.getByLabel('台账样例').selectOption(example)
    await page.getByRole('button', { name: '创建工单' }).click()
    await page.getByRole('button', { name: '运行研判' }).click()
  }
  await importExample('return_dispute')
  await expect(page.getByTestId('hold-reason')).toBeVisible()
  await page.getByText('补传证据 / 录入人工核验').click()
  await page.getByLabel('补件方式').selectOption('photo')
  const image = await request.get('/api/examples/clear-label.png')
  await page.locator('input[type="file"]').setInputFiles({
    name: 'clear-label.png', mimeType: 'image/png', buffer: await image.body(),
  })
  await page.getByRole('button', { name: '保存补件' }).click()
  await page.getByRole('button', { name: '同案重算' }).click()
  await expect(page.getByText('Revision 2', { exact: true })).toBeVisible()
  await expect(page.getByText('凭证与台账吻合', { exact: true })).toBeVisible()

  await importExample('safe_t')
  await expect(page.getByText('Revision 1', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '发布新规' }).click()
  await page.getByLabel('规则模板').selectOption('safe-t-30')
  await page.getByRole('button', { name: '预览影响' }).click()
  await expect(page.getByRole('dialog')).toContainText('CL-602 · 受影响')
  await page.getByRole('button', { name: '确认发布' }).click()
  await expect(page.getByTestId('revision-diff')).toContainText('AMZ-530')
})
