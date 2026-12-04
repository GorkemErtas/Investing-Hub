import { existsSync, writeFileSync } from "node:fs";
import { resolve, relative, isAbsolute, join } from "node:path";
import { spawnSync, execFileSync } from "node:child_process";

const origin = process.env.VITE_API_ORIGIN;
if (
  !origin ||
  !/^https:\/\/[a-z0-9]+\.execute-api\.eu-north-1\.amazonaws\.com$/.test(origin)
)
  throw Error(
    "Set VITE_API_ORIGIN to the exact reviewed Stockholm HTTP API origin",
  );
const output = resolve(process.argv[2] ?? ".serverless/frontend-release");
const inside = relative(resolve(".serverless"), output);
if (
  !inside ||
  inside.startsWith("..") ||
  isAbsolute(inside) ||
  existsSync(output)
)
  throw Error("Choose a NEW output directory inside .serverless");
const result = spawnSync(
  process.execPath,
  ["node_modules/vite/bin/vite.js", "build", "webapp", "--outDir", output],
  {
    cwd: process.cwd(),
    env: { ...process.env, VITE_PORTFOLIO_DEMO: "true", PORTFOLIO_BUILD: "1" },
    stdio: "inherit",
  },
);
if (result.status !== 0) process.exit(result.status ?? 1);
writeFileSync(
  join(output, "release.json"),
  JSON.stringify({
    apiOrigin: origin,
    portfolioDemo: true,
    commit: execFileSync("git", ["rev-parse", "HEAD"], {
      encoding: "utf8",
    }).trim(),
    workingTreeDirty: Boolean(
      execFileSync("git", ["status", "--porcelain"], {
        encoding: "utf8",
      }).trim(),
    ),
  }) + "\n",
);
