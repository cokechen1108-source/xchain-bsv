"""Closed-chain verification timing and mixed full verification-budget test."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import tempfile
import time

from ...m2 import sdk as pq
from ...m2.tests.joint_node import joint_lock, Signers
from ...m3 import credit, sdk
from ...m3.index import Index
from ...m3.tests.acceptance import RATE, digest
from ..credit.acceptance import TestSigner
from accept import (REWARD, check, coinbase, double, keylock, mine, node, ports, signed_tx,
                    txid, wait, wait_tip)

clock = time.monotonic_ns
BLOCKS = 6
DUAL, CREDIT = 256, 512
UNIT = 1100000
FEES = 10000
PURE = 256


def statistics(values):
    data = sorted(values)
    return dict(samples=len(data), min_ns=data[0], max_ns=data[-1],
                mean_ns=sum(data)/len(data), median_ns=(data[(len(data)-1)//2]+data[len(data)//2])/2,
                p95_ns=data[math.ceil(0.95 * len(data))-1])


def stage(log, offset, label, evidence):
    with log.open('rb') as file:
        file.seek(offset)
        rows = [list(map(int, s.split()[1:])) for s in file if s.startswith(b'PQ ')]
    check(rows and all(len(r) == 7 and r[0] == r[1] and r[2] > 0 and
                       (r[0] == 1) == (r[3] == 0) and r[6] > 0 for r in rows), label)
    rows.sort(key=lambda r: r[4])
    with (evidence/(label+'.csv')).open('x') as out:
        print('keys,calls,first_ns,second_ns,monotonic_ns,cpu_us,maxrss_bytes', file=out)
        for row in rows:
            print(*row, sep=',', file=out)
    elapsed = rows[-1][4] - rows[0][4]
    cpu = rows[-1][5] - rows[0][5]
    return dict(inputs=len(rows), calls=sum(r[1] for r in rows), dual=sum(r[0] == 2 for r in rows),
                pure=statistics([r[2]+r[3] for r in rows]),
                process_high_water_bytes=max(r[6] for r in rows),
                profile_span_ns=elapsed, process_cpu_us=cpu, mean_cpu_percent=100000*cpu/elapsed)


def space(path):
    check(shutil.disk_usage(path).free > 20 * 1024**3 + 128 * 1024**2, 'disk reserve')


def run(args, root, evidence):
    log = root/'trace'
    with ExitStack() as stack:
        owners = [pq.create_wallet(), pq.create_wallet()]
        for wallet in owners:
            stack.callback(pq.destroy_wallet, wallet)
        a, b = sorted(map(TestSigner, owners), key=keylock)
        lock, dual, dest = keylock(a), joint_lock(a, b), keylock(b)
        one, two = ports(2)
        stream = stack.enter_context(log.open('xb', buffering=0))
        rpc = stack.enter_context(node(args.probe, root/'a', one, profile=stream))
        for _ in range(115):
            mine(rpc, lock)
        peer = stack.enter_context(node(args.daemon, root/'b', two, one))
        wait_tip([peer], rpc('getbestblockhash'))

        def fund(n, scripts):
            total = UNIT * len(scripts)
            check(total + 100000 < REWARD and n <= 15, 'mature reward budget')
            prev = [(double(coinbase(n, lock)), 0, REWARD)]
            return signed_tx(a, prev, [(UNIT, script) for script in scripts] +
                             [(REWARD-total-100000, lock)])

        def release(parent, vout, joint):
            src = [(double(parent), vout, UNIT)]
            payment = [(UNIT-FEES, dest)]
            if not joint:
                return signed_tx(a, src, payment)
            return signed_tx(Signers(a, b), src, payment, source_lock=dual,
                             edit=lambda parts, _: b''.join(parts))

        funding = [fund(5, [lock]*PURE + [dual]*PURE)]
        for n in range(BLOCKS):
            funding.append(fund(6+n, [dual]*DUAL + [lock]*CREDIT))
        wait_tip([peer], mine(rpc, lock, funding))
        results = {}
        for joint, label in enumerate(('single', 'dual')):
            txs = [release(funding[0], i+joint*PURE, joint) for i in range(PURE)]
            pos = log.stat().st_size
            wait_tip([peer], mine(rpc, lock, txs))
            r = stage(log, pos, label, evidence)
            check(r['inputs'] == PURE and r['dual'] == PURE*joint, r)
            results[label] = r
            print(label, json.dumps(r), flush=True)

        db = stack.enter_context(Index(':memory:'))
        check(db.sync(rpc)['records'] == 0, 'initial records')
        # Pre-sign all transactions. No pacing or key generation in the measured loop.
        batches = []
        for bi, parent in enumerate(funding[1:]):
            batch = {}
            ref = txid(parent)
            for i in range(CREDIT):
                if i % 2 == 0:
                    tx = release(parent, i//2, True)
                    batch[txid(tx)] = tx
                src = dict(txid=ref, vout=i+DUAL, value=UNIT, address=a.owner.address)
                record = credit.identity(digest(f'mixed-{bi}-{i}'))
                tx = sdk.build_record(a.owner, src, record, RATE)
                batch[tx['txid']] = bytes.fromhex(tx['hex'])
            check(len(batch) == CREDIT + DUAL and CREDIT+2*DUAL == 1024, 'batch size')
            batches.append(batch)
        print('ready', len(batches), flush=True)
        records = []
        offset = log.stat().st_size
        begin = clock()
        attempts = accepted = 0
        for n, batch in enumerate(batches, 1):
            space(root)
            start = clock()
            for ident, raw in batch.items():
                attempts += 1
                check(rpc('sendrawtransaction', raw.hex()) == ident, 'pool rejection')
                accepted += 1
            sent = clock()
            wait(lambda: len(rpc('getblocktemplate')['transactions']) == len(batch), 'template')
            chosen = rpc('getblocktemplate')['transactions']
            txs = [bytes.fromhex(t['data']) for t in chosen]
            check({txid(t): t for t in txs} == batch, 'template mutation')
            tip = mine(rpc, lock, txs)
            wait_tip([peer], tip)
            wait(lambda: not rpc('getrawmempool') and not peer('getrawmempool'), 'pool drain')
            confirmed = clock()
            data = db.sync(peer)
            check(data['records'] == n*CREDIT and data['rejected'] == 0, 'credit index')
            done = clock()
            row = dict(height=rpc('getblockcount'), tip=tip, joint=DUAL, credit=CREDIT,
                       checks=CREDIT + DUAL*2, tx_bytes=sum(map(len, txs)), issued_ns=sent-start,
                       confirmed_ns=confirmed-start, indexed_ns=done-start,
                       indexed_records=data['records'], rejected=data['rejected'])
            records.append(row)
            print('block', json.dumps(row), flush=True)
        elapsed = done-begin
        profile = stage(log, offset, 'mixed', evidence)
        check(profile['calls'] >= BLOCKS*1024 and profile['dual'] >= BLOCKS*DUAL, 'missing checks')
        results.update(attempts=attempts, rejected=attempts-accepted,
                       tx_per_second=accepted*1e9/elapsed, elapsed_ns=elapsed,
                       blocks=records, mixed=profile, index_records=data['records'],
                       node_sha256=sha256(args.daemon.read_bytes()).hexdigest(),
                       probe_sha256=sha256(args.probe.read_bytes()).hexdigest(), passed=True)
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for arg in ('daemon', 'probe', 'scratch', 'out'):
        parser.add_argument('--'+arg, type=Path, required=True)
    options = parser.parse_args()
    options.out.mkdir(mode=0o700, exist_ok=False)
    space(options.scratch)
    folder = Path(tempfile.mkdtemp(dir=options.scratch, prefix='mix-'))
    report = run(options, folder, options.out)
    (options.out/'summary.json').write_text(json.dumps(report, indent=2)+'\n')
    print('passed', report['attempts'], report['elapsed_ns'], report['tx_per_second'])
