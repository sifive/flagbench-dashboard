"""SQLite key/value store, so history outlives Jenkins's 30 days."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self._run('CREATE TABLE IF NOT EXISTS item (kind TEXT, id TEXT, data TEXT, PRIMARY KEY (kind, id))')

    def _run(self, sql, *args):
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            return db.execute(sql, args).fetchall()

    def put(self, kind, key, data):
        self._run('INSERT OR REPLACE INTO item VALUES (?, ?, ?)', kind, str(key), json.dumps(data))

    def get(self, kind, key):
        rows = self._run('SELECT data FROM item WHERE kind = ? AND id = ?', kind, str(key))
        return json.loads(rows[0][0]) if rows else None

    def all(self, kind):
        return {k: json.loads(v) for k, v in self._run('SELECT id, data FROM item WHERE kind = ?', kind)}

    def delete(self, kind, key):
        self._run('DELETE FROM item WHERE kind = ? AND id = ?', kind, str(key))
