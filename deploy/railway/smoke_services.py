"""Linux CI smoke test of the three built images; only disposable synthetic data."""
import ast
import json
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
TOKEN = 'disposable-container-test-token-1234567890'


def docker(*args, **kwargs):
    return subprocess.run(['docker', *args], check=True, capture_output=True, text=True, timeout=120, **kwargs).stdout.strip()


def fixture():
    # Reuse the exact registry/SQLite fixtures exercised by Python unit tests.
    def source(path, name):
        code = (ROOT/path).read_text(encoding='utf-8')
        return ast.get_source_segment(code, next(n for n in ast.parse(code).body if getattr(n, 'name', '') == name))
    return '''
import os, sys, time
from pathlib import Path
sys.path[:0] = ['/app', '/app/ml']
from common import SYMBOLS, digest, canonical
from store import Store
from selection import PIPELINE_VERSION
from publication import export_predictions
from deploy.ec2.artifacts import checksum, POLICY
from multihorizon.data import save_json, digest as object_digest
from multihorizon.features import HORIZONS, FEATURES, FEATURE_VERSION
from multihorizon.live import unavailable, iso
from multihorizon.objective_live import empty_bundle
from json_store import atomic_json
NOW = int(time.time()*1000)
''' + source(Path('ml/test_multihorizon_live.py'), 'FakeRegistry') + '\n' + source(Path('ml/test_railway_services.py'), 'seed') + '\nseed(Path(os.environ.get("ML_DATA_DIR", "/data/ml")), NOW)\n'


def main():
    name = 'ih-split-'+uuid4().hex[:10]
    frontend, backend, ml, volume = [name+'-'+suffix for suffix in ('web', 'api', 'ml', 'data')]
    try:
        docker('network', 'create', name)
        docker('volume', 'create', volume)
        # Only this fresh disposable volume is used; no production directories.
        docker('run', '--rm', '--mount', f'source={volume},target=/data', '--entrypoint', 'python',
               'investing-hub-ml:test', '-c', "from pathlib import Path; p=Path('/data/test-other'); p.mkdir(mode=0o700); (p/'marker').write_text('untouched'); Path('/data/test-link').symlink_to(p)")
        for invalid in ('/tmp/unsafe', '/data', '/data/test-link', '/data/test-runtime/../test-other'):
            result = subprocess.run(['docker', 'run', '--rm', '--mount', f'source={volume},target=/data',
                                     '-e', 'ML_DATA_DIR='+invalid, 'investing-hub-ml:test', 'true'],
                                    capture_output=True, text=True, timeout=30)
            assert result.returncode != 0, 'entrypoint accepted an unsafe data directory'
        docker('run', '-d', '--name', ml, '--network', name, '--network-alias', 'ml',
               '--mount', f'source={volume},target=/data', '-e', 'PORT=8124',
               '-e', 'ML_DATA_DIR=/data/test-runtime',
               '-e', 'ML_INTERNAL_TOKEN='+TOKEN, 'investing-hub-ml:test')
        docker('run', '-d', '--name', backend, '--network', name, '--network-alias', 'backend',
               '-e', 'ML_INTERNAL_URL=http://ml:8124', '-e', 'ML_INTERNAL_TOKEN='+TOKEN,
               '-e', 'CORS_ORIGINS=http://localhost', 'investing-hub-backend:test')
        docker('run', '-d', '--name', frontend, '--network', name,
               '-e', 'PORT=8123', '-e', 'BACKEND_HOST=backend', '-e', 'BACKEND_PORT=5000',
               '-p', '127.0.0.1::8123', 'investing-hub-frontend:test')
        port = json.loads(docker('inspect', frontend))[0]['NetworkSettings']['Ports']['8123/tcp'][0]['HostPort']
        origin = 'http://127.0.0.1:'+port
        def get(path):
            with urlopen(origin+path, timeout=5) as response:
                return response.status, response.read().decode(), response.headers
        for _ in range(60):
            try:
                if get('/api/health')[0] == 200: break
            except (URLError, OSError): pass
            time.sleep(1)
        else: raise AssertionError('split stack did not start')
        docker('exec', ml, 'python', '-c', "from pathlib import Path; import stat,urllib.request; assert urllib.request.urlopen('http://127.0.0.1:8124/health',timeout=3).status==200; p=Path('/data/test-runtime'); assert (p/'ec2-heartbeat').is_file(); assert p.stat().st_uid==10001 and stat.S_IMODE(p.stat().st_mode)==0o750; assert not Path('/data/ml').exists(); other=Path('/data/test-other'); assert other.stat().st_uid==0 and stat.S_IMODE(other.stat().st_mode)==0o700; assert (other/'marker').read_text()=='untouched'")
        for route in ('/', '/predictions', '/portfolio'):
            status, body, headers = get(route)
            assert status == 200 and '<html' in body
            assert headers['Content-Security-Policy']
        for route in ('/assets/missing.js', '/missing.js', '/.env', '/api/missing'):
            try: get(route)
            except HTTPError as error: assert error.code == 404
            else: raise AssertionError('missing resource was hidden by SPA fallback')
        for container in (frontend, backend):
            assert not json.loads(docker('inspect', container))[0]['Mounts'], 'only ML may mount the volume'
        for container in (backend, ml):
            assert not json.loads(docker('inspect', container))[0]['HostConfig']['PortBindings'], 'private service published a port'
        docker('exec', backend, 'node', '-e', "for(const name of ['@aws-sdk/client-s3','serverless-http']){try{require.resolve(name);process.exit(1)}catch(error){if(error.code!=='MODULE_NOT_FOUND')throw error}}")
        assert json.loads(get('/api/predictions/BTCUSDT')[1])['status'] == 'unavailable'
        if time.time() % 60 > 53:
            time.sleep(61-time.time() % 60)
        docker('exec', '-i', '--user', '10001:10001', ml, 'python', '-', input=fixture())
        time.sleep(1.1)  # bounded backend failure backoff
        assert json.loads(get('/api/v2/forecasts/BTCUSDT?horizon=15m')[1])['status'] == 'unavailable'
        price = json.loads(get('/api/v2/forecasts/BTCUSDT?horizon=1m')[1])
        assert price['status'] == 'experimental' and price['predictedPrice'] == 100
        docker('exec', ml, 'python', '-c', "import importlib.util; assert importlib.util.find_spec('torch') is None")
        docker('exec', backend, 'node', '-e', "fetch('http://ml:8124/internal/publications/prices').then(r=>{if(r.status!==401)process.exit(1)})")
        docker('exec', '--user', '10001:10001', ml, 'python', '-c', "import os; from pathlib import Path; (Path(os.environ['ML_DATA_DIR'])/'local/ridge.json').write_text('{}')")
        assert json.loads(get('/api/v2/forecasts/BTCUSDT?horizon=1m')[1])['status'] == 'unavailable'
        docker('stop', '--time', '20', ml)
        assert json.loads(docker('inspect', ml))[0]['State']['ExitCode'] == 0
        assert get('/api/health')[0] == 200
        assert json.loads(get('/api/v3/forecasts/BTCUSDT?horizon=1m')[1])['direction']['status'] == 'unavailable'
        docker('restart', '--time', '20', backend)
        # A restarted container may receive a new address. Allow the configured
        # ten-second resolver TTL plus startup, with a bounded recovery deadline.
        deadline = time.monotonic()+40
        while time.monotonic() < deadline:
            try:
                if get('/api/health')[0] == 200:
                    break
            except (URLError, OSError):
                pass
            time.sleep(1)
        else:
            raise AssertionError('Nginx failed to resolve an independent backend restart')
        docker('stop', '--time', '20', backend, frontend)
        for container in (backend, frontend):
            assert json.loads(docker('inspect', container))[0]['State']['ExitCode'] == 0
        print('Three-service routing, auth, registry integrity, unavailable ML, isolation and shutdown passed.')
    except Exception:
        for container in (frontend, backend, ml):
            subprocess.run(['docker', 'logs', container], check=False)
        raise
    finally:
        for container in (frontend, backend, ml):
            subprocess.run(['docker', 'rm', '-f', container], capture_output=True, check=False)
        subprocess.run(['docker', 'volume', 'rm', volume], capture_output=True, check=False)
        subprocess.run(['docker', 'network', 'rm', name], capture_output=True, check=False)


if __name__ == '__main__':
    main()
