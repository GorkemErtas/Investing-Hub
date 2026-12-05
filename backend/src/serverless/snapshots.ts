import { portfolioSnapshotsSchema } from "@investing-hub/shared/snapshots";
import type { PortfolioSnapshots } from "@investing-hub/shared/snapshots";
import { forecastPublicationSchema } from "@investing-hub/shared/forecasts";
import { objectivePublicationSchema } from "@investing-hub/shared/objectives";
import { predictionPublicationSchema } from "@investing-hub/shared/predictions";
import type { ObjectStore } from "./objects.js";
import { createPublicationLoader } from "./publications.js";

export function createSnapshotReader(
  objects: ObjectStore,
  pin: string,
  now = Date.now,
) {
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
  const daily = createPublicationLoader(
    objects,
    "daily",
    "predictions",
    predictionPublicationSchema,
    pin,
  );
  return async (): Promise<PortfolioSnapshots> => {
    // Both minute formats must use exactly one captured generation, even if a
    // refresh commits while this response is loading its immutable blobs.
    const head = await objects.get("publications/minute/current.json", 16384);
    if (!head) throw Error("Missing minute snapshot");
    const [recordedMinute, recordedObjectives, recordedDaily] =
      await Promise.all([minute(head), objectives(head), daily()]);
    for (const publication of [
      recordedMinute,
      recordedObjectives,
      recordedDaily,
    ])
      if (Date.parse(publication.generatedAt) > now())
        throw Error("Future snapshot publication");
    return portfolioSnapshotsSchema.parse({
      version: "portfolio-snapshots-v1",
      availability: "historical_only",
      modelManifestSha256: pin,
      recordedMinute,
      recordedObjectives,
      recordedDaily,
    });
  };
}
