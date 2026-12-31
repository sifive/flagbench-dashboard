#!/usr/bin/env python3
"""FlagBench dashboard server. See README.md."""
import argparse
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
    p.add_argument('--dry-run', action='store_true',
                   help='start every run with DRY_RUN_PIPELINE=true: the pipeline is exercised, nothing is built')
    p.add_argument('--once', action='store_true', help='sync once, print problems and exit')
    args = p.parse_args()
    store = Store(args.state_dir / 'flagbench.db')
    jenkins = None if args.no_jenkins else Jenkins(args.job)
    syncer = Syncer(store, jenkins, args.nfs_root, args.job, args.web_root, ROOT / 'imports.json')
    if args.presets_dir:
        load_tree = lambda: presets.from_dir(args.presets_dir)
    else:
        load_tree = presets.Repo(args.state_dir / 'ham-ci', args.ham_ci_url, args.ham_ci_branch).load
    app = App(ROOT, args.data_dir, store, syncer, load_tree, args.publish, args.max_age, args.dry_run,
              args.state_dir / 'queue.json')
    if args.once:
        app.sync_once()
        print('\n'.join(app.problems) or 'synced without problems')
        return
    server = serve(app, args.host, args.port)
    threading.Thread(target=app.loop, daemon=True).start()
    threading.Thread(target=app.queue.loop, daemon=True).start()
    print(f'FlagBench on http://{args.host}:{args.port}/', flush=True)
    if args.dry_run:
        print('Dry run: every run is started with DRY_RUN_PIPELINE=true', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
