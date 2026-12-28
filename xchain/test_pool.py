#!/usr/bin/env python3
"""Check v2 pool eviction, reorgs and signed input bounds in both validation modes."""
import argparse
import tempfile
from pathlib import Path

from localnet import CHAIN, block, check, coinbase, mine, next_bits, relay, running, tip
from pq import Key
from tx import Source, Tx, account, lock, p2pk, pending, timed, txid


def accept(rpc, raw):
    check(rpc("sendrawtransaction", raw.hex()) == txid(raw), "not submitted")
    check(txid(raw) in rpc("getrawmempool"), "not in pool")


def reject(rpc, raw, reason):
    before = tip(rpc)
    error = rpc("sendrawtransaction", raw.hex(), expected_error="any")
    check(reason in error["message"], f"wrong pool error {error}")
    _, candidate = block(before[0] + 1, before[1], LOCK, [raw], bits=next_bits(rpc))
    status = rpc("submitblock", candidate)
    check(status == reason and tip(rpc) == before, f"wrong block error {status}")
    print(f"reject bytes={len(raw)} pool={error['message']} block={status}", flush=True)


# The rejected candidate's coinbase output is independent of spend ownership.
LOCK = b"\x20" + bytes(32) + b"\x75\x51"


def exercise(a, b):
    owner = Key()
    own = p2pk(owner.public)
    target = lock(own)
    old = account(owner.public, Key().public, Key().public, 3)
    wait = pending(old, account(Key().public, Key().public, Key().public, 3))
    delay = timed(owner.public, 125, 3)
    reward = 5_000_000_000

    def source(height):
        return Source(txid(coinbase(height, target)), 0, reward, own)

    for _ in range(121):
        mine(a, target)
    redeems = [own] * 66 + [wait, delay]
    outputs = [(100_000, lock(r)) for r in redeems]
    outputs.append((reward - 100_000 * len(outputs) - 1_000, target))
    tx = Tx([source(1)], outputs)
    raw = tx.signed(owner)
    mine(a, target, [raw])
    sources = [tx.output(raw, i, r) for i, r in enumerate(redeems)]
    p = Tx([sources[65]], [(99_000, target)], expiry=123)
    parent = p.signed(owner)
    child = Tx([p.output(parent, 0, own)], [(98_000, target)]).signed(owner)
    # A cancellation has no envelope expiry but ceases to be valid at age 3.
    cancel = Tx([sources[66]], [(99_000, lock(old))]).signed(owner, mode=6)
    for data in (parent, child, cancel):
        accept(a, data)
    mine(a, target)
    check(a("getrawmempool") == [txid(cancel)], "expired parent or child in pool")
    mine(a, target)
    check(a("getrawmempool") == [], "late cancellation still pending")
    locked = Tx([sources[67]], [(99_000, target)]).signed(owner)
    accept(a, locked)
    last = a("getbestblockhash")
    a("invalidateblock", last)
    check(a("getrawmempool") == [], "early timed payment survived rollback")
    a("reconsiderblock", last)
    check(tip(a)[0] == 124, "failed to restore branch")
    print("PASS expired descendants, age transition, rollback revalidation", flush=True)
    check(relay(a, b) == 124, "failed to copy branch")

    def signed(count):
        return Tx(sources[:count], [(count * 100_000 - 1_000, target)]).signed(owner)

    allowed, excess = signed(64), signed(65)
    # Change only the last signature. All 63 earlier inputs still verify.
    pos = allowed.rindex(owner.public) + len(owner.public) + 10
    altered = allowed[:pos] + bytes([allowed[pos] ^ 1]) + allowed[pos + 1:]
    for node in (a, b):
        reject(node, excess, "xc-shape")
        reject(node, altered, "xc-signature")
        accept(node, allowed)
        accept(node, locked)
    others = [Tx([source(i)], [(reward - 1_000, target)]).signed(owner) for i in range(2, 22)]
    digest, raw_block = mine(a, target, [allowed, locked, *others])
    check(b("submitblock", raw_block) is None, "serial submit failed")
    check(tip(a) == tip(b) == (125, digest), "serial/parallel tips differ")
    for node in (a, b):
        check(node("getrawmempool") == [], "confirmed spends left in pool")
        check(node("gettxout", txid(allowed), 0)["confirmations"] == 1, "missing output")
    print(f"PASS 64 inputs bytes={len(allowed)} txns=23 hash={digest[::-1].hex()}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daemon", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="pool-", dir=args.work_dir.resolve(strict=True)))
    print("Retained test directory", root, flush=True)
    a, b = root / "parallel", root / "serial"
    with running(args.daemon, a) as first, running(args.daemon, b, serial=True) as second:
        exercise(first, second)
    for data, count in ((a, 2), (b, 1)):
        log = (data / CHAIN / "bitcoind.log").read_text()
        check(f"Using {count} threads for block transaction verification" in log, "thread count")
        line = f"xchain-local-v2 height=125 transactions=23 groups={count}"
        check(line in log, "unexpected transaction grouping")
        print("PASS", data.name, line, flush=True)


if __name__ == "__main__":
    main()
