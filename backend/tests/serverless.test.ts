import { describe, expect, it, vi } from "vitest";
import { ListObjectsV2Command, S3Client } from "@aws-sdk/client-s3";
import { Readable } from "node:stream";
import type { APIGatewayProxyEventV2, Context } from "aws-lambda";
import type { ObjectStore } from "../src/serverless/objects";
import { createS3Objects } from "../src/serverless/objects";
import { createLambdaAdapter } from "../src/serverless/adapter";
import { createPublicationLoader, hash } from "../src/serverless/publications";
import { S3RateLimitStore } from "../src/serverless/rateLimit";
import { createSnapshotReader } from "../src/serverless/snapshots";
import { snapshotFixture } from "../../shared/tests/snapshot-fixtures";
import { createApp } from "../src/app";
import { parseConfig } from "../src/config";
import {
  forecastPublicationSchema,
  forecastHorizonSchema,
} from "@investing-hub/shared/forecasts";
import { predictionPublicationSchema } from "@investing-hub/shared/predictions";
import { objectivePublicationSchema } from "@investing-hub/shared/objectives";
import { assets } from "@investing-hub/shared/contracts";
import { forecastFixture } from "../../shared/tests/forecasts-fixtures";
import { predictionFixture } from "../../shared/tests/predictions-fixtures";
import {
  objectiveFixture,
  objectiveTestNow,
} from "../../shared/tests/objective-fixtures";
import {
  createForecastReader,
  unavailableForecast,
} from "../src/predictions/forecasts";
import {
  createObjectiveReader,
  unavailableObjectives,
} from "../src/predictions/objectives";
import { createPredictionReader } from "../src/predictions/service";

class MemoryObjects implements ObjectStore {
  values = new Map<string, { bytes: Buffer; etag: string }>();
  serial = 0;
  async get(key: string, limit: number) {
    const value = this.values.get(key);
    if (value && value.bytes.length > limit) throw Error("Oversized object");
    return value;
  }
  async put(key: string, bytes: Buffer, etag?: string) {
    if (this.values.get(key)?.etag !== etag) return false;
    this.values.set(key, { bytes, etag: String(++this.serial) });
    return true;
  }
  save(key: string, value: unknown) {
    this.values.set(key, {
      bytes: Buffer.from(JSON.stringify(value)),
      etag: String(++this.serial),
    });
  }
}
const config = parseConfig({
  NODE_ENV: "test",
  TRUST_EDGE_PROXY: "true",
  CORS_ORIGINS: "https://demo.example",
});
const pin = "a".repeat(64);
function publish(
  objects: MemoryObjects,
  kind: "minute" | "daily",
  name: string,
  publication: unknown,
) {
  const payload = JSON.stringify(publication);
  const key = `publications/${kind}/generations/abc/${name}.json`;
  objects.save(key, { payload, sha256: hash(payload) });
  objects.save(`publications/${kind}/current.json`, {
    generation: {
      modelManifestSha256: pin,
      publications: {
        [name]: { key, sha256: hash(objects.values.get(key)!.bytes) },
      },
      ...(kind === "daily"
        ? {
            registry: { size: 42, mtimeNs: "123" },
            state: {
              key: "publications/daily/generations/abc/state.sqlite3",
              sha256: pin,
            },
          }
        : {}),
    },
  });
  return key;
}
function event(
  path: string,
  sourceIp = "198.51.100.1",
  headers = {},
): APIGatewayProxyEventV2 {
  const [rawPath, rawQueryString = ""] = path.split("?");
  return {
    version: "2.0",
    routeKey: "ANY /{proxy+}",
    rawPath,
    rawQueryString,
    headers,
    queryStringParameters: Object.fromEntries(
      new URLSearchParams(rawQueryString),
    ),
    requestContext: {
      accountId: "123456789012",
      apiId: "test",
      domainName: "test.execute-api.eu-north-1.amazonaws.com",
      domainPrefix: "test",
      http: {
        method: "GET",
        path: rawPath,
        protocol: "HTTP/1.1",
        sourceIp,
        userAgent: "tests",
      },
      requestId: "test",
      routeKey: "ANY /{proxy+}",
      stage: "$default",
      time: "",
      timeEpoch: Date.now(),
    },
    isBase64Encoded: false,
  };
}
const context = () => ({ callbackWaitsForEmptyEventLoop: true }) as Context;

describe("Lambda HTTP API contracts", () => {
  function seedSnapshots(objects: MemoryObjects) {
    const snapshot = snapshotFixture();
    publish(objects, "minute", "forecasts-v2", snapshot.recordedMinute);
    const first = JSON.parse(
      objects.values.get("publications/minute/current.json")!.bytes.toString(),
    );
    publish(
      objects,
      "minute",
      "objective-forecasts",
      snapshot.recordedObjectives,
    );
    const second = JSON.parse(
      objects.values.get("publications/minute/current.json")!.bytes.toString(),
    );
    second.generation.publications = {
      ...first.generation.publications,
      ...second.generation.publications,
    };
    objects.save("publications/minute/current.json", second);
    publish(objects, "daily", "predictions", snapshot.recordedDaily);
    return snapshot;
  }

  it("serves expired examples only through the historical contract; live readers still reject them", async () => {
    const objects = new MemoryObjects();
    const original = seedSnapshots(objects);
    const now = objectiveTestNow + 3 * 86400000;
    const snapshots = createSnapshotReader(objects, pin, () => now);
    expect(await snapshots()).toEqual(original);
    const live = createForecastReader(
      config,
      () => now,
      createPublicationLoader(
        objects,
        "minute",
        "forecasts-v2",
        forecastPublicationSchema,
        pin,
      ),
    );
    expect(await live.read("BTCUSDT", "1m")).toMatchObject({
      status: "unavailable",
      stale: true,
      predictedPrice: null,
    });
    const daily = createPredictionReader(
      config,
      () => now,
      createPublicationLoader(
        objects,
        "daily",
        "predictions",
        predictionPublicationSchema,
        pin,
      ),
    );
    expect(await daily.read("BTCUSDT")).toMatchObject({
      status: "unavailable",
      predictedValue: null,
    });
    const invoke = createLambdaAdapter(
      createApp(config, undefined, undefined, undefined, undefined, undefined, {
        snapshots,
      }),
    );
    const response = await invoke(event("/api/demo/snapshots"), context());
    expect(response.statusCode).toBe(200);
    expect(JSON.parse(response.body)).toEqual(original);
    expect(
      (await invoke(event("/api/demo/snapshots?refresh=true"), context()))
        .statusCode,
    ).toBe(400);
    expect(
      (await invoke(event("/api/demo/refresh"), context())).statusCode,
    ).toBe(404);
  });

  it("captures one minute head for both historical formats during a concurrent refresh", async () => {
    const objects = new MemoryObjects();
    const expected = seedSnapshots(objects);
    const get = objects.get.bind(objects);
    let heads = 0;
    vi.spyOn(objects, "get").mockImplementation(async (key, limit) => {
      if (key === "publications/minute/current.json") heads++;
      if (key.endsWith("forecasts-v2.json")) {
        const changed = JSON.parse(
          objects.values
            .get("publications/minute/current.json")!
            .bytes.toString(),
        );
        changed.generation.modelManifestSha256 = "b".repeat(64);
        objects.save("publications/minute/current.json", changed);
      }
      return get(key, limit);
    });
    const snapshots = createSnapshotReader(
      objects,
      pin,
      () => objectiveTestNow + 86400000,
    );
    expect(await snapshots()).toEqual(expected);
    expect(heads).toBe(1);
    await expect(snapshots()).rejects.toThrow("Unpinned");
  });

  it("rejects future or corrupt archives and reports a sanitized unavailable response", async () => {
    const objects = new MemoryObjects();
    seedSnapshots(objects);
    await expect(
      createSnapshotReader(objects, pin, () => objectiveTestNow - 1)(),
    ).rejects.toThrow("Future");
    objects.values.delete(
      "publications/minute/generations/abc/objective-forecasts.json",
    );
    const snapshots = createSnapshotReader(
      objects,
      pin,
      () => objectiveTestNow + 86400000,
    );
    const invoke = createLambdaAdapter(
      createApp(config, undefined, undefined, undefined, undefined, undefined, {
        snapshots,
      }),
    );
    const response = await invoke(event("/api/demo/snapshots"), context());
    expect(response.statusCode).toBe(503);
    expect(JSON.parse(response.body).error.code).toBe("SNAPSHOT_UNAVAILABLE");
    expect(response.body).not.toContain("checksum");
  });
  it("uses gateway IPv6 subnet identity across instances and rejects invalid source IPs", async () => {
    const objects = new MemoryObjects();
    const invoke = createLambdaAdapter(
      createApp(config, undefined, undefined, undefined, undefined, undefined, {
        rateLimitStore: new S3RateLimitStore(objects),
      }),
    );
    for (const ip of ["2001:db8:1234:5600::1", "2001:db8:1234:56ff::2"]) {
      expect(
        (
          await invoke(
            event("/api/capabilities", ip, {
              "X-Real-Ip": "192.0.2.1",
              "X-Forwarded-For": "192.0.2.2",
            }),
            context(),
          )
        ).statusCode,
      ).toBe(200);
    }
    expect(objects.values.size).toBe(1);
    expect(
      (
        await invoke(
          event("/api/capabilities", "2001:db8:1234:5700::1"),
          context(),
        )
      ).statusCode,
    ).toBe(200);
    expect(objects.values.size).toBe(2);
    expect(() =>
      invoke(event("/api/capabilities", "not-an-ip"), context()),
    ).toThrow();
  });

  it("fails closed on distributed-limit storage outages without calling market providers", async () => {
    const objects = new MemoryObjects();
    objects.get = async () => {
      throw Error("simulated S3 outage");
    };
    const market = { markets: vi.fn(), candles: vi.fn() };
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
    try {
      const invoke = createLambdaAdapter(
        createApp(config, market, undefined, undefined, undefined, undefined, {
          rateLimitStore: new S3RateLimitStore(objects),
        }),
      );
      const result = await invoke(event("/api/markets"), context());
      expect(result.statusCode).toBe(500);
      expect(JSON.parse(result.body).error.code).toBe("INTERNAL_ERROR");
      expect(result.body).not.toContain("S3 outage");
      expect(market.markets).not.toHaveBeenCalled();
      expect((await invoke(event("/api/health"), context())).statusCode).toBe(
        200,
      );
    } finally {
      log.mockRestore();
    }
  });
  it("preserves routes, errors, CORS, headers, readiness and guest capabilities", async () => {
    const market = {
      markets: vi.fn(async () => ({ data: [] })),
      candles: vi.fn(),
    };
    const invoke = createLambdaAdapter(
      createApp(config, market, undefined, undefined, undefined, undefined, {
        rateLimitStore: new S3RateLimitStore(new MemoryObjects()),
        ready: async () => false,
      }),
    );
    const health = await invoke(
      event("/api/health", undefined, { origin: "https://demo.example" }),
      context(),
    );
    expect(health).toMatchObject({
      statusCode: 200,
      headers: {
        "x-content-type-options": "nosniff",
        "access-control-allow-origin": "https://demo.example",
      },
    });
    expect(JSON.parse(health.body)).toEqual({
      status: "ok",
      mode: "guest-demo",
    });
    for (const [path, status] of [
      ["/api/capabilities", 200],
      ["/api/candles/INVALID", 400],
      ["/api/auth/login", 503],
      ["/api/ready", 503],
      ["/missing", 404],
    ] as const)
      expect((await invoke(event(path), context())).statusCode).toBe(status);
    expect(
      (
        await invoke(
          event("/api/health", undefined, { origin: "https://evil.example" }),
          context(),
        )
      ).statusCode,
    ).toBe(403);
    const preflight = {
      ...event("/api/markets", undefined, {
        origin: "https://demo.example",
        "access-control-request-method": "GET",
      }),
    };
    preflight.requestContext.http.method = "OPTIONS";
    expect((await invoke(preflight, context())).statusCode).toBe(204);
    const malformed = event("/api/auth/login", undefined, {
      "content-type": "application/json",
    });
    malformed.requestContext.http.method = "POST";
    malformed.body = Buffer.from("{").toString("base64");
    malformed.isBase64Encoded = true;
    expect((await invoke(malformed, context())).statusCode).toBe(400);
    malformed.body = Buffer.from(
      JSON.stringify({ padding: "x".repeat(32768) }),
    ).toString("base64");
    expect((await invoke(malformed, context())).statusCode).toBe(413);
    expect(() =>
      invoke({ ...event("/api/health"), version: "1.0" }, context()),
    ).toThrow();
  });
  it("overwrites spoofed edge headers and shares request counts across adapters", async () => {
    const objects = new MemoryObjects();
    const adapters = [0, 1].map(() =>
      createLambdaAdapter(
        createApp(
          config,
          undefined,
          undefined,
          undefined,
          undefined,
          undefined,
          { rateLimitStore: new S3RateLimitStore(objects) },
        ),
      ),
    );
    for (let index = 0; index < 120; index++) {
      const response = await adapters[index % 2](
        event("/api/capabilities", undefined, {
          "X-Real-IP": `192.0.2.${index}`,
          "x-forwarded-for": `192.0.2.${index}`,
        }),
        context(),
      );
      expect(response.statusCode).toBe(200);
    }
    const denied = await adapters[0](event("/api/capabilities"), context());
    expect(denied.statusCode).toBe(429);
    expect(JSON.parse(denied.body).error.code).toBe("RATE_LIMITED");
    expect(
      (await adapters[1](event("/api/capabilities", "198.51.100.2"), context()))
        .statusCode,
    ).toBe(200);
  });
});

describe("S3 publication integrity and freshness", () => {
  it("rejects expired targets, stale inputs under fresh heads, and future publications in both formats", async () => {
    const generated = objectiveTestNow;
    for (const price of [true, false]) {
      for (const scenario of ["target", "source", "future"]) {
        const objects = new MemoryObjects();
        const now =
          generated +
          (scenario === "target" ? 60000 : scenario === "source" ? 90001 : 0);
        const publication = {
          version: price
            ? "forecast-publication-v2"
            : "objective-publication-v3",
          generatedAt: new Date(
            scenario === "source"
              ? now
              : scenario === "future"
                ? now + 1
                : generated,
          ).toISOString(),
          forecasts: assets.flatMap((a) =>
            forecastHorizonSchema.options.map((h) =>
              h === "1M"
                ? (price ? unavailableForecast : unavailableObjectives)(
                    a.symbol,
                    h,
                    generated,
                    "monthly_insufficient_independent_outcomes",
                  )
                : (price ? forecastFixture : objectiveFixture)(
                    a.symbol,
                    h,
                    generated,
                  ),
            ),
          ),
        };
        const name = price ? "forecasts-v2" : "objective-forecasts";
        publish(objects, "minute", name, publication);
        const reader = price
          ? createForecastReader(
              config,
              () => now,
              createPublicationLoader(
                objects,
                "minute",
                name,
                forecastPublicationSchema,
                pin,
              ),
            )
          : createObjectiveReader(
              config,
              () => now,
              createPublicationLoader(
                objects,
                "minute",
                name,
                objectivePublicationSchema,
                pin,
              ),
            );
        const result = await reader.read(
          "BTCUSDT",
          scenario === "target" ? "1m" : "1h",
        );
        expect(result).toMatchObject(
          price
            ? { status: "unavailable", predictedPrice: null }
            : {
                direction: { status: "unavailable", probabilities: null },
                volatility: { status: "unavailable", expectedVolatility: null },
              },
        );
        expect(result.stale).toBe(true);
      }
    }
  });
  it("uses SDK preconditions and bounded streams, and fails closed on access denial", async () => {
    const send = vi.spyOn(S3Client.prototype, "send");
    const store = createS3Objects("offline-test-bucket");
    try {
      send.mockResolvedValueOnce({
        ETag: '"one"',
        ContentLength: 2,
        Body: Readable.from([Buffer.from("{}")]),
      });
      expect((await store.get("state.json", 2))?.bytes.toString()).toBe("{}");
      send.mockResolvedValueOnce({ ETag: '"two"' });
      expect(await store.put("state.json", Buffer.from("{}"))).toBe(true);
      expect(send.mock.calls[1][0].input).toMatchObject({ IfNoneMatch: "*" });
      send.mockRejectedValueOnce({ $metadata: { httpStatusCode: 412 } });
      expect(await store.put("state.json", Buffer.from("{}"), '"one"')).toBe(
        false,
      );
      expect(send.mock.calls[2][0].input).toMatchObject({ IfMatch: '"one"' });
      send.mockResolvedValueOnce({
        ETag: '"one"',
        ContentLength: 3,
        Body: Readable.from([Buffer.from("bad")]),
      });
      await expect(store.get("state.json", 2)).rejects.toThrow("size");
      send.mockRejectedValueOnce({ name: "NoSuchKey" });
      expect(await store.get("missing.json", 2)).toBeUndefined();
      send.mockRejectedValueOnce({ name: "AccessDenied" });
      send.mockResolvedValueOnce({
        KeyCount: 1,
        Contents: [{ Key: "state.json" }],
      });
      await expect(store.get("state.json", 2)).rejects.toMatchObject({
        name: "AccessDenied",
      });
    } finally {
      send.mockRestore();
    }
  });
  it("uses one exact-prefix probe for missing-key 403s without weakening denied reads", async () => {
    const send = vi.spyOn(S3Client.prototype, "send");
    const store = createS3Objects("offline-test-bucket");
    const key = "limits/public/client.json";
    const denied = { name: "AccessDenied", $metadata: { httpStatusCode: 403 } };
    try {
      for (const response of [
        { KeyCount: 0 },
        { KeyCount: 1, Contents: [{ Key: key + ".backup" }] },
      ]) {
        send.mockRejectedValueOnce(denied).mockResolvedValueOnce(response);
        expect(await store.get(key, 1024)).toBeUndefined();
        const [command, options] = send.mock.calls.at(-1)!;
        expect(command).toBeInstanceOf(ListObjectsV2Command);
        expect(command.input).toEqual({
          Bucket: "offline-test-bucket",
          Prefix: key,
          MaxKeys: 1,
        });
        expect(options).toMatchObject({ abortSignal: expect.any(AbortSignal) });
      }
      for (const response of [
        { KeyCount: 1, Contents: [{ Key: key }] },
        { KeyCount: 0, IsTruncated: true },
        {},
        { KeyCount: 1, Contents: [{ Key: "outside/prefix" }] },
      ]) {
        send.mockRejectedValueOnce(denied).mockResolvedValueOnce(response);
        await expect(store.get(key, 1024)).rejects.toBe(denied);
      }
      for (const failure of [denied, Error("List unavailable")]) {
        send.mockRejectedValueOnce(denied).mockRejectedValueOnce(failure);
        await expect(store.get(key, 1024)).rejects.toBe(failure);
      }
      const before = send.mock.calls.length;
      send.mockRejectedValueOnce(Error("Get unavailable"));
      await expect(store.get(key, 1024)).rejects.toThrow("Get unavailable");
      expect(send.mock.calls.length).toBe(before + 1);
    } finally {
      send.mockRestore();
    }
  });
  it("rejects corrupt objects, wrong pins, path escapes, oversize and missing publications", async () => {
    const objects = new MemoryObjects();
    const load = createPublicationLoader(
      objects,
      "minute",
      "forecasts-v2",
      forecastPublicationSchema,
      pin,
    );
    await expect(load()).rejects.toMatchObject({ code: "ENOENT" });
    const now = objectiveTestNow;
    const publication = {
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
    };
    const key = publish(objects, "minute", "forecasts-v2", publication);
    expect(await load()).toEqual(publication);
    await expect(
      createPublicationLoader(
        objects,
        "minute",
        "forecasts-v2",
        forecastPublicationSchema,
        "b".repeat(64),
      )(),
    ).rejects.toThrow("Unpinned");
    objects.save(key, { payload: "{}", sha256: pin });
    await expect(load()).rejects.toThrow("checksum");
    const head = JSON.parse(
      objects.values.get("publications/minute/current.json")!.bytes.toString(),
    );
    head.generation.publications["forecasts-v2"].key = "models/private";
    objects.save("publications/minute/current.json", head);
    await expect(load()).rejects.toThrow("reference");
    objects.values.set("publications/minute/current.json", {
      bytes: Buffer.alloc(16385),
      etag: "x",
    });
    await expect(load()).rejects.toThrow("Oversized");
  });
  it("expires both minute formats at 90 seconds and keeps monthly unavailable", async () => {
    const objects = new MemoryObjects();
    let now = objectiveTestNow;
    for (const kind of ["price", "objectives"]) {
      const isPrice = kind === "price";
      const value = {
        version: isPrice
          ? "forecast-publication-v2"
          : "objective-publication-v3",
        generatedAt: new Date(now).toISOString(),
        forecasts: assets.flatMap((a) =>
          forecastHorizonSchema.options.map((h) =>
            h === "1M"
              ? (isPrice ? unavailableForecast : unavailableObjectives)(
                  a.symbol,
                  h,
                  now,
                  "monthly_insufficient_independent_outcomes",
                )
              : (isPrice ? forecastFixture : objectiveFixture)(
                  a.symbol,
                  h,
                  now,
                ),
          ),
        ),
      };
      publish(
        objects,
        "minute",
        isPrice ? "forecasts-v2" : "objective-forecasts",
        value,
      );
      const reader = isPrice
        ? createForecastReader(
            config,
            () => now,
            createPublicationLoader(
              objects,
              "minute",
              "forecasts-v2",
              forecastPublicationSchema,
              pin,
            ),
          )
        : createObjectiveReader(
            config,
            () => now,
            createPublicationLoader(
              objects,
              "minute",
              "objective-forecasts",
              objectivePublicationSchema,
              pin,
            ),
          );
      expect((await reader.read("BTCUSDT", "15m")).stale).toBe(false);
      now += 90001;
      expect(await reader.read("BTCUSDT", "15m")).toMatchObject(
        isPrice
          ? { stale: true, reason: "forecast_publication_expired" }
          : {
              stale: true,
              direction: { reason: "objective_publication_expired" },
            },
      );
      expect(await reader.read("BTCUSDT", "1M")).toMatchObject(
        isPrice
          ? { reason: "monthly_insufficient_independent_outcomes" }
          : {
              direction: {
                reason: "monthly_insufficient_independent_outcomes",
              },
            },
      );
    }
  });
  it("binds daily registry state and applies the original daily expiry policy", async () => {
    const objects = new MemoryObjects();
    let now = objectiveTestNow;
    const value = {
      version: "price-predictions-v1",
      generatedAt: new Date(now).toISOString(),
      registry: { size: 42, mtimeNs: "123" },
      forecasts: assets.map((a) => predictionFixture(a.symbol, now)),
    };
    publish(objects, "daily", "predictions", value);
    const load = createPublicationLoader(
      objects,
      "daily",
      "predictions",
      predictionPublicationSchema,
      pin,
    );
    const reader = createPredictionReader(config, () => now, load);
    expect((await reader.read("BTCUSDT")).status).toBe("experimental");
    now += 86400001;
    expect((await reader.read("BTCUSDT")).reason).toBe(
      "prediction_publication_expired",
    );
    publish(objects, "daily", "predictions", {
      ...value,
      registry: { size: 43, mtimeNs: "123" },
    });
    await expect(load()).rejects.toThrow("binding mismatch");
  });
  it("does not lose distributed increments and resets only after the window", async () => {
    const objects = new MemoryObjects();
    let now = 1000;
    const a = new S3RateLimitStore(objects, () => now),
      b = new S3RateLimitStore(objects, () => now);
    expect(
      (await Promise.all([a.increment("ip"), b.increment("ip")]))
        .map((v) => v.totalHits)
        .sort(),
    ).toEqual([1, 2]);
    now += 60000;
    expect((await b.increment("ip")).totalHits).toBe(1);
    objects.put = async () => false;
    await expect(a.increment("ip")).rejects.toMatchObject({ status: 503 });
  });
});
