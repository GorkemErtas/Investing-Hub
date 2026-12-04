"""Explicit future upload to a NEW serverless bucket; immutable writes only."""
import argparse
import json
from pathlib import Path
from deploy.serverless.storage import encode, sha
from deploy.serverless.runtime import objects
from deploy.serverless.prepare_snapshots import verify_bundle


def upload(store, directory):
    # Verify MAE-first selected-only contents before the FIRST write, not merely
    # the checksums of an arbitrary manifest that could contain candidates.
    verify_bundle(directory)
    raw = (directory/'manifest.json').read_bytes()
    model_pin = sha(raw)
    manifest = json.loads(raw)
    for name, expected in manifest['files'].items():
        path = (directory/name).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError('bundle_path_escape')
        data = path.read_bytes()
        if sha(data) != expected:
            raise ValueError('bundle_checksum')
        key = f'models/{model_pin}/{name}'
        if not store.put(key, data):
            prior = store.get(key, len(data))
            if not prior or sha(prior[0]) != expected:
                raise ValueError('immutable_model_conflict')
    key = f'models/{model_pin}/manifest.json'
    if not store.put(key, raw):
        prior = store.get(key, len(raw))
        if not prior or prior[0] != raw:
            raise ValueError('immutable_manifest_conflict')
    return {'modelManifestSha256': model_pin, 'files': len(manifest['files'])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args()
    print(encode(upload(objects(), args.directory)).decode())
