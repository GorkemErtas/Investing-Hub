"""Actual public Binance I/O in the image; filesystem S3 surrogate, no AWS calls.

Outputs are diagnostics in a disposable mounted directory. Source bundle is RO.
Use an external container deadline. This is not Lambda/Fargate billing evidence.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import resource
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse
import urllib.request


def main():
    started = time.perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--kind', choices=['minute', 'daily'], required=True)
    parser.add_argument('--warm-runs', type=int, default=0)
    args = parser.parse_args()
    sys.path[:0] = ['/var/task', '/var/task/ml']
    from deploy.serverless import runtime
    from deploy.serverless.storage import sha, envelope
    from multihorizon import live
    import pipeline
    import provider
    from datetime import datetime, timezone
    import boto3
    if not 0 <= args.warm_runs <= 3:
        raise ValueError('bounded_live_probe_requires_0_to_3_warm_runs')
    import_ms = (time.perf_counter()-started)*1000
    raw = (args.models/'manifest.json').read_bytes()
    pin = sha(raw)
    manifest = json.loads(raw)
    source_hashes = {name: sha((args.models/name).read_bytes()) for name in manifest['files']}
    if source_hashes != manifest['files']:
        raise ValueError('source_model_integrity')
    requests = []
    real_open = urllib.request.urlopen
    def request(url, **kwargs):
        parsed = urlparse(url.full_url if hasattr(url, 'full_url') else url)
        if parsed.scheme != 'https' or parsed.hostname not in ('data-api.binance.vision', 'data.binance.vision'):
            raise ValueError('only_public_binance_requests_allowed')
        calls_started = time.perf_counter()
        try:
            return real_open(url, **kwargs)
        finally:
            requests.append({'host': parsed.hostname, 'elapsedMsToHeaders': (time.perf_counter()-calls_started)*1000})
    class LocalObjects:
        def __init__(self): self.state, self.serial, self.gets, self.puts = {}, 0, 0, 0
        def get(self, key, limit=2*1024*1024+1024):
            self.gets += 1
            if key.startswith(f'models/{pin}/'):
                path = (args.models/key.removeprefix(f'models/{pin}/')).resolve()
                if not path.is_relative_to(args.models.resolve()): raise ValueError('path_escape')
                value = (path.read_bytes(), 'immutable') if path.is_file() else None
            else: value = self.state.get(key)
            if value and len(value[0]) > limit: raise ValueError('object_too_large')
            return value
        def put(self, key, raw, etag=None):
            self.puts += 1
            previous = self.state.get(key)
            if (previous[1] if previous else None) != etag: return None
            self.serial += 1
            self.state[key] = raw, str(self.serial)
            return str(self.serial)
    actual_minutes, actual_daily = live.BinanceMinutes, provider.Binance
    if hasattr(runtime, 'create_provider'):
        from deploy.serverless.prefetch import ConcurrentBinanceMinutes
        minute_class = ConcurrentBinanceMinutes
    else:
        minute_class = actual_minutes
    # Both providers remain their production implementation with a URL allowlist.
    minute_factory = lambda **kwargs: minute_class(request=request, history_size=1536)
    daily_factory = lambda **kwargs: actual_daily(opener=request, **kwargs)
    failure, result, publications, runs = None, None, {}, []
    def make_store():
        boto3.client('s3', region_name='eu-north-1', aws_access_key_id='offline', aws_secret_access_key='offline')
        return objects
    for index in range(args.warm_runs+1 if args.kind == 'minute' else 1):
        objects = LocalObjects()
        before_request = len(requests)
        invocation_started = time.perf_counter()
        try:
            provider_patch = (patch.object(runtime, 'create_provider', minute_factory) if hasattr(runtime, 'create_provider')
                              else patch.object(live, 'BinanceMinutes', minute_factory))
            with patch.dict('os.environ', {'MODEL_MANIFEST_SHA256': pin}), patch.object(runtime, 'objects', side_effect=make_store), \
                 provider_patch, patch.object(pipeline, 'Binance', daily_factory):
                event_time = datetime.now(timezone.utc).isoformat()
                if args.kind == 'minute':
                    result = runtime.lambda_handler({'scheduledAt': event_time}, SimpleNamespace(aws_request_id=f'local-live-{index}'))
                else:
                    result = runtime.daily(event_time)
            head = json.loads(objects.state[f'publications/{args.kind}/current.json'][0])
            publications = {}
            for name, ref in head['generation']['publications'].items():
                raw = objects.state[ref['key']][0]
                if sha(raw) != ref['sha256']: raise ValueError('publication_integrity')
                publications[name] = envelope(raw)
        except Exception as error:
            failure = {'type': type(error).__name__, 'code': str(error)[:160]}
        elapsed = (time.perf_counter()-invocation_started)*1000
        counts = {name: sum(row.get('status') == 'experimental' for row in pub['forecasts'])
                  for name, pub in publications.items() if name != 'objective-forecasts'}
        if 'objective-forecasts' in publications:
            counts['objective-forecasts'] = sum(row[name]['status'] in ('experimental', 'validated')
                for row in publications['objective-forecasts']['forecasts'] for name in ('direction', 'volatility'))
        runs.append({'kind': 'cold' if index == 0 else 'warm', 'handlerMs': elapsed,
            'initializationAndHandlerMs': import_ms+elapsed if index == 0 else None,
            'peakRssMiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
            'binanceRequests': len(requests)-before_request, 'availableCounts': counts,
            's3Gets': objects.gets, 's3Puts': objects.puts, 'failure': failure})
        # Preserve completed measurements if the external deadline interrupts a
        # later trial. A partial run is explicitly identified and never hidden.
        args.output.write_text(json.dumps({'scope': 'local Linux/public Binance; local S3 surrogate',
            'partial': True, 'kind': args.kind, 'runs': runs, 'failure': failure,
            'modelManifestSha256': pin, 'publications': publications}, indent=2)+'\n')
        if failure: break
    unchanged = all(sha((args.models/name).read_bytes()) == value for name, value in source_hashes.items())
    report = {'scope': 'local Linux image with real public Binance; S3 is a local surrogate; no AWS deployment or billing measurement',
        'kind': args.kind, 'result': result, 'failure': failure, 'partial': False,
        'runs': runs, 'handlerMs': runs[-1]['handlerMs'],
        'processAndHandlerMs': (time.perf_counter()-started)*1000,
        'peakRssMiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
        'networkRequests': requests, 's3Gets': objects.gets, 's3Puts': objects.puts,
        'modelManifestSha256': pin, 'sourceUnchanged': unchanged, 'publications': publications}
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    if not unchanged: raise ValueError('source_bundle_changed')
    print(json.dumps({k: v for k, v in report.items() if k not in ('publications', 'networkRequests')}, indent=2))


if __name__ == '__main__': main()
