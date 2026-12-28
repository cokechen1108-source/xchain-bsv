#!/usr/bin/env python3
"""Check isolation, retargeting, forks and local RPC block relay on xchain-local-v2."""
import argparse
import tempfile
from pathlib import Path

import test_lab as v1
from localnet import (BITS, CHAIN, GENESIS, TIME, block, check, mine, next_bits,
                      reject, relay, running, tip)

# Only used for blocks without transfers. No real addresses or wallets.
LOCK = b"\x20" + bytes(32) + b"\x75\x51"


def isolation(daemon, root):
    check(block(0, bytes(32), b"")[0][::-1].hex() == GENESIS, "genesis mismatch")
    check(v1.block(0, bytes(32))[0][::-1].hex() != GENESIS, "v1 genesis collision")
    for flag in ("-listen=1", "-connect=", "-rpcbind=0.0.0.0", "-regtest", "-conf",
                 "-xchainlocal", "-xchainserial=1", "-txnthreadsperblock=3"):
        reject(daemon, Path(tempfile.mkdtemp(dir=root)), flag)
    foreign = Path(tempfile.mkdtemp(dir=root))
    (foreign / "outside").touch()
    reject(daemon, foreign)
    old = Path(tempfile.mkdtemp(dir=root))
    (old / ".xchain-lab-v1").write_text(v1.block(0, bytes(32))[0][::-1].hex() + "\n")
    reject(daemon, old)
    v1.reject(daemon, Path(tempfile.mkdtemp(dir=root)), "-xchainserial")
    linked = Path(tempfile.mkdtemp(dir=root))
    (linked / ("." + CHAIN)).write_text(GENESIS + "\n")
    (linked / CHAIN).symlink_to(foreign, target_is_directory=True)
    reject(daemon, linked)
    check(list(foreign.iterdir()) == [foreign / "outside"], "foreign directory changed")
    print("PASS v2 isolation, genesis", GENESIS, flush=True)


def retarget(rpc):
    # Reference vectors include compact truncation, both 4x clamps and the proof limit.
    windows = [(150, 0x203fffff), (600, 0x207ffffe), (1, 0x201fffff),
               (2000, 0x207ffffc), (900, BITS), (300, BITS)]
    current = BITS
    timestamp = TIME
    for spacing, expected in windows:
        for _ in range(8):
            check(next_bits(rpc) == current, "early retarget")
            timestamp += spacing
            mine(rpc, LOCK, timestamp=timestamp)
        before = tip(rpc)
        check(next_bits(rpc) == expected, "wrong next target")
        if expected != current:
            _, wrong = block(before[0] + 1, before[1], LOCK, bits=current, timestamp=timestamp + 1)
            result = rpc("submitblock", wrong)
            check(result == "bad-diffbits" and tip(rpc) == before,
                  f"wrong difficulty result {result}")
        print(f"next_height={before[0] + 1} window_spacing={spacing} bits={expected:08x}", flush=True)
        current = expected
    mine(rpc, LOCK)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daemon", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    daemon = args.daemon.resolve(strict=True)
    root = Path(tempfile.mkdtemp(prefix="localnet-", dir=args.work_dir.resolve(strict=True)))
    print("Retained test directory", root, flush=True)
    isolation(daemon, root)
    a, b = root / "a", root / "b"
    with running(daemon, a) as first:
        first("addnode", "127.0.0.1", "onetry", expected_error=-32601)
        first("setexcessiveblock", 99999999, expected_error=-32601)
        malformed = block(1, tip(first)[1], b"\x51")[1]
        check(first("submitblock", malformed) == "xc-coinbase" and tip(first)[0] == 0,
              "invalid coinbase lock accepted")
        retarget(first)
        with running(daemon, b) as second:
            check(relay(first, second) == 49, "initial relay")
            check(relay(first, second) == 0, "relay is not idempotent")
            # Simulate a partition, then stop one process before advancing its peer.
            mine(second, LOCK, tag=b"short-fork")
            side_tip = tip(second)
        for _ in range(3):
            mine(first, LOCK, tag=b"long-fork")
        with running(daemon, b) as second:
            check(tip(second) == side_tip and tip(first) != side_tip, "lost offline fork")
            check(relay(first, second) == 3, "failed to reconnect")
            check(first("getblockchaininfo")["chainwork"] == second("getblockchaininfo")["chainwork"],
                  "mismatched accumulated work")
            final = tip(first)
            last = final[1][::-1].hex()
            second("invalidateblock", last)
            check(tip(second)[0] == final[0] - 1, "invalidation did not rewind")
            second("reconsiderblock", last)
            check(tip(second) == final, "reconsider did not restore")
    v1.reject(daemon, a)
    with running(daemon, a) as first, running(daemon, b) as second:
        check(tip(first) == tip(second) == final, "restart lost consensus")
    print("PASS two loopback nodes, RPC relay, offline fork, reconnect, rewind, restart",
          final[0], final[1][::-1].hex(), flush=True)


if __name__ == "__main__":
    main()
