# One-minute market charts

`GET /api/candles/BTCUSDT?interval=1m` returns the existing candles response:
`symbol`, `interval`, `data` and `meta`. Each candle keeps its existing UTC
millisecond timestamps, OHLCV values and `completed` flag. The allowed market
intervals are `1m | 15m | 1h | 4h | 1d | 1w | 1M`; `1M` still means a calendar month.
The web chart defaults to `1d` and retains the selected interval when changing assets.

## Data and refresh policy

- The existing Binance provider requests `/api/v3/klines` with `interval=1m`,
  `timeZone=0` and `limit=180` (about three hours, including the active candle).
  It validates UTC minute boundaries, `closeTime = openTime + 59,999`, finite
  OHLCV bounds, ordering, uniqueness and the existing response size limits.
  The active candle is incomplete until its close timestamp has passed.
- Backend cache entries are shared by all callers of a symbol/interval within
  each API process. 1m entries expire after 10 seconds; other intervals and
  markets retain `MARKET_CACHE_SECONDS` (30 seconds by default). Concurrent
  refreshes share one promise. Existing request timeouts, concurrency limits,
  single transient retry, rate-limit cooldown and 30-second failure backoff remain.
- The browser uses distinct symbol/interval query keys. For 1m, query freshness
  is 10 seconds and polling is 15 seconds while the tab is visible. Other
  intervals retain 30-second freshness and 60-second polling. Hidden tabs do not
  poll. The existing window-focus policy remains unchanged.
- Series update on the existing chart instance. Refreshes preserve zoom and
  scroll; panned views remain anchored to surviving UTC candles when the oldest
  bar leaves the window. Views at the latest bar follow new bars. If the entire
  viewed history leaves the window, the view returns to the oldest available
  data at the same zoom. Area/candlestick modes, volume, OHLC and closed-candle
  SMA/Fibonacci calculations remain available in Turkish and English.
- Provider failures use the existing bounded stale backend cache, followed by
  `503 MARKET_UNAVAILABLE` when there is no usable cache. The browser retains
  already received candles with its existing stale/error notice on refresh
  failure. No provider error generates replacement candles.

This is REST polling with network latency, not a trade stream or a guaranteed
15-second data latency. With sustained demand, a single symbol/interval can cause
approximately six successful upstream refreshes per minute per API process;
retries can add requests, and provider cooldown can reduce them. Additional users
share this cache; replicas have independent caches. Payloads remain bounded at
180 candles. No WebSocket service, database, queue, new package or worker is added.

ML forecast horizons, endpoints, artifacts, selection and evaluation are unchanged.
The market chart's `1m` selects observed candle duration, independently of any
one-minute forecast horizon. Local Windows and EC2 startup/configuration remain
unchanged; Railway needs no new variables or volume changes for this feature.

## Verification and release

Run `npm test`, `npm run typecheck`, `npm run lint`, `npm run build` and
`npm run test:browser`. Targeted browser coverage is in
`webapp/tests/minute-chart.spec.ts`: exact API requests, query reuse, symbol
switching, foreground/background cadence, in-place open-candle updates, rolling
window zoom/pan preservation, unavailable-provider behavior and narrow Turkish
layout. Provider/cache/HTTP and shared-schema tests use isolated fixtures; they
do not contact Binance or production services.

After review, release the backend and frontend together using the existing
deployment workflow (backend first if separate). Rebuild shared contracts as part
of the normal build. Verify the real `interval=1m` response, UTC bounds, chart
refreshes and existing intervals in the target environment. No ML deployment,
model training, data migration, DNS or environment change is needed. Live Binance
availability, production latency and rate limits still require that release check.
