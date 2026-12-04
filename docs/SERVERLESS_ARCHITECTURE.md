# Serverless migration architecture

Status: review implementation on `feature/serverless-aws`, 4 December 2026. Nothing has been deployed. EC2, Docker Compose, Caddy, DNS, existing artifacts and the original SQLite database are unchanged. This is a guest-demo migration candidate, with deployment and freshness gates still open.

## Components and boundaries

```mermaid
flowchart LR
  Browser --> Vercel[React / Vite static files on Vercel]
  Browser --> HTTP[API Gateway HTTP API]
  HTTP --> API[Node.js 24 Lambda / existing Express app]
  API --> Binance[Binance public data]
  API --> S3[S3: publications and request counters]
  Scheduler[EventBridge Scheduler] --> Minute[Python inference Lambda image]
  Scheduler --> Daily[Finite daily ECS Fargate task]
  Minute --> Binance
  Daily --> Binance
  Minute --> Models[S3: pinned selected models]
  Daily --> Models
  Minute --> S3
  Daily --> S3
```

The original EC2 demo remains an independent production deployment. New stacks use new generated bucket names, IAM roles, schedules, log groups, and an optional ECS cluster. They have no permission to stop EC2, modify DNS, or delete S3 objects. No ECS service, NAT gateway, load balancer, MongoDB, DynamoDB, or other database service is introduced. Fargate uses existing public subnets, a new security group with no ingress, HTTPS egress, and a public IPv4 address only for task lifetime.

The API uses `serverless-http` 4 with HTTP API v2 events, retains the existing Express application, and never calls `listen()` or starts background workers. Node.js 24 is a supported Lambda runtime. [Adapter source](https://github.com/dougmoscrop/serverless-http), [AWS runtime documentation](https://docs.aws.amazon.com/lambda/latest/dg/lambda-nodejs.html).

Existing routes, schema validation, exact-origin CORS, security headers, error shapes, and experimental forecast labels remain in their existing modules. The Lambda adapter replaces client-supplied edge-IP headers with API Gateway's authenticated event `sourceIp`; Express trust-proxy remains disabled. Guest capabilities remain false for accounts, registration and notifications, with the existing disabled-service responses. Existing optional account implementations remain available in the ordinary server entry point. If production uses accounts or push delivery, that functionality requires a separate migration before cutover; this guest entry point deliberately refuses account configuration.

The adapter's stream lifecycle is verified with asynchronous rate-limit middleware ahead of JSON parsing. Regression tests cover malformed base64 JSON and the original 32 KiB body limit through the real adapter.

Vercel serves only static files. All browser API clients use the same validated `VITE_API_ORIGIN`; an unset value retains the existing same-origin behavior outside Vercel. Vercel builds fail when this setting is missing. Public production API origins require HTTPS and reject credentials, paths, queries and fragments. Static security headers are supplied by `webapp/vercel.json`; its CSP permits Stockholm HTTP API origins. Narrow that directive to the final API hostname at cutover. Git-triggered Vercel deployments are disabled in this review configuration.

## Model and publication integrity

`deploy/serverless/pack.py` opens the source database read-only and creates a **new** SQLite online-backup copy. Only that copy is pruned to active daily models and their referenced prediction/performance rows. The original candidates, databases and files remain intact. Minute/objective files are copied from the existing selected registries and selection manifest, using the EC2 selection verifier. No ranking, fitting, promotion or retraining occurs. The required policy remains `local-development-ranking-v2-mae-first`; missing or mismatched artifacts fail packaging.

Each bundle contains checksums, daily model identities, the exact selected numeric artifacts, selection metadata, and a SHA-256-addressed manifest. The locally verified bundle contains 76 files, 15,722,603 bytes, including the daily state. Research candidate artifact directories are excluded from both bundle and image. Selected minute LSTMs use the existing NumPy inference kernel. A newly selected daily Torch model fails packaging until a compatible image is separately verified; this does not silently substitute a different model.

Models live at `models/<manifest-sha256>/...`; the application and IAM policies pin that manifest. The uploader uses conditional creation, verifies existing bytes on retry, and uploads the manifest last. Bucket policy requires conditional creation for model objects. Worker roles cannot write models. The model bucket and image repository are retained on stack replacement/deletion, and there is no model-expiration lifecycle rule.

The image contains an explicit runtime source allowlist, no artifacts, and no `train.py`. Numerical package versions match the existing inference requirements. `python-dateutil` is 2.9.0.post0 in the serverless image because botocore requires `<3`; the original requirements are unchanged. The Linux x86-64 image was built and executed. Actual daily replay exposed a missing dynamic import: the image now explicitly includes `anomaly_reviews.py` and its historical price-movement policy. Existing anomaly validation remains enabled.

Publication layout:

```text
publications/minute/current.json          # one fenced head for BOTH minute formats
publications/minute/generations/<uuid>/forecasts-v2.json
publications/minute/generations/<uuid>/objective-forecasts.json
publications/daily/current.json           # fenced head for publication + SQLite state
publications/daily/generations/<uuid>/predictions.json
publications/daily/generations/<uuid>/state.sqlite3
```

A job conditionally acquires the head's lease, preserving the previous complete generation for readers. It writes immutable generation objects before committing one head with `If-Match`. The random lease owner changes the ETag, fencing timed-out writers after a takeover. A durable `attemptedSlot` high-water mark rejects older events even after a newer attempt fails or releases its lease; a same-slot retry remains possible. Commit refuses an already expired lease even before takeover. A crash leaves the old complete generation visible. The minute publisher requires exactly the two expected formats before writing either head. One commit exposes both immutable blobs together; an interruption during either blob or the head leaves the prior complete generation visible. Bucket policy requires conditional creation on model/generation objects and conditional writes on heads, in addition to application CAS. [AWS conditional-write semantics](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html).

Readers fetch the head on every read, bound sizes and key prefixes, verify object and envelope SHA-256 checksums, pin model identity, then call the existing Zod schemas and freshness logic. No cache extends forecast validity. Daily publication verification still runs against SQLite before upload; the immutable state SHA and the original registry size/mtime stamp are bound into the same generation. The API verifies this attestation instead of performing a local filesystem `stat`. It does not download the SQLite file per request. IAM restricts publication writes to the corresponding inference role.

## Scheduling and freshness

The minute schedule remains `rate(1 minute)` with the flexible window OFF, retries disabled, async event age capped at 60 seconds, one reserved concurrent execution, and an 80-second function timeout. Event timestamps older than 60 seconds or in the future are rejected. The S3 lease lasts 85 seconds. Cold-start artifacts are checksum-verified in `/tmp`; warm executions reuse only exact pinned bytes. Both engines retain the original 1,536-candle history, validation, numeric kernels and expiry checks. Serverless-only prefetch uses at most four I/O threads, one per distinct symbol, then the original engines read the provider cache. Crossing a candle boundary still triggers the original refresh rules. Concurrent rate-limit responses retain the longest global Retry-After; errors retain the existing unavailable states. No EC2 provider code changed.

**The 90-second reader limit is unchanged.** Publication generation time, input age, per-horizon target expiry, future confirmation, monthly unavailability, probability and volatility safeguards remain enforced. A late or failed cycle results in an explicit stale/unavailable response, with no fabricated fallback.

EventBridge Scheduler has 60-second precision even with its flexible window disabled. Consequently this design does **not** establish continuous freshness equivalent to the existing minute-aligned EC2 worker. Cold starts, provider latency, source-candle boundaries and retries can reduce availability further. Production cutover is blocked until an isolated soak measures end-to-end fresh availability against the EC2 baseline. If that gate fails, keep EC2; do not widen the 90-second threshold or claim that one-minute scheduling is an equivalent guarantee. [Scheduler precision](https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html).

The daily job remains scheduled at 00:15 UTC / 03:15 Europe/Istanbul. Existing stages are `sync → validate → reconcile → predict → verify`; none trains or selects models. The daily pipeline has a 25-minute bound while Lambda's execution ceiling is 15 minutes. The stages share mutable SQLite state, transaction boundaries and publication stamps. Without measured stage timings and a restart-safe checkpoint protocol, splitting them into separate Lambda invocations is not justified. The implementation therefore uses one finite Fargate task, with a 1,500-second subprocess deadline and a 1,560-second fenced lease. It downloads verified prior state into disposable local storage, checks selected identities before and after execution, and publishes a new immutable snapshot only on complete success. It never creates a continuously running service. [Lambda limits](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html).

## Resource controls and operations

- API: 512 MiB, 15 seconds, concurrency 10; HTTP API 10 requests/second and burst 20. These are initial limits, subject to burst/load validation before cutover.
- Minute memory is parameterized at 1024/1536/2048 MiB. The default remains 2048 pending actual Lambda and freshness evidence; Docker CPU quotas are proxies, not an AWS sizing decision.
- Persistent per-client limiting: 120 requests per 60-second window, matching the existing first-request window behavior. S3 ETag comparisons prevent lost increments between environments. Both successful and failed requests count. At most eight contention attempts start within a four-second retry budget, with individual S3 requests capped separately; failures are closed, with no in-memory fallback. There are no account endpoints enabled that require a second distributed limiter.
- Fargate: 1 vCPU / 2 GiB, no listener or ingress, read-only root with writable disposable `/tmp`.
- All CloudWatch groups retain 14 days. Only **new request-counter objects** and their old versions expire after a day; immutable model/publication/state objects are preserved. Publication storage therefore grows over time.
- Health remains `/api/health`. Lambda-only `/api/ready` verifies all three publication dependencies, pinned models, integrity, and publication-age bounds. A legitimate model-level unavailable state is not proof of predictive validity; readiness is a dependency check.
- Roles have prefix-scoped S3 object permissions, bounded log writes and exact invocation/task permissions. API reads are narrowed to the two heads and three named JSON blob patterns: no model or SQLite reads, and writes only under request counters. Minute reads only the pinned manifest/local artifacts and writes only `publications/minute/*`; daily reads its pin/prior daily state and writes only `publications/daily/*`. Neither worker can modify models. `ListBucket` on this one new bucket is necessary for missing-key 404s; it exposes key metadata but does not grant object reads. Scheduler trusts are restricted to this account and schedule group. The ECR authorization-token action needs `Resource: '*'`; repository reads and `iam:PassRole` are scoped. No secrets are baked into source or browser builds.
- Lambda logs elapsed time, cold-start state and process peak RSS; CloudWatch REPORT adds initialization, billed duration and Max Memory Used. Daily tasks log elapsed time, exit code and child peak RSS without adding Container Insights charges. Failed schedules/tasks require operator review and an explicit retry; no hidden automatic retraining or catch-up loop exists.

## Verification evidence and release gates

Local tests on Windows with Python 3.13.14 / Node 26.13.0: **200 JS tests pass, two Mongo tests skipped** (52 shared, 127 backend, 21 frontend); **129 Python tests pass**, including **20 serverless regressions**; **29 browser tests pass**. Type checks, lint, application build, Lambda bundle and packaged health/CORS adapter smoke pass. CI supplies Node 24, Linux and an isolated Mongo service. Both CloudFormation templates pass regional lint; structural guardrails cover 21 resources and the resolved IAM matrix passes **54 allow/deny cases**. New tests cover source-IP spoofing/IPv6 subnet isolation, fail-closed S3 limiting, both-format target/source expiry, interrupted publication/recovery, failed newer-slot ordering, expired leases, SQLite foreign keys/selected-only rows, concurrent prefetch and backoff.

[Curated evidence](serverless/measurements-2026-12-04.json) records every selected identity/checksum, all 76 bundle-file hashes, runtime/kernel hashes, all numerical discrepancies, pricing snapshots and measurements. Raw candles, forecasts, model weights and SQLite copies remain ignored under `.serverless/`. The source bundle remained unchanged. No selected model was trained, promoted or substituted. Existing unit tests use disposable synthetic fixtures.

The actual built Linux image is `sha256:6a2f5164f62ae6962eb716d7afb09e7bf29648e8bff23720170298a9dc0c89f5`, 323,672,574 bytes uncompressed. Base image observed digest: `sha256:7c31cca92e55c00c09dd635f206373ef9116d1337712834a6a6a3eeabe94bbc2`. Rebuilding a mutable base tag need not reproduce that digest; a future release must record/review its own built image and dependency scan.

Frozen input SHA-256: `f8fb5ac0cf930918fd70f80ce49de0a281d8135cb58b73873c129f7bff025af3`. Bundle pin: `f24adc2a679b4146254f4991165a3c05f657515aecf4898c3cd957b8203f8462`. All **72 selected minute/objective models and eight selected daily models** match their original identities/checksums. The policy remains `local-development-ranking-v2-mae-first`, including its experimental labels and monthly unavailable outputs.

The container harness imports application code only from `/var/task`, mounts only itself, the selected bundle and frozen data, disables networking for replay, and exercises the real handler/publication path with a local CAS object-store surrogate. Across **54 invocations**, it compared **138,024 scalar fields** (2,556/invocation). Discrete fields, model IDs, labels, timestamps, predicted prices and classifications match exactly. There are **12 machine-precision numerical differences per invocation**, 648 in total: two XRP LSTM log returns and ten SOL/XRP logistic direction probabilities. Maximum absolute difference is **7.771561172376096e-16**, maximum relative difference **2.9040815213231704e-15**. All pass explicit absolute/relative `1e-12` tolerance. The evidence lists every differing field. Original kernel hashes match; platform numerical arithmetic is consistent with this tiny drift. No rounding or changed prediction logic conceals it. This is numerical parity, **not bitwise equality** or evidence of improved accuracy.

The daily frozen replay uses the original daily generator/verifier against a new online-backup SQLite copy. All **120 output fields match exactly** between Windows EC2 source code and Linux; all eight models, SQLite integrity and foreign keys pass. The complete daily pipeline also succeeded with actual public Binance from Linux in 14,344.515 ms handler time, peak RSS 180.230 MiB. This is local execution with surrogate S3, not a measured Fargate launch or worst-case deadline proof.

The optimized image's frozen mean cold/warm times are **5124.582/1604.168 ms**, **3970.478/1179.480 ms**, and **3552.458/1031.333 ms** at 1024/1536/2048 MiB. Frozen peak RSS is 203.770/203.820/203.750 MiB. Live Binance warm means are **10212.385/9791.644/9456.929 ms**; whole-process peak RSS is **210.406/212.180/210.695 MiB**. See [cost analysis](SERVERLESS_COST_ANALYSIS.md) for sample counts, measurement boundaries and projected expenses. These are local Docker quota proxies, not AWS billed durations.

| Release gate | Status | Remaining evidence |
| --- | --- | --- |
| Built Linux frozen replay, exact selections, original inference code | Closed with disclosed `1e-12` numerical tolerance | Literal execution on live EC2 was not performed; a strict deployed-machine comparison remains unverified |
| Container cold/warm memory and runtime; three sizing candidates | Closed locally | Lambda REPORT Init/Billed Duration/Max Memory Used, real S3 latency and representative sample distribution remain open |
| Duplicate/order/lease expiry/takeover, interrupted/recovered atomic minute publication | Closed in offline CAS/SDK regressions | Real S3 concurrent conditional writes, versioning and interruption integration remain open |
| Daily selected-only SQLite identity/integrity and inference | Closed locally | Actual finite Fargate launch, startup/RSS/deadline and recovery remain open |
| Reject stale/future/expired forecasts, source age and both formats | Closed in regressions | Multi-day Scheduler jitter/cold-start freshness and EC2 availability comparison remain open |
| IAM role/prefix/source-IP/distributed limiter review | Closed for reviewed template and offline matrix | Effective account policies, Access Analyzer, role simulation and deployed burst/contention tests remain open |
| A/B/C/D costs using observations and explicit shared allowances | Closed as a projection | Actual billed usage, remaining allowances, Vercel eligibility and cost benefit remain unverified |
| Production release / 24/7 availability equivalence | **Open; keep EC2** | All AWS/freshness/security blockers must be resolved before separately authorized cutover |

No AWS release gates were bypassed to satisfy the no-deployment instruction. The [runbook](SERVERLESS_DEPLOYMENT.md) gives exact local reproduction and future isolated validation steps.

## Remaining security and operational risks

The IAM evaluator supports the template's conditions and explicit-deny precedence; it is not AWS's policy engine and cannot establish effective account SCPs, permissions boundaries, session policies or resource policies outside the template. Mutation regressions reject broad API permissions and removal of immutable-write conditions. Versioning is enabled; generation/model objects require If-None-Match, heads require a conditional header, workers have no deletes. Real S3 behavior is still an integration gate.

Gateway source IP is accepted only from HTTP API v2 request context, forged forwarding headers are replaced, invalid IP events fail, and IPv6 clients share the existing /56 identity policy. There is no function URL. Distributed limiter failures block API data access; generic storage errors become a sanitized 500 while health stays 200. Contention exhaustion returns its configured 503. Bursts can exhaust API concurrency or S3 CAS retries and cause unavailable responses. Per-request S3 writes, including rejected requests, also create a cost-abuse surface; throttling is not a hard budget cap. Key names are visible to roles with ListBucket within this new bucket.

Dependency audit on 4 December reports **three affected production packages** (one critical, one high, one moderate) and **five affected workspace packages** (two critical, two high, one moderate). Production findings are `websocket-driver`, `mongoose` and `fast-xml-parser`; workspace also includes `cross-spawn` and `minimatch`. They predate these changes. The bundled guest Lambda source map contains none of those modules or optional Firebase/email providers; this reduces that entry point's exposure but does not clear the full repository or build supply chain. Dependency remediation is a separate tested change. The Linux image/Python dependency vulnerability scan and future ECR findings remain unresolved. No clean security sign-off is claimed.

Scheduler's 60-second precision and 1-minute target expiry can create fresh-forecast gaps despite a successful invocation. Binance may block a cloud location or impose backoff. Partial uploads create unreachable retained blobs; publication history grows with no deletion. A daily timeout preserves the prior complete head, which eventually becomes unavailable when stale. API health alone does not establish fresh forecast availability. These are material release risks, not reasons to loosen safeguards.
