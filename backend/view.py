"""Shape the stored runs into the JSON the page (and the snapshots) use."""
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


def find_core(run, build, cores):
    for name in (run['core'], run['preset']):
        if name in cores:
            return name
    same_cpu = [n for n, c in cores.items() if c['BQEK_TARGET_CPU'] == build['cpu']]
    exact = [n for n in same_cpu if cores[n]['HWDB'] == build['hwdb']]
    found = exact or same_cpu
    return found[0] if len(found) == 1 else 'unknown'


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


def build_view(tree, runs, builds, launches, folder_of):
    cores = tree['cores']
    platforms = {name: core_platforms(settings) for name, settings in cores.items()}
    benchmarks, options, compilers, attempts, run_list = list(tree['benchmarks']), set(), set(), {}, []
    for run in runs:
        stamp = datetime.fromtimestamp(run['mtime'])
        hw_seen = set()
        for b in run['builds']:
            hw = find_core(run, b, cores)
            hw_seen.add(hw)
            options.add(b['option'])
            compilers.add(b['compiler'])
            if b['bench'] not in benchmarks:
                benchmarks.append(b['bench'])
            settings = cores.get(hw)
            modified = bool(settings) and (b['cpu'], b['hwdb']) != (settings['BQEK_TARGET_CPU'], settings['HWDB'])
            for t in b['tests']:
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
                             'toolchain': toolchain_of(p, cores),
                             'comment': ('sync only' if p.get('SYNC_ONLY')
                                         else ': '.join(filter(None, ('dry run' if p.get('DRY_RUN_PIPELINE') else '', p.get('COMMENT'))))), 'top': build['url'], 'nfs': '', 'imported': ''})
    for launch in launches:
        if not launch.get('build') and not launch.get('cancelled'):
            run_list.append({'id': 'queued', 'sort': launch['time'],
                             'date': datetime.fromtimestamp(launch['time']).strftime('%Y-%m-%d %H:%M'),
                             'state': 'running', 'core': launch['params']['PRESET'],
                             'bench': launch['params']['BENCHMARK'], 'user': '',
                             'toolchain': toolchain_of(launch['params'], cores), 'comment': ('dry run, ' if launch['params'].get('DRY_RUN_PIPELINE') else '') + 'waiting in the queue',
                             'top': '', 'nfs': '', 'imported': ''})
    for tries in attempts.values():
        tries.sort(key=lambda a: a['sort'], reverse=True)
    hardware = [[n, n.replace('-', ' ')] for n in platforms]
    return {'schema': 2, 'generated_at': int(time.time()), 'generated': datetime.fromtimestamp(time.time()).strftime('%Y-%m-%d %H:%M'),
            'hardware': hardware, 'platforms': platforms, 'tree': launch_tree(tree),
            'cores': list(cores), 'benchmarks': benchmarks,
            'options': sorted(options, key=option_order) or ['O3'], 'compilers': sorted(compilers) or ['clang'],
            'attempts': attempts, 'runs': sorted(run_list, key=lambda r: r['sort'], reverse=True)}
