#!/usr/bin/env python3
"""FlagBench dashboard server. See README.md."""
import argparse
import secrets
import threading
from pathlib import Path

from backend import presets
from backend.jenkins import Jenkins
from backend.server import App, serve
from backend.store import Store
from backend.sync import Syncer

ROOT = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--max-age', type=int, default=3600, help='seconds before the data counts as old')
    p.add_argument('--job', default='benchmark-staging/flagbench/Regression')
    p.add_argument('--nfs-root', default='/nfs/teams/sw/share/jenkins-sw')
    p.add_argument('--web-root', default='https://nfsweb.internal.sifive.com/sw/jenkins-sw')
    p.add_argument('--ham-ci-url', default='git@github.com:sifive/ham-ci.git')
    p.add_argument('--ham-ci-branch', default='dev/wstevens/flagbench')
    p.add_argument('--presets-dir', help='read presets from this folder instead of fetching ham-ci')
    p.add_argument('--state-dir', default=ROOT / 'var', type=Path)
    p.add_argument('--data-dir', default=ROOT / 'data', type=Path, help='where snapshots are kept')
    p.add_argument('--publish', metavar='DIR', type=Path,
                   help='after each sync, write a read-only copy of the page and data here')
    p.add_argument('--no-jenkins', action='store_true', help='read NFS only')
    p.add_argument('--allow-launch', action='store_true', help='let the page start Jenkins builds with your token')
    p.add_argument('--once', action='store_true', help='sync once, print problems and exit')
    args = p.parse_args()
    if args.allow_launch and args.no_jenkins:
        p.error('--allow-launch needs Jenkins')

    store = Store(args.state_dir / 'flagbench.db')
    jenkins = None if args.no_jenkins else Jenkins(args.job)
    syncer = Syncer(store, jenkins, args.nfs_root, args.job, args.web_root, ROOT / 'imports.json')
    if args.presets_dir:
        load_tree = lambda: presets.from_dir(args.presets_dir)
    else:
        load_tree = presets.Repo(args.state_dir / 'ham-ci', args.ham_ci_url, args.ham_ci_branch).load
    key = secrets.token_urlsafe(12) if args.allow_launch else ''
    app = App(ROOT, args.data_dir, store, syncer, load_tree, key, args.publish, args.max_age)
    if args.once:
        app.sync_once()
        print('\n'.join(app.problems) or 'synced without problems')
        return
    server = serve(app, args.host, args.port)
    threading.Thread(target=app.loop, daemon=True).start()
    print(f'FlagBench on http://{args.host}:{args.port}/', flush=True)
    if key:
        print(f'Launch key (the page asks for it): {key}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
