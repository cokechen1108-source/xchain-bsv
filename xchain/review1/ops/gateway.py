"""Internal v4 fast test gateway. No configurable bind, upstream, RPC name or redirects."""
from argparse import ArgumentParser
from collections import deque
from contextlib import contextmanager
from getpass import getpass, GetPassWarning
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sys
from threading import BoundedSemaphore, Lock, Thread
import time
import warnings

from ...m2.mining import light
from ...m2.pq_network import FAST_HASH, FAST_NAME
from ...pr1.wallet.guard import lookup
from ...round3.field.common import check, loopback, stopping

HOST = '127.0.0.1'
P2P, RPC, PORT = 39673, 39672, 39772
NOTICE = '仅供内部快测网（第 4 版），测试币无任何价值，随时可能清空重置，严禁使用正式密码或真实资金'
BUDGET = {'/source': 30, '/broadcast': 5}
MAX_BODY = {'/source': 256, '/broadcast': 2_000_128}


def pin_fast(rpc):
    check(light.CHAIN == FAST_NAME and light.GENESIS == FAST_HASH and
          rpc('getblockchaininfo')['chain'] == FAST_NAME and rpc('getblockhash', 0) == FAST_HASH,
          '仅允许本机第 4 版快测网')


def signed(raw):
    """Check the v1 envelope and PQ push structure. Only the node verifies signatures."""
    check(isinstance(raw, str) and len(raw) <= 2_000_000 and re.fullmatch('[0-9a-f]+', raw),
          '交易编码错误')
    tx = bytes.fromhex(raw)
    check(tx[:4] == b'\1\0\0\0' and len(tx) >= 5 and 1 <= tx[4] <= 128 and light.outputs(tx),
          '仅允许已签署的第一版交易')
    pos = 5
    for _ in range(tx[4]):
        pos += 36
        size = int.from_bytes(tx[pos+1:pos+3], 'little')
        check(tx[pos] == 253 and size in (3740, 7480), '缺少完整签名')
        pos += 3
        for i in range(pos, pos+size, 3740):
            check(tx[i:i+3] == b'\x4d\x75\x09' and tx[i+2423:i+2428] == b'\x41\x4d\x21\x05\x01',
                  '签名格式不符')
        pos += size + 4
    from xchain.m2.mining.standard import check_outputs
    check_outputs(tx)
    return light.txid(tx)


def unique(items):
    result = dict(items)
    check(len(items) == len(result), '不接受重复字段')
    return result


class Limits:
    """One independent credential per local instance. Invalid auth cannot spend its budget."""
    def __init__(self):
        self.lock = Lock()
        self.recent = {route: deque() for route in BUDGET}

    def admit(self, route):
        with self.lock:
            now, events = time.monotonic(), self.recent[route]
            while events and events[0] <= now-60:
                events.popleft()
            if len(events) >= BUDGET[route]:
                return False
            events.append(now)
            return True


class Server(ThreadingHTTPServer):
    # Bound even incomplete connections. The SSH daemon must independently check
    # the remote member's address before forwarding, as the gateway sees loopback.
    def verify_request(self, request, address):
        return address[0] == HOST

    def process_request(self, request, address):
        if self.slots.acquire(blocking=False):
            try:
                super().process_request(request, address)
            except BaseException:
                self.slots.release()
                raise
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        print('gateway transport failure', file=sys.stderr)


@contextmanager
def gateway(rpc, token):
    check(isinstance(token, str) and re.fullmatch('[a-f0-9]{64}', token) and len(set(token)) >= 8,
          '请通过独立渠道生成新的 32 字节随机访问令牌')
    pin_fast(rpc)
    limits = Limits()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass  # Never echo a request line, secret, transaction, or node exception.

        def reply(self, status, **payload):
            body = json.dumps(dict(notice=NOTICE, network=FAST_NAME, **payload),
                              ensure_ascii=False, separators=(',', ':')).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True
            route = self.path if getattr(self, 'path', '') in BUDGET else '-'
            print(json.dumps(dict(when=int(time.time()), route=route, status=status)), flush=True)

        def send_error(self, code, *args, **kwargs):
            self.reply(code)

        def one(self, name):
            values = self.headers.get_all(name, [])
            return values[0] if len(values) == 1 else ''

        def do_POST(self):
            auth = self.one('Authorization')
            if not auth.isascii() or not hmac.compare_digest(auth, 'Bearer ' + token):
                return self.reply(401)
            if self.path not in BUDGET:
                return self.reply(404)
            if not limits.admit(self.path):
                return self.reply(429)
            try:
                length = self.one('Content-Length')
                check(self.one('Host') == f'{HOST}:{PORT}' and
                      self.one('Content-Type') == 'application/json' and
                      not any(name in self.headers for name in
                              ('Transfer-Encoding', 'Content-Encoding', 'Origin', 'Forwarded',
                               'X-Forwarded-For', 'X-Real-IP')) and
                      re.fullmatch('[1-9][0-9]{0,6}', length) and int(length) <= MAX_BODY[self.path],
                      '请求头无效')
                raw = self.rfile.read(int(length))
                check(len(raw) == int(length), '请求未完成')
                req = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
                check(type(req) is dict, '请使用单个请求')
                if self.path == '/source':
                    check(set(req) == {'txid', 'vout'} and type(req['vout']) is int and
                          0 <= req['vout'] < 0xffffffff and isinstance(req['txid'], str) and
                          re.fullmatch('[a-f0-9]{64}', req['txid']), '来源格式无效')
                else:
                    check(set(req) == {'raw'}, '只接受已签交易')
                    expected = signed(req['raw'])
            except (ValueError, UnicodeError, RecursionError, TypeError, IndexError):
                return self.reply(400)
            try:
                if self.path == '/source':
                    payload = dict(source=lookup(rpc, req['txid'], req['vout']))
                else:
                    pin_fast(rpc)
                    check(rpc('sendrawtransaction', req['raw']) == expected, '广播结果不明')
                    payload = dict(txid=expected)
            except Exception:
                # A timeout does not establish whether a submission reached the node.
                return self.reply(503, error='结果不明，先核账，禁止重签')
            self.reply(200, **payload)

    with Server((HOST, PORT), Handler) as server:
        server.slots = BoundedSemaphore(8)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def main():
    os.umask(0o077)
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    args = parser.parse_args()
    print(NOTICE, flush=True)
    check(sys.stdin.isatty(), '必须在本机终端隐藏输入，不接受命令行令牌')
    with warnings.catch_warnings():
        warnings.simplefilter('error', GetPassWarning)
        token = getpass('独立的本次网关访问令牌（64 位小写十六进制） ')
    rpc = loopback(args.data, RPC, FAST_NAME, FAST_HASH)
    stop = stopping()
    with gateway(rpc, token):
        print(f'{HOST}:{PORT} 仅限本机，等待内部快测请求', flush=True)
        stop.wait()


if __name__ == '__main__':
    main()
