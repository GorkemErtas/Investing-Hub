# Serverless deployment and rollback runbook

**Review-only delivery, 4 December 2026. No commands in the cloud phases below have been executed.** This task authorizes local implementation, commits, push and a pull request. It does not authorize deployment, DNS changes, stopping EC2, merging, or deleting AWS resources. The existing demo at `https://investinghub.gorkemertas.com` stays on EC2 throughout this work.

Cloud phases are instructions for a separately authorized future operation. Use a new stack and generated bucket; never supply existing EC2 resources as stack-managed resources. Keep the current domain, EC2 worker and original artifact/database paths untouched during validation.

## 1. Local preparation and verification

From the repository root, using Node 24 for release validation, Python 3.13, AWS CLI v2, SAM CLI and a Linux Docker engine. PowerShell examples assume PowerShell 7. Use a **separate** Python environment for cloud dependencies because botocore's `python-dateutil<3` requirement differs from the existing research environment.

```powershell
git switch feature/serverless-aws
npm ci
npm test
npm run typecheck
npm run build
npm run build:serverless
node scripts/smoke-serverless.mjs
npm run test:browser
python -m venv .serverless/venv
.serverless/venv/Scripts/python.exe -m pip install -r deploy/serverless/requirements-benchmark.txt cfn-lint==1.61.0 pyyaml==6.0.4
.serverless/venv/Scripts/python.exe -m unittest discover -s ml -p test_serverless.py -v
.serverless/venv/Scripts/python.exe deploy/serverless/check_security.py
.serverless/venv/Scripts/cfn-lint.exe deploy/serverless/template.yaml deploy/serverless/registry.yaml --regions eu-north-1
docker buildx build --platform linux/amd64 --provenance=false --load -f deploy/serverless/Dockerfile -t investinghub-serverless:review .
docker run --rm --network none --entrypoint python investinghub-serverless:review -c "from deploy.serverless.runtime import lambda_handler, daily; print('inference imports passed')"
```

On Linux use `.serverless/venv/bin/python` and `.serverless/venv/bin/cfn-lint`. Run the complete original Python suite in the original research environment with `python -m unittest discover -s ml -p 'test_*.py'`. Real Mongo tests require a disposable local test server and `MONGO_TEST_PORT`; never point tests at the application database. CI provisions its own isolated Mongo service. No Mongo service is required by the guest Lambda.

Offline model replay and packaging use **new** output directories; existing output directories are rejected:

```powershell
.serverless/venv/Scripts/python.exe -m deploy.serverless.benchmark --output .serverless/replay-release --runs 3
.serverless/venv/Scripts/python.exe deploy/serverless/pack.py --output .serverless/models-release
.serverless/venv/Scripts/python.exe deploy/serverless/costs.py
```

The replay uses validated local historical partitions and compares every output field with the EC2 inference source code on the same frozen inputs. It writes raw input, EC2-code output and cold-process measurements under the ignored output directory. It does not run on live EC2, measure AWS performance, assess predictive accuracy or contact Binance. Do not present this as deployed-environment parity. Run the same frozen fixture in the built Linux image before cloud approval; differences or unavailable outputs must be investigated before release.

For a Linux replay, mount the repository's selected registries and frozen input **read-only**, and write only a fresh output directory:

```powershell
$Repo = (Get-Location).Path
$ReplayOutput = Join-Path $Repo '.serverless/linux-replay'
New-Item -ItemType Directory $ReplayOutput
$DockerReplayArgs = @('run', '--rm', '--network', 'none', '--entrypoint', 'python',
  '--mount', "type=bind,source=$Repo,target=/workspace,readonly",
  '--mount', "type=bind,source=$ReplayOutput,target=/replay",
  'investinghub-serverless:review', '/workspace/deploy/serverless/benchmark.py',
  '--child', '--local', '/workspace/ml/artifacts/local',
  '--runtime-root', '/var/task',
  '--fixture', '/workspace/.serverless/replay-release/input.json', '--output', '/replay/result.json')
docker @DockerReplayArgs
```

The original source and frozen data remain mounted read-only. Compare `linux-replay/result.json`'s `output` with `replay-release/ec2-code-output.json`; require exact discrete fields/model identities and document numerical differences with explicit tolerances if platform floating-point differences occur. No observed differences may be silently called identical.

## 2. Future isolated dev environment — authorization required

First select a deployment profile, verify its account ID with `aws sts get-caller-identity`, and verify region `eu-north-1`. No credentials belong in this repository. Verify the account supports the configured reserved concurrency and has permission to create only the new stack resources. The deployment identity also needs CloudWatch log-delivery setup permissions; application roles do not receive them. [HTTP API logging permissions](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-logging.html). Inspect the target subnets for an Internet Gateway route; the templates create neither an Internet Gateway nor a NAT gateway. VPC and subnet parameters identify existing networking but do not import or modify those resources.

Set these non-secret values to reviewed real values:

```powershell
$Region = 'eu-north-1'
$Stage = 'dev'
$Stack = 'investinghub-serverless-dev'
$RegistryStack = "investinghub-serverless-registry-$Stage"
$FrontendOrigin = 'https://YOUR-REVIEWED-PREVIEW.vercel.app'
$VpcId = 'vpc-REPLACE'
$SubnetIds = 'subnet-REPLACE1,subnet-REPLACE2'
$Pin = (Get-FileHash .serverless/models-release/manifest.json -Algorithm SHA256).Hash.ToLowerInvariant()
$Tag = git rev-parse HEAD
```

The new registry bootstrap is separate so the image exists before Lambda is created:

```powershell
aws cloudformation deploy --region $Region --stack-name $RegistryStack --template-file deploy/serverless/registry.yaml --parameter-overrides "Environment=$Stage"
$RegistryOutputs = (aws cloudformation describe-stacks --region $Region --stack-name $RegistryStack | ConvertFrom-Json).Stacks[0].Outputs
$RepositoryUri = ($RegistryOutputs | Where-Object OutputKey -EQ RepositoryUri).OutputValue
$RepositoryArn = ($RegistryOutputs | Where-Object OutputKey -EQ RepositoryArn).OutputValue
$RegistryHost = $RepositoryUri.Split('/')[0]
aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $RegistryHost
docker tag investinghub-serverless:review "${RepositoryUri}:$Tag"
docker push "${RepositoryUri}:$Tag"
$Digest = aws ecr describe-images --region $Region --repository-name "investinghub-serverless-$Stage" --image-ids "imageTag=$Tag" --query 'imageDetails[0].imageDigest' --output text
$ImageUri = "${RepositoryUri}@$Digest"
```

Review ECR scan findings before proceeding. The image digest and bundle pin, not a mutable tag, identify this release. Save their values with the source commit and configuration in a private release record.

Create a change set for the isolated stack with **both schedules disabled**:

```powershell
$SamArgs = @('deploy', '--template-file', 'template.yaml', '--config-file', 'samconfig.toml',
  '--config-env', $Stage, '--stack-name', $Stack, '--no-execute-changeset',
  '--parameter-overrides', "Environment=$Stage", 'ScheduleState=DISABLED', 'EnableDaily=true',
  "AllowedOrigins=$FrontendOrigin", "ModelManifestSha256=$Pin", "InferenceImageUri=$ImageUri",
  "InferenceRepositoryArn=$RepositoryArn", "DailyVpcId=$VpcId", "DailySubnetIds=$SubnetIds")
Push-Location deploy/serverless
sam @SamArgs
Pop-Location
```

Inspect the returned change set with `aws cloudformation describe-change-set --region $Region --stack-name $Stack --change-set-name <RETURNED_CHANGE_SET>`. It must contain only new serverless resources, with no EC2 instance, ECS service, DNS record or existing bucket/database. A later authorized deployer can execute exactly that reviewed change set with `aws cloudformation execute-change-set --region $Region --stack-name $Stack --change-set-name <RETURNED_CHANGE_SET>`, then `aws cloudformation wait stack-create-complete --region $Region --stack-name $Stack`. For updates, use the corresponding `stack-update-complete` waiter. Stop on command errors; do not continue using empty outputs.

Read outputs and upload the selected bundle using immutable writes:

```powershell
$Outputs = (aws cloudformation describe-stacks --region $Region --stack-name $Stack | ConvertFrom-Json).Stacks[0].Outputs
$Bucket = ($Outputs | Where-Object OutputKey -EQ PublicationBucket).OutputValue
$ApiOrigin = ($Outputs | Where-Object OutputKey -EQ ApiOrigin).OutputValue
$DailyCluster = ($Outputs | Where-Object OutputKey -EQ DailyClusterArn).OutputValue
$DailyTask = ($Outputs | Where-Object OutputKey -EQ DailyTaskArn).OutputValue
$DailyGroup = ($Outputs | Where-Object OutputKey -EQ DailySecurityGroupId).OutputValue
$env:PUBLICATION_BUCKET = $Bucket
$env:AWS_DEFAULT_REGION = $Region
.serverless/venv/Scripts/python.exe -m deploy.serverless.upload_models --directory .serverless/models-release
Invoke-RestMethod "$ApiOrigin/api/health"
```

The uploader needs `s3:PutObject` and `s3:GetObject` only for `models/$Pin/*` in this new bucket. It refuses conflicting existing bytes. A fresh `/api/ready` returns 503 until all publications have been generated; health alone is insufficient.

Seed one minute invocation and one finite daily task, retaining schedules disabled:

```powershell
$Now = [DateTimeOffset]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
@{scheduledAt=$Now} | ConvertTo-Json -Compress | Set-Content -Encoding utf8NoBOM .serverless/minute-event.json
aws lambda invoke --region $Region --function-name "${Stack}-minute" --cli-binary-format raw-in-base64-out --payload file://.serverless/minute-event.json .serverless/minute-response.json
$Network = @{awsvpcConfiguration=@{subnets=$SubnetIds.Split(',');securityGroups=@($DailyGroup);assignPublicIp='ENABLED'}}
$Overrides = @{containerOverrides=@(@{name='daily';environment=@(@{name='SCHEDULED_AT';value=$Now})})}
$Network | ConvertTo-Json -Depth 10 -Compress | Set-Content -Encoding utf8NoBOM .serverless/daily-network.json
$Overrides | ConvertTo-Json -Depth 10 -Compress | Set-Content -Encoding utf8NoBOM .serverless/daily-overrides.json
aws ecs run-task --region $Region --cluster $DailyCluster --task-definition $DailyTask --launch-type FARGATE --count 1 --network-configuration file://.serverless/daily-network.json --overrides file://.serverless/daily-overrides.json
```

Inspect `failures` in the RunTask response and save the returned task ARN. Use `aws ecs wait tasks-stopped --region $Region --cluster $DailyCluster --tasks <TASK_ARN>` and `aws ecs describe-tasks --region $Region --cluster $DailyCluster --tasks <TASK_ARN>`; require exit code 0 and verified publication. The minute snapshot may expire while the daily task runs. Generate another minute with a **new current timestamp** for a full readiness check; a successful duplicate slot is intentionally skipped. Do not bypass leases or overwrite heads to make tests pass.

When isolated seeding passes, prepare a second reviewed SAM change set with the same parameter list and `ScheduleState=ENABLED`. Apply it only for this dev stack. Daily remains finite; schedules do not create an ECS service. A failed daily execution needs log review and an explicit retry after release/expiry of its lease. Scheduler delivery failures are distinct from inference failures; neither is treated as publication success.

## 3. Future Vercel preview and release gates

Create a **new** Vercel project after approval, with Root Directory `webapp` and access to files outside the root for the shared workspace. Retain `webapp/vercel.json` build/install settings. Set `VITE_API_ORIGIN=$ApiOrigin` for the intended environment. It is a public origin, never a credential. Keep Git auto-deploy disabled; use an explicitly authorized manual preview. Include that preview's exact origin in `AllowedOrigins`, regenerate a reviewed change set if it changes, and verify CORS from the browser. Do not add the production custom domain during this phase.

Before any production decision require:

1. Node 24/Linux CI, image build/import smoke, packaged adapter and all API contracts, checksum corruption, stale/future publications, duplicate/out-of-order events and lease-takeover tests pass.
2. Frozen input/model hashes match across the original inference code and built image. A live-EC2 execution comparison has **not** been performed in this task; use an already approved reference artifact or a separate isolated copy, with identical input and clock. Never retrain or modify the live worker to obtain a result.
3. In the isolated dev environment, confirm Binance's actual reachability/rate behavior, cold and warm runs, daily completion, eight selected daily model IDs, and unchanged MAE-first selections. No unavailable result may be hidden.
4. Run a multi-day freshness soak spanning daily execution and cold environments. Sample both publication generation and source-candle ages and per-horizon expiry. Compare fresh-response availability and gaps with the EC2 baseline, including scheduler jitter. **No 90-second threshold change is authorized.** If availability regresses, do not cut over.
5. Export CloudWatch logs and record Lambda REPORT `Duration`, `Billed Duration`, `Init Duration`, `Memory Size`, and `Max Memory Used`. Correlate `minute_finished` request IDs with successful publications; count skips, errors and timeouts separately. Report sample counts, p50/p95/p99 and maximum memory for cold and warm runs. Daily `daily_task_finished` reports wall time and child RSS; inspect task exit/stopped reason. Run a bounded concurrency/burst test, verify source-IP isolation and 429 responses, and measure S3 contention and API billed duration. Replace cost assumptions with these results.
6. Check effective IAM in the deployed **new** stack: extract each inline role policy using `aws iam get-role-policy`, run `aws accessanalyzer validate-policy --policy-type IDENTITY_POLICY --policy-document file://<EXPORTED_POLICY>`, and investigate findings. Use `aws iam simulate-principal-policy` to verify the API cannot write publications/models or delete objects, worker roles cannot modify models or the other job's prefix, and Scheduler can invoke only its own target/pass only its own task roles. Offline lint is not this result.
7. Confirm account allowances, Vercel eligibility and a measured cost budget. Review npm/image findings; the workspace currently has pre-existing npm advisories and is not security-cleared merely by these migration checks.

Only after these gates and a separate production authorization, repeat the isolated process with `Environment=prod`, a separate prod registry/stack/bucket, reviewed production configuration and disabled schedules initially. Do not reuse dev pointers, data buckets or roles. Do not point the production domain at dev.

## 4. Future domain cutover and rollback

No DNS changes are part of this PR. The intended production hostname remains `investinghub.gorkemertas.com`. Once separately authorized, export its exact existing DNS records/TTL, record the current Vercel release URL if any, keep EC2 healthy, and stage the verified prod API origin in the Vercel production environment. Add the hostname in the reviewed Vercel project's Settings → Domains. Use the exact DNS target and verification records supplied for that project; do not guess a target or alter the parent domain's unrelated records. Change only the reviewed hostname records, then verify HTTPS, SPA deep links, API CORS, guest persistence, all forecast formats and freshness. EC2 remains available for rollback. Stopping/releasing it or its IPv4 address requires another explicit task.

Rollback depends on the phase:

- **Before DNS cutover:** production is still EC2. Leave its DNS and deployment alone. Disable only the new stack schedules by creating/executing a reviewed SAM update with the same parameters and `ScheduleState=DISABLED`. Keep `EnableDaily=true` if already provisioned, to avoid deleting task resources. Allow an in-flight finite task to exit; do not delete its state.
- **After a separately authorized DNS cutover:** restore the exact previously exported hostname records and TTL at the authoritative DNS provider. The still-running EC2 deployment resumes traffic as caches expire. Verify the existing HTTPS health and guest flows. Do not recreate EC2, modify its Compose configuration, or copy the serverless state over its original data.
- **Vercel application rollback while retaining serverless:** use `vercel rollback <RECORDED_GOOD_DEPLOYMENT_URL>` in the linked project, then verify that release's public API origin and the API CORS allowlist. [Vercel rollback CLI](https://vercel.com/docs/cli/rollback).
- **API/image rollback:** rebuild the recorded good source commit in a separate checkout and create a reviewed SAM change set with its original image digest, the **same compatible model pin**, and recorded environment values. Keep the existing bucket, database snapshots and publications. Readers continue to reject stale data during recovery.
- **Model-pin change:** the daily worker rejects a previous state bound to a different pin. Use a new isolated stack/bucket with a newly verified bundle and repeat the gates, or obtain a separately reviewed state-rebase procedure. Never relabel old state or manually overwrite publication heads. Keeping the previous stack intact provides a concrete rollback target.

No rollback command here deletes AWS resources, model artifacts, databases or publication history. Keep release records and all generated data out of Git. The pull request must remain unmerged until review and the requested validation gates are resolved.
