"""Exact M1 block limits. No wallet, persisted key, or external connection."""
import argparse
from pathlib import Path
import tempfile

from accept import (Key, REWARD, block, check, coinbase, double, keylock,
                    mine, node, ports, report, signed_tx, wait)


def check_budget(daemon, scratch, key):
    lock = keylock(key)
    a, b = ports(2)
    with node(daemon, scratch / 'origin', a) as rpc, node(daemon, scratch / 'peer', b, a) as peer:
        wait(lambda: rpc('getconnectioncount') == 1, 'peer connection')
        for _ in range(101):
            mine(rpc, lock)
        # Independent outputs avoid conflicts. Use 8 full transactions plus
        # one ordinary spend so only the aggregate limit is crossed.
        unit = (REWARD - 100_000) // 1025
        fund = signed_tx(key, [(double(coinbase(1, lock)), 0, REWARD)],
                         [(unit, lock)] * 1025)
        parent = mine(rpc, lock, [fund])
        wait(lambda: peer('getbestblockhash') == parent, 'funding propagation')
        ref = double(fund)
        txs = []
        weights = {}
        for first in range(0, 1025, 128):
            sources = [(ref, n, unit) for n in range(first, min(first + 128, 1025))]
            tx = signed_tx(key, sources, [(unit * len(sources) - 100_000, lock)])
            txs.append(tx)
            txid = rpc('sendrawtransaction', tx.hex())
            check(txid == double(tx)[::-1].hex(), 'wrong pool transaction')
            weights[txid] = len(sources)
        check(set(rpc('getrawmempool')) == set(weights), 'all nine valid separately')
        height = rpc('getblockcount') + 1
        invalid, wire = block(height, parent, lock, txs)
        reason = rpc('submitblock', wire.hex())
        check(reason == 'pq-block-budget' and rpc('getbestblockhash') == parent,
              ('unexpected overflow result', reason))
        report('block-over-limit', checks=1025, candidate=invalid, reason=reason,
               unchanged_tip=parent, individually_accepted=len(weights))

        # Exercise the upstream journal assembler separately from our candidate.
        def template():
            items = rpc('getblocktemplate')['transactions']
            return [double(bytes.fromhex(item['data']))[::-1].hex() for item in items]

        wait(lambda: len(template()) == 8, 'bounded native block template')
        proposed = template()
        check(len(set(proposed)) == 8 and sum(weights[t] for t in proposed) == 1024,
              'template did not stop at 1024')
        report('native-template-boundary', checks=sum(weights[t] for t in proposed),
               selected=len(proposed), pool_checks=sum(weights.values()))
        tip = mine(rpc, lock, txs[:-1])
        wait(lambda: peer('getbestblockhash') == tip, '1024-check block on peer')
        check(rpc('getrawmempool') == [double(txs[-1])[::-1].hex()], 'overflow spend lost')
        report('block-at-limit', checks=1024, height=height, tip=tip, peer_agrees=True)
        wait(lambda: template() == [double(txs[-1])[::-1].hex()], 'budget reset for next template')
        final = mine(rpc, lock, [txs[-1]])
        wait(lambda: peer('getbestblockhash') == final, 'next block on peer')
        check(not rpc('getrawmempool'), 'pool not empty')
        report('next-block', checks=1, height=height+1, tip=final, peer_agrees=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--daemon', required=True, type=Path)
    ap.add_argument('--scratch', required=True, type=Path)
    args = ap.parse_args()
    path = Path(tempfile.mkdtemp(prefix='budget-', dir=args.scratch))
    private = Key()
    try:
        check_budget(args.daemon, path, private)
    finally:
        private.close()
