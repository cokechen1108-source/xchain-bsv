"""Compare two SDKs and, optionally, the pre-change Python SDK. No keys or network."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from xchain.m2 import sdk

HEADER = '版本、输入标记或高度不匹配'
OUTPUT = '收款、找零或手续费错误'


def result(module, plan):
    try:
        module.quote(plan)
    except ValueError as err:
        return str(err)
    return 'OK'


def cases():
    buyer, seller = (sdk.public_address(octet * 1312) for octet in ('01', '02'))
    source = dict(address=sdk.joint_address(buyer, seller), value=1000000, txid='ab'*32, vout=0)
    refund = sdk.refund(source, buyer, 1000, 520)
    paid = sdk.cumulative(source, seller, 50000, 1000)
    yield 'refund', refund, 'OK'
    yield 'zero-margin', sdk.refund(source, buyer, 1000, 520, 0), 'OK'
    yield 'cumulative', paid, 'OK'
    for key, options in [('version', [2, 0, True]), ('sequence', [1, 0, 0xffffffff]),
                         ('locktime', [563, 0, 500000000]), ('expectedHeight', [521, 0]),
                         ('margin', [0, 7, -1, 500000000, False])]:
        for value in options:
            yield f'{key}={value}', dict(refund, **{key: value}), HEADER
    for key, value in [('address', seller), ('value', refund['outputs'][0]['value'] - 1)]:
        plan = deepcopy(refund)
        plan['outputs'][0][key] = value
        yield key, plan, OUTPUT
    yield 'rate', dict(refund, rate=1001), OUTPUT
    yield 'cumulative-sequence', dict(paid, sequence=0xfffffffe), HEADER
    yield 'cumulative-boolean', dict(paid, locktime=False), HEADER


def main():
    rows = list(cases())
    with TemporaryDirectory() as tmp:
        js = Path(tmp)/'check.mjs'
        subprocess.run([Path(os.environ['NODE_MODULES'])/'esbuild/bin/esbuild',
                        Path(__file__).with_suffix('.mjs'), '--bundle', '--platform=node',
                        '--format=esm', '--log-level=error', '--outfile='+str(js)], check=True)
        browser = json.loads(subprocess.check_output(
            ['node', js], text=True, input=json.dumps([p for _, p, _ in rows])))
    assert len(browser) == len(rows)
    old = None
    if 'BASE_SDK' in os.environ:
        spec = spec_from_file_location('xchain.m2.sdk.before', os.environ['BASE_SDK'])
        old = module_from_spec(spec)
        spec.loader.exec_module(old)
    checks = []
    for (name, plan, expected), web in zip(rows, browser):
        actual = result(sdk, plan)
        assert actual == expected, (name, actual, expected)
        assert (web == 'OK') == (actual == 'OK'), name
        before = result(old, plan) if old else None
        if old:
            assert (before == 'OK') == (actual == 'OK'), name
        checks.append(dict(case=name, python=actual, browser=web, before=before))
    print(json.dumps(dict(accepted=browser.count('OK'), rejected=len(rows)-browser.count('OK'),
                          checks=checks), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    main()
