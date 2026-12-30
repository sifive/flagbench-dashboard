"""Check a launch request and turn it into one Jenkins parameter set per benchmark."""
import re

from .view import core_platforms

BOOLEANS = ('QEMU', 'FPGA', 'BIGSKY')
SWITCHES = ('FPGA_PARALLEL_TESTS',)  # true/false, but not a platform
TEXT = {'STRESS_TEST_PROFILE_ID': r'all|\d+(,\d+)*', 'DATASET': r'train|ref|test',
        'EXEC_TIMEOUT': r'\d+', 'COMMENT': r'[^\r\n]{0,200}',
        # The pipeline puts these into shell and make command lines: no quotes or shell characters.
        'BQEK_TARGET_TOOLCHAIN': r'clang-rv64|gcc-rv64',
        'BQEK_TARGET_OPTION_PRESET': r'compiler-flags/stress-test-profiles|O3|custom',
        'BQEK_CUSTOM_TARGET_OPTION': r'[\w./-]{1,100}', 'BQEK_EXTRA_OPTION': r'[\w.,=+/ -]{1,200}',
        'BQEK_BRANCH': r'\w[\w./-]{0,100}',
        'HWDB': r'https://artifactory\.internal\.sifive\.com/[\w./-]{1,200}'}


def requests(tree, preset, benchmarks, fields):
    core = tree['cores'].get(preset)
    if core is None:
        raise ValueError(f'unknown core {preset!r}')
    if not benchmarks or any(b not in tree['benchmarks'] for b in benchmarks):
        raise ValueError('pick at least one benchmark from the list')
    send = {}
    for name, value in fields.items():
        value = str(value).strip()
        if value == '':
            continue  # omitted fields use the preset or default value
        if name in BOOLEANS + SWITCHES and value in ('true', 'false'):
            send[name] = value
        elif name in TEXT and re.fullmatch(TEXT[name], value):
            send[name] = value
        else:
            raise ValueError(f'bad value for {name}')
    if send.get('BQEK_TARGET_OPTION_PRESET') == 'custom' and 'BQEK_CUSTOM_TARGET_OPTION' not in send:
        raise ValueError('a custom option preset needs a custom option')
    on = {n: send.get(n, 'true' if core[n] else 'false') == 'true' for n in BOOLEANS}
    for name, platform in (('FPGA', 'fpga'), ('BIGSKY', 'bigsky')):
        if on[name] and platform not in core_platforms(core):
            raise ValueError(f'{preset} cannot run on {platform}')
    if not any(on.values()):
        raise ValueError('every platform is switched off')
    return [{'PRESET': preset, 'BENCHMARK': b, **send} for b in dict.fromkeys(benchmarks)]
