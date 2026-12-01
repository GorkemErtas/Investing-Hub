# AWS EC2 portfolio demo

This is an operator-run deployment for one Ubuntu 24.04 LTS **x86_64 t3.small**
(2 vCPU, 2 GiB RAM), 2 GiB swap and a 20 GiB EBS disk. Nothing in this repository
provisions AWS resources or deploys on push. The pull request does not deploy or
merge anything. Keep the existing Windows workflow (`.\dev.ps1`) and local
`docker-compose.yml`; this guide uses the separate `docker-compose.ec2.yml`.

## What runs

| Service | Purpose | RAM limit | RAM + swap limit | CPU limit |
| --- | --- | --- | --- | --- |
| web | Built React SPA, Caddy proxy and automatic domain TLS | 128 MiB | 192 MiB | 0.25 |
| backend | Express, cached market data, snapshot readers, optional accounts | 320 MiB | 448 MiB | 0.50 |
| ml | One scheduler and at most one finite inference child | 896 MiB | 1408 MiB | 1.00 |

Limits leave about 700 MiB of physical RAM for Ubuntu, Docker and filesystem
cache. These are starting budgets, not measured EC2 capacity guarantees. There
is no MongoDB container, GPU, model training, research runner, extra cron daemon,
push polling or paid AI integration in the default demo. Both current direction
and volatility outputs, optional price projections, daily predictions, charts,
Learning Hub, themes, languages and browser guest portfolios remain available.

Only Caddy publishes host ports (80/443). Express runs as UID 1000 with shared
group 10001 and a read-only publication directory. ML runs as UID/GID 10001.
All three have restart policies, health checks, PID/resource limits, read-only
root filesystems and Docker logs capped at 3 × 5 MiB per service. Caddy certificate
state uses two persistent Docker volumes; model/data state uses an EBS directory.
No Docker socket or AWS credentials enter a container.

## 1. Check the instance and network

In the EC2 security group, permit TCP 22 **only from your administrative public
IP/32**, and TCP 80/443 from your intended visitors (public demo: `0.0.0.0/0`).
Add IPv6 rules only if you actually configure IPv6. Do not open 5000, 8081, 27017
or Docker's daemon port. Keep outbound HTTPS/DNS connectivity; Binance public
market data requires no Binance API key. This instance's Binance connectivity
was already verified, but provider region restrictions or outages can change.
Use IMDSv2 and no instance role unless another explicitly configured feature
needs one. No AWS access key is needed by the app.

From local PowerShell, replace these three values once:

```powershell
$Ec2Host = 'YOUR_EC2_PUBLIC_IPV4'
$Ec2Key = 'C:\private\investing-hub.pem'
$Ec2Target = "ubuntu@${Ec2Host}"
ssh -i $Ec2Key $Ec2Target
```

On Ubuntu, verify the supplied infrastructure:

```bash
uname -m                         # x86_64
lsb_release -ds                 # Ubuntu 24.04 LTS
free -h                         # approximately 2 GiB RAM and 2 GiB swap
swapon --show
df -h /                         # enough space on the 20 GiB disk
sudo docker version
sudo docker compose version     # Compose v2 plugin
sudo systemctl enable --now docker
# Small operator tools used by the commands below (no Docker reinstall).
sudo apt-get update
sudo apt-get install -y git curl ca-certificates nano
```

If Docker is missing, use the [official Ubuntu installation instructions](https://docs.docker.com/engine/install/ubuntu/),
including the Compose plugin. Existing Docker/Compose and swap need no reinstall.
Docker-published ports can bypass UFW; the security group and the absence of API
port bindings are the ingress boundary. Do not disable Docker's firewall rules.

## 2. Package the existing local models

Git does **not** contain pretrained weights or the lifecycle SQLite database.
Run these commands in the original Windows repository with its working `.venv`.
Stop local ML workers/daily tasks while creating the bundle so its frozen
registries cannot change mid-copy. Do not run `train`, `benchmark`, research,
`registry`, or `local-prepare` on EC2.

Required source artifacts:

| Local source | Bundle location | Why |
| --- | --- | --- |
| `ml/data/lifecycle.sqlite3` | `data/ml/lifecycle.sqlite3` | Eight selected daily models, verified candles, metadata and immutable history; weights are stored inside SQLite |
| `ml/artifacts/local/prices.json` | `data/ml/local/prices.json` | Current frozen price selections |
| `ml/artifacts/local/objectives.json` | `data/ml/local/objectives.json` | Current frozen direction/volatility selections |
| Only numeric JSON files referenced by those registries | `data/ml/local/<unchanged filename>` | Exact selected model weights and calibration |
| `ml/artifacts/local/selection.json` | `data/ml/local/selection.json` | Current MAE-first policy and evaluation disclosure |

The packaging helper takes a consistent SQLite backup under the existing job
lock, checks model/registry integrity, copies only referenced artifacts and writes
a checksum manifest. It never modifies the original database or selects/trains a
model. It refuses an existing output directory. No raw CSV/Parquet datasets,
archived models, unselected weights, runtime locks or secrets are transferred.
Old prediction snapshots are deliberately regenerated on EC2: a copied SQLite
file has a different nanosecond stamp and minute publications expire quickly.

```powershell
# From repository root; choose a NEW directory for each package.
$BundleDir = Join-Path (Get-Location) '.npm-cache/ec2-demo-transfer-001'
.\.venv\Scripts\python.exe deploy/ec2/artifacts.py pack --output $BundleDir
if ($LASTEXITCODE -ne 0) { throw 'Artifact packaging failed' }
$Archive = Join-Path $BundleDir 'investing-hub-artifacts.tar.gz'
$ArchiveHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Archive).Hash.ToLowerInvariant()
"$ArchiveHash  investing-hub-artifacts.tar.gz" | Set-Content -Encoding ascii (Join-Path $BundleDir 'investing-hub-artifacts.tar.gz.sha256')
scp -i $Ec2Key $Archive (Join-Path $BundleDir 'investing-hub-artifacts.tar.gz.sha256') "${Ec2Target}:/home/ubuntu/"
```

The pack result includes `requiresTorch`. The current eight daily selections use
Ridge, Random Forest and Gradient Boosting, so this is **false**. Current minute
LSTM artifacts already use the existing NumPy inference kernel. No inference
kernel, model quality, ranking, evaluation scores or activation policy changes.
If a future daily selection is LSTM, retain that selection, set
`ML_INSTALL_TORCH=true` before building and review its higher RAM/disk use. Startup
fails explicitly if a selected daily LSTM needs Torch but the image lacks it.
All Python numerical/scoring versions match the local requirements.

Selection remains development log loss for direction, **MAE then QLIKE** for
volatility, and the existing RMSE ranking for price/daily models. Holdout data
never selects a model. The helper requires the current MAE-first policy rather
than accepting the older QLIKE-first research registry. Monthly forecasts remain
unavailable as before; experimental models are not promoted to validated.

## 3. Get the source and unpack private data

On Ubuntu, use the PR branch for review; after merging manually, use `main` or
an explicitly reviewed commit instead. This guide never performs a merge.

```bash
set -euo pipefail
sudo install -d -m 755 -o ubuntu -g ubuntu /opt/investing-hub
git clone https://github.com/GorkemErtas/Investing-Hub.git /opt/investing-hub/app
cd /opt/investing-hub/app
DEPLOY_REF=origin/feat/aws-ec2-demo
git fetch origin
git checkout --detach "$DEPLOY_REF"
git rev-parse HEAD               # retain this revision for later rollback

cd /home/ubuntu
sha256sum --check investing-hub-artifacts.tar.gz.sha256
# First installation only: refuse to overwrite existing server state.
test ! -e /opt/investing-hub/data
sudo tar -xzf investing-hub-artifacts.tar.gz -C /opt/investing-hub
sudo chown -R 10001:10001 /opt/investing-hub/data
sudo find /opt/investing-hub/data -type d -exec chmod 750 {} +
sudo find /opt/investing-hub/data -type f -exec chmod 640 {} +
cd /opt/investing-hub/app
umask 077
cp deploy/ec2/.env.example deploy/ec2/.env
nano deploy/ec2/.env
chmod 600 deploy/ec2/.env
```

For first public-IP testing, replace `203.0.113.10` in **both** `SITE_ADDRESS` and
`CORS_ORIGINS` with your public IPv4. Keep `SITE_ADDRESS=http://<IP>` and
`ALLOW_HTTP_IP_DEMO=true`. This explicit exception permits only IPv4 HTTP origins
and refuses MongoDB accounts. Do not enter real account credentials over HTTP.
Do not set `NODE_ENV=development` to bypass production checks.

Guest transaction IDs use the browser UUID API on HTTPS and a secure
`getRandomValues` UUID fallback on HTTP, where `randomUUID` is unavailable. See
[browser crypto context support](https://developer.mozilla.org/en-US/docs/Web/API/Crypto/getRandomValues).

## 4. Build, verify and start

Run on Ubuntu from `/opt/investing-hub/app`. Builds are sequential to reduce peak
memory; swap is a fallback, not a substitute for inference RAM. `docker compose
config --quiet` validates without printing secrets. Never paste full resolved
Compose configuration or `docker inspect` environment output into public logs.

```bash
cd /opt/investing-hub/app
dc() { sudo docker compose --env-file deploy/ec2/.env -f docker-compose.ec2.yml "$@"; }
dc config --quiet
dc build backend
dc build web
dc build ml
# Validate the transferred database checksum before its first server mutation.
dc run --rm --no-deps ml python deploy/ec2/artifacts.py verify --transferred
dc up -d --no-build
dc ps
dc logs --tail=80 ml
```

The ML scheduler catches up one daily `sync → validate → reconcile → predict →
verify` job on first start and then at 00:15 UTC (03:15 Istanbul). It publishes
daily predictions against the **server copy** of SQLite. It then launches one
finite price/direction/volatility cycle per completed UTC minute. Daily and minute
jobs never run together. The scheduler and existing output/database locks reject
duplicates; do not scale the ML service or run separate workers/cron tasks on
this data. Daily failure retries after one hour, minute failure after one minute,
and subprocesses have 25-minute/90-second deadlines and bounded termination.

Daily updates temporarily pause minute publication. A slow catch-up, timeout or
provider failure can therefore make minute outputs unavailable until the next
successful cycle. This is explicit expiry behavior, with no fallback model or
invented result. Startup does not retrain or rerank, and no HTTP route launches
ML. Daily logs retain at most 60 files/30 days through the existing implementation.

From Ubuntu (replace the address), or a separate terminal on your laptop:

```bash
ORIGIN=http://YOUR_EC2_PUBLIC_IPV4
curl --fail --silent --show-error "$ORIGIN/api/health"
curl --fail --silent --show-error "$ORIGIN/api/capabilities"
curl --fail --silent --show-error "$ORIGIN/api/markets"
curl --fail --silent --show-error "$ORIGIN/api/predictions/BTCUSDT"
curl --fail --silent --show-error "$ORIGIN/api/v2/forecasts/BTCUSDT?horizon=15m"
curl --fail --silent --show-error "$ORIGIN/api/v3/forecasts/BTCUSDT?horizon=15m"
curl --fail --silent --show-error "$ORIGIN/portfolio" -o /dev/null
```

Open the same origin in a browser. Verify charts, direction/volatility, optional
price projections, guest buy/sell/history, Learning Hub, language and theme
switching. `/api/capabilities` should report accounts/registration/notifications
false by default. `/api/health` checks HTTP availability, not prediction freshness;
the ML health check checks scheduler heartbeat, and forecast responses expose
their own status, timestamps and expiry. Docker restarts crashed containers;
an `unhealthy` status alone does not cause an automatic restart.

## 5. Configure a domain and HTTPS

Point a DNS A record such as `demo.example.com` to the EC2 public IPv4. Remove
stale AAAA records if IPv6 is not configured. Keep ports 80 and 443 reachable for
certificate issuance/renewal. The initial EC2 public IP can change after a stop/start;
update DNS/config accordingly. No load balancer, Route 53, ECR or other AWS service
is required.

Edit `deploy/ec2/.env` to contain:

```dotenv
SITE_ADDRESS=demo.example.com
CORS_ORIGINS=https://demo.example.com
ALLOW_HTTP_IP_DEMO=false
```

Apply without rebuilding images:

```bash
dc config --quiet
dc up -d --no-build --force-recreate backend web
dc logs --tail=80 web
curl --fail --silent --show-error https://demo.example.com/api/health
curl --head http://demo.example.com       # redirect to HTTPS
```

Caddy automatically obtains and renews the domain certificate and redirects HTTP
to HTTPS; its `/data` volume must survive recreation. See [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https).
The health check uses a private loopback listener so DNS or redirects cannot
invalidate it. Rate-limit identities use Caddy's **overwritten** `X-Real-IP`;
client forwarding headers cannot choose a new identity. Keep Express private
and do not place another proxy/CDN in front without reviewing this assumption.
See [Caddy proxy headers](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy).

Browser guest portfolios are stored per origin. HTTP-IP guest data does not
automatically migrate to the new HTTPS-domain origin; preserve the original
browser data if it matters for a presentation.

## Optional accounts, secrets and cost control

MongoDB is optional. Guest portfolios stay in browser storage, with no server
database dependency. For account features, first complete HTTPS, leave
`ALLOW_HTTP_IP_DEMO=false`, and set the existing `MONGO_URI` plus a random
`JWT_SECRET` of at least 32 bytes in the private `deploy/ec2/.env`. Reuse an
existing secured Mongo database; do not add a memory-heavy Mongo service to
this 2 GiB host by default. Existing collections are preserved, with no automatic
migration. Existing logins work without email; registration needs the existing
Brevo or SMTP configuration and verified sender. Refer to [backend configuration](../backend/.env.example).
Keep Firebase and price alerts disabled unless deliberately configured.

Generate a signing secret locally and paste it into the private env file:

```bash
openssl rand -hex 32
```

No private key belongs in `VITE_*`, React assets, Docker build args, Git, the
model archive, or terminal history. The frontend uses same-origin `/api` and
receives no backend secrets. Compose passes the env file only to Express, not
ML or Caddy. IAM users, Binance trading keys and generative AI API keys are
unnecessary. Current inference is local numerical computation: **no OpenAI,
Gemini or other paid AI requests exist**, so visitor requests cannot create AI
API charges. Do not add a paid provider merely to enable existing forecasts.

The existing general API limiter allows 120 requests/IP/minute; account endpoints
also allow 15 requests/IP/15 minutes. Market caching and request coalescing bound
provider traffic, request bodies are limited to 32 KiB, and inference runs on a
schedule independent of traffic. Limiters are process-local and reset on restart;
this demo is one API instance, not a distributed/DDoS protection system. A shared
visitor NAT shares one allowance. If enabling transactional email, set provider
quotas as those messages can incur cost even though AI inference does not.

EC2, EBS and public IPv4 remain billable; stopping EC2 does not delete storage.
Avoid exact price assumptions: consult your account's region and billing plan.
T3 instances can incur surplus CPU-credit charges in Unlimited mode. For a fixed
demo budget, choose **Standard** CPU credit mode in EC2 instance settings and
accept throttling after credits run out. No additional monitoring/CI/cloud
services are needed for this demo.

## Operations, updates and rollback

Recreate the `dc` shell function from step 4 after reconnecting. Routine checks:

```bash
dc ps
sudo docker stats --no-stream
free -h
df -h /
sudo docker system df
dc logs --tail=100 ml
dc logs --tail=100 backend
dc exec ml python deploy/ec2/artifacts.py verify
```

If ML is unhealthy, inspect logs, disk space and provider access before running
`dc restart ml`. Do not delete lock files to bypass an active job. A stale
heartbeat never makes stale predictions appear valid. There is no unbounded
automatic database backup loop; make one consistent backup before updates and
copy valuable backups off the instance yourself:

```bash
dc stop ml
dc run --rm --no-deps ml python ml/pipeline.py backup \
  --db /data/ml/lifecycle.sqlite3 --output /data/ml/before-update-001.sqlite3
# The named destination must not exist. Stop all potential writers first.
git rev-parse HEAD > /opt/investing-hub/previous-source-ref
git fetch origin
git checkout --detach origin/feat/aws-ec2-demo   # or a reviewed merged commit
# On this small host stop HTTP services during a rebuild to free RAM.
dc stop backend web
dc build backend
dc build web
dc build ml
dc run --rm --no-deps ml python deploy/ec2/artifacts.py verify
dc up -d --no-build
```

This causes brief demo downtime. A code-only update leaves the model directory
untouched. To roll back code, stop the stack, check out the recorded revision,
repeat the three sequential builds, verify and start. Restore the reviewed env
configuration too if it changed. Do not run `--transferred` on a database already
mutated by daily sync; normal verification still checks frozen file hashes and
the exact selected daily model IDs/checksums.

For replacing model artifacts, stop the stack, rename the **entire** existing
`/opt/investing-hub/data` to a uniquely named backup, unpack a fresh checked bundle
as in step 3, apply ownership, verify with `--transferred`, then start. Keep the old
source revision/data/env combination for rollback; restore the whole directory
while stopped and republish daily predictions. Never overwrite an active SQLite
file, mix registries with other weights, or mount individual JSON files (atomic
publication replaces their inode). No training is required on EC2.

On the 20 GiB disk, inspect usage after builds. `sudo docker builder prune`
removes rebuild caches after confirmation. `sudo docker image prune` removes
dangling images after confirmation. Remove obsolete transfer archives and manual
backups by their explicit filenames after checking that a verified replacement
exists. Do not use `docker system prune --volumes` or `dc down -v`: those can
destroy certificate state. EBS is a single failure domain, not a backup.

## Verification and limitations

Local verification for this change is recorded below. No EC2 deployment, AWS
mutation, automatic merge or mobile deployment was performed.

- Unit suites: shared 52, backend 117, web 14 passed; 2 optional Mongo
  integration tests skipped.
  `npm run typecheck` and `npm run build` passed. Vite retains its existing
  advisory about a JavaScript chunk exceeding 500 KiB.
- Python unittest discovery: 109 passed; Playwright: 29 passed. Windows sandbox
  process/temporary-directory restrictions required retries outside the sandbox.
- New offline tests cover serial scheduling, duplicate rejection, timeouts,
  shutdown/reaping, heartbeat expiry, checksums and preservation of selected models.
- Backend regression tests cover the opt-in HTTP IPv4 guest exception and both
  edge configurations' limiter identities, with production HTTPS still required.
- Both Compose configurations validate. Artifact packaging from the original
  ignored local files succeeded: 76 files, approximately 6 MiB compressed, current
  MAE-first policy, `requiresTorch=false`; no source database mutation.
- A copied layout matching the ML image's source whitelist imported successfully;
  all 8 daily, 24 price and 48 direction/volatility selected artifacts produced
  finite numeric outputs on synthetic inputs with Torch/LightGBM/XGBoost imports
  blocked. This verifies runtime dependencies, not predictive accuracy.
- Native Caddy 2.11.9 configuration validation and loopback HTTP smoke checks
  passed for IP/domain modes, SPA routing, favicon/assets, API proxying, spoofed
  header overwrite, CSP/cache headers, body limits and private health.
- Docker Desktop's Linux daemon was unavailable here. Actual image builds,
  container startup, Linux permissions/resource use, public-IP networking and
  automatic certificate issuance therefore still need the operator checks above.
- EC2 memory use, disk/image sizes, cold-start time and forecast-cycle latency are
  not measured here. Daily work pauses minute publication; low CPU credits or
  memory pressure may extend this pause. Check freshness before a presentation.
- Original trained artifacts are required from the owner; a fresh Git clone alone
  cannot reproduce the demo's predictions. Experimental quality limitations and
  existing unavailable states remain visible; see [selection evidence](SELECTION_QUALITY.md).

Container limits follow the [Compose container specification](https://docs.docker.com/reference/compose-file/container-spec/).
