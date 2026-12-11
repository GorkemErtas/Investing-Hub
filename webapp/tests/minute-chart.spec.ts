import { expect, test, type Page } from '@playwright/test';
import { assets } from '../../shared/contracts';

const start = Date.parse('2026-12-11T12:00:00Z');

async function readyChart(page: Page) {
  // Flush React Query notifications and React's lazy/Suspense reveal timers.
  // Tiny clock steps can leave the initial fallback mounted under parallel load.
  await expect
    .poll(async () => {
      await page.clock.runFor(100);
      return page.locator('.chart-panel .price-canvas canvas').count();
    })
    .toBeGreaterThan(0);
}

async function setup(page: Page, language = 'en-US') {
  await page.clock.install({ time: start });
  await page.clock.pauseAt(start + 1000);
  await page.addInitScript((locale) => {
    localStorage.setItem('ih:language:v1', JSON.stringify(locale));
  }, language);
  const requests: { symbol: string; interval: string }[] = [];
  let offline = false;
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const now = await page.evaluate(() => Date.now());
    const meta = {
      provider: 'Binance public market data',
      quoteCurrency: 'USDT',
      fetchedAt: new Date(now).toISOString(),
      sourceTime: new Date(now).toISOString(),
      stale: false,
    };
    if (url.pathname === '/api/capabilities')
      return route.fulfill({
        json: { accounts: false, registration: false, notifications: false },
      });
    if (url.pathname === '/api/markets')
      return route.fulfill({
        json: {
          meta,
          data: assets.map((a) => ({
            symbol: a.symbol,
            price: 100,
            change24h: 1,
            quoteVolume: 1000,
            high24h: 200,
            low24h: 50,
            sourceTime: meta.sourceTime,
          })),
        },
      });
    if (url.pathname.startsWith('/api/candles/')) {
      const interval = url.searchParams.get('interval')!;
      const symbol = url.pathname.split('/').at(-1)!;
      requests.push({ symbol, interval });
      if (offline)
        return route.fulfill({ status: 503, json: { error: { code: 'MARKET_UNAVAILABLE' } } });
      const duration = interval === '1m' ? 60000 : interval === '15m' ? 900000 : 86400000;
      const last = Math.floor(now / duration) * duration;
      const revision = requests.filter(
        (r) => r.interval === interval && r.symbol === symbol,
      ).length;
      const data = Array.from({ length: 180 }, (_, i) => {
        const openTime = last - (179 - i) * duration;
        const open = 100 + ((openTime - start) / duration + 180) * 0.1;
        return {
          openTime,
          closeTime: openTime + duration - 1,
          open,
          high: open + 2,
          low: open - 1,
          close: open + 0.5 + (i === 179 ? revision * 0.01 : 0),
          volume: 100 + i,
          completed: openTime + duration <= now,
        };
      });
      return route.fulfill({ json: { symbol, interval, meta, data } });
    }
    // Forecasts are a separate feature; never contact ML or a live provider here.
    return route.fulfill({ status: 503, json: { error: { code: 'UNAVAILABLE' } } });
  });
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  const chart = page.locator('.chart-panel');
  await readyChart(page);
  await page.clock.runFor(100);
  return {
    chart,
    requests,
    errors,
    offline: () => {
      offline = true;
    },
  };
}

test('1m selection uses distinct symbol/interval queries and preserves chart controls', async ({
  page,
}) => {
  const { chart, requests, errors } = await setup(page);
  const intervals = chart.locator('.chart-toolbar .segmented').first();
  await expect(intervals.getByRole('button')).toHaveText([
    '1m',
    '15m',
    '1h',
    '4h',
    '1d',
    '1w',
    '1mo',
  ]);
  await chart.getByRole('button', { name: '1m', exact: true }).click();
  await expect.poll(() => requests.filter((r) => r.interval === '1m').length).toBe(1);
  await readyChart(page);
  await expect(chart.getByRole('button', { name: '1m', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(chart.getByRole('button', { name: '1m', exact: true })).toHaveAttribute(
    'title',
    '1-minute candles',
  );
  await chart.getByRole('button', { name: 'View price data' }).click();
  await expect(chart.locator('tbody tr')).toHaveCount(10);
  await expect(chart.locator('tbody tr').last()).toContainText('In progress');
  await expect(chart.locator('tbody tr').first()).toContainText('Closed');
  await chart.getByRole('button', { name: '15m', exact: true }).click();
  await expect.poll(() => requests.filter((r) => r.interval === '15m').length).toBe(1);
  await readyChart(page);
  await chart.getByRole('button', { name: '1m', exact: true }).click();
  await expect(chart.locator('.price-canvas canvas').first()).toBeVisible();
  expect(requests.filter((r) => r.interval === '1m')).toHaveLength(1); // fresh query reused
  await chart.getByRole('combobox', { name: 'Chart asset' }).selectOption('ETHUSDT');
  await expect
    .poll(() => requests.some((r) => r.symbol === 'ETHUSDT' && r.interval === '1m'))
    .toBe(true);
  await readyChart(page);
  await expect(chart.getByRole('button', { name: '1m', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await chart.getByRole('button', { name: 'Area chart', exact: true }).click();
  await chart.getByRole('button', { name: 'Show SMA 20 & Fibonacci levels' }).click();
  await expect(
    chart.getByRole('button', { name: 'Hide SMA 20 & Fibonacci levels' }),
  ).toHaveAttribute('aria-pressed', 'true');
  await chart.getByRole('button', { name: 'Candlestick chart', exact: true }).click();
  await page.clock.runFor(100);
  expect(errors).toEqual([]);
});

test('1m polls every 15 seconds, updates the open candle in place, and pauses while hidden', async ({
  page,
}) => {
  const { chart, requests, errors } = await setup(page);
  const dailyRequests = requests.filter((r) => r.interval === '1d').length;
  await chart.getByRole('button', { name: '1m', exact: true }).click();
  const count = () => requests.filter((r) => r.interval === '1m').length;
  await expect.poll(count).toBe(1);
  await readyChart(page);
  await chart.getByRole('button', { name: 'View price data' }).click();
  const oldClose = await chart.locator('tbody tr').last().locator('td').nth(4).innerText();
  const canvas = await chart.locator('.price-canvas canvas').first().elementHandle();
  await page.clock.runFor(14000);
  expect(count()).toBe(1);
  await page.clock.runFor(1000);
  await expect.poll(count).toBe(2);
  await readyChart(page);
  await expect(chart.locator('tbody tr').last().locator('td').nth(4)).not.toHaveText(oldClose);
  expect(await canvas!.evaluate((node) => node.isConnected)).toBe(true);
  expect(requests.filter((r) => r.interval === '1d')).toHaveLength(dailyRequests);
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' });
    window.dispatchEvent(new Event('visibilitychange'));
  });
  await page.clock.runFor(45000);
  expect(count()).toBe(2);
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => 'visible',
    });
    window.dispatchEvent(new Event('visibilitychange'));
  });
  await page.clock.runFor(15000);
  await expect.poll(count).toBe(3);
  await readyChart(page);
  expect(await canvas!.evaluate((node) => node.isConnected)).toBe(true);
  expect(errors).toEqual([]);
});

test('a zoomed, panned view stays on the same UTC candles across a rolling 180-bar refresh', async ({
  page,
}) => {
  const { chart, requests, errors } = await setup(page);
  await chart.getByRole('button', { name: '1m', exact: true }).click();
  await expect.poll(() => requests.filter((r) => r.interval === '1m').length).toBe(1);
  await readyChart(page);
  await page.clock.runFor(100);
  const canvas = chart.locator('.price-canvas');
  await canvas.scrollIntoViewIfNeeded();
  const box = (await canvas.boundingBox())!;
  const x = box.x + box.width * 0.45,
    y = box.y + box.height * 0.4;
  await page.mouse.move(x, y);
  await page.mouse.wheel(0, -500);
  await page.clock.runFor(200);
  await page.mouse.down();
  await page.mouse.move(x + 110, y, { steps: 6 });
  await page.clock.runFor(100);
  await page.mouse.up();
  await page.clock.runFor(500);
  await page.mouse.move(x, y);
  await page.clock.runFor(100);
  const hovered = chart.locator('.ohlc > span').first();
  const utcBefore = await hovered.innerText();
  const chartNode = await canvas.locator('canvas').first().elementHandle();
  for (let i = 2; i <= 5; i++) {
    await page.clock.runFor(15000);
    await expect.poll(() => requests.filter((r) => r.interval === '1m').length).toBe(i);
    await readyChart(page);
  }
  await page.mouse.move(box.x - 2, y);
  await page.mouse.move(x, y);
  await page.clock.runFor(100);
  await expect(hovered).toHaveText(utcBefore);
  expect(await chartNode!.evaluate((node) => node.isConnected)).toBe(true);
  expect(errors).toEqual([]);
});

test('1m keeps real cached candles on errors and fits a narrow Turkish/light layout', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 800 });
  const { chart, requests, errors, offline } = await setup(page, 'tr-TR');
  await page.getByRole('button', { name: 'Menüyü aç' }).click();
  await page.getByRole('button', { name: 'Açık temaya geç' }).click();
  await page.keyboard.press('Escape');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await chart.getByRole('button', { name: '1 dk.', exact: true }).click();
  await expect.poll(() => requests.filter((r) => r.interval === '1m').length).toBe(1);
  await readyChart(page);
  await expect(chart.getByRole('button', { name: '1 dk.', exact: true })).toHaveAttribute(
    'title',
    '1 dakikalık mumlar',
  );
  await chart.getByRole('button', { name: 'Fiyat verilerini göster' }).click();
  const close = await chart.locator('tbody tr').last().locator('td').nth(4).innerText();
  offline();
  await page.clock.runFor(15000);
  await expect.poll(() => requests.filter((r) => r.interval === '1m').length).toBe(2);
  await page.clock.runFor(2000);
  await expect
    .poll(async () => {
      await page.clock.runFor(20);
      return chart.innerText();
    })
    .toContain('Son alınan mumlar gösteriliyor');
  await expect(chart.locator('tbody tr').last().locator('td').nth(4)).toHaveText(close);
  await chart.locator('.chart-toolbar').scrollIntoViewIfNeeded();
  await expect(chart.getByRole('button', { name: '1 dk.', exact: true })).toBeInViewport();
  await expect(chart.getByRole('button', { name: '1 ay', exact: true })).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  expect(errors).toEqual([]);
});

test('other intervals keep their existing 60-second polling cadence', async ({ page }) => {
  const { chart, requests, errors } = await setup(page);
  await chart.getByRole('button', { name: '15m', exact: true }).click();
  const count = () => requests.filter((r) => r.interval === '15m').length;
  await expect.poll(count).toBe(1);
  await readyChart(page);
  await page.clock.runFor(45000);
  expect(count()).toBe(1);
  await page.clock.runFor(15000);
  await expect.poll(count).toBe(2);
  expect(requests.filter((r) => r.interval === '1m')).toHaveLength(0);
  expect(errors).toEqual([]);
});
