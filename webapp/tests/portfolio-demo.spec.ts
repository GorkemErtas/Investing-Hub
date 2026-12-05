import { expect, test, type Page } from '@playwright/test';
import { assets } from '../../shared/contracts';
import { snapshotFixture } from '../../shared/tests/snapshot-fixtures';
import { objectiveTestNow } from '../../shared/tests/objective-fixtures';

async function fixture(page: Page, unavailable = false) {
  const recorded = snapshotFixture();
  const now = objectiveTestNow + 3 * 86400000;
  const requests = { snapshots: 0, liveForecasts: 0, markets: 0 };
  await page.clock.install({ time: new Date(now) });
  await page.addInitScript(() => localStorage.setItem('ih:language:v1', JSON.stringify('en-US')));
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/demo/snapshots') {
      requests.snapshots++;
      return route.fulfill(
        unavailable
          ? { status: 503, json: { error: { code: 'SNAPSHOT_UNAVAILABLE' } } }
          : { json: recorded },
      );
    }
    if (/\/v[23]\/forecasts\/|\/predictions\//.test(url.pathname)) requests.liveForecasts++;
    if (url.pathname.endsWith('/capabilities'))
      return route.fulfill({
        json: { accounts: false, registration: false, notifications: false },
      });
    const timestamp = new Date(now).toISOString();
    const meta = {
      provider: 'Binance public market data',
      quoteCurrency: 'USDT',
      sourceTime: timestamp,
      fetchedAt: timestamp,
      stale: false,
    };
    if (url.pathname.endsWith('/markets')) {
      requests.markets++;
      return route.fulfill({
        json: {
          meta,
          data: assets.map((a) => ({
            symbol: a.symbol,
            price: 222,
            change24h: 1,
            quoteVolume: 10000,
            high24h: 230,
            low24h: 200,
            sourceTime: timestamp,
          })),
        },
      });
    }
    if (url.pathname.includes('/candles/'))
      return route.fulfill({
        json: {
          symbol: url.pathname.split('/').at(-1),
          interval: url.searchParams.get('interval'),
          meta,
          data: Array.from({ length: 50 }, (_, i) => ({
            openTime: now - (51 - i) * 86400000,
            closeTime: now - (50 - i) * 86400000 - 1,
            open: 220,
            high: 230,
            low: 200,
            close: 222,
            volume: 20,
            completed: true,
          })),
        },
      });
    return route.fulfill({ status: 404, json: {} });
  });
  return { recorded, requests };
}

test('expired snapshots retain original timestamps and evaluations while live market polling continues', async ({
  page,
}) => {
  const { recorded, requests } = await fixture(page);
  await page.goto('/?symbol=ETHUSDT');
  const panel = page.locator('#forecast');
  const disclosure = panel.getByTestId('snapshot-disclosure');
  await expect(disclosure).toContainText('Historical snapshot');
  await expect(disclosure).toContainText('Expired');
  await expect(disclosure.locator('time')).toHaveAttribute(
    'datetime',
    recorded.recordedObjectives.generatedAt,
  );
  await expect(panel.locator('.forecast-market')).toContainText('222');
  await expect(panel.locator('.objective-value')).toHaveText('Upward');
  await panel.getByRole('button', { name: '15m', exact: true }).click();
  await panel.getByRole('button', { name: 'Volatility', exact: true }).click();
  await expect(panel).toContainText('Volatility MAE');
  await panel.getByText('Experimental price projection', { exact: true }).click();
  await expect(panel.locator('.forecast-price')).toContainText('101');
  await page.clock.fastForward(121000);
  await expect.poll(() => requests.markets).toBeGreaterThan(1);
  expect(requests.snapshots).toBe(1);
  expect(requests.liveForecasts).toBe(0);
  await panel.getByRole('button', { name: 'Reload saved snapshot' }).click();
  await expect.poll(() => requests.snapshots).toBe(2);
  await expect(disclosure).toContainText('Expired');
});

test('all eight daily cards share one saved snapshot and label expired results', async ({
  page,
}) => {
  const { requests } = await fixture(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/predictions');
  await expect(page.locator('.prediction-price')).toHaveCount(8);
  await expect(page.locator('.prediction-card').first()).toContainText('Historical snapshot');
  await expect(page.locator('.prediction-card').first()).toContainText('Expired');
  expect(requests.snapshots).toBe(1);
  expect(requests.liveForecasts).toBe(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test('missing snapshots never fabricate forecasts and do not block markets or guest navigation', async ({
  page,
}) => {
  await fixture(page, true);
  await page.goto('/');
  const panel = page.locator('#forecast');
  await expect(panel).toContainText('The forecast could not be loaded.');
  await expect(panel.locator('.objective-value')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Market dashboard' })).toBeVisible();
  await page.goto('/portfolio');
  await expect(page.getByRole('heading', { name: /portfolio/i }).first()).toBeVisible();
});
