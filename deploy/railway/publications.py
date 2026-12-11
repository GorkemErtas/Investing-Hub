"""Read-only publication boundary; no inference, provider calls or fitting on HTTP reads."""
import hashlib
import json
import math
import threading
from datetime import datetime
from pathlib import Path

from deploy.ec2.artifacts import verify_bundle

LIMIT = 2 * 1024 * 1024
NAMES = {'daily': 'predictions.json', 'prices': 'forecasts-v2.json',
         'objectives': 'objective-forecasts.json'}


def millis(value):
    if not isinstance(value, str) or not value.endswith('Z'):
        raise ValueError('utc_timestamp_required')
    return int(datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()*1000)


def signature(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class Publications:
    def __init__(self, data):
        self.data = Path(data)
        self.lock = threading.Lock()
        self.cache = {}
        self.bundle_key = None
        self.registries = {}

    def state(self, path):
        manifest_path = self.data/'bundle.json'
        if manifest_path.stat().st_size > LIMIT:
            raise ValueError('oversized_manifest')
        manifest = json.loads(manifest_path.read_bytes())
        paths = [manifest_path, path, self.data/'lifecycle.sqlite3']
        for relative in manifest['files']:
            resolved = (self.data/relative).resolve()
            if not resolved.is_relative_to(self.data.resolve()):
                raise ValueError('manifest_path_escape')
            paths.append(resolved)
        return tuple(signature(p) for p in paths)

    def read(self, name):
        path = self.data/NAMES[name]
        with self.lock:
            before = self.state(path)
            if self.cache.get(name, (None,))[0] == before:
                return self.cache[name][1]
            if path.stat().st_size > LIMIT:
                raise ValueError('oversized_publication')
            raw = path.read_bytes()
            if len(raw) > LIMIT:
                raise ValueError('oversized_publication')
            envelope = json.loads(raw)
            if hashlib.sha256(envelope['payload'].encode()).hexdigest() != envelope['sha256']:
                raise ValueError('publication_checksum')
            report = json.loads(envelope['payload'])
            # Full transfer hash is checked by the installer. After daily sync,
            # the mutable DB is bound by model identity plus publication stamping.
            bundle_key = before[:1]+before[2:]
            if self.bundle_key != bundle_key:
                verify_bundle(self.data, check_torch=False)
                self.registries.clear()
                self.bundle_key = bundle_key
            clock = millis(report['generatedAt'])
            if name == 'daily':
                from store import Store
                from publication import verify_predictions
                store = Store.readonly(self.data/'lifecycle.sqlite3')
                try:
                    store.db.execute('PRAGMA busy_timeout=500')
                    store.db.execute('BEGIN')
                    verify_predictions(store, self.data/'lifecycle.sqlite3', path, clock, require_complete=False)
                finally:
                    store.close()
            else:
                self.verify_minute(name, report, clock)
            if before != self.state(path):
                raise ValueError('publication_or_registry_changed')
            self.cache[name] = before, raw
            return raw

    def verify_minute(self, name, report, clock):
        from common import SYMBOLS
        from multihorizon.features import HORIZONS
        from multihorizon.registry import Registry
        from multihorizon.objective_registry import ObjectiveRegistry
        expected = 'forecast-publication-v2' if name == 'prices' else 'objective-publication-v3'
        pairs = {(s, h) for s in SYMBOLS for h in HORIZONS}
        rows = report['forecasts']
        if report['version'] != expected or len(rows) != len(pairs) or {(r['symbol'], r['horizon']) for r in rows} != pairs:
            raise ValueError('publication_coverage_or_version')
        registry = self.registries.get(name)
        if registry is None:
            registry = (Registry(self.data/'local/prices.json') if name == 'prices' else
                        ObjectiveRegistry(self.data/'local/objectives.json', clock=lambda: clock))
            self.registries[name] = registry
        registry.refresh()
        for row in rows:
            pair = row['symbol'], row['horizon']
            generated = millis(row['generatedAt'])
            if generated > clock:
                raise ValueError('future_publication_row')
            values = [('price', row)] if name == 'prices' else [(o, row[o]) for o in ('direction', 'volatility')]
            for objective, value in values:
                if value['status'] == 'unavailable':
                    fields = ('referencePrice', 'predictedPrice', 'predictedLogReturn', 'modelVersion', 'algorithm', 'evaluationMetrics') if objective == 'price' else (
                        ('direction', 'probabilities', 'modelVersion', 'algorithm', 'generatedAt') if objective == 'direction' else
                        ('expectedVolatility', 'riskCategory', 'interval', 'modelVersion', 'algorithm', 'generatedAt'))
                    if any(value.get(field) is not None for field in fields):
                        raise ValueError('unavailable_has_values')
                    continue
                item, model = registry.get(*pair) if name == 'prices' else registry.get(*pair, objective)
                fields = ('modelVersion', 'algorithm', 'featureSchema', 'datasetFingerprint', 'evaluationMetrics') if name == 'prices' else ('modelVersion', 'algorithm', 'evaluation')
                if (model is None or value['status'] != item['status'] or
                    any(value[field] != item[field] for field in fields)):
                    raise ValueError('publication_selected_model_mismatch')
                source, target = millis(row['sourceCandleTime']), millis(row['targetTime'])
                horizon_ms = {'1m': 60000, '15m': 900000, '1h': 3600000}
                if ((source+1) % 60000 or target-source != horizon_ms.get(pair[1]) or
                    not source < millis(row['marketUpdatedAt']) <= generated < target or
                    generated-source > 90000 or row['stale']):
                    raise ValueError('invalid_publication_times')
                if name == 'prices':
                    price, change = row['referencePrice'], row['predictedLogReturn']
                    if not (math.isfinite(price) and price > 0 and math.isfinite(change) and abs(change) <= 2 and
                            math.isclose(row['predictedPrice'], price*math.exp(change), rel_tol=1e-10)):
                        raise ValueError('invalid_price')
                elif objective == 'direction':
                    probabilities = value['probabilities']
                    if (set(probabilities) != {'down', 'neutral', 'up'} or value['calibrated'] is not True or
                        any(not math.isfinite(p) or not 0 <= p <= 1 for p in probabilities.values()) or
                        not math.isclose(sum(probabilities.values()), 1, rel_tol=0, abs_tol=1e-8) or
                        value['direction'] not in probabilities or
                        probabilities.get(value['direction'], 0)+1e-8 < max(probabilities.values())):
                        raise ValueError('invalid_direction')
                elif not math.isfinite(value['expectedVolatility']) or value['expectedVolatility'] <= 0:
                    raise ValueError('invalid_volatility')
                if name == 'objectives' and (millis(row['expiresAt']) != min(target, source+90000) or
                        not source < millis(value['generatedAt']) <= generated):
                    raise ValueError('invalid_objective_expiry')
