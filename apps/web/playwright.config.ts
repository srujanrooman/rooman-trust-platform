import { defineConfig } from '@playwright/test'

// E2E needs the stack (`make up`) and browsers (`npx playwright install chromium`).
export default defineConfig({
  testDir: './e2e',
  use: { baseURL: process.env.WEB_URL ?? 'http://127.0.0.1:5173' },
  reporter: [['list']],
})
