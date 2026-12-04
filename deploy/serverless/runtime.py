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
from deploy.serverless.prefetch import create_provider, prefetch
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


def publish_minute(job, values, model_pin):
    from common import canonical
    expected = ('forecast-publication-v2', 'objective-publication-v3')
    if len(values) != 2 or tuple(value.get('version') for value in values) != expected:
        raise ValueError('both_minute_publications_required')
    publications = {}
    for name, value in zip(('forecasts-v2', 'objective-forecasts'), values):
        payload = canonical(value)
        if len(payload.encode()) > 2*1024*1024:
            raise ValueError('publication_too_large')
        raw = encode({'payload': payload, 'sha256': sha(payload.encode())})
        envelope(raw)
        publications[name] = job.immutable(name+'.json', raw)
    # Neither format becomes visible before both immutable writes complete.
    job.commit({'modelManifestSha256': model_pin, 'publications': publications})


def verify_daily_state(database, expected):
    from store import Store
    if daily_models(database) != expected:
        raise ValueError('daily_selected_models_changed')
    reader = Store.readonly(database)
    try:
        if reader.db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('daily_state_foreign_key_integrity')
        if reader.db.execute('SELECT COUNT(*) FROM models').fetchone()[0] != len(expected):
            raise ValueError('unselected_daily_models_in_state')
    finally:
        reader.close()


def lambda_handler(event, context):
    import resource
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
        provider = create_provider()
        prefetch(provider)
        values = minute_cycle(directory/'local', provider, lambda: int(time.time()*1000))
        publish_minute(job, values, pin())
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
            verify_daily_state(database, manifest['dailyModels'])
            args = Namespace(db=database, output=output, symbol=None, config=ROOT/'ml/config.json',
                             log_directory=directory/'logs')
            run_daily(args, run, clock=utc_ms)
            reader = Store.readonly(database)
            try:
                verify_predictions(reader, database, output, utc_ms())
            finally:
                reader.close()
            verify_daily_state(database, manifest['dailyModels'])
            raw = output.read_bytes()
            report = envelope(raw)
            generation = {'modelManifestSha256': pin(), 'registry': report['registry'],
                          'state': job.immutable('state.sqlite3', database.read_bytes()),
                          'publications': {'predictions': job.immutable('predictions.json', raw)}}
            job.commit(generation)
        return {'status': 'published'}
    finally:
        job.release()
