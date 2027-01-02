"""Stratum V1. Local software demo by default, separate operator-run field mode."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import select
from struct import pack
import sys
import socketserver
import threading
import time

if __package__:
    from . import light, standard
    from .light import BITS, CHAIN, GENESIS, hash256, proof, require, target, txid
else:
    import light, standard
    from light import BITS, CHAIN, GENESIS, hash256, proof, require, target, txid

# V1 share difficulty is relative to Bitcoin's difficulty-one target.
FIELD = CHAIN == 'xchain-pq-v4'
# One share in ~4.8 seconds at the planned 234 TH/s, still easier than
# a valid block at the field network's easiest allowed target.
SHARE_DIFFICULTY = 262144 if FIELD else 3 / (1 << 33)
SHARE_LIMIT = (target(0x1D00FFFF) // SHARE_DIFFICULTY if FIELD
               else (target(0x1D00FFFF) << 33) // 3)
LINE_LIMIT = 4096
MAX_SHARES = 4096
MAX_CLIENTS = 4
JOB_TTL = 30


def u32(value):
    return pack('<I', value)


def encode_count(n):
    if n < 253:
        return bytes([n])
    return b'\xfd' + pack('<H', n) if n < 65536 else b'\xfe' + u32(n)


def sized(buf):
    return encode_count(len(buf)) + buf


def make_coinbase(height, payout, reward, tag):
    first = (bytes([0x50 + height]) if height <= 16 else
             sized(height.to_bytes((height.bit_length() + 8) // 8, 'little')))
    script = first + b'\x20' + hash256(tag)
    return (pack('<IB', 1, 1) + bytes(32) + b'\xff'*4 + sized(script) +
            pack('<IBQ', 0xffffffff, 1, reward) + sized(payout) + bytes(4))


def flip_words(data):
    """Convert between little-endian header bytes and V1 prevhash words."""
    return b''.join(data[j:j+4][::-1] for j in range(0, len(data), 4))


def rpc_state(rpc):
    info = rpc('getmempoolinfo')
    return rpc('getbestblockhash'), info['size'], info['bytes']


def block_limit(rpc):
    """Match the assembler, not the network default advertised by getblocktemplate."""
    info = rpc('getinfo')
    require(isinstance(info, dict), 'missing block limits')
    receive = info.get('maxblocksize')
    mine = info.get('maxminedblocksize')
    require(type(receive) is int and 1000 < receive <= 0xffffffffffffffff and
            type(mine) is int and 0 < mine <= 0xffffffffffffffff, 'invalid block limits')
    return min(receive - 1000, mine)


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
    lengths: tuple
    reward: tuple

    def validate_body(self, coinbase):
        standard.check_outputs(coinbase, reward=self.reward)
        offset = 0
        for length in self.lengths:
            standard.check_outputs(self.wires[offset:offset+length])
            offset += length
        require(offset == len(self.wires) and self.count == encode_count(1+len(self.lengths)),
                'unexpected block data')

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
        if rpc('getbestblockhash') != block_hash:
            return None
        require(target(bits) <= light.POW_LIMIT, 'unexpected nBits')
        if height <= 147:
            require(bits == BITS, 'unexpected bootstrap nBits')
        stamp = data['curtime']
        require(stamp >= data['mintime'], 'invalid template time')

        limit = block_limit(rpc)
        ids, wires, fees = [], [], 0
        for row in data['transactions']:
            wire = bytes.fromhex(row['data'])
            require(txid(wire) == row['txid'], 'transaction mismatch')
            require(all(0 < i <= len(ids) for i in row['depends']), 'unordered dependency')
            standard.check_outputs(wire)
            ids.append(row['txid'])
            wires.append(wire)
            require(type(row['fee']) is int and row['fee'] >= 0, 'invalid template fee')
            fees += row['fee']
        require(len(set(ids)) == len(ids), 'duplicate transaction')
        reward = standard.subsidy(height) + fees
        require(type(data['coinbasevalue']) is int and reward == data['coinbasevalue'],
                'coinbase value mismatch')
        job_id = secrets.token_hex(12)
        coinbase = make_coinbase(height, payout, reward, tag=bytes.fromhex(job_id))
        expected = (height, reward, payout)
        standard.check_outputs(coinbase, reward=expected)
        # make_coinbase ends its scriptSig with a 32 byte data push. Leave
        # 24 bytes of the per-job tag, followed by two 4 byte extranonces.
        end = 42 + coinbase[41]
        require(coinbase[end-33] == 32, 'unexpected coinbase format')
        count = encode_count(1 + len(wires))
        size = 80 + len(count) + len(coinbase) + sum(map(len, wires))
        require(size <= limit, 'block too large')
        body = b''.join(wires)
        # A just-changed mempool can briefly return a cached template.
        if state[1] != len(wires):
            ttl = min(ttl, 6)
        branch = tuple(proof(['00' * 32] + ids, 0))
        return cls(job_id, state, coinbase[:end-8], coinbase[end:], branch, data['version'],
                   stamp, bits, count, body, time.monotonic() + ttl, tuple(map(len, wires)), expected)

    def notify(self):
        parent = bytes.fromhex(self.state[0])[::-1]
        return [self.job_id, flip_words(parent).hex(), self.prefix.hex(), self.suffix.hex(),
                [item.hex() for item in self.branch], f'{self.version:08x}',
                f'{self.bits:08x}', f'{self.stamp:08x}', True]

    def assemble(self, extra, nonce, stamp=None):
        coinbase = self.prefix + extra + self.suffix
        root = hash256(coinbase)
        for sibling in self.branch:
            root = hash256(root + sibling)
        header = (u32(self.version) + bytes.fromhex(self.state[0])[::-1] + root +
                  u32(self.stamp if stamp is None else stamp) + u32(self.bits) + u32(nonce))
        return header, coinbase


class Reject(Exception):
    def __init__(self, code, reason):
        self.error = [code, reason, None]


def validate(ok, code, reason):
    if not ok:
        raise Reject(code, reason)


def error_name(exc):
    # User-controlled exception strings and arbitrary class names are not log fields.
    for kind in (standard.OutputError, TimeoutError, BrokenPipeError, ConnectionResetError,
                 ConnectionRefusedError, ConnectionError, OSError, EOFError, json.JSONDecodeError,
                 ValueError, Reject, RuntimeError, AssertionError, IndexError, KeyError, TypeError):
        if isinstance(exc, kind):
            return kind.__name__
    return 'Exception'


class Session(socketserver.BaseRequestHandler):
    def step(self, name, sent=None):
        self.stage, self.started, self.sent = name, time.monotonic(), sent

    def disconnected(self, exc):
        # Static labels only. Do not log the message, payload, exception text or credentials.
        try:
            stage = getattr(exc, 'pool_step', self.stage)
            if stage != 'post_proposal_gate':
                stage = self.stage
            code = getattr(exc, 'errno', None)
            sent = getattr(exc, 'sent', self.sent)
            started = getattr(exc, 'pool_started', self.started)
            event = dict(kind='disconnect', unix_ns=time.time_ns(), network=CHAIN, stage=stage,
                         error=error_name(exc), errno=code if type(code) is int else None,
                         elapsed_ms=round(1000*(time.monotonic()-started), 3),
                         started_sending=sent if type(sent) is bool else None, block=self.block)
            if type(exc) is EOFError and stage == 'miner_disconnect' and self.block_exchange == 'notified':
                # Local writes completed. This does not prove receipt or explain the peer's EOF.
                event['eof_context'] = 'block_reply_and_next_job_sent'
            if type(exc) is standard.OutputError and str(exc) in (
                    'reward','empty','dust','framing','script','data','count'):
                event['policy'] = str(exc)
            print(json.dumps(event), file=sys.stderr, flush=True)
        except Exception:
            pass  # Best effort only. No success reply or resubmission on failure.

    def send(self, payload):
        self.step('reply', True)
        self.request.sendall(json.dumps(payload, separators=(',', ':')).encode() + b'\n')

    def reply(self, result, error=None):
        self.send({'id': self.msg_id, 'result': result, 'error': error})

    def update(self):
        if not self.authorized:
            return
        self.block = None
        self.step('template')
        if (self.job and time.monotonic() < self.job.expires
                and rpc_state(self.server.rpc) == self.job.state):
            return
        self.job = Work.build(self.server.rpc, self.server.payout, self.server.ttl)
        if self.job is None:
            return
        gate = getattr(self.server.rpc, 'field_gate', None)
        if gate is not None:
            self.step('issue_gate')
            gate()
        self.seen.clear()
        self.send({'id': None, 'method': 'mining.notify', 'params': self.job.notify()})
        if self.block_exchange == 'replied':
            self.block_exchange = 'notified'

    def submit(self, params):
        validate(self.authorized, 24, 'unauthorized')
        validate(len(params) == 5, 20, 'invalid submit')
        user, job_id, extra2, stamp, nonce = params
        validate(user == self.user, 24, 'wrong worker')
        validate(all(re.fullmatch('[0-9a-fA-F]{8}', v) for v in params[2:]), 20, 'invalid fields')
        job = self.job
        rpc = self.server.rpc
        self.step('check_tip')
        validate(job and job_id == job.job_id and time.monotonic() < job.expires and
                 rpc('getbestblockhash') == job.state[0], 21, 'stale job')
        stamp = int(stamp, 16)
        validate(job.stamp <= stamp <= job.stamp + (JOB_TTL if FIELD else 0),
                 20, 'ntime outside job window')
        extra, number = self.extra1 + bytes.fromhex(extra2), int(nonce, 16)
        share_key = (extra, stamp, number)
        validate(share_key not in self.seen, 22, 'duplicate share')
        header, coinbase = job.assemble(extra, number, stamp)
        value = int.from_bytes(hash256(header), 'little')
        validate(value <= SHARE_LIMIT, 23, 'low difficulty share')
        self.seen.add(share_key)
        found = value <= target(job.bits)
        if found:
            # Invalidate before RPC. Never re-send on an ambiguous RPC response.
            self.job = None
            self.block = txid(header)
            self.step('check_outputs', False)
            job.validate_body(coinbase)
            self.step('proposal')
            wire = (header + job.count + coinbase + job.wires).hex()
            validate(rpc('getblocktemplate', {'mode': 'proposal', 'data': wire}) is None,
                     20, 'node rejected proposal')
            self.step('submit')
            validate(rpc('submitblock', wire) is None, 21, 'block rejected')
            self.step('confirm_tip')
            validate(rpc('getbestblockhash') == self.block,
                     21, 'block not active')
        elif len(self.seen) >= MAX_SHARES:
            self.job = None
        self.step('journal', False)
        if self.server.journal:
            self.server.journal('share', status='accepted', worker=user, job=job_id,
                                block=txid(header) if found else None)
        self.reply(True)
        if found:
            self.block_exchange = 'replied'
        if self.job is None:
            self.update()

    def dispatch(self, msg):
        self.msg_id = None
        validate(isinstance(msg, dict), 20, 'object required')
        ident = msg.get('id')
        validate(type(ident) in (str, int) and len(str(ident)) <= 64, 20, 'invalid id')
        self.msg_id = ident
        method, params = msg.get('method'), msg.get('params')
        if FIELD and method == 'mining.configure':
            validate(isinstance(params, list) and len(params) == 2 and
                     isinstance(params[0], list) and all(type(v) is str for v in params[0]),
                     20, 'invalid extensions')
            # Do not advertise version rolling. Keep the node template version.
            self.reply({feature:False for feature in params[0]})
            return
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
                try:
                    self.submit(params)
                except Reject as failure:
                    if self.server.journal and self.authorized:
                        code = failure.error[0]
                        self.server.journal('share', worker=self.user, code=code,
                                            status='stale' if code == 21 else 'rejected')
                    raise
        elif FIELD and method == 'mining.extranonce.subscribe':
            self.reply(True)
        else:
            raise Reject(20, 'unsupported method')

    def handle(self):
        self.authorized, self.extra1, self.job, self.seen = False, None, None, set()
        self.block = None
        self.block_exchange = None
        self.step('miner_disconnect', False)
        self.request.settimeout(5)
        buffer = b''
        errors, poll, deadline = 0, 0, time.monotonic() + 10
        try:
            while not self.server.closing.is_set() and errors < 12 and time.monotonic() < deadline:
                if time.monotonic() >= poll:
                    self.update()
                    poll = time.monotonic() + 0.5
                self.step('miner_disconnect', False)
                if not select.select([self.request], [], [], 0.2)[0]:
                    continue
                chunk = self.request.recv(LINE_LIMIT)
                if not chunk:
                    if buffer:
                        self.step('malformed', False)
                    raise EOFError()
                buffer += chunk
                while b'\n' in buffer:
                    self.block = None
                    self.block_exchange = None
                    self.step('malformed', False)
                    line, buffer = buffer.split(b'\n', 1)
                    if len(line) > LINE_LIMIT:
                        raise ValueError()
                    try:
                        self.dispatch(json.loads(line.decode('utf-8')))
                        errors = 0
                        deadline = time.monotonic() + (120 if self.authorized else 10)
                    except Reject as rejected:
                        self.reply(False, rejected.error)
                        errors += 1
                        if errors >= 12:
                            self.step('malformed', False)
                            raise
                if len(buffer) > LINE_LIMIT:
                    self.step('malformed', False)
                    raise ValueError()
            if not self.server.closing.is_set():
                raise TimeoutError()
        except Exception as exc:
            self.disconnected(exc)


def interface(spec):
    if spec is None:
        return ipaddress.IPv4Interface('127.0.0.1/32')
    addr = ipaddress.IPv4Interface(spec)
    private = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')
    require(str(addr) == spec and 24 <= addr.network.prefixlen <= 30 and
            (str(addr.ip) == '127.0.0.1' or any(addr.ip in ipaddress.IPv4Network(n) for n in private))
            and addr.ip not in (addr.network.network_address, addr.network.broadcast_address),
            'expected private IPv4 interface with prefix 24..30')
    return addr


class PoolServer(socketserver.ThreadingTCPServer):
    daemon_threads = False

    def __init__(self, rpc, payout, worker, password, port=0, ttl=JOB_TTL, *,
                 accounts=None, pqlan=None, journal=None):
        require(FIELD or (interface(pqlan).ip.is_loopback and
                          (CHAIN != 'xchain-pq-load-v4' or pqlan is None)),
                '快测矿池只允许回环，8,336 压测网禁止设置 --pqlan')
        require(not FIELD or (journal and pqlan and SHARE_LIMIT >= light.POW_LIMIT
                              and callable(getattr(rpc, "field_gate", None))),
                '请使用统一入口 python3 -B -m xchain.review1.ops.start pool')
        self.journal = journal
        require(rpc('getblockchaininfo')['chain'] == CHAIN and
                rpc('getblockhash', 0) == GENESIS, 'expected local PQ chain')
        require(len(payout) == 37 and payout[:3] == b'\x76\xa8\x20' and payout[-2:] == b'\x88\xac',
                'invalid reward script')
        if accounts is None:
            accounts = {worker: password}
        require(type(accounts) is dict and 0 < len(accounts) <= 128, 'invalid list of workers')
        for name, secret in accounts.items():
            require(isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', name), 'invalid worker')
            require(isinstance(secret, str) and secret.isascii() and 16 <= len(secret) <= 128,
                    'invalid lab password')
        require(type(ttl) is int and 1 <= ttl <= JOB_TTL, 'invalid job lifetime')
        self.ttl = ttl
        self.accounts = dict(accounts)
        self.rpc, self.payout = rpc, payout
        self.submit_lock = threading.Lock()
        self.closing = threading.Event()
        self.clients = threading.BoundedSemaphore(MAX_CLIENTS)
        self.interface = interface(pqlan)
        super().__init__((str(self.interface.ip), port), Session)

    def verify_request(self, request, client_address):
        return ipaddress.IPv4Address(client_address[0]) in self.interface.network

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
def serve(rpc, payout, worker, password, port=0, *, ttl=JOB_TTL, accounts=None, pqlan=None, journal=None):
    with PoolServer(rpc, payout, worker, password, port, ttl, accounts=accounts,
                    pqlan=pqlan, journal=journal) as pool:
        thread = threading.Thread(target=pool.serve_forever, args=(0.1,))
        thread.start()
        try:
            yield pool.server_address
        finally:
            pool.shutdown()
            thread.join()


def main():
    if '--field' in sys.argv:
        if not __package__:
            sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        from xchain.round3.field.pool import launch
        return launch(serve, interface, SHARE_DIFFICULTY)
    require('--pqlan' not in sys.argv and not any(arg.startswith('--pqlan=') for arg in sys.argv),
            '仅封闭联调模式允许指定 --pqlan')
    require(not FIELD, '请使用统一入口 python3 -B -m xchain.review1.ops.start pool')
    from contextlib import ExitStack
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'm1'))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sdk'))
    from accept import mine, node, ports, wait_tip
    from sdk import lock_hex

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--data', type=Path, required=True, help='new private test directory')
    parser.add_argument('--address', required=True, help='single-key local reward address')
    parser.add_argument('--worker', default='lab.worker')
    parser.set_defaults(pqlan=None)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    payout = bytes.fromhex(lock_hex(args.address))
    require(len(payout) == 37, '奖励地址须为本网络单签地址')
    password = os.environ.pop('XCHAIN_STRATUM_PASSWORD')
    args.data.mkdir(mode=0o700, parents=True, exist_ok=False)
    one, two, three = ports(3)
    with ExitStack() as stack:
        rpc = stack.enter_context(node(args.daemon, args.data/'A', one))
        # The node serves templates only when caught up and connected.
        tip = mine(rpc, payout)
        second = stack.enter_context(node(args.daemon, args.data/'B', two, one))
        third = stack.enter_context(node(args.daemon, args.data/'C', three, two))
        wait_tip((second, third), tip)
        endpoint = stack.enter_context(serve(rpc, payout, args.worker, password, args.port, pqlan=args.pqlan))
        print(json.dumps(dict(chain=CHAIN, host=endpoint[0], port=endpoint[1])), flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
