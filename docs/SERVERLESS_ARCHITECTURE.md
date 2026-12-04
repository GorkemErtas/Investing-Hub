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

The image contains an explicit runtime source allowlist, no artifacts, and no `train.py`. Numerical package versions match the existing inference requirements. `python-dateutil` is 2.9.0.post0 in the serverless image because botocore requires `<3`; the original requirements are unchanged. Frozen-input parity was checked with this version. Linux Python 3.13 wheel/dependency resolution passed; an actual image build is still required.

Publication layout:

```text
publications/minute/current.json          # one fenced head for BOTH minute formats
publications/minute/generations/<uuid>/forecasts-v2.json
publications/minute/generations/<uuid>/objective-forecasts.json
publications/daily/current.json           # fenced head for publication + SQLite state
publications/daily/generations/<uuid>/predictions.json
publications/daily/generations/<uuid>/state.sqlite3
```

A job conditionally acquires the head's lease, preserving the previous complete generation for readers. It writes immutable generation objects before committing one head with `If-Match`. The random lease owner changes the ETag, fencing timed-out writers after a takeover. Completed scheduled slots reject duplicates and older events; a failed job can release its own lease for a retry. A crash leaves the old complete generation visible until the lease expires. A successful minute commit exposes both forecast formats together. S3 conditional writes provide the compare-and-swap boundary; multi-object uploads alone would not. [AWS conditional-write semantics](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html).

Readers fetch the head on every read, bound sizes and key prefixes, verify object and envelope SHA-256 checksums, pin model identity, then call the existing Zod schemas and freshness logic. No cache extends forecast validity. Daily publication verification still runs against SQLite before upload; the immutable state SHA and the original registry size/mtime stamp are bound into the same generation. The API verifies this attestation instead of performing a local filesystem `stat`. It does not download the SQLite file per request. IAM restricts publication writes to the corresponding inference role.

## Scheduling and freshness

The minute schedule remains `rate(1 minute)` with the flexible window OFF, retries disabled, async event age capped at 60 seconds, one reserved concurrent execution, and an 80-second function timeout. Event timestamps older than 60 seconds or in the future are rejected. The S3 lease lasts 85 seconds. Cold-start artifacts are checksum-verified in `/tmp`; warm executions reuse only exact pinned bytes. Both engines use the existing 1,536-candle objective history and provider.

**The 90-second reader limit is unchanged.** Publication generation time, input age, per-horizon target expiry, future confirmation, monthly unavailability, probability and volatility safeguards remain enforced. A late or failed cycle results in an explicit stale/unavailable response, with no fabricated fallback.

EventBridge Scheduler has 60-second precision even with its flexible window disabled. Consequently this design does **not** establish continuous freshness equivalent to the existing minute-aligned EC2 worker. Cold starts, provider latency, source-candle boundaries and retries can reduce availability further. Production cutover is blocked until an isolated soak measures end-to-end fresh availability against the EC2 baseline. If that gate fails, keep EC2; do not widen the 90-second threshold or claim that one-minute scheduling is an equivalent guarantee. [Scheduler precision](https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html).

The daily job remains scheduled at 00:15 UTC / 03:15 Europe/Istanbul. Existing stages are `sync → validate → reconcile → predict → verify`; none trains or selects models. The daily pipeline has a 25-minute bound while Lambda's execution ceiling is 15 minutes. The stages share mutable SQLite state, transaction boundaries and publication stamps. Without measured stage timings and a restart-safe checkpoint protocol, splitting them into separate Lambda invocations is not justified. The implementation therefore uses one finite Fargate task, with a 1,500-second subprocess deadline and a 1,560-second fenced lease. It downloads verified prior state into disposable local storage, checks selected identities before and after execution, and publishes a new immutable snapshot only on complete success. It never creates a continuously running service. [Lambda limits](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html).

## Resource controls and operations

- API: 512 MiB, 15 seconds, concurrency 10; HTTP API 10 requests/second and burst 20. These are initial limits, subject to burst/load validation before cutover.
- Persistent per-client limiting: 120 requests per 60-second window, matching the existing first-request window behavior. S3 ETag comparisons prevent lost increments between environments. Both successful and failed requests count. At most eight contention attempts start within a four-second retry budget, with individual S3 requests capped separately; failures are closed, with no in-memory fallback. There are no account endpoints enabled that require a second distributed limiter.
- Fargate: 1 vCPU / 2 GiB, no listener or ingress, read-only root with writable disposable `/tmp`.
- All CloudWatch groups retain 14 days. Only **new request-counter objects** and their old versions expire after a day; immutable model/publication/state objects are preserved. Publication storage therefore grows over time.
- Health remains `/api/health`. Lambda-only `/api/ready` verifies all three publication dependencies, pinned models, integrity, and publication-age bounds. A legitimate model-level unavailable state is not proof of predictive validity; readiness is a dependency check.
- Roles have prefix-scoped S3 object permissions, bounded log writes and exact invocation/task permissions. `ListBucket` is granted only on this new bucket so S3 returns 404 for absent initial heads/counters; it does not grant model-object reads to the API. Scheduler trusts are restricted to this account and schedule group. The ECR authorization-token action needs `Resource: '*'`; repository reads and `iam:PassRole` are scoped. No secrets are baked into source or browser builds.
- Lambda logs elapsed time, cold-start state and process peak RSS; CloudWatch REPORT adds initialization, billed duration and Max Memory Used. Daily tasks log elapsed time, exit code and child peak RSS without adding Container Insights charges. Failed schedules/tasks require operator review and an explicit retry; no hidden automatic retraining or catch-up loop exists.

## Verification evidence and outstanding gates

Local verification on Windows, Python 3.13.14 and Node 26.13.0:

| Check | Result |
| --- | --- |
| Existing JS tests plus migration tests | Shared, backend and frontend suites pass; isolated Mongo integration tests require an unavailable test server |
| Existing and new Python tests | 118 pass, including selected-policy, inference, leases, SDK conditional writes, stale events, publication integrity and isolated image-source imports |
| Existing browser integration tests | 29 pass |
| Type checks, app build, Lambda bundle | Pass |
| SAM/CloudFormation lint in eu-north-1 | Pass for application and registry templates |
| Offline IAM/security guardrails | Pass; not an AWS Access Analyzer or effective-permission result |
| Linux dependency/wheel resolution | Pass; Docker engine unavailable locally |
| Frozen local market-data replay | Exact equality of every output field between EC2 inference **source code** and serverless wrapper: 24 experimental price forecasts, 48 available objective outputs |
| Local cold-process benchmark, 3 runs | 5.22 / 5.61 / 5.97 seconds wall time, 181.94–182.64 MiB sampled peak process-tree RSS; warm inference 1.81 seconds |

Replay input SHA-256: `f8fb5ac0cf930918fd70f80ce49de0a281d8135cb58b73873c129f7bff025af3`. The harness verifies frozen partition checksums, identical input data and the exact selected artifact bytes. It does not measure predictive accuracy. Local reports, raw inputs, generated bundles and runtime state stay ignored under `.serverless/`.

No comparison has been made against execution on the live EC2 machine, and no AWS cold-start/memory numbers are available. Local timing excludes AWS initialization, S3 transfer and live provider latency. The CI job adds a Linux image build and import smoke check without deployment. Actual container execution, AWS adapter smoke tests, IAM Access Analyzer/simulation, daily end-to-end timing, provider reachability from Stockholm, cold-start/load tests, and the 90-second freshness soak remain release gates. The npm audit also reports existing workspace advisories in optional/private-service and development dependencies; they are not a clean security sign-off. The new guest bundle does not import those private-service providers. No production cutover or accuracy improvement is claimed.
