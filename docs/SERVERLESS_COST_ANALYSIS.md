# Serverless monthly cost analysis

Review dated 4 December 2026; USD before tax, 30 days, Stockholm, x86-64 on demand. The observed EC2 reference supplied by the owner is $0.50/day, approximately **$15/month**. It is not a capacity test or an audited bill.

**Keep EC2 for now.** At the unchanged 2048 MiB default, measured-container projections do not establish gross paid-use savings. S3 + CloudFront is the strongest low-cost hosting candidate if unused allowances apply; Vercel Pro adds $20/month. Continuous fresh forecast availability, actual AWS durations, account eligibility and effective IAM remain release blockers. EC2 remains operational and billable throughout this review. Nothing was deployed or stopped.

## Measurements and inference expense

[Recorded evidence](serverless/measurements-2026-12-04.json) contains image/source hashes, all selected model IDs/checksums, numerical differences, measurements and price-list snapshots. Reproduce calculations with `python deploy/serverless/costs.py`. These are **projections from local Linux containers**, not actual Lambda/Fargate billing measurements.

Docker quotas were memory/1769 CPUs, following Lambda's proportional CPU allocation; 1769 MiB corresponds to one vCPU. This approximates CPU entitlement, not Lambda hardware, burst credits or startup. [AWS memory configuration](https://docs.aws.amazon.com/lambda/latest/dg/configuration-memory.html).

| Container memory | Frozen cold mean, 3 processes | Frozen warm mean / p95, 15 runs | Frozen peak RSS | Live cold, imports + handler | Live warm mean, 2 runs | Live process peak RSS | Projected minute compute/month |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1024 MiB | 5,124.582 ms | 1,604.168 / 1,885.094 ms | 203.770 MiB | 13,585.393 ms | 10,212.385 ms | 210.406 MiB | $7.38 |
| 1536 MiB | 3,970.478 ms | 1,179.480 / 1,475.918 ms | 203.820 MiB | 12,385.183 ms | 9,791.644 ms | 212.180 MiB | $10.60 |
| 2048 MiB | 3,552.458 ms | 1,031.333 / 1,165.595 ms | 203.750 MiB | 13,077.493 ms | 9,456.929 ms | 210.695 MiB | $13.67 |

Each frozen profile has three cold and fifteen warm invocations. The live samples use public Binance from local Docker Desktop, with a local S3 surrogate: one cold and two warm invocations per size. They are small sequential samples under changing network conditions, not statistically established AWS percentiles. Cold includes numerical/SDK imports and the first handler, excludes fixture-verification preflight, Docker startup, Lambda platform init and actual S3 latency. RSS is Linux `ru_maxrss`, a cumulative process high-water mark, not per-invocation AWS Max Memory Used. The highest live RSS includes report verification after inference.

Serial Binance retrieval originally measured 35,442.234 ms handler / 37,739.671 ms imports plus handler at 2048 MiB. Four bounded retrieval threads reduced this to 11,135.030 ms handler / 13,077.493 ms cold and 9,554.436 / 9,359.423 ms warm. Each optimized live cycle retained 16 requests, 1536 candles per symbol, 24 experimental price forecasts and 48 objective outputs. Original kernels, selected artifacts, closed-candle validation, 90-second safeguards and longest Retry-After backoff remain intact. These different live samples demonstrate local runtime improvement, not predictive accuracy improvement.

Monthly compute uses 43,200 cycles and an **assumed 1% cold frequency**: `43200 × memory_GiB × (0.01 × cold_seconds + 0.99 × warm_mean_seconds) × $0.0000166667`. The 2048 MiB average is 9.493135 seconds. The benchmark's deliberately high cold proportion is not used as a production frequency. Frozen compute alone would misleadingly suggest $1.18 / $1.30 / $1.52 per month; live network time dominates.

1024 MiB is a promising cheaper candidate, but the deployment default remains 2048 MiB until real Lambda and freshness validation. At 1024 MiB, option C would project $9.46 / $13.50 / $53.90 gross or $2.17 / $4.58 / $29.16 with fully unused allowances. These are alternatives, not an authorized or validated configuration change.

The complete live daily pipeline in Linux took **14,344.515 ms handler / 15,806.131 ms process plus handler**, peak RSS **180.230 MiB**, 78 surrogate S3 GETs and four PUTs. The offline eight-model replay took 1,704.519 ms and is not a full daily-job timing. Budget **two billed minutes/task** for the table, explicitly allowing unmeasured Fargate startup, image pull and S3 operations. One/two/26 billed minutes cost $0.02965 / $0.05930 / $0.77090 per month including public IPv4. The configured 25-minute job deadline is retained; a single fast observation does not establish its worst case or justify splitting SQLite transactions into Lambda stages.

## Rates and workload

Public price-list snapshots are included in the evidence: Lambda/Logs/ECS 25 November, HTTP API 23 November, S3 29 November, ECR 3 December, CloudFront 19 October 2026. No account billing or promotional credits were queried.

| Component | Rate used | Primary source |
| --- | --- | --- |
| Lambda | $0.20/million requests; $0.0000166667/GB-second | [Stockholm price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-north-1/index.json) |
| API Gateway HTTP API | $1.06/million | [Stockholm price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonApiGateway/current/eu-north-1/index.json) |
| S3 Standard | $0.023/GB-month; $0.005/1000 PUT; $0.0004/1000 GET | [Stockholm price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/eu-north-1/index.json) |
| Scheduler | $1/million before allowance | [EventBridge pricing](https://aws.amazon.com/eventbridge/pricing/) |
| CloudWatch Logs | $0.54/GB ingest; $0.028/GB-month storage | [Stockholm price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/eu-north-1/index.json) |
| Finite Fargate task | $0.0445/vCPU-hour + $0.0049/GiB-hour; 1 vCPU/2 GiB | [Stockholm price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/eu-north-1/index.json) |
| Public IPv4 | $0.005/hour | [VPC pricing](https://aws.amazon.com/vpc/pricing/) |
| API internet transfer | $0.09/GB budget before shared allowance | [API Gateway pricing](https://aws.amazon.com/api-gateway/pricing/) |
| Private ECR | $0.10/GB-month | [Stockholm price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECR/current/eu-north-1/index.json) |
| CloudFront pay as you go, European viewers | $0.085/GB; $0.012/10,000 HTTPS; SPA function $0.10/million | [Global price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudFront/current/index.json), [pricing](https://aws.amazon.com/cloudfront/pricing/pay-as-you-go/) |
| Vercel Hobby / Pro | $0 if eligible / $20 platform fee with one deploying seat | [Hobby](https://vercel.com/docs/plans/hobby), [Pro](https://vercel.com/docs/plans/pro-plan) |

Traffic assumptions remain explicit: 30 API calls/visitor, 50% forecast reads, average 20 KiB/API response; static 1 MiB/visitor and 10 CDN requests/visitor. This models mixed five-minute sessions, not an entitlement; long sessions, multiple panels, retries and bots increase traffic. Static transfer is 1.05 / 10.49 / 104.86 decimal GB. CloudFront assumes European viewers, 95% cache hits, one SPA rewrite per request, 0.05 GB origin storage and 100 upload PUTs/month; other geographies/cache misses change the result. Same-region AWS transfers and S3-to-CloudFront origin transfer are not billed again as internet egress. Public Binance downloads are inbound traffic.

API compute remains an **unmeasured** 250 ms at 512 MiB. Every call incurs limiter GET + conditional PUT; the 50% forecast mix adds two GETs per forecast call. Minute work measured 77 GETs cold, two warm and four PUTs; daily measured 78 GETs and four PUTs. Contention/retries/probes add requests. Budget 5 GB average publication/model storage, 1 GB ECR (compressed size unmeasured), 1 KiB combined API/gateway logs per call, 16 KiB/minute job and 64 KiB/daily job, 14-day log retention. These log volumes are budgets, not measurements.

## A/B/C/D comparison

All options keep the demo enabled continuously. Availability depends on the release gates, provider behavior and hosting quotas; no option promises zero cost or uninterrupted forecasts. C is a comparison only: no frontend bucket, CloudFront distribution, certificate or DNS record was created. Its future design would use a private S3 REST origin with OAC, a public ACM certificate, SPA rewrite/security headers and the same API origin. No API cache or forecast-validity extension is assumed.

Gross list-price projection, with **no unused AWS allowances**:

| Architecture | 1,000 visitors | 10,000 visitors | 100,000 visitors |
| --- | ---: | ---: | ---: |
| A. Vercel Hobby + AWS | $15.65 | $18.77 | Ineligible at modeled quota; $49.96 AWS alone |
| B. Vercel Pro + AWS | $35.65 | $38.77 | $69.96 |
| C. S3 + CloudFront + AWS | $15.75 | $19.79 | $60.20 |
| D. Existing EC2 observed reference | $15.00 | $15.00 | $15.00 |

D's larger-traffic entries repeat the present observed bill for comparison; throughput, CPU credits, bandwidth charges and capacity at those volumes are unverified. They are not scaling estimates.

Conditional projection with the **entire account allowances unused and applicable**:

| Architecture | 1,000 visitors | 10,000 visitors | 100,000 visitors |
| --- | ---: | ---: | ---: |
| A. Hobby, personal/non-commercial only | $8.46 | $10.87 | Ineligible at modeled quota; $35.43 AWS alone |
| B. Pro | $28.46 | $30.87 | $55.43 |
| C. S3 + CloudFront pay as you go | $8.46 | $10.88 | $35.45 |
| D. Existing EC2 reference | $15.00 | $15.00 | $15.00 |

The conditional calculation allocates **one** account-wide pool: Lambda 1 million requests/400,000 GB-seconds, Scheduler 14 million invocations, Logs 5 GB ingestion/storage and 100 GB applicable internet transfer. CloudFront separately includes 1 TB transfer, 10 million HTTP/S requests and 2 million function invocations, shared across distributions. It does not subtract the API's 100 GB from CloudFront again. Actual remaining eligibility is unknown; signup credits, API Gateway/S3 introductory offers and ECR trials are excluded. [Lambda](https://aws.amazon.com/lambda/pricing/), [Scheduler](https://aws.amazon.com/eventbridge/pricing/), [Logs](https://aws.amazon.com/cloudwatch/pricing/), [transfer](https://aws.amazon.com/api-gateway/pricing/), [CloudFront](https://aws.amazon.com/cloudfront/pricing/pay-as-you-go/).

Hobby requires personal non-commercial use and includes 100 GB fast transfer, 10 GB origin transfer and one million CDN requests. At 100,000 visitors the modeled transfer exceeds 100 GB and CDN requests reach the allowance with no headroom. Hobby can require waiting 30 days after exhausting usage, so it is unsuitable for an unconditional 24/7 requirement at that volume. A does not silently switch to Pro; B is the paid alternative. Pro's $20 usage credit is not transferable to AWS; static usage fits the modeled plan and the platform fee remains $20. CloudFront C uses **pay as you go**, so overages are billed rather than relying on the distinct flat-rate Free plan's quota. [Vercel limits](https://vercel.com/docs/plans/hobby).

## Paid component detail and sensitivity

Common AWS backend/ML costs underlying A and B; C adds frontend origin/CDN charges:

| Monthly item | 1,000 | 10,000 | 100,000 |
| --- | ---: | ---: | ---: |
| Lambda requests | $0.01464 | $0.06864 | $0.60864 |
| Lambda compute, API + minute | $13.73264 | $14.29514 | $19.92015 |
| HTTP API | $0.03180 | $0.31800 | $3.18000 |
| S3 storage | $0.11500 | $0.11500 | $0.11500 |
| S3 requests, including limiting | $1.08706 | $2.65306 | $18.31306 |
| Scheduler | $0.04323 | $0.04323 | $0.04323 |
| CloudWatch Logs + retention | $0.40953 | $0.56244 | $2.09156 |
| Fargate daily compute | $0.05430 | $0.05430 | $0.05430 |
| Fargate IPv4 | $0.00500 | $0.00500 | $0.00500 |
| API internet transfer | $0.05530 | $0.55296 | $5.52960 |
| ECR | $0.10000 | $0.10000 | $0.10000 |
| **AWS subtotal** | **$15.65** | **$18.77** | **$49.96** |
| C frontend CDN/origin, gross | $0.10398 | $1.02494 | $10.23455 |
| C frontend origin, unused CDN allowances | $0.00185 | $0.00365 | $0.02165 |

Every additional average minute-worker second at 2048 MiB costs **$1.44/month** gross. Five/ten/fifteen/thirty/80 seconds produce $7.20/$14.40/$21.60/$43.20/$115.20 minute compute alone. Budget unmeasured S3/platform latency and provider variability; the table is not a spending cap. At 100% cold frequency the observed 2048 MiB sample alone implies $18.83/month minute compute. A timeout-heavy workload can cost much more while returning unavailable forecasts. Global throttles and per-client limiting do not guarantee a maximum bill.

At three million API calls, the limiter's GET/PUT pair alone costs $16.20/month before contention. A future limiter redesign needs equivalent distributed security semantics and a separate measured comparison. Cadence, source freshness, forecast expiry and model quality are not reduced for savings. Publications add approximately 4 GB/month retained history ($0.09/month additional storage per accumulated month); no model/publication deletion is planned. Extra environments, logs, image versions, builds, seats, alarms, queries and abuse add costs.

One continuously allocated EC2 IPv4 costs $3.60/month; two-minute daily Fargate allocations project $0.005/month. The potential $3.595 difference is already part of an aggregate comparison if the supplied $15 contains IPv4: never add it again. Retained EBS, snapshots and idle addresses may remain billable after a future retirement. **This task realizes no EC2 or IPv4 savings.** During any future authorized parallel validation, add the still-running EC2 bill to serverless expenses.

Release decision: finish [AWS timing, effective IAM and freshness gates](SERVERLESS_DEPLOYMENT.md) before choosing a memory size or hosting option. With cost primary, use C as the next comparison candidate and retain D until savings and 24/7 forecast availability are demonstrated.
