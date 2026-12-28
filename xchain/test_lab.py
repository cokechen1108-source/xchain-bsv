#!/usr/bin/env python3
"""Offline xchain-labd smoke test. Keep all test directories for inspection."""
import argparse
import base64
import hashlib
import http.client
import json
import socket
import struct
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

CHAIN = "xchain-lab-v1"
HOST = "127.0.0.1"
TIME = 1798416000
BITS = 0x207FFFFF
STAMP = b"xChain lab v1 | isolated test | no monetary value"


def check(ok, label):
    if not ok:
        raise AssertionError(label)


def hash256(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def block(height, previous, *, bad_root=False, reward=0, script=0x6a, bits=BITS):
    target = (bits & 0x7FFFFF) << (8 * ((bits >> 24) - 3))
    # CScript << 486604799 << CScriptNum(4) << timestamp. Later coinbases
    # start with OP_1 .. OP_3 followed by a 38-byte push, for a 101-byte tx.
    sig = (bytes.fromhex("04ffff001d0104") + bytes([len(STAMP)]) + STAMP
           if height == 0 else bytes([0x50 + height, 38]) + bytes(38))
    tx = (struct.pack("<IB", 1, 1) + bytes(32) + struct.pack("<IB", 0xFFFFFFFF, len(sig))
          + sig + struct.pack("<IBQBB", 0xFFFFFFFF, 1, reward, 1, script) + bytes(4))
    root = hash256(tx)
    if bad_root:
        root = bytes([root[0] ^ 1]) + root[1:]  # Keep a valid proof of work.
    prefix = struct.pack("<I32s32sII", 0x20000000 if height else 1,
                         previous, root, TIME + 300 * height, bits)
    for nonce in range(10000):
        header = prefix + struct.pack("<I", nonce)
        digest = hash256(header)
        if int.from_bytes(digest, "little") <= target:
            return digest, (header + b"\x01" + tx).hex()
    raise AssertionError("unexpected PoW search limit")


def command(daemon, data):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    return [str(daemon), f"-datadir={data}", f"-rpcport={port}"], port


def reject(daemon, data, flag=None):
    args, _ = command(daemon, data)
    if flag:
        args.append(flag)
    proc = subprocess.run(args, cwd=data, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10)
    check(proc.returncode == 1 and b"xchain-labd:" in proc.stderr,
          f"startup guard failed for {flag or 'unmarked nonempty directory'}")
    check(not (data / CHAIN / ".cookie").exists(), "RPC started for a rejected case")


@contextmanager
def running(daemon, data):
    args, port = command(daemon, data)
    proc = subprocess.Popen(args, cwd=data, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def rpc(method, *params, expected_error=None):
        check(proc.poll() is None, f"daemon exited with code {proc.returncode}")
        cookie = (data / CHAIN / ".cookie").read_bytes().strip()
        headers = {"Authorization": "Basic " + base64.b64encode(cookie).decode("ascii"),
                   "Content-Type": "application/json"}
        conn = http.client.HTTPConnection(HOST, port, timeout=5)
        try:
            req = {"id": 1, "method": method, "params": params}
            conn.request("POST", "/", json.dumps(req), headers)
            response = conn.getresponse()
            check(response.status in (200, 404, 500), f"{method} HTTP {response.status}")
            reply = json.loads(response.read())
        finally:
            conn.close()
        code = (reply.get("error") or {}).get("code")
        if code == -28:
            raise BlockingIOError("RPC warming up")
        check(reply.get("id") == 1 and code == expected_error, f"{method} RPC code {code}")
        return reply["result"] if code is None else None

    try:
        until = time.monotonic() + 60
        while True:
            try:
                info = rpc("getblockchaininfo")
                break
            except (OSError, http.client.HTTPException):
                if time.monotonic() > until:
                    raise TimeoutError("RPC startup timeout") from None
                time.sleep(0.2)
        check(info["chain"] == CHAIN, "wrong chain")
        check(rpc("getnetworkinfo")["networkactive"] is False, "network is active")
        check(rpc("getconnectioncount") == 0, "unexpected peers")
        rpc("setnetworkactive", False, expected_error=-32601)
        print("Verified P2P disabled, no connections, setnetworkactive blocked", flush=True)
        yield rpc
        check(rpc("getconnectioncount") == 0, "peers appeared")
        rpc("stop")
        check(proc.wait(timeout=30) == 0, "unclean shutdown")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def tip(rpc, height, digest):
    expected = digest[::-1].hex()
    check(rpc("getblockcount") == height, f"wrong height at {height}")
    check(rpc("getbestblockhash") == rpc("getblockhash", height) == expected,
          f"wrong hash at {height}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daemon", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    daemon = args.daemon.resolve(strict=True)
    root = Path(tempfile.mkdtemp(prefix="lab-qa-", dir=args.work_dir.resolve(strict=True)))
    print(f"Retained test directory: {root}", flush=True)
    for flag in ("-regtest", "-connect=", "-magicbytes=", "-conf", "-listen=1"):
        reject(daemon, Path(tempfile.mkdtemp(dir=root)), flag)
    foreign = Path(tempfile.mkdtemp(dir=root))
    (foreign / "unrelated").touch()
    reject(daemon, foreign)
    check((foreign / "unrelated").exists(), "foreign data changed")
    mismatch = Path(tempfile.mkdtemp(dir=root))
    (mismatch / ".xchain-lab-v1").write_text("f" * 64 + "\n")
    reject(daemon, mismatch)
    linked = Path(tempfile.mkdtemp(dir=root))
    (linked / ".xchain-lab-v1").write_text(block(0, bytes(32))[0][::-1].hex() + "\n")
    (linked / CHAIN).symlink_to(foreign, target_is_directory=True)
    reject(daemon, linked)
    check(list(foreign.iterdir()) == [foreign / "unrelated"], "wrote into linked directory")
    data = Path(tempfile.mkdtemp(prefix="node-", dir=root))
    genesis, _ = block(0, bytes(32))
    print("Startup guards passed. Expected genesis", genesis[::-1].hex(), flush=True)
    sequence = []
    with running(daemon, data) as rpc:
        tip(rpc, 0, genesis)
        previous = genesis
        cases = [
            ("merkle", {"bad_root": True}, "bad-txnmrklroot"),
            ("nonzero", {"reward": 1}, "xchain-lab-nonzero-or-spendable"),
            ("spendable", {"script": 0x51}, "xchain-lab-nonzero-or-spendable"),
            ("difficulty", {"bits": 0x203fffff}, "bad-diffbits"),
        ]
        for name, fields, expected in cases:
            _, invalid = block(1, genesis, **fields)
            reason = rpc("submitblock", invalid)
            check(reason == expected, f"unexpected rejection for {name}: {reason!r}")
            tip(rpc, 0, genesis)
            print("Rejected", name, reason, "tip unchanged", flush=True)
        for height in (1, 2, 3):
            previous, raw = block(height, previous)
            sequence.append((height, raw, previous))
            result = rpc("submitblock", raw)
            check(result is None, f"block {height} rejected: {result!r}")
            tip(rpc, height, previous)
            print(height, previous[::-1].hex(), flush=True)
        check(rpc("submitblock", raw) == "duplicate", "duplicate accepted")
        tip(rpc, 3, previous)
        print("Duplicate recognized, tip unchanged", flush=True)
    marker = data / ".xchain-lab-v1"
    check(marker.is_file(), "missing lab marker")
    with running(daemon, data) as rpc:
        tip(rpc, 3, previous)
        check(rpc("getblockhash", 0) == genesis[::-1].hex(), "genesis changed on restart")
    check(marker.is_file(), "marker lost on restart")
    # No shared database or peer link. Drive a fresh second node with the
    # original bytes, checking every accepted block against the first run.
    replica = Path(tempfile.mkdtemp(prefix="replica-", dir=root))
    with running(daemon, replica) as rpc:
        tip(rpc, 0, genesis)
        for height, raw, digest in sequence:
            check(rpc("submitblock", raw) is None, f"replica rejected block {height}")
            tip(rpc, height, digest)
        print("Second directory matches every block", rpc("getbestblockhash"), flush=True)
    for directory in (data, replica):
        check(not (directory / CHAIN / ".cookie").exists(), "stale RPC cookie after stop")
        check(not (directory / CHAIN / "wallet.dat").exists(), "unexpected wallet file")
        with (directory / CHAIN / "blocks" / "blk00000.dat").open("rb") as f:
            check(f.read(4) == hashlib.sha256(b"xchain-lab-v1:disk").digest()[:4],
                  "unexpected block file magic")
    print("PASS isolated RPC, genesis, rejection cases, three blocks, restart and offline replay")


if __name__ == "__main__":
    main()
