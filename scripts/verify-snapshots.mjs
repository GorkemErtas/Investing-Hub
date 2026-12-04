import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { forecastPublicationSchema } from "@investing-hub/shared/forecasts";
import { objectivePublicationSchema } from "@investing-hub/shared/objectives";
import { predictionPublicationSchema } from "@investing-hub/shared/predictions";
const sha = (raw) => createHash("sha256").update(raw).digest("hex");
const schemas = [
  forecastPublicationSchema,
  objectivePublicationSchema,
  predictionPublicationSchema,
];
if (process.argv.length !== 5)
  throw Error("Provide minute, objective and daily envelope file paths");
process.argv.slice(2).forEach((path, index) => {
  const envelope = JSON.parse(readFileSync(path, "utf8"));
  if (
    typeof envelope.payload !== "string" ||
    sha(envelope.payload) !== envelope.sha256
  )
    throw Error("Publication envelope checksum");
  const parsed = schemas[index].parse(JSON.parse(envelope.payload));
  if (Date.parse(parsed.generatedAt) > Date.now())
    throw Error("Future publication");
});
console.log("All three original publication schemas and checksums passed");
