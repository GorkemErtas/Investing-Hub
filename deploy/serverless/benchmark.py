"""Local cold-process/RSS benchmark and EC2-code replay on identical frozen data.

No network calls, fitting, source writes or cloud operations. This does NOT
measure AWS Lambda cold starts or execution on the production EC2 machine.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'ml'))


def cycle(local, fixture, *, adapter):
    import pandas as pd
    from multihorizon.live import Engine
    from multihorizon.objective_live import ObjectiveEngine
    from multihorizon.registry import Registry
    from multihorizon.objective_registry import ObjectiveRegistry
    from deploy.serverless.inference import minute_cycle
    frames = {symbol: pd.DataFrame(rows) for symbol, rows in fixture['candles'].items()}
    now = fixture['nowMs']

    class FrozenProvider:
        def candles(self, symbol):
            return frames[symbol].copy(deep=True), now

    if adapter:
        return minute_cycle(local, FrozenProvider(), lambda: now)
    return (Engine(Registry(local/'prices.json'), FrozenProvider(), lambda: now).cycle(),
            ObjectiveEngine(ObjectiveRegistry(local/'objectives.json', lambda: now), FrozenProvider(), lambda: now).cycle())


def freeze(dataset):
    import pandas as pd
    from multihorizon.data import SYMBOLS, COLUMNS, digest, sha256, validate_candles, DATA_VERSION
    from multihorizon.objective_features import OBJECTIVE_HISTORY
    manifest = json.loads((dataset/'validation.json').read_text())
    if manifest['status'] != 'valid' or manifest['fingerprint'] != digest({'version': DATA_VERSION, 'files': manifest['files']}):
        raise ValueError('dataset_validation_required')
    frames, sources = {}, []
    for symbol in SYMBOLS:
        latest = max((f for f in manifest['files'] if f['symbol'] == symbol), key=lambda f: f['month'])
        path = (dataset/latest['parquet']).resolve()
        if not path.is_relative_to(dataset.resolve()) or sha256(path) != latest['parquetSha256']:
            raise ValueError('input_partition_checksum')
        # Normalization discards Binance's unused `ignore` column; the provider
        # validator still expects its original schema. It has no model features.
        frame = pd.read_parquet(path).tail(OBJECTIVE_HISTORY).assign(ignore=0)
        frames[symbol] = frame
        sources.append({'symbol': symbol, 'parquetSha256': latest['parquetSha256']})
    last = min(int(frame.close_time.iloc[-1]) for frame in frames.values())
    rows = {}
    for symbol, frame in frames.items():
        clean = validate_candles(frame.loc[frame.close_time <= last, list(COLUMNS)], unit='ms', now_ms=last+1000)
        if len(clean) < OBJECTIVE_HISTORY:
            raise ValueError('aligned_history_too_short')
        # Datetime columns are reconstructed by feature functions from open_time.
        rows[symbol] = clean.drop(columns=['time'], errors='ignore').to_dict('records')
    return {'nowMs': last+1000, 'candles': rows, 'sources': sources}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local', type=Path, default=ROOT/'ml/artifacts/local')
    parser.add_argument('--dataset', type=Path, default=ROOT/'ml/data/normalized-v2')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--fixture', type=Path)
    parser.add_argument('--runtime-root', type=Path, default=ROOT)
    args = parser.parse_args()
    # A mounted harness can exercise the built image's code instead of importing
    # Python modules from the host checkout mounted alongside the input fixture.
    sys.path[:0] = [str(args.runtime_root), str(args.runtime_root/'ml')]
    if args.child:
        started = time.perf_counter()
        fixture = json.loads(args.fixture.read_text())
        result = cycle(args.local, fixture, adapter=True)
        elapsed = (time.perf_counter()-started)*1000
        args.output.write_text(json.dumps({'elapsedMs': elapsed, 'output': result}, allow_nan=False))
        return
    if not 1 <= args.runs <= 20:
        raise ValueError('runs_must_be_1_to_20')
    import psutil
    from deploy.ec2.artifacts import selected_files, checksum
    from deploy.serverless.storage import sha, encode
    args.output.mkdir(parents=True, exist_ok=False)
    fixture = freeze(args.dataset)
    frozen = args.output/'input.json'
    frozen.write_bytes(encode(fixture))
    baseline_started = time.perf_counter()
    reference = cycle(args.local, fixture, adapter=False)
    baseline_ms = (time.perf_counter()-baseline_started)*1000
    (args.output/'ec2-code-output.json').write_bytes(encode(reference))
    measurements = []
    for index in range(args.runs):
        output = args.output/f'cold-{index}.json'
        started = time.perf_counter()
        env = {**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'}
        process = subprocess.Popen([sys.executable, '-m', 'deploy.serverless.benchmark', '--child',
            '--local', str(args.local), '--fixture', str(frozen), '--output', str(output)], cwd=ROOT, env=env)
        peak = 0
        while process.poll() is None:
            try:
                root = psutil.Process(process.pid)
                # Windows venv launchers have a small redirector process. Include
                # descendants so its RSS is never mistaken for Python's peak.
                peak = max(peak, sum(p.memory_info().rss for p in [root, *root.children(recursive=True)]))
            except psutil.NoSuchProcess:
                pass
            time.sleep(.01)
        if process.returncode:
            raise ValueError('benchmark_child_failed')
        result = json.loads(output.read_text())
        if result['output'] != list(reference):
            raise ValueError('ec2_code_and_serverless_outputs_differ')
        measurements.append({'coldProcessWallMs': (time.perf_counter()-started)*1000,
            'importAndInferenceMs': result['elapsedMs'], 'peakRssMiB': peak/1024**2})
    started = time.perf_counter()
    warm = cycle(args.local, fixture, adapter=True)
    if list(warm) != list(reference):
        raise ValueError('warm_output_mismatch')
    warm_ms = (time.perf_counter()-started)*1000
    counts = {'priceExperimental': sum(f['status'] == 'experimental' for f in reference[0]['forecasts']),
        'objectiveAvailable': sum(f[name]['status'] in ('experimental', 'validated')
                                 for f in reference[1]['forecasts'] for name in ('direction', 'volatility'))}
    report = {'scope': 'local process; EC2 source-code parity, not deployed EC2 or Lambda',
        'python': sys.version.split()[0], 'inputSha256': sha(frozen.read_bytes()),
        'selectedFiles': {name: checksum(args.local/name) for name in selected_files(args.local)},
        'identicalOutputs': True, 'compared': 'all output fields including model versions and unavailable states',
        'warmInferenceMs': warm_ms, 'baselineImportAndInferenceMs': baseline_ms,
        'coldRuns': measurements, **counts}
    (args.output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({key: value for key, value in report.items() if key != 'selectedFiles'}, indent=2))


if __name__ == '__main__':
    main()
