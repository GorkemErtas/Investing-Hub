"""Lambda minute handler and finite Fargate daily runner. No training entry point."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'ml'))
from deploy.serverless.storage import Job, Objects, encode, envelope, sha
from deploy.serverless.inference import minute_cycle
from deploy.ec2.artifacts import POLICY, daily_models, selected_files


def objects():
    import boto3
    from botocore.config import Config
    return Objects(boto3.client('s3', config=Config(connect_timeout=2, read_timeout=10,
                   retries={'mode': 'standard', 'max_attempts': 2})), os.environ['PUBLICATION_BUCKET'])


def pin():
    value = os.environ['MODEL_MANIFEST_SHA256']
    if not re.fullmatch('[a-f0-9]{64}', value):
        raise ValueError('invalid_model_pin')
    return value


def materialize(store, directory, *, daily=False):
    model_pin = pin()
    manifest_obj = store.get(f'models/{model_pin}/manifest.json', 65536)
    if not manifest_obj or sha(manifest_obj[0]) != model_pin:
        raise ValueError('model_manifest_checksum')
    manifest = json.loads(manifest_obj[0])
    if manifest['version'] != 'serverless-models-v1' or manifest['policy'] != POLICY or len(manifest['files']) > 200:
        raise ValueError('model_manifest_policy')
    for name, expected in manifest['files'].items():
        target = (directory/name).resolve()
        if not target.is_relative_to(directory.resolve()) or not re.fullmatch('[a-f0-9]{64}', expected):
            raise ValueError('model_manifest_path')
        if not daily and name == 'daily-state.sqlite3':
            continue
        limit = 256*1024*1024 if name == 'daily-state.sqlite3' else 2*1024*1024
        if not daily and target.is_file() and sha(target.read_bytes()) == expected:
            continue
        blob = store.get(f'models/{model_pin}/{name}', limit)
        if not blob or sha(blob[0]) != expected:
            raise ValueError('model_file_checksum')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob[0])
    required = {'local/'+name for name in selected_files(directory/'local')} | {'daily-state.sqlite3'}
    if required != set(manifest['files']):
        raise ValueError('unselected_files_in_bundle')
    if daily and daily_models(directory/'daily-state.sqlite3') != manifest['dailyModels']:
        raise ValueError('daily_model_identity')
    return manifest


def scheduled_slot(value, max_age):
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('scheduled_time_requires_timezone')
    age = time.time()-stamp.timestamp()
    if not 0 <= age <= max_age:
        raise ValueError('scheduled_event_expired_or_future')
    return stamp.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def lambda_handler(event, context):
    import resource
    from multihorizon.live import BinanceMinutes
    from multihorizon.objective_features import OBJECTIVE_HISTORY
    from common import canonical
    cold_start = not getattr(lambda_handler, 'started', False)
    lambda_handler.started = True
    started = time.perf_counter()
    slot = scheduled_slot(event['scheduledAt'], 60)
    store = objects()
    job = Job(store, 'minute', slot, 85)
    if not job.acquire():
        return {'status': 'skipped'}
    try:
        directory = Path(tempfile.gettempdir())/('ih-models-'+pin())
        directory.mkdir(parents=True, exist_ok=True)
        materialize(store, directory)
        values = minute_cycle(directory/'local', BinanceMinutes(history_size=OBJECTIVE_HISTORY), lambda: int(time.time()*1000))
        publications = {}
        for name, value in zip(('forecasts-v2', 'objective-forecasts'), values):
            payload = canonical(value)
            raw = encode({'payload': payload, 'sha256': sha(payload.encode())})
            envelope(raw)
            publications[name] = job.immutable(name+'.json', raw)
        # Both versions become visible through one conditional pointer update.
        job.commit({'modelManifestSha256': pin(), 'publications': publications})
        result = {'status': 'published', 'elapsedMs': (time.perf_counter()-started)*1000,
                  'coldStart': cold_start, 'processPeakRssMiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                  'requestId': getattr(context, 'aws_request_id', None), 'scheduledAt': slot,
                  'modelManifestSha256': pin()}
        print(json.dumps({'event': 'minute_finished', **result}))
        # CloudWatch REPORT supplies billed duration and Max Memory Used.
        return result
    finally:
        job.release()


def daily(scheduled_at):
    from argparse import Namespace
    from daily import run_daily
    from pipeline import run
    from common import utc_ms
    from store import Store
    from publication import verify_predictions
    store = objects()
    slot = scheduled_slot(scheduled_at, 3600)
    job = Job(store, 'daily', slot, 1560)
    if not job.acquire():
        return {'status': 'skipped'}
    try:
        with tempfile.TemporaryDirectory(prefix='ih-daily-') as temp:
            directory = Path(temp)
            manifest = materialize(store, directory, daily=True)
            prior = (job.prior or {}).get('generation')
            if prior:
                if prior['modelManifestSha256'] != pin():
                    raise ValueError('daily_state_model_pin_changed_requires_explicit_rebase')
                ref = prior['state']
                if not re.fullmatch(r'publications/daily/generations/[a-f0-9-]+/state\.sqlite3', ref['key']):
                    raise ValueError('daily_state_reference')
                snapshot = store.get(ref['key'], 256*1024*1024)
                if not snapshot or sha(snapshot[0]) != ref['sha256']:
                    raise ValueError('daily_state_checksum')
                (directory/'daily-state.sqlite3').write_bytes(snapshot[0])
            database, output = directory/'daily-state.sqlite3', directory/'predictions.json'
            if daily_models(database) != manifest['dailyModels']:
                raise ValueError('daily_selected_models_changed')
            args = Namespace(db=database, output=output, symbol=None, config=ROOT/'ml/config.json',
                             log_directory=directory/'logs')
            run_daily(args, run, clock=utc_ms)
            reader = Store.readonly(database)
            try:
                verify_predictions(reader, database, output, utc_ms())
            finally:
                reader.close()
            if daily_models(database) != manifest['dailyModels']:
                raise ValueError('daily_selected_models_changed')
            raw = output.read_bytes()
            report = envelope(raw)
            generation = {'modelManifestSha256': pin(), 'registry': report['registry'],
                          'state': job.immutable('state.sqlite3', database.read_bytes()),
                          'publications': {'predictions': job.immutable('predictions.json', raw)}}
            job.commit(generation)
        return {'status': 'published'}
    finally:
        job.release()
