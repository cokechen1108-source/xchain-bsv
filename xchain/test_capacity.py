#!/usr/bin/env python3
"""Exercise serialized byte limits with valid, signed local-v2 blocks."""
import argparse
import tempfile
from pathlib import Path

from localnet import block, check, coinbase, encode_count, mine, next_bits, running, tip
from pq import Key
from tx import Source, Tx, lock, p2pk, txid


def filled_block(height, previous, bits, amount, source, owner):
    # A chain of 500 same-block spends keeps every memo under 65,531 bytes.
    count = 500
    output = lock(source.redeem)
    overhead = 80 + len(encode_count(count + 1)) + len(coinbase(height, output))
    q, r = divmod(amount - overhead, count)
    value = source.value
    fixed = len(Tx([source], [(value, output)], memo=bytes(1024)).signed(owner)) - 1024
    transactions = []
    for i in range(count):
        size = q + int(i < r)
        tx = Tx([source], [(value, output)], memo=bytes(size - fixed))
        wire = tx.signed(owner)
        check(len(wire) == size, "unexpected transaction size")
        source = tx.output(wire, 0, source.redeem)
        transactions.append(wire)
    digest, raw = block(height, previous, output, transactions, bits=bits)
    check(len(raw) == 2 * amount, "mis-sized block")
    return digest, raw, source


def exercise(rpc, owner):
    redeem = p2pk(owner.public)
    output = lock(redeem)
    for _ in range(125):
        mine(rpc, output)
    source = Source(txid(coinbase(1, output)), 0, 5_000_000_000, redeem)
    # The same one-byte excess rejected at height 127 is legal at 128.
    cases = [(126, 31_999_999, True), (127, 32_000_001, False), (127, 32_000_000, True),
             (128, 32_000_001, True), (129, 32_999_999, True),
             (130, 33_000_001, False), (130, 33_000_000, True)]
    for height, size, accept in cases:
        before = tip(rpc)
        check(before[0] + 1 == height, "wrong candidate height")
        digest, raw, last = filled_block(height, before[1], next_bits(rpc), size, source, owner)
        result = rpc("submitblock", raw)
        del raw
        print(f"height={height} bytes={size} result={result or 'accepted'}", flush=True)
        if accept:
            check(result is None and tip(rpc) == (height, digest), "valid block rejected")
            source = last
            coin = rpc("gettxout", source.txid, 0)
            check(coin and coin["confirmations"] == 1, "missing 500th signed spend")
        else:
            check(result == "bad-blk-length" and tip(rpc) == before, "unexpected size result")
    end=tip(rpc)
    split=rpc("getblockhash",128)
    rpc("invalidateblock",split)
    check(tip(rpc)[0]==127 and rpc("gettxout",source.txid,0,False) is None,
          "large rollback retained detached spend")
    rpc("reconsiderblock",split)
    check(tip(rpc)==end and rpc("gettxout",source.txid,0,False)["confirmations"]==1,
          "large branch replay")
    print("PASS invalidate 128..130 then reconsider across capacity change",flush=True)
    return tip(rpc), source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daemon", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    data = Path(tempfile.mkdtemp(prefix="capacity-", dir=args.work_dir.resolve(strict=True)))
    print(f"Retained test directory: {data}", flush=True)
    with running(args.daemon, data) as rpc:
        final, source = exercise(rpc, Key())
    with running(args.daemon, data) as rpc:
        check(tip(rpc) == final, "changed tip after restart")
        check(rpc("gettxout", source.txid, 0)["confirmations"] == 1, "lost signed spend")
    print("PASS exact 32M/33M limits, height transition, signed spends and restart", flush=True)


if __name__ == "__main__":
    main()
