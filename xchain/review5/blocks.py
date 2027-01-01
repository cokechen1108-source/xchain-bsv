"""Bounded, loopback-only block tests with ephemeral keys and new data directories."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

from xchain.m2.mining import standard, stratum
from xchain.m3 import chain
from xchain.m3.local import LocalNode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'm1'))
import accept as lab

LIMIT = 1_000_000_000
LOAD_TX_SIZE = 163_506
SPILL_COUNT = 3104
SHAPES = {
    # tx count, payment outputs, script bytes for one data output
    'probe': (24, 2047, 65536),
    'load': (1478, 2047, 65536),
    'joint': (900, 2047, 65536),
    'single': (830, 2047, 65536),
    'manual': (500, 64, 440000),
}
clock = time.monotonic


def load_size(count):
    # Fixed load and spill fixtures: 80-byte header + 3-byte count + 133-byte coinbase.
    return count * LOAD_TX_SIZE + 216


def log(case, **facts):
    print(json.dumps(dict(case=case, **facts), sort_keys=True, ensure_ascii=False), flush=True)


def check(ok, label):
    if not ok:
        raise AssertionError(label)


def memory(rpc):
    info = rpc('getmempoolinfo')
    return {k: info[k] for k in ('size', 'bytes', 'usage', 'maxmempool', 'usagedisk',
                                  'maxmempoolsizedisk')}


def spend(key, source_height, payments, pay_script, data_size):
    # Only one mature coinbase per transaction. Every output is covered by the signature.
    prev = lab.double(lab.coinbase(source_height, lab.keylock(key)))
    outputs = [(1000, pay_script)] * (payments - 1)
    outputs.append((lab.REWARD - 1000 * (payments - 1) - 10000, pay_script))
    outputs.append((0, b'\x00\x6a' + bytes(data_size - 2)))
    return lab.signed_tx(key, [(prev, 0, lab.REWARD)], outputs)


def populate(rpc, key, other, case):
    n, payments, data_size = SHAPES[case]
    check(0 < payments < standard.MAX_OUTPUTS, 'one slot required for data')
    check(0 < n <= (8336 if lab.LOAD == '1' else 1024), 'one signature per transaction')
    owner = lab.keylock(key)
    pay_script = lab.keylock(other)
    if case == 'joint':
        a, b = sorted((owner, pay_script))
        pay_script = a[:-1] + b'\xad' + b
    before = memory(rpc)
    check(before['size'] == 0, 'new pool')
    start = clock()
    height = n + 505
    lab.EPOCH = int(time.time()) - 120 * (height + 1)
    for _ in range(height):
        parent = lab.mine(rpc, owner)
    log('funded', height=height, parent=parent, seconds=clock()-start, pool=before)
    ids, sizes, batch, direct = set(), set(), [], []
    start = clock()
    for i in range(n):
        h = lab.FIRST_REWARD + i
        source = lab.txid(lab.coinbase(h, owner))
        coin = rpc('gettxout', source, 0, False)
        check(coin['coinbase'] and coin['confirmations'] >= 501 and
              coin['scriptPubKey']['hex'] == owner.hex() and
              round(coin['value'] * 100000000) == lab.REWARD, 'missing mature source')
        wire = spend(key, h, payments, pay_script, data_size)
        ids.add(lab.txid(wire))
        sizes.add(len(wire))
        if case == 'manual':
            direct.append(wire)
            continue
        batch.append(wire.hex())
        if len(batch) == 10 or i + 1 == n:
            replies = rpc(batch)
            check(all(r['error'] is None and r['result'] in ids for r in replies),
                  'mempool rejected a synthetic transaction')
            batch.clear()
    size, = sizes
    check(len(ids) == n and size < 1_000_000, 'unique bounded transactions')
    if case in ('probe', 'load', 'spill'):
        check(size == LOAD_TX_SIZE, 'unexpected load transaction size')
    pool = memory(rpc)
    check(set(rpc('getrawmempool')) == (set() if direct else ids), 'exact pool')
    log('prepared', seconds=clock()-start, count=n, checks=n, inputsPerTx=1,
        paymentOutputs=payments, totalOutputs=payments+1,
        paymentScriptBytes=len(pay_script), dataScriptBytes=data_size,
        txBytes=size, wireBytes=size*n, pool=pool, ordinary=not direct,
        paidFromHeights=[lab.FIRST_REWARD, lab.FIRST_REWARD+n-1])
    return parent, height, ids, direct


def probe(daemon, path, key, other):
    with lab.node(daemon, path/'probe') as rpc:
        info = rpc('getinfo')
        check(rpc('getconnectioncount') == 0, 'probe isolation')
        log('limits', receive=info['maxblocksize'], mine=info['maxminedblocksize'])
        populate(rpc, key, other, 'probe')


def disk(path):
    sizes = [f.stat() for f in path.rglob('*') if f.is_file()]
    return dict(logical=sum(f.st_size for f in sizes), allocated=sum(f.st_blocks*512 for f in sizes))


def limits(rpc, label):
    info, status, pool = rpc('getinfo'), rpc('getblockchaininfo'), memory(rpc)
    actual = (info['maxblocksize'], info['maxminedblocksize'])
    check(actual == (LIMIT, LIMIT) and not status['pruned'], 'block limits or pruning')
    check(pool['maxmempool'] == (2400000000 if lab.LOAD == '1' else LIMIT)
          and not pool['maxmempoolsizedisk'], 'pool limit')
    log('runtime', node=label, receive=actual[0], mine=actual[1], pruned=status['pruned'],
        maxPool=pool['maxmempool'], maxPoolDisk=pool['maxmempoolsizedisk'], chain=status['chain'])


@contextmanager
def observed(daemon, path, port, other, rpcport, peaks):
    # Record the OS high-water RSS on *each child's* normal wait, not an
    # aggregate for all children or a sample of the Python controller.
    class ObservedChild(lab.subprocess.Popen):
        def _try_wait(self, wait_flags):
            pid, status, usage = os.wait4(self.pid, wait_flags)
            if pid == self.pid:
                peaks[path.name] = usage.ru_maxrss * (1 if sys.platform == 'darwin' else 1024)
            return pid, status

    with patch.object(lab, 'ports', return_value=[rpcport]), \
            patch.object(lab.subprocess, 'Popen', ObservedChild), \
            lab.node(daemon, path, port, other, benchlog=True) as rpc:
        limits(rpc, path.name)
        yield rpc


def packed(rpc, lock, ids, direct, parent, height):
    start = clock()
    if direct:
        digest, raw = lab.block(height+1, parent, lock, direct)
        check(not rpc('getrawmempool'), 'direct test must not use a template')
        log('pack', poolJob=False, packSeconds=clock()-start, templateSeconds=None)
        return digest, raw

    template = {}

    def measured(method, *args):
        t = clock()
        result = rpc(method, *args)
        if method == 'getblocktemplate':
            template.update(seconds=clock()-t, advertised=result['sizelimit'],
                            picked=len(result['transactions']))
            check({r['txid'] for r in result['transactions']} == ids, 'template contents')
        return result

    job = stratum.Work.build(measured, lock)
    ready = clock()
    check(job and job.state[0] == parent and job.state[1] == len(ids), 'pool job')
    check(len(job.notify()) == 9 and job.notify()[-1], 'worker notification')
    target = stratum.target(job.bits)
    for nonce in range(1_000_000):
        header, reward = job.assemble(bytes(8), nonce)
        digest = lab.double(header)
        if int.from_bytes(digest, 'little') <= target:
            raw = header + job.count + reward + job.wires
            check(clock() < job.expires, 'expired job')
            log('pack', poolJob=True, packSeconds=clock()-ready, nonce=nonce,
                jobSeconds=ready-start, templateSeconds=template['seconds'],
                oldTemplateLimit=template['advertised'], transactions=template['picked'],
                checkedLimit=stratum.block_limit(rpc), jobTTL=stratum.JOB_TTL)
            return digest[::-1].hex(), raw
    raise AssertionError('nonce')


def peer_stats(peer):
    row, = peer('getpeerinfo')
    check(row['addr'].startswith('127.0.0.1:'), 'non-loopback peer')
    return row['bytesrecv_per_msg']


def submit_and_sync(rpc, peer, raw, digest):
    import threading
    before = peer_stats(peer)
    stop = threading.Event()
    marks = {}

    def sample():
        try:
            while not stop.is_set():
                if 'A' not in marks and rpc('getbestblockhash') == digest:
                    marks['A'] = clock()
                counters = peer_stats(peer)
                if 'payload' not in marks:
                    for name in ('block', 'blocktxn'):
                        delta = counters.get(name, 0) - before.get(name, 0)
                        if delta >= len(raw) - 4096:
                            marks.update(payload=clock(), message=name, payloadBytes=delta)
                            break
                if peer('getbestblockhash') == digest:
                    marks['B'] = clock()
                    break
                stop.wait(0.02)
        except Exception as error:
            marks['pollError'] = type(error).__name__

    submitter = threading.Thread(target=sample, daemon=True)
    submitter.start()
    try:
        start = clock()
        result = rpc('submitblock', raw.hex())
        returned = clock()
        check(result is None and rpc('getbestblockhash') == digest, 'origin acceptance')
        submitter.join(180)
    finally:
        stop.set()
        submitter.join(125)
    times = {k: marks[k]-start for k in ('A','payload','B') if k in marks}
    transit = times['payload']-times['A'] if 'A' in times and 'payload' in times else None
    log('relay', submitSeconds=returned-start, observedSeconds=times,
        message=marks.get('message'), messageBytes=marks.get('payloadBytes'),
        propagationObserved=transit if transit is not None and transit >= 0 else None,
        pollError=marks.get('pollError'), receiverSubmitted=False)
    check('B' in times and 'pollError' not in marks, 'second node did not synchronize')
    check(peer('getbestblockhash') == digest, 'receiver tip')
    return times


def bench(path, offset, count):
    with path.open('rb') as f:
        f.seek(offset)
        lines = f.read().decode(errors='replace')
    def last(pattern):
        values = re.findall(pattern, lines)
        return float(values[-1]) if values else None
    log('receiverBench',
        validateTransactionsMs=last(r'Validate %d transactions: ([\d.]+)ms' % (count+1)),
        verifyInputsMs=last(r'Verify %d txins: ([\d.]+)ms' % count),
        connectBlockMs=last(r'Connect block: ([\d.]+)ms'))


def exercise(daemon, path, key, other, case):
    first, second, arpc, brpc = lab.ports(4)
    pa, pb = path/'A', path/'B'
    peaks = {}
    with observed(daemon, pa, first, None, arpc, peaks) as a:
        parent, height, ids, direct = populate(a, key, other, case)
        # B first connects after admission on A. It has neither the txs nor a
        # copy of A's chain. No transaction or block is ever submitted to B.
        with observed(daemon, pb, second, first, brpc, peaks) as b:
            lab.wait(lambda: b('getbestblockhash') == parent, 'initial peer sync', 120)
            check(a('getconnectioncount') == b('getconnectioncount') == 1, 'two peers')
            check(not b('getrawmempool'), 'receiver already has transactions')
            peer_stats(a)
            peer_stats(b)
            log('baseline', A=disk(pa), B=disk(pb), BPool=memory(b), peers=[1,1],
                height=height, parent=parent)
            logfile = pb/lab.CHAIN/'bitcoind.log'
            offset = logfile.stat().st_size
            digest, raw = packed(a, lab.keylock(key), ids, direct, parent, height)
            direct.clear()
            low, high = (129000000, 167500000) if case == 'single' else (200000000, 300000000)
            check(low <= len(raw) <= high, 'size outside acceptance range')
            log('candidate', height=height+1, hash=digest, size=len(raw),
                sha256=sha256(raw).hexdigest())
            submit_and_sync(a, b, raw, digest)
            for label, rpc in [('A', a), ('B', b)]:
                check(rpc('getblockcount') == height+1 and
                      rpc('getblockhash', height+1) == digest, 'height')
                wire = bytes.fromhex(rpc('getblock', digest, 0))
                check(wire == raw, 'full serialized block mismatch')
                log('readback', node=label, bytes=len(wire), sha256=sha256(wire).hexdigest(),
                    height=height+1, hash=digest, sameBytes=True)
                del wire
            bench(logfile, offset, len(ids))
            log('afterBlock', A=disk(pa), B=disk(pb), receiverPeers=b('getconnectioncount'))
            del raw
            if case in ('manual', 'single'):
                t = clock()
                block_id, decoded = chain.read_block(LocalNode(pb, brpc), height+1, parent)
                check(block_id == digest and {txid for txid, _ in decoded[1:]} == ids, 'index read')
                log('indexRead', count=len(decoded), seconds=clock()-t, merkleVerified=True)
    log('shutdown', A=disk(pa), B=disk(pb), peakRssBytes=peaks)
    check(all(peaks.get(label, 0)>0 for label in ('A','B')), 'missing process memory')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=SHAPES)
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    check(__debug__ and not lab.FIELD and (lab.LOAD == '1') ==
          (args.case in ('load','probe')), 'select correct isolated chain')
    daemon = args.daemon.resolve(strict=True)
    base = args.scratch.resolve(strict=True)
    check(shutil.disk_usage(base).free > 22 * 1024**3, 'low disk')
    path = Path(tempfile.mkdtemp(prefix=args.case+'-', dir=base))
    log('start', network=lab.CHAIN, binary=sha256(daemon.read_bytes()).hexdigest(), mode=args.case)
    with closing(lab.Key()) as key, closing(lab.Key()) as dest:
        if args.case == 'probe':
            probe(daemon, path, key, dest)
        else:
            exercise(daemon, path, key, dest, args.case)
    log('complete', passed=True, stopped=True)


if __name__ == '__main__':
    main()
