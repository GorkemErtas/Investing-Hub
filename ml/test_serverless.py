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
