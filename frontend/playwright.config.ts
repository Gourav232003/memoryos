import { defineConfig } from '@playwright/test'

/** Runs against a running stack: E2E_URL, by default the Vite development server. */
export default defineConfig({
  testDir: 'e2e',
  timeout: 90_000,
  expect: { timeout: 30_000 },
  use: { baseURL: process.env.E2E_URL ?? 'http://localhost:5173', trace: 'retain-on-failure' },
})
