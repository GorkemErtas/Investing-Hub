# Railway: three independent services

Prepared Railway configuration only. Local Windows startup, local Compose and
EC2 Compose/Caddy remain available. The existing EC2 demo is unchanged; no Railway
deployment or cutover has been performed. This branch contains no AWS serverless
infrastructure, Lambda adapters or historical snapshot feature.

```mermaid
flowchart LR
  Browser -->|HTTPS, relative /api| Edge[Railway HTTPS edge]
  Edge --> Web[frontend: Nginx + Vite build]
  Web -->|private HTTP, same /api URI| API[backend: Express / TypeScript]
  API -->|private HTTP + bearer token| ML[ml: publication HTTP API]
  ML --> Disk[(ML-only /data volume)]
  Scheduler[ML serial scheduler] --> Daily[Finite daily inference]
  Scheduler --> Minute[Finite price + direction/volatility inference]
  Daily --> Disk
  Minute --> Disk
  API --> Market[Existing public market providers]
  Browser --> Portfolio[Existing browser portfolio storage]
```

Only **frontend** has a public domain. Backend and ML have neither public domains
nor TCP proxies. Nginx preserves `/api` and query strings; Vite keeps relative
same-origin requests and receives no private hostnames or credentials. All three
services must share one Railway project/environment and preferably one region.
Private DNS is available at runtime, including IPv6-only legacy environments;
Express and Python bind dual-stack `::`, and Nginx discovers the container DNS
resolver and resolves its backend every ten seconds. [Private networking](https://docs.railway.com/networking/private-networking/how-it-works).

## Builds and Railway settings

All services use the **repository root** and root `Dockerfile` with the Dockerfile
builder. The non-secret `RUNTIME_TARGET` build ARG selects a final stage; Railway
passes a matching service variable to declared Docker ARGs. No undocumented
Docker-target setting or copied Dockerfiles are needed. The root default still
builds the former combined image for retained compatibility tests; always set the
service variable below. [Railway Docker ARGs](https://docs.railway.com/builds/dockerfiles).

| Setting | frontend | backend | ml |
| --- | --- | --- | --- |
| `RUNTIME_TARGET` | `railway-frontend` | `railway-backend` | `railway-ml` |
| `PORT` | `8080` | `5000` | `8080` |
| Healthcheck | `/health` | `/api/health` | `/health` |
| Public networking | frontend domain only, target 8080 | none | none |
| Persistent volume | none | none | `/data` only |
| Initial CPU allowance (unmeasured) | 0.25 vCPU | 0.5 vCPU | 1 vCPU |
| Initial RAM allowance (unmeasured) | 128 MiB | 384 MiB | 1 GiB, higher if daily LSTM requires Torch |

Use one replica per service, one region (`europe-west4` in IaC), no app sleeping,
no Railway cron, restart on failure with ten retries, healthcheck timeout 120s,
and 20s deployment draining. ML additionally requires mount `/data` and zero
deployment overlap. Volume deployments have downtime; rolling out frontend or
backend does not restart ML. Health is process/scheduler liveness, independent
of model availability. Railway deployment healthchecks are not continuous
monitoring. [Healthchecks](https://docs.railway.com/deployments/healthchecks),
[volume constraints](https://docs.railway.com/volumes/reference).

Use [the grouped environment example](../deploy/railway/.env.example), setting
each group on its own service:

- Frontend: `BACKEND_HOST=${{backend.RAILWAY_PRIVATE_DOMAIN}}`, `BACKEND_PORT=${{backend.PORT}}`.
- Backend: `FORECAST_PROVIDER=http`, `ML_INTERNAL_URL=http://ml.railway.internal:8080`, `ML_TIMEOUT_MS=1500`, `BIND_HOST=::`, `TRUST_EDGE_PROXY=true`, `TRUST_RAILWAY_PROXY=false`, and exact frontend HTTPS origin(s) in `CORS_ORIGINS`. Leave `WEB_DIST_PATH` unset. No `/data` paths are configured or accessed in HTTP mode.
- ML: generate a random **64-character hex token** privately as `ML_INTERNAL_TOKEN`; reference it on backend as `${{ml.ML_INTERNAL_TOKEN}}`. Tokens must contain 32-256 base64url/hex characters. Never give this token to frontend or Vite. Rotation requires updating both services together.
- ML: `ML_DATA_DIR` defaults to `/data/ml`. The scheduler, heartbeat health check and publication API use that same directory. IaC preserves an existing operator value. See the directory selection procedure below before changing it.
- Keep `ML_DAILY_ENABLED=false`, `ML_MINUTE_ENABLED=false` during directory selection and review. This setting never enables either job. Minute jobs use `local/prices.json` and `local/objectives.json` below `ML_DATA_DIR`; daily uses `lifecycle.sqlite3` there. Enabling inference is a separate operator decision after acceptance.
- `ML_INSTALL_TORCH=false` is a **build ARG**, not a runtime capability switch. Use `true` and rebuild only if the transferred bundle's `requiresTorch` is true for a selected daily LSTM. Minute LSTM/tree/linear inference already uses NumPy. No boosting training frameworks or research dependencies are installed.
- Optional existing account, email and Firebase configuration stays on backend. No account database or other infrastructure is created; guest market and browser portfolio behavior requires none.

Nginx forwards Railway's overwritten `X-Real-IP`; Express uses that header only
under its explicit edge setting and ignores arbitrary forwarding chains. This
assumes Railway's HTTPS edge is the frontend's only untrusted ingress: do not
add a TCP proxy. Private networking is the frontend/backend trust boundary;
ML additionally requires the bearer token. [Edge headers](https://docs.railway.com/networking/public-networking/specs-and-limits).

[`.railway/railway.ts`](../.railway/railway.ts) describes the three services and
one ML volume. Install its isolated dependencies with `npm ci --prefix .railway
--ignore-scripts`, then `npm --prefix .railway run typecheck`. The IaC preserves
listed optional backend credentials and ML enable/build settings. Before a future
apply, run `railway config plan`, review every resource and variable, and add
`preserve()` declarations for any additional operator variables. The pinned SDK
must be used; a local typecheck does not prove a cloud plan will apply. Check
source branch and existing resource names, preserve any old volume, and provision
this as a new environment rather than replacing an existing service/disk. Public
domains and secrets remain explicit operator settings. No plan was applied.
[Railway IaC](https://docs.railway.com/infrastructure-as-code/reference).

## Select an already imported ML directory

`ML_DATA_DIR` applies to the three-service Railway ML image only. Its default
`/data/ml` preserves existing startup; local Windows and EC2 paths are unchanged.
Use an absolute, canonical descendant of `/data`, with ASCII letters/digits at
the start of each component and letters/digits, `_`, `-`, `.` thereafter. The
volume root, relative/outside paths, traversal, empty components and trailing
slashes are rejected. Existing path components and the selected tree must be real
directories/regular files: symlinks, hard-linked files and special files are
rejected. Startup never follows links or silently normalizes an unsafe path.

For the reported volume layout, legacy runtime data remains at `/data/ml` and
the separately imported bundle at `/data/ml-imported` has already passed the
operator's `artifacts.py verify --transferred` check with 76 files. No further
import, copy, merge, rename, deletion or symlink is needed. **After review**, the
intended ML-service variables are:

```dotenv
ML_DATA_DIR=/data/ml-imported
ML_DAILY_ENABLED=false
ML_MINUTE_ENABLED=false
```

Use the normal ML image start command, not the first-import command below. This
PR does not apply those variables, deploy, inspect or modify either production
directory. The reported bundle verification is not a live startup test of this
change.

On a future approved startup, the entrypoint retains the persistent `/data`
mount check, initializes only the selected directory, assigns its tree to
UID/GID 10001 when running as root, sets the selected directory mode to `0750`,
then drops privileges as before. New parent directories receive the same owner;
existing parent/sibling trees are not recursively changed. Existing artifact
bytes and modification times are retained. Ownership/permission metadata and
normal scheduler lock/heartbeat state in the selected directory can change at
runtime; this is not an immutable archive mode. With the custom setting,
`/data/ml` is not initialized or used by the ML service. No fallback, data
migration or worker activation occurs if the selected directory is invalid.

This directory selection procedure supersedes the following first-import steps
when a separate verified bundle already exists. The first-import examples use
the backward-compatible default directory and apply only to a new empty target.

## Publication boundary and failure behavior

`backend/src/predictions/provider.ts` chooses filesystem or HTTP readers. The
filesystem default preserves local/EC2 behavior. Both transports feed the same
shared Zod contracts and existing reader freshness checks. HTTP requests are
coalesced per publication, have a 1.5s total header/body deadline (configurable
100-5000ms), a 2 MiB response limit, no redirects, and a one-second failure
backoff. Successful data is not reused after an ML failure. Missing/invalid,
expired and unsupported monthly forecasts keep the existing HTTP-200 unavailable
contracts with null numeric values. Market, health, capabilities and portfolio
routes do not depend on ML readiness.

ML exposes only `/health` and three authenticated GET endpoints:
`/internal/publications/daily`, `/prices` and `/objectives` under that prefix.
These return the original checksum envelope, never artifacts or a database.
The server bounds concurrency to four request threads and socket operations to
three seconds; no inference, fitting or market requests occur in an HTTP handler.

Before serving a changed publication it verifies the envelope and EC2 bundle,
SQLite selected model identities, and all frozen registry/artifact checksums.
Daily verification reuses `verify_predictions` with a read-only SQLite transaction
and the publication generation time, including its database stamp and regenerated
expected contents. Minute publications require complete unique symbol/horizon
coverage and active outputs must match the local registry's selected model,
algorithm and evaluation identity; chronology and numeric consistency are checked.
The registry retains its existing prospective confirmation gates. Missing,
corrupt or concurrently replaced state fails closed. A bounded three-entry cache
is keyed by database, manifest, publication, registry and artifact file signatures;
checks rerun after a change. Backend validates schemas/checksums again and applies
expiry on **every read**, including cached model-validation results.

Existing publishers retain SQLite writer reservations, checksum envelopes, fsync
and atomic same-directory replacement. There is no filesystem shared across
services and no attempt to make a SQLite stamp portable across transfer.

ML reuses the EC2 serial scheduler: daily at **00:15 UTC / 03:15 Istanbul**, catch-up
with persisted hourly retry, minute alignment/backoff, 25-minute daily and
90-second minute job limits, and existing OS-released locks. Price and objective
engines reuse fetched candle tails. Daily has priority: minute forecasts can
become unavailable while daily inference runs. This bounds peak RAM; observe that
interval before choosing resource limits. Successful Railway daily runs retain
seven verified SQLite backups. The API remains available during that interval.
SIGTERM stops new work, terminates then kills/reaps an overdue inference child,
and drains HTTP. Nginx and Node drain within their configured bounds. Tini reaps
ML children and the entrypoint drops to UID/GID 10001 after volume ownership setup.

## Resource and operating cost implications

The frontend contains only Nginx/static assets; backend reuses `ec2-api` without
Python or the web build. ML reuses `ec2-ml` and its inference-only dependency set,
plus Python's standard HTTP server, Tini and gosu. No new application dependency,
PostgreSQL, Redis, RabbitMQ or queue is added. Numerical threads are capped at one,
and finite workers release their memory between jobs. Three services add idle
process overhead versus the old combined service but permit independent releases.
The ML HTTP process retains Python/NumPy/pandas imports after first verification;
measure **combined API + worker RSS**, not just the scheduler. Linux CI reported Docker image sizes of approximately 27.4 MiB (frontend),
108.9 MiB (backend) and 151.8 MiB (ML without Torch). These are image metrics,
not RAM measurements; see [CI evidence](RAILWAY_SERVICES_VERIFICATION.md).
Combined RSS, CPU load and real inference latency remain unmeasured.

The IaC volume size of 1024 MiB is a placeholder. Size it from the verified
snapshot and selected files **before import**, allowing initial staging + installed
copy, seven full SQLite backups, journals and growth. A rough storage floor after
removing staging is selected artifacts + eight DB copies + headroom. Keep completed
backups off the volume and enable Railway volume backups; same-volume backups do
not protect against volume loss. Monitor usage/spending, OOM/restarts, disk growth,
provider failures, job duration and all-symbol forecast freshness. No monthly
price or production sizing is asserted without measurements.

## Safe EC2 artifact migration

This is a future operator procedure; no EC2, Railway, DNS or production data was
changed while preparing it. Keep EC2 serving throughout validation. Do not run
training, selection or `local-prepare` during migration.

1. On EC2, use the existing application image/tooling to create a **new private**
   export outside the served data directory. The packer uses SQLite's read-only
   online backup API under the existing job lock, not `cp` of a live SQLite file:

   ```sh
   python deploy/ec2/artifacts.py pack --db /data/ml/lifecycle.sqlite3 --local /data/ml/local --output /private/railway-export-UNIQUE
   ```

   The source paths are explicit; the command refuses an existing output directory.
   If EC2's image predates the new CLI options, invoke the same `pack(destination,
   database, local)` Python function in that trusted image instead. A concurrent
   daily job holding the lock requires retry later, never bypassing the lock.
   Packaging preserves selected daily weights/history in SQLite and only the
   selected minute artifacts, registry and MAE-first selection manifest. No fits
   or reselections occur. Record the archive SHA-256, `dailyModels`, artifact
   hashes, selection policy and `requiresTorch` in private migration records.

2. Transfer the archive securely to private operator storage; compare SHA-256.
   Inspect its file list and extract it locally into a **new staging directory**.
   Do not extract unreviewed tar paths directly into a mounted volume. Run
   `python deploy/ec2/artifacts.py verify --directory PRIVATE/data/ml --transferred`
   with the matching dependencies. Set `ML_INSTALL_TORCH` from the manifest.

3. Prepare an isolated Railway environment with both workers disabled and enough
   volume space. Upload the verified extracted directory tree via the current
   Railway volume-file CLI into `/incoming/UNIQUE/data/ml` on the ML volume, keeping
   paths relative to the volume root (`/ml` corresponds to container `/data/ml`).
   Ensure the staged files/directories are readable by UID/GID 10001 before
   starting import (use a private maintenance session to set ownership when the
   upload tool creates root-owned private files). The entrypoint repairs only
   `/data/ml`, not `/data/incoming`. Use `railway volume files --help` for the installed CLI's recursive upload
   syntax; do not use `--overwrite`. Compare destination checksums and run the
   same verifier. Upload/install are runtime volume operations, never a Docker
   build or pre-deploy command. [Volume CLI](https://docs.railway.com/cli/volume).

4. On the **first ML start**, use this temporary start command with workers disabled:

   ```sh
   python deploy/railway/import_bundle.py --source /data/incoming/UNIQUE/data/ml --target /data/ml --start
   ```

   Keep the default image entrypoint so it initializes ownership. Installation
   requires an empty target (apart from the scheduler lock), rechecks every file
   and selected identity, and refuses overwrite or an active scheduler. If ML was
   already started for upload, its runtime heartbeat/state makes the directory
   nonempty: stop that Railway deployment, archive the entire old directory on
   the same volume using operator maintenance tooling, and restart import against
   an empty target. Never delete/replace a live lock or overwrite a populated data
   directory. No existing EC2 state is changed. The source staging copy is retained.
   Partial-import failure requires preserving/inspecting the partial target and
   a fresh empty target; the installer does not overwrite it on retry.

5. Remove the temporary start override and restart normally, still disabled.
   Re-run bundle verification, SQLite `PRAGMA integrity_check`, and compare every
   selected model ID and hash with the source record. Do **not** copy old forecast
   JSON or scheduler state: database size/mtime stamps are destination-specific.
   The importer intentionally excludes old publications and runtime state.

6. Enable both worker flags and restart ML. Existing inference regenerates daily,
   price, direction and volatility publications without training. Compare all
   eight daily results and all 32 symbol/horizon price/objective pairs with their
   registry status and model versions. Experimental availability is not future
   validation; monthly and unconfirmed objectives stay unavailable as before.
   Verify browser same-origin requests, markets and guest portfolio with ML
   stopped, independent restarts, volume persistence, TLS and real provider access.

7. Keep EC2, source exports and the old serving configuration as rollback until a
   separately approved cutover. Take off-volume and Railway volume backups. Only
   after that review remove verified temporary staging to recover space. A code
   rollback never restores SQLite or registry state. Existing populated Railway
   volumes require the documented backup/restore process, not first-import mode.

No deployment, public domain, DNS change, EC2 shutdown or traffic cutover is part
of this preparation. See [verification evidence](RAILWAY_SERVICES_VERIFICATION.md)
for the checks completed here and the remaining acceptance gates.
