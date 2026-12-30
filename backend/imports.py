"""The list of pre-Regression runs (imports.json)."""
import json
from pathlib import Path


def load(path):
    """Return the entries, each with `name`: the folder name it has (or will have) under Regression."""
    if not Path(path).is_file():
        return []
    entries = json.loads(Path(path).read_text())['runs']
    for e in entries:
        e['name'] = e.get('to') or e['from'].split('/')[-1]
    names = [e['name'] for e in entries]
    clashes = sorted({n for n in names if names.count(n) > 1})
    if clashes:
        raise ValueError(f'imports.json: two runs would get the folder name {clashes}; set "to" on one')
    return entries
