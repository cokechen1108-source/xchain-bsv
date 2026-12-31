"""Loopback-only read adapter. The extension, not the requesting page, queries this service."""
import json
import re
import secrets
from contextlib import contextmanager
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from xchain.m2 import sdk
from xchain.m2.sdk.fees import node_rate
from xchain.review1.orders.network import check_domain, node_identity

HOST = '127.0.0.1'
PORT = 39568


def lookup(rpc, txid, vout):
    """Return a confirmed output in integer units, accounting for pending spends."""
    if not (type(txid) is str and re.fullmatch('[0-9a-f]{64}', txid)
            and type(vout) is int and 0 <= vout < 0xffffffff):
        raise ValueError('来源编号或序号无效')
    info = node_identity(rpc)
    item = rpc('gettxout', txid, vout, True)
    if item is None:
        return None
    amount = Decimal(str(item['value'])) * 100_000_000
    if not (amount == int(amount) and 0 < amount <= 2_100_000_000_000_000):
        raise ValueError('来源金额无效')
    tip = info['blocks']
    if not info['bestblockhash'] == item['bestblock'] == rpc('getbestblockhash'):
        raise ValueError('查询时链头已改变，请重新核账')
    return dict(txid=txid, vout=vout, script=item['scriptPubKey']['hex'], value=int(amount),
                coinbase=item['coinbase'], confirmations=item['confirmations'], tip=tip)


@contextmanager
def guard(rpc, extension, *, network=None):
    """Bind once per trusted test node. No website-supplied RPC URL or credentials."""
    check_domain(network)
    if not re.fullmatch('[a-p]{32}', extension):
        raise ValueError('钱包扩展编号无效')
    origin = 'chrome-extension://' + extension
    token = secrets.token_hex(32)

    class ReadOnly(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def trusted_origin(self):
            return (self.path == '/source'
                    and self.headers.get_all('Host') == [f'{HOST}:{PORT}']
                    and self.headers.get_all('Origin') == [origin])

        def end_headers(self):
            if hasattr(self, 'headers') and self.trusted_origin():
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
            super().end_headers()

        def do_OPTIONS(self):
            # Permit the pinned extension to POST, without granting Chrome host access.
            # A preflight never performs a lookup or returns the bearer credential.
            headers = self.headers.get('Access-Control-Request-Headers', '').lower().split(',')
            if (not self.trusted_origin() or self.headers.get_all('Access-Control-Request-Method') != ['POST']
                    or {h.strip() for h in headers} != {'authorization', 'content-type', 'x-wallet'}):
                self.send_error(403)
                return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Methods', 'POST')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type, X-Wallet')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()

        def do_POST(self):
            credentials = self.headers.get_all('Authorization', [])
            if (not self.trusted_origin() or len(credentials) != 1 or not credentials[0].isascii()
                    or not secrets.compare_digest(credentials[0], 'Bearer ' + token)):
                self.send_response(401)
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'{}')
                return
            try:
                size = int(self.headers['Content-Length'])
                if not (self.headers.get_all('X-Wallet') == [extension]
                        and len(self.headers.get_all('Content-Length', [])) == 1
                        and self.headers.get_content_type() == 'application/json'
                        and not self.headers.get('Transfer-Encoding') and 0 < size <= 256):
                    raise ValueError()
                req = json.loads(self.rfile.read(size))
                if not (type(req) is dict and set(req) == {'txid', 'vout', 'nonce'}
                        and re.fullmatch('[a-f0-9-]{36}', req['nonce'])):
                    raise ValueError()
                source = lookup(rpc, req['txid'], req['vout'])
                reply = dict(source=source, nonce=req['nonce'], network=sdk.network, genesis=sdk.genesis)
                if source is not None:
                    # Never expose raw settings or accept a caller-supplied RPC method.
                    reply['minimum'] = node_rate(rpc)
                data = json.dumps(reply).encode()
            except (ValueError, TypeError, KeyError):
                self.send_error(400)
                return
            except Exception:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer((HOST, PORT), ReadOnly) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield token
        finally:
            server.shutdown()
            worker.join()
