"""The run queue every visitor shares. A run waits here, where it can be cancelled, before it is started.

Kept in a JSON file so that it outlives the server. Changes are made under a file lock.
"""
import fcntl
import json
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


class RunQueue:
    def __init__(self, path, start, delay=10):
        self.path, self.start, self.delay = Path(path), start, delay
        self.wake = threading.Event()

    def _read(self):
        return json.loads(self.path.read_text()) if self.path.exists() else []

    @contextmanager
    def _edit(self):
        """The runs, oldest first; changes to the list are saved."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(f'{self.path}.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            items = self._read()
            yield items
            tmp = Path(f'{self.path}.tmp')
            tmp.write_text(json.dumps(items))
            tmp.replace(self.path)

    def add(self, title, params):
        with self._edit() as items:
            items.append({'id': uuid.uuid4().hex, 'title': title, 'params': params,
                          'due': time.time() + self.delay, 'state': 'waiting', 'error': ''})
        self.wake.set()

    def cancel(self, key):
        """Remove a run that has not been sent yet (or dismiss a failed one)."""
        with self._edit() as items:
            found = [i for i in items if i['id'] == key and i['state'] != 'starting']
            for item in found:
                items.remove(item)
        return bool(found)

    def list(self):
        return [{'id': i['id'], 'title': i['title'], 'state': i['state'], 'error': i['error'],
                 'wait': max(0, round(i['due'] - time.time()))} for i in self._read()]

    def start_due(self, now=None):
        """Start, one at a time and oldest first, every run whose wait is over. Seconds until the next, or None."""
        while True:
            with self._edit() as items:
                item = next((i for i in items if i['state'] == 'waiting'), None)
                if item is None:
                    return None
                left = item['due'] - (time.time() if now is None else now)
                if left > 0:
                    return left
                item['state'] = 'starting'
            try:
                self.start(item['params'])
                error = ''
            except Exception as e:  # stays listed with the reason until dismissed
                error = str(e)
            with self._edit() as items:
                index = next(n for n, i in enumerate(items) if i['id'] == item['id'])
                if error:
                    items[index].update(state='failed', error=error)
                else:
                    del items[index]

    def loop(self):
        with self._edit() as items:  # stopped while sending: it may have reached Jenkins, so do not send it again
            for item in items:
                if item['state'] == 'starting':
                    item.update(state='failed', error='the server stopped while sending it; check History')
        while True:
            self.wake.clear()
            self.wake.wait(self.start_due())
