"""Loopback-only read adapter. The extension, not the requesting page, queries this service."""
import json
import re
from contextlib import contextmanager
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from xchain.m2 import sdk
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


def inspect_lock(rpc, txid, vout, lock_id, height):
    """Check one lock or a locally verified replacement, never release RPC data."""
    if not (type(txid) is str and re.fullmatch('[0-9a-f]{64}', txid)
            and type(vout) is int and 0 <= vout < 0xffffffff
            and (lock_id is None or (type(lock_id) is str and re.fullmatch('[0-9a-f]{64}', lock_id)))
            and type(height) is int and 0 <= height < 500_000_000):
        raise ValueError('核账编号或高度无效')
    tip = node_identity(rpc)
    head = tip['bestblockhash']
    available = rpc('gettxout', txid, vout, True)
    original = rpc('gettxout', txid, vout, False)
    joint = rpc('gettxout', lock_id, 0, False) if lock_id else None
    for item in (available, original, joint):
        if item is not None and item['bestblock'] != head:
            raise ValueError('链头变化')
    if joint and not original and not available and joint['confirmations'] > 0:
        state = 'confirmed'
    elif height and not original and not available and height <= tip['blocks']:
        # A spent lock can still be checked at the supplied block height.
        block = rpc('getblockhash', height)
        item = rpc('getblock', block, 1)
        if item['hash'] != block or item['height'] != height:
            raise ValueError('区块不一致')
        if lock_id is None:
            # The original output was authenticated before approval. Its
            # transaction must still be present at the observed funding height.
            state = 'spent' if txid in item['tx'] else 'unknown'
        else:
            state = 'confirmed' if lock_id in item['tx'] else 'unknown'
    elif lock_id and original and not available and lock_id in rpc('getrawmempool'):
        state = 'pending'
    elif original and available and not joint:
        state = 'available'
    else:
        state = 'unknown'
    if rpc('getbestblockhash') != head:
        raise ValueError('查询时链头已改变，请重新核账')
    return dict(state=state, head=head, tip=tip['blocks'], lockId=lock_id)


@contextmanager
def guard(rpc, extension, *, network=None):
    """Bind once per trusted test node. No website-supplied RPC URL or credentials."""
    check_domain(network)
    if not re.fullmatch('[a-p]{32}', extension):
        raise ValueError('钱包扩展编号无效')
    origin = 'chrome-extension://' + extension

    class ReadOnly(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                size = int(self.headers['Content-Length'])
                if not (self.headers.get('Host') == f'{HOST}:{PORT}' and self.path == '/source'
                        and self.headers.get('Origin') == origin and self.headers.get('X-Wallet') == extension
                        and self.headers.get_content_type() == 'application/json'
                        and not self.headers.get('Transfer-Encoding') and 0 < size <= 256):
                    raise ValueError()
                req = json.loads(self.rfile.read(size))
                if not (type(req) is dict and set(req) in ({'txid', 'vout', 'nonce'},
                                                         {'txid', 'vout', 'nonce', 'lockId', 'height'})
                        and re.fullmatch('[a-f0-9-]{36}', req['nonce'])):
                    raise ValueError()
                if 'lockId' in req:
                    result = dict(audit=inspect_lock(rpc, req['txid'], req['vout'], req['lockId'], req['height']))
                else:
                    result = dict(source=lookup(rpc, req['txid'], req['vout']))
                data = json.dumps(dict(**result, nonce=req['nonce'], network=sdk.network,
                                       genesis=sdk.genesis)).encode()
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
            yield
        finally:
            server.shutdown()
            worker.join()
