"""Use the exact same synthetic spends for a baseline and a new loopback binary."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'm1'))
from accept import (CHAIN, EPOCH, FIELD, GENESIS, HOST, LOAD, REWARD, Key, block,
                    check, coinbase, double, keylock, mine, node, ports, reject,
                    signed_tx, txid, wait)


def options():
    check(not FIELD and HOST == '127.0.0.1', 'loopback only')
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('before', 'after', 'scratch'):
        parser.add_argument('--' + name, type=Path, required=True)
    return parser.parse_args()


def emit(event, **values):
    print(json.dumps(dict(event=event, chain=CHAIN, **values), sort_keys=True), flush=True)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def warmup(rpc, lock, fund):
    parent = GENESIS
    stamp = rpc('getblockheader', parent)['time']
    for height in range(1, 506):
        parent, raw = block(height, parent, lock, stamp=max(stamp + height, EPOCH + height * 120))
        check(rpc('submitblock', raw.hex()) is None, 'warmup')
    check(rpc('getbestblockhash') == parent, 'warmup tip')
    return mine(rpc, lock, [fund])


def funding(key, lock, n):
    unit = (REWARD - 100000) // n
    fund = signed_tx(key, [(double(coinbase(5, lock)), 0, REWARD)], [(unit, lock)] * n)
    root = double(fund)

    def spend(start, size):
        inputs = [(root, i, unit) for i in range(start, start + size)]
        return signed_tx(key, inputs, [(unit * size - 10000, lock)])

    return fund, spend


def run(args):
    cap = 8336 if LOAD == '1' else 1024
    with closing(Key()) as key:
        lock = keylock(key)
        fund, spend = funding(key, lock, cap + 1)
        good = [spend(i, min(cap - i, 128)) for i in range(0, cap, 128)]
        extra = spend(cap, 1)
        over = spend(0, 129)
        # Hash the common input; keys, wire data, cookies and logs stay private.
        emit('fixture', budget=cap, checks=cap + 1, sha256=hashlib.sha256(
            b''.join([fund, *good, extra, over])).hexdigest())
        for side, daemon in [('before', args.before), ('after', args.after)]:
            data = Path(tempfile.mkdtemp(prefix=side + '-limits-', dir=args.scratch))
            with node(daemon, data) as rpc:
                parent = warmup(rpc, lock, fund)
                reject(rpc, lock, over, side + '-129', 'pq-tx-budget')
                check(rpc('sendrawtransaction', good[0].hex()) == txid(good[0]), '128 pool')
                stamp = max(EPOCH + 120 * 507, rpc('getblockheader', parent)['mediantime'] + 1)
                bad, wire = block(507, parent, lock, [*good, extra], stamp=stamp)
                error = rpc('submitblock', wire.hex())
                check(error == 'pq-block-budget' and rpc('getbestblockhash') == parent,
                      ('block over', error))
                tip = mine(rpc, lock, good)
                check(not rpc('getrawmempool'), '128 mined')
                next_tip = mine(rpc, lock, [extra])
                emit('ceilings', side=side, daemon_sha256=digest(daemon),
                     tx128='accepted-pool-and-block', tx129='pq-tx-budget', accepted=cap,
                     tip=tip, denied=cap + 1, rejected_block=bad, reason=error,
                     following_block=next_tip)
    emit('complete', passed=True)


if __name__ == '__main__':
    run(options())
