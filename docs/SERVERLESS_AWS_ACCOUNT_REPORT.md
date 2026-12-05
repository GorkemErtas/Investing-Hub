# AWS infrastructure and cost inspection

**5 December follow-up (15:23 Europe/Istanbul):** the [final readiness review](SERVERLESS_FINAL_READINESS_REVIEW.md) reverified FREE/ACTIVE account mode, concurrency 10/10, denied subscription/frontend reads and applied adjustable regional quota `L-B99A9384=10`. S3 listing is prefix-scoped and restricted to one result per request, with safe missing-key handling and 176 offline IAM cases; required object operations are preserved. AWS CLI 2.43.2 now resolves in the current shell; SAM remains unavailable. Deployment remains blocked; neither concurrency alternative nor a CloudFront fallback was applied. The manual cost projection remains $0.0117 / $0.0559 / $0.4972 including LIST probes; the 4 December figures below are historical. No account plan, quota, deployed IAM or resource was changed.

4 December 2026. Profile `ih-dev`; STS-verified account `********4555`; configured region `eu-north-1`. All AWS operations were reads or IAM simulations. No resource, DNS, account plan, subscription, quota or permission was changed. Credentials and raw account records are excluded from Git.

**Decision: the proposed serverless design fits the portfolio workload, but the current template cannot be deployed in this account as configured.** The AWS account is on the ACTIVE **Free account plan**, which is excluded from CloudFront flat-rate plans. Lambda's regional concurrency quota also conflicts with the template's reservation. A billing-plan decision, quota/configuration review and a separate deployment identity are required; none was enacted.

## Observed infrastructure

| Scope | AWS inventory |
| --- | --- |
| EC2, Stockholm | One running Linux `t3.small`, AZ `eu-north-1c`, ID ending `b3cc6e`; one public IPv4; IMDSv2 required |
| EBS, Stockholm | One attached 20 GiB gp3 volume, ID ending `ce0b6c`; 3,000 IOPS / 125 MiB/s; encryption disabled; no owned EBS snapshots returned |
| VPC, Stockholm | One default VPC, three subnets, one route table, two security groups, one internet gateway |
| Elastic IPs / paid network appliances, Stockholm | Zero Elastic IP allocations, NAT gateways, VPC endpoints and load balancers. The instance's public IPv4 is still chargeable despite not being an Elastic IP |
| Global CloudFront | Zero distributions, functions, OACs and legacy OAIs; zero CLOUDFRONT-scope WAF ACLs in us-east-1 |
| Coverage limitation | Attempted all 17 enabled commercial regions. Stockholm inventory completed; the other 16 returned UnauthorizedOperation/AccessDenied. Seventeen disabled regions were not scanned. Counts above are not an account-wide zero-resource claim |

Listings were exhausted through SDK paginators where supported. Complete observed resource IDs and relationships are in ignored `.serverless/aws-account-inspection-2026-12-04/`, including `inventory-private.md`; they are not published. Public ingress rules returned only TCP 80/443, with no world-open SSH rule. No EC2 guest files, application databases, user data or Secrets Manager secret values were read. An empty EBS snapshot list does not establish whether other backups exist.

## Recorded costs and steady-state baseline

Cost Explorer queried 1 November through 4 December 2026, with exclusive end 5 December. Both periods were marked Estimated. November returned no line items; that is not a finalized invoice audit. December is partial and subject to billing delay.

| December-to-date usage before credits | USD |
| --- | ---: |
| EC2 compute | 1.383108 |
| In-use public IPv4 | 0.329839 |
| EBS gp3 storage | 0.143828 |
| Transfer, S3 requests and Secrets Manager API usage | 0.002565 |
| **Gross recorded usage** | **1.859339** |
| Credits | **-1.859339** |
| **Net recorded charges, rounded** | **0.00** |

The near-zero net includes a sub-cent API rounding residual; it does not mean the infrastructure has no cost. Cost Explorer queries themselves have a nominal incremental cost of **$0.02** for the two primary-view requests; these newly incurred charges are not necessarily in the returned data. [Cost Explorer API pricing](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/).

Current AWS Price List API rates, matched to Stockholm Linux/shared t3.small, **single-AZ** gp3 and in-use public IPv4:

| Component | 30-day steady-state calculation | USD |
| --- | --- | ---: |
| EC2 | 720 hours x $0.0216 | 15.552 |
| Public IPv4 | 720 hours x $0.005 | 3.600 |
| EBS | 20 GiB x $0.0836/GB-month | 1.672 |
| **Baseline before credits, tax and variable transfer/CPU-credit usage** | | **20.824** |

This replaces the earlier owner-observed ~$15 planning baseline with a resource/rate-based estimate; it is not an extrapolation of a partial month. No CPU-surplus charge appeared in the queried usage types. All sums use Python Decimal and reconcile the gross/credit results; raw price/CE responses remain private.

## Eligibility, IAM and deployment prerequisites

- `GetAccountPlanState`: FREE / ACTIVE; expiration **1 June 2027**, or earlier if credits are exhausted. AWS documents automatic account closure at Free-plan expiry, so indefinite 24/7 availability needs a separately approved account-plan decision. [AWS account-plan lifecycle](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html).
- CloudFront flat-rate eligibility is **blocked by the current Free account mode under published rules**. This differs from using a $0 CloudFront pricing plan on an eligible Paid account. `ListSubscriptions` returned AccessDeniedException; subscription quota/history and activation are not verified. Do not activate anything to test this or leave standalone WAF/CDN resources as an automatic fallback. [CloudFront account constraints](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/flat-rate-pricing-plan.html).
- IAM user: attached AWS `ReadOnlyAccess`; no inline user policies or user permissions boundary returned. The profile is appropriate for inspection. Simulations deny deployment writes; selected us-east-1 and PricingPlanManager actions show explicit denies with `AllowedByOrganizations=false`. The underlying organization-policy documents were not inspected. A separate scoped deployer is needed; broadening this inspection user would not resolve an organization-level deny by itself.
- Actual eu-north-1 `GetTemplateSummary` succeeds and reports the SAM transform; the response omits Capabilities and ResourceTypes. The collector normalizes absent capabilities to an empty list, which does not establish transformed change-set requirements. us-east-1 `ValidateTemplate` and `DescribeType` return AccessDenied. Local lint passes; account provider availability remains unverified. Future backend change sets still require the planned `CAPABILITY_IAM` review.
- Lambda `ConcurrentExecutions=10`, `UnreservedConcurrentExecutions=10`. The API template reserves three slots; AWS requires 100 to remain unreserved. This is a deployment blocker based on the published constraint, not a tested create failure. Review a quota increase or a bounded configuration without reservations separately. [AWS reserved concurrency](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html).
- WAF capacity check succeeds at **2 WCU**; this does not authorize creating an ACL. No matching issued/pending modern-key ACM certificate for the application hostname was returned in us-east-1. CloudFront preview needs no custom certificate/DNS change. The earlier public CAA finding remains a later custom-domain gate.
- AWS CLI 2.43.2 is installed at its standard Windows path but absent from this shell's PATH; use the full path or a refreshed shell. SAM was not found. No account-side regional Binance execution or deployed S3/application-role integration was performed.

## Architecture assessment

Keep private S3 + OAC for static hosting; on-request Lambda/HTTP API for live Binance and guest features; verified historical snapshots with original timestamps; selected-only artifacts; no minute schedule, Fargate, NAT, provisioned concurrency or database service. This removes the observed fixed compute/public-IPv4 cost drivers after a separately approved migration and retirement. Preserve the current EC2 and its unencrypted volume now; address encryption/backup posture in a separately reviewed operation.

The existing **conditional** manual-snapshot projections are $0.0102 / $0.0409 / $0.3472 monthly for 10 / 100 / 1,000 visits, pricing backend usage without allowances. They require an eligible ACTIVE CloudFront Free subscription and **do not describe this account's present deployable configuration**. API duration and AWS inference billing remain unmeasured. Do not substitute pay-as-you-go WAF/CDN silently; any account-mode or hosting-plan alternative needs its own cost/permission review.

**Ready for isolated deployment: no.** Account access is now verified; account-plan eligibility, regional policy restrictions, Lambda reservation feasibility, deployment identity/tooling and later runtime acceptance remain unresolved. No production, DNS or AWS resource changes were made.

Validation: five collector security/redaction/pagination regressions pass (0.069 seconds). Resource links, final-page completeness, Decimal cost reconciliation, and public-document checks excluding actual account/principal/IP identifiers pass. This inspection changes documentation only; no inference, training, runtime benchmark or application deployment was run.
