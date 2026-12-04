"""Hard wall-clock bound on the entire task, including transfers and inference."""
import json
import os
import subprocess
import sys
import time

if __name__ == '__main__':
    if sys.argv[1:] == ['--child']:
        from deploy.serverless.runtime import daily
        print(json.dumps(daily(os.environ['SCHEDULED_AT'])))
    else:
        import resource
        started = time.perf_counter()
        try:
            result = subprocess.run([sys.executable, '-m', 'deploy.serverless.daily_task', '--child'], timeout=1500)
            print(json.dumps({'event': 'daily_task_finished', 'exitCode': result.returncode,
                'elapsedMs': (time.perf_counter()-started)*1000,
                'processPeakRssMiB': resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024}))
            raise SystemExit(result.returncode)
        except subprocess.TimeoutExpired:
            print(json.dumps({'event': 'daily_timeout', 'timeoutSeconds': 1500}))
            raise SystemExit(1)
