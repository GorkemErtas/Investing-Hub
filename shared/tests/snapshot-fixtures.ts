import { assets } from "../contracts.js";
import { forecastHorizonSchema } from "../forecasts.js";
import { forecastFixture } from "./forecasts-fixtures.js";
import { objectiveFixture, objectiveTestNow } from "./objective-fixtures.js";
import { predictionFixture } from "./predictions-fixtures.js";
import type { PortfolioSnapshots } from "../snapshots.js";

export function snapshotFixture(now = objectiveTestNow): PortfolioSnapshots {
  const pairs = assets.flatMap((asset) =>
    forecastHorizonSchema.options.map((horizon) => ({
      symbol: asset.symbol,
      horizon,
    })),
  );
  return {
    version: "portfolio-snapshots-v1",
    availability: "historical_only",
    modelManifestSha256: "a".repeat(64),
    recordedMinute: {
      version: "forecast-publication-v2",
      generatedAt: new Date(now).toISOString(),
      forecasts: pairs.map(({ symbol, horizon }) =>
        horizon !== "1M"
          ? forecastFixture(symbol, horizon, now)
          : {
              version: "forecast-v2",
              symbol,
              horizon,
              status: "unavailable",
              reason: "monthly_insufficient_independent_outcomes",
              stale: false,
              generatedAt: new Date(now).toISOString(),
              marketUpdatedAt: null,
              sourceCandleTime: null,
              targetTime: null,
              referencePrice: null,
              predictedPrice: null,
              predictedLogReturn: null,
              modelVersion: null,
              algorithm: null,
              featureSchema: null,
              datasetFingerprint: null,
              evaluationMetrics: null,
            },
      ),
    },
    recordedObjectives: {
      version: "objective-publication-v3",
      generatedAt: new Date(now).toISOString(),
      forecasts: pairs.map(({ symbol, horizon }) =>
        horizon !== "1M"
          ? objectiveFixture(symbol, horizon, now)
          : {
              version: "forecast-objectives-v3",
              symbol,
              horizon,
              stale: false,
              generatedAt: new Date(now).toISOString(),
              marketUpdatedAt: null,
              sourceCandleTime: null,
              targetTime: null,
              expiresAt: null,
              direction: {
                status: "unavailable",
                reason: "monthly_insufficient_independent_outcomes",
                generatedAt: null,
                modelVersion: null,
                algorithm: null,
                evaluation: null,
                direction: null,
                probabilities: null,
                calibrated: false,
              },
              volatility: {
                status: "unavailable",
                reason: "monthly_insufficient_independent_outcomes",
                generatedAt: null,
                modelVersion: null,
                algorithm: null,
                evaluation: null,
                expectedVolatility: null,
                interval: null,
                riskCategory: null,
                units: "horizon_log_return_std",
              },
            },
      ),
    },
    recordedDaily: {
      version: "price-predictions-v1",
      generatedAt: new Date(now).toISOString(),
      registry: { size: 42, mtimeNs: "123" },
      forecasts: assets.map((a) => predictionFixture(a.symbol, now)),
    },
  };
}
