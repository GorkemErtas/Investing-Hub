import { createHash } from "node:crypto";
import type { Store, Options } from "express-rate-limit";
import { AppError } from "../errors.js";
import type { ObjectStore } from "./objects.js";

// Per-client windows start on the first request, matching MemoryStore semantics.
// S3 CAS prevents lost increments across Lambda execution environments.
export class S3RateLimitStore implements Store {
  localKeys = false;
  prefix = "limits/public/";
  private windowMs = 60000;
  constructor(
    private objects: ObjectStore,
    private now = Date.now,
  ) {}
  init(options: Options) {
    this.windowMs = options.windowMs;
  }
  async increment(identity: string) {
    const deadline = performance.now() + 4000;
    const key =
      this.prefix +
      createHash("sha256").update(identity).digest("hex") +
      ".json";
    for (
      let attempt = 0;
      attempt < 8 && performance.now() < deadline;
      attempt++
    ) {
      const prior = await this.objects.get(key, 1024);
      const clock = this.now();
      const saved = prior ? JSON.parse(prior.bytes.toString()) : undefined;
      if (
        saved &&
        (!Number.isSafeInteger(saved.hits) ||
          saved.hits < 0 ||
          !Number.isSafeInteger(saved.reset))
      )
        throw Error("Invalid limiter state");
      const state =
        saved && saved.reset > clock
          ? { hits: saved.hits + 1, reset: saved.reset }
          : { hits: 1, reset: clock + this.windowMs };
      if (
        await this.objects.put(
          key,
          Buffer.from(JSON.stringify(state)),
          prior?.etag,
        )
      )
        return { totalHits: state.hits, resetTime: new Date(state.reset) };
    }
    throw new AppError(
      503,
      "RATE_LIMIT_UNAVAILABLE",
      "Request limits are temporarily unavailable.",
    );
  }
  // Neither operation is used: successful/failed requests are both counted and
  // there is no public reset endpoint. Refuse accidental weakening of the policy.
  decrement() {
    throw Error("Rate limit decrement is disabled");
  }
  resetKey() {
    throw Error("Rate limit reset is disabled");
  }
}
