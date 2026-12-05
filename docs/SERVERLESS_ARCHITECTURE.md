# AWS portfolio demo architecture

**Final review, 5 December:** [readiness report](SERVERLESS_FINAL_READINESS_REVIEW.md). Both runtime roles now restrict ListBucket by `s3:prefix`; exact-key probes preserve missing-object initialization while permission failures stay closed. All object operations and historical artifacts remain intact. The IAM matrix has 144 cases; local validation is now 141 Python tests, 205 JavaScript tests (two local Mongo skips), and 32 web browser tests. LIST probes raise conditional manual cost estimates to $0.0117 / $0.0559 / $0.4972. Concurrency/CloudFront alternatives remain unverified and unapplied; account blockers persist.

Status: review implementation on `feature/serverless-aws`, 4 December 2026. This replaces the continuous-inference migration strategy. The purpose is a publicly accessible recruiter demo with minimal idle cost. Nothing has been deployed, merged or removed; production EC2 and DNS remain unchanged.

Authenticated [account inspection](SERVERLESS_AWS_ACCOUNT_REPORT.md) now blocks execution: the account is FREE/ACTIVE and excluded from CloudFront flat-rate plans; Lambda quota 10 cannot support the template's reservation while leaving 100 unreserved; the inspection user has ReadOnlyAccess and selected regional/organization-policy denies. The architecture below is the proposed target, not a deployable configuration for the current account mode. No account-plan, quota, IAM or infrastructure change was made.

## Final architecture

```mermaid
flowchart LR
  Visitor --> CDN[CloudFront FREE plan / HTTPS]
  CDN --> OAC[Origin Access Control]
  OAC --> Static[Private S3: React / Vite]
  Visitor --> Gateway[API Gateway HTTP API]
  Gateway --> API[Node.js 24 Lambda / Express]
  API --> Market[Binance public quotes / candles]
  API --> Data[Private S3: JSON snapshots / request counters]
  Operator[Authorized operator] --> Prepare[Local selected inference / validation]
  Prepare --> Data
  Operator -. optional IAM invocation .-> Refresh[Python Lambda / no schedule]
  Refresh --> Market
  Models[Private S3: pinned selected artifacts] --> Refresh
  Refresh --> Data
```

`template.yaml` is the Stockholm SAM API stack. `frontend.yaml` is a separate `us-east-1` CloudFormation stack for the private static bucket, OAC, CloudFront functions, its required global WAF ACL and explicit `AWS::PricingPlanManager::Subscription` with `PlanTier: FREE`. A non-exportable public ACM certificate in us-east-1 supplies the final hostname; previews use CloudFront's certificate. The frontend calls the reviewed HTTPS API origin directly, so authenticated gateway source-IP handling stays intact.

The default backend has seven declared resources; the frontend has eight. SAM also creates its API stage and invocation permission. Optional inference adds three declared resources and, only when explicitly provisioned, a separate ECR repository. There is no ECS task/cluster/service, EC2, scheduler, NAT gateway, ALB, RDS, MongoDB, provisioned concurrency, database service or Vercel deployment in the target. API concurrency 3 and refresh concurrency 1 are execution caps, not paid warm capacity. API throttling is 5 requests/second with burst 10, preserving the distributed 120/client/minute limit. Logs retain seven days.

## Portfolio snapshots and unchanged live safeguards

`VITE_PORTFOLIO_DEMO=true` selects the historical UI. The release builder requires the exact Stockholm API origin and enables that mode explicitly. The original forecast controls, objectives, probabilities, price projections, model identities, evaluations, localization and monthly unavailability remain. Charts, technical analysis, live quotes/candles, learning pages and browser-persisted guest portfolios keep their existing behavior. No account database is needed.

`GET /api/demo/snapshots` is a new strict contract with `availability: historical_only`. It returns the original three validated publications under `recordedMinute`, `recordedObjectives` and `recordedDaily`. The response is not a live forecast contract. The API verifies envelope/object checksums, the configured model pin, full shared schemas, daily registry attestation and nonfuture publication times. It captures the minute head once, so concurrent refresh cannot mix the two minute formats. A missing/corrupt dependency returns a sanitized 503.

Historical outputs always have an explicit disclosure and original UTC generation/as-of time; expired source/target windows receive an expired label. Replay examples use the frozen input's historical as-of clock, not the wall clock at preparation. The local snapshot manifest separately records actual `preparedAt`. This is educational replay evidence, never a claim that a forecast was freshly generated or prospectively validated. The UI does not restamp data, hide unavailable rows or invent prices.

The new UI shares one snapshot query across coins, objectives and daily cards. It has no automatic snapshot polling; reload fetches saved JSON and does not invoke ML. Production-browser tests verify one initial snapshot request across eight daily cards and no background snapshot requests across market polling. Live Binance requests still refresh every 60 seconds. Original `/api/v2/forecasts`, `/api/v3/forecasts` and daily endpoints retain their existing expiry behavior, including the 90-second source/publication checks. They reject stale numeric forecasts. Outside portfolio mode the existing frontend path is unchanged.

Readiness now means valid pinned historical publications are readable in portfolio mode, rather than requiring a continuously fresh prediction. `/api/health` remains a lightweight guest health endpoint. Public availability and live market reachability must still be verified after a separately authorized isolated deployment.

## Preparation and refresh policy

Default: prepare and validate examples locally, publish once, then refresh manually when useful for a demonstration or model/data release. `prepare_snapshots.py` opens the selected bundle read-only, performs frozen inference without fitting, creates a NEW selected-only SQLite copy for daily replay, verifies it and writes checksum envelopes. `publish_snapshots.py` validates selected identities, original daily attestation and all three real shared schemas before writing S3. No training, ranking, promotion or source database modification occurs.

All 72 minute/objective selections and eight daily selections retain MAE-first policy `local-development-ranking-v2-mae-first`, checksums, versions, experimental labels and existing evaluation results. Unselected candidates never enter the model bundle/image. The verified bundle has 76 files totaling 15,722,603 bytes. Model objects are pinned under `models/<manifest-sha256>/`; the API cannot read or modify them.

Optional: `EnableInference=true` provisions a Python container Lambda at 1024 MiB, timeout 80 seconds, concurrency 1. It refreshes only the short-horizon publications using the existing kernels, 1536-candle validation and bounded four-thread provider retrieval. It has no public endpoint, function URL or scheduled trigger. Only an operator with an exact `lambda:InvokeFunction` permission can call it. Both formats publish atomically through the existing fenced head. After weeks of inactivity, Lambda may first reject an invocation while reoptimizing its container; the operator waits for Active and invokes with a new timestamp. Saved snapshots and the frontend remain independent of that operation.

A daily refresh is sufficient for a historical portfolio display, but provides little benefit over manual publication. Short-horizon forecasts would expire for nearly the whole day even with that schedule. The daily pipeline's configured 25-minute bound is still greater than Lambda's 15-minute ceiling; its one observed 15.8-second local run does not prove a safe bound. It is not deployed in Lambda or Fargate. Daily examples are prepared locally. Legacy daily replay/task helpers and their integrity tests remain in source for evidence; no deployed resource invokes them. No EventBridge schedule is included because the demo remains inspectable without one.

## Security and publication integrity

The two application S3 buckets block public access, use encryption/versioning and retain objects. Static reads are permitted only to the designated CloudFront distribution through signed OAC requests. A CloudFront request function rewrites known SPA routes; absent assets/API paths are not disguised as HTML. A response function supplies CSP, HSTS and other security headers, using only the reviewed API origin. This avoids custom cache/response policies unavailable in the Free tier. The plan-required WAF ACL has a viewer-IP rate rule; it protects static delivery, not the directly called API.

API IAM reads only two publication heads and the three JSON blob patterns, writes only request counters, and cannot invoke inference, modify publications/models or read SQLite. The optional worker reads only its pinned manifest/local models and writes only `publications/minute/*`. Operator publication credentials are separate and never shipped to browsers. ListBucket is limited to the new data bucket for safe missing-key handling; key-name discovery remains a documented permission.

Gateway v2 source IP replaces spoofed forwarding headers. IPv6 uses the existing /56 grouping. S3 CAS makes per-client limits persistent across instances; storage failure fails closed. Conditional creation is mandatory for model/generation blobs; heads require conditional writes. Durable attempted-slot ordering, lease expiry/takeover fencing, immutable generations and retained versions remain. Operator retries can resume after daily commit without republishing a conflicting same-slot generation. Only counter objects expire; model/publication/state history is retained and grows.

## Evidence and remaining release gates

The original [measured Linux evidence](serverless/measurements-2026-12-04.json) is retained unchanged: 54 frozen container invocations, 138,024 scalar comparisons, all 80 identities and 76 file checksums. Twelve machine-precision differences per output have maximum absolute error 7.771561172376096e-16; discrete fields/prices/classes match. Daily's 120 fields match exactly. This compares original EC2 source in isolation, not execution on the production host, and establishes no accuracy improvement.

The new local precomputed bundle matches every field of that Windows EC2-source minute/objective reference and all 120 daily forecast fields exactly. Envelopes measured 29,397 / 66,395 / 6,079 bytes; the daily SQLite copy is 7,364,608 bytes. All three shared schemas and selected/daily integrity checks pass. Raw outputs and databases remain ignored.

At 1024 MiB, prior Linux container measurements were 13,585.393 ms cold with live Binance, 10,212.385 ms warm mean and 210.406 MiB process peak RSS (one cold/two warm). Frozen mean cold/warm was 5,124.582/1,604.168 ms, peak 203.770 MiB (three cold/fifteen warm). These are local Docker CPU/memory proxies, not Lambda billed measurements. The API's 250 ms average and optional refresh's 20 seconds are explicit cost budgets.

Local JavaScript validation passed 204 tests (53 shared, 130 backend, 21 frontend); two Mongo tests require the isolated CI service. Type checks, lint, app/API builds and packaged Lambda health/CORS smoke passed. The first concurrent run hit an unchanged account-test timeout under CPU load; a serial full rerun passed without increasing timeouts.

Validation and exact commands are in [deployment](SERVERLESS_DEPLOYMENT.md); calculations are in [cost analysis](SERVERLESS_COST_ANALYSIS.md). The 5 December local Python suite has 141 tests, including 27 serverless regressions and five preflight tests. Regional lint covers all three templates; the IAM matrix has 144 applicable cases after expanding prefix/isolation/object-operation coverage. Existing lease/daily/schema/security tests were retained, with snapshot/Free-plan/OAC/edge/cost/recovery tests. Browser coverage includes the existing 29 tests plus three production portfolio tests.

| Gate | Status |
| --- | --- |
| Local precomputed output/schema/selection integrity | Passed; unchanged original artifacts and policy |
| Historical expiry labels and separate live contracts | Passed in API and production-browser regressions |
| No continuous compute/schedules/ECS in target | Passed structural checks; inference disabled by default |
| Private frontend/OAC/Free subscription/edge functions | Passed offline checks and regional lint; AWS activation not executed |
| CloudFront Free eligibility and ACTIVE subscription | Blocked: inspected AWS account is FREE/ACTIVE; subscription listing denied; no activation attempted |
| Lambda concurrency and deployment identity | Blocked: quota 10 versus reserved API 3 / unreserved minimum 100; read-only user cannot deploy; selected us-east-1 actions explicitly denied |
| AWS API, Binance reachability, S3 permissions and effective IAM | Open: isolated cloud smoke, negative-role tests and Access Analyzer required |
| Optional Lambda timing/image scans | Open if inference is enabled; source parity/container feasibility already measured |
| DNS/certificate/domain cutover | Not performed; requires separate review and authorization |

Known dependency advisories from the previous 4 December audit remain documented: three affected production packages and five in the workspace, including critical findings outside the bundled guest path. The prior guest source map excluded those modules; this is not a repository-wide security clearance. Effective account IAM, image/Python vulnerability scans, provider availability, API burst behavior and actual billing still need validation. Direct API calls remain a cost-abuse surface despite throttling; Free CDN pricing does not cap origin costs. The continuous-freshness equivalence gate is intentionally retired by the new historical-demo requirement, not falsely reported as passed.
