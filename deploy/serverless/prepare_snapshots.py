"""Prepare historical examples using selected inference on NEW local files only.

No network, training, source database writes, ranking or timestamp restamping.
Use benchmark.py's validated frozen input. All outputs remain historical examples.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import time
from deploy.serverless.storage import encode, envelope, sha
from deploy.serverless.benchmark import cycle
from deploy.serverless.runtime import verify_daily_state


def verify_bundle(models):
    from deploy.ec2.artifacts import POLICY, selected_files
    raw = (models/'manifest.json').read_bytes()
    manifest = json.loads(raw)
    required = {'local/'+name for name in selected_files(models/'local')} | {'daily-state.sqlite3'}
    if manifest['policy'] != POLICY or set(manifest['files']) != required:
        raise ValueError('selected_bundle_required')
    for name, checksum in manifest['files'].items():
        target = (models/name).resolve()
        if not target.is_relative_to(models.resolve()) or sha(target.read_bytes()) != checksum:
            raise ValueError('bundle_integrity')
    verify_daily_state(models/'daily-state.sqlite3', manifest['dailyModels'])
    return sha(raw), manifest


def prepare(models, fixture_path, output):
    from common import canonical, load_config, SYMBOLS, DAY_MS
    from store import Store
    from forecast import generate
    from publication import export_predictions, verify_predictions
    pin, manifest = verify_bundle(models)
    fixture = json.loads(fixture_path.read_bytes())
    if set(fixture['candles']) != set(SYMBOLS) or not 0 < fixture['nowMs'] <= time.time()*1000:
        raise ValueError('historical_fixture_required')
    output.mkdir(parents=True, exist_ok=False)
    before = {name: sha((models/name).read_bytes()) for name in manifest['files']}
    for name, publication in zip(('forecasts-v2', 'objective-forecasts'), cycle(models/'local', fixture, adapter=True)):
        payload = canonical(publication)
        (output/(name+'.json')).write_bytes(encode({'payload': payload, 'sha256': sha(payload.encode())}))
    database = output/'state.sqlite3'
    source, target = sqlite3.connect((models/'daily-state.sqlite3').resolve().as_uri()+'?mode=ro', uri=True), sqlite3.connect(database)
    try:
        source.backup(target)
    finally:
        source.close(); target.close()
    store = Store(database)
    try:
        latest = [row[0] for row in store.db.execute('SELECT MAX(close_time) FROM candles GROUP BY symbol')]
        previous = store.db.execute('SELECT MAX(generated_at) FROM predictions').fetchone()[0] or 0
        if len(latest) != 8 or len(set(latest)) != 1:
            raise ValueError('daily_inputs_not_aligned')
        now = max(latest[0]+1000, previous+1)
        if now >= min(latest[0]+DAY_MS, time.time()*1000):
            raise ValueError('daily_recorded_clock_out_of_bounds')
        for symbol in SYMBOLS:
            with store.transaction():
                generate(store, symbol, load_config(), now)
        export_predictions(store, database, output/'predictions.json', now, require_complete=True)
    finally:
        store.close()
    # Close all writers before recording the SQLite file stamp.
    reader = Store.readonly(database)
    try:
        verify_predictions(reader, database, output/'predictions.json', now)
    finally:
        reader.close()
    verify_daily_state(database, manifest['dailyModels'])
    if any(sha((models/name).read_bytes()) != checksum for name, checksum in before.items()):
        raise ValueError('source_bundle_changed')
    record = {'modelManifestSha256': pin, 'fixtureSha256': sha(fixture_path.read_bytes()),
        'preparedAt': datetime.now(timezone.utc).isoformat(),
        'availability': 'historical_only',
        'files': {name: sha((output/name).read_bytes()) for name in
                  ('forecasts-v2.json', 'objective-forecasts.json', 'predictions.json', 'state.sqlite3')}}
    (output/'snapshot-manifest.json').write_bytes(encode(record))
    return record


def validate(directory, models):
    """Verify identities and original daily attestation before any AWS write."""
    from store import Store
    from publication import verify_predictions
    pin, manifest = verify_bundle(models)
    record = json.loads((directory/'snapshot-manifest.json').read_bytes())
    required = {'forecasts-v2.json', 'objective-forecasts.json', 'predictions.json', 'state.sqlite3'}
    if record['modelManifestSha256'] != pin or record['availability'] != 'historical_only' or set(record['files']) != required:
        raise ValueError('snapshot_manifest_identity')
    if any(sha((directory/name).read_bytes()) != record['files'][name] for name in required):
        raise ValueError('snapshot_file_integrity')
    values = [envelope((directory/(name+'.json')).read_bytes()) for name in ('forecasts-v2', 'objective-forecasts', 'predictions')]
    for index, filename in enumerate(('prices.json', 'objectives.json')):
        entries = json.loads((models/'local'/filename).read_bytes())['payload']['entries']
        catalog = {(row['symbol'], row['horizon']): row for row in entries}
        for row in values[index]['forecasts']:
            expected = catalog[(row['symbol'], row['horizon'])]
            for actual, selected in ([(row, expected)] if index == 0 else
                                     [(row[key], expected['objectives'][key]) for key in ('direction', 'volatility')]):
                if actual['status'] != 'unavailable' and any(actual[key] != selected[key] for key in ('modelVersion', 'algorithm', 'status')):
                    raise ValueError('unselected_or_relabelled_snapshot')
    database = directory/'state.sqlite3'
    verify_daily_state(database, manifest['dailyModels'])
    reader = Store.readonly(database)
    try:
        clock = int(datetime.fromisoformat(values[2]['generatedAt'].replace('Z', '+00:00')).timestamp()*1000)
        verify_predictions(reader, database, directory/'predictions.json', clock)
    finally:
        reader.close()
    return pin, values


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = prepare(args.models, args.fixture, args.output)
    validate(args.output, args.models)
    print(json.dumps(result))
