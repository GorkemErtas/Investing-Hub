"""Replay selected daily inference on a NEW SQLite copy; no sync, fitting or selection."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runtime-root', type=Path, default=Path.cwd())
    args = parser.parse_args()
    sys.path[:0] = [str(args.runtime_root), str(args.runtime_root/'ml')]
    from deploy.ec2.artifacts import daily_models
    from common import load_config, SYMBOLS, DAY_MS
    from store import Store
    from forecast import generate
    from publication import prediction_result, export_predictions, verify_predictions
    manifest = json.loads((args.models/'manifest.json').read_bytes())
    source_path = (args.models/'daily-state.sqlite3').resolve()
    before = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if before != manifest['files']['daily-state.sqlite3'] or daily_models(source_path) != manifest['dailyModels']:
        raise ValueError('daily_bundle_identity')
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='ih-daily-replay-') as temporary:
        target = Path(temporary)/'state.sqlite3'
        source, copy = sqlite3.connect(source_path.as_uri()+'?mode=ro', uri=True), sqlite3.connect(target)
        try:
            source.backup(copy)
        finally:
            source.close(); copy.close()
        store = Store(target)
        try:
            latest = [row[0] for row in store.db.execute('SELECT MAX(close_time) FROM candles GROUP BY symbol')]
            if len(latest) != 8 or len(set(latest)) != 1:
                raise ValueError('daily_completed_inputs_not_aligned')
            previous = store.db.execute('SELECT MAX(generated_at) FROM predictions').fetchone()[0] or 0
            now = max(latest[0]+1000, previous+1)
            if now >= latest[0]+DAY_MS:
                raise ValueError('daily_frozen_clock_not_within_target')
            config = load_config()
            for symbol in SYMBOLS:
                with store.transaction():
                    generate(store, symbol, config, now)
            forecasts = [prediction_result(store, symbol, now) for symbol in SYMBOLS]
            if any(f['status'] != 'experimental' for f in forecasts):
                raise ValueError('selected_daily_replay_unavailable')
            output = Path(temporary)/'predictions.json'
            export_predictions(store, target, output, now, require_complete=True)
            verified = verify_predictions(store, target, output, now)
            if daily_models(target) != manifest['dailyModels']:
                raise ValueError('daily_replay_changed_models')
            if store.db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or store.db.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('daily_replay_sqlite_integrity')
        finally:
            store.close()
    if hashlib.sha256(source_path.read_bytes()).hexdigest() != before:
        raise ValueError('original_daily_state_changed')
    args.output.write_text(json.dumps({'nowMs': now, 'sourceStateSha256': before, 'sourceUnchanged': True,
        'dailyModels': manifest['dailyModels'], 'forecasts': forecasts, 'verified': verified,
        'elapsedMs': (time.perf_counter()-started)*1000,
        'kernelSha256': {name: hashlib.sha256((args.runtime_root/'ml'/name).read_bytes()).hexdigest()
                        for name in ('forecast.py', 'artifact.py', 'features.py', 'publication.py')}}, indent=2)+'\n')
    print(json.dumps({'status': 'passed', 'forecasts': len(forecasts), 'sqlite': 'ok', 'sourceUnchanged': True}))


if __name__ == '__main__':
    main()
