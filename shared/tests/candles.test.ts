import { describe, expect, it } from "vitest";
import {
  candleSchema,
  candlesResponseSchema,
  intervalSchema,
} from "../contracts";
import { commonEn, commonTr } from "../localization";

describe("market candle intervals", () => {
  it("accepts 1m separately from 1M and retains every existing interval", () => {
    expect(intervalSchema.options).toEqual([
      "1m",
      "15m",
      "1h",
      "4h",
      "1d",
      "1w",
      "1M",
    ]);
    for (const value of intervalSchema.options)
      expect(intervalSchema.parse(value)).toBe(value);
    for (const value of ["1min", "1s", "5m", "2h", "1month", "", null])
      expect(intervalSchema.safeParse(value).success).toBe(false);
    expect(commonEn.chart.interval["1m"]).toBe("1m");
    expect(commonTr.chart.interval["1m"]).toBe("1 dk.");
  });
  it("preserves Candle and API response fields for 1m and legacy intervals", () => {
    const candle = {
      openTime: 0,
      closeTime: 59999,
      open: 100,
      high: 110,
      low: 90,
      close: 105,
      volume: 10,
      completed: false,
    };
    expect(candleSchema.parse(candle)).toEqual(candle);
    for (const interval of intervalSchema.options) {
      const response = {
        symbol: "BTCUSDT",
        interval,
        data: [candle],
        meta: {
          provider: "Binance public market data",
          quoteCurrency: "USDT",
          fetchedAt: new Date(0).toISOString(),
          sourceTime: new Date(0).toISOString(),
          stale: false,
        },
      };
      expect(candlesResponseSchema.parse(response)).toEqual(response);
    }
  });
});
