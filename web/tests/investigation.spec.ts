import { expect, test } from './workbench-test'

test('investigation verifies the blender shape and fryer identifiers', async ({ page, request }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /Shopify Plus · BlendJet 2 便携榨汁机/ }).click()
  await page.getByRole('button', { name: '运行研判' }).click()
  await expect(page.getByText('凭证与台账吻合', { exact: true })).toBeVisible()
  await expect(page.getByTestId('proposed-refund')).toHaveText('$64.00')
  await expect(page.locator('[data-thinking="vision"]').first()).toBeVisible()

  await page.getByRole('button', { name: /Amazon US · Tristar FR-6964BS 破损退件/ }).click()
  await expect(page.getByRole('heading', { name: 'Amazon US · Tristar FR-6964BS 破损退件' })).toBeVisible()
  await page.getByRole('button', {name:'运行研判'}).click()
  await expect(page.getByTestId('proposed-refund')).toHaveText('$110.00')
  const current = await (await request.get('/api/cases/CL-1003')).json()
  expect(current.visual_checks[0].extracted.model).toBe('FR-6964BS')
})
