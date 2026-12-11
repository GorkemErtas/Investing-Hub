import { createHash } from "node:crypto";
import { createServer, type ServerResponse } from "node:http";
import { afterEach, describe, expect, it, vi } from "vitest";
import request from "supertest";
import { assets } from "@investing-hub/shared/contracts";
import {
  forecastHorizonSchema,
  forecastPublicationSchema,
} from "@investing-hub/shared/forecasts";
import { predictionFixture } from "../../shared/tests/predictions-fixtures";
import { forecastFixture } from "../../shared/tests/forecasts-fixtures";
import {
  objectiveFixture,
  objectiveTestNow,
} from "../../shared/tests/objective-fixtures";
import {
  createForecastProvider,
  createHttpPublicationLoader,
} from "../src/predictions/provider";
import { unavailableForecast } from "../src/predictions/forecasts";
import { unavailableObjectives } from "../src/predictions/objectives";
import { parseConfig } from "../src/config";
import { createApp } from "../src/app";

const token = "synthetic-internal-test-token-123456789";
const cleanup: (() => Promise<void>)[] = [];
afterEach(async () => {
  vi.restoreAllMocks();
  for (const close of cleanup.splice(0)) await close();
});
function envelope(value: unknown) {
  const payload = JSON.stringify(value);
  return JSON.stringify({
    payload,
    sha256: createHash("sha256").update(payload).digest("hex"),
  });
}
function fixtures(now = objectiveTestNow) {
  return {
    daily: {
      version: "price-predictions-v1",
      generatedAt: new Date(now).toISOString(),
      registry: { size: 1, mtimeNs: "1" },
      forecasts: assets.map((a) => predictionFixture(a.symbol, now)),
    },
    prices: {
      version: "forecast-publication-v2",
      generatedAt: new Date(now).toISOString(),
      forecasts: assets.flatMap((a) =>
        forecastHorizonSchema.options.map((h) =>
          h === "1M"
            ? unavailableForecast(
                a.symbol,
                h,
                now,
                "monthly_insufficient_independent_outcomes",
              )
            : forecastFixture(a.symbol, h, now),
        ),
      ),
    },
    objectives: {
      version: "objective-publication-v3",
      generatedAt: new Date(now).toISOString(),
      forecasts: assets.flatMap((a) =>
        forecastHorizonSchema.options.map((h) =>
          h === "1M"
            ? unavailableObjectives(
                a.symbol,
                h,
                now,
                "monthly_insufficient_independent_outcomes",
              )
            : objectiveFixture(a.symbol, h, now),
        ),
      ),
    },
  };
}
async function service(
  respond: (res: ServerResponse, name: string) => void,
  timeout = 1500,
) {
  const calls: string[] = [];
  const server = createServer((req, res) => {
    expect(req.headers.authorization).toBe(`Bearer ${token}`);
    calls.push(req.url!);
    respond(res, req.url!.split("/").at(-1)!);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  cleanup.push(
    () =>
      new Promise<void>((resolve) => {
        server.closeAllConnections();
        server.close(() => resolve());
      }),
  );
  const address = server.address() as { port: number };
  const config = parseConfig({
    NODE_ENV: "test",
    FORECAST_PROVIDER: "http",
    ML_INTERNAL_URL: `http://127.0.0.1:${address.port}`,
    ML_INTERNAL_TOKEN: token,
    ML_TIMEOUT_MS: String(timeout),
    ML_DATABASE_PATH: "/no/backend/volume.sqlite3",
  });
  return { config, calls };
}

describe("Railway forecast provider", () => {
  it("serves every existing forecast contract over authenticated HTTP without a backend disk", async () => {
    const publications = fixtures();
    const { config, calls } = await service((res, name) =>
      res.end(envelope(publications[name as keyof typeof publications])),
    );
    let now = objectiveTestNow;
    const provider = createForecastProvider(config, () => now);
    const daily = await Promise.all(
      assets.map((a) => provider.predictions.read(a.symbol)),
    );
    expect(daily).toEqual(publications.daily.forecasts);
    expect(calls).toHaveLength(1);
    const app = createApp(
      config,
      undefined,
      undefined,
      provider.predictions,
      provider.forecasts,
      provider.objectives,
    );
    for (const asset of assets) {
      for (const h of forecastHorizonSchema.options) {
        expect(
          (
            await request(app).get(
              `/api/v2/forecasts/${asset.symbol}?horizon=${h}`,
            )
          ).body,
        ).toEqual(
          publications.prices.forecasts.find(
            (f) => f.symbol === asset.symbol && f.horizon === h,
          ),
        );
        expect(
          (
            await request(app).get(
              `/api/v3/forecasts/${asset.symbol}?horizon=${h}`,
            )
          ).body,
        ).toEqual(
          publications.objectives.forecasts.find(
            (f) => f.symbol === asset.symbol && f.horizon === h,
          ),
        );
      }
    }
    expect(
      (await request(app).get("/api/v2/forecasts/BTCUSDT?horizon=5m")).status,
    ).toBe(400);
    now += 60000;
    expect(await provider.forecasts.read("BTCUSDT", "1m")).toMatchObject({
      status: "unavailable",
      stale: true,
      predictedPrice: null,
    });
    expect(
      (await provider.objectives.read("BTCUSDT", "1m")).direction.probabilities,
    ).toBeNull();
    now += 30001;
    expect((await provider.forecasts.read("BTCUSDT", "15m")).reason).toBe(
      "forecast_publication_expired",
    );
    expect(
      (await provider.objectives.read("BTCUSDT", "15m")).direction.reason,
    ).toBe("objective_publication_expired");
    now += 86400000;
    expect((await provider.predictions.read("BTCUSDT")).reason).toBe(
      "prediction_publication_expired",
    );
  });

  it.each([
    "offline",
    "timeout",
    "slow-body",
    "checksum",
    "schema",
    "oversize",
    "redirect",
    "missing",
  ])(
    "fails closed for %s while markets and capabilities stay available",
    async (failure) => {
      const { config, calls } = await service((res) => {
        if (failure === "timeout") return;
        if (failure === "slow-body") {
          res.writeHead(200);
          res.write("{");
          return;
        }
        if (failure === "redirect") {
          res.writeHead(302, { Location: "http://example.invalid/" });
          res.end();
          return;
        }
        if (failure === "missing" || failure === "offline") {
          res.writeHead(failure === "missing" ? 404 : 503);
          res.end();
          return;
        }
        res.end(
          failure === "checksum"
            ? '{"payload":"{}","sha256":"bad"}'
            : failure === "schema"
              ? envelope({})
              : "x".repeat(2 * 1024 * 1024 + 1),
        );
      }, 100);
      const provider = createForecastProvider(config);
      const begin = performance.now();
      const first = await provider.forecasts.read("BTCUSDT", "15m");
      expect(first.status).toBe("unavailable");
      expect(performance.now() - begin).toBeLessThan(2000);
      expect((await provider.forecasts.read("BTCUSDT", "15m")).reason).toBe(
        first.reason,
      );
      expect(calls).toHaveLength(1); // bounded backoff, no stale success fallback
      const market = {
        markets: vi.fn().mockResolvedValue([{ symbol: "BTCUSDT" }]),
        candles: vi.fn(),
      };
      const app = createApp(
        config,
        market,
        undefined,
        provider.predictions,
        provider.forecasts,
        provider.objectives,
      );
      expect((await request(app).get("/api/health")).status).toBe(200);
      expect((await request(app).get("/api/markets")).body).toEqual([
        { symbol: "BTCUSDT" },
      ]);
      expect((await request(app).get("/api/capabilities")).body.accounts).toBe(
        false,
      );
      expect(
        (await request(app).get("/api/predictions/BTCUSDT")).body
          .predictedValue,
      ).toBeNull();
      expect(
        (await provider.objectives.read("BTCUSDT", "15m")).direction.status,
      ).toBe("unavailable");
    },
  );

  it("does not reuse a prior success after the ML service fails", async () => {
    let healthy = true;
    const { config } = await service((res) => {
      if (!healthy) res.statusCode = 503;
      res.end(envelope(fixtures().prices));
    });
    const load = createHttpPublicationLoader(
      config,
      "prices",
      forecastPublicationSchema,
    );
    await expect(load()).resolves.toHaveProperty(
      "version",
      "forecast-publication-v2",
    );
    healthy = false;
    await expect(load()).rejects.toThrow();
  });

  it("requires explicit HTTP configuration while preserving the filesystem default", () => {
    expect(parseConfig({}).FORECAST_PROVIDER).toBe("filesystem");
    for (const changes of [
      { ML_INTERNAL_URL: "https://example.com/path" },
      { ML_INTERNAL_TOKEN: "short" },
      { ML_TIMEOUT_MS: "0" },
    ])
      expect(() =>
        parseConfig({
          FORECAST_PROVIDER: "http",
          ML_INTERNAL_URL: "http://ml.railway.internal:8080",
          ML_INTERNAL_TOKEN: token,
          ...changes,
        }),
      ).toThrow();
  });
});
