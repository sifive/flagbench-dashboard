import json
import tempfile
import threading
import urllib.error
import urllib.request
import unittest
from pathlib import Path

from backend import launch, presets, publish, rundir, view
from backend.runqueue import RunQueue
from backend.server import App, serve
from backend.store import Store
from backend.sync import Syncer

TREE = presets.tree({
    'default': {'BQEK_TARGET_CPU': 'cheetah', 'HWDB': 'd', 'QEMU': True, 'FPGA': False, 'BIGSKY': False,
                'BENCHMARK': ['spec2026/intrate', 'geekbench5']},
    'Lion-R2': {'BQEK_TARGET_CPU': 'lion', 'HWDB': 'l', 'FPGA': True}, 'Cheetah-R1': {'HWDB': '', 'BIGSKY': True},
    'Cheetah-R2': {}, 'Lion_spec26int_sysfpga': {}})


def write(path, text=''):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text))


def make_run(folder, job='Regression', number=1):
    build = 'lion-x-p1'
    write(folder / 'top/GLOBAL_CONFIG.json', {'TOP_BUILD_URL': f'https://j/job/{job}/{number}/'})
    write(folder / 'top/BUILD_CONFIG.json', {
        'BQEK_TARGET_CPU': 'lion', 'BQEK_TARGET_TOOLCHAIN': 'clang-rv64', 'BQEK_TARGET_BENCH': 'spec2026/intrate',
        'BUILD_VARIANTS': {build: {'BQEK_TARGET_OPTION': 'compiler-flags/stress-test-profile-1'}}})
    write(folder / 'top/TEST_CONFIG.json', {'TEST_SEQUENCE': [
        {f'{build}:qmp-qemu-nbd': {'TEST_CASE_GROUP': {'g': ''}}},
        {f'{build}:auto': {'TESTBED_CONFIG': {'name': 'a_b_bigsky-localhost'}, 'TEST_CASE_GROUP': {'h': ''}}}]})
    return build


class Status(unittest.TestCase):
    def test_first_match_wins(self):
        for done, slack, running, want in (
                (True, ('counts', 2, 0), True, 'passed'), (False, ('counts', 14, 13), True, 'partial'),
                (False, ('counts', 14, 0), False, 'failed'), (False, ('na',), True, 'error'),
                (False, ('starting',), True, 'running'), (False, None, False, 'noresult')):
            self.assertEqual(rundir.job_state(done, slack, running)['state'], want)

    def test_slack_counts_with_backticks(self):
        with tempfile.TemporaryDirectory() as d:
            write(Path(d) / 's', '- b: qmp-qemu-nbd: x 14/13/`1`/0\n')
            self.assertEqual(rundir.read_slack(Path(d) / 's'), ('counts', 14, 13))
            write(Path(d) / 's', '- b: 2/0/`1`/1 (make error)\n')
            self.assertEqual(rundir.read_slack(Path(d) / 's'), ('counts', 2, 0))

    def test_bigsky_files_use_the_testbed_suffix_and_failed_build_blocks_tests(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            build = make_run(run)
            write(run / f'builder/{build}/latest/done')
            write(run / f'slack/test_{build}_qmp-qemu-nbd_g.txt', 'x 2/1/1/0')
            write(run / f'tester/{build}/bigsky-localhost_h/latest/done')
            tests = rundir.parse(run, False)['builds'][0]['tests']
            self.assertEqual([(t['platform'], t['state']) for t in tests],
                             [('sysqemu', 'partial'), ('bigsky', 'passed')])
            (run / f'builder/{build}/latest/done').unlink()
            write(run / f'slack/build_{build}.txt', '- b: 2/0/2/0')
            states = [t['state'] for t in rundir.parse(run, False)['builds'][0]['tests']]
            self.assertEqual(states, ['buildfailed', 'buildfailed'])


class NeverStarted(unittest.TestCase):
    def test_tests_after_a_failed_sysqemu_are_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            build = make_run(run)
            write(run / f'slack/test_{build}_qmp-qemu-nbd_g.txt', 'x 2/0/2/0')
            data = {**rundir.parse(run, True), 'id': 'r', 'web': 'w', 'imported': '', 'core': 'Lion-R2', 'running': True}
            keys = view.build_view(TREE, [data], [], [], lambda b, names: '')['attempts']
            self.assertEqual([k.rsplit('|', 1)[1] for k in keys], ['sysqemu'])


class Sync(unittest.TestCase):
    def test_imported_run_is_read_before_and_after_the_move(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            job = d / 'nfs/x/flagbench'
            make_run(job / 'doog/2026-01-01_7', 'doog', 7)
            make_run(job / 'Bob/2026-01-02_8', 'Bob', 8)
            write(d / 'imports.json', {'runs': [{'from': 'doog/2026-01-01_7', 'core': 'Lion-R2'}]})
            store = Store(d / 'db')
            syncer = Syncer(store, None, d / 'nfs', 'x/flagbench/Regression', 'https://web', d / 'imports.json')
            self.assertEqual(syncer.sync(), [])
            self.assertEqual(list(store.all('run')), ['2026-01-01_7'])  # Bob is not tracked
            (job / 'Regression').mkdir()
            (job / 'doog/2026-01-01_7').rename(job / 'Regression/2026-01-01_7')
            syncer.sync()
            run = store.get('run', '2026-01-01_7')
            self.assertIn('/Regression/', run['folder'])
            self.assertEqual(run['core'], 'Lion-R2')
            data = view.build_view(TREE, [run], [], [], syncer._folder_of)
            self.assertIn('Lion-R2|spec2026/intrate|stress-test-profile-1|clang|sysqemu', data['attempts'])


class Launch(unittest.TestCase):
    def test_one_request_per_benchmark_with_only_changes(self):
        got = launch.requests(TREE, 'Lion-R2', ['spec2026/intrate', 'geekbench5'], {'FPGA': 'true', 'DATASET': ''})
        self.assertEqual(got, [{'PRESET': 'Lion-R2', 'BENCHMARK': b, 'FPGA': 'true'}
                               for b in ('spec2026/intrate', 'geekbench5')])

    def test_refused_combinations(self):
        for preset, fields in (('Cheetah-R2', {'FPGA': 'true'}), ('Lion-R2', {'BIGSKY': 'true'}),
                               ('Lion_spec26int_sysfpga', {}), ('Cheetah-R2', {'QEMU': 'false'}),
                               ('Lion-R2', {'PIPELINE_BRANCH': 'x'})):
            with self.assertRaises(ValueError):
                launch.requests(TREE, preset, ['geekbench5'], fields)


class Tree(unittest.TestCase):
    def test_nodes_come_from_the_presets(self):
        tree = presets.tree({
            'default': {'BQEK_TARGET_TOOLCHAIN': ['clang-rv64', 'gcc-rv64'], 'BENCHMARK': ['geekbench5']},
            'Cheetah-R1': {'BIGSKY': True}, 'Cheetah-R2': {},
            'Lion-R2': {'FPGA': True}, 'Bigsky_spec26int_usrddp': {}})
        nodes = view.launch_tree(tree)
        self.assertEqual([(n['core'], n['platforms']) for n in nodes],
                         [('Cheetah-R1', ['sysqemu', 'bigsky']), ('Cheetah-R2', ['sysqemu']),
                          ('Lion-R2', ['sysqemu', 'fpga'])])
        self.assertEqual(nodes[2]['defaults']['BQEK_TARGET_TOOLCHAIN'], 'clang-rv64')

    def test_a_dry_run_can_be_followed_by_toolchain(self):
        params = {'PRESET': 'Lion-R2', 'BENCHMARK': 'geekbench5', 'DRY_RUN_PIPELINE': True,
                  'BQEK_TARGET_TOOLCHAIN': 'gcc-rv64'}
        build = {'number': 1, 'params': params, 'timestamp': 1, 'url': 'https://j/1/', 'user': '',
                 'building': True, 'result': None}
        row = view.build_view(TREE, [], [build], [], lambda b, names: '')['runs'][0]
        self.assertEqual((row['state'], row['toolchain']), ('running', 'gcc'))

    def test_popup_values_cannot_carry_shell_characters(self):
        for name, value in (('HWDB', "https://artifactory.internal.sifive.com/a'; id; '"),
                            ('BQEK_BRANCH', 'x y'), ('BQEK_EXTRA_OPTION', '$(id)'),
                            ('BQEK_TARGET_OPTION_PRESET', 'custom')):
            with self.assertRaises(ValueError):
                launch.requests(TREE, 'Lion-R2', ['geekbench5'], {name: value})


class FakeJenkins:
    def __init__(self):
        self.sent = []

    def launch(self, params):
        self.sent.append(params)
        return 'https://j/queue/item/1/'

class Queue(unittest.TestCase):
    def test_oldest_first_and_a_cancelled_run_never_starts(self):
        with tempfile.TemporaryDirectory() as d:
            sent = []
            queue = RunQueue(Path(d) / 'q.json', sent.append)
            for name in ('a', 'b', 'c'):
                queue.add(name, name)
            self.assertGreater(queue.start_due(), 9)  # still inside the wait
            second = queue.list()[1]['id']
            self.assertTrue(queue.cancel(second))
            self.assertFalse(queue.cancel(second))
            queue = RunQueue(Path(d) / 'q.json', sent.append)  # as after a restart
            queue.start_due(now=float('inf'))
            self.assertEqual((sent, queue.list()), (['a', 'c'], []))


class Publish(unittest.TestCase):
    def test_only_the_page_and_its_data_are_published(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for name in (*publish.PAGE, 'favicon_io/a.png', 'imports.json', 'var/flagbench.db'):
                write(d / 'app' / name, name)
            write(d / 'app/data/flagbench-2026-01-01_000000.json', {})
            store = Store(d / 'db')
            syncer = Syncer(store, None, d, 'x/Regression', 'https://web', d / 'none.json')
            app = App(d / 'app', d / 'app/data', store, syncer, lambda: TREE)
            app.tree = TREE
            publish.publish(app, d / 'web')
            got = sorted(str(p.relative_to(d / 'web')) for p in (d / 'web').rglob('*') if p.is_file())
            self.assertEqual(got, ['api/current', 'api/snapshots', 'app.js', 'data/flagbench-2026-01-01_000000.json',
                                   'favicon_io/a.png', 'index.html', 'style.css'])
            current = json.loads((d / 'web/api/current').read_text())
            self.assertEqual((current['static'], current['launch']), (True, False))


class Snapshots(unittest.TestCase):
    def test_a_snapshot_resets_status_and_reports_version_changes(self):
        def tree(version, hwdb):
            return presets.tree({'default': {
                'LINUX_TOOLCHAIN_DIR': f'/t/toolsuite-{version}-x', 'HWDB': f'https://a/{hwdb}.json',
                'BQEK_TARGET_CPU': 'lion', 'BENCHMARK': ['spec2026/intrate']}, 'Lion-R2': {}})

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            make_run(d / 'nfs/x/Regression/2026-01-01_1')
            store = Store(d / 'db')
            syncer = Syncer(store, None, d / 'nfs', 'x/Regression', 'https://web', d / 'none.json')
            syncer.sync()
            app = App(d, d / 'data', store, syncer, lambda: None)
            app.tree = tree('5.0.3', 'a')
            self.assertTrue(app.current()['attempts'])
            app.save_snapshot()
            self.assertEqual((app.current()['attempts'], app.current()['changes']), ({}, []))
            self.assertFalse(app.snapshot_due())
            app.tree = tree('5.0.4', 'b')
            self.assertEqual(app.current()['changes'],
                             ['Lion R2 toolchain: 5.0.3 → 5.0.4', 'Lion R2 HWDB: a.json → b.json'])


class Server(unittest.TestCase):
    def test_launch_and_files_stay_inside_the_app(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            jenkins = FakeJenkins()
            store = Store(d / 'db')
            syncer = Syncer(store, jenkins, d, 'x/Regression', 'https://web', d / 'none.json')
            app = App(d, d / 'data', store, syncer, lambda: TREE)
            app.tree = TREE
            server = serve(app, '127.0.0.1', 0)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'

            def status(path, body=None, **headers):
                data = None if body is None else json.dumps(body).encode()
                try:
                    with urllib.request.urlopen(urllib.request.Request(base + path, data, headers)) as r:
                        return r.status
                except urllib.error.HTTPError as e:
                    return e.code

            body = {'preset': 'Lion-R2', 'benchmarks': ['geekbench5'], 'fields': {}}
            mine = {'X-Flagbench': '1'}
            self.assertEqual(status('/api/launch', body), 403)
            self.assertEqual(jenkins.sent, [])
            self.assertEqual(status('/api/launch', body, **mine), 200)
            self.assertEqual(jenkins.sent, [])  # waiting in the queue
            self.assertIsNone(app.queue.start_due(now=float('inf')))
            self.assertEqual(jenkins.sent, [{'PRESET': 'Lion-R2', 'BENCHMARK': 'geekbench5'}])
            app.dry_run = True
            self.assertEqual(status('/api/launch', body, **mine), 200)
            app.queue.start_due(now=float('inf'))
            self.assertEqual(jenkins.sent[-1]['DRY_RUN_PIPELINE'], 'true')
            self.assertEqual([r['state'] for r in app.current()['runs']], ['running', 'running'])
            app.busy, app.synced_at = False, 0
            app.wake.clear()
            self.assertEqual(status('/api/current'), 200)
            self.assertTrue(app.wake.is_set())  # old data: a visit asks for a sync
            app.busy, app.synced_at = False, 10 ** 12
            app.wake.clear()
            status('/api/current')
            self.assertFalse(app.wake.is_set())  # fresh data: the cache is served as is
            for path in ('/data/../db', '/favicon_io/../db', '/db', '/flagbench-dashboard.py'):
                self.assertEqual(status(path), 404)


if __name__ == '__main__':
    unittest.main()
