"""Load blocks from the default software miner to the M3 reader."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile
import time

from xchain.m2.mining import stratum
from xchain.m2.mining.stratum_miner import Miner
from xchain.m2.pq_network import LOAD_HASH, LOAD_NAME
from xchain.m3.chain import read_block
from xchain.m3.local import LocalNode
from xchain.review5.blocks import (SHAPES, SPILL_COUNT, check, lab, load_size, log, observed,
                                   peer_stats, populate)
from xchain.round3.field import common, pool

clock = time.monotonic


class TimedMiner(Miner):
    """Record the real socket wait while reading replies. Never set it here."""
    def receive(self):
        self.waits.append(self.socket.gettimeout())
        return super().receive()


def run_pool(root, port, key, ids, parent, height, size):
    rpc = common.loopback(root/'A', port, LOAD_NAME, LOAD_HASH, mining=True)
    stamp = rpc('getblockheader', LOAD_HASH)['time']
    stages, fingerprints, calls = [], [], []

    def measured(method, *args):
        try:
            return observe(method, *args)
        except Exception as exc:
            log("failure", method=method, stage=stages[-1] if stages else None,
                failure=type(exc).__name__, errno=getattr(exc, "errno", None))
            raise

    def observe(method, *args):
        stage = None
        wire = None
        if method == 'submitblock':
            stage, wire = 'submit', args[0]
        elif method == 'getblocktemplate':
            if args:
                check(args[0]['mode'] == 'proposal', 'expected proposal')
                stage, wire = 'proposal', args[0]['data']
            else:
                stage = 'next' if 'submit' in stages else 'template'
        if stage:
            check(calls[-1:] == ['getblockcount'], 'height gate')
            stages.append(stage)
        calls.append(method)
        start = clock()
        result = rpc(method, *args)
        elapsed = clock()-start
        if wire is not None:
            check(result is None and len(wire) == size*2, 'node rejected large block')
            fingerprints.append(sha256(bytes.fromhex(wire)).hexdigest())
            log(stage, seconds=elapsed, size=size, sha256=fingerprints[-1])
        elif stage == 'template':
            txs = result['transactions']
            check(len(txs) == len(ids) and {t['txid'] for t in txs} == ids
                  and result['height'] == height+1 and result['previousblockhash'] == parent,
                  'template mismatch')
            log(stage, seconds=elapsed, count=len(txs), advertised=result['sizelimit'])
        return result

    secret = secrets.token_hex(16)
    path = root/'pool.jsonl'
    with common.journal(path, 'pool') as journal:
        guarded = pool.guarded_mining_rpc(measured, stamp, journal=journal)
        with stratum.serve(guarded, lab.keylock(key), 'lab.worker', secret, journal=journal) as addr:
            check(addr[0] == '127.0.0.1', 'unexpected address')
            with TimedMiner(addr[1]) as miner:
                miner.waits = []
                miner.login(secret)
                login = miner.waits[:]
                check(login[:2] == [10,10] and login[-1] == 180, 'login and first job waits')
                solution = miner.solve()
                expected = lab.txid(solution.header)
                miner.waits.clear()
                start = clock()
                miner.submit(solution)
                elapsed = clock()-start
                submit = miner.waits[:]
                check(submit == [300] and miner.socket.gettimeout() == 10, 'submit wait')
                miner.waits.clear()
                miner.wait_next(solution.args[1])
                check(miner.waits == [180] and miner.socket.gettimeout() == 10, 'next job wait')
                log('miner', login=login, submit=submit, nextTask=miner.waits,
                    restored=miner.socket.gettimeout(), seconds=elapsed, above10=elapsed>10)
    events = list(map(json.loads, path.read_text().splitlines()))
    check([r['kind'] for r in events] == ['start','share','end']
          and events[1]['status'] == 'accepted' and events[1]['block'] == expected, 'journal')
    check(stages == ['template','proposal','submit','next'] and len(set(fingerprints)) == 1,
          'duplicate submission or mutated block')
    log('pool', stages=stages, submissions=1, ttl=stratum.JOB_TTL, block=expected)
    return expected, fingerprints[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spill', action='store_true', help='Separate sample over 500 MB')
    options = parser.parse_args()
    os.umask(0o077)
    check(__debug__ and not lab.FIELD and not stratum.FIELD and lab.CHAIN == LOAD_NAME
          and lab.GENESIS == LOAD_HASH and lab.HOST == '127.0.0.1', 'load chain only')
    base = Path(os.environ['LAB']).resolve(strict=True)
    # Register an additional fixture only in this process. Do not replace a
    # historical fixture, or tune the daemon, pool or miner for the large case.
    sample = 'load'
    if options.spill:
        sample = 'spill'
        check(sample not in SHAPES, 'fixture name collision')
        SHAPES[sample] = (SPILL_COUNT, *SHAPES['load'][1:])
    count = SHAPES[sample][0]
    size = load_size(count)
    check(shutil.disk_usage(base).free > (27.2 if options.spill else 21.34) * 1024**3,
          'insufficient space')
    root = Path(tempfile.mkdtemp(prefix=sample+'-route-', dir=base))
    daemon = Path(os.environ['DAEMON']).resolve(strict=True)
    log('start', network=lab.CHAIN, binary=sha256(daemon.read_bytes()).hexdigest())
    first, second, arpc, brpc = lab.ports(4)
    peaks = {}
    with closing(lab.Key()) as key, closing(lab.Key()) as other, \
            observed(daemon, root/'A', first, None, arpc, peaks) as a:
        parent, height, ids, direct = populate(a, key, other, sample)
        check(not direct and len(ids) == count, 'normal load pool')
        with observed(daemon, root/'B', second, first, brpc, peaks) as b:
            lab.wait(lambda: b('getbestblockhash') == parent, 'initial sync', 120)
            peer_stats(a)
            check(not b('getrawmempool'), 'expected empty receiver')
            before = peer_stats(b).get('block', 0)
            expected, digest = run_pool(root, arpc, key, ids, parent, height, size)
            lab.wait(lambda: b('getbestblockhash') == expected, 'receiver tip', 180)
            delta = peer_stats(b)['block']-before
            check(delta == size+24, 'full message not observed')
            log('peer', blockMessageBytes=delta, submittedToB=False)
            for node, rpc in [('A',a),('B',b)]:
                check(rpc('getblockcount') == height+1 and rpc('getbestblockhash') == expected,
                      'tip mismatch')
                raw = bytes.fromhex(rpc('getblock', expected, 0))
                check(len(raw) == size and sha256(raw).hexdigest() == digest, 'readback')
                log('readback', node=node, size=len(raw), sha256=digest, height=height+1,
                    block=expected)
                del raw
            start = clock()
            block_id, decoded = read_block(LocalNode(root/'B', brpc), height+1, parent)
            check(block_id == expected and {tx for tx, raw in decoded[1:]} == ids, 'index')
            log('index', seconds=clock()-start, count=len(decoded), merkle=True,
                sameIds=True, block=block_id)
    log('shutdown', stopped=True, rss=peaks)


if __name__ == '__main__':
    main()
