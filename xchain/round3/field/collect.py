"""Poll one local field node. The second machine runs an independent copy."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time

from .common import check, journal, light, local_args, local_node, stopping


def cpu_time(text):
    days, _, rest = text.rpartition('-')
    seconds = int(days or 0)*86400
    parts = rest.split(':')
    check(2 <= len(parts) <= 3, '无法解析进程用时')
    return seconds + sum(float(v)*60**i for i, v in enumerate(reversed(parts)))


def usage(pid, data):
    check(pid > 1, '请指定本机节点进程号')
    raw = subprocess.check_output(['ps', '-ww', '-p', str(pid), '-o', 'time=', '-o', 'rss=',
                                   '-o', 'command='], env=dict(os.environ, LC_ALL='C'), text=True)
    elapsed, rss, cmd = raw.strip().split(None, 2)
    check('bitcoind' in cmd and '-xchainpq=1' in cmd.split() and
          ('-datadir=' + str(data) + ' ') in (cmd + ' '), '进程与本机节点目录不符')
    return cpu_time(elapsed), int(rss)


class Observer:
    def __init__(self, rpc, log):
        self.rpc, self.log = rpc, log
        self.seen = {light.GENESIS}
        self.active = {light.GENESIS}
        self.tip = None
        self.previous = None

    def trace(self, top, status, observed, clock=None):
        """Backfill parents after a polling gap or reorg without inventing arrival times."""
        current = top
        active = status == 'active'
        stop = self.active if active else self.seen
        while current not in stop:
            row = self.rpc('getblockheader', current)
            check(row['hash'] == current and row['height'] > 0 and
                  re.fullmatch('[0-9a-f]{64}', row['previousblockhash']), '区块头与节点不一致')
            first_tip = active and current == top and current not in self.seen
            self.log('block', hash=current, height=row['height'], parent=row['previousblockhash'],
                     stamp=row['time'], bits=row['bits'], difficulty=row['difficulty'],
                     status=status, observed_ns=observed if first_tip else None,
                     observed_mono_ns=clock if first_tip else None)
            self.seen.add(current)
            if active:
                self.active.add(current)
            current = row['previousblockhash']

    def poll(self):
        tip = self.rpc('getbestblockhash')
        observed = time.time_ns()
        if tip != self.tip:
            self.trace(tip, 'active', observed, time.monotonic_ns())
            self.log('tip', hash=tip)
            self.tip = tip

    def sample(self, now, cpu, rss):
        for side in self.rpc('getchaintips'):
            if side['status'] == 'valid-fork':
                self.trace(side['hash'], 'valid-fork', None)
        pct = None
        if self.previous is not None:
            t, total = self.previous
            check(cpu >= total and now > t, '进程时间回退，请检查节点是否重启')
            pct = round((cpu-total)*100/(now-t), 3)
        self.previous = now, cpu
        self.log('sample', cpu_pct=pct, cpu_seconds=cpu, rss_kib=rss,
                 peers=self.rpc('getconnectioncount'))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    local_args(parser)
    parser.add_argument('action', choices=('status', 'record', 'stop'))
    parser.add_argument('--role', choices=('A', 'B'))
    parser.add_argument('--pid', type=int)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    rpc = local_node(args)
    if args.action == 'stop':
        rpc('stop')
        return
    if args.action == 'status':
        head = rpc('getblockheader', rpc('getbestblockhash'))
        print(json.dumps(dict(peers=rpc('getconnectioncount'), genesis=light.GENESIS,
                              first_block=rpc('getblockhash', 1) if head['height'] else None,
                              **{k:head[k] for k in ('hash', 'height', 'bits', 'time', 'difficulty')})))
        return
    check(args.role and args.out and args.pid, '记录需要 --role、--out 和 --pid')
    usage(args.pid, args.data)
    stop = stopping()
    with journal(args.out, args.role) as log:
        reader = Observer(rpc, log)
        next_sample = 0
        while not stop.is_set():
            reader.poll()
            now = time.monotonic()
            if now >= next_sample:
                reader.sample(now, *usage(args.pid, args.data))
                next_sample = now + 5
            stop.wait(0.25)
        reader.poll()
        reader.sample(time.monotonic(), *usage(args.pid, args.data))
        reader.poll()
        log('finish', tip=reader.tip)


if __name__ == '__main__':
    main()
