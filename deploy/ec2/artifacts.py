"""Package existing selected artifacts, or verify a transferred EC2 bundle; never fit/select."""
import argparse
import hashlib
import importlib.util
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'ml'))
POLICY = 'local-development-ranking-v2-mae-first'


def checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def daily_models(database):
    from common import SYMBOLS
    from selection import PIPELINE_VERSION
    from store import Store
    store = Store.readonly(database)
    try:
        if store.db.execute('PRAGMA integrity_check').fetchall()[0][0] != 'ok':
            raise ValueError('database_integrity_failed')
        result = []
        for symbol in SYMBOLS:
            model = store.active(symbol)
            if not model or model['metadata']['pipeline_version'] != PIPELINE_VERSION:
                raise ValueError('selected_daily_model_missing: '+symbol)
            result.append({key: model[key] for key in ('symbol', 'id', 'checksum')} |
                          {'algorithm': model['metadata']['algorithm']})
        return result
    finally:
        store.close()


def selected_files(local):
    from multihorizon.registry import Registry
    from multihorizon.objective_registry import ObjectiveRegistry
    files = {'prices.json', 'objectives.json', 'selection.json'}
    selection = json.loads((local/'selection.json').read_text(encoding='utf-8'))
    if selection['policy'] != POLICY or selection['selectionUsesHoldout'] is not False:
        raise ValueError('current_mae_first_selection_required')
    for name, registry in [('prices.json', Registry(local/'prices.json')),
                           ('objectives.json', ObjectiveRegistry(local/'objectives.json'))]:
        envelope = json.loads((local/name).read_text(encoding='utf-8'))
        if envelope['payload'].get('selectionPolicy') != POLICY:
            raise ValueError('current_mae_first_registry_required')
        registry.refresh()
        for row in envelope['payload']['entries']:
            items = row['objectives'].items() if name == 'objectives.json' else [('price', row)]
            for objective, item in items:
                if item['status'] == 'unavailable':
                    continue
                pair = (row['symbol'], row['horizon'])
                loaded = registry.get(*pair, objective) if name == 'objectives.json' else registry.get(*pair)
                if loaded[1] is None:
                    raise ValueError('selected_artifact_not_loadable')
                selections = selection['objectives' if name == 'objectives.json' else 'prices']
                recorded = [r for r in selections if (r['symbol'], r['horizon']) == pair and
                            (name != 'objectives.json' or r['objective'] == objective)]
                if len(recorded) != 1 or recorded[0]['artifactSha256'] != item['artifactSha256']:
                    raise ValueError('selection_manifest_mismatch')
                relative = item['artifact']
                path = (local/relative).resolve()
                if not path.is_relative_to(local.resolve()) or checksum(path) != item['artifactSha256']:
                    raise ValueError('selected_artifact_invalid')
                files.add(relative)
    return sorted(files)


def verify_bundle(directory, *, transferred=False, check_torch=True):
    directory = Path(directory).resolve()
    manifest = json.loads((directory/'bundle.json').read_text(encoding='utf-8'))
    if manifest['version'] != 'ec2-demo-bundle-v1' or manifest['policy'] != POLICY:
        raise ValueError('bundle_version_or_policy')
    for relative, expected in manifest['files'].items():
        path = (directory/relative).resolve()
        if not path.is_relative_to(directory):
            raise ValueError('bundle_path_escape')
        # Daily synchronization mutates the server copy. Selected model identity is
        # still checked on every boot; full DB checksum is for initial transfer only.
        if relative == 'lifecycle.sqlite3' and not transferred:
            continue
        if checksum(path) != expected:
            raise ValueError('bundle_checksum_failed: '+relative)
    if daily_models(directory/'lifecycle.sqlite3') != manifest['dailyModels']:
        raise ValueError('selected_daily_models_changed')
    required = {'local/'+name for name in selected_files(directory/'local')}
    if set(manifest['files']) != required | {'lifecycle.sqlite3'}:
        raise ValueError('bundle_file_list_mismatch')
    needs_torch = any(row['algorithm'] == 'lstm' for row in manifest['dailyModels'])
    if needs_torch != manifest['requiresTorch']:
        raise ValueError('bundle_torch_requirement_mismatch')
    if check_torch and needs_torch and importlib.util.find_spec('torch') is None:
        raise ValueError('selected_daily_lstm_requires_ML_INSTALL_TORCH_true_and_rebuild')
    return manifest


def pack(destination, database=ROOT/'ml/data/lifecycle.sqlite3', local=ROOT/'ml/artifacts/local'):
    from backup import create_backup
    destination, local = Path(destination).resolve(), Path(local).resolve()
    # Refuse overwrite: source files, prior bundles and runtime state are preserved.
    destination.mkdir(parents=True, exist_ok=False)
    target = destination/'data/ml'
    target.mkdir(parents=True)
    backup = create_backup(database, target/'backup')
    backup.rename(target/'lifecycle.sqlite3')
    (target/'backup').rmdir()
    files = ['lifecycle.sqlite3']
    for relative in selected_files(local):
        output = target/'local'/relative
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local/relative, output)
        files.append('local/'+relative)
    models = daily_models(target/'lifecycle.sqlite3')
    manifest = {'version': 'ec2-demo-bundle-v1', 'policy': POLICY,
        'createdAt': datetime.now(timezone.utc).isoformat(), 'dailyModels': models,
        'requiresTorch': any(row['algorithm'] == 'lstm' for row in models),
        'files': {name: checksum(target/name) for name in files}}
    (target/'bundle.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    verify_bundle(target, transferred=True)
    archive = shutil.make_archive(str(destination/'investing-hub-artifacts'), 'gztar', destination, 'data')
    return {'archive': archive, 'files': len(files), 'bytes': Path(archive).stat().st_size,
            'requiresTorch': manifest['requiresTorch'], 'policy': POLICY}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    package = commands.add_parser('pack')
    package.add_argument('--output', type=Path, required=True)
    package.add_argument('--db', type=Path, default=ROOT/'ml/data/lifecycle.sqlite3')
    package.add_argument('--local', type=Path, default=ROOT/'ml/artifacts/local')
    verify = commands.add_parser('verify')
    verify.add_argument('--directory', type=Path, default=Path('/data/ml'))
    verify.add_argument('--transferred', action='store_true')
    args = parser.parse_args()
    result = pack(args.output, args.db, args.local) if args.command == 'pack' else verify_bundle(args.directory, transferred=args.transferred)
    summary = {key: result[key] for key in ('archive', 'bytes', 'requiresTorch', 'policy') if key in result}
    summary['files'] = len(result['files']) if isinstance(result['files'], dict) else result['files']
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
