"""Write the dashboard as plain files, for a web server that cannot run the backend (nfsweb).

The files sit at the same relative URLs as the API (api/current, api/snapshots, data/<name>),
so the page works unchanged. It is read only: no launching, no saving snapshots.
"""
import json
import os
from pathlib import Path

PAGE = ('app.js', 'style.css', 'index.html')


def write(path, content):
    """Replace a file in one step, readable by the web server."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    tmp.write_bytes(content)
    tmp.chmod(0o644)
    tmp.replace(path)


def publish(app, target):
    target = Path(target)
    names = app.snapshots()
    for name in names:
        if not (target / 'data' / name).exists():
            write(target / 'data' / name, (app.data_dir / name).read_bytes())
    current = app.current()
    current.update(static=True, launch=False, dry_run=False, syncing=False)
    write(target / 'api' / 'snapshots', json.dumps(app.snapshot_list()).encode())
    write(target / 'api' / 'current', json.dumps(current).encode())
    for icon in (app.root / 'favicon_io').iterdir():
        write(target / 'favicon_io' / icon.name, icon.read_bytes())
    for name in PAGE:
        write(target / name, (app.root / name).read_bytes())
