import { defineConfig } from '@playwright/test'
const remote = process.env.EP_BASE_URL
const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'
const recording = !!process.env.EP_FILM
const apiPort = recording ? 18108 : 18107
const uiPort = recording ? 15177 : 15176
const api = 'http://127.0.0.1:' + apiPort
const ui = 'http://127.0.0.1:' + uiPort
export default defineConfig({
  testDir: './tests',
  timeout: 45000,
  workers: 1,
  webServer: remote
    ? undefined
    : [
        {
          command: python + ' -m uvicorn app.main:app --host 127.0.0.1 --port ' + apiPort,
          cwd: '../api',
          env: { APP_ENV: 'test', DATABASE_URL: 'sqlite:///.data/qa-' + Date.now() + '.db' },
          url: api + '/api/v1/health',
          timeout: 60000,
          reuseExistingServer: false,
        },
        {
          command: 'node node_modules/vite/bin/vite.js preview --port ' + uiPort,
          env: { API_TARGET: api },
          url: ui,
          timeout: 30000,
          reuseExistingServer: false,
        },
      ],
  use: {
    baseURL: remote || ui,
    channel: process.env.EP_BROWSER || (process.platform === 'win32' ? 'msedge' : undefined),
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
  },
})
