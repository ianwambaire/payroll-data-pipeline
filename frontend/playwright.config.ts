import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:5173',
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
  },
  webServer: [
    { command: '.venv/bin/python -m frontend.tests.server', cwd: '..', url: 'http://127.0.0.1:8000/payroll-totals' },
    { command: 'npm run dev -- --host 127.0.0.1 --strictPort', url: 'http://127.0.0.1:5173' },
  ],
})
