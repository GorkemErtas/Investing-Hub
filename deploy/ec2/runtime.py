"""One small scheduler; finite minute and daily inference jobs never overlap."""
import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'ml'))
# Retain the existing UTC schedule, atomic state and bounded retry semantics.
from deploy.railway.runtime import load_state, save_state, should_run, slot, log
from job_lock import job_lock
from deploy.ec2.artifacts import verify_bundle

DATA = Path('/data/ml')
DAILY_TIMEOUT = 25*60
MINUTE_TIMEOUT = 90


def command(kind, data):
    if kind == 'daily':
        return [sys.executable, 'ml/pipeline.py', 'daily', '--db', str(data/'lifecycle.sqlite3'),
                '--output', str(data/'predictions.json')]
    if kind != 'minute':
        raise ValueError('unknown_inference_job')
    return [sys.executable, 'ml/forecast_v2.py', 'worker', '--once',
            '--registry', str(data/'local/prices.json'), '--output', str(data/'forecasts-v2.json'),
            '--objective-registry', str(data/'local/objectives.json'),
            '--objective-output', str(data/'objective-forecasts.json')]


def terminate(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run_job(kind, data, stop, heartbeat):
    process = subprocess.Popen(command(kind, data), cwd=ROOT)
    deadline = time.monotonic() + (DAILY_TIMEOUT if kind == 'daily' else MINUTE_TIMEOUT)
    try:
        while process.poll() is None:
            heartbeat.touch()
            if stop.is_set() or time.monotonic() >= deadline:
                return False
            stop.wait(1)
        return process.returncode == 0
    finally:
        terminate(process)


def choose_job(state, now, next_minute, *, daily_enabled=True, minute_enabled=True):
    if daily_enabled and should_run(state, now):
        return 'daily'
    return 'minute' if minute_enabled and now.timestamp() >= next_minute else None


def supervise(data=DATA, *, once=False, stop=None, daily_enabled=True, minute_enabled=True,
              allow_unseeded=False, backup_enabled=False):
    if stop is None:
        stop = threading.Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
    # Every EC2 scheduler/one-shot invocation shares this OS-released lock.
    with job_lock(data/'ec2-service'):
        seeded = (data/'bundle.json').is_file()
        if seeded or not allow_unseeded:
            verify_bundle(data)
        state_path, heartbeat = data/'ec2-scheduler.json', data/'ec2-heartbeat'
        state, next_minute = load_state(state_path), 0
        while not stop.is_set():
            heartbeat.touch()
            now = datetime.now(timezone.utc)
            # Railway can start on an empty volume for operator-only import.
            # Installation requires a restart before inference is enabled.
            kind = choose_job(state, now, next_minute, daily_enabled=daily_enabled,
                              minute_enabled=minute_enabled) if seeded else None
            if kind:
                run_slot = slot(now)
                if kind == 'daily':
                    # Persist before launch so restarts cannot create a tight retry loop.
                    state['nextAttempt'] = now.timestamp()+3600
                    save_state(state_path, state)
                log('ec2_job_started', job=kind)
                success = run_job(kind, data, stop, heartbeat)
                finished = datetime.now(timezone.utc)
                log('ec2_job_finished', job=kind, success=success)
                if kind == 'daily':
                    if success:
                        state['lastSuccess'] = run_slot
                        if backup_enabled:
                            from backup import create_backup
                            try:
                                create_backup(data/'lifecycle.sqlite3', data/'backups')
                                log('backup_finished')
                            except Exception as error:
                                log('backup_failed', error=type(error).__name__)
                    state['nextAttempt'] = 0 if success else finished.timestamp()+3600
                    save_state(state_path, state)
                else:
                    # Success aligns to the next closed minute; failure backs off a minute.
                    next_minute = ((int(finished.timestamp())//60+1)*60+2 if success
                                   else finished.timestamp()+60)
                if once:
                    return 0 if success else 1
            else:
                stop.wait(1)
    return 0


def healthy(data=DATA):
    try:
        age = time.time()-(data/'ec2-heartbeat').stat().st_mtime
        return 0 <= age < 120
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--healthcheck', action='store_true')
    parser.add_argument('--once', action='store_true', help='Run one due job, with the same scheduler lock')
    args = parser.parse_args()
    if args.healthcheck:
        return 0 if healthy() else 1
    try:
        os.umask(0o027)
        return supervise(once=args.once)
    except Exception as error:
        log('ec2_scheduler_failed', error=type(error).__name__)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
