"""Offline cloud-boundary tests; never contact AWS or mutate local model artifacts."""
import io
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import shutil
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.serverless.storage import Job, Objects, encode, envelope, sha
from deploy.serverless.pack import pack
from deploy.serverless import runtime


class MemoryObjects:
    def __init__(self):
        self.data, self.serial, self.lock = {}, 0, threading.Lock()

    def get(self, key, limit=2*1024*1024+1024):
        with self.lock:
            value = self.data.get(key)
            if value and len(value[0]) > limit:
                raise ValueError('object_too_large')
            return value

    def put(self, key, raw, etag=None):
        with self.lock:
            current = self.data.get(key)
            if (current[1] if current else None) != etag:
                return None
            self.serial += 1
            self.data[key] = raw, str(self.serial)
            return str(self.serial)


class ServerlessTests(unittest.TestCase):
    def test_model_upload_rejects_checksum_valid_candidate_bundle_before_writing(self):
        from deploy.serverless.upload_models import upload
        from deploy.ec2.artifacts import POLICY
        objects = MemoryObjects()
        with tempfile.TemporaryDirectory() as temp:
            models = Path(temp)
            (models/'candidate.json').write_bytes(b'{"unselected":true}')
            (models/'manifest.json').write_bytes(encode({'version': 'serverless-models-v1', 'policy': POLICY,
                'files': {'candidate.json': sha((models/'candidate.json').read_bytes())}, 'dailyModels': []}))
            with self.assertRaises((FileNotFoundError, ValueError)):
                upload(objects, models)
        self.assertFalse(objects.data)

    def test_portfolio_costs_do_not_assume_free_backend_or_continuous_inference(self):
        from deploy.serverless.costs import portfolio_estimate
        paid = portfolio_estimate(1000)
        self.assertLess(paid['total'], 2)
        self.assertEqual(paid['cloudRefreshes'], 0)
        for key in ('Lambda compute', 'Lambda requests', 'HTTP API', 'S3 requests (API limiting, snapshots, frontend)', 'Direct API internet transfer'):
            self.assertGreater(paid['lines'][key], 0)
        self.assertEqual(paid['lines']['Optional retained ECR images (1 GB budget)'], 0)
        refreshed = portfolio_estimate(1000, cloud_refreshes=4, optional_inference=True)
        self.assertGreater(refreshed['total'], paid['total'])
        self.assertLess(refreshed['total'], 2)
        self.assertGreater(paid['total'], portfolio_estimate(1000, backend_allowances=True, storage_credit=True)['total'])
        from deploy.serverless.costs import RATES
        self.assertAlmostEqual(paid['lines']['S3 missing-key probes (LIST budget)'], (30000+2)*RATES['s3Put'])
        self.assertAlmostEqual(refreshed['lines']['S3 missing-key probes (LIST budget)'], (30000+2+4)*RATES['s3Put'])
        with self.assertRaises(ValueError): portfolio_estimate(10, cloud_refreshes=4)

    def test_operator_snapshot_publication_preflight_and_interrupted_retry_are_safe(self):
        from deploy.serverless.publish_snapshots import publish
        from common import canonical
        objects = MemoryObjects()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            values = [{'version': 'forecast-publication-v2', 'forecasts': []},
                      {'version': 'objective-publication-v3', 'forecasts': []}, {'registry': {'size': 42, 'mtimeNs': '123'}}]
            for name, value in zip(('forecasts-v2', 'objective-forecasts', 'predictions'), values):
                payload = canonical(value)
                (directory/(name+'.json')).write_bytes(encode({'payload': payload, 'sha256': sha(payload.encode())}))
            (directory/'state.sqlite3').write_bytes(b'synthetic-state')
            with patch('deploy.serverless.publish_snapshots.validate', side_effect=ValueError('bad_checksum')):
                with self.assertRaisesRegex(ValueError, 'bad_checksum'):
                    publish(objects, directory, directory, '001')
            self.assertFalse(objects.data)
            with patch('deploy.serverless.publish_snapshots.validate', return_value=('a'*64, values)), \
                 patch('deploy.serverless.publish_snapshots.subprocess.run') as schema:
                schema.side_effect = subprocess.CalledProcessError(1, ['node'])
                with self.assertRaises(subprocess.CalledProcessError): publish(objects, directory, directory, '001')
                self.assertFalse(objects.data)
                schema.side_effect = None
                put = objects.put
                def interrupt(key, raw, etag=None):
                    if key.endswith('objective-forecasts.json'): raise OSError('interrupted')
                    return put(key, raw, etag)
                with patch.object(objects, 'put', side_effect=interrupt):
                    with self.assertRaises(OSError): publish(objects, directory, directory, '001')
                day = objects.get('publications/daily/current.json')
                publish(objects, directory, directory, '001')
                self.assertEqual(day, objects.get('publications/daily/current.json'))
                completed = dict(objects.data)
                publish(objects, directory, directory, '001')
                self.assertEqual(completed, objects.data)

    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'Frontend IaC checks require PyYAML')
    def test_frontend_free_plan_oac_and_edge_functions(self):
        import yaml
        from deploy.serverless.check_security import CloudFormationLoader, check_frontend, check
        root = Path(__file__).resolve().parents[1]
        front = yaml.load((root/'deploy/serverless/frontend.yaml').read_text(), Loader=CloudFormationLoader)
        api = yaml.load((root/'deploy/serverless/template.yaml').read_text(), Loader=CloudFormationLoader)
        check_frontend(front); check(api)
        code = front['Resources']['SecurityHeaders']['Properties']['FunctionCode']['Fn::Sub'].replace('${ApiOrigin}', 'https://test.execute-api.eu-north-1.amazonaws.com')
        router = front['Resources']['SpaRouter']['Properties']['FunctionCode']
        script = """
const {readFileSync} = require('node:fs'); const {runInNewContext} = require('node:vm');
const assert = require('node:assert/strict'); const input = JSON.parse(readFileSync(0,'utf8'));
const route = runInNewContext(input.router+'; handler');
for (const uri of ['/portfolio','/learning-hub','/future-analysis']) assert.equal(route({request:{uri}}).uri,'/index.html');
for (const uri of ['/assets/missing.js','/api/health']) assert.equal(route({request:{uri}}).uri,uri);
const headers = runInNewContext(input.headers+'; handler')({request:{uri:'/index.html'},response:{headers:{}}}).headers;
assert.equal(headers['x-frame-options'].value,'DENY'); assert.equal(headers['x-content-type-options'].value,'nosniff');
assert.ok(headers['content-security-policy'].value.includes("connect-src 'self' https://test.execute-api.eu-north-1.amazonaws.com;"));
assert.equal(headers['cache-control'].value,'no-cache');
"""
        subprocess.run(['node', '-e', script], input=json.dumps({'router': router, 'headers': code}), text=True, check=True, timeout=15)
        front['Resources']['FreePlan']['Properties']['PlanTier'] = 'PRO'
        with self.assertRaises(AssertionError): check_frontend(front)

    def test_cost_projection_keeps_hobby_limits_and_shared_allowances_visible(self):
        from deploy.serverless.costs import estimate, duration_seconds
        self.assertAlmostEqual(duration_seconds(13000, 9000), 9.04)
        limited = estimate(100000, architecture='A', inference_seconds=10)
        self.assertFalse(limited['hobbyFitsModeledQuota'])
        self.assertIsNone(limited['usableTotal'])
        self.assertEqual(limited['lines']['Frontend hosting fee'], 0)
        gross = estimate(1000, architecture='C', inference_seconds=10)
        unused = estimate(1000, architecture='C', inference_seconds=10, shared_allowances=True)
        self.assertGreater(gross['total'], unused['total'])
        self.assertGreater(unused['lines']['Lambda compute'], 0)  # 864k GB-s exceeds 400k
        self.assertGreater(unused['lines']['S3 requests'], 0)
        self.assertGreater(unused['lines']['Fargate daily'], 0)
        self.assertEqual(unused['lines']['CloudFront internet transfer'], 0)
        self.assertAlmostEqual(estimate(1000, architecture='B', inference_seconds=10)['total'],
                         estimate(1000, architecture='A', inference_seconds=10)['total']+20)

    def test_prefetch_is_bounded_and_does_not_mask_provider_failure(self):
        from deploy.serverless.prefetch import prefetch
        from multihorizon.data import SYMBOLS
        active, peak, lock, called = 0, 0, threading.Lock(), []
        class Provider:
            def candles(self, symbol):
                nonlocal active, peak
                with lock:
                    active += 1; peak = max(peak, active); called.append(symbol)
                try:
                    time.sleep(.02)
                    if symbol == SYMBOLS[0]: raise ValueError('provider_unavailable')
                    return None
                finally:
                    with lock: active -= 1
        result = prefetch(Provider())
        self.assertEqual(set(called), set(SYMBOLS))
        self.assertEqual(result.count(False), 1)
        self.assertLessEqual(peak, 4)
        self.assertGreater(peak, 1)
        with self.assertRaises(ValueError): prefetch(Provider(), ['UNSUPPORTED'])

    def test_parallel_provider_preserves_completed_rows_and_stale_rejection(self):
        import pandas as pd
        from urllib.parse import parse_qs, urlparse
        from test_multihorizon_data import candles
        from multihorizon.live import BinanceMinutes
        from multihorizon.data import SYMBOLS
        from deploy.serverless.prefetch import ConcurrentBinanceMinutes, prefetch
        frame = candles(1537)
        frame['open_time'] //= 1000; frame['close_time'] //= 1000
        raw = frame.values.tolist()
        now = [int(frame.close_time.iloc[-1])+1000]
        def request(url, **_kwargs):
            parameters = parse_qs(urlparse(url).query)
            end = int(parameters.get('endTime', ['9999999999999'])[0])
            values = [row for row in raw if row[0] <= end][-int(parameters['limit'][0]):]
            return io.BytesIO(json.dumps(values).encode())
        serial = BinanceMinutes(request=request, clock=lambda: now[0], history_size=1536)
        parallel = ConcurrentBinanceMinutes(request=request, clock=lambda: now[0], history_size=1536)
        self.assertTrue(all(prefetch(parallel)))
        for symbol in SYMBOLS:
            left, left_time = serial.candles(symbol)
            right, right_time = parallel.candles(symbol)
            pd.testing.assert_frame_equal(left, right)
            self.assertEqual(left_time, right_time)
        now[0] += 90001
        for provider in (serial, parallel):
            with self.assertRaisesRegex(ValueError, 'stale_or_short'):
                provider.candles(SYMBOLS[0])

    def test_parallel_backoffs_never_shorten_a_longer_retry_after(self):
        from deploy.serverless.prefetch import ConcurrentBinanceMinutes
        provider = ConcurrentBinanceMinutes()
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda value: setattr(provider, 'blocked_until', value), [120, 60, 100, 30]))
        self.assertEqual(provider.blocked_until, 120)

    def test_parity_comparison_checks_every_field_and_reports_float_drift(self):
        from deploy.serverless.container_probe import compare
        result = compare({'model': 'selected', 'probability': .2+1e-16}, {'model': 'selected', 'probability': .2})
        self.assertEqual(result['fields'], 2)
        self.assertEqual(result['exactDifferences'], 1)
        self.assertEqual(len(result['floatExamples']), 1)
        for actual in ({'model': 'unselected', 'probability': .2}, {'model': 'selected', 'probability': .2001},
                       {'model': 'selected'}, {'model': 'selected', 'probability': float('nan')}):
            with self.assertRaises(ValueError):
                compare(actual, {'model': 'selected', 'probability': .2})

    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'Serverless IAM checks require PyYAML')
    def test_resolved_iam_matrix_and_conditional_write_enforcement(self):
        import yaml
        from deploy.serverless.check_security import CloudFormationLoader
        from deploy.serverless.policy_matrix import audit, decision, VALUES
        template = yaml.load((Path(__file__).resolve().parents[1]/'deploy/serverless/template.yaml').read_text(), Loader=CloudFormationLoader)
        self.assertGreaterEqual(audit(template)['passed'], 130)
        # A broadened API object permission or removal of the immutable-object
        # condition must break the semantic matrix, not merely a text snapshot.
        import copy
        broken = copy.deepcopy(template)
        rows = broken['Resources']['ApiRole']['Properties']['Policies'][0]['PolicyDocument']['Statement']
        rows.append({'Effect': 'Allow', 'Action': 's3:GetObject', 'Resource': VALUES['Publications.Arn']+'/*'})
        with self.assertRaises(AssertionError):
            audit(broken)
        broken = copy.deepcopy(template)
        broken['Resources']['BucketPolicy']['Properties']['PolicyDocument']['Statement'] = []
        with self.assertRaises(AssertionError):
            audit(broken)

    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'Serverless IAM checks require PyYAML')
    def test_iam_listing_rejects_broadening_and_preserves_object_permissions(self):
        import copy
        import yaml
        from deploy.serverless.check_security import CloudFormationLoader, check
        from deploy.serverless.policy_matrix import audit
        template = yaml.load((Path(__file__).resolve().parents[1]/'deploy/serverless/template.yaml').read_text(), Loader=CloudFormationLoader)
        for role in ('ApiRole', 'MinuteRole'):
            for condition in ({}, {'StringLike': {'s3:prefix': '*'}},
                              {'StringLike': {'s3:prefix': ['publications/*', 'models/*', 'limits/*']}},
                              {'StringEquals': {'s3:prefix': ''}}):
                with self.subTest(role=role, condition=condition):
                    broken = copy.deepcopy(template)
                    row = broken['Resources'][role]['Properties']['Policies'][0]['PolicyDocument']['Statement'][0]
                    row['Condition'] = condition
                    with self.assertRaises(AssertionError): audit(broken)
                    with self.assertRaises(AssertionError): check(broken)
            broken = copy.deepcopy(template)
            rows = broken['Resources'][role]['Properties']['Policies'][0]['PolicyDocument']['Statement']
            rows.append({'Effect': 'Allow', 'Action': ['s3:ListBucket'],
                         'Resource': {'Fn::GetAtt': 'Publications.Arn'}})
            with self.assertRaises(AssertionError): audit(broken)
            with self.assertRaises(AssertionError): check(broken)
            # Putting the prefix condition on object operations breaks reads.
            broken = copy.deepcopy(template)
            rows = broken['Resources'][role]['Properties']['Policies'][0]['PolicyDocument']['Statement']
            rows[1]['Condition'] = rows[0]['Condition']
            with self.assertRaises(AssertionError): audit(broken)

    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'Serverless IAM checks require PyYAML')
    def test_iam_stringlike_supports_lists_missing_keys_and_literal_brackets(self):
        from deploy.serverless.policy_matrix import conditions_match
        condition = {'StringLike': {'s3:prefix': ['limits/public/*', 'models/pin/local/?.json']}}
        for prefix in ('limits/public/', 'limits/public/a/b.json', 'models/pin/local/a.json'):
            self.assertTrue(conditions_match(condition, {'s3:prefix': prefix}))
        for context in ({}, {'s3:prefix': ''}, {'s3:prefix': 'limits/publicity/a'},
                        {'s3:prefix': 'Limits/public/a'}, {'s3:prefix': 'models/pin/local/ab.json'}):
            self.assertFalse(conditions_match(condition, context))
        self.assertTrue(conditions_match({'StringLike': {'s3:prefix': 'key[1]'}}, {'s3:prefix': 'key[1]'}))
        self.assertFalse(conditions_match({'StringLike': {'s3:prefix': 'key[1]'}}, {'s3:prefix': 'key1'}))
        with self.assertRaisesRegex(ValueError, 'unsupported_iam_condition'):
            conditions_match({'StringLikeIfExists': {'s3:prefix': '*'}}, {})

    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'Serverless IAM checks require PyYAML')
    def test_listing_page_limit_is_enforced_without_changing_object_operations(self):
        import copy
        import yaml
        from deploy.serverless.check_security import CloudFormationLoader, check
        from deploy.serverless.policy_matrix import audit, conditions_match
        template = yaml.load((Path(__file__).resolve().parents[1]/'deploy/serverless/template.yaml').read_text(), Loader=CloudFormationLoader)
        condition = {'NumericEquals': {'s3:max-keys': 1}}
        for value in (1, '1', '1.0'):
            self.assertTrue(conditions_match(condition, {'s3:max-keys': value}))
        for context in ({}, *({'s3:max-keys': value} for value in
                             (None, True, 0, 2, 1000, 'invalid', 'NaN', 'Infinity'))):
            self.assertFalse(conditions_match(condition, context))
        for role in ('ApiRole', 'MinuteRole'):
            for replacement in (None, {'s3:max-keys': 1000}):
                with self.subTest(role=role, replacement=replacement):
                    broken = copy.deepcopy(template)
                    condition = broken['Resources'][role]['Properties']['Policies'][0]['PolicyDocument']['Statement'][0]['Condition']
                    if replacement is None:
                        del condition['NumericEquals']
                    else:
                        condition['NumericEquals'] = replacement
                    with self.assertRaises(AssertionError): audit(broken)
                    with self.assertRaises(AssertionError): check(broken)
            # Every separately granted object action is needed. Deleting any
            # one must fail the semantic matrix, even when listing still works.
            rows = template['Resources'][role]['Properties']['Policies'][0]['PolicyDocument']['Statement']
            for index, row in enumerate(rows):
                actions = row['Action'] if isinstance(row['Action'], list) else [row['Action']]
                for action in (a for a in actions if a in ('s3:GetObject', 's3:PutObject')):
                    with self.subTest(role=role, index=index, action=action):
                        broken = copy.deepcopy(template)
                        changed = broken['Resources'][role]['Properties']['Policies'][0]['PolicyDocument']['Statement']
                        remaining = [a for a in actions if a != action]
                        if remaining:
                            changed[index]['Action'] = remaining
                        else:
                            del changed[index]
                        with self.assertRaises(AssertionError): audit(broken)

    def test_failed_newer_slot_cannot_be_replaced_by_an_older_event(self):
        for release in (True, False):
            objects = MemoryObjects()
            now = [100]
            newer = Job(objects, 'daily', '2026-12-04T01:00:00Z', 10, lambda: now[0])
            self.assertTrue(newer.acquire())
            if release:
                newer.release()
            now[0] = 111
            older = Job(objects, 'daily', '2026-12-04T00:59:00Z', 10, lambda: now[0])
            self.assertFalse(older.acquire())
            retry = Job(objects, 'daily', '2026-12-04T01:00:00Z', 10, lambda: now[0])
            self.assertTrue(retry.acquire())
            retry.commit({'recovered': True})

    def test_expired_owner_cannot_publish_even_without_a_takeover(self):
        objects, clock = MemoryObjects(), [100]
        job = Job(objects, 'minute', '001', 10, lambda: clock[0])
        self.assertTrue(job.acquire())
        clock[0] = 110
        with self.assertRaisesRegex(ValueError, 'lease_expired'):
            job.commit({'expired': True})

    def test_both_minute_formats_are_atomic_through_interruption_and_recovery(self):
        for failure in ('forecasts-v2.json', 'objective-forecasts.json', 'current.json'):
            objects = MemoryObjects()
            original = Job(objects, 'minute', '001', 85, lambda: 100)
            self.assertTrue(original.acquire())
            def values(label):
                return [{'version': 'forecast-publication-v2', 'tag': label},
                        {'version': 'objective-publication-v3', 'tag': label}]
            runtime.publish_minute(original, values('original'), 'a'*64)
            old_generation = json.loads(objects.get(original.key)[0])['generation']
            interrupted = Job(objects, 'minute', '002', 85, lambda: 101)
            self.assertTrue(interrupted.acquire())
            put = objects.put
            def fail(key, raw, etag=None):
                self.assertEqual(json.loads(objects.get(original.key)[0])['generation'], old_generation)
                if key.endswith(failure):
                    raise OSError('simulated_interruption')
                return put(key, raw, etag)
            with patch.object(objects, 'put', side_effect=fail):
                with self.assertRaises(OSError):
                    runtime.publish_minute(interrupted, values('incomplete'), 'a'*64)
            interrupted.release()
            self.assertEqual(json.loads(objects.get(original.key)[0])['generation'], old_generation)
            recovered = Job(objects, 'minute', '002', 85, lambda: 102)
            self.assertTrue(recovered.acquire())
            runtime.publish_minute(recovered, values('recovered'), 'a'*64)
            generation = json.loads(objects.get(original.key)[0])['generation']
            self.assertEqual(set(generation['publications']), {'forecasts-v2', 'objective-forecasts'})
            for ref in generation['publications'].values():
                raw = objects.get(ref['key'])[0]
                self.assertEqual(sha(raw), ref['sha256'])
                self.assertEqual(envelope(raw)['tag'], 'recovered')

    def test_incomplete_minute_cycle_cannot_replace_a_complete_generation(self):
        objects = MemoryObjects()
        job = Job(objects, 'minute', '001', 85, lambda: 100)
        self.assertTrue(job.acquire())
        with self.assertRaisesRegex(ValueError, 'both_minute'):
            runtime.publish_minute(job, [{'version': 'forecast-publication-v2'}], 'a'*64)
        self.assertNotIn('generation', json.loads(objects.get(job.key)[0]))

    def test_daily_state_rejects_foreign_key_damage_and_unselected_models(self):
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp)/'state.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript('CREATE TABLE models (id TEXT); CREATE TABLE parents (id INTEGER PRIMARY KEY);'
                                     'CREATE TABLE children (parent INTEGER REFERENCES parents(id)); PRAGMA user_version=1;')
            connection.executemany('INSERT INTO models VALUES (?)', [(str(i),) for i in range(8)])
            connection.commit()
            expected = [{'id': str(i)} for i in range(8)]
            with patch.object(runtime, 'daily_models', return_value=expected):
                runtime.verify_daily_state(database, expected)
                connection.execute("INSERT INTO models VALUES ('unselected')"); connection.commit()
                with self.assertRaisesRegex(ValueError, 'unselected_daily'):
                    runtime.verify_daily_state(database, expected)
                connection.execute("DELETE FROM models WHERE id='unselected'")
                connection.execute('INSERT INTO children VALUES (999)'); connection.commit()
                with self.assertRaisesRegex(ValueError, 'foreign_key'):
                    runtime.verify_daily_state(database, expected)
            connection.close()

    def test_allowlisted_image_sources_import_without_host_checkout_fallback(self):
        repository = Path(__file__).resolve().parents[1]
        dockerfile = (repository/'deploy/serverless/Dockerfile').read_text()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for line in dockerfile.splitlines():
                if not line.startswith('COPY '):
                    continue
                parts = line.split()[1:]
                for source in parts[:-1]:
                    destination = root/parts[-1]
                    target = destination/Path(source).name if parts[-1].endswith('/') else destination
                    self.assertTrue(target.resolve().is_relative_to(root.resolve()))
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(repository/source, target)
            program = f"import sys; sys.path[:0] = [{str(root)!r}, {str(root/'ml')!r}]; " \
                      "from deploy.serverless.runtime import lambda_handler, daily; " \
                      "from pipeline import run; from common import load_config; " \
                      "from anomaly_reviews import load_policy; load_policy(); " \
                      "assert len(load_config()['symbols']) == 8"
            result = subprocess.run([sys.executable, '-I', '-c', program], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_scheduled_job_concurrency_duplicates_and_out_of_order_events(self):
        objects = MemoryObjects()
        jobs = [Job(objects, 'minute', '2026-12-04T10:00:00Z', 85, lambda: 100) for _ in range(16)]
        with ThreadPoolExecutor(16) as pool:
            acquired = list(pool.map(lambda job: job.acquire(), jobs))
        self.assertEqual(sum(acquired), 1)
        winner = jobs[acquired.index(True)]
        winner.commit({'value': 'complete'})
        self.assertFalse(Job(objects, 'minute', '2026-12-04T10:00:00Z', 85, lambda: 200).acquire())
        self.assertFalse(Job(objects, 'minute', '2026-12-04T09:59:00Z', 85, lambda: 200).acquire())

    def test_lease_takeover_fences_old_writers_and_atomic_generation_survives_failure(self):
        objects = MemoryObjects()
        first = Job(objects, 'minute', '001', 85, lambda: 100)
        self.assertTrue(first.acquire())
        first.commit({'old': True})
        stale = Job(objects, 'minute', '002', 85, lambda: 200)
        self.assertTrue(stale.acquire())
        # A reader still sees the old complete generation while the writer runs.
        self.assertEqual(json.loads(objects.get(stale.key)[0])['generation'], {'old': True})
        current = Job(objects, 'minute', '003', 85, lambda: 300)
        self.assertTrue(current.acquire())
        with self.assertRaisesRegex(ValueError, 'fence_lost'):
            stale.commit({'torn': True})
        stale.release()  # Must not release the new owner's lease.
        current.commit({'new': True})
        self.assertEqual(json.loads(objects.get(current.key)[0])['generation'], {'new': True})

    def test_failure_release_allows_retry_and_no_partial_publication(self):
        objects = MemoryObjects()
        job = Job(objects, 'daily', '001', 1560, lambda: 100)
        self.assertTrue(job.acquire())
        blob = job.immutable('predictions.json', b'valid-but-not-published')
        self.assertIn(blob['key'], objects.data)
        job.release()
        self.assertNotIn('generation', json.loads(objects.get(job.key)[0]))
        self.assertTrue(Job(objects, 'daily', '001', 1560, lambda: 101).acquire())

    @unittest.skipUnless(importlib.util.find_spec('boto3'), 'Run serverless CI dependencies for SDK tests')
    def test_sdk_contract_uses_conditional_writes_and_bounded_reads(self):
        import boto3
        from botocore.stub import Stubber
        client = boto3.client('s3', region_name='eu-north-1', aws_access_key_id='test', aws_secret_access_key='test')
        objects = Objects(client, 'isolated-test-bucket')
        with Stubber(client) as stub:
            stub.add_response('put_object', {'ETag': 'new'}, {'Bucket': 'isolated-test-bucket',
                'Key': 'state.json', 'Body': b'{}', 'ContentType': 'application/json', 'IfNoneMatch': '*'})
            self.assertEqual(objects.put('state.json', b'{}'), 'new')
            stub.add_client_error('put_object', 'PreconditionFailed', http_status_code=412,
                expected_params={'Bucket': 'isolated-test-bucket', 'Key': 'state.json', 'Body': b'{}',
                                 'ContentType': 'application/json', 'IfMatch': 'old'})
            self.assertIsNone(objects.put('state.json', b'{}', 'old'))
            stub.add_response('get_object', {'Body': io.BytesIO(b'{}'), 'ContentLength': 2, 'ETag': 'new'},
                              {'Bucket': 'isolated-test-bucket', 'Key': 'state.json'})
            with self.assertRaisesRegex(ValueError, 'too_large'):
                objects.get('state.json', 1)
            stub.assert_no_pending_responses()

    @unittest.skipUnless(importlib.util.find_spec('boto3'), 'Run serverless CI dependencies for SDK tests')
    def test_prefix_scoped_missing_reads_probe_exact_key_and_fail_closed(self):
        import boto3
        from botocore.exceptions import ClientError
        from botocore.stub import Stubber
        client = boto3.client('s3', region_name='eu-north-1', aws_access_key_id='test', aws_secret_access_key='test')
        objects = Objects(client, 'isolated-test-bucket')
        key = 'publications/minute/current.json'
        get = {'Bucket': objects.bucket, 'Key': key}
        probe = {'Bucket': objects.bucket, 'Prefix': key, 'MaxKeys': 1}
        with Stubber(client) as stub:
            stub.add_client_error('get_object', 'NoSuchKey', http_status_code=404, expected_params=get)
            self.assertIsNone(objects.get(key))
            # Empty and lexical next-key results both prove the exact key absent.
            for response in ({'KeyCount': 0}, {'KeyCount': 1, 'Contents': [{'Key': key+'.backup'}]}):
                stub.add_client_error('get_object', 'AccessDenied', http_status_code=403, expected_params=get)
                stub.add_response('list_objects_v2', response, probe)
                self.assertIsNone(objects.get(key))
            # Existing-but-unreadable, invalid/incomplete lists and list denial
            # cannot become an empty lease/publication or permit a counter reset.
            for response in ({'KeyCount': 1, 'Contents': [{'Key': key}]},
                             {'KeyCount': 0, 'IsTruncated': True}, {},
                             {'KeyCount': 1, 'Contents': [{'Key': 'outside/prefix'}]}):
                stub.add_client_error('get_object', 'AccessDenied', http_status_code=403, expected_params=get)
                stub.add_response('list_objects_v2', response, probe)
                with self.assertRaises(ClientError): objects.get(key)
            for code, status in [('AccessDenied', 403), ('SlowDown', 503)]:
                stub.add_client_error('get_object', 'AccessDenied', http_status_code=403, expected_params=get)
                stub.add_client_error('list_objects_v2', code, http_status_code=status, expected_params=probe)
                with self.assertRaises(ClientError): objects.get(key)
            stub.add_client_error('get_object', 'SlowDown', http_status_code=503, expected_params=get)
            with self.assertRaises(ClientError): objects.get(key)
            stub.assert_no_pending_responses()

    def test_pack_prunes_only_new_copy_and_never_changes_source_or_selects(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            database = root/'source.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript("CREATE TABLE models(id TEXT,status TEXT); CREATE TABLE predictions(model_id TEXT);"
                "CREATE TABLE performance(model_id TEXT); INSERT INTO models VALUES ('selected','active'),('candidate','candidate');"
                "INSERT INTO predictions VALUES ('selected'),('candidate'); INSERT INTO performance VALUES ('candidate');")
            connection.close()
            before = database.read_bytes()
            with patch('deploy.serverless.pack.selected_files', return_value=[]), patch('deploy.serverless.pack.daily_models', return_value=[{'id': 'selected', 'algorithm': 'ridge'}]):
                result = pack(root/'new-bundle', database, root/'local')
            self.assertEqual(database.read_bytes(), before)
            self.assertEqual(len(result['modelManifestSha256']), 64)
            clone = sqlite3.connect(root/'new-bundle/daily-state.sqlite3')
            try:
                self.assertEqual(clone.execute('SELECT * FROM models').fetchall(), [('selected', 'active')])
                self.assertEqual(clone.execute('SELECT * FROM predictions').fetchall(), [('selected',)])
            finally:
                clone.close()
            with self.assertRaises(FileExistsError):
                pack(root/'new-bundle', database, root/'local')

    def test_materialization_rejects_tampered_manifest_and_paths(self):
        objects = MemoryObjects()
        with tempfile.TemporaryDirectory() as temp:
            raw = encode({'version': 'serverless-models-v1', 'policy': runtime.POLICY,
                          'files': {'../escape': 'a'*64}, 'dailyModels': []})
            value = sha(raw)
            objects.put(f'models/{value}/manifest.json', raw)
            with patch.dict('os.environ', {'MODEL_MANIFEST_SHA256': value}):
                with self.assertRaisesRegex(ValueError, 'manifest_path'):
                    runtime.materialize(objects, Path(temp))
                objects.data[f'models/{value}/manifest.json'] = b'changed', '2'
                with self.assertRaisesRegex(ValueError, 'manifest_checksum'):
                    runtime.materialize(objects, Path(temp))

    def test_stale_and_future_scheduler_events_are_rejected(self):
        with patch('deploy.serverless.runtime.time.time', return_value=1796378400):
            self.assertEqual(runtime.scheduled_slot('2026-12-04T10:00:00Z', 60), '2026-12-04T10:00:00Z')
            for value in ('2026-12-04T09:58:59Z', '2026-12-04T10:00:01Z', '2026-12-04T10:00:00'):
                with self.assertRaises(ValueError):
                    runtime.scheduled_slot(value, 60)

    def test_publication_checksum_and_inference_are_not_training_entrypoints(self):
        payload = '{"generatedAt":"test"}'
        self.assertEqual(envelope(encode({'payload': payload, 'sha256': sha(payload.encode())})), {'generatedAt': 'test'})
        with self.assertRaises(ValueError):
            envelope(encode({'payload': payload+' ', 'sha256': sha(payload.encode())}))
        dockerfile = (Path(__file__).resolve().parents[1]/'deploy/serverless/Dockerfile').read_text()
        self.assertNotIn('train.py', dockerfile)
        self.assertNotIn('ml/artifacts', dockerfile)


if __name__ == '__main__':
    unittest.main()
