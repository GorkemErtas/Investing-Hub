# AWS portfolio demo cost analysis

Updated 5 December 2026; USD before tax, 30-day months. Target: $0-2/month for an infrequently visited portfolio demo. **The proposed design conditionally projects approximately $0.0117 / $0.0559 / $0.4972 per month for 10 / 100 / 1,000 visits**, including the new missing-key LIST allowance, assuming an eligible ACTIVE CloudFront Free subscription and pricing backend usage without free-tier allowances. These are estimates, not AWS bills. Authenticated [account inspection](SERVERLESS_AWS_ACCOUNT_REPORT.md) reports FREE/ACTIVE account mode, which blocks flat-rate eligibility: these future projections are not currently deployable in this account. The observed EC2/IPv4/EBS gross baseline is now **$20.824/30 days before credits**, rather than the earlier owner-reported ~$15 budget; December's recorded charges are currently offset by credits. No savings have been realized. The [final review](SERVERLESS_FINAL_READINESS_REVIEW.md) evaluates concurrency and CloudFront alternatives without enabling or pricing them as the deployed design.

## Recommended operating model

Publish verified historical snapshots manually. Run no inference on page views, no periodic inference worker and no scheduled refresh. Keep the API available on request for live Binance quotes/candles and existing guest functionality. Optional IAM-only Lambda refresh can be enabled later without exposing an anonymous refresh endpoint. The site remains enabled day and night; model outputs are explicitly historical rather than represented as continuously fresh.

`python deploy/serverless/costs.py` reproduces the tables. `--legacy` reproduces the superseded continuous-worker/Vercel comparison, retained alongside the earlier measurements for auditability. The old 43,200 monthly inference calls, finite daily Fargate tasks and Vercel fees are absent from the new totals.

## Resource and workload assumptions

| Resource | Default | Optional refresh |
| --- | --- | --- |
| Private S3 application buckets | Static frontend; selected models/publications/request counters | Same buckets |
| CloudFront | One active $0 FREE subscription, OAC, two functions and required associated WAF ACL | Same |
| HTTPS | Non-exportable public ACM certificate; existing domain | Same |
| API Lambda | Node 24, 512 MiB, 15-second timeout, concurrency cap 3 | Same |
| Inference Lambda | Not provisioned | 1024 MiB, 80-second timeout, cap 1; zero provisioned concurrency |
| Scheduler / Fargate / EC2 / NAT / database service | None | None |
| Logs | Seven-day API/Lambda/gateway retention | Seven-day refresh logs |
| ECR | None | Budget 1 GB of retained images, $0.10/month |

Assume 30 API calls/visit, 20 KiB average response, 1 MiB static transfer and ten CDN requests/visit. One historical snapshot response per visitor needs five publication GETs: a single minute head, both minute blobs, daily head and daily blob. API calls each incur one distributed limiter GET and conditional PUT. Live market/candle polling remains every 60 seconds; snapshot polling is disabled. Actual sessions, retries and reloads vary.

Prefix-conditioned listing may make missing GETs return 403. The adapters then issue one full-key `ListObjectsV2` probe with MaxKeys=1; existing readable keys need none. Budget conservatively one LIST per API call, two manual publication heads/month and one per optional refresh. LIST is priced at the PUT/LIST rate, not the cheaper GET rate. Additional failures/retries are outside this nominal workload budget. The 250 ms API duration remains unmeasured, including any probe latency.

Budget a conservative 100% frontend origin miss rate, 200 static upload PUTs/month, one manual publication with eight PUTs/month and 0.25 GB combined average S3 storage, including selected artifacts, snapshots, retained frontend versions and small deployment packages. SAM can use its private deployment-artifact bucket in addition to the two application buckets. Retained history grows; this is a storage budget, not a deletion policy.

API billed duration is an **unmeasured 250 ms average at 512 MiB**, including an allowance for cold requests across a session. API logs budget 1 KiB/request plus 50 KiB deployment/diagnostic logs monthly; retention storage uses an uncompressed 7/30 month of ingestion. API internet egress is budgeted separately because the browser calls API Gateway directly. CloudFront covers static delivery, not API requests/compute/S3 limiting. No new hosted zone or paid DNS feature is provisioned; parent-domain registration/existing shared DNS costs are outside incremental app hosting and must be included separately when auditing the account.

## Paid backend breakdown with active Free CDN

No Lambda, Logs, S3 request or internet-transfer allowance/credit is subtracted here. Display rounding does not imply services are free.

| Monthly component | 10 visits | 100 visits | 1,000 visits |
| --- | ---: | ---: | ---: |
| API calls | 300 | 3,000 | 30,000 |
| CloudFront Free + associated WAF/functions | $0 | $0 | $0 |
| ACM public non-exportable HTTPS certificate | $0 | $0 | $0 |
| S3 Standard storage, 0.25 GB budget | $0.005750 | $0.005750 | $0.005750 |
| S3 GET/PUT, including limiting and uploads | $0.002720 | $0.017840 | $0.169040 |
| S3 missing-key LIST probes, conservative budget | $0.001510 | $0.015010 | $0.150010 |
| Lambda requests | $0.000060 | $0.000600 | $0.006000 |
| Lambda compute | $0.000625 | $0.006250 | $0.062500 |
| API Gateway HTTP API | $0.000318 | $0.003180 | $0.031800 |
| CloudWatch Logs ingestion + storage | $0.000196 | $0.001707 | $0.016817 |
| Direct API internet data transfer | $0.000553 | $0.005530 | $0.055296 |
| Scheduled ML / Fargate / ECR | $0 | $0 | $0 |
| **Calculated total** | **$0.011732** | **$0.055867** | **$0.497214** |

Static delivery is approximately 0.0105 / 0.1049 / 1.0486 GB and 100 / 1,000 / 10,000 requests per month, comfortably below the Free plan's published 100 GB / one million request allowances. Its $0 subscription is a prerequisite, not an assumption that every AWS service is free. Free plans require account eligibility, a compatible distribution/WAF configuration and actual ACTIVE status. Historical account usage can affect eligibility; three Free subscriptions/account are permitted and some account plans are excluded. Do not silently create a paid plan or leave standalone WAF running after a failed activation. [CloudFront pricing](https://aws.amazon.com/cloudfront/pricing/), [eligibility and usage terms](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/flat-rate-pricing-plan.html).

## Manual versus daily refresh

The existing selected inference image is technically plausible for an occasional Lambda call. At the 1024 MiB Docker proxy, live Binance inference measured 13,585.393 ms cold including imports, 10,212.385 ms warm mean and 210.406 MiB whole-process peak RSS. Actual AWS initialization, model downloads and billed duration are unmeasured. Optional-refresh costs budget **20 seconds at 1024 MiB per invocation, all cold**, 77 model/head GETs, four publication PUTs and 16 KiB logs. No training is performed.

| Scenario, before backend allowances | 10 visits | 100 visits | 1,000 visits |
| --- | ---: | ---: | ---: |
| Recommended: local preparation/manual publication, no cloud inference | $0.0117 | $0.0559 | $0.4972 |
| Optional Lambda enabled, four operator refreshes/month, 1 GB ECR budget | $0.1133 | $0.1575 | $0.5988 |
| Hypothetical daily short-horizon refresh, 30 calls + Scheduler, 1 GB ECR | $0.1237 | $0.1678 | $0.6092 |

Thirty 20-second inference calls add only $0.0100/month compute; ECR storage is the larger optional fixed cost. Daily versus four manual calls differs by about one cent/month here. The reason to prefer manual operation is the absence of a demonstrated portfolio benefit, extra schedule/operational dependencies and stale output risk, not a fabricated large savings claim. A daily short-horizon refresh would still expire for almost the whole day. Historical examples remain useful without refreshing them daily.

The actual daily pipeline has a configured 25-minute timeout, exceeding Lambda's maximum. Its single local complete run measured 15,806.131 ms process plus handler / 180.230 MiB peak RSS; that does not establish a safe maximum. It is omitted from AWS rather than adding Fargate or splitting mutable SQLite stages. Daily examples are prepared locally. No Scheduler resource is included; the hypothetical row is a comparison, not an implemented schedule.

## Rates and allowances

Reserved concurrency has no idle fee and remains configured as API=3 / optional refresh=1; the verified quota 10 cannot accommodate it with AWS's required 100 unreserved units. Raising the quota would not itself warm instances or add an idle compute fee, while omitting reservations loses function caps/isolation and may increase usage charges. Neither has been applied or verified deployable. Pay-as-you-go CloudFront is not the model above: it needs separate CDN/function/allowance accounting, and keeping standalone WAF currently adds about $6/month fixed for one ACL/rule plus requests. AWS announces a WAF pricing change effective 1 February 2027; reprice before any future execution. No paid service or account change is introduced. [Concurrency pricing](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html), [WAF pricing by effective date](https://aws.amazon.com/waf/pricing/).

Regional public price-list snapshots and container evidence remain in [measurements](serverless/measurements-2026-12-04.json). Rate inputs: Lambda $0.20/million requests and $0.0000166667/GB-second; Stockholm HTTP API $1.06/million; S3 Standard $0.023/GB-month, GET $0.0004/1,000 and PUT $0.005/1,000; Stockholm Logs $0.54/GB ingest and $0.028/GB-month storage; API internet transfer budget $0.09/GB; private ECR $0.10/GB-month; Scheduler $1/million. Static S3 us-east-1 uses the same modeled Standard/GET/PUT first-tier rates. [Lambda](https://aws.amazon.com/lambda/pricing/), [HTTP API](https://aws.amazon.com/api-gateway/pricing/), [S3](https://aws.amazon.com/s3/pricing/), [Logs](https://aws.amazon.com/cloudwatch/pricing/), [ECR](https://aws.amazon.com/ecr/pricing/), [ACM](https://aws.amazon.com/certificate-manager/pricing/).

An alternate fully-unused-allowance scenario projects **$0.0045 / $0.0360 / $0.3508**, including LIST probes. It assumes applicable shared Lambda 1 million requests / 400,000 GB-seconds, 5 GB Logs, 100 GB applicable internet transfer and unused Free-plan S3 Standard storage credits. It does not waive HTTP API or S3 requests, use expiring signup credits or assume trial benefits. Backend allowance applicability and remaining payer-account credits have not been queried; CloudFront's plan credits and other workloads share the account. This alternate scenario is not needed to reach the $2 target and must not be treated as verified eligibility.

## Cost risks and actual savings

At 1,000 visits, if average API billing is one second instead of 250 ms, add $0.1875/month; at two seconds add $0.4375. Larger responses, long sessions, retries and bots add API/S3/log/transfer costs. Five requests/second is a throttle, not a billing cap, and distributed limiting itself performs paid writes on rejected requests. CloudFront's bundled static protections do not protect direct API origin spending. Budget notifications and account billing review are still needed; no hard zero-cost promise is made.

Retention means image, model, publication and deployment versions accumulate. S3 average 1 GB instead of 0.25 GB adds $0.01725/month before credits. The observed inference image was 323,672,574 bytes uncompressed; ECR bills stored compressed images, which have not been measured, so 1 GB is a conservative planning budget rather than an actual image bill. Rollback copies and duplicate dev/prod environments add storage and usage. A failed subscription activation can leave temporarily billable standalone resources; verify status and remediate only after review.

The earlier owner-observed aggregate was about $0.50/day or $15/month. Current API inventory and Price List rates instead identify $15.552 compute + $3.600 public IPv4 + $1.672 EBS = **$20.824/30 days gross**, before variable usage/tax/credits. The address is auto-assigned, not an Elastic IP allocation; it is still chargeable. Credit offsets currently reduce recorded net charges to approximately zero, so gross resource avoidance must not be described as current cash savings. The proposed design has no customer-allocated public IPv4 or always-running compute, but its Free CDN eligibility must be resolved first. Keeping EC2 during validation preserves its credit consumption and eventual gross cost. [Retirement candidates and rollback](SERVERLESS_DEPLOYMENT.md) require separate authorization; this task stops, releases and deletes nothing.
