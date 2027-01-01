"""Isolated Linux load-chain capacity tests. Each live case owns two new nodes.

shape only signs small fixtures. pool uses the real software pool and miner.
exact/over submit directly to A, independently of the pool's mandatory headroom.
Use a separate, empty private scratch directory and an independently verified
daemon digest for each live run. Never replay a failed or ambiguous submission.
"""

import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import resource
import shutil
import signal
import stat
import sys
import tempfile
from time import monotonic, time

from xchain.m2.mining import standard, stratum
from xchain.m2.pq_network import LOAD_NAME, LOAD_HASH
from xchain.m3.chain import read_block
from xchain.m3.local import LocalNode
from xchain.review5 import blocks
from xchain.review5.blocks import lab, log, observed, peer_stats
from xchain.review7.core.full_route import run_pool


GIB = 1 << 30
LIMIT = 1_000_000_000
POOL_LIMIT = LIMIT - 1000
# The journaling assembler starts at 1,000 bytes and stops on >= POOL_LIMIT.
# The actual header, CompactSize count and reward occupy 80 + 3 + 133.
FRAMING = 216
TARGET = {'pool': POOL_LIMIT - 1000 - 1 + FRAMING,
          'exact': LIMIT, 'over': LIMIT + 1}
COUNT = 6116
HEIGHT = COUNT + 505
PAYMENTS = 2047
MEMO = 65536


class FixtureError(AssertionError):
    """Only fixed, non-sensitive diagnostic strings from this tool."""


def check(ok, label):
    if not ok:
        raise FixtureError(label)


def memo_size(case):
    reduction = blocks.load_size(COUNT) - TARGET[case]
    # CompactSize goes from five bytes to three when the last memo shrinks.
    last = MEMO - reduction + 2
    check(253 <= last < MEMO and 0 < COUNT <= 8336, 'unexpected transaction shape')
    return last


def measure(case, key, other):
    """Check the full target by materializing only two signed transactions."""
    pay = lab.keylock(other)
    sizes = []
    for n, memo in [(0, MEMO), (COUNT - 1, memo_size(case))]:
        wire = blocks.spend(key, lab.FIRST_REWARD + n, PAYMENTS, pay, memo)
        standard.check_outputs(wire)
        check(len(standard.outputs(wire)) == PAYMENTS + 1 and len(wire) < 1_000_000,
              'transaction limits')
        sizes.append(len(wire))
    owner = lab.keylock(key)
    cb = (stratum.make_coinbase(HEIGHT + 1, owner, lab.REWARD + 10000 * COUNT, b'test')
          if case == 'pool' else lab.coinbase(HEIGHT + 1, owner))
    overhead = 80 + len(lab.count(COUNT + 1)) + len(cb)
    total = overhead + (COUNT - 1) * sizes[0] + sizes[1]
    check(overhead == FRAMING and sizes[0] == blocks.LOAD_TX_SIZE and total == TARGET[case],
          'signed fixture does not match target')
    log('shape', mode=case, measuredBlock=False, targetBytes=total, count=COUNT,
        framing=overhead, regularTxBytes=sizes[0], lastTxBytes=sizes[1],
        lastMemoBytes=memo_size(case), checks=COUNT, outputsPerTx=PAYMENTS + 1)
    return sizes


def available_memory(proc=Path('/proc'), cgroups=Path('/sys/fs/cgroup')):
    """Use the tightest visible Linux memory limit. Do not count swap."""
    line, = (line for line in (proc/'meminfo').read_text().splitlines()
             if line.startswith('MemAvailable:'))
    available = int(line.split()[1]) * 1024
    limit, _ = resource.getrlimit(resource.RLIMIT_AS)
    if limit != resource.RLIM_INFINITY:
        available = min(available, limit)
    for row in (proc/'self/cgroup').read_text().splitlines():
        _, controllers, relative = row.split(':', 2)
        if controllers == '':
            base, ceiling, usage = cgroups, 'memory.max', 'memory.current'
        elif 'memory' in controllers.split(','):
            base, ceiling, usage = cgroups/'memory', 'memory.limit_in_bytes', 'memory.usage_in_bytes'
        else:
            continue
        check('..' not in Path(relative).parts, 'unresolved cgroup path')
        group = base / relative.lstrip('/')
        check(group.is_dir(), 'cannot check cgroup limits')
        while True:
            if (group/ceiling).is_file():
                cap = (group/ceiling).read_text().strip()
                if cap != 'max':
                    available = min(available, int(cap) - int((group/usage).read_text()))
            if group == base:
                break
            group = group.parent
    return available


def resources(path, stage):
    free, memory = shutil.disk_usage(path).free, available_memory()
    log('resources', stage=stage, freeBytes=free, availableMemory=memory)
    # Conservative gates for an isolated guest, not an observed peak or a
    # replacement for host-side checks (including any concurrent experiments).
    disk_gib, ram_gib = {'start': (44, 64), 'submit': (40, 48),
                         'readback': (24, 12), 'stop': (20, 0)}[stage]
    check(free > disk_gib * GIB, 'insufficient disk space')
    check(memory >= ram_gib * GIB, 'insufficient available memory')


def preflight(base, daemon, expected):
    check(sys.platform == 'linux' and sys.maxsize > 2**32, 'live tests require 64-bit Linux')
    check(base.is_absolute() and base.resolve(strict=True) == base and base.is_dir()
          and base.stat().st_uid == os.geteuid() and stat.S_IMODE(base.stat().st_mode) == 0o700
          and not any(base.iterdir()), 'need a new empty private scratch directory')
    check(daemon.is_absolute() and daemon.is_file() and os.access(daemon, os.X_OK),
          'expected an absolute executable path')
    digest = sha256()
    with daemon.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    check(digest.hexdigest() == expected, 'unexpected daemon digest')
    resources(base, 'start')


def prepare(a, case, key, other, sizes):
    lock, pay = lab.keylock(key), lab.keylock(other)
    check(a('getblockcount') == 0 and not a('getrawmempool'), 'new chain required')
    start = monotonic()
    lab.EPOCH = int(time()) - 120 * (HEIGHT + 1)
    for _ in range(HEIGHT):
        parent = lab.mine(a, lock)
    log('funded', height=HEIGHT, parent=parent, seconds=monotonic()-start)
    start = monotonic()
    ids, direct, batch = set(), [], []
    for n in range(COUNT):
        h = lab.FIRST_REWARD + n
        txid = lab.txid(lab.coinbase(h, lock))
        coin = a('gettxout', txid, 0, False)
        check(coin['coinbase'] and coin['confirmations'] >= 501 and
              coin['scriptPubKey']['hex'] == lock.hex() and
              round(coin['value'] * 100000000) == lab.REWARD, 'invalid source')
        last = n == COUNT - 1
        raw = blocks.spend(key, h, PAYMENTS, pay, memo_size(case) if last else MEMO)
        check(len(raw) == sizes[int(last)], 'unexpected transaction size')
        identity = lab.txid(raw)
        ids.add(identity)
        if case != 'pool':
            direct.append(raw)
            continue
        batch.append((identity, raw.hex()))
        if len(batch) == 10 or last:
            replies = a([hexdata for _, hexdata in batch])
            check(len(replies) == len(batch) and all(
                reply['error'] is None and reply['result'] == row[0]
                for reply, row in zip(replies, batch)), 'transaction admission failed')
            batch.clear()
    check(len(ids) == COUNT and set(a('getrawmempool')) == (ids if case == 'pool' else set()),
          'unexpected transaction pool')
    log('prepared', mode=case, seconds=monotonic()-start, ordinary=case == 'pool',
        count=len(ids), pool=blocks.memory(a))
    return parent, ids, direct


def submit_direct(a, case, parent, key, transactions):
    check(case in ('exact', 'over') and len(transactions) == COUNT, 'direct mode only')
    expected, raw = lab.block(HEIGHT + 1, parent, lab.keylock(key), transactions)
    transactions.clear()
    check(len(raw) == TARGET[case] and lab.txid(raw[:80]) == expected, 'mis-sized candidate')
    digest = sha256(raw).hexdigest()
    log('candidate', mode=case, block=expected, size=len(raw), sha256=digest, poolJob=False)
    start = monotonic()
    result = a('submitblock', raw.hex())
    check(result == ('bad-blk-length' if case == 'over' else None), 'unexpected submit result')
    log('submit', mode=case, seconds=monotonic()-start, submissions=1, result=result)
    return expected, digest


def verify_tips(a, b, height, expected):
    for rpc in (a, b):
        check(rpc('getblockcount') == height and rpc('getbestblockhash') == expected
              and rpc('getblockhash', height) == expected, 'wrong tip')


def readback(a, b, root, brpc, parent, ids, expected, digest, size, before):
    start = monotonic()
    lab.wait(lambda: b('getbestblockhash') == expected, 'peer did not synchronize', 180)
    verify_tips(a, b, HEIGHT + 1, expected)
    delta = peer_stats(b).get('block', 0) - before
    check(delta == size + 24, 'expected full block relay')
    log('peer', blockMessageBytes=delta, submittedToB=False, waitSeconds=monotonic()-start)
    resources(root, 'readback')
    for label, rpc in [('A', a), ('B', b)]:
        start = monotonic()
        raw = bytes.fromhex(rpc('getblock', expected, 0))
        check(len(raw) == size and sha256(raw).hexdigest() == digest, 'block mismatch')
        log('readback', node=label, block=expected, size=len(raw), sha256=digest,
            height=HEIGHT + 1, seconds=monotonic()-start)
        del raw
    start = monotonic()
    with closing(LocalNode(root/'B', brpc)) as reader:
        block_id, decoded = read_block(reader, HEIGHT + 1, parent)
    check(block_id == expected and len(decoded) == len(ids) + 1
          and {tx for tx, _ in decoded[1:]} == ids, 'index mismatch')
    log('index', block=block_id, count=len(decoded), merkle=True, sameIds=True,
        seconds=monotonic()-start)


def exercise(root, daemon, case, key, other, sizes):
    first, second, arpc, brpc = lab.ports(4)
    peaks = {}
    with observed(daemon, root/'A', first, None, arpc, peaks) as a:
        check(stratum.block_limit(a) == POOL_LIMIT, 'unexpected pool limit')
        parent, ids, direct = prepare(a, case, key, other, sizes)
        with observed(daemon, root/'B', second, first, brpc, peaks) as b:
            lab.wait(lambda: b('getbestblockhash') == parent, 'initial synchronization', 180)
            verify_tips(a, b, HEIGHT, parent)
            peer_stats(a)
            before = peer_stats(b).get('block', 0)
            check(not b('getrawmempool'), 'receiver must start empty')
            resources(root, 'submit')
            if case == 'pool':
                block, digest = run_pool(root, arpc, key, ids, parent, HEIGHT, TARGET[case])
            else:
                block, digest = submit_direct(a, case, parent, key, direct)
            if case == 'over':
                verify_tips(a, b, HEIGHT, parent)
                check(peer_stats(b).get('block', 0) == before, 'rejected block relayed')
                log('rejection', reason='bad-blk-length', unchangedTips=True,
                    parent=parent, height=HEIGHT, submittedToB=False)
            else:
                readback(a, b, root, brpc, parent, ids, block, digest, TARGET[case], before)
    check(all(peaks.get(label, 0) > 0 for label in ('A', 'B')), 'missing node RSS')
    resources(root, 'stop')
    log('shutdown', stopped=True, peakRssBytes=peaks, disk=blocks.disk(root),
        controllerRssBytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)


def interrupted(*_):
    raise KeyboardInterrupt


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('case', choices=('shape', *TARGET))
    cli.add_argument('--scratch', type=Path)
    cli.add_argument('--daemon', type=Path)
    cli.add_argument('--sha256')
    args = cli.parse_args()
    check(__debug__ and not lab.FIELD and not stratum.FIELD and lab.LOAD == '1'
          and lab.CHAIN == LOAD_NAME and lab.GENESIS == LOAD_HASH and lab.HOST == '127.0.0.1',
          'load chain only')
    os.umask(0o077)
    with closing(lab.Key()) as key, closing(lab.Key()) as other:
        if args.case == 'shape':
            for case in TARGET:
                measure(case, key, other)
            return
        if not all((args.scratch, args.daemon, args.sha256)):
            cli.error('live mode requires --scratch --daemon --sha256')
        signal.signal(signal.SIGTERM, interrupted)
        log('preflight', mode=args.case, network=lab.CHAIN, target=TARGET[args.case])
        try:
            preflight(args.scratch, args.daemon, args.sha256)
        except FixtureError as exc:
            log('not-run', mode=args.case, reason=str(exc), passed=False, started=False)
            raise SystemExit(3)
        sizes = measure(args.case, key, other)
        root = Path(tempfile.mkdtemp(prefix=args.case+'-', dir=args.scratch))
        log('start', mode=args.case, binary=args.sha256, directory=root.name)
        exercise(root, args.daemon.resolve(strict=True), args.case, key, other, sizes)
    log('complete', mode=args.case, passed=True, stopped=True, size=TARGET[args.case])


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        # Never print a body, credentials, keys, exception payload or traceback.
        log('failed', passed=False, error=type(error).__name__, noRetry=True,
            reason=str(error) if isinstance(error, FixtureError) else 'external operation failed')
        raise SystemExit(1)
