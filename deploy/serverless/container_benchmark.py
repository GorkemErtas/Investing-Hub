"""Run serial cold containers with warm invocations; no AWS operations or fitting."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]


def docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=600)
    if result.returncode:
        raise RuntimeError(result.stderr[-6000:])
    return result.stdout


def summary(values):
    values = sorted(values)
    return {'samples': len(values), 'min': min(values), 'median': statistics.median(values),
            'mean': statistics.mean(values), 'p95': values[max(0, __import__('math').ceil(.95*len(values))-1)], 'max': max(values)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', default='investinghub-serverless:release-gates')
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cold-runs', type=int, default=3)
    parser.add_argument('--warm-runs', type=int, default=5)
    parser.add_argument('--memory', type=int, nargs='+', default=[1024, 1536, 2048])
    args = parser.parse_args()
    if not 1 <= args.cold_runs <= 10 or not set(args.memory) <= {1024, 1536, 2048}:
        raise ValueError('invalid_benchmark_bounds')
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    image = json.loads(docker('image', 'inspect', args.image))[0]
    baseline = {str(path.relative_to(args.models)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in args.models.rglob('*') if path.is_file()}
    profiles = []
    for memory in args.memory:
        runs, comparisons = [], []
        for index in range(args.cold_runs):
            filename = f'{memory}-{index}.json'
            cpu = f'{memory/1769:.6f}'
            argv = ['run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
                '--security-opt', 'no-new-privileges', '--memory', f'{memory}m', '--memory-swap', f'{memory}m',
                '--cpus', cpu, '--pids-limit', '64', '--tmpfs', '/tmp:rw,nosuid,nodev,size=128m',
                '--mount', f'type=bind,source={ROOT / "deploy/serverless/container_probe.py"},target=/harness/probe.py,readonly',
                '--mount', f'type=bind,source={args.models.resolve()},target=/models,readonly',
                '--mount', f'type=bind,source={args.fixture.resolve()},target=/input/fixture.json,readonly',
                '--mount', f'type=bind,source={args.reference.resolve()},target=/input/reference.json,readonly',
                '--mount', f'type=bind,source={args.output},target=/output',
                '--entrypoint', 'python', image['Id'], '/harness/probe.py', '--models', '/models',
                '--fixture', '/input/fixture.json', '--reference', '/input/reference.json',
                '--output', '/output/'+filename, '--warm-runs', str(args.warm_runs)]
            started = time.perf_counter()
            docker(*argv)
            report = json.loads((args.output/filename).read_text())
            group = report['cgroupV1']
            observed_memory = report['memoryMax'] or group['memory/memory.limit_in_bytes']
            if int(observed_memory) != memory*1024*1024:
                raise ValueError('container_memory_limit_not_enforced')
            quota = (report['cpuMax'].split() if report['cpuMax'] else
                     [group['cpu/cpu.cfs_quota_us'], group['cpu/cpu.cfs_period_us']])
            if abs(int(quota[0])/int(quota[1])-memory/1769) > 2e-5:
                raise ValueError('container_cpu_quota_not_enforced')
            runs.extend(report['runs'])
            comparisons.extend(report['comparisons'])
            print(json.dumps({'memoryMb': memory, 'coldRun': index, 'containerWallSeconds': time.perf_counter()-started,
                              'coldMs': report['runs'][0]['processInitializationAndHandlerMs'],
                              'peakRssMiB': max(r['processPeakRssMiB'] for r in report['runs'])}), flush=True)
        profiles.append({'memoryMb': memory, 'cpuProxy': memory/1769,
            'coldMs': summary([r['processInitializationAndHandlerMs'] for r in runs if r['kind'] == 'cold']),
            'warmMs': summary([r['handlerMs'] for r in runs if r['kind'] == 'warm']),
            'peakRssMiB': max(r['processPeakRssMiB'] for r in runs),
            'comparisonFields': sum(c['fields'] for c in comparisons),
            'exactFloatDifferences': sum(c['exactDifferences'] for c in comparisons),
            'maxAbsoluteFloatDifference': max(c['maxAbsoluteFloatDifference'] for c in comparisons),
            'maxRelativeFloatDifference': max(c['maxRelativeFloatDifference'] for c in comparisons),
            'coldS3Gets': runs[0]['s3Gets'], 'warmS3Gets': runs[1]['s3Gets'], 's3Puts': runs[0]['s3Puts']})
    after = {str(path.relative_to(args.models)): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in args.models.rglob('*') if path.is_file()}
    if baseline != after:
        raise ValueError('source_bundle_changed')
    result = {'scope': 'Linux image replay and Docker quota proxies; excludes live AWS/provider network and Lambda platform initialization',
        'imageId': image['Id'], 'imageSizeBytes': image['Size'], 'sourceCommit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
        'bundleUnchanged': True, 'profiles': profiles,
        'workingTreeDirtyAtMeasurement': bool(subprocess.check_output(['git', 'status', '--porcelain'], text=True).strip())}
    (args.output/'summary.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
