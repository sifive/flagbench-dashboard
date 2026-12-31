# FlagBench dashboard

Tracks the Jenkins job `benchmark-staging/flagbench/Regression` and its NFS run folders.

Set up once (needs Python 3.10+):

```bash
git submodule update --init          # third_party/pyjk
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Run:

```bash
PY=.venv/bin/python
$PY flagbench-dashboard.py                  # http://127.0.0.1:8765/
$PY flagbench-dashboard.py --dry-run        # runs started from the page get DRY_RUN_PIPELINE=true
$PY -m unittest discover -s tests -t .
```

Without a `~/.pyjk/config.json`, the first start asks for your Jenkins username and API token.

The Tree tab: pick clang or gcc at the top, click a benchmark under a core, adjust, confirm. Each node shows the
status of its newest run with that toolchain. While a run is going, an open page syncs about once a minute.

Presets follow `config/jenkins-sw/benchmark/flagbench/presets/README.md` in ham-ci. Each sync (refresh button,
opening the page when the data is over an hour old, or hourly while publishing) fetches the branch again.
Every preset file is a core except `default.json` and those in `IGNORE` in `backend/presets.py`.
Confirmed runs wait 10 s in a queue everyone shares (drawer on the right), where they can be cancelled.
The queue is kept in `var/queue.json`, so it survives a restart.
There is no login: anyone who can open the local server can start runs, under your Jenkins name.

## The web page

nfsweb serves files only, so the backend writes a read-only copy there after each sync:

```bash
$PY flagbench-dashboard.py --publish /nfs/teams/sw/share/https/flagbench-dashboard
```

Page: https://nfsweb.internal.sifive.com/sw/flagbench-dashboard/
It updates hourly while this command runs (or each time it is re-run with `--once`), and warns after 90 minutes without an update.
Its refresh button can only re-read the published files; it cannot start a sync.
Launching and "Save snapshot" work only on the local address.

Jenkins login comes from pyjk and stays on the server.

- Status is kept and served from cache. The local server syncs when you press refresh, or when someone
  opens the page and the data is over an hour old. Times are shown in the viewer's time zone.
- The page shows the current status. "Showing" switches to a saved snapshot in `data/`.
  One is saved every Monday 08:00 Taiwan time, and "Save snapshot" adds one on demand.
  Each snapshot resets the status: the page shows only results since the latest one (History keeps every run).
  The Overview says when a core's toolchain version or HWDB differs from the previous snapshot.
- Status is kept in `var/flagbench.db`, so it outlives Jenkins's 30 days. Do not delete it casually.
- Cores, their platforms and the benchmarks come from the preset files on the `--ham-ci-branch` branch.
- `imports.json` lists runs made before `Regression`. They are read where they are, and still found
  after `tools/move-runs.py` moves them (a dry run unless `--apply`; needs `jenkins-sw` write access).
  Moving breaks their old NFS links and `RERUN_BUILD_ID` paths unless `--leave-links` is used.
