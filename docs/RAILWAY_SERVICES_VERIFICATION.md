# Railway service split verification ? December 11, 2026

Prepared on `feat/railway-three-services` from `feature/serverless-aws` at
`3e59976`. That branch contains the current repository work; the PR targets it
to keep the 22 existing AWS/serverless commits out of this change's review.
No deployment, Railway resource mutation, DNS change, EC2 shutdown, real model
training or production data access/mutation was performed.

## Verified locally

| Check | Result |
| --- | --- |
| `npm test` | 218 passed: shared 53, backend 144, web 21; two optional Mongo integration tests skipped |
| `npm run typecheck` | shared, backend, web and scripts passed |
| `npm run lint` | passed, zero ESLint warnings |
| `npm run build` | shared, Express and Vite production builds passed |
| `npm --prefix .railway run typecheck` | passed with the pinned Railway SDK |
| Full Python discovery | 149 passed |
| `python -m unittest discover -s ml -p test_railway_services.py` | six passed, real loopback HTTP and disposable SQLite/registry data |
| EC2 deployment tests | seven passed; existing scheduler/lock/transfer behavior retained |
| Python compileall / generated container-fixture syntax | passed |
| `git diff --check` | passed |

Windows test runners required normal subprocess/temp-directory access. The first
sandboxed Vite run failed with `spawn EPERM`; the first full Python run encountered
Windows temporary-directory ACL errors. Rerunning outside that sandbox passed.
Vite retains its existing native-config-loader and >500 kB bundle warnings.

New coverage includes authenticated communication, same API contract responses
across all assets/horizons, absent backend filesystem, request and slow-body
timeouts, bounded bodies, failed authentication, redirects, corrupt checksums,
invalid schemas, missing publications, ML outages without affecting market or
capabilities, expiry, null unavailable outputs, daily database binding, registry
model identity, invalid artifacts even after a cache hit, objective probabilities,
first-import checksums/model preservation, overwrite refusal and scheduler locks.
Existing forecasting suites cover atomic publication, daily and minute inference,
selection and prospective objective confirmation gates. Tests use synthetic data.

## Container and cloud acceptance still required

Docker CLI is installed but Docker Desktop's Linux engine did not respond. Three
container builds and the Nginx integration smoke were **not executed locally**.
The new `.github/workflows/railway-services.yml` builds the three selected stages
and runs `deploy/railway/smoke_services.py` against a disposable network and ML-only
volume on Linux. It checks real Nginx ? Express ? Python communication, auth,
publication/registry failure, frontend routes/headers/404s, no backend/ML public
ports, no frontend/backend volume mounts, absent Torch, independent backend
restart and graceful shutdown. A prepared workflow is not a passing CI result;
review the PR checks before merging.

Not verified here: Railway ARG injection, actual private DNS/IPv6 resolution and
edge header behavior, the cloud IaC plan/application, volume upload CLI behavior,
real artifact transfer, real Binance availability in the chosen region, daily or
minute production inference, TLS/domain routing, live optional account providers,
Linux image sizes, container CPU/RAM peaks, storage growth or billing.

Resource allowances in the [deployment guide](RAILWAY.md) are starting estimates,
not measured capacity. The 1 GiB IaC volume is a placeholder and must be resized
for the transferred bundle, staging, seven backups and growth before import.
Only a reviewed future deployment can establish operational readiness. Preserve
EC2 and its current serving configuration throughout that acceptance process.
