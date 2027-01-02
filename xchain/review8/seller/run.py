"""Run current order checks under F50. Exit nonzero on any omitted or failed test."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    base = Path(tempfile.mkdtemp(dir=args.scratch.resolve(strict=True), prefix='orders-'))
    env = dict(os.environ, S=str(base), TMPDIR=str(base), PYTHONDONTWRITEBYTECODE='1')
    for key in ('XCHAIN_BENCH8336', 'XCHAIN_FIELD_GENESIS', 'PYTHONOPTIMIZE'):
        env.pop(key, None)
    field = base / 'field'
    field.mkdir(mode=0o700)
    (field / 'outside').mkdir(mode=0o700)
    events = []
    for name, cmd, domain in (
        ('seller', ['xchain.review8.seller.check'], 0),
        ('agreement', ['xchain.review8.seller.agreement'], 0),
        ('monitor', ['xchain.review8.seller.monitor'], 0),
        ('field-order', ['xchain.review8.seller.check'], 1),
        ('handoff', ['xchain.review8.seller.handoff'], 0),
        ('watch', ['unittest', '-v', 'xchain.review4.test_watch'], 0),
        ('fixture', ['xchain.review2.field.check', 'fixture', str(field)], 1),
        ('different', ['xchain.review2.field.check', 'different', str(field)], 2),
        ('node', ['xchain.review8.seller.node'], 0),
        ('receipt', ['xchain.review8.seller.receipt'], 0),
        ('history', ['xchain.review3.seller.check_history'], 0),
    ):
        started = time.monotonic()
        config = dict(env, XCHAIN_FIELD_GENESIS=f'{domain:064x}') if domain else env
        with (base / (name + '.jsonl')).open('xb') as out, (base / (name + '.err')).open('xb') as err:
            proc = subprocess.run([sys.executable, '-B', '-m', *cmd], env=config, stdout=out, stderr=err)
        ok = proc.returncode == 0
        if name == 'watch':
            detail = (base / 'watch.err').read_text()
            ok &= 'Ran 4 tests' in detail and detail.rstrip().endswith('OK')
        else:
            ok &= (base / (name + '.jsonl')).stat().st_size > 0
        item = dict(test=name, passed=ok, code=proc.returncode, seconds=round(time.monotonic()-started, 3))
        events.append(item)
        (base / 'results.json').write_text(json.dumps(events, indent=2) + '\n')
        print(json.dumps(item), flush=True)
    if not all(e['passed'] for e in events):
        raise SystemExit(1)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    main()
