"""Operator-only, first-volume import. Refuses existing data and never fits models."""
import argparse
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'ml')]
from deploy.ec2.artifacts import verify_bundle
from job_lock import job_lock
from backup import sync_directory


def install(source, target):
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or source.is_relative_to(target) or target.is_relative_to(source):
        raise ValueError('separate_staging_directory_required')
    target.mkdir(parents=True, exist_ok=True)
    # The running scheduler holds this exact lock, including in maintenance mode.
    with job_lock(target/'ec2-service'):
        if target.exists() and set(p.name for p in target.iterdir()) - {'ec2-service.job.lock'}:
            raise ValueError('target_must_be_empty_preserve_existing_volume')
        manifest = verify_bundle(source, transferred=True)
        staging = target.with_name(target.name+'.import-'+uuid4().hex)
        staging.mkdir()
        try:
            for name in [*manifest['files'], 'bundle.json']:
                origin = source/name
                if not origin.resolve().is_relative_to(source) or origin.is_symlink() or not origin.is_file():
                    raise ValueError('regular_bundle_file_required')
                destination = staging/name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, destination)
                with destination.open('r+b') as stream:
                    os.fsync(stream.fileno())
            verify_bundle(staging, transferred=True)
            # Keep the lock directory in place. Atomic directory replacement would
            # replace the scheduler lock inode; each file is installed under that lock.
            for name in [*manifest['files'], 'bundle.json']:
                destination = target/name
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    raise ValueError('refuse_overwrite')
                os.rename(staging/name, destination)
            sync_directory(target)
            verify_bundle(target, transferred=True)
        finally:
            # Only this invocation's newly created private staging path is removed.
            if staging.parent != target.parent or not staging.name.startswith(target.name+'.import-'):
                raise ValueError('unsafe_staging_cleanup')
            shutil.rmtree(staging)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--target', type=Path, default=Path('/data/ml'))
    parser.add_argument('--start', action='store_true', help='Start ML API after first import with workers disabled')
    args = parser.parse_args()
    if args.start and any(os.environ.get(name, 'false') != 'false' for name in ('ML_DAILY_ENABLED', 'ML_MINUTE_ENABLED')):
        raise ValueError('disable_workers_before_import')
    install(args.source, args.target)
    if args.start:
        os.execv(sys.executable, [sys.executable, str(ROOT/'deploy/railway/ml_service.py')])


if __name__ == '__main__':
    main()
