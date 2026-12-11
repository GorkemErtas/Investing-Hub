# Railway service split verification - December 11, 2026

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
| `npm run test:browser` | 29 passed: forecasts, expiry, unavailable states, account/guest portfolios and localization |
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

## Verified in Linux CI

[Workflow run 48745710157](https://github.com/GorkemErtas/Investing-Hub/actions/runs/48745710157)
passed both contract and container jobs on commit `4b05d75`. All three Docker
images built using the declared `RUNTIME_TARGET` ARGs. The smoke test exercised
Nginx -> Express -> Python on a disposable network and ML-only volume. It passed
routing, auth, registry-tampering rejection after a successful read, ML outage,
frontend security headers and 404s, no public backend/ML ports, no frontend/backend
mounts, absent Torch, independent backend restart and graceful shutdown.

The first smoke run found that the test's fixed three-second restart delay was
shorter than Nginx's configured ten-second DNS cache. The corrected test permits
startup/DNS recovery within a bounded forty-second deadline. Brief gateway errors
while the old address expires remain possible during a backend replacement;
independent deployment does not promise zero downtime.

Docker's reported `image inspect .Size` values in that run were:

| Image | Bytes | Approx. MiB |
| --- | ---: | ---: |
| Frontend | 28,780,388 | 27.4 |
| Backend | 114,210,930 | 108.9 |
| ML (no Torch) | 159,167,518 | 151.8 |

These are Docker-reported image sizes for that runner/build, not RAM usage or a
promise of a particular registry transfer size. The same workflow also passed
JavaScript tests, lint, type checks/builds, IaC typecheck, and the inference-only
Python Railway/EC2 suites. Docker Desktop's Linux engine was unavailable locally;
container evidence comes from CI. The final backoff-reason consistency fix is
covered by all eleven focused adapter tests and a backend typecheck; see current
PR checks for the subsequent full workflow run.

## Cloud acceptance still required

Not verified here: Railway-specific ARG injection, actual Railway private DNS/IPv6 resolution and
edge header behavior, the cloud IaC plan/application, volume upload CLI behavior,
real artifact transfer, real Binance availability in the chosen region, daily or
minute production inference, TLS/domain routing, live optional account providers,
container CPU/RAM peaks, storage growth or billing.

Resource allowances in the [deployment guide](RAILWAY.md) are starting estimates,
not measured capacity. The 1 GiB IaC volume is a placeholder and must be resized
for the transferred bundle, staging, seven backups and growth before import.
Only a reviewed future deployment can establish operational readiness. Preserve
EC2 and its current serving configuration throughout that acceptance process.
