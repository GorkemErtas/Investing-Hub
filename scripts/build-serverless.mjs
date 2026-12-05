import { build } from "esbuild";
await build({
  entryPoints: ["backend/src/serverless/handler.ts"],
  outfile: ".serverless/api/index.mjs",
  bundle: true,
  platform: "node",
  target: "node24",
  format: "esm",
  sourcemap: true,
  banner: {
    js: "import { createRequire as __createRequire } from 'node:module'; const require = __createRequire(import.meta.url);",
  },
});
