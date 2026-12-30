"""Read one flagbench run folder and apply the status rules to it."""
import json
import os
import re
from pathlib import Path

COUNTS = re.compile(r'(\d+)/`?(\d+)`?/`?(\d+)`?/`?(\d+)`?(?:\s*\([^()]*\))?\s*$')  # may end in "(make error)"
PLATFORMS = {'qmp-qemu-nbd': 'sysqemu', 'fpga-nbd': 'fpga'}


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def read_slack(path):
    """('counts', total, passed) | ('na',) | ('starting',) | None when there is no file."""
    try:
        lines = [x.strip() for x in Path(path).read_text(errors='replace').splitlines() if x.strip()]
    except OSError:
        return None
    if not lines:
        return None
    m = COUNTS.search(lines[-1])
    if m:
        return ('counts', int(m[1]), int(m[2]))
    return ('na',) if 'N/A' in lines[-1] else ('starting',)


def job_state(done, slack, running):
    """State of one expected build or test group. First match wins."""
    total, passed = (slack[1], slack[2]) if slack and slack[0] == 'counts' else (0, 0)
    if done:
        state = 'passed'
    elif slack and slack[0] == 'counts':
        state = 'partial' if passed else 'failed'
    elif slack and slack[0] == 'na':
        state = 'error'
    else:
        state = 'running' if running else 'noresult'
    return {'state': state, 'total': total, 'passed': passed}


def combine(states):
    """One state for a test made of several groups (the FPGA per-test split)."""
    states = set(states)
    if 'running' in states:
        return 'running'
    if states == {'passed'}:
        return 'passed'
    if states & {'passed', 'partial'}:
        return 'partial'
    for s in ('failed', 'error'):
        if s in states:
            return s
    return 'noresult'


def disk_platform(declared, variant):
    """Name used in file names. BigSky is declared as `auto`; files use the testbed name's suffix."""
    if declared != 'auto':
        return declared
    name = (variant.get('TESTBED_CONFIG') or {}).get('name', '')
    return name.rsplit('_', 1)[-1] or declared


def option_tag(target_option):
    return target_option.removeprefix('compiler-flags/').replace('/', '-')


def parse(folder, running):
    """Return the run's description, or None while its configs are not written yet."""
    folder = Path(folder)
    top = folder / 'top'
    glob, build_cfg, test_cfg = (read_json(top / f'{n}_CONFIG.json') for n in ('GLOBAL', 'BUILD', 'TEST'))
    if glob is None or build_cfg is None or test_cfg is None:
        return None
    plan = glob.get('FLAGBENCH_PLAN') or {}
    steps = test_cfg.get('TEST_SEQUENCE') or [test_cfg.get('TEST_VARIANTS') or {}]
    variables = test_cfg.get('GLOBAL_TEST_VARIABLE') or {}
    dataset = plan.get('DATASET') or next((v for k, v in variables.items() if k.endswith('_DATASET')), '')
    builds = []
    for name, variant in (build_cfg.get('BUILD_VARIANTS') or {}).items():
        cfg = {**build_cfg, **variant}
        build = job_state((folder / 'builder' / name / 'latest' / 'done').exists(),
                          read_slack(folder / 'slack' / f'build_{name}.txt'), running)
        tests, earlier_failed = [], False
        for step in steps:
            step_states = []
            for key, test in step.items():
                build_name, _, declared = key.rpartition(':')
                if build_name != name:
                    continue
                platform = disk_platform(declared, test)
                jobs = []
                for group in test.get('TEST_CASE_GROUP') or {}:
                    stem = f'{platform}_{group}'
                    slack = read_slack(folder / 'slack' / f'test_{name}_{stem}.txt')
                    job = job_state((folder / 'tester' / name / stem / 'latest' / 'done').exists(), slack, running)
                    note = ''
                    if build['state'] in ('failed', 'partial', 'error'):
                        job, note = {'state': 'buildfailed', 'total': 0, 'passed': 0}, 'build failed'
                    elif job['state'] == 'noresult' and earlier_failed:
                        note = 'sysqemu did not pass, so this test never started'
                    elif job['state'] == 'noresult':
                        note = 'planned, no result'
                    path = f'tester/{name}/{stem}' if (folder / 'tester' / name / stem).is_dir() else ''
                    jobs.append({'name': group, 'note': note, 'path': path, **job})
                if not jobs:
                    continue
                state = 'buildfailed' if jobs[0]['state'] == 'buildfailed' else combine(j['state'] for j in jobs)
                step_states.append(state)
                tests.append({'platform': PLATFORMS.get(declared, platform.split('-')[0]), 'state': state,
                              'total': sum(j['total'] for j in jobs), 'passed': sum(j['passed'] for j in jobs),
                              'jobs': jobs})
            earlier_failed = earlier_failed or any(s not in ('passed', 'running') for s in step_states)
        hwdb = plan.get('HWDB')
        if hwdb is None:
            m = re.search(r'\bHWDB=(\S+)', cfg.get('BQEK_EXTRA_MAKE_OPTION', ''))
            hwdb = m[1] if m else ''
        release = re.search(r'/flagbench/([^/]+)/', cfg.get('BQEK_OUTPUT_DIR', ''))
        toolchain = re.search(r'toolsuite-(\d[\d.]*)-', cfg.get('LINUX_TOOLCHAIN_DIR', ''))
        builds.append({
            'name': name, 'bench': cfg.get('BQEK_TARGET_BENCH', '?'),
            'option': option_tag(cfg.get('BQEK_TARGET_OPTION', '?')),
            'compiler': cfg.get('BQEK_TARGET_TOOLCHAIN', '?').split('-')[0],
            'cpu': cfg.get('BQEK_TARGET_CPU', ''), 'hwdb': hwdb,
            'toolchain': toolchain[1] if toolchain else 'custom',
            'release': release[1] if release else '',
            'scores': (top / f'benchmark_result_{name}.csv').is_file(),
            'state': build['state'], 'tests': tests})
    return {'preset': plan.get('PRESET', ''), 'dataset': dataset, 'top': glob.get('TOP_BUILD_URL', ''),
            'mtime': os.path.getmtime(top / 'GLOBAL_CONFIG.json'), 'builds': builds}
