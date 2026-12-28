"""Helpers for the isolated xchain-local-v2 experiment. No outside peers."""
import base64
import hashlib
import http.client
import json
import os
import socket
import struct
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

CHAIN = "xchain-local-v2"
HOST = "127.0.0.1"
TIME = 1767225600
BITS = 0x207FFFFF
STAMP = b"xChain local v2 | isolated test | no monetary value"


def check(ok, label):
    if not ok:
        raise AssertionError(label)


def hash256(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


GENESIS = "552d10b5d9eb6af3dd4516f072608cf1c089cca886ad27dd7b55e6c3aa7ed976"
SPACING = 300
WINDOW = 8


def command(daemon, data):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    return [str(daemon), '-xchainlocal', f"-datadir={data}", f"-rpcport={port}"], port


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
def running(daemon, data, serial=False, *, p2p=None, peers=()):
    daemon = Path(daemon).resolve(strict=True)
    data = Path(data).absolute()
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    args, port = command(daemon, data)
    if serial:
        args.append("-xchainserial")
    if p2p is not None:
        args.append(f"-xchainp2p={p2p}")
    args.extend(f"-xchainpeer={peer}" for peer in peers)
    child_env = {k: v for k, v in os.environ.items() if k in {
        "PATH", "LANG", "LC_ALL", "TMPDIR", "TZ", "SYSTEMROOT", "LD_LIBRARY_PATH",
        "DYLD_LIBRARY_PATH"}}
    child_env["HOME"] = str(data)
    proc = subprocess.Popen(args, cwd=data, env=child_env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def rpc(method, *params, expected_error=None):
        check(proc.poll() is None, f"daemon exited with code {proc.returncode}")
        cookie = (data / CHAIN / ".cookie").read_bytes().strip()
        headers = {"Authorization": "Basic " + base64.b64encode(cookie).decode("ascii"),
                   "Content-Type": "application/json"}
        conn = http.client.HTTPConnection(HOST, port, timeout=60)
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
        if expected_error == "any":
            check(reply.get("id") == 1 and code is not None, f"{method} unexpectedly accepted")
            return reply["error"]
        check(reply.get("id") == 1 and code == expected_error, f"{method} RPC code {code}, expected {expected_error}, {reply.get('error')}")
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
        check(rpc("getnetworkinfo")["networkactive"] == (p2p is not None), "wrong network mode")
        if p2p is None:
            check(rpc("getconnectioncount") == 0, "unexpected peers")
        rpc("setnetworkactive", False, expected_error=-32601)
        check(rpc("getblockhash", 0) == GENESIS, "wrong genesis")
        rpc.port = port
        yield rpc
        if p2p is None:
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


def encode_count(n):
    if n < 253:
        return bytes([n])
    if n <= 0xffff:
        return b"\xfd" + struct.pack("<H", n)
    if n <= 0xffffffff:
        return b"\xfe" + struct.pack("<I", n)
    return b"\xff" + struct.pack("<Q", n)


def coinbase(height, lock, reward=5_000_000_000, tag=b""):
    """Return raw coinbase. The scriptSig always starts with a minimal BIP34 height."""
    if height == 0:
        sig = bytes.fromhex("04ffff001d0104") + bytes([len(STAMP)]) + STAMP
        reward, lock = 0, b"\x6a"
    else:
        check(height > 0, "negative height")
        if height <= 16:
            prefix = bytes([0x50 + height])
        else:
            n = (height.bit_length() + 8) // 8
            prefix = bytes([n]) + height.to_bytes(n, "little")
        sig = prefix + b"\x20" + hash256(tag)
    return (struct.pack("<IB", 1, 1) + bytes(32) + struct.pack("<IB", 0xffffffff, len(sig))
            + sig + struct.pack("<IBQ", 0xffffffff, 1, reward)
            + encode_count(len(lock)) + lock + bytes(4))


def target(bits):
    exponent, mantissa = bits >> 24, bits & 0x7fffff
    return (mantissa << (8 * exponent)) >> 24


def compact(value):
    size = (value.bit_length() + 7) // 8
    mantissa = (value << 24) >> (8 * size)
    if mantissa & 0x800000:
        mantissa >>= 8
        size += 1
    return (size << 24) | mantissa


def block(height, previous, lock, txs=(), *, bits=BITS, timestamp=None,
          reward=5_000_000_000, tag=b""):
    wire = [coinbase(height, lock, reward, tag)]
    wire.extend(bytes.fromhex(tx) if isinstance(tx, str) else tx for tx in txs)
    level = [hash256(tx) for tx in wire]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [hash256(a + b) for a, b in zip(level[::2], level[1::2])]
    if timestamp is None:
        timestamp = TIME + height * SPACING
    prefix = struct.pack("<I32s32sII", 0x20000000 if height else 1,
                         previous, level[0], timestamp, bits)
    limit = target(bits)
    for nonce in range(1_000_000):
        header = prefix + struct.pack("<I", nonce)
        digest = hash256(header)
        if int.from_bytes(digest, "little") <= limit:
            return digest, (header + encode_count(len(wire)) + b"".join(wire)).hex()
    raise AssertionError("local PoW search limit exceeded")


def tip(rpc):
    info = rpc("getblockchaininfo")
    return info["blocks"], bytes.fromhex(info["bestblockhash"])[::-1]


def _required(rpc, header):
    height = header["height"]
    bits = int(header["bits"], 16)
    if height < WINDOW or height % WINDOW:
        return bits
    start = rpc("getblockheader", rpc("getblockhash", height - WINDOW))
    span = WINDOW * SPACING
    observed = min(max(header["time"] - start["time"], span // 4), span * 4)
    return compact(min((1 << 255) - 1, max(1, target(bits) * observed // span)))


def next_bits(rpc):
    return _required(rpc, rpc("getblockheader", rpc("getbestblockhash")))


def mine(rpc, lock, txs=(), *, timestamp=None, reward=5_000_000_000, tag=b""):
    current = rpc("getbestblockhash")
    header = rpc("getblockheader", current)
    previous = bytes.fromhex(current)[::-1]
    if timestamp is None:
        timestamp = header["time"] + SPACING
    digest, raw = block(header["height"] + 1, previous, lock, txs,
                        bits=_required(rpc, header), timestamp=timestamp,
                        reward=reward, tag=tag)
    result = rpc("submitblock", raw)
    check(result is None, f"submitblock rejected height {header['height'] + 1}, {result}")
    check(rpc("getbestblockhash") == digest[::-1].hex(), "candidate did not become tip")
    return digest, raw


def relay(source, destination):
    """Transfer a snapshot of a leading local branch via loopback RPC, verifying each hash."""
    check(source("getblockhash", 0) == destination("getblockhash", 0) == GENESIS,
          "relay chain mismatch")
    height, digest = tip(source)
    shared = min(height, destination("getblockcount"))
    while shared and source("getblockhash", shared) != destination("getblockhash", shared):
        shared -= 1
    for index in range(shared + 1, height + 1):
        wanted = source("getblockhash", index)
        raw = source("getblock", wanted, 0)
        check(hash256(bytes.fromhex(raw[:160]))[::-1].hex() == wanted, "relay header mismatch")
        status = destination("submitblock", raw)
        # A valid sibling at equal work is stored as a side branch. Upstream
        # submitblock then returns "inconclusive" until its successor wins.
        if status == "inconclusive" and index < height:
            side = destination("getblockheader", wanted)
            flags = side["status"]
            check(side["hash"] == wanted and side["height"] == index and flags["data"]
                  and not flags["failed"] and not flags["parent failed"], "invalid side branch")
        else:
            check(status in (None, "duplicate"), f"relay rejected at {index}, {status}")
    check(tip(source) == tip(destination) == (height, digest), "relay tips diverged")
    return height - shared


def free_ports(count):
    """Choose distinct loopback endpoints. The daemon must still bind each one."""
    from contextlib import ExitStack
    with ExitStack() as stack:
        ports = []
        while len(ports) < count:
            sock = stack.enter_context(socket.socket())
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
            if port not in (39452, 39453, 39462, 39463, 39466, 39467):
                ports.append(port)
        return ports


def wait_for(predicate, description, timeout=30):
    deadline = time.monotonic() + timeout
    pause = .005
    while not predicate():
        if time.monotonic() >= deadline:
            raise TimeoutError(description)
        time.sleep(pause)
        pause = min(.15, pause * 1.5)


def wait_tip(node, expected, timeout=30):
    """Observe a P2P result without calling submitblock on the receiver."""
    wait_for(lambda: node("getbestblockhash") == expected, "P2P tip " + expected, timeout)
