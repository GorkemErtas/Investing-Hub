# AWS isolated development preflight

**Later dependency/tooling follow-up, 5 December:** [security and Windows tooling evidence](SERVERLESS_DEPENDENCY_SECURITY.md). The named root advisories are resolved; root production/full npm audits are clean. SAM CLI 1.174.1 is available from the verified official MSI extraction and passes local lint validation in both regions. A registered Windows install still needs administrator privileges. The account checks below were not repeated or changed during this follow-up.

**Final review, 5 December 2026 (15:23 Europe/Istanbul refresh):** [readiness assessment, alternatives and exact prerequisites](SERVERLESS_FINAL_READINESS_REVIEW.md). Read-only rechecks confirm FREE/ACTIVE, Lambda 10/10 and the existing subscription/frontend-read denials. The allowlisted collector now reads `GetServiceQuota`: regional `L-B99A9384` is adjustable, applied value 10; no request/approval is inferred. The template still reserves 3 API slots (plus 1 if inference is enabled): with no other reservations it needs quota >=103/104. A separately authorized request for 110 is proposed, not submitted or approved. Removing reservations remains an unverified alternative that loses individual caps/guarantees; setting them to zero would disable execution. The unchanged account plan still blocks the intended flat-rate frontend. AWS CLI now resolves in this shell; SAM is still missing. No fallback or AWS mutation is authorized by this review.

Checked 4 December 2026 on PR #12 / `feature/serverless-aws`; authenticated follow-up uses `ih-dev` after the initial unauthenticated inspection. See the concise [AWS infrastructure/cost report](SERVERLESS_AWS_ACCOUNT_REPORT.md) for the live inventory, billing and coverage limits.

**Decision: not ready to execute an isolated dev deployment yet.** Authentication now succeeds in account `********4555`, region `eu-north-1`. The ACTIVE AWS Free account plan blocks CloudFront flat-rate eligibility; Lambda's quota of 10 conflicts with the template's reserved concurrency; `ih-dev` has ReadOnlyAccess and regional/organization-policy restrictions. No AWS mutation, deployment, subscription/account-plan activation, DNS modification, EC2 operation or resource deletion was performed.

## Observed account/tooling state

| Check | Observed result |
| --- | --- |
| Native AWS CLI / SAM | CLI 2.43.2 resolves; SAM 1.174.1 works from verified standalone MSI extraction. Registered SAM install needs administrator privileges; local lint passed |
| Standard user AWS config/credentials files | Present now; contents/credential values not printed |
| Profile used | Explicit `ih-dev`, not an inferred default identity |
| SDK credential resolution | Available through shared-credentials-file provider; values never printed/exported |
| Configured SDK / CLI profile region | `eu-north-1` verified |
| Active AWS account and principal | STS verified `********4555`, IAM user with ReadOnlyAccess |
| Intended API/data region | `eu-north-1`, from IaC and matching the verified profile region |
| Intended frontend/WAF/ACM/PricingPlanManager region | `us-east-1`, explicitly selected |
| SDK | boto3/botocore 1.44.18; includes service name `pricing-plan-manager` |

The SDK collector can run without native CLI/SAM once an existing local profile is configured. It uses an explicit read-only API allowlist, suppresses exception text, masks account identity, omits session/resource ARNs and billing balances, exhausts subscription pages and writes reports only under ignored `.serverless/`. Tests reject create/delete/paid-approval/invoke calls before a client is constructed. It does not certify deployment readiness or treat IAM simulation as effective permission proof.

Historical setup evidence: `.serverless/aws-preflight-2026-12-04/initial.json` recorded `deploymentReady=false`, `configuredRegion=null`, `no_local_aws_credentials`, with zero account requests. These initial findings are superseded by the authenticated report below. Private authentication/cache files and reports are not committed.

The earlier explicit `ih-dev` retry returned ProfileNotFound, preserved in `.serverless/aws-preflight-2026-12-04/ih-dev.json`. Local setup was subsequently completed by the owner. `.serverless/aws-preflight-2026-12-04/authenticated.json` now verifies identity/region, FREE/ACTIVE account state, 2 WCU, Lambda limits and successful Stockholm SAM summary. Subscription listing and us-east-1 CloudFormation reads are denied. The private inventory/billing evidence is under `.serverless/aws-account-inspection-2026-12-04/`. No sign-in, credential-file edit or AWS permission change was performed by the inspection.

Use the existing profile; no new sign-in or credential configuration is required for this inspection. Do not send keys/tokens through chat. Install SAM and verify CLI availability in the actual release shell before any later authorized deployment. Example read-only rerun, not a deployment:

```powershell
$AwsCli = 'C:/Program Files/Amazon/AWSCLIV2/aws.exe'
& $AwsCli --version
$AwsProfile = 'ih-dev'
& $AwsCli configure get region --profile $AwsProfile
.venv/Scripts/python.exe -m deploy.serverless.aws_preflight --profile $AwsProfile --output .serverless/aws-preflight-next/account-check.json
```

Use a NEW report path for each run. In a separate cloud venv, replace `.venv/Scripts/python.exe` with its interpreter. Current dependencies are `deploy/serverless/requirements.txt` plus PyYAML. The command collects read-only identity, account-plan state, subscriptions, WAF rule capacity, certificate summaries, Lambda concurrency limits and applied quota metadata, CloudFormation template/type support and coarse caller IAM simulation. Successful list/validation calls alone do not prove create permission or service eligibility. CLI `--debug`, raw environment dumps and credential exports are prohibited for this workflow.

## CloudFront Free plan availability and activation

The intended CloudFront tier is **FREE**, not a paid/fallback tier. Authenticated `GetAccountPlanState` returns **FREE / ACTIVE**, expiration 1 June 2027 (or earlier credit exhaustion). Under published CloudFront account constraints this account mode is ineligible for flat-rate plans. `ListSubscriptions` returns AccessDeniedException; quota/history cannot be counted, and zero CloudFront distributions is not proof of zero subscriptions. No subscription or account upgrade was activated. A separately approved account-plan decision is required before the frontend template can be used.

Read-only checks performed / remaining scope:

- `freetier:GetAccountPlanState` succeeds: FREE / ACTIVE. Remaining credit balances are not published. This account plan differs from a $0 CloudFront plan on an eligible Paid AWS account.
- `pricingplanmanager:ListSubscriptions` is denied. Published quotas remain three Free and 100 total plans/account; actual subscription inventory is unverified.
- us-east-1 `cloudformation:DescribeType` for `AWS::PricingPlanManager::Subscription` returns AccessDenied, so account provider support is unverified.
- `wafv2:CheckCapacity` for the exact rule succeeds at 2 WCU; CreateWebACL is an implicit deny in the coarse simulation. Capacity success is not create authorization.

The PricingPlanManager endpoint is us-east-1. A Free subscription activates on creation with approval omitted or IMMEDIATE; do not specify MANUAL for Free. There is no documented read-only create/activation dry run. Actual service activation remains an execution-time acceptance check. The distribution and dedicated us-east-1 CLOUDFRONT WAF ACL must exist first and be associated with the subscription. Creation failure can leave standalone WAF/CDN usage billable, especially with no-deletion rollback. Do not create them merely to test eligibility.

The template hardcodes `PlanTier: FREE`; local mutation tests reject PRO. Do not call `ApprovePaidSubscription`, change tiers, cancel a subscription or associate existing unrelated resources. List/read success cannot justify a paid fallback. [AWS plan eligibility/quotas](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/flat-rate-pricing-plan.html), [API activation and permissions](https://docs.aws.amazon.com/PricingPlanManager/latest/UserGuide/getting-started-pricingplanmanager-api.html), [CloudFormation subscription](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-pricingplanmanager-subscription.html).

## ACM and public DNS findings

A custom CloudFront hostname requires an issued, unexpired certificate in **us-east-1** with a SAN covering `investinghub.gorkemertas.com` (or the matching one-level wildcard), compatible key type and reviewed validation/renewal. ACM summary listing now succeeds, with no matching issued/pending modern-key certificate returned. No certificate was requested/imported/exported. Dev preview uses CloudFront's own certificate, `AliasDomain=''`, and no DNS change; custom-domain ACM is not a prerequisite for this preview. [AWS certificate requirements](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cnames-and-https-requirements.html).

Two independent public read-only DNS resolvers, Google and Cloudflare, returned the same parent CAA authorizations:

```text
0 issue "pki.goog"
0 issue "sectigo.com"
0 issue "letsencrypt.org"
```

The application hostname returned no overriding CAA or CNAME answer. **Inference from these DNS results:** fresh Amazon-issued ACM issuance/renewal is likely blocked by inherited CAA authorization unless the applicable policy is changed later. This is not an observed ACM issuance failure, and it does not establish whether an already-issued usable certificate exists in the account. AWS documents Amazon issuer identifiers `amazon.com`, `amazontrust.com`, `awstrust.com` and `amazonaws.com`. [AWS CAA guidance](https://docs.aws.amazon.com/acm/latest/userguide/troubleshooting-caa.html).

Reproducible read-only evidence: [Google parent CAA response](https://dns.google/resolve?name=gorkemertas.com&type=CAA), [Cloudflare DNS JSON endpoint](https://developers.cloudflare.com/1.1.1.1/encryption/dns-over-https/make-api-requests/dns-json/). Query the latter for the same parent/type with `Accept: application/dns-json`; query the application hostname for both CAA and CNAME. These are observations on the check date, not a promise that DNS stays unchanged.

Any future CAA/validation/routing change needs separate DNS authorization. Preserve issuers needed by the still-running EC2/Caddy rollback deployment; do not replace the parent policy or blindly add a child CAA at a hostname that will use CNAME routing. No DNS fix is included or executed here. Recheck authoritative/public DNS before the separately reviewed certificate/domain phase.

## Required permissions and CloudFormation capabilities

The following is a permission-review inventory, not an IAM grant or a claim that the current identity possesses it. Scope deployment permissions to the NEW dev stacks/resources where AWS supports resource-level restrictions, with `iam:PassRole` limited to dev Lambda roles and `iam:PassedToService=lambda.amazonaws.com`. Do not attach broad managed policies as a shortcut.

| Purpose | Required read / eventual create-update permissions |
| --- | --- |
| Identity / read-only preflight | `sts:GetCallerIdentity`, `freetier:GetAccountPlanState`, PricingPlanManager List/Get, WAF CheckCapacity/Get/List, ACM List/Describe, Lambda GetAccountSettings, CloudFormation DescribeType/GetTemplateSummary/ValidateTemplate, IAM GetRole/SimulatePrincipalPolicy |
| Backend change set and code staging | CloudFormation Create/Describe/ExecuteChangeSet, DescribeStacks/Events/Resources; SAM deployment-bucket S3 staging permissions; Lambda Create/Get/UpdateConfiguration/UpdateCode/AddPermission/PutFunctionConcurrency; API Gateway v2 create/read/update; bounded CloudWatch log setup/delivery permissions |
| Dev runtime roles | IAM Create/GetRole, Put/GetRolePolicy and PassRole on generated dev roles; review all attached/group/boundary/session/SCP constraints of the deployer and execution identity |
| Private application/static buckets | S3 create/configure encryption, versioning, public-access block, ownership controls and bucket policy, plus scoped uploader GET/conditional PUT; no object/version delete |
| Frontend / Free bundle | CloudFront CreateDistribution/Get/Update and TagResource (the CreateDistributionWithTags API uses CreateDistribution plus tagging authorization), OAC create/read and dedicated function create/read/publish; WAF Create/Get/UpdateWebACL and tagging as required; PricingPlanManager Create/Get/ListSubscription for FREE only |
| Optional policy validation | `access-analyzer:ValidatePolicy`; no analyzer resource needs to be created |
| Later custom hostname | ACM request/describe and DNS validation only after separate authorization; not needed for preview |

CloudFront/WAF associate through the distribution configuration. Do not use WAF's regional AssociateWebACL API as a substitute for the CloudFront association. Application roles have no deployment, subscription, EC2, DNS, IAM-administration or deletion permission. User-authentication and provider service-linked/log-delivery requirements must also be checked; IAM capabilities acknowledgement does not grant permissions.

The permission inventory includes API names where useful; use the [CloudFront operation-to-IAM mapping](https://docs.aws.amazon.com/service-authorization/latest/reference/list_cloudfront.html) when constructing the actual least-privilege deployer policy. This inventory is not a deployable permission policy.

Backend SAM declares explicit IAM roles and uses the AWS Serverless transform. Planned capability acknowledgement remains `CAPABILITY_IAM`; no IAM RoleName is declared. The Stockholm GetTemplateSummary call succeeds and returns the SAM transform but omits Capabilities/ResourceTypes. The collector normalizes absent capabilities to an empty list; this does not establish what the transformed change set requires or grant execution permission. Frontend creates no IAM role, but its us-east-1 ValidateTemplate call is denied. Account-side provider/processed-template validation remains blocked.

Safe read-only commands after login:

```powershell
aws cloudformation get-template-summary --profile $AwsProfile --region eu-north-1 --template-body file://deploy/serverless/template.yaml --query '{capabilities:Capabilities,transforms:DeclaredTransforms}'
aws cloudformation validate-template --profile $AwsProfile --region us-east-1 --template-body file://deploy/serverless/frontend.yaml --query '{capabilities:Capabilities,transforms:DeclaredTransforms}'
aws cloudformation describe-type --profile $AwsProfile --region us-east-1 --type RESOURCE --type-name AWS::PricingPlanManager::Subscription --query '{visibility:Visibility,status:DeprecatedStatus}'
```

The collector's three-action IAM simulation uses wildcard resources as a coarse indication only. Resolve any MissingContextValues and repeat with the actual intended resource ARNs, deployment/execution identities and region/tag constraints. Assumed-role session ARNs are not IAM role ARNs; obtain the underlying role via GetRole. Simulation alone cannot certify session policies, role trust, SCP conditions, resource policies, quotas or a successful future creation.

## S3 policies and effective IAM

Offline regional lint, structural guards and all **31 resolved IAM cases** pass. The frontend permits S3 reads only for signed CloudFront OAC with the designated distribution source ARN. Data/model/generation objects require TLS and conditional writes; versioning is enabled. API writes only request counters, cannot read models/SQLite or modify publications/models; optional inference writes only its minute-publication prefix. Both roles are restricted to the new data bucket. The IAM test account identifiers are fixtures, not a discovered account.

**Effective application IAM remains unverified:** no migration dev bucket/role has been deployed or verified by this work. Caller IAM has now been inspected: ReadOnlyAccess, no inline user policy or user boundary returned. Targeted simulations with resolved context allow Stockholm reads and deny writes; selected us-east-1/plan actions have explicit denies with AllowedByOrganizations=false. These do not replace real deployed-role/bucket negative tests or reveal the underlying organization-policy text. Do not broaden the inspection user or describe offline evaluation as live application authorization proof.

Once the approved NEW dev resources exist, export their actual policies only into ignored `.serverless/` files, never public logs. Inspect all inline/attached policies and boundaries; validate policy syntax with Access Analyzer, simulate relevant allow/deny cases and compare actual bucket policies/settings. Example read-only commands, with variables obtained from the new dev stack outputs/resources:

```powershell
aws s3api get-public-access-block --profile $AwsProfile --region eu-north-1 --bucket $DevBucket
aws s3api get-bucket-versioning --profile $AwsProfile --region eu-north-1 --bucket $DevBucket
aws s3api get-bucket-encryption --profile $AwsProfile --region eu-north-1 --bucket $DevBucket
aws iam list-role-policies --profile $AwsProfile --role-name $DevApiRole
aws iam list-attached-role-policies --profile $AwsProfile --role-name $DevApiRole
aws accessanalyzer validate-policy --profile $AwsProfile --region eu-north-1 --policy-type IDENTITY_POLICY --policy-document file://.serverless/dev-api-policy.json --query 'findings[].{type:findingType,code:issueCode}'
aws accessanalyzer validate-policy --profile $AwsProfile --region eu-north-1 --policy-type RESOURCE_POLICY --validate-policy-resource-type AWS::S3::Bucket --policy-document file://.serverless/dev-bucket-policy.json --query 'findings[].{type:findingType,code:issueCode}'
```

The referenced policy files must contain privately exported real PolicyDocument/Policy JSON, not a CloudFormation intrinsic template. Role simulation does not automatically include all resource-policy behavior; do not silently omit the bucket's explicit denies. Actual conditional-write/negative-role integration is a later dev acceptance test, not a read-only check performed here.

## Regional Binance connectivity

**Not tested from AWS eu-north-1.** Desktop HTTPS, public DNS checks, an EC2 production request or a local Docker sample is not evidence of Lambda-region connectivity. Authentication now works, but there is no isolated dev endpoint to reuse. Creating a throwaway Lambda/role/log group, CloudShell environment or Fargate task would create resources, conflicting with this read-only task.

After the real isolated dev API exists, use one bounded `/api/markets` and completed-candle request against its output API origin to test the already-provisioned runtime. Confirm its actual function region/configuration; inspect source/fetched timestamps and stale/error flags. Normal counter/log writes use the existing dev resources and retention. Do not add a separate probe service or invoke/modify production EC2. This is a post-creation staging acceptance test, not permission to declare regional access proven now.

## Exact isolated-dev parameters and commands

These are prepared commands, **not executed**. Resolve the account/eligibility/permission blockers first. Use PowerShell 7.3+, a verified local profile, and compare STS identity privately with the owner-approved account. Do not echo raw identity/session data.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$AwsProfile = 'ih-dev' # requested profile; must be configured and verified locally first
$env:AWS_PROFILE = $AwsProfile
$Identity = aws sts get-caller-identity --profile $AwsProfile --region eu-north-1 --output json | ConvertFrom-Json
$ExpectedAccountId = '<OWNER_VERIFIED_ACCOUNT_ID>' # local only, never commit
if ($Identity.Account -ne $ExpectedAccountId) { throw 'Account mismatch' }
$Region = 'eu-north-1'
$Stage = 'dev'
$Stack = 'investinghub-portfolio-dev'
$FrontStack = 'investinghub-portfolio-web-dev'
$Origins = 'https://preview.invalid'
$Pin = (Get-FileHash .serverless/bundle-final-2026-12-04/manifest.json -Algorithm SHA256).Hash.ToLowerInvariant()
if ($Pin -ne 'f24adc2a679b4146254f4991165a3c05f657515aecf4898c3cd957b8203f8462') { throw 'Bundle pin changed; revalidate selections' }
```

The pin was rechecked locally; the ignored bundle must exist and pass the existing selected-only preparation checks. Use a newly validated bundle directory instead only after explicit review of its changed pin. No training or model policy change is authorized.

| Stack | Exact parameters |
| --- | --- |
| API/data, eu-north-1 | Environment=dev; AllowedOrigins=https://preview.invalid initially; ModelManifestSha256=f24adc2a679b4146254f4991165a3c05f657515aecf4898c3cd957b8203f8462; EnableInference=false; MinuteMemoryMb=1024; InferenceImageUri empty |
| Frontend, us-east-1 | Environment=dev; ApiOrigin from actual API stack output; AliasDomain empty; omit CertificateArn to use the CloudFront preview certificate branch; PlanTier hardcoded FREE |
| Optional inference/ECR/schedules | Not provisioned; no minute/daily refresh, ECR image or Scheduler required |

Never use a production stack name, add the production hostname to dev aliases, or automatically allow the production origin in dev CORS. Before creation, confirm these names do not reference an existing unrelated stack; never import/manage existing EC2 resources.

Build and prepare from the reviewed commit using [the existing runbook](SERVERLESS_DEPLOYMENT.md#1-local-validation-and-release-artifacts), including a NEW snapshot directory. Then prepare the backend change set:

```powershell
npm run build:serverless
Push-Location deploy/serverless
sam deploy --template-file template.yaml --config-file samconfig.toml --config-env dev --stack-name $Stack --region $Region --capabilities CAPABILITY_IAM --no-execute-changeset --parameter-overrides "Environment=dev" "AllowedOrigins=$Origins" "ModelManifestSha256=$Pin" 'EnableInference=false' 'MinuteMemoryMb=1024'
Pop-Location
aws cloudformation describe-change-set --profile $AwsProfile --region $Region --stack-name $Stack --change-set-name <RETURNED_CHANGE_SET>
```

SAM can stage code/create its deployment bucket and a change set; these are writes and were not run during this preflight. Review account, parameters, new-resource scope and all costs before execution. Reject any Remove/replacement affecting retained/existing resources. To respect no-deletion on failure, preserve successfully created resources instead of automatic rollback:

```powershell
aws cloudformation execute-change-set --profile $AwsProfile --region $Region --stack-name $Stack --change-set-name <REVIEWED_CHANGE_SET> --disable-rollback
aws cloudformation wait stack-create-complete --profile $AwsProfile --region $Region --stack-name $Stack
$Outputs = (aws cloudformation describe-stacks --profile $AwsProfile --region $Region --stack-name $Stack | ConvertFrom-Json).Stacks[0].Outputs
$ApiOrigin = ($Outputs | Where-Object OutputKey -EQ ApiOrigin).OutputValue
$DevBucket = ($Outputs | Where-Object OutputKey -EQ PublicationBucket).OutputValue
aws cloudformation create-change-set --profile $AwsProfile --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-dev-preview --change-set-type CREATE --template-body file://deploy/serverless/frontend.yaml --parameters 'ParameterKey=Environment,ParameterValue=dev' "ParameterKey=ApiOrigin,ParameterValue=$ApiOrigin" 'ParameterKey=AliasDomain,ParameterValue='
aws cloudformation wait change-set-create-complete --profile $AwsProfile --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-dev-preview
aws cloudformation describe-change-set --profile $AwsProfile --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-dev-preview
```

After this separate frontend review, execute only that reviewed change set with `--disable-rollback` and wait for stack creation. Require actual PricingPlanManager `GetSubscription` status ACTIVE and current tier FREE, not just stale CloudFormation outputs. Existing paid subscriptions must not be touched; do not activate or upgrade any paid subscription.

```powershell
aws cloudformation execute-change-set --profile $AwsProfile --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-dev-preview --disable-rollback
aws cloudformation wait stack-create-complete --profile $AwsProfile --region us-east-1 --stack-name $FrontStack
$FrontOutputs = (aws cloudformation describe-stacks --profile $AwsProfile --region us-east-1 --stack-name $FrontStack | ConvertFrom-Json).Stacks[0].Outputs
$PreviewOrigin = ($FrontOutputs | Where-Object OutputKey -EQ PreviewOrigin).OutputValue
$SubscriptionArn = ($FrontOutputs | Where-Object OutputKey -EQ FreePlanSubscription).OutputValue
$Subscription = aws pricing-plan-manager get-subscription --profile $AwsProfile --region us-east-1 --arn $SubscriptionArn --query subscription --output json | ConvertFrom-Json
if ($Subscription.status -ne 'ACTIVE' -or $Subscription.planTier -ne 'FREE' -or $Subscription.planFamily -ne 'CloudFront') { throw 'Free activation not confirmed; stop for billing review' }
$Origins = $PreviewOrigin
```

Use the frontend PreviewOrigin output to replace `$Origins`, update only the NEW API stack through another reviewed SAM change set, and upload verified models/snapshots/assets using the existing runbook. Keep `EnableInference=false`. Publish index last and save its VersionId. No custom domain or DNS operation is included in this dev process. Do not claim dev acceptance until real regional market access, honest historical output, IAM/bucket checks and HTTPS guest flows pass.

## Costs and rollback

The [account report](SERVERLESS_AWS_ACCOUNT_REPORT.md) now measures December gross usage at $1.859339, offset by credits, with net recorded charges approximately $0.00. Current prices and resources imply a **$20.824/30-day EC2 + public IPv4 + EBS baseline before credits/tax/variable usage**. The intended CDN plan remains FREE, but is blocked by the current AWS Free account mode. These existing future projections are conditional and cannot be represented as a deployable bill in this account today:

| Visits/month | Manual snapshots, no inference | Optional four Lambda refreshes + 1 GB ECR |
| --- | ---: | ---: |
| 10 | $0.0102 | $0.1118 |
| 100 | $0.0409 | $0.1424 |
| 1,000 | $0.3472 | $0.4488 |

The table above records the 4 December model. The 5 December prefix-scoped policy requires bounded missing-key LIST probes; updated manual totals are **$0.0117 / $0.0559 / $0.4972**, and four-refresh totals **$0.1133 / $0.1575 / $0.5988**. These include S3, Lambda, HTTP API, seven-day Logs and direct API transfer. No unused Lambda/S3/Logs credits are assumed. The first column provisions no inference, ECR or schedules. API duration is a 250 ms budget, not measured AWS billing; optional inference uses a 20-second/all-cold budget. The current EC2/IPv4/EBS gross baseline is $20.824/30 days, before credits; parent-domain costs, taxes and other workloads remain separate. No actual EC2 savings occur during staging. See [the full assumptions and rates](SERVERLESS_COST_ANALYSIS.md).

A failed/unavailable Free activation is not permission to retain a paid fallback silently. Standalone WAF/CDN costs may accrue while resources are preserved; operator billing review and separately authorized remediation are prerequisites. No paid subscription approval or resource cleanup is performed here.

Rollback under current safety constraints:

1. Before deployment there is nothing to roll back in AWS; EC2/DNS remain untouched.
2. For a failed dev create, stop and retain resources with rollback disabled. Do not delete stacks, buckets, roles, distributions or subscriptions. Capture sanitized errors and inspect costs. Cleanup needs separate authorization.
3. For a bad frontend release, copy the recorded good S3 index version into a NEW current version and invalidate the known SPA paths; preserve all asset/object versions.
4. For bad API/configuration, prepare a reviewed update from the last good **portfolio** release, with the same compatible pin and no remove/replacement actions. Do not restore the superseded continuous-worker infrastructure.
5. For snapshot recovery, republish the validated same-pin snapshot archive using the existing fenced publisher; do not edit heads or restamp historical forecasts.
6. No DNS rollback is needed for dev because no DNS change is allowed. Production stays on EC2 throughout.

## Validation and outstanding blockers

The [5 December review](SERVERLESS_FINAL_READINESS_REVIEW.md#verification) supersedes the local counts below: **143 Python tests** (28 serverless and six preflight), **205 JavaScript tests** (two local Mongo skips), **32 browser tests**, 14 adapter tests and **176 IAM cases**. Listing grants constrain `s3:prefix` and `s3:max-keys=1`; missing GET 403s use an exact-key/MaxKeys=1 probe, and denied/failed probes still fail closed. All existing object permissions, CAS writes and historical integrity checks remain. Real deployed-role/first-use behavior is still required; this offline change does not clear account blockers.

Local results on 4 December 2026:

| Command/check | Exact result |
| --- | --- |
| `.venv/Scripts/python.exe -m unittest discover -s ml -p 'test_*.py' -v` | **138 passed, zero skipped**, 74.777 seconds; includes five new preflight tests and all 24 serverless regressions |
| `npm run build:serverless` | Passed |
| `node scripts/smoke-serverless.mjs` | Packaged health/CORS passed without AWS requests |
| `npm run test -w backend -- tests/serverless.test.ts` | **13 passed**, 1.72 seconds |
| cfn-lint backend/registry in eu-north-1 and frontend in us-east-1 | All three templates passed |
| `python deploy/serverless/check_security.py` | Ten backend/eight frontend structural declarations passed |
| `python -m deploy.serverless.policy_matrix` | **31 IAM cases passed**; offline evaluator, not live account authorization |
| `python deploy/serverless/costs.py` and selected manifest SHA-256 | Reproduced estimates above and the pinned manifest exactly |
| `git diff --check` | Passed |

The new tests cover fail-closed mutation rejection, credential/exception redaction, absent-credential early exit, pagination and a mocked successful account read. The full Python suite uses disposable synthetic fixtures; no selected model is trained or changed. No credential values or account-private reports are committed. Current-head CI results are recorded in PR #12; account checks remain separate from passing local/CI tests. The local Docker daemon is stopped, so the image was not rebuilt during this preflight; prior Linux image/parity evidence remains documented unchanged.

| Gate | Status / next evidence |
| --- | --- |
| Local code/templates/selected pin/read-only guard | Passed |
| Active AWS account/profile and configured region | **Passed:** ih-dev / STS account ********4555 / eu-north-1 |
| Native CLI/SAM deployment tooling | CLI 2.43.2 resolves; verified standalone SAM 1.174.1 passes local lint. Select its path for the release shell or complete an administrator MSI install |
| Free subscription quota/history/account-plan eligibility | **Blocked:** ACTIVE AWS Free account plan is excluded; ListSubscriptions denied |
| Create WAF/CloudFront/subscription and CFN execution permissions | **Blocked:** ReadOnlyAccess caller; selected us-east-1/plan actions also explicitly denied in organization-policy evaluation |
| Real bucket/effective application IAM | Unverified; future dev resources and scoped application-role integration tests required |
| Lambda account concurrency/type support | **Blocked:** quota/unreserved pool both 10, incompatible with API reservation 3 and required unreserved 100; frontend CFN type lookup denied |
| Binance from eu-north-1 | Deferred until an approved isolated dev API exists; no probe resource created |
| Custom-domain ACM | No matching issued/pending modern-key summary; earlier public CAA finding is a later issuance gate, not a preview blocker |
| Actual account cost | CE and current price/resource baseline verified; net is credit-offset, future Free-CDN projections inapplicable until eligibility resolved |

**Ready for isolated dev deployment: no.** Authentication is resolved; account-plan eligibility, regional policy restrictions, quota/configuration, deployment identity and SAM/tooling still require review. No production deployment, merge, DNS change, EC2 modification or deletion is authorized or performed by this inspection.
