// Offline guard: keep the Railway branch independent of the superseded AWS work.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

const files = execFileSync("git", ["ls-files", "-z"], {
  encoding: "utf8",
}).split("\0");
const forbiddenPaths =
  /^(?:deploy\/serverless\/|backend\/src\/serverless\/|docs\/(?:SERVERLESS_|serverless\/)|\.github\/workflows\/serverless\.yml|ml\/test_(?:serverless|aws_preflight)\.py|backend\/tests\/serverless\.test\.ts|shared\/(?:snapshots\.ts|tests\/(?:snapshots\.test|snapshot-fixtures)\.ts)|scripts\/(?:build-serverless|build-portfolio|smoke-serverless|verify-snapshots)\.mjs|webapp\/(?:playwright\.portfolio\.config\.ts|tests\/portfolio-demo\.spec\.ts))/;
assert.deepEqual(
  files.filter((path) => forbiddenPaths.test(path)),
  [],
  "Unrelated AWS/snapshot files entered the Railway branch",
);
const json = (path) => JSON.parse(readFileSync(path, "utf8"));
const lock = json("package-lock.json");
const forbiddenPackages =
  /(?:^|\/node_modules\/|^node_modules\/)(?:@aws-sdk\/|@smithy\/|@types\/aws-lambda$|serverless-http$|aws-sdk$)/;
assert.deepEqual(
  Object.keys(lock.packages).filter((path) => forbiddenPackages.test(path)),
  [],
  "Serverless dependencies entered the runtime lockfile",
);
for (const path of [
  "package.json",
  "backend/package.json",
  "shared/package.json",
]) {
  const manifest = json(path);
  for (const deps of [manifest.dependencies, manifest.devDependencies]) {
    assert(
      !Object.keys(deps ?? {}).some((name) =>
        /^(?:@aws-sdk\/|@smithy\/|@types\/aws-lambda$|serverless-http$|aws-sdk$)/.test(
          name,
        ),
      ),
      `${path}: unexpected AWS dependency`,
    );
  }
}
assert(!json("package.json").scripts["build:serverless"]);
assert(
  !json("package.json").devDependencies.esbuild,
  "Direct bundler dependency is unnecessary for Railway",
);
assert(!json("shared/package.json").exports["./snapshots"]);
const app = readFileSync("backend/src/app.ts", "utf8");
assert(
  !/PortfolioSnapshots|runtime\.snapshots|runtime\.rateLimitStore|runtime\.ready|\/api\/demo\/snapshots/.test(
    app,
  ),
  "Serverless API hooks entered the Express application",
);
console.info(
  "Railway scope verified: no AWS/Lambda adapters, historical snapshot feature or serverless dependencies.",
);
