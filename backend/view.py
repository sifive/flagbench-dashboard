"""Shape the stored runs into the JSON the page (and the snapshots) use."""
import re
import time
from datetime import datetime

PLATFORM_ORDER = ('sysqemu', 'fpga', 'bigsky')


def launch_tree(tree):
    """What the Tree tab draws and pre-fills its popup with, all taken from the presets."""
    choices = tree.get('choices')
    if not choices:
        return []  # presets cached by an older version: the next sync fills them in
    return [{'core': name, 'benchmarks': list(tree['benchmarks']), 'platforms': core_platforms(settings),
             'defaults': settings, 'choices': choices}
            for name, settings in tree['cores'].items()]


def core_platforms(settings):
    """Where a core runs: always sysqemu, plus the hardware its preset file switches on."""
    return ['sysqemu'] + [p for p, key in (('fpga', 'FPGA'), ('bigsky', 'BIGSKY')) if settings.get(key)]


def core_versions(cores):
    """The toolchain version and HWDB each core is set to in the presets."""
    out = {}
    for name, settings in cores.items():
        found = re.search(r'toolsuite-(\d[\d.]*)-', settings.get('LINUX_TOOLCHAIN_DIR') or '')
        out[name] = {'toolchain': found[1] if found else 'custom',
                     'hwdb': (settings.get('HWDB') or '').rsplit('/', 1)[-1]}
    return out


def version_changes(old, new):
    """What differs between two core_versions, as lines for the page. Nothing to say without an old one."""
    out = []
    for key, label in (('toolchain', 'toolchain'), ('hwdb', 'HWDB')):
        for name, now in new.items():
            before = (old or {}).get(name)
            if before and before[key] != now[key]:
                out.append(f"{name.replace('-', ' ')} {label}: {before[key] or 'none'} → {now[key] or 'none'}")
    return out


def find_core(run, build, cores):
    for name in (run['core'], run['preset']):
        if name in cores:
            return name
    same_cpu = [n for n, c in cores.items() if c['BQEK_TARGET_CPU'] == build['cpu']]
    exact = [n for n in same_cpu if cores[n]['HWDB'] == build['hwdb']]
    found = exact or same_cpu
    return found[0] if len(found) == 1 else 'unknown'


def started_tests(tests):
    """A build's tests in the order they run, without those an earlier failure kept from starting."""
    failed = False
    for t in tests:
        if failed and all(j['state'] in ('running', 'noresult') for j in t['jobs']):
            continue
        failed = failed or t['state'] not in ('passed', 'running')
        yield t


def option_order(option):
    head, _, tail = option.rpartition('-')
    return (head, int(tail)) if tail.isdigit() else (option, 0)


def run_state(run):
    states = [t['state'] for b in run['builds'] for t in b['tests']] or [b['state'] for b in run['builds']]
    if run['running']:
        return 'running'
    if states and all(s == 'passed' for s in states):
        return 'passed'
    if any(s in ('passed', 'partial') for s in states):
        return 'partial'
    for s in ('buildfailed', 'failed', 'error'):
        if s in states:
            return s
    return 'noresult'


def jenkins_state(build):
    if build['params'].get('SYNC_ONLY'):
        return 'notrun'  # nothing was built or tested
    if build['building']:
        return 'running'
    return {'SUCCESS': 'passed', 'UNSTABLE': 'partial', 'FAILURE': 'failed'}.get(build['result'], 'error')


def toolchain_of(params, cores):
    """clang or gcc for a run known only by its parameters; a field left alone means the preset's value."""
    name = params.get('BQEK_TARGET_TOOLCHAIN') or ''
    if not name.endswith('-rv64'):
        name = (cores.get(params.get('PRESET')) or {}).get('BQEK_TARGET_TOOLCHAIN') or ''
    return name.split('-')[0]


def profile_set(ids):
    """[1, 2, 3, 9] -> '1-3,9'."""
    spans = []
    for i in sorted(set(ids)):
        if spans and i == spans[-1][1] + 1:
            spans[-1][1] = i
        else:
            spans.append([i, i])
    return ','.join(str(a) if a == b else f'{a}-{b}' for a, b in spans)


def option_set(options):
    """What a run folder built: 'stress-test-profiles 1-3', 'O3', ..."""
    profiles = [o for o in options if re.fullmatch(r'stress-test-profile-\d+', o)]
    out = [f"stress-test-profiles {profile_set(int(o.rsplit('-', 1)[1]) for o in profiles)}"] if profiles else []
    return ', '.join(out + sorted(set(options) - set(profiles)))


def requested_options(params, cores):
    """The same for a run known only by its parameters."""
    preset = cores.get(params.get('PRESET')) or {}

    def value(key):
        given = params.get(key)
        return str(preset.get(key) or '' if given in (None, '', '(preset)') else given)

    kind = value('BQEK_TARGET_OPTION_PRESET').removeprefix('compiler-flags/')
    if kind == 'stress-test-profiles':
        return f"{kind} {value('STRESS_TEST_PROFILE_ID')}".strip()
    return value('BQEK_CUSTOM_TARGET_OPTION') if kind == 'custom' else kind


def build_view(tree, runs, builds, launches, folder_of, since=0, until=None):
    """Only results after `since` (the previous snapshot), or of runs still going, count towards status."""
    cores = tree['cores']
    platforms = {name: core_platforms(settings) for name, settings in cores.items()}
    benchmarks, options, compilers, attempts, run_list = list(tree['benchmarks']), set(), set(), {}, []
    for run in runs:
        stamp = datetime.fromtimestamp(run['mtime'])
        hw_seen = set()
        counts = (int(run['mtime']) > since or run.get('running')) and (until is None or int(run['mtime']) <= until)
        for b in run['builds']:
            hw = find_core(run, b, cores)
            hw_seen.add(hw)
            options.add(b['option'])
            compilers.add(b['compiler'])
            if b['bench'] not in benchmarks:
                benchmarks.append(b['bench'])
            settings = cores.get(hw)
            modified = bool(settings) and (b['cpu'], b['hwdb']) != (settings['BQEK_TARGET_CPU'], settings['HWDB'])
            for t in started_tests(b['tests']) if counts else []:
                allowed = platforms.setdefault(hw, [])
                if t['platform'] not in allowed:
                    allowed.append(t['platform'])
                key = '|'.join((hw, b['bench'], b['option'], b['compiler'], t['platform']))
                jobs = [{**j, 'nfs': f"{run['web']}/{j['path']}" if j['path'] else ''} for j in t['jobs']]
                attempts.setdefault(key, []).append({
                    'state': t['state'], 'total': t['total'], 'passed': t['passed'], 'jobs': jobs,
                    'sort': run['mtime'], 'date': stamp.strftime('%Y-%m-%d %H:%M'), 'run': run['id'],
                    'top': run['top'], 'nfs': run['web'], 'toolchain': b['toolchain'], 'dataset': run['dataset'],
                    'hwdb': b['hwdb'], 'cpu': b['cpu'], 'modified': modified, 'release': b['release'],
                    'scores': f"{run['web']}/top/benchmark_result_{b['name']}.csv" if b['scores'] else ''})
        run_list.append({'id': run['id'], 'sort': run['mtime'], 'date': stamp.strftime('%Y-%m-%d %H:%M'),
                         'state': run_state(run), 'core': ', '.join(sorted(hw_seen)),
                         'bench': ', '.join(sorted({b['bench'] for b in run['builds']})), 'user': '',
                         'toolchain': ', '.join(sorted({b['compiler'] for b in run['builds']})),
                         'options': option_set([b['option'] for b in run['builds']]),
                         'comment': '', 'top': run['top'], 'nfs': run['web'], 'imported': run['imported']})
    by_id = {r['id']: r for r in run_list}
    for build in sorted(builds, key=lambda b: b['number']):
        folder = folder_of(build, [r['id'] for r in runs if not r['imported']])
        row = by_id.get(folder)
        if row and not row['imported']:
            row.update(user=build['user'], comment=build['params'].get('COMMENT') or '', top=build['url'])
        else:  # failed before writing a folder, or has not written one yet
            p = build['params']
            run_list.append({'id': f"#{build['number']}", 'sort': build['timestamp'],
                             'date': datetime.fromtimestamp(build['timestamp']).strftime('%Y-%m-%d %H:%M'),
                             'state': jenkins_state(build), 'core': p.get('PRESET') or '',
                             'bench': p.get('BENCHMARK') or '', 'user': build['user'],
                             'toolchain': toolchain_of(p, cores), 'options': requested_options(p, cores),
                             'comment': ('sync only' if p.get('SYNC_ONLY')
                                         else ': '.join(filter(None, ('dry run' if p.get('DRY_RUN_PIPELINE') else '', p.get('COMMENT'))))), 'top': build['url'], 'nfs': '', 'imported': ''})
    for launch in launches:
        if not launch.get('build') and not launch.get('cancelled'):
            run_list.append({'id': 'queued', 'sort': launch['time'],
                             'date': datetime.fromtimestamp(launch['time']).strftime('%Y-%m-%d %H:%M'),
                             'state': 'running', 'core': launch['params']['PRESET'],
                             'bench': launch['params']['BENCHMARK'], 'user': '',
                             'toolchain': toolchain_of(launch['params'], cores),
                             'options': requested_options(launch['params'], cores), 'comment': ('dry run, ' if launch['params'].get('DRY_RUN_PIPELINE') else '') + 'waiting in the queue',
                             'top': '', 'nfs': '', 'imported': ''})
    for tries in attempts.values():
        tries.sort(key=lambda a: a['sort'], reverse=True)
    hardware = [[n, n.replace('-', ' ')] for n in platforms]
    return {'schema': 2, 'generated_at': int(time.time()), 'generated': datetime.fromtimestamp(time.time()).strftime('%Y-%m-%d %H:%M'),
            'hardware': hardware, 'platforms': platforms, 'tree': launch_tree(tree),
            'cores': list(cores), 'benchmarks': benchmarks,
            'options': sorted(options, key=option_order) or ['O3'], 'compilers': sorted(compilers) or ['clang'],
            'attempts': attempts, 'since': since, 'versions': core_versions(cores),
            'runs': sorted((r for r in run_list if until is None or int(r['sort']) <= until), key=lambda r: r['sort'], reverse=True)}
