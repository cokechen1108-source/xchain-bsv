"""Measure completed local P2P submissions, including rejection replies, on fast-v4 only."""
from contextlib import closing, contextmanager
from hashlib import sha256
import os
from pathlib import Path
import select
import shlex
import socket
from struct import pack
import subprocess
import tempfile
import time

from limits import (GENESIS, HOST, LOAD, Key, check, digest, double, emit, funding,
                    keylock, mine, node, options, ports, txid, wait, warmup)

MAGIC = bytes.fromhex('87b28d6c')
REASON = 'pq-peer-rate'


def frame(command, body=b''):
    return pack('<4s12sI4s', MAGIC, command, len(body), double(body)[:4]) + body


def read(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(n - len(data))
        check(part, 'unexpected disconnect')
        data.extend(part)
    return bytes(data)


def message(sock):
    header = read(sock, 24)
    size = int.from_bytes(header[16:20], 'little')
    check(header[:4] == MAGIC and size <= 2000000, 'local response header')
    payload = read(sock, size)
    check(double(payload)[:4] == header[20:], 'local response checksum')
    command = header[4:16].rstrip(b'\0')
    if command == b'ping':
        sock.sendall(frame(b'pong', payload))
    return command, payload


@contextmanager
def connect(port):
    with socket.create_connection((HOST, port), timeout=8) as sock:
        addr = pack('<Q', 1) + bytes(10) + bytes.fromhex('ffff7f000001') + pack('>H', port)
        payload = (pack('<iQq', 70016, 1, int(time.time())) + addr + addr + os.urandom(8)
                   + b'\x00' + pack('<iBB', 506, 1, 0) + bytes.fromhex(GENESIS)[::-1])
        sock.sendall(frame(b'version', payload))
        while True:
            cmd, data = message(sock)
            if cmd == b'version':
                check(data.endswith(bytes.fromhex(GENESIS)[::-1]), 'wrong local genesis')
                sock.sendall(frame(b'verack'))
            if cmd == b'verack':
                break
        yield sock


def collect(sock, rpc, submitted):
    denied = {}
    start = time.monotonic()
    while True:
        while select.select([sock], [], [], 0)[0]:
            cmd, data = message(sock)
            if cmd != b'reject':
                continue
            check(data[:4] == b'\x02tx\x40', ('unexpected rejection', data[:4].hex()))
            tx = data[-32:][::-1].hex()
            reason = data[5:5 + data[4]].decode('ascii')
            check(tx in submitted and reason == REASON, ('unexpected denial', tx, reason))
            denied[tx] = reason
        accepted = set(rpc('getrawmempool')) & submitted
        check(not accepted.intersection(denied), 'pool/reject overlap')
        if len(accepted) + len(denied) == len(submitted):
            return accepted, denied
        check(time.monotonic() - start < 15,
              ('missing verdicts', len(submitted), len(accepted), len(denied)))
        time.sleep(.01)


def configured(daemon, scratch, rate):
    wrapper = scratch / 'with-rate'
    wrapper.write_text('#!/bin/sh\nexec ' + shlex.quote(str(daemon.resolve(strict=True)))
                       + ' -pqpeercheckspersecond=' + str(rate) + ' "$@"\n')
    wrapper.chmod(0o700)
    return wrapper


def invalid_options(daemon, scratch):
    bad = ['0', '-1', '2.5', '', '1000001', '1x']
    for value in bad:
        result = subprocess.run([daemon, '-xchainpq=1', '-pqfast=1',
                                 '-pqpeercheckspersecond=' + value, '-datadir=' + str(scratch)],
                                capture_output=True, cwd=scratch, timeout=5, env={'HOME': str(scratch)})
        check(result.returncode and b'Invalid -pqpeercheckspersecond' in result.stderr, value)
    emit('invalid-options', rejected=bad)


def run(args):
    check(LOAD == '0', 'only fast-v4')
    root = Path(tempfile.mkdtemp(dir=args.scratch, prefix='pressure-')).resolve()
    invalid_options(args.after.resolve(), root)
    with closing(Key()) as key:
        lock = keylock(key)
        fund, spend = funding(key, lock, 1100)
        warm = spend(1024, 1)
        batch = [spend(i, 16) for i in range(0, 1024, 16)]
        ids = {txid(raw) for raw in batch}
        # The final signature is the only byte edited. All preceding inputs
        # remain valid because the signature digest excludes unlocking scripts.
        bad = bytearray(spend(1025, 16))
        bad[-1500] ^= 1
        bad = bytes(bad)
        local = spend(1041, 1)
        frames = b''.join(frame(b'tx', raw) for raw in batch)
        emit('fixture', transactions=len(ids), authorizations=1024,
             wire_sha256=sha256(frames).hexdigest(), bytes=len(frames))
        for side, daemon in [('before', args.before), ('after', args.after),
                             ('configured', args.after)]:
            path = configured(daemon, root, 16) if side == 'configured' else daemon
            port, = ports(1)
            with node(path, root / side, port) as rpc:
                warmup(rpc, lock, fund)
                with connect(port) as sock, connect(port) as second:
                    wait(lambda: len(rpc('getpeerinfo')) == 2, 'two local sockets')
                    sock.sendall(frame(b'tx', warm))
                    check(collect(sock, rpc, {txid(warm)})[0] == {txid(warm)}, 'normal pool')
                    normal_tip = mine(rpc, lock, [warm])
                    start = time.monotonic_ns()
                    sock.sendall(frames)
                    accepted, denied = collect(sock, rpc, ids)
                    elapsed = (time.monotonic_ns() - start) / 1e6
                    check(len(denied) >= 2 if side != 'before' else not denied,
                          'unexpected pressure outcome')
                    emit('pressure', side=side, daemon_sha256=digest(daemon),
                         accepted=len(accepted), limited=len(denied), normal_tip=normal_tip,
                         elapsed_ms=round(elapsed, 3), reason=REASON if denied else None)
                    if side != 'configured':
                        continue
                    second.sendall(frame(b'tx', bad))
                    check(txid(bad) in collect(second, rpc, {txid(bad)})[1],
                          'same IP, second connection must share exhausted budget')
                    check('pq-signature' in rpc('sendrawtransaction', bad.hex(), reject=True)['message'],
                          'local recheck of deliberately incorrect final signature')
                    start = time.monotonic_ns()
                    check(rpc('sendrawtransaction', local.hex()) == txid(local), 'RPC exempt')
                    latency = (time.monotonic_ns() - start) / 1e6
                    info = rpc('getpeerinfo')
                    check(len(info) == 2 and all(p['banscore'] == 0 for p in info)
                          and not rpc('listbanned'), 'rate limit must not punish peers')
                    # An identical refused transaction must be eligible after
                    # refill without waiting for a new block to flush rejects.
                    retry, replay = [tx for tx in batch if txid(tx) in denied][:2]
                    time.sleep(2.5)
                    second.sendall(frame(b'tx', retry))
                    check(txid(retry) in collect(second, rpc, {txid(retry)})[0], 'refill')
                    # Block validation must ignore the local refusal and quota.
                    tip = mine(rpc, lock, [replay, local, retry])
                    emit('isolation', per_second=16, sockets=2, same_ip_budget=True,
                         last_invalid='pq-signature', last_invalid_limited=True,
                         banscores=[p['banscore'] for p in info], listbanned=[],
                         rpc_ms=round(latency, 3), refilled=True,
                         accepted_after_refill=txid(retry), block_includes_refused=txid(replay),
                         tip=tip)
    emit('complete', passed=True)


if __name__ == '__main__':
    run(options())
