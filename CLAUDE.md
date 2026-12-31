# FlagBench dashboard

Internal tool that tracks and launches runs of the Jenkins job `benchmark-staging/flagbench/Regression`
(compiler-flag benchmark matrix). `README.md` has setup and usage.

## System view

```
ham-ci branch (presets) ─┐
Jenkins (via pyjk) ──────┼─> sync ──> var/flagbench.db ──> view ──> server API ──> app.js
NFS run folders ─────────┘                                   └──> publish (read-only copy on nfsweb)

page Confirm ──> launch check ──> run queue (var/queue.json, 10 s) ──> Jenkins buildWithParameters
```

## Where things are

| Path | Role |
|---|---|
| `flagbench-dashboard.py` | Entry point and options |
| `backend/server.py` | HTTP API, `App` (sync scheduling, snapshots, launching) |
| `backend/sync.py`, `rundir.py` | Gather Jenkins and NFS; parse a run folder into status |
| `backend/view.py` | Shape stored data into the page's JSON, including the Tree and History |
| `backend/presets.py` | Fetch and merge preset files; `IGNORE` lists files that are not cores |
| `backend/launch.py` | Validate a launch request (allowlist) |
| `backend/runqueue.py` | Shared FIFO queue with cancel, kept in a locked JSON file |
| `backend/jenkins.py`, `store.py`, `publish.py`, `imports.py` | Jenkins calls, SQLite store, static copy, older runs |
| `index.html`, `app.js`, `style.css` | Whole front end: no framework, no build step |
| `tests/test_backend.py` | Unit tests (backend only; presets there are fake) |
| `third_party/pyjk` | Submodule: Jenkins login and proxy |
| `var/`, `data/` | State (DB, queue, ham-ci clone) and snapshots. `var/flagbench.db` outlives Jenkins's 30 days: keep it |

Page tabs: Overview, Not passing, History, Tree. The queue is a drawer on the right.

## Outside this repo

- Pipeline and presets: `sifive/ham-ci`, branch `dev/wstevens/flagbench` (not on `main`).
  - `config/jenkins-sw/benchmark/flagbench/presets/`: its `README.md` defines how settings combine
  - `config/jenkins-sw/benchmark/flagbench/flagbench.json.j2`, `pipeline/flagbench.jenkinsfile`
- Run folders: `/nfs/teams/sw/share/jenkins-sw/benchmark-staging/flagbench/Regression/<date>_<number>/`
- Published page: `/nfs/teams/sw/share/https/flagbench-dashboard`
- Only `Regression` is tracked; the `Bob` job is ignored.

## Working on it

```bash
.venv/bin/python -m unittest discover -s tests -t .
.venv/bin/python flagbench-dashboard.py --dry-run   # launches get DRY_RUN_PIPELINE=true
```

- Keep the code concise.
- Verify with unit tests; no headless-browser or fake-Jenkins harnesses.
- Static files are read on each request, Python only at start: a running server can serve a new page with an old backend.
- System `node` is too old to syntax-check `app.js`.
- Without `--dry-run`, a launch starts a real build.

## Behavior to keep in mind

- No login, by choice: anyone who can reach the server can launch, under the server owner's Jenkins token.
  It listens on 127.0.0.1 unless `--host` says otherwise.
- Sync runs on refresh, on opening a page with data over an hour old, hourly when publishing, and about
  once a minute while a run is active.
- Preset values are passed by the pipeline into shell commands, so `launch.py` rejects anything unexpected.
  A new toolchain, option preset or dataset in `default.json` also needs adding there.
