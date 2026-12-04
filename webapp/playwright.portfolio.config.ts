import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  testMatch: '**/portfolio-demo.spec.ts',
  use: {
    baseURL: 'http://127.0.0.1:3003',
    headless: true,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'npm run build && npm run preview -- --port 3003 --strictPort',
    env: { VITE_PORTFOLIO_DEMO: 'true' },
    url: 'http://127.0.0.1:3003',
    reuseExistingServer: false,
    timeout: 60000,
  },
});
