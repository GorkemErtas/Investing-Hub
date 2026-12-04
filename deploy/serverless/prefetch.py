"""Bounded I/O concurrency; retain Binance validation and longest global backoff."""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from multihorizon.live import BinanceMinutes
from multihorizon.data import SYMBOLS
from multihorizon.objective_features import OBJECTIVE_HISTORY


class ConcurrentBinanceMinutes(BinanceMinutes):
    def __init__(self, **kwargs):
        self._backoff_lock, self._blocked_until = Lock(), 0
        super().__init__(**kwargs)

    @property
    def blocked_until(self):
        with self._backoff_lock:
            return self._blocked_until

    @blocked_until.setter
    def blocked_until(self, value):
        # Concurrent 418/429 responses must never shorten another response's
        # Retry-After interval. Expiry is checked by the original provider.
        with self._backoff_lock:
            self._blocked_until = max(self._blocked_until, value)


def create_provider():
    return ConcurrentBinanceMinutes(history_size=OBJECTIVE_HISTORY)


def prefetch(provider, symbols=SYMBOLS):
    if len(symbols) > len(SYMBOLS) or len(set(symbols)) != len(symbols) or not set(symbols) <= set(SYMBOLS):
        raise ValueError('invalid_prefetch_symbols')
    def fetch(symbol):
        try:
            provider.candles(symbol)
            return True
        except Exception:
            # Engines retain the normal unavailable states and cooldown checks.
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(fetch, symbols))
