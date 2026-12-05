"""Offline probe executed by Python INSIDE the actual inference image.

Mount this harness, the exact selected bundle and frozen input read-only. Never
mount the host source tree on sys.path. No network, training or AWS credentials.
"""
import time
PROCESS_START = time.perf_counter()
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def compare(actual, expected, path='$'):
    """Visit every field. Discrete identities are exact; report all float drift."""
    result = {'fields': 0, 'exactDifferences': 0, 'maxAbsoluteFloatDifference': 0.,
              'maxRelativeFloatDifference': 0., 'floatExamples': []}

    def visit(a, b, location):
        if isinstance(a, dict) and isinstance(b, dict):
            if set(a) != set(b):
                raise ValueError('field_set_mismatch: '+location)
            for key in sorted(a):
                visit(a[key], b[key], location+'.'+key)
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                raise ValueError('array_length_mismatch: '+location)
            for index, (left, right) in enumerate(zip(a, b)):
                visit(left, right, f'{location}[{index}]')
        else:
            result['fields'] += 1
            if type(a) is not type(b):
                raise ValueError('field_type_mismatch: '+location)
            if a == b:
                return
            if not isinstance(a, float) or not math.isfinite(a) or not math.isfinite(b):
                raise ValueError('discrete_field_mismatch: '+location)
            absolute = abs(a-b)
            relative = absolute/max(abs(a), abs(b), sys.float_info.min)
            if not math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12):
                raise ValueError('numeric_tolerance_exceeded: '+location)
            result['exactDifferences'] += 1
            result['maxAbsoluteFloatDifference'] = max(result['maxAbsoluteFloatDifference'], absolute)
            result['maxRelativeFloatDifference'] = max(result['maxRelativeFloatDifference'], relative)
            result['floatExamples'].append({'path': location, 'actual': a, 'reference': b})
    visit(actual, expected, path)
    return result


def cgroup(name):
    path = Path('/sys/fs/cgroup')/name
    if '/' in name:
        controller, filename = name.split('/', 1)
        for row in Path('/proc/self/cgroup').read_text().splitlines():
            _, controllers, current = row.split(':', 2)
            if controller in controllers.split(','):
                candidate = Path('/sys/fs/cgroup')/controller/current.lstrip('/')/filename
                if candidate.is_file():
                    path = candidate
    return path.read_text().strip() if path.is_file() else None


def main():
    import resource
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--warm-runs', type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.warm_runs <= 30:
        raise ValueError('invalid_warm_run_count')
    sys.path[:0] = ['/var/task', '/var/task/ml']
    import pandas as pd
    import boto3
    from botocore.config import Config
    from common import canonical
    from deploy.ec2.artifacts import selected_files, daily_models, POLICY
    from deploy.serverless import runtime
    from deploy.serverless.storage import Job
    from multihorizon import live, objective_live
    runtime_import_ms = (time.perf_counter()-PROCESS_START)*1000

    for module in (runtime, live, objective_live):
        if not Path(module.__file__).resolve().is_relative_to(Path('/var/task')):
            raise ValueError('host_code_fallback_detected')
    raw_manifest = (args.models/'manifest.json').read_bytes()
    pin = sha(raw_manifest)
    manifest = json.loads(raw_manifest)
    if manifest['policy'] != POLICY:
        raise ValueError('selection_policy_changed')
    for name, expected in manifest['files'].items():
        path = (args.models/name).resolve()
        if not path.is_relative_to(args.models.resolve()) or sha(path.read_bytes()) != expected:
            raise ValueError('bundle_checksum_or_path: '+name)
    names = selected_files(args.models/'local')
    if set(manifest['files']) != {'daily-state.sqlite3'} | {'local/'+n for n in names}:
        raise ValueError('unselected_artifact_in_bundle')
    if daily_models(args.models/'daily-state.sqlite3') != manifest['dailyModels']:
        raise ValueError('daily_model_identity_changed')
    database = sqlite3.connect((args.models/'daily-state.sqlite3').as_uri()+'?mode=ro', uri=True)
    try:
        sqlite_check = database.execute('PRAGMA integrity_check').fetchall()
        foreign_keys = database.execute('PRAGMA foreign_key_check').fetchall()
        model_count = database.execute('SELECT COUNT(*) FROM models').fetchone()[0]
        if sqlite_check != [('ok',)] or foreign_keys or model_count != 8:
            raise ValueError('daily_sqlite_integrity_or_unselected_models')
    finally:
        database.close()
    fixture = json.loads(args.fixture.read_bytes())
    reference = json.loads(args.reference.read_bytes())
    catalog = {}
    for registry_name in ('prices.json', 'objectives.json'):
        rows = json.loads((args.models/'local'/registry_name).read_bytes())['payload']['entries']
        for row in rows:
            items = row['objectives'].items() if registry_name == 'objectives.json' else [('price', row)]
            for objective, item in items:
                if item['status'] != 'unavailable':
                    catalog[f"{row['symbol']}/{row['horizon']}/{objective}"] = {
                        'modelVersion': item['modelVersion'], 'sha256': item['artifactSha256'],
                        'status': item['status'], 'algorithm': item['algorithm']}

    class FrozenProvider:
        def __init__(self, **_kwargs):
            self.frames = {symbol: pd.DataFrame(rows) for symbol, rows in fixture['candles'].items()}
        def candles(self, symbol):
            return self.frames[symbol].copy(deep=True), fixture['nowMs']

    class LocalObjects:
        def __init__(self):
            self.state, self.serial, self.gets, self.puts = {}, 0, 0, 0
        def get(self, key, limit=2*1024*1024+1024):
            self.gets += 1
            if key.startswith(f'models/{pin}/'):
                path = (args.models/key.removeprefix(f'models/{pin}/')).resolve()
                if not path.is_relative_to(args.models.resolve()):
                    raise ValueError('model_path')
                value = (path.read_bytes(), 'immutable') if path.is_file() else None
            else:
                value = self.state.get(key)
            if value and len(value[0]) > limit:
                raise ValueError('oversized_object')
            return value
        def put(self, key, raw, etag=None):
            self.puts += 1
            previous = self.state.get(key)
            if (previous[1] if previous else None) != etag:
                return None
            self.serial += 1
            self.state[key] = raw, str(self.serial)
            return str(self.serial)

    # Construct the SDK client as the real handler does, but never issue requests.
    # Filesystem-backed S3 and a frozen provider replace all network operations.
    def client_store():
        boto3.client('s3', region_name='eu-north-1', aws_access_key_id='offline',
                     aws_secret_access_key='offline', config=Config(max_pool_connections=10))
        return objects

    from datetime import datetime, timezone
    scheduled_at = datetime.fromtimestamp(fixture['nowMs']/1000, timezone.utc).isoformat()
    runs, comparisons = [], []
    preflight_ms = (time.perf_counter()-PROCESS_START)*1000-runtime_import_ms
    for index in range(args.warm_runs+1):
        objects = LocalObjects()  # A fresh logical job at the SAME frozen input/clock.
        started = time.perf_counter()
        with patch.dict('os.environ', {'MODEL_MANIFEST_SHA256': pin}), \
             patch.object(runtime, 'objects', client_store), patch.object(runtime, 'create_provider', FrozenProvider), \
             patch.object(runtime.time, 'time', return_value=fixture['nowMs']/1000):
            result = runtime.lambda_handler({'scheduledAt': scheduled_at}, SimpleNamespace(aws_request_id=f'offline-{index}'))
        elapsed = (time.perf_counter()-started)*1000
        if result['status'] != 'published':
            raise ValueError('probe_did_not_publish')
        generation = json.loads(objects.state['publications/minute/current.json'][0])['generation']
        output = []
        for name in ('forecasts-v2', 'objective-forecasts'):
            raw = objects.state[generation['publications'][name]['key']][0]
            value = json.loads(raw)
            if sha(value['payload'].encode()) != value['sha256'] or sha(raw) != generation['publications'][name]['sha256']:
                raise ValueError('publication_checksum')
            output.append(json.loads(value['payload']))
        comparisons.append(compare(output, reference))
        runs.append({'kind': 'cold' if index == 0 else 'warm', 'handlerMs': elapsed,
            'processInitializationAndHandlerMs': runtime_import_ms+elapsed if index == 0 else None,
            'processPeakRssMiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
            's3Gets': objects.gets, 's3Puts': objects.puts})
    report = {'scope': 'actual Linux image; offline handler; Docker CPU/memory limits are Lambda proxies, not AWS measurements',
        'python': sys.version.split()[0], 'machine': __import__('platform').machine(),
        'cpuMax': cgroup('cpu.max'), 'memoryMax': cgroup('memory.max'), 'memoryPeak': cgroup('memory.peak'),
        'cgroupV1': {name: cgroup(name) for name in ('cpu/cpu.cfs_quota_us', 'cpu/cpu.cfs_period_us',
                    'memory/memory.limit_in_bytes', 'memory/memory.max_usage_in_bytes')},
        'runtimeSha256': {name: sha(Path('/var/task/deploy/serverless', name).read_bytes())
                          for name in ('runtime.py', 'storage.py', 'inference.py', 'prefetch.py')},
        'modelManifestSha256': pin, 'inputSha256': sha(args.fixture.read_bytes()),
        'referenceSha256': sha(args.reference.read_bytes()), 'selectedModels': catalog,
        'runtimeImportMs': runtime_import_ms, 'verificationPreflightMsExcludedFromTiming': preflight_ms,
        'dailyModels': manifest['dailyModels'], 'dailySqlite': {'integrity': 'ok', 'foreignKeyViolations': 0, 'modelCount': model_count},
        'kernelSha256': {name: sha(Path('/var/task/ml', name).read_bytes()) for name in (
            'multihorizon/live.py', 'multihorizon/objective_live.py', 'multihorizon/models.py',
            'multihorizon/objective_models.py', 'multihorizon/features.py', 'multihorizon/objective_features.py')},
        'comparisons': comparisons, 'runs': runs}
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
