import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { createRequire } from "node:module";
import mongoose from "mongoose";
import { describe, expect, it } from "vitest";

const require = createRequire(import.meta.url);

describe("patched dependency compatibility", () => {
  it("rejects internal query operators while preserving ordinary sanitized filters", () => {
    expect(() =>
      mongoose.sanitizeFilter({
        $_internalSchemaXor: [{ password: { $ne: null } }],
      }),
    ).toThrow("not allowed with sanitizeFilter");
    expect(
      mongoose.sanitizeFilter({
        $and: [{ email: "guest@example.test" }, { password: { $ne: null } }],
      }),
    ).toEqual({
      $and: [
        { email: "guest@example.test" },
        { password: { $eq: { $ne: null } } },
      ],
    });
  });

  it("keeps the existing Firebase WebSocket parent compatible with RFC 6455 text and binary messages", async () => {
    // Exercise the unchanged parent against its patched transitive driver,
    // without Firebase credentials or an external connection.
    const Faye = require("faye-websocket");
    const server = createServer();
    const peers = new Set<InstanceType<typeof Faye.Client>>();
    server.on("upgrade", (request, socket, head) => {
      const peer = new Faye(request, socket, head);
      peers.add(peer);
      peer.on("message", (event: { data: string | Buffer }) =>
        peer.send(event.data),
      );
      peer.on("close", () => peers.delete(peer));
    });
    await new Promise<void>((resolve) =>
      server.listen(0, "127.0.0.1", resolve),
    );
    const client = new Faye.Client(
      `ws://127.0.0.1:${(server.address() as AddressInfo).port}`,
    );
    try {
      await new Promise<void>((resolve, reject) => {
        const timer = setTimeout(
          () => reject(Error("WebSocket round trip timed out")),
          4000,
        );
        const received: Array<string | Buffer> = [];
        client.on("error", (error: Error) => {
          clearTimeout(timer);
          reject(error);
        });
        client.on("open", () => {
          client.send("fixture text");
          client.send(Buffer.from([0, 127, 255]));
        });
        client.on("message", (event: { data: string | Buffer }) => {
          received.push(event.data);
          if (received.length === 2) {
            clearTimeout(timer);
            try {
              expect(received).toEqual([
                "fixture text",
                Buffer.from([0, 127, 255]),
              ]);
              resolve();
            } catch (error) {
              reject(error);
            }
          }
        });
      });
    } finally {
      client.close();
      for (const peer of peers) peer.close();
      server.closeAllConnections();
      await new Promise<void>((resolve, reject) =>
        server.close((error) => (error ? reject(error) : resolve())),
      );
    }
  });
});
