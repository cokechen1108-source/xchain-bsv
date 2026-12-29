"""Observe only the two bitcoind processes in an isolated, tester-owned run."""
import argparse
from pathlib import Path
import json
import subprocess
import time


def resident(folder):
    sides = {}
    for side in ('a', 'b'):
        pid = int((folder / side / 'xchain-pq-fast-v3' / 'bitcoind.pid').read_text().strip())
        if pid < 2:
            raise ValueError('node pid')
        data = subprocess.check_output(['/bin/ps', '-o', 'rss=,comm=', '-p', str(pid)], text=True)
        kib, name = data.strip().split(None, 1)
        if Path(name).name != 'bitcoind' or int(kib) <= 0:
            raise ValueError('not a running test node')
        sides[side] = int(kib)*1024
    # macOS Python 3.9 monotonic clocks use different process origins.
    return dict(unix_ns=time.time_ns(), **sides)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('run', type=Path)
    run = cli.parse_args().run.resolve(strict=True)
    limit = time.monotonic()+240
    with (run/'rss.jsonl').open('x') as dest:
        while time.monotonic() < limit and not (run/'stop').exists():
            if (run/'ready').exists():
                print(json.dumps(resident(run)), file=dest, flush=True)
                time.sleep(0.5)
            else:
                time.sleep(0.15)
    if not (run/'stop').exists():
        raise TimeoutError('sampling window')
    (run/'sampled').touch(exist_ok=False)
