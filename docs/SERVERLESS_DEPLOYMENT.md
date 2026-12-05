# AWS portfolio deployment, DNS migration and rollback

**5 December final review:** deployment remains blocked. Read the [concurrency/CloudFront alternatives and required gates](SERVERLESS_FINAL_READINESS_REVIEW.md) before these future-use commands. No account-plan change or automatic paid fallback is allowed. Quota 10 is reverified; the retained API-only reservation requires >=103 (>=104 with refresh), assuming no other reservations. Suggested future request 110 is unsubmitted/unapproved. All commands that create a bucket/change set, stage code, publish data or invoke a function are AWS mutations and remain unexecuted.

Review-only delivery, 4 December 2026. Current production `https://investinghub.gorkemertas.com` remains on EC2. This task does not deploy, modify DNS, stop/delete AWS resources or merge PR #12. Cloud commands below are exact instructions for a separately reviewed and authorized operation, not commands executed during this task.

Complete the [account preflight](SERVERLESS_AWS_PREFLIGHT.md) first. It records the current access/eligibility blockers, account guard, exact isolated-dev parameters and custom-domain CAA finding. This runbook does not establish that the account is ready.

The [authenticated account report](SERVERLESS_AWS_ACCOUNT_REPORT.md) now establishes execution blockers: AWS Free account mode is excluded from CloudFront flat-rate plans, Lambda quota 10 conflicts with the API reservation, and the inspection identity is read-only with selected regional/organization-policy denies. Commands below remain preparation for a later approved operation after these issues and missing SAM tooling are resolved. No account upgrade, policy edit or quota request is authorized by this report.

## 1. Local validation and release artifacts

Use Node 24 for release validation, Python 3.13, PowerShell 7.3+, current AWS CLI v2/SAM and Linux Docker. Keep credentials out of source. Use a separate cloud Python environment; do not rewrite the research environment's dependency versions. Existing unit tests use disposable synthetic fixtures and do not retrain selected models.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
git switch feature/serverless-aws
npm ci
npm test
npm run typecheck
npm run lint
npm run build
npm run build:serverless
node scripts/smoke-serverless.mjs
npm run test:browser
npm run test:browser -w webapp -- --config playwright.portfolio.config.ts
python -m venv .serverless/venv
.serverless/venv/Scripts/python.exe -m pip install -r deploy/serverless/requirements-benchmark.txt cfn-lint==1.61.0 pyyaml==6.0.4
.serverless/venv/Scripts/python.exe -m unittest discover -s ml -p test_serverless.py -v
.serverless/venv/Scripts/python.exe -m unittest discover -s ml -p test_aws_preflight.py -v
.serverless/venv/Scripts/cfn-lint.exe deploy/serverless/template.yaml deploy/serverless/registry.yaml --regions eu-north-1
.serverless/venv/Scripts/cfn-lint.exe deploy/serverless/frontend.yaml --regions us-east-1
.serverless/venv/Scripts/python.exe deploy/serverless/check_security.py
.serverless/venv/Scripts/python.exe -m deploy.serverless.policy_matrix
```

On Linux use the venv's `bin/python` and `bin/cfn-lint`. Run the full original Python suite in the research environment: `python -m unittest discover -s ml -p 'test_*.py'`. Mongo integration tests require only a disposable test database; CI supplies one. Never target an application database.

Create NEW output directories; tools refuse existing outputs. The frozen-input tool reads the validated historical partitions, not production or Binance:

```powershell
.serverless/venv/Scripts/python.exe -m deploy.serverless.benchmark --output .serverless/replay-release --runs 3
.serverless/venv/Scripts/python.exe deploy/serverless/pack.py --output .serverless/models-release
.serverless/venv/Scripts/python.exe -m deploy.serverless.prepare_snapshots --models .serverless/models-release --fixture .serverless/replay-release/input.json --output .serverless/snapshots-release
node scripts/verify-snapshots.mjs .serverless/snapshots-release/forecasts-v2.json .serverless/snapshots-release/objective-forecasts.json .serverless/snapshots-release/predictions.json
.serverless/venv/Scripts/python.exe deploy/serverless/costs.py
```

The prepared examples use recorded historical/as-of clocks and remain labeled historical. Their original source/target times are not restamped; `snapshot-manifest.json` records actual preparation time separately. Bundle verification checks all selected bytes/IDs, MAE-first policy and selected-only daily state. Only the NEW SQLite copy changes. Save the source commit, pin, frozen-input SHA, snapshot manifest, publication files and SQLite with exact file metadata in a private release archive; do not commit weights, raw quotes, SQLite or credentials.

Optional image verification, with no AWS operations:

```powershell
docker buildx build --platform linux/amd64 --provenance=false --load -f deploy/serverless/Dockerfile -t investinghub-serverless:review .
docker run --rm --network none --entrypoint python investinghub-serverless:review -c "from deploy.serverless.runtime import lambda_handler, daily; from anomaly_reviews import load_policy; load_policy(); print('imports and anomaly policy passed')"
.serverless/venv/Scripts/python.exe -m deploy.serverless.container_benchmark --image investinghub-serverless:review --models .serverless/models-release --fixture .serverless/replay-release/input.json --reference .serverless/replay-release/ec2-code-output.json --output .serverless/linux-release --cold-runs 3 --warm-runs 5 --memory 1024 1536 2048
```

Historical [Linux measurements](serverless/measurements-2026-12-04.json) are preserved. No new accuracy claim follows from replay equality.

## 2. Future isolated AWS preview

Require separate deployment authorization. Use a paid AWS account eligible for CloudFront Free, verify available subscription quota and historical-usage eligibility, and confirm the PricingPlanManager CloudFormation resource is supported. Do not silently choose a paid plan. New application resources must never import the production EC2 instance, its data, address, networking or DNS records. Keep the optional refresh disabled initially.

```powershell
$AwsProfile = 'ih-dev' # configure/verify locally and apply the account guard from preflight first
$env:AWS_PROFILE = $AwsProfile
$Region = 'eu-north-1'
$Stage = 'dev'
$Stack = "investinghub-portfolio-$Stage"
$FrontStack = "investinghub-portfolio-web-$Stage"
$Pin = (Get-FileHash .serverless/models-release/manifest.json -Algorithm SHA256).Hash.ToLowerInvariant()
$Origins = 'https://preview.invalid'
Push-Location deploy/serverless
sam deploy --template-file template.yaml --config-file samconfig.toml --config-env $Stage --stack-name $Stack --no-execute-changeset --parameter-overrides "Environment=$Stage" "AllowedOrigins=$Origins" "ModelManifestSha256=$Pin" 'EnableInference=false'
Pop-Location
```

SAM stages API code in its private deployment bucket and creates a change set. Inspect the exact returned identifier:

```powershell
aws cloudformation describe-change-set --region $Region --stack-name $Stack --change-set-name <RETURNED_CHANGE_SET>
```

Require only new API/storage/log/IAM resources and no EC2/ECS/Scheduler/DNS resource. A reviewed deployer can then execute that specific change set:

```powershell
aws cloudformation execute-change-set --region $Region --stack-name $Stack --change-set-name <RETURNED_CHANGE_SET> --disable-rollback
aws cloudformation wait stack-create-complete --region $Region --stack-name $Stack
$Outputs = (aws cloudformation describe-stacks --region $Region --stack-name $Stack | ConvertFrom-Json).Stacks[0].Outputs
$Bucket = ($Outputs | Where-Object OutputKey -EQ PublicationBucket).OutputValue
$ApiOrigin = ($Outputs | Where-Object OutputKey -EQ ApiOrigin).OutputValue
$env:PUBLICATION_BUCKET = $Bucket
$env:AWS_DEFAULT_REGION = $Region
.serverless/venv/Scripts/python.exe -m deploy.serverless.upload_models --directory .serverless/models-release
.serverless/venv/Scripts/python.exe -m deploy.serverless.publish_snapshots --models .serverless/models-release --directory .serverless/snapshots-release
Invoke-RestMethod "$ApiOrigin/api/health"
Invoke-RestMethod "$ApiOrigin/api/ready"
```

Uploader/publisher permissions belong to a reviewed operator identity, not the API. Scope model PUT/GET to `models/$Pin/*`, publication GET/conditional PUT to this NEW bucket's `publications/minute/*` and `publications/daily/*`, plus ListBucket on that bucket conditioned on those same requested prefixes and `NumericEquals: {s3:max-keys: 1}` for the existing one-key probes. Do not grant root/empty-prefix listing or apply listing conditions to object operations. No delete, model promotion, EC2 or DNS permission is needed. The first upload verifies identical existing bytes on retry. Publication preflight invokes the actual shared schemas and checks SQLite before its first write. Keep the local source files/metadata stable while publishing. Never edit heads by hand.

Create the frontend in us-east-1, without a custom-domain alias or DNS record:

```powershell
aws cloudformation create-change-set --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-preview --change-set-type CREATE --template-body file://deploy/serverless/frontend.yaml --parameters "ParameterKey=Environment,ParameterValue=$Stage" "ParameterKey=ApiOrigin,ParameterValue=$ApiOrigin"
aws cloudformation wait change-set-create-complete --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-preview
aws cloudformation describe-change-set --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-preview
```

Review the private S3/OAC/distribution, dedicated functions/WAF and **FREE** subscription. WAF exists before subscription activation; any failed activation needs immediate review because standalone WAF/distribution usage may be billed. After the separate change-set approval:

```powershell
aws cloudformation execute-change-set --region us-east-1 --stack-name $FrontStack --change-set-name portfolio-preview --disable-rollback
aws cloudformation wait stack-create-complete --region us-east-1 --stack-name $FrontStack
$FrontOutputs = (aws cloudformation describe-stacks --region us-east-1 --stack-name $FrontStack | ConvertFrom-Json).Stacks[0].Outputs
$Website = ($FrontOutputs | Where-Object OutputKey -EQ WebsiteBucket).OutputValue
$PreviewOrigin = ($FrontOutputs | Where-Object OutputKey -EQ PreviewOrigin).OutputValue
$Distribution = ($FrontOutputs | Where-Object OutputKey -EQ DistributionId).OutputValue
$PlanStatus = ($FrontOutputs | Where-Object OutputKey -EQ FreePlanStatus).OutputValue
if ($PlanStatus -ne 'ACTIVE') { throw 'Free plan not ACTIVE; stop and review, do not assume $0 pricing' }
```

Save the subscription ARN and verify actual current status with the PricingPlanManager console/API; CloudFormation output is a creation-time snapshot. Verify `CurrentPlanTier=FREE`, dedicated WAF association, no paid add-ons and both buckets' public-access blocks. A failed eligibility check is a release blocker, not permission to deploy a paid alternative.

Update only the NEW dev API stack's CORS allowlist by repeating the SAM change-set procedure with `$Origins = $PreviewOrigin`, the same pin and `EnableInference=false`. Review/execute the returned update change set with `--disable-rollback` and use `stack-update-complete` instead of the create waiter. Add the production origin only during a separately authorized production deployment. Then build and upload the frontend:

```powershell
$env:VITE_API_ORIGIN = $ApiOrigin
npm run build -w shared
npm run typecheck -w webapp
node scripts/build-portfolio.mjs .serverless/frontend-release
$BuildRoot = (Resolve-Path .serverless/frontend-release).Path
aws s3 cp "$BuildRoot/assets/" "s3://$Website/assets/" --recursive --cache-control 'public,max-age=31536000,immutable'
aws s3 cp "$BuildRoot/" "s3://$Website/" --recursive --exclude 'assets/*' --exclude 'index.html' --cache-control 'no-cache'
$IndexPut = aws s3api put-object --bucket $Website --key index.html --body "$BuildRoot/index.html" --content-type text/html --cache-control 'no-cache,max-age=0,must-revalidate' | ConvertFrom-Json
$IndexPut.VersionId
aws cloudfront create-invalidation --distribution-id $Distribution --paths '/index.html' '/' '/portfolio' '/learn' '/learning-hub' '/predictions' '/future-analysis'
```

Require release.json to name the reviewed commit, exact API origin, portfolioDemo=true and workingTreeDirty=false before upload. Save the index VersionId, source commit, release.json API origin, build directory, model pin and API change-set IDs in the private release record. Assets upload before index; no sync/delete or old-version cleanup occurs. Build outputs must be new directories. The production build's one snapshot query is shared across pages; reload only rereads JSON.

## 3. Optional operator Lambda refresh

This is unnecessary for the default demo. If separately approved, bootstrap only the optional ECR repository and review the returned change set before execution:

```powershell
$RegistryStack = "investinghub-portfolio-registry-$Stage"
aws cloudformation create-change-set --region $Region --stack-name $RegistryStack --change-set-name optional-registry --change-set-type CREATE --template-body file://deploy/serverless/registry.yaml --parameters "ParameterKey=Environment,ParameterValue=$Stage"
aws cloudformation wait change-set-create-complete --region $Region --stack-name $RegistryStack --change-set-name optional-registry
aws cloudformation describe-change-set --region $Region --stack-name $RegistryStack --change-set-name optional-registry
```

After its separate approval:

```powershell
aws cloudformation execute-change-set --region $Region --stack-name $RegistryStack --change-set-name optional-registry --disable-rollback
aws cloudformation wait stack-create-complete --region $Region --stack-name $RegistryStack
$RegistryOutputs = (aws cloudformation describe-stacks --region $Region --stack-name $RegistryStack | ConvertFrom-Json).Stacks[0].Outputs
$RepositoryUri = ($RegistryOutputs | Where-Object OutputKey -EQ RepositoryUri).OutputValue
$RegistryHost = $RepositoryUri.Split('/')[0]
$Tag = git rev-parse HEAD
aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $RegistryHost
docker tag investinghub-serverless:review "${RepositoryUri}:$Tag"
docker push "${RepositoryUri}:$Tag"
$Digest = aws ecr describe-images --region $Region --repository-name "investinghub-serverless-$Stage" --image-ids "imageTag=$Tag" --query 'imageDetails[0].imageDigest' --output text
$ImageUri = "${RepositoryUri}@$Digest"
```

Use only the image built/validated from that reviewed commit. Review basic ECR vulnerability findings and account scan configuration; optional enhanced Inspector scanning may add charges and is not enabled by these templates.

Create a reviewed SAM UPDATE change set with the same parameters, `EnableInference=true`, `MinuteMemoryMb=1024` and `InferenceImageUri=<EXACT_REPOSITORY_URI>@sha256:<VERIFIED_DIGEST>`. Retain the same model pin. The fixed runbook stack names match the repository's exact Lambda source-ARN condition; do not rename stacks/functions without reviewing that policy. No Scheduler, Fargate, VPC or public inference route is created.

Invoke only with an IAM identity allowed `lambda:InvokeFunction` on `${Stack}-refresh`; add GetFunction/GetFunctionConfiguration for state inspection and log reads only for its log group:

```powershell
$RefreshFunction = "$Stack-refresh"
$Now = [DateTimeOffset]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
@{scheduledAt=$Now} | ConvertTo-Json -Compress | Set-Content -Encoding utf8NoBOM .serverless/refresh-event.json
aws lambda invoke --region $Region --function-name $RefreshFunction --cli-binary-format raw-in-base64-out --payload file://.serverless/refresh-event.json .serverless/refresh-response.json
Get-Content .serverless/refresh-response.json
```

After multiple idle weeks the first call may return ResourceNotReady while the image is reoptimized. Inspect the state, wait with `aws lambda wait function-active-v2 --region $Region --function-name $RefreshFunction`, generate a NEW current timestamp/event and invoke again. Investigate other failures; do not loop blindly, reuse expired events or restamp forecasts. Require `status=published`, correct pin/checksums and both formats. Preserve unavailable rows and historical labels. Collect REPORT Init/Billed Duration/Max Memory Used to replace the explicit 20-second cost budget. Never invoke the retained 25-minute daily helper in Lambda or train a model in AWS.

## 4. Acceptance gates before DNS

- Check the default CloudFront preview HTTPS and every SPA route, language/theme, guest trades/watchlist persistence, charts/technical analysis, live market data and outage behavior. Guest data is origin-specific browser storage. Keeping the public hostname preserves its existing guest storage; preview-hostname data does not migrate automatically. Export it if needed.
- Seeded `/api/ready` must be 200 even when valid historical forecasts are expired. `/api/demo/snapshots` must say historical_only; old live endpoints must still return unavailable on expiry. Verify original generation/as-of times and experimental/evaluation labels; no browser action invokes ML.
- Confirm actual Lambda/API Gateway Binance access from Stockholm. Validate quotas, cold-response latency, CORS, spoofed-source-IP handling, distributed limiting/429, fail-closed S3 outage and bounded request sizes/timeouts. No fabricated fallback quote or forecast is acceptable.
- Use IAM Access Analyzer and effective-role simulation for the new account resources. API publication/model writes, model/SQLite reads and inference invocation must be denied. Optional worker model writes and daily-prefix writes must be denied. Verify root/omitted/empty/foreign-prefix listing denial and authorized exact-key probes for both roles, especially first-counter/head creation after a missing GET 403. Existing-but-unreadable keys and denied/failed probes must fail closed. Verify real conditional 412/conflict behavior, bucket versioning and interrupted/retried publication, preserving previous complete heads and all versions.
- Verify Free-plan eligibility/ACTIVE status and actual allowance usage. Review dependency/image findings and measured billing. API origin costs are separate from the Free CDN. No continuous-freshness soak is required for historical examples; public availability and honest expiry presentation remain acceptance criteria.

## 5. Future production DNS migration and rollback

No DNS change is performed now. Once the preview passes and production deployment is separately authorized, repeat with `Environment=prod`, new prod stacks/buckets and the same reviewed artifact policy; do not point the public domain at dev.

For later domain authorization, request or select an issued, non-exportable public ACM certificate for `investinghub.gorkemertas.com` in us-east-1. Review CAA and complete its DNS validation through the existing authoritative provider only after explicit DNS approval. Record the existing hostname A/AAAA/CNAME/ALIAS records and TTL verbatim, and confirm the EC2 certificate remains valid across the rollback window. Do not move the parent zone or alter unrelated records.

Create/review a frontend UPDATE change set with `AliasDomain=investinghub.gorkemertas.com`, the issued `CertificateArn`, existing Environment/ApiOrigin and all existing resources retained. Once the distribution is deployed and HTTPS verified, change only this hostname's approved DNS target to its CloudFront domain (Route 53 A/AAAA aliases if already using Route 53, otherwise the provider-supported CNAME). Preserve the public hostname and keep EC2 running throughout propagation and the rollback window. Record the exact changed records and target; do not guess a CloudFront hostname.

Rollback procedures:

1. **Before DNS changes:** production is still EC2. Leave it and DNS unchanged. Preserve the new resources and inspect failures; do not delete stacks/buckets or use a paid-plan fallback automatically.
2. **After domain cutover:** restore the exported hostname records and original TTL at the authoritative provider. Verify the still-running EC2 `/api/health`, guest flows and HTTPS as caches expire. No EC2 recreation, Compose change or serverless database overwrite is required.
3. **Frontend release:** copy the saved good index version to a NEW current version, preserving all immutable assets, then invalidate the same paths:

```powershell
$GoodIndexVersion = '<RECORDED_GOOD_INDEX_VERSION>'
$CopySource = "$Website/index.html?versionId=$([Uri]::EscapeDataString($GoodIndexVersion))"
aws s3api copy-object --bucket $Website --key index.html --copy-source $CopySource --metadata-directive COPY
aws cloudfront create-invalidation --distribution-id $Distribution --paths '/index.html' '/' '/portfolio' '/learn' '/learning-hub' '/predictions' '/future-analysis'
```

4. **API/image:** rebuild the recorded good portfolio release commit in a separate checkout (never the superseded continuous-worker template), build its Lambda bundle and create a reviewed SAM UPDATE change set with its compatible pin, original origin allowlist and known image digest/configuration. Preserve the new S3 resources and data. Execute only that reviewed change set; never reset the production EC2 checkout.
5. **Snapshots:** republish the saved validated same-pin local snapshot directory using `publish_snapshots.py`; it acquires fresh current-slot leases and commits new heads without altering historical forecast times or deleting old generations. File metadata must still satisfy the original SQLite attestation. If metadata was lost, stop or rerun local preparation from the saved selected bundle/frozen input into a NEW directory, then validate/publish. Never disable verification to force a rollback. A different model pin requires a separately reviewed release/stack; readers reject mismatches.

Retain policies are not universal: IAM/log/API resources lack them. A future create/update must explicitly preserve successfully provisioned resources on failure and reject unintended remove/replacement actions; do not assume bucket retention alone prevents all cleanup. Retained failed resources can remain billable and require a separate cost/remediation decision.

## 6. EC2 retirement candidates after successful migration

This is an inventory for later approval, not permission or deletion commands. The 4 December account inspection recorded concrete IDs privately; reverify exact resources, associations and backups before any separately authorized action.

| Candidate | Required evidence before separately approved removal |
| --- | --- |
| Existing Stockholm t3.small Ubuntu 24.04 instance serving this demo | Production CloudFront/API smoke and rollback window complete; no shared workloads; retain an agreed recovery path |
| Its attached EBS root/data volumes | Original SQLite databases, all selected/candidate model artifacts, source/configuration and required runtime data archived read-only with verified checksums; explicit volume/data-retention approval |
| Its public IPv4 / any attached Elastic IP allocation | DNS fully points to CloudFront, no rollback dependency and no other association; stopping alone may leave an allocated address billable |
| EC2-specific backup snapshots/AMIs | Separate retention decision after restore verification; preserve required original data/model archives |
| Dedicated EC2-only security groups, instance profile/roles and obsolete monitoring | Confirm they are unshared, not needed by the new stacks or other applications and no longer referenced |
| Old Compose/Caddy/backend/ML services and cron jobs | They retire with the instance only after successful migration; never stop them during this task |

Keep the domain, shared DNS zone, production ACM/CloudFront/OAC/S3/API resources and required archives. Retained EBS/snapshots/addresses can continue billing, so reconcile actual costs before claiming savings against the observed **$20.824/30-day gross baseline**, before credits/tax/variable usage. No existing file, model artifact, database, EC2 instance or AWS resource is deleted by this task.
