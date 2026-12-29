"""Authorization invariants on a fresh private test chain, including multi-input spends."""
import argparse
from pathlib import Path
import tempfile

from accept import (Key, REWARD, block, check, coinbase, double, keylock,
                    mine, node, push, report, signed_tx)


def exercise(rpc, owner):
    lock = keylock(owner)
    for _ in range(505):
        mine(rpc, lock)
    # An upstream OP_TRUE output must never become an alternate authorization
    # mechanism. Keep this intentionally unspendable test value synthetic.
    unit = (REWARD - 10_000) // 3
    source = signed_tx(owner, [(double(coinbase(5, lock)), 0, REWARD)],
                       [(unit, lock), (unit, lock), (unit, b'\x51')])
    parent = mine(rpc, lock, [source])
    digest = double(source)
    inputs = [(digest, n, unit) for n in range(2)]
    outputs = [(2*unit - 10_000, lock)]
    height = rpc('getblockcount') + 1

    def reject(case, raw, expected):
        error = rpc('sendrawtransaction', raw.hex(), reject=True)
        check(expected in error['message'], (case, 'pool', error))
        blockid, wire = block(height, parent, lock, [raw], case.encode())
        result = rpc('submitblock', wire.hex())
        check(result == expected and rpc('getbestblockhash') == parent, (case, 'block', result))
        check(not rpc('getrawmempool'), case)
        report(case, pool=error['message'], block=result, candidate=blockid, tip_unchanged=True)

    # BIP143 includes the previous amount; the amount isn't in the spending wire.
    wrong = [inputs[0], (digest, 1, unit+1)]
    reject('second-input-wrong-source-amount',
           signed_tx(owner, wrong, outputs), 'pq-signature')
    reject('unsigned-unrestricted-source',
           signed_tx(owner, [(digest, 2, unit)], [(unit-10_000, lock)],
                     edit=lambda sig, pub: b''), 'pq-key-lock')
    reject('extra-stack-value',
           signed_tx(owner, inputs, outputs,
                     edit=lambda sig, pub: push(sig) + push(pub) + b'\x51'), 'pq-encoding')
    reject('unapproved-sighash',
           signed_tx(owner, inputs, outputs,
                     edit=lambda sig, pub: push(sig[:-1]+b'\x42') + push(pub)), 'pq-encoding')
    valid = signed_tx(owner, inputs, outputs)
    txid = rpc('sendrawtransaction', valid.hex())
    tip = mine(rpc, lock, [valid])
    check(rpc('gettxout', txid, 0) is not None, 'corrected spend missing')
    report('same-sources-two-valid-inputs', tip=tip, txid=txid, height=height)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    key = Key()
    try:
        with node(args.daemon, Path(tempfile.mkdtemp(prefix='auth-', dir=args.scratch))) as rpc:
            exercise(rpc, key)
    finally:
        key.close()
