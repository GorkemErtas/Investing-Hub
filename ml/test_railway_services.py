"""Real private HTTP, local registry validation and first-import tests on disposable data."""
import json
import sys
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.railway.ml_service import Server, handler
from deploy.railway.publications import Publications
from deploy.railway.import_bundle import install
from deploy.ec2.artifacts import verify_bundle, checksum, POLICY
from deploy.ec2 import runtime as ec2
from common import SYMBOLS, digest, canonical
from store import Store
from selection import PIPELINE_VERSION
from publication import export_predictions
from multihorizon.data import save_json, digest as object_digest
from multihorizon.features import HORIZONS
from multihorizon.live import unavailable, iso
from multihorizon.objective_live import empty_bundle
from json_store import atomic_json
from job_lock import job_lock, JobBusy
from test_railway_runtime import temporary_directory
from test_multihorizon_live import FakeRegistry

NOW = 1796985001000
TOKEN = 'synthetic-test-token-123456789012345'


def seed(directory, now=NOW):
    """Tiny numeric test fixtures; no training or real production artifact access."""
    local = directory/'local'
    local.mkdir()
    store = Store(directory/'lifecycle.sqlite3')
    try:
        for symbol in SYMBOLS:
            meta = canonical({'pipeline_version': PIPELINE_VERSION, 'algorithm': 'ridge'})
            store.db.execute('INSERT INTO models VALUES(?,?,?,?,?,?)',
                             (symbol+'-test', symbol, 'active', meta, '{}', digest(b'{}')))
        export_predictions(store, directory/'lifecycle.sqlite3', directory/'predictions.json', now)
    finally:
        store.close()
    entries = [{'symbol': s, 'horizon': h, 'status': 'unavailable', 'reason': 'test_only'} for s in SYMBOLS for h in HORIZONS]
    item, model = FakeRegistry().get('BTCUSDT', '1m')
    item['evaluationMetrics'] = {'validationReturnRmse': .001, 'holdoutReturnRmse': .002,
        'baselineHoldoutReturnRmse': .003, 'holdoutDirectionalAccuracy': .51}
    save_json(local/'ridge.json', model)
    entries[0].update(item, artifact='ridge.json', artifactSha256=checksum(local/'ridge.json'))
    payload = {'version': 'forecast-registry-v2', 'selectionPolicy': POLICY, 'entries': entries}
    save_json(local/'prices.json', {'payload': payload, 'sha256': object_digest(payload)})
    payload = {'version': 'objective-registry-v1', 'selectionPolicy': POLICY,
               'entries': [{'symbol': s, 'horizon': h, 'objectives': {o: {'status': 'unavailable', 'reason': 'test_only'}
                           for o in ('direction', 'volatility')}} for s in SYMBOLS for h in HORIZONS]}
    save_json(local/'objectives.json', {'payload': payload, 'sha256': object_digest(payload)})
    save_json(local/'selection.json', {'policy': POLICY, 'selectionUsesHoldout': False,
              'prices': [{'symbol': 'BTCUSDT', 'horizon': '1m', 'artifactSha256': entries[0]['artifactSha256']}], 'objectives': []})
    files = ['lifecycle.sqlite3', 'local/prices.json', 'local/objectives.json', 'local/selection.json', 'local/ridge.json']
    manifest = {'version': 'ec2-demo-bundle-v1', 'policy': POLICY, 'requiresTorch': False,
                'dailyModels': [{'symbol': s, 'id': s+'-test', 'checksum': digest(b'{}'), 'algorithm': 'ridge'} for s in SYMBOLS],
                'files': {name: checksum(directory/name) for name in files}}
    save_json(directory/'bundle.json', manifest)
    price = {'version': 'forecast-publication-v2', 'generatedAt': iso(now),
             'forecasts': [unavailable(s, h, now, 'test_only') for s in SYMBOLS for h in HORIZONS]}
    source = now//60000*60000-1
    price['forecasts'][0].update(status='experimental', stale=False, reason='test_fixture_only', referencePrice=100.,
        predictedPrice=100., predictedLogReturn=0., marketUpdatedAt=iso(now), sourceCandleTime=iso(source),
        targetTime=iso(source+60000), **{k: item[k] for k in ('modelVersion', 'algorithm', 'featureSchema', 'datasetFingerprint', 'evaluationMetrics')})
    atomic_json(directory/'forecasts-v2.json', price)
    atomic_json(directory/'objective-forecasts.json', {'version': 'objective-publication-v3', 'generatedAt': iso(now),
                'forecasts': [empty_bundle(s, h, now, 'test_only') for s in SYMBOLS for h in HORIZONS]})
    return price


class RailwayServicesTests(unittest.TestCase):
    def test_real_http_requires_auth_and_does_not_expose_files(self):
        with temporary_directory() as directory:
            seed(directory)
            server = Server(('127.0.0.1', 0), handler(Publications(directory), TOKEN))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = 'http://127.0.0.1:'+str(server.server_port)
            def get(path, token=TOKEN):
                return urlopen(Request(url+path, headers={'Authorization': 'Bearer '+token}), timeout=3)
            try:
                with get('/health', '') as response:
                    self.assertEqual(response.status, 200)
                for name in ('daily', 'prices', 'objectives'):
                    with get('/internal/publications/'+name) as response:
                        envelope = json.load(response)
                        self.assertEqual(digest(envelope['payload'].encode()), envelope['sha256'])
                for path, token, status in [('/internal/publications/daily', 'wrong', 401),
                        ('/internal/publications/../../bundle.json', TOKEN, 404), ('/data/ml/lifecycle.sqlite3', TOKEN, 404)]:
                    with self.assertRaises(HTTPError) as error:
                        get(path, token)
                    self.assertEqual(error.exception.code, status)
                (directory/'forecasts-v2.json').write_text('invalid')
                with self.assertRaises(HTTPError) as error:
                    get('/internal/publications/prices')
                self.assertEqual(error.exception.code, 503)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

    def test_invalid_publications_and_artifacts_fail_even_after_cached_success(self):
        for failure in ('checksum', 'coverage', 'identity', 'price', 'artifact', 'db', 'unavailable-values'):
            with self.subTest(failure=failure), temporary_directory() as directory:
                report = seed(directory)
                reader = Publications(directory)
                reader.read('daily'); reader.read('prices'); reader.read('objectives')
                if failure == 'artifact':
                    (directory/'local/ridge.json').write_text('{}')
                elif failure == 'db':
                    with (directory/'lifecycle.sqlite3').open('ab') as stream:
                        stream.write(b'tampered')
                    with self.assertRaises(ValueError):
                        reader.read('daily')
                    continue
                elif failure == 'checksum':
                    (directory/'forecasts-v2.json').write_text('{"payload":"{}","sha256":"bad"}')
                else:
                    if failure == 'coverage': report['forecasts'].pop()
                    if failure == 'identity': report['forecasts'][0]['modelVersion'] = 'wrong'
                    if failure == 'price': report['forecasts'][0]['predictedPrice'] = 999
                    if failure == 'unavailable-values': report['forecasts'][1]['predictedPrice'] = 100
                    atomic_json(directory/'forecasts-v2.json', report)
                with self.assertRaises((ValueError, KeyError)):
                    reader.read('prices')

    def test_import_preserves_models_and_sqlite_without_old_publications_or_overwrites(self):
        with temporary_directory() as directory:
            source, target = directory/'source', directory/'target'
            source.mkdir(); seed(source)
            expected = verify_bundle(source, transferred=True)
            self.assertEqual(install(source, target)['dailyModels'], expected['dailyModels'])
            self.assertEqual(checksum(source/'lifecycle.sqlite3'), checksum(target/'lifecycle.sqlite3'))
            self.assertFalse((target/'predictions.json').exists())
            verify_bundle(target, transferred=True)
            with self.assertRaisesRegex(ValueError, 'target_must_be_empty'):
                install(source, target)
            with job_lock(target/'ec2-service'), self.assertRaises(JobBusy):
                install(source, target)

    def test_reuses_bundle_validation_across_publications_but_rechecks_disk_changes(self):
        with temporary_directory() as directory:
            report = seed(directory)
            reader = Publications(directory)
            with patch('deploy.railway.publications.verify_bundle', wraps=verify_bundle) as verify:
                reader.read('prices')
                report['generatedAt'] = iso(NOW+1)
                atomic_json(directory/'forecasts-v2.json', report)
                reader.read('prices')
                self.assertEqual(verify.call_count, 1)
                (directory/'local/ridge.json').write_text('{}')
                with self.assertRaises(ValueError):
                    reader.read('prices')
                self.assertEqual(verify.call_count, 2)

    def test_active_objective_must_match_registry_and_probability_contract(self):
        from multihorizon.objective_features import OBJECTIVE_FEATURE_VERSION
        with temporary_directory() as directory:
            seed(directory)
            local = directory/'local'
            artifact = {'schema': OBJECTIVE_FEATURE_VERSION, 'objective': 'direction', 'algorithm': 'logistic',
                'features': ['x'], 'classes': 3, 'temperature': 1., 'mean': [0], 'scale': [1],
                'coef': [[0], [0], [0]], 'bias': [0, 0, 0]}
            save_json(local/'direction.json', artifact)
            identity = {'status': 'experimental', 'reason': 'test_only', 'modelVersion': 'test-direction',
                        'algorithm': 'logistic', 'evaluation': None}
            envelope = json.loads((local/'objectives.json').read_bytes())
            envelope['payload']['entries'][0]['objectives']['direction'] = {
                **identity, 'artifact': 'direction.json', 'artifactSha256': checksum(local/'direction.json')}
            envelope['sha256'] = object_digest(envelope['payload'])
            save_json(local/'objectives.json', envelope)
            selection = json.loads((local/'selection.json').read_bytes())
            selection['objectives'] = [{'symbol': 'BTCUSDT', 'horizon': '1m', 'objective': 'direction',
                                        'artifactSha256': checksum(local/'direction.json')}]
            save_json(local/'selection.json', selection)
            manifest = json.loads((directory/'bundle.json').read_bytes())
            manifest['files']['local/direction.json'] = checksum(local/'direction.json')
            for name in ('local/objectives.json', 'local/selection.json'):
                manifest['files'][name] = checksum(directory/name)
            save_json(directory/'bundle.json', manifest)
            publication = json.loads(json.loads((directory/'objective-forecasts.json').read_bytes())['payload'])
            row = publication['forecasts'][0]
            source = NOW//60000*60000-1
            row.update(sourceCandleTime=iso(source), targetTime=iso(source+60000), expiresAt=iso(source+60000), marketUpdatedAt=iso(NOW))
            row['direction'] = {**identity, 'generatedAt': iso(NOW), 'direction': 'up',
                'probabilities': {'down': .1, 'neutral': .2, 'up': .7}, 'calibrated': True}
            atomic_json(directory/'objective-forecasts.json', publication)
            reader = Publications(directory)
            reader.read('objectives')
            row['direction']['modelVersion'] = 'different'
            atomic_json(directory/'objective-forecasts.json', publication)
            with self.assertRaisesRegex(ValueError, 'selected_model_mismatch'):
                reader.read('objectives')
            row['direction']['modelVersion'] = identity['modelVersion']
            row['direction']['probabilities']['up'] = -1
            atomic_json(directory/'objective-forecasts.json', publication)
            with self.assertRaisesRegex(ValueError, 'invalid_direction'):
                reader.read('objectives')

    def test_unseeded_maintenance_scheduler_does_not_launch_jobs(self):
        with temporary_directory() as directory:
            stop = threading.Event()
            def finish(_): stop.set()
            with patch.object(stop, 'wait', side_effect=finish), patch.object(ec2.subprocess, 'Popen') as launch:
                self.assertEqual(ec2.supervise(directory, stop=stop, allow_unseeded=True), 0)
            launch.assert_not_called()
            self.assertTrue(ec2.healthy(directory))


if __name__ == '__main__':
    unittest.main()
