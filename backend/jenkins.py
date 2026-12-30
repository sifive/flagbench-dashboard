"""The few Jenkins calls the dashboard needs, made through pyjk (its login and jumper)."""
from urllib.parse import urlparse


class Jenkins:
    def __init__(self, job):
        from pyjk import PyJK  # imported here so that offline use and tests do not need it
        self.jk = PyJK()
        self.base = self.jk.config['jenkins_url'].rstrip('/')
        self.job_url = f"{self.base}/job/{job.replace('/', '/job/')}"

    def builds(self):
        self.jk.refresh_proxy()
        tree = 'builds[number,result,building,timestamp,url,actions[parameters[name,value],causes[userName,userId]]]'
        out = []
        for b in self.jk.fetch_json_by_url(f'{self.job_url}/api/json?tree={tree}')['builds']:
            params, user = {}, ''
            for action in b.get('actions') or []:
                if not action:
                    continue
                params.update({p['name']: p.get('value') for p in action.get('parameters') or []})
                user = user or next((c.get('userName') or c.get('userId') for c in action.get('causes') or []
                                     if c.get('userId') or c.get('userName')), '')
            out.append({'number': b['number'], 'result': b['result'], 'building': b['building'],
                        'timestamp': b['timestamp'] / 1000, 'url': b['url'], 'user': user, 'params': params})
        return out

    def is_building(self, build_url):
        """True/False; False also when Jenkins no longer has the build."""
        if urlparse(build_url).hostname != urlparse(self.base).hostname:
            return False  # never send the token anywhere else
        try:
            return bool(self.jk.fetch_json_by_url(build_url.rstrip('/') + '/api/json?tree=building')['building'])
        except RuntimeError as e:
            if 'HTTP 404' in str(e):
                return False
            raise

    def launch(self, params):
        """Queue one build and return the queue item URL."""
        self.jk.refresh_proxy()
        auth = (self.jk.config['jenkins_username'], self.jk.config['jenkins_token'])
        r = self.jk.session.post(f'{self.job_url}/buildWithParameters', data=params, auth=auth,
                                 timeout=100, allow_redirects=False)
        if r.status_code != 201 or 'Location' not in r.headers:
            raise RuntimeError(f'Jenkins refused the launch (HTTP {r.status_code})')
        return r.headers['Location']

    def queue_item(self, url):
        """The build URL once the queued item has started, '' while it waits, None if cancelled or gone."""
        path = urlparse(url).path
        try:
            item = self.jk.fetch_json_by_url(self.base + path.rstrip('/') + '/api/json')
        except RuntimeError as e:
            if 'HTTP 404' in str(e):
                return None
            raise
        if item.get('cancelled'):
            return None
        return (item.get('executable') or {}).get('url', '')
