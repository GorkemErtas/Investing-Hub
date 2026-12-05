import { createHash } from "node:crypto";
import { z } from "zod";
import type { ObjectStore } from "./objects.js";

const sha = z.string().regex(/^[a-f0-9]{64}$/);
const reference = z.object({ key: z.string(), sha256: sha });
const generationSchema = z.object({
  modelManifestSha256: sha,
  publications: z.record(z.string(), reference),
  registry: z
    .object({
      size: z.number().int().nonnegative(),
      mtimeNs: z.string().regex(/^\d+$/),
    })
    .optional(),
  state: reference.optional(),
});
export const hash = (bytes: Buffer | string) =>
  createHash("sha256").update(bytes).digest("hex");

export function createPublicationLoader<T>(
  objects: ObjectStore,
  kind: "minute" | "daily",
  name: string,
  schema: z.ZodType<T>,
  modelManifestSha256: string,
) {
  sha.parse(modelManifestSha256);
  return async (capturedHead?: { bytes: Buffer; etag: string }) => {
    const head =
      capturedHead ??
      (await objects.get(`publications/${kind}/current.json`, 16384));
    if (!head)
      throw Object.assign(Error("Missing publication"), { code: "ENOENT" });
    const generation = generationSchema.parse(
      JSON.parse(head.bytes.toString()).generation,
    );
    if (generation.modelManifestSha256 !== modelManifestSha256)
      throw Error("Unpinned models");
    const ref = generation.publications[name];
    if (
      !ref ||
      !new RegExp(
        `^publications/${kind}/generations/[a-f0-9-]+/${name}\\.json$`,
      ).test(ref.key)
    )
      throw Error("Invalid publication reference");
    const blob = await objects.get(ref.key, 2 * 1024 * 1024 + 1024);
    if (!blob || hash(blob.bytes) !== ref.sha256)
      throw Error("Publication object checksum");
    const env = z
      .object({ payload: z.string(), sha256: sha })
      .parse(JSON.parse(blob.bytes.toString()));
    if (
      Buffer.byteLength(env.payload) > 2 * 1024 * 1024 ||
      hash(env.payload) !== env.sha256
    )
      throw Error("Publication envelope checksum");
    const parsed = schema.parse(JSON.parse(env.payload));
    if (kind === "daily") {
      const registry = (
        parsed as { registry?: { size: number; mtimeNs: string } }
      ).registry;
      if (
        !generation.state ||
        !/^publications\/daily\/generations\/[a-f0-9-]+\/state\.sqlite3$/.test(
          generation.state.key,
        ) ||
        !registry ||
        registry.size !== generation.registry?.size ||
        registry.mtimeNs !== generation.registry?.mtimeNs
      )
        throw Error("Daily state binding mismatch");
    }
    return parsed;
  };
}
