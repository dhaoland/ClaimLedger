import { expect, test } from './workbench-test'

test('offline-demo exercises the full workbench with loopback traffic only', async ({ page, context, baseURL, request }) => {
  test.skip(process.env.CLAIMLEDGER_OFFLINE_DEMO !== '1', 'Requires an isolated fresh-volume stack')
  test.setTimeout(75_000)
  const external: string[] = []
  await context.route('**/*', async (route) => {
    if (new URL(route.request().url()).origin !== new URL(baseURL!).origin) {
      external.push(route.request().url())
      await route.abort()
      return
    }
    await route.continue()
  })
  expect(await (await request.get('/api/health')).json()).toMatchObject({ provider: 'replay' })
  await page.goto('/')

  await page.getByRole('button', { name: /附账单凭证的重复计收/ }).click()
  await page.getByRole('button', { name: '运行研判' }).click()
  await expect(page.getByTestId('proposed-refund')).toHaveText('¥120.00')
  await page.getByRole('button', { name: '批准裁定' }).click()
  await expect(page.getByRole('list', { name: '履约回执' }).getByText('已完成')).toHaveCount(2)

  await page.getByRole('button', { name: /咖啡机漏水售后争议/ }).click()
  await page.getByRole('button', { name: '运行研判' }).click()
  await expect(page.getByTestId('proposed-refund')).toHaveText('¥385.00')
  await page.getByRole('button', { name: '发布新规' }).click()
  await page.getByRole('button', {name:'预览影响'}).click()
  await page.getByRole('button', {name:'确认发布'}).click()
  await expect(page.getByTestId('proposed-refund')).toHaveText('¥420.00')
  await expect(page.getByTestId('compensation')).toHaveText('补偿券 ¥30.00')
  await expect(page.getByTestId('revision-diff').locator('[data-side="before"]').getByText('¥385.00', { exact: true }).first()).toBeVisible()

  await page.getByRole('button', { name: /订阅费用重复计收/ }).click()
  await page.getByRole('button', { name: '运行研判' }).click()
  await expect(page.getByRole('button', { name: '批准裁定' })).toBeEnabled()
  await page.getByRole('button', { name: '暂停接收' }).click()
  await expect(page.getByRole('status')).toHaveText('已暂停')
  await page.waitForLoadState('networkidle')
  const frozen = await request.post('/api/cases/CL-1002/external-events', { data: { kind: 'chargeback' } })
  expect(frozen.ok()).toBe(true)
  await page.getByRole('button', { name: '批准裁定' }).click()
  await expect(page.getByTestId('approval-error')).toContainText('409 冲突')
  await expect(page.getByText('案件已冻结', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '恢复接收' }).click()

  await page.getByRole('button', { name: /归档账单的边缘争议/ }).click()
  await page.getByRole('button', { name: '运行研判' }).click()
  await page.getByRole('button', { name: '调整裁定' }).click()
  await page.getByLabel('退款金额（元）').fill('110.00')
  await page.getByLabel('改判理由').fill('10 元为已履约项目，按已复核的重复扣费 110 元退款。')
  await page.getByLabel('沉淀判例并加入候选样本').check()
  await page.getByRole('button', { name: '批准人工改判' }).click()
  await page.getByRole('button', { name: '查看判例库' }).click()
  await expect(page.getByRole('dialog').getByText('CL-1006')).toBeVisible()
  await page.getByRole('button', { name: '关闭' }).click()
  await page.getByRole('button', { name: /相似订阅账单争议/ }).click()
  await page.getByRole('button', { name: '运行研判' }).click()
  await expect(page.getByTestId('recalled-precedent')).toContainText('CL-1006')
  await expect(page.getByTestId('proposed-refund')).toHaveText('¥110.00')
  expect(external).toEqual([])
})
