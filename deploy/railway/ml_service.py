"""Private, bounded publication HTTP server plus the existing serial EC2 scheduler."""
import hmac
import os
import re
import signal
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'ml')]
from deploy.ec2.runtime import supervise, healthy
from deploy.railway.runtime import log
from deploy.railway.publications import Publications, NAMES
from deploy.railway.data_dir import DEFAULT_DATA_DIR, validated_data_dir


def handler(publications, token, ready=lambda: True):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, *_):
            pass  # Never log internal headers, credentials or request paths.

        def do_GET(self):
            if self.path == '/health':
                return self.reply(200 if ready() else 503, b'{"status":"ok"}' if ready() else b'{"status":"unavailable"}')
            if not hmac.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer '+token).encode()):
                return self.reply(401, b'{"error":"unauthorized"}')
            name = self.path.removeprefix('/internal/publications/')
            if self.path != '/internal/publications/'+name or name not in NAMES:
                return self.reply(404, b'{"error":"not_found"}')
            try:
                body = publications.read(name)
            except FileNotFoundError:
                return self.reply(404, b'{"error":"publication_missing"}')
            except Exception:
                return self.reply(503, b'{"error":"publication_unavailable"}')
            self.reply(200, body)

        def reply(self, status, body):
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, address, request_handler):
        self.address_family = socket.AF_INET6 if ':' in address[0] else socket.AF_INET
        self.slots = threading.BoundedSemaphore(4)
        super().__init__(address, request_handler)

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def main():
    token = os.environ.get('ML_INTERNAL_TOKEN', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,256}', token):
        raise ValueError('strong_ML_INTERNAL_TOKEN_required')
    data = validated_data_dir(os.environ.get('ML_DATA_DIR', DEFAULT_DATA_DIR))
    stop = threading.Event()
    failed = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    settings = [os.environ.get(name, 'false') for name in ('ML_DAILY_ENABLED', 'ML_MINUTE_ENABLED')]
    if any(value not in ('true', 'false') for value in settings):
        raise ValueError('invalid_worker_setting')
    def scheduler():
        try:
            supervise(data, stop=stop, daily_enabled=settings[0] == 'true',
                      minute_enabled=settings[1] == 'true', allow_unseeded=True, backup_enabled=True)
        except Exception as error:
            log('ml_scheduler_failed', error=type(error).__name__)
            failed.set()
        finally:
            stop.set()
    worker = threading.Thread(target=scheduler, daemon=True)
    worker.start()
    server = Server(('::', int(os.environ.get('PORT', '8080'))),
                    handler(Publications(data), token, lambda: worker.is_alive() and healthy(data)))
    server.timeout = .5
    try:
        while not stop.is_set():
            server.handle_request()
    finally:
        stop.set()
        server.server_close()
        worker.join(timeout=10)
    return 1 if failed.is_set() or worker.is_alive() else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        log('ml_service_failed', error=type(error).__name__)
        raise SystemExit(1)
