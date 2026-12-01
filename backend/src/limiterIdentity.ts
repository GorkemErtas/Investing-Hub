import type { Request } from "express";
import { ipKeyGenerator } from "express-rate-limit";
import { isIP } from "node:net";

// The configured edge must be the only public ingress when enabled. Both the
// public API and account limiter must use the same overwritten edge header.
export function limiterIdentity(trustEdgeProxy: boolean) {
  return trustEdgeProxy
    ? {
        keyGenerator(req: Request) {
          const edgeIP = req.get("X-Real-IP");
          return ipKeyGenerator(
            edgeIP && isIP(edgeIP)
              ? edgeIP
              : req.socket.remoteAddress || "unknown",
          );
        },
        validate: { xForwardedForHeader: false },
      }
    : {};
}
