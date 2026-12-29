"""Sample only the two identified test node processes. macOS ps reports KiB."""
import argparse
import json
from pathlib import Path
import subprocess
import time

parser = argparse.ArgumentParser()
parser.add_argument('folder', type=Path)
args = parser.parse_args()
root = args.folder.resolve(strict=True)
end = time.monotonic()+3600
with (root/'samples.jsonl').open('x') as dest:
    while time.monotonic()<end:
        if (root/'stop').exists():
            break
        for chain in ('xchain-pq-fast-v4','xchain-pq-load-v4'):
            dirs = [root/chain/side/chain for side in ('a','b')]
            try:
                pids = [int((p/'bitcoind.pid').read_text().strip()) for p in dirs]
            except (ValueError,FileNotFoundError):
                continue
            if min(pids)<2 or pids[0]==pids[1]:
                raise ValueError('bad pid')
            command = ['/bin/ps','-o','pid=,rss=,%cpu=,comm=','-p',','.join(map(str,pids))]
            result = subprocess.run(command, capture_output=True, text=True)
            values = {}
            for line in result.stdout.splitlines():
                pid,mem,cpu,executable = line.strip().split(None,3)
                if Path(executable).name != 'bitcoind' or int(pid) not in pids:
                    raise ValueError('not the requested test node')
                values['ab'[pids.index(int(pid))]] = [int(mem)*1024, float(cpu)]
            if len(values)==2:
                print(json.dumps(dict(ns=time.time_ns(), chain=chain, **values)),file=dest,flush=True)
        time.sleep(.12)
    else:
        raise TimeoutError('local sampler expired')
