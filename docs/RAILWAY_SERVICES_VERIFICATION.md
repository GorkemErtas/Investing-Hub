# Railway branch scope and verification

## Review of superseded PR #13

PR #13 targets `feature/serverless-aws`, not `main`. Its head `7f81c50` contains
seven Railway commits on top of 22 AWS/serverless commits. Compared with the
latest fetched `origin/main` (`92fa5e6`), that head is 29 commits ahead and one
commit behind; its merge-base diff changes 106 files (9,714 insertions and 353
deletions). Retargeting it would bring unrelated Lambda/SAM/S3 infrastructure,
adapters, historical snapshot functionality and dependencies into main. Its
README also misses main's current EC2 deployment documentation.

The replacement branch `feat/railway-main` starts directly at `origin/main`
`92fa5e6`. It ports the Railway service split rather than merging/cherry-picking
the AWS branch wholesale. The replacement PR targets `main`.

## Included changes and shared fixes

- Nginx/Vite frontend, private Express API, authenticated private Python publication
  API and serial workers; only ML mounts `/data`.
- Forecast-provider abstraction and the three publication-loader injection hooks
  needed by it. The same schemas/freshness checks serve both HTTP and filesystem
  providers. Existing local/EC2 behavior and all public forecasting endpoints stay.
- Existing EC2 scheduler, bundle verifier and SQLite backup reuse; safe first-volume
  import, health checks, bounded failures and graceful shutdown.
- Shared runtime hardening from the earlier work: existing Mongoose sanitizer,
  Firebase WebSocket/XML and build-tool patch resolutions; pip/setuptools installer
  pins, runtime package removal and OS updates in reused images. No new application
  dependency is added. Numerical requirements and selected models are unchanged.
- Docker context/Git exclusions for pre-existing ignored private build state;
  this does not introduce AWS functionality. Existing mobile files and dependency
  locks, EC2 Compose/Caddy/configuration, Windows scripts, frontend source and
  shared contract files stay unchanged from main.
- Railway IaC, environment examples, scope guard, tests, deployment/migration docs
  and diagrams. The root Dockerfile retains the previous combined target for
  existing compatibility checks, as well as the existing EC2 target names.

## Explicitly excluded

No `deploy/serverless`, `backend/src/serverless`, AWS workflow, SAM templates,
preflight collectors, Lambda/S3 adapters, cloud storage/rate-limit implementations,
AWS cost reports or serverless scripts are ported. No shared historical snapshot
contract, `/api/demo/snapshots` route, snapshot frontend mode, API-origin override,
portfolio snapshot build/test configuration or serverless frontend changes remain.

The root and backend package manifests/lockfile contain no `@aws-sdk`, `@smithy`,
`serverless-http`, `@types/aws-lambda`, direct serverless bundler dependency or
`build:serverless` script. The existing filesystem publication loader named
`backend/src/predictions/snapshot.ts` is retained unchanged: it is used by local
and EC2 forecasts and is unrelated to the excluded historical snapshot feature.

`node scripts/verify-railway-scope.mjs` checks tracked paths, manifests, dependency
lock and the Express entrypoint offline. The final diff is also reviewed against
`origin/main`; sensitive state, SQLite data and trained artifacts are excluded.

## Verification on this clean branch

Checks are rerun for this branch; PR #13's earlier results do not establish that
the replacement diff works. The local Linux Docker engine is unavailable, so all
three Docker builds and the real Nginx -> Express -> Python smoke test are run in
GitHub's disposable Linux CI. See the replacement PR's checks for final results.
Local results:

| Check | Result |
| --- | --- |
| `npm ci --ignore-scripts` | Clean lockfile install passed; old AWS packages removed |
| `npm test` | 196 passed (52 shared, 130 backend, 14 web); two optional Mongo integration tests skipped |
| Full Python discovery | 115 passed; synthetic fixtures only |
| `npm run typecheck` | Shared, backend, frontend and scripts passed |
| `npm run lint` | Passed, zero ESLint warnings |
| `npm run build` | Shared, Express and main's Vite frontend passed |
| `npm run test:browser` | All 29 existing forecast/portfolio/account/localization checks passed |
| Railway IaC typecheck | Passed |
| Offline Railway scope guard | Passed |
| Python compileall / Compose config | Passed |
| `git diff --check` | Passed |

The larger test counts in PR #13 included the excluded serverless/snapshot suites;
these results apply to the clean code and all tests remaining from main. Linux
container results are recorded in the replacement PR checks. The Vite
build retains its existing >500 kB chunk warning. Windows test tooling requires
normal subprocess/temp-directory access outside the restricted sandbox.

A dependency audit is **not clean**: `npm audit --omit=dev` reports two critical
entries in the existing optional MongoDB/Mongoose chain. The driver remains
6.20.0 as on main and PR #13; npm proposes a semver-major Mongoose upgrade. This
port retains the reviewed non-major sanitizer/other dependency fixes and does
not introduce an unrelated database-library major upgrade. Optional account
integration needs a separate compatibility-tested remediation before relying on
that configuration in production. No account database is provisioned here.

## Remaining operational acceptance

No Railway deployment, DNS change, EC2 shutdown, real-model retraining or
production-data access/modification is performed. Live Railway ARG injection,
private DNS/IPv6, edge headers, provider availability in the chosen region,
artifact transfer, TLS, production inference and CPU/RAM peaks remain untested.

Use the [deployment guide](RAILWAY.md) for settings, migration and rollback.
The 1 GiB volume in IaC is a placeholder; size it for staging, the selected
artifacts, SQLite, seven backups and growth before a future import. Keep EC2
serving until a separately approved acceptance deployment and cutover.
