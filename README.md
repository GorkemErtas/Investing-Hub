# Investing Hub

**[Live web demo](https://investinghub.gorkemertas.com)** · AWS EC2 · HTTPS · Guest mode

Local-first cryptocurrency research, market charts and simulated portfolios, with
React web, Expo mobile and one TypeScript API. Prices are in **USDT**.

The coin chart prioritizes **direction probabilities** and **future realized
volatility** for 1m, 15m and 1h. Price projection is optional and experimental;
1M remains disabled. Existing daily predictions and historical evidence are retained.
All model outputs are experimental and may perform worse than a simple baseline.

The market chart also supports [near-real-time 1m Binance candles](docs/MARKET_CHARTS.md),
with a rolling 180-candle history and 15-second foreground refreshes. Candle intervals
and ML forecast horizons are separate settings.

## Portfolio presentation

**Investing Hub** is a local-first, full-stack cryptocurrency research and simulated-portfolio application with React web, React Native/Expo mobile, a Node.js/Express API, and optional MongoDB accounts. Its experimental Python ML pipeline uses historical minute-level market data to forecast **direction probabilities**, **future realized volatility**, and optional **price projections** for eight assets across 1m, 15m and 1h horizons.

**What to demonstrate:** market charts and guest portfolios; a coin's direction/volatility ForecastPanel; the selected algorithm, development loss and baseline comparison; and how offline or expired predictions become unavailable instead of showing invented values. The model-selection and evaluation reports are reproducible and distinguish development performance from future validation.

**Measured research scope:** 4,204,800 historical one-minute candles, 768 registered direction/volatility experiments, and 24 coin/horizon combinations. MAE-first volatility selection changed 18 of 24 selected models and reduced recorded pairwise development MAE by 3.88% on average versus the previous QLIKE-first policy. This is a **development-data comparison**, not independent evidence of future accuracy or a trading advantage. Seven of eight selected 1m volatility models still trail the original baseline on MAE. See [before/after evidence](ml/reports/selection-quality/COMPARISON.md) and [limitations](docs/SELECTION_QUALITY.md).

**Availability:** the [public web demo](https://investinghub.gorkemertas.com) runs on AWS EC2 in Stockholm (eu-north-1). It supports guest portfolios and experimental forecasts; mobile and authenticated accounts are not deployed as part of this demo. The former Railway deployment has been removed. For local development, use the Windows startup below. No trained weights or historical raw datasets are committed to Git, so a fresh clone may show unavailable ML forecasts until the original ignored artifacts are restored. Guest market/portfolio features can be demonstrated with `.\dev.ps1 -NoML`.

## Windows quick start

Install Node **24 or 26**, npm and Python **3.13**, then run in PowerShell:

```powershell
.\dev.ps1 -Install   # first use: dependencies, existing model selection, API/web/worker
.\dev.ps1            # subsequent starts
.\dev.ps1 -Check     # environment validation only
```

Open **http://localhost:3000**. Ctrl+C stops the entire local stack. No Railway,
Docker, account, paid API or scheduled service is required. Startup selects existing
artifacts without retraining. Missing models or internet show unavailable states.
Use `.\dev.ps1 -NoML` for web/API guest mode without Python.

Optional configuration belongs in ignored root `.env.local`; copy `.env.example`
only if needed. Keep existing private files, database URIs and signing secrets.
MongoDB Community on Windows or Atlas is optional for accounts/private portfolios;
guest portfolios stay in browser storage. Email verification and notifications
retain their existing separate configuration.

[Windows setup and troubleshooting](docs/LOCAL_WINDOWS.md) ·
[Türkçe ML özeti ve gerçek model sonuçları](docs/ML_YEREL.md) ·
[Local verification](docs/LOCAL_VERIFICATION.md)

## Live deployment

The public web demo runs on an Ubuntu EC2 t3.small instance using Docker Compose:

- Caddy serves the React frontend, terminates HTTPS and proxies API requests.
- The Express API serves market data and completed forecast snapshots.
- A Python ML worker runs scheduled daily and minute-level inference using the selected model artifacts and Binance market data, without training on EC2.
- Guest portfolios remain in browser storage; no MongoDB service is required for the demo.

Initial deployment checks confirmed healthy containers, HTTPS API access and a successful minute forecast cycle. These checks establish operational availability, not future predictive accuracy or long-term reliability.

See the [AWS EC2 deployment guide](docs/AWS_DEPLOYMENT.md) for setup and artifact transfer.

The optional [Railway architecture](docs/RAILWAY.md) prepares an Nginx/Vite
frontend, private Express backend and private Python ML service with an ML-only
volume. It reuses the EC2 inference tooling and preserves local workflows.
See [scope review and verification](docs/RAILWAY_SERVICES_VERIFICATION.md).
Preparing this configuration does not deploy or replace the existing EC2 demo.

## Models and preserved features

Local experimental selection minimizes development log loss for direction,
MAE (then QLIKE) for volatility and return RMSE for price, with deterministic tie-breaking.
Final holdout results never select a model. Statistical diagnostics remain visible;
local availability does not imply baseline superiority or confirmed predictability.
[The 24-pair MAE-first comparison](ml/reports/selection-quality/COMPARISON.md) records
18 changed volatility models, lower recorded development MAE and worse QLIKE in
those pairs. [Stability and leakage diagnostics](ml/reports/selection-quality/STABILITY.md)
show regime/event sensitivity and uncertainty limitations; no candidate models were retrained.
[All local selections](ml/reports/local-selection.json) and the preserved
[Phase 2 research](docs/OBJECTIVE_FINDINGS.md) document the measured limitations.

Market/OHLCV charts, simulated portfolio accounting and history, Learning Hub,
Turkish/English, dark/light themes, responsive layouts and optional authenticated
mobile services remain supported. Source CSV/Parquet, trained weights, the daily
SQLite database and archived models remain local and outside Git.
Daily operations stay explicit: `powershell.exe -NoProfile -File ml/run.ps1 -Task Daily`.

## Development and checks

`npm run dev` starts the full local stack; `npm run dev:web-stack` starts web/API
only. HTTP reads completed snapshots and never trains. Run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s ml -p 'test_*.py'
npm test
npm run typecheck
npm run lint
npm run build
npm run test:browser
```

See [architecture](docs/ARCHITECTURE.md), [API compatibility](docs/API_COMPATIBILITY.md),
[security](docs/SECURITY.md) and [mobile setup](mobileapp/README.md). The Railway
service has been removed; retained [hosting files](docs/RAILWAY.md) are legacy
reference and isolated test infrastructure. The public web demo uses the separate AWS EC2 deployment configuration.
