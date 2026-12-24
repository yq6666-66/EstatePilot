import { defineConfig } from '@playwright/test'
import base from './playwright.config'
export default defineConfig({
  ...base,
  timeout: 390000,
  testDir: './demo',
  outputDir: '../.local/record-run',
  use: { ...base.use, actionTimeout: 6000 },
})
