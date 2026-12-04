# Serverless monthly cost analysis

Planning estimate dated 4 December 2026, USD before tax, 30-day months, Stockholm `eu-north-1`, x86-64 on demand. No resources were deployed and no billing account was queried. The observed EC2 spending supplied for this task is approximately **$0.50/day = $15/month**, not an independently audited invoice.

At low traffic, serverless can save money **if** the demo qualifies for Vercel Hobby and unused AWS allowances. With Vercel Pro and paid usage, the proposed stack is more expensive than the observed current bill. No zero-cost promise is justified. Continuing to run EC2 means its bill remains payable during validation and rollback availability.

## Rates and workload assumptions

`deploy/serverless/price_snapshot.py` reads the public AWS regional price lists; `deploy/serverless/costs.py` reproduces all estimates below. Regional list publications read on this date were 23–29 November 2026, with ECR dated 3 December. These are API Gateway **HTTP** API rates, not the $3.50/million REST API rate.

| Item | Planning rate | Primary source |
| --- | --- | --- |
| Lambda requests | $0.20/million | [Stockholm price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-north-1/index.json) |
| Lambda x86 compute | $0.0000166667/GB-second | Same Lambda regional list |
| HTTP API | $1.06/million, first tier | [Stockholm HTTP API price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonApiGateway/current/eu-north-1/index.json) |
| S3 Standard | $0.023/GB-month; PUT $0.005/1,000; GET $0.0004/1,000 | [Stockholm S3 price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/eu-north-1/index.json) |
| Scheduler | $1/million before the 14-million monthly allowance | [EventBridge pricing](https://aws.amazon.com/eventbridge/pricing/) |
| CloudWatch Logs | $0.54/GB ingestion; $0.028/GB-month storage | [Stockholm CloudWatch price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/eu-north-1/index.json) |
| Fargate Linux x86 | $0.0445/vCPU-hour + $0.0049/GiB-hour | [Stockholm ECS price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/eu-north-1/index.json) |
| Public IPv4 | $0.005/hour | [VPC pricing](https://aws.amazon.com/vpc/pricing/) |
| API internet egress | Budget $0.09/GB before shared transfer allowance | [API Gateway pricing](https://aws.amazon.com/api-gateway/pricing/) |
| Private ECR images | $0.10/GB-month | [Stockholm ECR price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECR/current/eu-north-1/index.json) |
| Vercel Pro | $20/month, one deploying seat | [Pro plan](https://vercel.com/docs/plans/pro-plan) |

Assumed usage, **not measured AWS performance**:

- 30 API requests per monthly visitor, representing a mixed session of about five minutes: market/candle polling is every 60 seconds and each visible forecast query polls every 15 seconds. The estimate uses a 50% forecast-request mix across pages; opening both forecast formats or switching coins raises it. A visitor is not a billing unit; long sessions and retries increase requests. Average response 20 KiB; static frontend transfer 1 MiB/visitor with 10 CDN requests/visitor.
- API: average billed 250 ms at 512 MiB, including S3 limiting and warm-instance market cache effects.
- Minute ML: 43,200 invocations/month at 2 GiB and **5 seconds average billed duration**, including an assumed 1% artifact-cache miss rate. Local offline inference was 1.81 seconds warm and 5.22–5.97 seconds in cold processes; AWS initialization, model downloads and live Binance requests are unmeasured. The five-second planning input must be replaced with AWS billed-duration measurements.
- Daily ML: 30 tasks at 1 vCPU / 2 GiB, budgeting 26 billed minutes/task including startup. This is a conservative timeout-based budget, not observed execution time. Default Fargate ephemeral storage is sufficient; no extra storage allocation is billed.
- Every API call performs one limiter GET and one conditional PUT. Half of API calls read forecasts, adding two GETs each. Background minute work uses two GETs, four PUTs and an allowance of 75 model GETs on 1% cold invocations; daily work budgets 79 GETs and four PUTs. CAS conflicts, failed jobs, extra probes and deployment uploads are additional.
- S3 average stored capacity 5 GB; ECR 1 GB; combined API/gateway logs 1 KiB/request; minute logs 16 KiB/run; daily logs 64 KiB/run. Log storage budgets an uncompressed 14/30 month of ingestion, conservatively ignoring compression savings.
- No provisioned concurrency, NAT gateway, ALB, API custom-domain charge, continuously running task, database charge or paid analytics add-on. Vercel's included CDN capacity covers the modeled static traffic on Pro. S3/Lambda/ECR transfers inside the same region are not counted again as internet egress.

## Gross paid-use comparison

This table applies list prices before shared AWS allowances, promotional credits or trials. The Vercel row uses the paid Pro plan at all traffic levels. Rounding is display-only.

| Monthly item | 1,000 visitors | 10,000 visitors | 100,000 visitors |
| --- | ---: | ---: | ---: |
| API requests | 30,000 | 300,000 | 3,000,000 |
| Vercel Pro | $20.00 | $20.00 | $20.00 |
| Lambda requests, API + minute | $0.01 | $0.07 | $0.61 |
| Lambda compute, API + minute | $7.26 | $7.83 | $13.45 |
| HTTP API | $0.03 | $0.32 | $3.18 |
| S3 storage | $0.12 | $0.12 | $0.12 |
| S3 requests, including distributed limiting | $1.09 | $2.65 | $18.31 |
| EventBridge Scheduler, gross | $0.04 | $0.04 | $0.04 |
| CloudWatch Logs ingestion + retention | $0.41 | $0.56 | $2.09 |
| Finite Fargate daily tasks | $0.71 | $0.71 | $0.71 |
| Fargate public IPv4 | $0.07 | $0.07 | $0.07 |
| API internet data transfer | $0.06 | $0.55 | $5.53 |
| ECR storage | $0.10 | $0.10 | $0.10 |
| **Serverless total** | **$29.89** | **$33.01** | **$64.20** |
| Current observed EC2 reference | $15.00 | $15.00 | $15.00 |
| Difference from that reference | +$14.89 | +$18.01 | +$49.20 |

The EC2 row is a reference at current observed usage, not a claim that the existing instance can sustain 100,000 visitors. Gross AWS-only costs excluding Vercel are $9.89 / $13.01 / $44.20.

## Conditional allowance scenario

The following alternate totals assume the AWS account has its **entire** applicable monthly allowances unused: one million Lambda requests, 400,000 Lambda GB-seconds, 14 million Scheduler invocations, 5 GB Logs ingestion/storage, and 100 GB shared internet transfer. These allowances are shared with other workloads and their applicability must be checked for this account. The table does not use expiring signup credits, the API Gateway introductory million-request allowance, S3 introductory benefits or ECR trial storage. [Lambda allowance](https://aws.amazon.com/lambda/pricing/), [Scheduler allowance](https://aws.amazon.com/eventbridge/pricing/), [CloudWatch allowance](https://aws.amazon.com/cloudwatch/pricing/), [transfer pricing](https://aws.amazon.com/api-gateway/pricing/).

Vercel Hobby is limited to personal, non-commercial use and includes 100 GB transfer and one million CDN requests. Modeled static transfer is 1.05 / 10.49 / 104.86 GB, so this scenario switches to Pro at 100,000 visitors. That scenario would also be close to request limits. Commercial use requires Pro at every traffic level. [Hobby limits and eligibility](https://vercel.com/docs/plans/hobby).

| Conditional result | 1,000 visitors | 10,000 visitors | 100,000 visitors |
| --- | ---: | ---: | ---: |
| Hosting used | Hobby | Hobby | Pro |
| **Serverless with unused allowances** | **$2.70** | **$5.12** | **$49.67** |
| With Pro required at all traffic levels | $22.70 | $25.12 | $49.67 |
| Potential difference vs $15 EC2, Hobby where eligible | -$12.30 | -$9.88 | +$34.67 |

These are conditional savings after a future retirement decision. With EC2 retained, add its approximately $15/month to any active serverless validation environment; two active serverless environments add their own scheduled workloads. A disabled schedule incurs no inference invocations, but retained objects and images still cost money.

## Sensitivity and savings limits

At 2 GiB, every extra average second per minute invocation costs approximately **$1.44/month** before allowances. Minute compute alone is $1.44 / $7.20 / $21.60 / $43.20 at 1 / 5 / 15 / 30 seconds. The 80-second timeout is not the average used in these estimates. Never reduce cadence or raise the 90-second freshness threshold to make the bill look smaller.

At 100,000 visitors, 30 → 120 API calls/visitor would multiply the traffic-dependent components by four. S3 rate limiting is intentionally simple and database-free, but at 3 million calls its GET/PUT component alone is about $16.20/month before contention. Revisit that design after measurements; API Gateway global throttling alone does not replace per-client limits. Longer sessions, bot traffic and concentrated bursts can exceed both estimates and configured throughput.

Minute publications of about 80 KiB/run add roughly 3.54 GB/month before daily state and head versions. Budget about 4 GB/month of retained history growth, or approximately $0.09 more monthly storage expense for each accumulated month. No publication/model deletion is included. Image sizes, log volume, cold-cache frequency, retries, readiness probes, build usage and additional Vercel seats must be measured separately. Logs Insights queries and optional alarms/notifications are not provisioned or budgeted here. No domain-registration fee change is assumed.

One continuously allocated EC2 IPv4 address costs $3.60 per 30-day month. The modeled Fargate address costs $0.065, giving a possible future IPv4 reduction of about $3.54. Do not add $3.60 to the supplied $15 if it is already included. Compute savings cannot be precisely separated from the supplied aggregate without billing evidence; retained EBS, snapshots and idle Elastic IPs can remain billable after any future stop. **This task stops nothing, releases nothing, and realizes no EC2/IPv4 savings.**

Before a production decision, run the freshness and duration gates in [SERVERLESS_DEPLOYMENT.md](SERVERLESS_DEPLOYMENT.md), replace planning durations with actual billed measurements, confirm account allowances and Vercel eligibility, and compare the resulting bill against the same period of EC2 usage.
