#!/bin/sh
set -eu
# Only names/ports belong here; reject Nginx configuration injection.
case "${BACKEND_HOST:-}" in ''|*[!a-zA-Z0-9.-]*) echo 'Invalid BACKEND_HOST' >&2; exit 1;; esac
case "${BACKEND_PORT:-}" in ''|*[!0-9]*) echo 'Invalid BACKEND_PORT' >&2; exit 1;; esac
case "${PORT:-}" in ''|*[!0-9]*) echo 'Invalid PORT' >&2; exit 1;; esac
test "$BACKEND_PORT" -ge 1 && test "$BACKEND_PORT" -le 65535
test "$PORT" -ge 1 && test "$PORT" -le 65535
test -n "${NGINX_LOCAL_RESOLVERS:-}"
# A single worker bounds idle memory independently of the host CPU count.
sed -i 's/worker_processes  auto;/worker_processes  1;/' /etc/nginx/nginx.conf
sed -i '1i worker_shutdown_timeout 10s;' /etc/nginx/nginx.conf
