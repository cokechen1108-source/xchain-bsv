"""Loopback test of a real Stratum job, full proposal and submission on v4 load."""
import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile
from time import monotonic
from unittest.mock import patch

from xchain.m2.mining import stratum
from xchain.m2.mining.stratum_miner import Miner
from xchain.m2.pq_network import LOAD_HASH, LOAD_NAME
from xchain.review5.blocks import SHAPES, check, lab, load_size, log, observed, peer_stats, populate
from xchain.round3.field import common, pool


def run_pool(path, port, payout, ids, parent, height):
    # Observe the actual socket timeout without changing the connection or response.
    waits, calls, bodies = [], [], []

    class connect(HTTPConnection):
        def request(self, *args, **kwargs):
            check((self.host, self.port) == ('127.0.0.1', port), 'local node only')
            waits.append(self.sock.gettimeout())
            return super().request(*args, **kwargs)

    with patch.object(common, 'HTTPConnection', connect):
        rpc = common.loopback(path/'A', port, LOAD_NAME, LOAD_HASH, mining=True)
        stamp = rpc('getblockheader', LOAD_HASH)['time']
        check(waits == [10]*5, 'identity read timeout')

        def measured(method, *params):
            block = None
            if method == 'submitblock':
                stage, block = 'submit', params[0]
            elif method == 'getblocktemplate' and params:
                check(params[0]['mode'] == 'proposal', 'unexpected template request')
                stage, block = 'proposal', params[0]['data']
            else:
                stage = 'template' if method == 'getblocktemplate' else None
            if stage:
                check(calls[-1:] == ['getblockcount'], 'missing time gate')
            calls.append(stage or method)
            count = len(waits)
            start = monotonic()
            result = rpc(method, *params)
            elapsed = monotonic() - start
            check(waits[count:] == [10,10,120 if stage else 10], 'wrong timeout or RPC retry')
            if block is not None:
                check(result is None, 'node rejected block')
                bodies.append(sha256(bytes.fromhex(block)).hexdigest())
                log(stage, seconds=elapsed, timeout=waits[-1], size=len(block)//2,
                    sha256=bodies[-1], accepted=True)
            elif stage == 'template' and 'submit' not in calls:
                txs = result['transactions']
                check(result['previousblockhash'] == parent and result['height'] == height+1
                      and len(txs) == len(ids) and {t['txid'] for t in txs} == ids, 'selection')
                log(stage, seconds=elapsed, timeout=waits[-1], transactions=len(ids))
            return result

        password = secrets.token_hex(16)
        record = path/'pool.jsonl'
        with common.journal(record, 'pool', share_difficulty=stratum.SHARE_DIFFICULTY) as journal:
            guarded = pool.guarded_mining_rpc(measured, stamp, journal=journal)
            with stratum.serve(guarded, payout, 'lab.worker', password, journal=journal) as addr:
                check(addr[0] == '127.0.0.1', 'non-local pool')
                with Miner(addr[1]) as miner:
                    # Test driver only: one reply can require two consecutive node calls.
                    miner.socket.settimeout(260)
                    miner.login(password)
                    job = miner.job[0]
                    solution = miner.solve()
                    expected = lab.txid(solution.header)
                    miner.submit(solution)
                    miner.wait_next(job)
        records = list(map(json.loads, record.read_text().splitlines()))
        check([r['kind'] for r in records] == ['start', 'share', 'end']
              and records[1]['status'] == 'accepted' and records[1]['block'] == expected,
              'expected one accepted block')
        stages = [c for c in calls if c in ('template', 'proposal', 'submit')]
        check(stages == ['template', 'proposal', 'submit', 'template']
              and len(bodies) == 2 and bodies[0] == bodies[1], 'unexpected RPC sequence')
        log('pool', stages=stages, ordinaryTimeout=10, ordinaryCalls=waits.count(10),
            ttl=stratum.JOB_TTL, nextJob=True, accepted=1, submissions=1)
        return expected, bodies[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    check(__debug__ and not lab.FIELD and not stratum.FIELD and lab.CHAIN == LOAD_NAME
          and lab.GENESIS == LOAD_HASH and lab.HOST == '127.0.0.1', 'load chain only')
    base = args.scratch.resolve(strict=True)
    check(shutil.disk_usage(base).free > 22 * 1024**3, 'low disk')
    path = Path(tempfile.mkdtemp(prefix='pool-load-', dir=base))
    daemon = args.daemon.resolve(strict=True)
    log('start', network=lab.CHAIN, binary=sha256(daemon.read_bytes()).hexdigest())
    first, second, arpc, brpc = lab.ports(4)
    peaks = {}
    with closing(lab.Key()) as key, closing(lab.Key()) as other, \
            observed(daemon, path/'A', first, None, arpc, peaks) as a:
        parent, height, ids, direct = populate(a, key, other, 'load')
        check(not direct and len(ids) == SHAPES['load'][0], 'standard pool only')
        size = load_size(len(ids))
        with observed(daemon, path/'B', second, first, brpc, peaks) as b:
            lab.wait(lambda: b('getbestblockhash') == parent, 'initial sync', 120)
            check(not b('getrawmempool') and a('getconnectioncount') == 1, 'peer setup')
            peer_stats(a)
            before = peer_stats(b).get('block', 0)
            expected, digest = run_pool(path, arpc, lab.keylock(key), ids, parent, height)
            lab.wait(lambda: b('getbestblockhash') == expected, 'peer sync', 180)
            for name, rpc in [('A', a), ('B', b)]:
                check(rpc('getblockcount') == height+1 and rpc('getbestblockhash') == expected,
                      'tip mismatch')
                raw = bytes.fromhex(rpc('getblock', expected, 0))
                check(len(raw) == size and sha256(raw).hexdigest() == digest, 'readback')
                log('readback', node=name, size=len(raw), sha256=digest, block=expected,
                    height=height+1)
                del raw
            delta = peer_stats(b)['block'] - before
            check(delta == size+24, 'receiver did not get full block')
            log('peer', blockMessageBytes=delta, submittedToB=False)
    log('complete', passed=True, stopped=True)


if __name__ == '__main__':
    main()
