import { defineConfig } from '@playwright/test'
export default defineConfig({
 testDir: './tests',
 workers: 1,
 timeout: 120000,
 expect: { timeout: 45000 },
 use: { baseURL: process.env.STUL_BASE_URL || 'http://localhost:8180', ignoreHTTPSErrors: process.env.STUL_BASE_URL === 'https://localhost:18480', channel: 'msedge', headless: true, viewport: { width: 1440, height: 1000 }, screenshot: 'only-on-failure', launchOptions: { args: ['--enable-webgl', '--ignore-gpu-blocklist'] } },
 reporter: [['list'], ['json', { outputFile: 'reports/browser-tests.json' }]]
})
