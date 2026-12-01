import { expect, test as base } from '@playwright/test'

export { expect }
export const test = base.extend<{ loopbackOnly: void }>({
  loopbackOnly: [async ({ context, baseURL }, use) => {
    const external: string[] = []
    await context.route('**/*', async route => {
      const target = new URL(route.request().url())
      if (target.origin === new URL(baseURL!).origin) await route.continue()
      else {
        external.push(target.origin)
        await route.abort()
      }
    })
    await use()
    expect(external, 'external browser requests').toEqual([])
  }, { auto: true }],
})
