"""Curate release metrics and public model identities; exclude inputs and forecasts."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
from deploy.serverless.container_probe import compare


def read(path):
    return json.loads(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frozen', type=Path, required=True)
    parser.add_argument('--live', type=Path, required=True)
    parser.add_argument('--daily', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--date', type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    args = parser.parse_args()
    frozen = read(args.frozen/'summary.json')
    sample = read(args.frozen/'2048-0.json')
    manifest_raw = (args.models/'manifest.json').read_bytes()
    manifest = json.loads(manifest_raw)
    if hashlib.sha256(manifest_raw).hexdigest() != sample['modelManifestSha256']:
        raise ValueError('bundle_pin_mismatch')
    live = {}
    for memory in (1024, 1536, 2048):
        name = 'minute-prefetch.json' if memory == 2048 else f'minute-prefetch-{memory}.json'
        report = read(args.live/name)
        if (report['partial'] or report['failure'] or not report['sourceUnchanged'] or
                report['modelManifestSha256'] != sample['modelManifestSha256']):
            raise ValueError('live_probe_failed_or_incomplete')
        live[str(memory)] = {key: report[key] for key in ('scope', 'runs', 'peakRssMiB', 'sourceUnchanged')}
    daily, baseline = read(args.daily/'linux.json'), read(args.daily/'ec2-code.json')
    if (daily['dailyModels'] != sample['dailyModels'] or daily['kernelSha256'] != baseline['kernelSha256'] or
            daily['sourceStateSha256'] != baseline['sourceStateSha256'] or
            daily['sourceStateSha256'] != manifest['files']['daily-state.sqlite3']):
        raise ValueError('daily_identity_or_source_mismatch')
    daily_live = read(args.live/'daily.json')
    if daily_live.get('partial', False) or daily_live['failure'] or not daily_live['sourceUnchanged']:
        raise ValueError('live_daily_probe_failed_or_incomplete')
    evidence = {'date': args.date.isoformat(),
        'scope': 'Local Docker Desktop Linux x86_64; no AWS deployment, production execution or AWS billing measurement',
        'frozen': frozen,
        'modelManifestSha256': sample['modelManifestSha256'],
        'inputSha256': sample['inputSha256'], 'referenceSha256': sample['referenceSha256'],
        'runtimeSha256': sample['runtimeSha256'], 'kernelSha256': sample['kernelSha256'],
        'modelFileSha256': manifest['files'], 'selectedMinuteModels': sample['selectedModels'],
        'selectedDailyModels': sample['dailyModels'], 'dailySqlite': sample['dailySqlite'],
        'minuteComparisonPerInvocation': sample['comparisons'][0],
        'dailyComparison': compare(daily['forecasts'], baseline['forecasts']),
        'dailyOfflineMs': daily['elapsedMs'], 'dailySourceUnchanged': daily['sourceUnchanged'],
        'liveMinute': live,
        'liveDaily': {k: daily_live[k] for k in ('scope', 'handlerMs', 'processAndHandlerMs', 'peakRssMiB', 's3Gets', 's3Puts', 'sourceUnchanged')},
        'serialMinuteBaseline': {k: read(args.live/'minute-serial.json')[k]
            for k in ('handlerMs', 'processAndHandlerMs', 'peakRssMiB', 'sourceUnchanged')},
        'pricingSources': read(Path('.serverless/pricing.json'))}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8', newline='\n') as output:
        output.write(json.dumps(evidence, indent=2, allow_nan=False)+'\n')
    print(json.dumps({'output': str(args.output), 'minuteModels': len(sample['selectedModels']),
                      'dailyModels': len(sample['dailyModels']), 'dailyComparison': evidence['dailyComparison']}))


if __name__ == '__main__': main()
