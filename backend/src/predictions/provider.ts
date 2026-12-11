import { createHash } from "node:crypto";
import { performance } from "node:perf_hooks";
import type { z } from "zod";
import { predictionPublicationSchema } from "@investing-hub/shared/predictions";
import { forecastPublicationSchema } from "@investing-hub/shared/forecasts";
import { objectivePublicationSchema } from "@investing-hub/shared/objectives";
import type { Config } from "../config.js";
import { createPredictionReader, type PredictionReader } from "./service.js";
import { createForecastReader, type ForecastReader } from "./forecasts.js";
import { createObjectiveReader, type ObjectiveReader } from "./objectives.js";

export interface ForecastProvider {
  predictions: PredictionReader;
  forecasts: ForecastReader;
  objectives: ObjectiveReader;
}

// One in-flight request per publication, bounded bodies and a short failure backoff.
// Never retain a successful response across requests: ML rechecks its own disk.
export function createHttpPublicationLoader<T>(
  config: Config,
  name: string,
  schema: z.ZodType<T>,
) {
  let pending: Promise<T> | undefined;
  let retryAt = 0;
  let failure: unknown;
  return () => {
    if (pending) return pending;
    if (performance.now() < retryAt) return Promise.reject(failure);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), config.ML_TIMEOUT_MS);
    pending = (async () => {
      try {
        const response = await fetch(
          new URL(`/internal/publications/${name}`, config.ML_INTERNAL_URL),
          {
            headers: { Authorization: `Bearer ${config.ML_INTERNAL_TOKEN}` },
            signal: controller.signal,
            redirect: "error",
          },
        );
        if (!response.ok) {
          await response.body?.cancel();
          throw Object.assign(
            Error("ML publication unavailable"),
            response.status === 404 ? { code: "ENOENT" } : {},
          );
        }
        const reader = response.body!.getReader();
        const chunks: Uint8Array[] = [];
        let size = 0;
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          size += value.byteLength;
          if (size > 2 * 1024 * 1024) {
            controller.abort();
            throw Error("Oversized publication");
          }
          chunks.push(value);
        }
        const envelope = JSON.parse(Buffer.concat(chunks).toString("utf8"));
        if (
          typeof envelope.payload !== "string" ||
          createHash("sha256").update(envelope.payload).digest("hex") !==
            envelope.sha256
        )
          throw Error("Publication checksum");
        return schema.parse(JSON.parse(envelope.payload));
      } catch (error) {
        failure = error;
        retryAt = performance.now() + 1000;
        throw error;
      } finally {
        clearTimeout(timer);
        pending = undefined;
      }
    })();
    return pending;
  };
}

export function createForecastProvider(
  config: Config,
  now = Date.now,
): ForecastProvider {
  if (config.FORECAST_PROVIDER === "filesystem")
    return {
      predictions: createPredictionReader(config, now),
      forecasts: createForecastReader(config, now),
      objectives: createObjectiveReader(config, now),
    };
  return {
    predictions: createPredictionReader(
      config,
      now,
      createHttpPublicationLoader(config, "daily", predictionPublicationSchema),
    ),
    forecasts: createForecastReader(
      config,
      now,
      createHttpPublicationLoader(config, "prices", forecastPublicationSchema),
    ),
    objectives: createObjectiveReader(
      config,
      now,
      createHttpPublicationLoader(
        config,
        "objectives",
        objectivePublicationSchema,
      ),
    ),
  };
}
