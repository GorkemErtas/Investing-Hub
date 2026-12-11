import { afterEach, describe, expect, it, vi } from "vitest";
import { assets } from "@investing-hub/shared/contracts";
import {
  candlesResponseSchema,
  type Interval,
} from "@investing-hub/shared/contracts";
import request from "supertest";
import { createMarketService } from "../src/market/service";
import { parseConfig } from "../src/config";
import { createApp } from "../src/app";
import { SharedCache } from "../src/market/cache";
import {
  BinanceProvider,
  parseCandles,
  parseMarkets,
} from "../src/market/provider";

const rawCandle = (start: number) => [
  start,
  "100",
  "110",
  "90",
  "105",
  "10",
  start + 86400000 - 1,
];
const minuteCandle = (start: number) => [
  ...rawCandle(start).slice(0, 6),
  start + 59999,
];
afterEach(() => vi.restoreAllMocks());
describe("market normalization", () => {
  it("validates UTC minute boundaries, exactly 60,000ms and the open candle", () => {
    const start = Date.UTC(2026, 11, 11, 12);
    const rows = [minuteCandle(start), minuteCandle(start + 60000)];
    const data = parseCandles(rows, start + 61000, "1m");
    expect(data.map((c) => [c.openTime, c.closeTime, c.completed])).toEqual([
      [start, start + 59999, true],
      [start + 60000, start + 119999, false],
    ]);
    expect(
      parseCandles([minuteCandle(start)], start + 59999, "1m")[0].completed,
    ).toBe(false);
    expect(
      parseCandles([minuteCandle(start)], start + 60000, "1m")[0].completed,
    ).toBe(true);
  });
  it.each([
    [1000, "100", "110", "90", "105", "10", 60999],
    [0, "100", "110", "90", "105", "10", 60000],
    [0, "100", "110", "90", "105", "10", 59998],
    [0, "100", "99", "90", "105", "10", 59999],
    [0, "100", "110", "101", "105", "10", 59999],
    [0, "Infinity", "110", "90", "105", "10", 59999],
    [0, "100", "110", "90", "105", "-1", 59999],
  ])("rejects malformed 1m candle %j", (...row) => {
    expect(() => parseCandles([row], 180000, "1m")).toThrow();
  });
  it("keeps minute ordering, uniqueness, future-data and 180-bar bounds", () => {
    const rows = Array.from({ length: 180 }, (_, i) => minuteCandle(i * 60000));
    expect(parseCandles(rows, 180 * 60000, "1m")).toHaveLength(180);
    for (const invalid of [
      [rows[0], rows[0]],
      [rows[1], rows[0]],
      [...rows, minuteCandle(180 * 60000)],
      [],
    ])
      expect(() => parseCandles(invalid, 181 * 60000, "1m")).toThrow();
    expect(() => parseCandles([minuteCandle(60000)], 59999, "1m")).toThrow();
  });
  it.each([
    ["15m", 900000, 0],
    ["1h", 3600000, 0],
    ["4h", 14400000, 0],
    ["1d", 86400000, 0],
    ["1w", 604800000, Date.UTC(2024, 0, 1)],
  ] as const)(
    "preserves %s alignment and duration",
    (interval, duration, start) => {
      const row = [...rawCandle(start).slice(0, 6), start + duration - 1];
      expect(parseCandles([row], start + duration, interval)[0].completed).toBe(
        true,
      );
      expect(() =>
        parseCandles(
          [[...row.slice(0, 6), start + duration]],
          start + duration,
          interval,
        ),
      ).toThrow();
    },
  );
  it("preserves OHLCV, UTC times and completed-candle identification", () => {
    const candles = parseCandles([rawCandle(0), rawCandle(86400000)], 90000000);
    expect(candles[0]).toMatchObject({
      openTime: 0,
      closeTime: 86399999,
      open: 100,
      high: 110,
      low: 90,
      close: 105,
      volume: 10,
      completed: true,
    });
    expect(candles[1].completed).toBe(false);
  });
  it("rejects invalid OHLC, duplicate or unordered candles, nonfinite values", () => {
    expect(() =>
      parseCandles([[0, "100", "99", "90", "105", "10", 100]]),
    ).toThrow();
    expect(() => parseCandles([rawCandle(0), rawCandle(0)])).toThrow();
    expect(() =>
      parseCandles([[0, "NaN", "110", "90", "105", "10", 100]]),
    ).toThrow();
  });
  it("labels quote volume rather than market capitalization and requires all tracked pairs", () => {
    const raw = assets.map((a) => ({
      symbol: a.symbol,
      lastPrice: "100",
      priceChangePercent: "1.5",
      quoteVolume: "1000",
      highPrice: "110",
      lowPrice: "90",
      closeTime: 1000,
    }));
    expect(parseMarkets(raw)[0]).toMatchObject({
      symbol: "BTCUSDT",
      price: 100,
      quoteVolume: 1000,
      sourceTime: "1970-01-01T00:00:01.000Z",
    });
    expect(() => parseMarkets(raw.slice(1))).toThrow();
  });
  it("validates calendar-month boundaries instead of treating a month as 30 days", () => {
    const start = Date.UTC(2024, 1, 1),
      end = Date.UTC(2024, 2, 1) - 1;
    expect(
      parseCandles(
        [[start, "100", "110", "90", "105", "10", end]],
        Date.UTC(2024, 3, 1),
        "1M",
      )[0].completed,
    ).toBe(true);
    expect(() =>
      parseCandles([rawCandle(start)], Date.UTC(2024, 3, 1), "1M"),
    ).toThrow("interval mismatch");
  });
});
describe("cache resilience", () => {
  it("deduplicates concurrent work and serves fresh hits", async () => {
    const cache = new SharedCache(1000, 10000, () => 1000);
    const loader = vi.fn(async () => [1]);
    const results = await Promise.all([
      cache.get("x", loader),
      cache.get("x", loader),
      cache.get("x", loader),
    ]);
    expect(loader).toHaveBeenCalledTimes(1);
    expect(results[0].stale).toBe(false);
    await cache.get("x", loader);
    expect(loader).toHaveBeenCalledTimes(1);
  });
  it("serves bounded stale data and suppresses failed refresh storms", async () => {
    let now = 1000;
    const cache = new SharedCache(1000, 10000, () => now);
    await cache.get("x", async () => 42);
    now = 3000;
    const fail = vi.fn(async () => {
      throw new Error("private provider data");
    });
    expect(await cache.get("x", fail)).toMatchObject({
      data: 42,
      stale: true,
      fetchedAt: "1970-01-01T00:00:01.000Z",
    });
    await cache.get("x", fail);
    expect(fail).toHaveBeenCalledTimes(1);
    now = 12000;
    await expect(cache.get("x", fail)).rejects.toMatchObject({
      status: 503,
      code: "MARKET_UNAVAILABLE",
    });
  });
  it("applies cold-outage backoff and evicts old cache entries", async () => {
    const cache = new SharedCache(1000, 10000, () => 1000, 1);
    const fail = vi.fn(async () => {
      throw new Error("offline");
    });
    await expect(cache.get("x", fail)).rejects.toThrow();
    await expect(cache.get("x", fail)).rejects.toThrow();
    expect(fail).toHaveBeenCalledTimes(1);
    const load = vi.fn(async () => 1);
    await cache.get("a", load);
    await cache.get("b", load);
    await cache.get("a", load);
    expect(load).toHaveBeenCalledTimes(3);
  });
});
describe("provider request budget", () => {
  it("requests UTC 1m klines with the existing 180-candle limit", async () => {
    const start = Math.floor(Date.now() / 60000) * 60000;
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(JSON.stringify([minuteCandle(start)])));
    const result = await new BinanceProvider(100, fetcher).candles(
      "BTCUSDT",
      "1m",
    );
    const url = new URL(String(fetcher.mock.calls[0][0]));
    expect(url.origin + url.pathname).toBe(
      "https://data-api.binance.vision/api/v3/klines",
    );
    expect(Object.fromEntries(url.searchParams)).toEqual({
      symbol: "BTCUSDT",
      interval: "1m",
      limit: "180",
      timeZone: "0",
    });
    expect(result[0].completed).toBe(false);
  });
  it.each([400, 403, 418, 429, 500, 503])(
    "releases HTTP %i bodies and preserves the retry budget",
    async (status) => {
      const responses: Response[] = [];
      const request = vi.fn<typeof fetch>(async () => {
        const response = new Response("provider-error", { status });
        responses.push(response);
        return response;
      });
      await expect(
        new BinanceProvider(100, request, async () => {}).markets(),
      ).rejects.toThrow();
      expect(request).toHaveBeenCalledTimes(status >= 500 ? 2 : 1);
      expect(responses.every((response) => response.bodyUsed)).toBe(true);
    },
  );
  it("stops immediately on 429 and honors a global cooldown", async () => {
    const request = vi
      .fn<typeof fetch>()
      .mockResolvedValue(
        new Response("", { status: 429, headers: { "Retry-After": "120" } }),
      );
    const provider = new BinanceProvider(100, request);
    await expect(provider.markets()).rejects.toMatchObject({
      code: "PROVIDER_RATE_LIMITED",
    });
    await expect(provider.candles("BTCUSDT", "1d")).rejects.toMatchObject({
      code: "PROVIDER_BUSY",
    });
    expect(request).toHaveBeenCalledTimes(1);
  });
  it("retries transient failure once with a bounded backoff", async () => {
    const request = vi
      .fn<typeof fetch>()
      .mockRejectedValue(new Error("network"));
    const pause = vi.fn(async () => {});
    await expect(
      new BinanceProvider(100, request, pause).markets(),
    ).rejects.toThrow("network");
    expect(request).toHaveBeenCalledTimes(2);
    expect(pause).toHaveBeenCalledWith(250);
  });
  it("makes one batch ticker call and passes exact interval with a supported limit", async () => {
    const monthly = [
      Date.UTC(2024, 0, 1),
      "100",
      "110",
      "90",
      "105",
      "10",
      Date.UTC(2024, 1, 1) - 1,
    ];
    const request = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(JSON.stringify([monthly])));
    const provider = new BinanceProvider(100, request);
    await provider.candles("ETHUSDT", "1M");
    const url = new URL(String(request.mock.calls[0][0]));
    expect(url.hostname).toBe("data-api.binance.vision");
    expect(url.searchParams.get("symbol")).toBe("ETHUSDT");
    expect(url.searchParams.get("interval")).toBe("1M");
    expect(url.searchParams.get("limit")).toBe("180");
  });
});

describe("minute candle service cache", () => {
  function service() {
    let clock = Date.UTC(2026, 11, 11, 12, 0, 1);
    vi.spyOn(Date, "now").mockImplementation(() => clock);
    let offline = false;
    const fetcher = vi.fn<typeof fetch>(async (input) => {
      if (offline) throw Error("provider offline");
      const interval = new URL(String(input)).searchParams.get(
        "interval",
      ) as Interval;
      const duration = interval === "1m" ? 60000 : 86400000;
      const start = Math.floor(clock / duration) * duration;
      return new Response(
        JSON.stringify([
          [...rawCandle(start).slice(0, 6), start + duration - 1],
        ]),
      );
    });
    const config = parseConfig({ NODE_ENV: "test" });
    const market = createMarketService(
      config,
      new BinanceProvider(100, fetcher, async () => {}),
    );
    return {
      market,
      config,
      fetcher,
      advance: (ms: number) => {
        clock += ms;
      },
      offline: () => {
        offline = true;
      },
    };
  }
  it("shares 10-second 1m refreshes across callers while other intervals retain 30 seconds", async () => {
    const f = service();
    await Promise.all(
      Array.from({ length: 12 }, () => f.market.candles("BTCUSDT", "1m")),
    );
    await f.market.candles("BTCUSDT", "1d");
    expect(f.fetcher).toHaveBeenCalledTimes(2);
    f.advance(9999);
    await f.market.candles("BTCUSDT", "1m");
    expect(f.fetcher).toHaveBeenCalledTimes(2);
    f.advance(1);
    await Promise.all(
      Array.from({ length: 12 }, () => f.market.candles("BTCUSDT", "1m")),
    );
    await f.market.candles("BTCUSDT", "1d");
    expect(f.fetcher).toHaveBeenCalledTimes(3);
    f.advance(20000);
    await f.market.candles("BTCUSDT", "1d");
    expect(f.fetcher).toHaveBeenCalledTimes(4);
    await f.market.candles("ETHUSDT", "1m");
    expect(f.fetcher).toHaveBeenCalledTimes(5);
  });
  it("serves real bounded stale candles on outages with shared backoff, never fabricated data", async () => {
    const f = service();
    const fresh = await f.market.candles("BTCUSDT", "1m");
    f.offline();
    f.advance(10000);
    const stale = await f.market.candles("BTCUSDT", "1m");
    expect(stale.data).toEqual(fresh.data);
    expect(stale.meta).toMatchObject({
      stale: true,
      fetchedAt: fresh.meta.fetchedAt,
    });
    expect(f.fetcher).toHaveBeenCalledTimes(3); // initial call + the existing single retry
    await Promise.all(
      Array.from({ length: 12 }, () => f.market.candles("BTCUSDT", "1m")),
    );
    expect(f.fetcher).toHaveBeenCalledTimes(3);
    f.advance(900000);
    await expect(f.market.candles("BTCUSDT", "1m")).rejects.toMatchObject({
      code: "MARKET_UNAVAILABLE",
    });
    await expect(f.market.candles("ETHUSDT", "1m")).rejects.toMatchObject({
      code: "MARKET_UNAVAILABLE",
    });
  });
  it("recomputes completion on cache hits and keeps the existing HTTP response shape", async () => {
    const f = service();
    f.advance(58000);
    const first = await f.market.candles("BTCUSDT", "1m");
    expect(first.data[0].completed).toBe(false);
    f.advance(1000);
    const cached = await f.market.candles("BTCUSDT", "1m");
    expect(cached.data[0].completed).toBe(true);
    expect(f.fetcher).toHaveBeenCalledTimes(1);
    const response = await request(createApp(f.config, f.market)).get(
      "/api/candles/BTCUSDT?interval=1m",
    );
    expect(response.status).toBe(200);
    expect(candlesResponseSchema.parse(response.body)).toMatchObject({
      symbol: "BTCUSDT",
      interval: "1m",
      data: cached.data,
    });
  });
});
