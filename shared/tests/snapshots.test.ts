import { describe, expect, it } from "vitest";
import { portfolioSnapshotsSchema } from "../snapshots.js";
import { forecastSchema } from "../forecasts.js";
import { snapshotFixture } from "./snapshot-fixtures.js";

describe("historical portfolio snapshot contract", () => {
  it("requires an explicit historical identity and preserves original timestamps", () => {
    const fixture = snapshotFixture();
    expect(portfolioSnapshotsSchema.parse(fixture)).toEqual(fixture);
    expect(forecastSchema.safeParse(fixture).success).toBe(false);
    expect(
      portfolioSnapshotsSchema.safeParse({ ...fixture, availability: "fresh" })
        .success,
    ).toBe(false);
    expect(
      portfolioSnapshotsSchema.safeParse({
        ...fixture,
        modelManifestSha256: "",
      }).success,
    ).toBe(false);
  });
});
