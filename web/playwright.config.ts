import { existsSync } from 'node:fs'

import { defineConfig, devices } from '@playwright/test'

const host = '127.0.0.1'
const port = 4173
const baseURL = `http://${host}:${port}`
const windowsChrome = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'
const browserChannel = process.platform === 'win32' && existsSync(windowsChrome) ? 'chrome' : undefined

export default defineConfig({
  testDir: './e2e',
  globalTeardown: './e2e/global-teardown.ts',
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  workers: 1,
  reporter: 'list',
  use: {
    baseURL,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        ...(browserChannel ? { channel: browserChannel } : {}),
      },
    },
  ],
  webServer: {
    command: 'node ./e2e/start-vite.mjs',
    url: baseURL,
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
