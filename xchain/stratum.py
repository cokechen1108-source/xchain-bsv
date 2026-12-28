"""Stratum V1 work service for xchain-local-v2. Only binds to IPv4 loopback."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import select
import sqlite3
import socketserver
import threading
import time

import localnet as net
from sharebook import ShareBook
from light import proof, require, target
from tx import decode_address, hash256, txid, u32

# V1 difficulty is relative to Bitcoin's difficulty-one target, NOT this
# chain's much easier initial block target. This ratio is exactly binary.
SHARE_DIFFICULTY = 3 / (1 << 33)
SHARE_LIMIT = (target(0x1D00FFFF) << 33) // 3
LINE_LIMIT = 4096
MAX_SHARES = 4096
MAX_CLIENTS = 4
JOB_TTL = 30


def flip_words(data):
    """Convert between little-endian header bytes and V1 prevhash words."""
    return b''.join(data[j:j+4][::-1] for j in range(0, len(data), 4))


def rpc_state(rpc):
    info = rpc('getmempoolinfo')
    return rpc('getbestblockhash'), info['size'], info['bytes']


@dataclass(frozen=True)
class Work:
    job_id: str
    state: tuple
    prefix: bytes
    suffix: bytes
    branch: tuple
    version: int
    stamp: int
    bits: int
    count: bytes
    wires: bytes
    expires: float

    @classmethod
    def build(cls, rpc, payout, ttl=JOB_TTL):
        """Read an ordered BIP22 template. Never accept worker-selected transactions."""
        state = rpc_state(rpc)
        data = rpc('getblocktemplate')
        block_hash, _, _ = state
        parent = rpc('getblockheader', block_hash)
        height = parent['height'] + 1
        if data['previousblockhash'] != block_hash or data['height'] != height:
            return None  # Tip advanced. Poll again without publishing a stale job.
        bits = int(data['bits'], 16)
        require(target(bits) == int(data['target'], 16) <= SHARE_LIMIT, 'invalid target')
        expected = net.next_bits(rpc)
        if rpc('getbestblockhash') != block_hash:
            return None
        require(bits == expected, 'unexpected nBits')
        require(data['sizelimit'] == (32_000_000 if height < 128 else 33_000_000), 'capacity')
        # Advance on the lab's virtual block clock, capped by the node's clock.
        stamp = max(data['mintime'], min(parent['time'] + net.SPACING, data['curtime']))
        require(stamp <= data['curtime'], 'invalid template time')

        ids, wires, fees = [], [], 0
        for row in data['transactions']:
            wire = bytes.fromhex(row['data'])
            require(txid(wire) == row['txid'], 'transaction mismatch')
            require(all(0 < i <= len(ids) for i in row['depends']), 'unordered dependency')
            ids.append(row['txid'])
            wires.append(wire)
            fees += row['fee']
        require(len(set(ids)) == len(ids), 'duplicate transaction')
        reward = (5_000_000_000 >> (height // 210_000)) + fees
        require(reward == data['coinbasevalue'], 'coinbase value mismatch')
        job_id = secrets.token_hex(12)
        coinbase = net.coinbase(height, payout, reward, tag=bytes.fromhex(job_id))
        # net.coinbase ends its scriptSig with a 32 byte data push. Leave
        # 24 bytes of the per-job tag, followed by two 4 byte extranonces.
        end = 42 + coinbase[41]
        require(coinbase[end-33] == 32, 'unexpected coinbase format')
        count = net.encode_count(1 + len(wires))
        body = b''.join(wires)
        require(80 + len(count) + len(coinbase) + len(body) <= data['sizelimit'], 'block too large')
        branch = tuple(proof(['00' * 32] + ids, 0))
        return cls(job_id, state, coinbase[:end-8], coinbase[end:], branch, data['version'],
                   stamp, bits, count, body, time.monotonic() + ttl)

    def notify(self):
        parent = bytes.fromhex(self.state[0])[::-1]
        return [self.job_id, flip_words(parent).hex(), self.prefix.hex(), self.suffix.hex(),
                [item.hex() for item in self.branch], f'{self.version:08x}',
                f'{self.bits:08x}', f'{self.stamp:08x}', True]

    def assemble(self, extra, nonce):
        coinbase = self.prefix + extra + self.suffix
        root = hash256(coinbase)
        for sibling in self.branch:
            root = hash256(root + sibling)
        header = (u32(self.version) + bytes.fromhex(self.state[0])[::-1] + root +
                  u32(self.stamp) + u32(self.bits) + u32(nonce))
        return header, coinbase


class Reject(Exception):
    def __init__(self, code, reason):
        self.error = [code, reason, None]


def validate(ok, code, reason):
    if not ok:
        raise Reject(code, reason)


class Session(socketserver.BaseRequestHandler):
    def send(self, payload):
        self.request.sendall(json.dumps(payload, separators=(',', ':')).encode() + b'\n')

    def reply(self, result, error=None):
        self.send({'id': self.msg_id, 'result': result, 'error': error})

    def update(self):
        if not self.authorized:
            return
        if (self.job and time.monotonic() < self.job.expires
                and rpc_state(self.server.rpc) == self.job.state):
            return
        self.job = Work.build(self.server.rpc, self.server.payout, self.server.ttl)
        if self.job is None:
            return
        self.seen.clear()
        self.send({'id': None, 'method': 'mining.notify', 'params': self.job.notify()})

    def submit(self, params):
        validate(self.authorized, 24, 'unauthorized')
        validate(len(params) == 5, 20, 'invalid submit')
        user, job_id, extra2, stamp, nonce = params
        validate(user == self.user, 24, 'wrong worker')
        validate(all(re.fullmatch('[0-9a-fA-F]{8}', v) for v in params[2:]), 20, 'invalid fields')
        job = self.job
        rpc = self.server.rpc
        validate(job and job_id == job.job_id and time.monotonic() < job.expires and
                 rpc('getbestblockhash') == job.state[0], 21, 'stale job')
        validate(int(stamp, 16) == job.stamp, 20, 'fixed ntime required')
        extra, number = self.extra1 + bytes.fromhex(extra2), int(nonce, 16)
        validate((extra, number) not in self.seen, 22, 'duplicate share')
        header, coinbase = job.assemble(extra, number)
        value = int.from_bytes(hash256(header), 'little')
        validate(value <= SHARE_LIMIT, 23, 'low difficulty share')
        self.seen.add((extra, number))
        found = value <= target(job.bits)
        book = self.server.book
        digest = txid(header)
        if book:
            height = rpc('getblockheader',job.state[0])['height'] + 1
            book.add(digest, user, job.job_id, job.state[0], height, found)
        if found:
            # Invalidate before RPC. Never re-send on an ambiguous RPC response.
            self.job = None
            wire = (header + job.count + coinbase + job.wires).hex()
            validate(rpc('getblocktemplate', {'mode': 'proposal', 'data': wire}) is None,
                     20, 'node rejected proposal')
            validate(rpc('submitblock', wire) is None and rpc('getbestblockhash') == txid(header),
                     21, 'block not active')
            if book:
                book.confirm(digest)
        elif len(self.seen) >= MAX_SHARES:
            self.job = None
        self.reply(True)
        if self.job is None:
            self.update()

    def dispatch(self, msg):
        self.msg_id = None
        validate(isinstance(msg, dict), 20, 'object required')
        ident = msg.get('id')
        validate(type(ident) in (str, int) and len(str(ident)) <= 64, 20, 'invalid id')
        self.msg_id = ident
        method, params = msg.get('method'), msg.get('params')
        validate(isinstance(params, list) and all(isinstance(s, str) and s.isascii()
                                                 for s in params), 20, 'invalid params')
        if method == 'mining.subscribe':
            validate(not self.extra1 and len(params) <= 2, 20, 'invalid subscription')
            self.extra1 = secrets.token_bytes(4)
            sid = secrets.token_hex(12)
            self.reply([[['mining.set_difficulty', sid], ['mining.notify', sid]],
                        self.extra1.hex(), 4])
        elif method == 'mining.authorize':
            validate(self.extra1, 25, 'not subscribed')
            validate(not self.authorized and len(params) == 2, 20, 'invalid authorization')
            validate(params[0] in self.server.accounts and
                     hmac.compare_digest(params[1], self.server.accounts[params[0]]), 24, 'unauthorized')
            self.user = params[0]
            self.authorized = True
            self.reply(True)
            self.send({'id': None, 'method': 'mining.set_difficulty', 'params': [SHARE_DIFFICULTY]})
            self.update()
        elif method == 'mining.submit':
            with self.server.submit_lock:
                self.submit(params)
        else:
            raise Reject(20, 'unsupported method')

    def handle(self):
        self.authorized, self.extra1, self.job, self.seen = False, None, None, set()
        self.request.settimeout(5)
        buffer = b''
        errors, poll, deadline = 0, 0, time.monotonic() + 10
        try:
            while not self.server.closing.is_set() and errors < 12 and time.monotonic() < deadline:
                if time.monotonic() >= poll:
                    self.update()
                    poll = time.monotonic() + 0.5
                if not select.select([self.request], [], [], 0.2)[0]:
                    continue
                chunk = self.request.recv(LINE_LIMIT)
                if not chunk:
                    return
                buffer += chunk
                while b'\n' in buffer:
                    line, buffer = buffer.split(b'\n', 1)
                    if len(line) > LINE_LIMIT:
                        return
                    try:
                        self.dispatch(json.loads(line.decode('utf-8')))
                        deadline = time.monotonic() + (120 if self.authorized else 10)
                    except Reject as rejected:
                        self.reply(False, rejected.error)
                        errors += 1
                        if errors >= 12:
                            return
                if len(buffer) > LINE_LIMIT:
                    return
        except (ValueError, RecursionError, OSError, RuntimeError, AssertionError, sqlite3.Error):
            # Malformed requests or broken RPC connections end only this session.
            return


class PoolServer(socketserver.ThreadingTCPServer):
    daemon_threads = False

    def __init__(self, rpc, payout, worker, password, port=0, ttl=JOB_TTL, *, accounts=None, book=None):
        require(rpc('getblockchaininfo')['chain'] == net.CHAIN and
                rpc('getblockhash', 0) == net.GENESIS, 'expected local v2 chain')
        require(len(payout) == 35 and payout[:1] == b'\x20' and payout[-2:] == b'\x75\x51',
                'invalid reward script')
        if accounts is None:
            accounts = {worker: password}
        require(type(accounts) is dict and 0 < len(accounts) <= 128, 'invalid list of workers')
        for name, secret in accounts.items():
            require(isinstance(name,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', name), 'invalid worker')
            require(isinstance(secret,str) and secret.isascii() and 16 <= len(secret) <= 128,
                    'invalid lab password')
        require(type(ttl) is int and 1 <= ttl <= JOB_TTL, 'invalid job lifetime')
        self.ttl = ttl
        self.accounts, self.book = dict(accounts), book
        self.rpc, self.payout = rpc, payout
        self.submit_lock = threading.Lock()
        self.closing = threading.Event()
        self.clients = threading.BoundedSemaphore(MAX_CLIENTS)
        super().__init__((net.HOST, port), Session)

    def process_request(self, request, address):
        if not self.clients.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.clients.release()
            raise

    def process_request_thread(self, *args):
        try:
            super().process_request_thread(*args)
        finally:
            self.clients.release()

    def server_close(self):
        self.closing.set()
        super().server_close()


@contextmanager
def serve(rpc, payout, worker, password, port=0, *, ttl=JOB_TTL, accounts=None, book=None):
    with PoolServer(rpc, payout, worker, password, port, ttl, accounts=accounts, book=book) as pool:
        thread = threading.Thread(target=pool.serve_forever, args=(0.1,))
        thread.start()
        try:
            yield pool.server_address
        finally:
            pool.shutdown()
            thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', required=True)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--address', required=True, help='xcl2 test reward address')
    parser.add_argument('--worker', default='lab.worker')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--p2p', type=int, help='opt in to a local P2P listener')
    parser.add_argument('--peer', type=int, action='append', default=[], help='paired peer port')
    parser.add_argument('--book', type=Path, help='share database outside the node directory')
    parser.add_argument('--summary', action='store_true', help='recheck a stopped pool and exit')
    args = parser.parse_args()
    if args.peer and not args.p2p:
        parser.error('--peer requires --p2p')
    if args.book and args.data.resolve() in args.book.resolve().parents:
        parser.error('keep the share book outside the node directory')
    if args.summary and (not args.book or not args.book.is_file() or args.peer or args.p2p):
        parser.error('summary requires an existing database and offline data')
    book = ShareBook(args.book) if args.book else None
    users = os.environ.pop('XCHAIN_STRATUM_WORKERS', None)
    accounts = json.loads(users) if users else None
    password = os.environ.pop('XCHAIN_STRATUM_PASSWORD', '')
    if accounts is None and not args.summary and (not password.isascii() or not 16 <= len(password) <= 128):
        parser.error('set XCHAIN_STRATUM_PASSWORD to a temporary 16–128 character ASCII password')
    payout = decode_address(args.address)
    with net.running(args.daemon, args.data, p2p=args.p2p, peers=args.peer) as rpc:
        if args.summary:
            print(json.dumps(book.summary(rpc), sort_keys=True))
            return
        with serve(rpc, payout, args.worker, password, args.port, accounts=accounts, book=book) as address:
            print('Stratum V1 local test server', *address, flush=True)
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                return


if __name__ == '__main__':
    main()
