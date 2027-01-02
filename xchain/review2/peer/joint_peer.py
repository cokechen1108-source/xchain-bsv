"""Single-use loopback integration fixture. No field seal, LAN traffic or daemon changes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import os
from pathlib import Path
import select
import socket
from struct import pack
import sys
import tempfile
import threading
import time

from check_peer import admitted, build_probe, check, emit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'review1'/'limit'))
from limits import (CHAIN, FIELD, GENESIS, HOST, LOAD, Key, digest, funding,
                    keylock, node, ports, txid, warmup)
from pressure import collect, frame, message

from local_http import before_send


def version(port):
    addr = pack('<Q', 1) + bytes(10) + bytes.fromhex('ffff7f000001') + pack('>H', port)
    return frame(b'version', pack('<iQq', 70016, 1, int(time.time())) + addr + addr +
                 os.urandom(8) + b'\x00' + pack('<iBB', 506, 1, 0) + bytes.fromhex(GENESIS)[::-1])


def relay(front, back, done):
    # Only the two sockets already created by this test. No listener,
    # configurable target, decoding, message rewriting or synthetic reply.
    captured = bytearray()
    while not done.is_set():
        for source in select.select([front, back], [], [], .05)[0]:
            chunk = source.recv(65536)
            check(chunk, 'unexpected peer closure')
            if source is front:
                captured.extend(chunk)
                check(len(captured) <= 65536, 'unexpected client traffic')
                back.sendall(chunk)
            else:
                front.sendall(chunk)
    return bytes(captured)


def exercise(probe, rpc, port, raw, named):
    peers = [HOST] if named else ['127.0.0.2']
    check(not rpc('getpeerinfo') and not rpc('getrawmempool'), 'clean P2P state')
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        listener.listen(1)
        listener.settimeout(5)
        with before_send(lambda: socket.create_connection(listener.getsockname(), timeout=8)) as client:
            front, source = listener.accept()
            with front:
                front.settimeout(8)
                check(source == client.getsockname() and source[0] == HOST, 'fixture socket')
                hello = version(listener.getsockname()[1])
                client.sendall(hello)
                allow = admitted(probe, front, peers)
                check(allow == named, 'admission verdict')
                if allow:
                    with before_send(lambda: socket.create_connection((HOST, port), timeout=8)) as back:
                        with ThreadPoolExecutor(max_workers=1) as worker:
                            done = threading.Event()
                            task = worker.submit(relay, front, back, done)
                            try:
                                verified = False
                                for _ in range(32):
                                    command, data = message(client)
                                    if command == b'version':
                                        check(data.endswith(bytes.fromhex(GENESIS)[::-1]), 'node genesis')
                                        client.sendall(frame(b'verack'))
                                        verified = True
                                    if command == b'verack':
                                        break
                                check(verified and command == b'verack', 'incomplete handshake')
                                envelope = frame(b'tx', raw)
                                client.sendall(envelope)
                                accepted, denied = collect(client, rpc, {txid(raw)})
                                check(not denied and accepted == {txid(raw)}, 'P2P submission')
                                info = rpc('getpeerinfo')
                                check(len(info) == 1 and info[0]['inbound'] and info[0]['banscore'] == 0,
                                      'single inbound connection')
                            finally:
                                done.set()
                            received = task.result(timeout=10)
                        check(received.startswith(hello) and received.count(envelope) == 1,
                              'original version and exact transaction frame')
                        emit('named', source=source[0], peers=peers, node_connections=1,
                             version_and_verack=True, genesis=GENESIS, bytes_unchanged=True,
                             txid=txid(raw), accepted_to_mempool=True, banscore=0,
                             frame_sha256=hashlib.sha256(envelope).hexdigest())
                    return
            # A refused TCP session is closed before opening a node connection.
            try:
                check(client.recv(1) == b'', 'unlisted client received data')
            except ConnectionResetError:
                pass
            check(not rpc('getpeerinfo') and not rpc('getrawmempool'), 'unexpected node activity')
            emit('unlisted-same-subnet', source=source[0], peers=peers, connection_closed=True,
                 node_connections=0, mempool=0, version_reply=False)


def run(build, scratch):
    check(not FIELD and LOAD == '0' and HOST == '127.0.0.1' and CHAIN == 'xchain-pq-fast-v4',
          'fixed fast chain and loopback only')
    work = Path(tempfile.mkdtemp(prefix='peer-joint-', dir=scratch)).resolve()
    daemon = (build/'src/bitcoind').resolve(strict=True)
    before = digest(daemon)
    probe = build_probe(build, work)
    port, = ports(1)
    with closing(Key()) as key, node(daemon, work/'data', port, expected_genesis=GENESIS) as rpc:
        lock = keylock(key)
        fund, spend = funding(key, lock, 2)
        warmup(rpc, lock, fund)
        raw = spend(0, 1)
        for named in (False, True):
            exercise(probe, rpc, port, raw, named)
    check(before == digest(daemon), 'node binary changed')
    emit('complete', passed=True, scope='loopback test adapter + native admission + fast daemon',
         chain=CHAIN, daemon_sha256=before, field_daemon=False, stopped=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    run(args.build, args.scratch)
