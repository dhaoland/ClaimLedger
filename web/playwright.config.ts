import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: {
    baseURL: process.env.CLAIMLEDGER_BASE_URL ?? 'http://127.0.0.1:8460',
    browserName: 'chromium',
    channel: process.env.CLAIMLEDGER_BROWSER_CHANNEL,
  },
})
