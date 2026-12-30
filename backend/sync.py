"""Gather Jenkins and NFS into the store."""
import time
from pathlib import Path

from . import imports, rundir


class Syncer:
    def __init__(self, store, jenkins, nfs_root, job, web_root, manifest):
        self.store, self.jenkins = store, jenkins
        self.nfs_root, self.web_root = Path(nfs_root), web_root.rstrip('/')
        self.job = job
        self.job_dir = self.nfs_root / job
        self.manifest = manifest
        self.job_path = '/job/' + job.replace('/', '/job/') + '/'

    def sync(self):
        """Return a list of problems; an empty list means everything was read."""
        problems = []
        if self.jenkins:
            try:
                for b in self.jenkins.builds():
                    self.store.put('build', b['number'], b)
                self._follow_launches()
                self.store.put('meta', 'jenkins_ok', time.time())
            except Exception as e:  # keep serving what is stored
                problems.append(f'Jenkins: {e}')
        jenkins_ok = bool(self.store.get('meta', 'jenkins_ok'))
        if not self.job_dir.parent.is_dir():
            return problems + [f'NFS: {self.job_dir.parent} is not readable']
        wanted = {p.name: (p, None) for p in self.job_dir.glob('*') if p.is_dir()}
        for entry in imports.load(self.manifest):
            source = self.job_dir.parent / entry['from']
            moved = self.job_dir / entry['name']
            wanted[entry['name']] = (moved if moved.is_dir() else source, entry)
        for name, (folder, entry) in sorted(wanted.items()):
            try:
                if folder.is_dir():
                    self._sync_run(name, folder, entry, jenkins_ok, problems)
            except Exception as e:  # one bad folder must not stop the others
                problems.append(f'{name}: {type(e).__name__}: {e}')
        return problems

    def _sync_run(self, name, folder, entry, jenkins_ok, problems):
        old = self.store.get('run', name)
        builds = self.store.all('build').values()
        mine = [b for b in builds if self._folder_of(b, [name]) == name and entry is None]
        running = any(b['building'] for b in mine)
        if old and old['final'] and old['folder'] == str(folder) and not running:
            return  # finished runs do not change until a rerun starts
        glob = rundir.read_json(folder / 'top' / 'GLOBAL_CONFIG.json') or {}
        top = glob.get('TOP_BUILD_URL', '')
        unsure = False  # Jenkins should know whether the run is still going, but could not be asked
        if not mine and self.jenkins:
            if top:  # an imported run, or one Jenkins did not list: ask about its own build
                try:
                    running = self.jenkins.is_building(top)
                except Exception as e:
                    problems.append(f'Jenkins: {e}')
                    unsure = True
            else:
                unsure = not jenkins_ok
        if unsure and old:
            if old['folder'] == str(folder):
                return  # keep the last known status rather than guess
            running, unsure = old['running'], False  # moved: read it again from the new place
        run = rundir.parse(folder, running or unsure)
        if run is None:
            return
        rel = folder.relative_to(self.nfs_root)
        run.update(id=name, folder=str(folder), web=f'{self.web_root}/{rel}',
                   core=entry['core'] if entry else '', imported=entry['from'] if entry else '',
                   running=running, final=bool(self.jenkins) and not (running or unsure))
        self.store.put('run', name, run)

    def _folder_of(self, build, names=None):
        """The run folder a Jenkins build writes into."""
        rerun = str(build['params'].get('RERUN_BUILD_ID') or '').replace('#', '').strip()
        if rerun:
            return rerun
        names = names if names is not None else self.store.all('run')
        return next((n for n in names if n.endswith(f"_{build['number']}")), '')

    def _follow_launches(self):
        for key, launch in self.store.all('launch').items():
            if launch.get('build') or launch.get('cancelled'):
                continue
            url = self.jenkins.queue_item(launch['queue'])
            if url:
                launch['build'] = url
            elif url is None:
                launch['cancelled'] = True
            self.store.put('launch', key, launch)
