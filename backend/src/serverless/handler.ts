import { z } from "zod";
import { forecastPublicationSchema } from "@investing-hub/shared/forecasts";
import { objectivePublicationSchema } from "@investing-hub/shared/objectives";
import { predictionPublicationSchema } from "@investing-hub/shared/predictions";
import { createApp } from "../app.js";
import { parseConfig } from "../config.js";
import { createPredictionReader } from "../predictions/service.js";
import { createForecastReader } from "../predictions/forecasts.js";
import { createObjectiveReader } from "../predictions/objectives.js";
import { createS3Objects } from "./objects.js";
import { createPublicationLoader } from "./publications.js";
import { S3RateLimitStore } from "./rateLimit.js";
import { createLambdaAdapter } from "./adapter.js";
import { createSnapshotReader } from "./snapshots.js";

const config = parseConfig({
  ...process.env,
  TRUST_EDGE_PROXY: "true",
  TRUST_RAILWAY_PROXY: "false",
});
if (
  config.MONGO_URI ||
  config.PRICE_ALERTS_ENABLED === "true" ||
  config.WEB_DIST_PATH
)
  throw Error(
    "This entry point requires the guest static-frontend configuration",
  );
const bucket = z.string().min(3).parse(process.env.PUBLICATION_BUCKET);
const pin = z
  .string()
  .regex(/^[a-f0-9]{64}$/)
  .parse(process.env.MODEL_MANIFEST_SHA256);
const objects = createS3Objects(bucket);
const daily = createPublicationLoader(
  objects,
  "daily",
  "predictions",
  predictionPublicationSchema,
  pin,
);
const minute = createPublicationLoader(
  objects,
  "minute",
  "forecasts-v2",
  forecastPublicationSchema,
  pin,
);
const objectives = createPublicationLoader(
  objects,
  "minute",
  "objective-forecasts",
  objectivePublicationSchema,
  pin,
);
const snapshots = createSnapshotReader(objects, pin);
const portfolioDemo = process.env.PORTFOLIO_DEMO === "true";
export const handler = createLambdaAdapter(
  createApp(
    config,
    undefined,
    undefined,
    createPredictionReader(config, Date.now, daily),
    createForecastReader(config, Date.now, minute),
    createObjectiveReader(config, Date.now, objectives),
    {
      rateLimitStore: new S3RateLimitStore(objects),
      ...(portfolioDemo ? { snapshots } : {}),
      ready: async () => {
        if (portfolioDemo) {
          await snapshots();
          return true;
        }
        const values = await Promise.all([daily(), minute(), objectives()]);
        return values.every((p, index) => {
          const age = Date.now() - Date.parse(p.generatedAt);
          return age >= 0 && age <= (index === 0 ? 86400000 : 90000);
        });
      },
    },
  ),
);
