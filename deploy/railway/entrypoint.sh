#!/bin/sh
set -eu
umask 027
# Refuse an ephemeral /data directory even when the ML worker is disabled.
python -c 'import os; assert os.path.ismount("/data"), "Mount the persistent volume at /data before starting"'
python /app/deploy/railway/data_dir.py
if [ "$(id -u)" = 0 ]; then
    exec gosu investing "$@"
fi
exec "$@"
