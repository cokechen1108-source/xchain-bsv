"""Exercise RPC timeouts over loopback with a synthetic fast-chain node and real pool."""
from base64 import b64encode
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from ..m2.mining import light, stratum
from ..m2.mining.stratum_miner import Miner
from ..round3.field import common, pool


@contextmanager
def mock_node(fail, auth, calls, bodies, disconnected):
    # Leave the chosen RPC unanswered *after* reading the complete request.
    # No fake TimeoutError: the HTTP socket in common.loopback must time out.
    now = int(time.time())
    answers = dict(getblockchaininfo=dict(chain=light.CHAIN), getblockhash=light.GENESIS,
                   getbestblockhash=light.GENESIS, getblockcount=0, getblockheader=dict(height=0),
                   getmempoolinfo=dict(size=0, bytes=0),
                   getinfo=dict(maxblocksize=1_000_000_000, maxminedblocksize=1_000_000_000),
                   getblocktemplate=dict(height=1, previousblockhash=light.GENESIS,
                                         curtime=now, mintime=now, bits=f'{light.BITS:08x}',
                                         target=f'{light.target(light.BITS):064x}', version=4,
                                         coinbasevalue=0, transactions=[], sizelimit=128_000_000))

    class Node(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.connection.settimeout(4)
            if self.headers.get('Authorization') != auth:
                self.send_error(403)
                return
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            method, params = request['method'], request['params']
            stage = None
            if method == 'getblocktemplate':
                stage = 'template'
                if params and params[0]['mode'] == 'proposal':
                    stage = 'proposal'
                    bodies.append(params[0]['data'])
            elif method == 'submitblock':
                stage = 'submit'
                bodies.append(params[0])
            if stage:
                calls.append(stage)
                if stage == fail and not disconnected.is_set():
                    if self.connection.recv(1) == b'':
                        disconnected.set()
                    return
            result = None if stage in ('proposal', 'submit') else answers[method]
            body = json.dumps(dict(id=request['id'], error=None, result=result)).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(('127.0.0.1', 0), Node) as node:
        thread = threading.Thread(target=node.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield node.server_port
        finally:
            node.shutdown()
            thread.join()


class SessionTimeouts(unittest.TestCase):
    def run_case(self, stage, expected):
        self.assertEqual(light.CHAIN, 'xchain-pq-fast-v4')
        cookie = b'__cookie__:' + secrets.token_hex(32).encode()
        auth = 'Basic ' + b64encode(cookie).decode()
        password = secrets.token_hex(16)
        worker = 'session.probe'
        payout = b'\x76\xa8\x20' + secrets.token_bytes(32) + b'\x88\xac'
        calls, bodies, timeouts = [], [], []
        disconnected = threading.Event()
        data = Path(tempfile.mkdtemp()).resolve()
        path = data / 'pool.jsonl'

        class shortened(HTTPConnection):
            def request(self, *args, **kwargs):
                timeout = self.sock.gettimeout()
                timeouts.append(timeout)
                if timeout == 120:
                    self.sock.settimeout(.25)
                return super().request(*args, **kwargs)

        # The mock credential stays in memory, and the HTTP endpoint verifies it.
        with mock_node(stage, auth, calls, bodies, disconnected) as rpc_port, \
                patch.object(common, 'read_cookie', return_value=cookie), \
                patch.object(common, 'HTTPConnection', shortened), \
                common.journal(path, 'pool') as log:
            rpc = common.loopback(data, rpc_port, light.CHAIN, light.GENESIS, mining=True)
            guarded = pool.guarded_mining_rpc(rpc, int(time.time()), journal=log)
            with stratum.serve(guarded, payout, worker, password, journal=log) as (host, port):
                self.assertEqual(host, '127.0.0.1')
                with Miner(port, worker) as miner:
                    miner.socket.settimeout(3)
                    miner.subscribe()
                    self.assertTrue(miner.request('mining.authorize', [worker, password]))
                    self.assertEqual(miner.receive()['method'], 'mining.set_difficulty')
                    if stage != 'template':
                        miner.wait_next(None)
                        packet = dict(id=3, method='mining.submit', params=miner.solve().args)
                        miner.socket.sendall(json.dumps(packet).encode() + b'\n')
                    # An explicit EOF, not an error response or a miner-side read timeout.
                    self.assertTrue(miner.reader.readline(8192) == b'')
                    self.assertTrue(disconnected.wait(2))
                self.assertEqual(calls, expected)
                with Miner(port, worker) as fresh:
                    fresh.login(password)
                    self.assertTrue(fresh.job)
            rpc.close()

        self.assertEqual(calls, expected + ['template'])
        self.assertEqual(timeouts.count(120), len(calls))
        self.assertEqual(len(bodies), len(expected) - 1)
        if bodies:
            self.assertTrue(len(bodies[0]) > 160 and len(set(bodies)) == 1)
        text = path.read_text()
        for item in [password, worker, auth[6:], cookie.decode().split(':')[1], payout.hex(), *bodies]:
            self.assertFalse(item in text, 'sensitive value in pool journal')
        events = list(map(json.loads, text.splitlines()))
        self.assertEqual([row['kind'] for row in events], ['start', 'rpc_timeout', 'end'])
        messages = dict(template='获取挖矿任务超时', proposal='整块预检查超时',
                        submit='正式提交超时，结果未知，未重发')
        self.assertTrue(set(events[1]) == {'kind', 'mono_ns', 'unix_ns', 'stage',
                                           'timeout_seconds', 'message'})
        self.assertTrue(events[1]['message'] == messages[stage])
        self.assertTrue(events[1]['stage'] == stage and events[1]['timeout_seconds'] == 120)
        print(json.dumps(dict(stage=stage, mocked=True, timeout_seconds=120, test_seconds=0.25,
                              first_session=expected, submit_calls=calls.count('submit'),
                              journal_stage=events[1]['stage'], journal_safe=True,
                              message=messages[stage],
                              eof=True, next_session_template=True, passed=True),
                         ensure_ascii=False), flush=True)

    def test_template_timeout(self):
        self.run_case('template', ['template'])

    def test_proposal_timeout(self):
        self.run_case('proposal', ['template', 'proposal'])

    def test_submit_timeout(self):
        self.run_case('submit', ['template', 'proposal', 'submit'])
