#!/usr/bin/env python3
"""Move the runs listed in imports.json into the Regression job's NFS folder.

Dry run unless --apply is given. Needs write access to the job folders (they belong to jenkins-sw).
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend import imports  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply', action='store_true', help='really move')
    p.add_argument('--include-held', action='store_true', help='also move runs marked "hold" in imports.json')
    p.add_argument('--leave-links', action='store_true', help='leave a symlink at the old path so old links work')
    p.add_argument('--base', default='/nfs/teams/sw/share/jenkins-sw/benchmark-staging/flagbench', type=Path)
    p.add_argument('--manifest', default=ROOT / 'imports.json', type=Path)
    args = p.parse_args(argv)
    dest = args.base / 'Regression'
    failed = 0
    for e in imports.load(args.manifest):
        src, dst = args.base / e['from'], dest / e['name']
        if dst.exists():
            print(f'skip (already there): {dst}')
        elif e.get('hold') and not args.include_held:
            print(f"skip (held): {src}: {e['hold']}")
        elif not src.is_dir() or src.is_symlink():
            print(f'skip (no folder): {src}')
        elif not args.apply:
            print(f'would move {src} -> {dst}')
        else:
            try:
                dest.mkdir(exist_ok=True)
                os.rename(src, dst)  # same file system; never copies, never overwrites a run
                print(f'moved {src} -> {dst}')
                if args.leave_links:
                    os.symlink(dst, src)
            except OSError as err:
                failed += 1
                print(f'FAILED {src}: {err}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
