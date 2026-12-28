"""10k genuine signed statements on an isolated full node. Do not pass a production daemon."""
import argparse
import json
from hashlib import sha256
from pathlib import Path
import platform
import shutil
import sqlite3
import statistics
import tempfile
import time

from ...m2 import sdk as pq
from ...m3 import credit, sdk
from ...m3.index import Index
from ...m3.tests.acceptance import RATE, REWARD, check, digest, mine, node, prefund, txid


class MeasuredIndex(Index):
    def __init__(self):
        super().__init__(':memory:')
        self.restores = 0
        self.applied = 0

    def _restore(self):
        self.restores += 1
        return super()._restore()

    def _apply(self, state, record):
        self.applied += 1
        return super()._apply(state, record)


def check_space(root):
    used = sum(p.stat().st_blocks * 512 for p in root.rglob('*') if p.is_file())
    check(used < 260 * 1024**2 and shutil.disk_usage(root).free > 20_000_000_000,
          'credit load storage threshold')
    return used


def compare(base, rpc, prefix, last, tip, force_replay):
    # Copy only the projection, never the full node, key material, or chain data.
    # Warm both runs identically at the previously observed prefix, outside timing.
    def original(method, *args):
        if method == 'getblockchaininfo':
            return prefix
        if method == 'getbestblockhash':
            return prefix['bestblockhash']
        check(method == 'getblockhash' and args[0] <= prefix['blocks'], 'unexpected prefix read')
        return rpc(method, *args)

    with MeasuredIndex() as lab:
        base._db.backup(lab._db)
        warm = lab.sync(original)
        check(warm['records'] == 10_000 and lab.applied == 10_000 and not warm['added'],
              'prefix replay')
        lab.restores = lab.applied = 0
        if force_replay:
            # Exercise the original _restore-every-append algorithm with the
            # same format, node, SQLite cache, verifier and target as the warm run.
            lab._cache = None
        start = time.perf_counter_ns()
        result = lab.sync(rpc)
        elapsed = time.perf_counter_ns() - start
        check(result == dict(added=1, removed=0, records=10001, rejected=0,
                             height=prefix['blocks']+1, tip=tip), 'tip and counts')
        check(lab.applied == (10001 if force_replay else 1) and lab.restores == int(force_replay),
              'projection work')
        check(lab.get(last)['details']['profile_hash'] == digest('10001'), 'last profile')
        # Include accepted, rejected, payment and participant rows in the comparison.
        checksum = sha256()
        for table in ('metadata','blocks','payments','records','participants','rejected'):
            for row in lab._db.execute('SELECT * FROM '+table+' ORDER BY rowid'):
                checksum.update(json.dumps(list(row), separators=(',', ':')).encode())
        return dict(ns=elapsed, apply_count=lab.applied, restore_count=lab.restores,
                    sha256=checksum.hexdigest())


def run(daemon, root):
    wallet = pq.create_wallet()
    lock = bytes.fromhex(pq.lock_hex(wallet.address))
    try:
        with node(daemon, root/'node') as rpc, MeasuredIndex() as db:
            check(rpc('getconnectioncount') == 0, 'must be isolated')
            rewards, proof = prefund(rpc, [lock])
            src = dict(txid=txid(rewards[0]), vout=0, value=REWARD, address=wallet.address)
            db.sync(rpc)
            block_bytes = 0
            for i in range(25):
                check_space(root)
                batch = []
                for number in range(i*400+1, i*400+401):
                    tx = sdk.build_record(wallet, src, credit.identity(digest(str(number))), RATE)
                    src = dict(src, txid=tx['txid'], value=src['value']-tx['fee'])
                    batch.append(bytes.fromhex(tx['hex']))
                # Deliberately test block validation and indexing, not mempool capacity.
                mine(rpc, lock, batch)
                block_bytes += sum(map(len, batch))
                state = db.sync(rpc)
                check(state['records'] == (i+1)*400 and state['rejected'] == 0, 'history')
                print('confirmed', state['records'], flush=True)
            check(db.restores == 1 and db.applied == 10_000, 'history incrementality')
            prefix = rpc('getblockchaininfo')
            last = sdk.build_record(wallet, src, credit.identity(digest('10001')), RATE)
            tip = mine(rpc, lock, [bytes.fromhex(last['hex'])])
            cases = {'replay': [], 'incremental': []}
            sums = set()
            for i in range(5):
                for force in ((True,False) if i%2 == 0 else (False,True)):
                    entry = compare(db, rpc, prefix, last['txid'], tip, force)
                    cases['replay' if force else 'incremental'].append(entry)
                    sums.add(entry['sha256'])
            check(len(sums)==1 and tip == rpc('getbestblockhash'), 'identical projections')
            return dict(network=pq.network, genesis=pq.genesis, history=10000, funding=proof,
                        historical_signed_tx_bytes=block_bytes, history_kind='identity updates',
                        history_blocks=25, original_height=prefix['blocks'], height=prefix['blocks']+1,
                        original_tip=prefix['bestblockhash'], tip=tip, new_record=last['txid'],
                        equal=True, hardware=platform.machine(), system=platform.platform(),
                        python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                        storage='in-memory SQLite, loopback node, warmed prefix',
                        trials=cases, timing='sync() including read_block, excluding setup and digest',
                        median_ms={mode:statistics.median(v['ns'] for v in rows)/1e6
                                   for mode,rows in cases.items()})
    finally:
        wallet.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    folder = Path(tempfile.mkdtemp(prefix='ten-k-', dir=args.scratch))
    result = run(args.daemon, folder)
    result['allocated_bytes'] = check_space(folder)
    result['daemon_sha256'] = sha256(args.daemon.read_bytes()).hexdigest()
    with args.out.open('x') as dest:
        json.dump(result, dest, indent=2)
        dest.write('\n')
    print(result['median_ms'], flush=True)
