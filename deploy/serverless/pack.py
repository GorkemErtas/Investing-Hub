"""Copy only existing selections into a new immutable bundle; never fit or select."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'ml'))
from deploy.ec2.artifacts import POLICY, checksum, daily_models, selected_files


def pack(destination, database, local):
    destination, database, local = Path(destination).resolve(), Path(database).resolve(), Path(local).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    target = destination/'daily-state.sqlite3'
    # SQLite online backup opens the source read-only. All pruning affects only
    # the NEW copy; original data, candidates and model files remain untouched.
    source = sqlite3.connect(database.as_uri()+'?mode=ro', uri=True)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
        models = daily_models(target)
        keep = [model['id'] for model in models]
        if not keep:
            raise ValueError('selected_daily_models_required')
        marks = ','.join('?' for _ in keep)
        for table in ('predictions', 'performance'):
            copy.execute(f"DELETE FROM {table} WHERE model_id NOT IN ({marks})", keep)
        copy.execute(f"DELETE FROM models WHERE id NOT IN ({marks})", keep)
        copy.commit()
        copy.execute('VACUUM')
    finally:
        copy.close()
        source.close()
    names = ['daily-state.sqlite3']
    for name in selected_files(local):
        output = destination/'local'/name
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local/name, output)
        names.append('local/'+name)
    selected_files(destination/'local')  # Verify the copied generation, too.
    models = daily_models(target)
    if any(m['algorithm'] == 'lstm' for m in models):
        raise ValueError('daily_lstm_requires_separately_verified_torch_image')
    manifest = {'version': 'serverless-models-v1', 'policy': POLICY, 'dailyModels': models,
                'files': {name: checksum(destination/name) for name in names}}
    raw = (json.dumps(manifest, sort_keys=True, separators=(',', ':'))+'\n').encode()
    (destination/'manifest.json').write_bytes(raw)
    return {'modelManifestSha256': hashlib.sha256(raw).hexdigest(), 'selectedFiles': len(names),
            'bytes': sum((destination/name).stat().st_size for name in names)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--database', type=Path, default=ROOT/'ml/data/lifecycle.sqlite3')
    parser.add_argument('--local', type=Path, default=ROOT/'ml/artifacts/local')
    args = parser.parse_args()
    print(json.dumps(pack(args.output, args.database, args.local)))
