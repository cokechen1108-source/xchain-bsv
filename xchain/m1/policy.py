"""Show that two nodes with different mining fees agree on the same block."""
import argparse
from decimal import Decimal
from pathlib import Path
import tempfile

from accept import (Key, REWARD, check, coinbase, double, keylock, mine,
                    node, ports, report, signed_tx, wait)


def rate(value):
    return int(Decimal(str(value)) * 100_000_000)


def exercise(daemon, tmp, key):
    payment = keylock(key)
    a, b = ports(2)
    with node(daemon, tmp / 'low', a) as low, \
         node(daemon, tmp / 'high', b, a, minfee='0.00010000') as high:
        wait(lambda: low('getconnectioncount') == 1, 'loopback pair')
        for _ in range(105):
            previous = mine(low, payment)
        wait(lambda: high('getbestblockhash') == previous, 'common history')
        mining = [rate(call('getsettings')['minminingtxfee']) for call in (low, high)]
        pool = [rate(call('getmempoolinfo')['mempoolminfee']) for call in (low, high)]
        check(mining == [1, 10000], ('fee configuration', mining))
        fee = 1000
        raw = signed_tx(key, [(double(coinbase(5, payment)), 0, REWARD)],
                        [(REWARD-fee, payment)])
        check(mining[0]*len(raw) < fee*1000 < mining[1]*len(raw), 'fee outside test range')
        txid = low('sendrawtransaction', raw.hex())
        wait(lambda: txid in high('getrawmempool'), 'same transaction in both pools')

        def selected(call):
            return any(entry['data'] == raw.hex() for entry in call('getblocktemplate')['transactions'])

        wait(lambda: selected(low), 'selected by lower-fee miner')
        check(not selected(high), 'higher-fee miner should skip low fee')
        tip = mine(low, payment, [raw])
        wait(lambda: high('getbestblockhash') == tip, 'same accepted block')
        check(txid not in high('getrawmempool'), 'pending transaction after confirmation')
        report('fee-policy', mining_per_kB=mining, pool_per_kB=pool, fee=fee,
               bytes=len(raw), transaction=txid, template_selected=[True, False],
               accepted_tip=tip, nodes=2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    key = Key()
    try:
        exercise(args.daemon, Path(tempfile.mkdtemp(prefix='policy-', dir=args.scratch)), key)
    finally:
        key.close()
