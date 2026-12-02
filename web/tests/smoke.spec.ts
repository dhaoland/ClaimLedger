import { expect, test } from './workbench-test'
import type { Revision } from '../src/api'

test('no-key dossier, live events, and catch-up', async ({ page, request, baseURL }) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })

  const health = await request.get('/api/health')
  expect(health.ok()).toBe(true)
  expect(await health.json()).toMatchObject({ provider: 'replay' })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'ClaimLedger' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Shopify Plus · BlendJet 2 便携榨汁机' })).toBeVisible()
  await expect(page.getByRole('status')).toHaveText('已连接')
  const saved = page.locator('[data-event="revision.saved"]')
  const trace = page.locator('[data-seq]')
  const persisted = await request.get('/api/cases/CL-1001')
  const current = await persisted.json() as { revision: Revision | null }
  const prior = current.revision?.rev_number ?? 0
  await expect(saved).toHaveCount(prior)

  await page.getByRole('button', { name: '运行研判' }).click()
  await expect(saved).toHaveCount(prior + 1)
  await expect(page.getByTestId('proposed-refund')).toHaveText('$64.00')
  await expect(page.locator('mark')).toHaveText('从实付可退余额中扣除出库明细记载的已拆封赠品价值，最低为零。')
  await expect(page.getByText('· Unicode 码点')).toBeVisible()
  await expect(page.getByRole('button', { name: '运行研判' })).toBeEnabled()
  const lastSeq = Number(await trace.last().getAttribute('data-seq'))

  await page.getByRole('button', { name: '暂停接收' }).click()
  await expect(page.getByRole('status')).toHaveText('已暂停')
  const offline = await request.post('/api/cases/CL-1001/runs')
  expect(offline.ok()).toBe(true)
  const revision = await offline.json() as Revision
  expect(revision.rev_number).toBe(prior + 2)
  await expect(saved).toHaveCount(prior + 1)
  await page.getByRole('button', { name: '恢复接收' }).click()
  await expect(saved).toHaveCount(prior + 2)
  await expect(page.getByText(`Revision ${revision.rev_number}`, { exact: true })).toBeVisible()
  const seqs = await trace.evaluateAll((nodes) => nodes.map((node) => Number(node.getAttribute('data-seq'))))
  expect(seqs.length).toBeGreaterThan(lastSeq + 5)
  expect(seqs).toEqual(Array.from({ length: seqs.length }, (_, index) => index + 1))

  const controller = new AbortController()
  const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)])
  try {
    const stream = await fetch(new URL('/api/cases/CL-1001/events?after=0', baseURL), {
      headers: { 'Last-Event-ID': String(lastSeq) }, signal,
    })
    expect(stream.ok).toBe(true)
    const reader = stream.body!.pipeThrough(new TextDecoderStream()).getReader()
    let frames = ''
    while (!frames.includes(`id: ${seqs.at(-1)}\n`)) {
      const { value, done } = await reader.read()
      if (done) throw new Error('SSE closed before the persisted batch arrived')
      frames += value
    }
    expect([...frames.matchAll(/^id: (\d+)$/gm)].map((match) => Number(match[1]))).toEqual(seqs.slice(lastSeq))
  } finally {
    controller.abort()
  }

  await page.getByRole('button', { name: /Shopify Payments · 订阅退款与事后拒付/ }).click()
  await expect(page.getByRole('heading', { name: 'Shopify Payments · 订阅退款与事后拒付' })).toBeVisible()
  await page.getByRole('button', { name: '运行研判' }).click()
  await expect(page.getByTestId('proposed-refund')).toHaveText('$120.00')
  await expect(page.getByRole('button', { name: '运行研判' })).toBeEnabled()
  expect(errors).toEqual([])
})
