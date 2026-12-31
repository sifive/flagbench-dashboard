"""HTTP API and the static page."""
import json
import re
import threading
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import launch, publish, view
from .runqueue import RunQueue

STATIC = {'/': ('index.html', 'text/html'), '/index.html': ('index.html', 'text/html'),
          '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
ICON = re.compile(r'/favicon_io/([\w.-]+\.(png|ico|webmanifest))')
SNAPSHOT = re.compile(r'flagbench-\d{4}-\d\d-\d\d_\d{6}\.json')


ACTIVE_AGE = 60  # seconds
WEEK = 7 * 86400


def week_start():
    """The last Monday 08:00 in Taiwan (UTC+8), which is Monday 00:00 UTC."""
    monday = 4 * 86400  # 1970-01-05
    return int(time.time() - (time.time() - monday) % WEEK)


def snapshot_time(name):
    return int(datetime.strptime(name[10:-5], '%Y-%m-%d_%H%M%S').timestamp())


class App:
    def __init__(self, root, data_dir, store, syncer, load_tree, publish_dir=None, max_age=3600, dry_run=False, queue_file=None):
        self.root, self.data_dir = Path(root), Path(data_dir)
        self.store, self.syncer, self.load_tree, self.dry_run = store, syncer, load_tree, dry_run
        self.tree = store.get('meta', 'tree') or {'cores': {}, 'benchmarks': []}
        self.problems = []
        self.publish_dir, self.max_age = publish_dir, max_age
        self.synced_at, self.busy = store.get('meta', 'synced_at') or 0, False
        self.wake, self.lock = threading.Event(), threading.Lock()
        self.queue = RunQueue(queue_file or self.root / 'var' / 'queue.json', self.start_run)

    def sync_once(self):
        with self.lock:
            problems, warnings = [], []
            try:
                self.tree = self.load_tree()
                self.store.put('meta', 'tree', self.tree)
            except Exception as e:
                if not self.tree['cores']:
                    problems.append(f'Presets: {e}')
                else:
                    warnings.append('Presets: not refreshed, using the last copy read')
            problems += self.syncer.sync()
            self.problems, self.synced_at = warnings + problems, int(time.time())
            self.store.put('meta', 'synced_at', self.synced_at)
            if not problems and self.store.all('run') and self.snapshot_due():
                self.save_snapshot(week_start())  # weekly, only when the runs were read cleanly
            if self.publish_dir:
                try:
                    publish.publish(self, self.publish_dir)
                except OSError as e:
                    self.problems.append(f'Publish: {e}')

    def stale(self):
        # While something is running or queued, look much more often so its status can be followed.
        active = any(r['state'] == 'running' for r in self.current()['runs'])
        return time.time() - self.synced_at >= (min(ACTIVE_AGE, self.max_age) if active else self.max_age)

    def request_sync(self):
        self.busy = True
        self.wake.set()

    def loop(self):
        """Sync when asked. A published copy cannot ask, so with publishing also sync when it gets old."""
        if self.publish_dir or self.stale() or self.snapshot_due() or 'choices' not in self.tree:  # or cached by an older version
            self.request_sync()
        while True:
            timeout = week_start() + WEEK + 1 - time.time()  # wake for the weekly snapshot
            if self.publish_dir:
                timeout = max(1, min(timeout, self.synced_at + self.max_age - time.time()))
            self.wake.wait(timeout)
            self.wake.clear()
            self.busy = True
            try:
                self.sync_once()
            except Exception as e:
                self.problems, self.synced_at = [f'Sync: {type(e).__name__}: {e}'], int(time.time())
            self.busy = self.wake.is_set()

    def view(self, launches, until=None):
        """The status since the latest snapshot, and what changed in the presets since then."""
        names = self.snapshots()
        previous = json.loads((self.data_dir / names[0]).read_text()) if names else {}
        data = view.build_view(self.tree, self.store.all('run').values(), self.store.all('build').values(),
                               launches, self.syncer._folder_of, snapshot_time(names[0]) if names else 0, until)
        data['changes'] = view.version_changes(previous.get('versions'), data['versions'])
        return data

    def current(self):
        data = self.view(self.store.all('launch').values())
        data.update(synced_at=self.synced_at, syncing=self.busy, problems=self.problems,
                    launch=bool(self.syncer.jenkins), dry_run=self.dry_run)
        return data

    def snapshots(self):
        return sorted((p.name for p in self.data_dir.glob('flagbench-*.json') if SNAPSHOT.fullmatch(p.name)),
                      reverse=True)

    def snapshot_list(self):
        # File names carry this machine's local time; send the instant so the browser can show its own.
        return [{'name': n, 'at': snapshot_time(n)} for n in self.snapshots()]

    def snapshot_due(self):
        names = self.snapshots()
        return not names or snapshot_time(names[0]) < week_start()

    def save_snapshot(self, at=None):
        """Keep the status as of `at` (default now); the current status starts again from there."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        at = at or int(time.time())
        name = f'flagbench-{datetime.fromtimestamp(at):%Y-%m-%d_%H%M%S}.json'
        data = self.view([], at)
        tmp = self.data_dir / (name + '.tmp')
        tmp.write_text(json.dumps(data))
        tmp.replace(self.data_dir / name)
        return name

    def do_launch(self, body):
        """Check a request and put its runs in the shared queue."""
        wanted = launch.requests(self.tree, body.get('preset'), body.get('benchmarks'), body.get('fields') or {})
        if not self.syncer.jenkins:
            raise ValueError('launching needs Jenkins')
        for params in wanted:
            if self.dry_run:
                params['DRY_RUN_PIPELINE'] = 'true'
            title = params.get('COMMENT') or f"{params['PRESET'].replace('-', ' ')} / {params['BENCHMARK']}"
            self.queue.add(title, params)
        return [p['BENCHMARK'] for p in wanted]

    def start_run(self, params):
        """Send one run from the queue to Jenkins."""
        queue = self.syncer.jenkins.launch(params)
        self.store.put('launch', f'{time.time_ns()}', {'time': time.time(), 'params': params, 'queue': queue})
        self.request_sync()


def serve(app, host, port):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body, kind='application/json'):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def file(self, path, kind):
            if not path.is_file():
                return self.reply(HTTPStatus.NOT_FOUND, {'error': 'not found'})
            self.reply(HTTPStatus.OK, path.read_bytes(), kind)

        def do_GET(self):
            path = self.path.split('?')[0]
            if path == '/api/current':
                if app.stale() and not app.busy:
                    app.request_sync()  # someone is looking and the data is old
                return self.reply(HTTPStatus.OK, app.current())
            if path == '/api/queue':
                return self.reply(HTTPStatus.OK, app.queue.list())
            if path == '/api/snapshots':
                return self.reply(HTTPStatus.OK, app.snapshot_list())
            if path.startswith('/data/') and SNAPSHOT.fullmatch(path[6:]):
                return self.file(app.data_dir / path[6:], 'application/json')
            if path in STATIC:
                name, kind = STATIC[path]
                return self.file(app.root / name, kind + '; charset=utf-8')
            m = ICON.fullmatch(path)
            if m:
                kind = {'png': 'image/png', 'ico': 'image/x-icon'}.get(m[2], 'application/manifest+json')
                return self.file(app.root / 'favicon_io' / m[1], kind)
            self.reply(HTTPStatus.NOT_FOUND, {'error': 'not found'})

        def do_POST(self):
            # Another web page cannot add this header without CORS permission, which is never given.
            if self.headers.get('X-Flagbench') != '1':
                return self.reply(HTTPStatus.FORBIDDEN, {'error': 'missing X-Flagbench header'})
            try:
                length = int(self.headers.get('Content-Length') or 0)
                if not 0 <= length <= 10000:
                    raise ValueError('request too large')
                body = json.loads(self.rfile.read(length) or b'{}')
                if self.path == '/api/sync':
                    app.request_sync()
                    return self.reply(HTTPStatus.ACCEPTED, {})
                if self.path == '/api/queue/cancel':
                    if not app.queue.cancel(body.get('id')):
                        return self.reply(HTTPStatus.CONFLICT, {'error': 'already started or removed'})
                    return self.reply(HTTPStatus.OK, {})
                if self.path == '/api/snapshot':
                    return self.reply(HTTPStatus.OK, {'name': app.save_snapshot()})
                if self.path == '/api/launch':
                    return self.reply(HTTPStatus.OK, {'launched': app.do_launch(body)})
                self.reply(HTTPStatus.NOT_FOUND, {'error': 'not found'})
            except (ValueError, AttributeError, TypeError) as e:
                self.reply(HTTPStatus.BAD_REQUEST, {'error': str(e)})
            except Exception as e:
                self.reply(HTTPStatus.BAD_GATEWAY, {'error': str(e)})

        def log_message(self, fmt, *args):
            if self.command == 'POST':
                super().log_message(fmt, *args)

    return ThreadingHTTPServer((host, port), Handler)
