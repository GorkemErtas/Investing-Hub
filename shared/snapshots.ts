import { z } from "zod";
import { forecastPublicationSchema } from "./forecasts.js";
import { objectivePublicationSchema } from "./objectives.js";
import { predictionPublicationSchema } from "./predictions.js";

// A separate historical contract prevents archived numbers entering live readers.
// Original statuses/timestamps describe the recorded run, never current validity.
export const portfolioSnapshotsSchema = z.strictObject({
  version: z.literal("portfolio-snapshots-v1"),
  availability: z.literal("historical_only"),
  modelManifestSha256: z.string().regex(/^[a-f0-9]{64}$/),
  recordedMinute: forecastPublicationSchema,
  recordedObjectives: objectivePublicationSchema,
  recordedDaily: predictionPublicationSchema,
});
export type PortfolioSnapshots = z.infer<typeof portfolioSnapshotsSchema>;
