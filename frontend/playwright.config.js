import { defineConfig } from '@playwright/test'
import fs from 'node:fs'

const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:4173'
const macChrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const executablePath = process.env.PLAYWRIGHT_CHROME_PATH || (fs.existsSync(macChrome) ? macChrome : undefined)

export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL,
    headless: true,
    ...(executablePath ? { launchOptions: { executablePath } } : {}),
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'desktop-chrome',
      use: { viewport: { width: 1280, height: 800 } },
    },
  ],
})
