"""Cores and benchmarks, read from the flagbench preset files in ham-ci. Format: presets/README.md there."""
import json
import os
import subprocess
from pathlib import Path

PRESET_DIR = 'config/jenkins-sw/benchmark/flagbench/presets'
# Preset files that are not cores. Every other file except default.json is one.
IGNORE = ('Bigsky_spec26int_usrddp', 'Lion_spec26int_sysfpga',
          'Savanna-SN2.0_sysqemu_SPEC26int_stress-test-profiles')


def tree(files):
    """{file stem: settings} -> the cores (with their full settings) and the benchmarks."""
    default = files['default']
    first = {k: (v[0] if isinstance(v, list) and v else v) for k, v in default.items()}
    cores = {name: {**first, **settings} for name, settings in sorted(files.items())
             if name != 'default' and name not in IGNORE}
    choices = {k: v for k, v in default.items() if isinstance(v, list)}
    return {'cores': cores, 'benchmarks': list(default['BENCHMARK']), 'choices': choices}


def from_dir(path):
    return tree({p.stem: json.loads(p.read_text()) for p in Path(path).glob('*.json')})


class Repo:
    """A private clone used only for reading: files come from FETCH_HEAD, no work tree is touched."""

    def __init__(self, path, url, branch):
        self.path, self.url, self.branch = Path(path), url, branch

    def _git(self, *args):
        env = {**os.environ, 'GIT_SSH_COMMAND': 'ssh -o BatchMode=yes', 'GIT_TERMINAL_PROMPT': '0'}
        return subprocess.run(['git', '-C', str(self.path), *args], check=True, capture_output=True,
                              text=True, env=env, timeout=300).stdout

    def load(self):
        if not (self.path / '.git').is_dir():
            self.path.mkdir(parents=True, exist_ok=True)
            self._git('init', '-q')
            self._git('remote', 'add', 'origin', self.url)
        self._git('fetch', '-q', '--depth', '1', '--filter=blob:none', 'origin', self.branch)
        names = self._git('ls-tree', '--name-only', 'FETCH_HEAD', PRESET_DIR + '/').split()
        return tree({Path(n).stem: json.loads(self._git('show', f'FETCH_HEAD:{n}'))
                     for n in names if n.endswith('.json')})
