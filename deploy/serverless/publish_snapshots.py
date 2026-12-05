"""Operator-only publication of precomputed snapshots; does not invoke inference."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from deploy.serverless.prepare_snapshots import validate
from deploy.serverless.runtime import objects, publish_minute
from deploy.serverless.storage import Job, sha


def already_published(store, directory, kind, slot, pin):
    found = store.get(f'publications/{kind}/current.json', 16384)
    if not found: return False
    head = json.loads(found[0])
    generation = head.get('generation') or {}
    names = ('predictions',) if kind == 'daily' else ('forecasts-v2', 'objective-forecasts')
    return (head.get('slot') == slot and not head.get('lease') and generation.get('modelManifestSha256') == pin and
        all(generation.get('publications', {}).get(name, {}).get('sha256') == sha((directory/(name+'.json')).read_bytes()) for name in names) and
        (kind != 'daily' or generation.get('state', {}).get('sha256') == sha((directory/'state.sqlite3').read_bytes())))


def publish(store, directory, models, slot):
    # All files, selected identities, SQLite and real shared schemas must pass
    # BEFORE the first write. Immutable objects/ETag heads retain old generations.
    pin, values = validate(directory, models)
    root = Path(__file__).resolve().parents[2]
    subprocess.run(['node', str(root/'scripts/verify-snapshots.mjs'),
        *[str((directory/(name+'.json')).resolve()) for name in ('forecasts-v2', 'objective-forecasts', 'predictions')]],
        cwd=root, check=True, timeout=30)
    day = Job(store, 'daily', slot, 120)
    if day.acquire():
        try:
            raw = (directory/'predictions.json').read_bytes()
            day.commit({'modelManifestSha256': pin, 'registry': values[2]['registry'],
                'state': day.immutable('state.sqlite3', (directory/'state.sqlite3').read_bytes()),
                'publications': {'predictions': day.immutable('predictions.json', raw)}})
        finally:
            day.release()
    elif not already_published(store, directory, 'daily', slot, pin):
        raise ValueError('daily_publication_busy_or_conflicting')
    minute = Job(store, 'minute', slot, 120)
    if minute.acquire():
        try:
            publish_minute(minute, values[:2], pin)
        finally:
            minute.release()
    elif not already_published(store, directory, 'minute', slot, pin):
        raise ValueError('minute_publication_busy_or_conflicting')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args()
    publish(objects(), args.directory, args.models, datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z'))
    print('Historical snapshots published; original generation timestamps preserved')
