"""Offline HTTP spy. Use separate field-fixture and fast-gateway processes."""
from contextlib import contextmanager, redirect_stdout
import io
import json
import os
import secrets
import sys
import unittest
from unittest.mock import patch

from ..review1.ops import gateway, start, test_start
from ..round3.field import common, pool


@contextmanager
def node_spy(test, reply):
    """Observe the selected transport without opening a socket or logging arguments."""
    calls = []

    class Client:
        status = 200

        def __init__(self, host, port, *, timeout):
            test.assertEqual(host, '127.0.0.1')
            self.timeout = timeout
            self.phase = 0

        def connect(self):
            self.sock = self

        def settimeout(self, timeout):
            self.timeout = timeout

        def request(self, verb, path, body, headers):
            test.assertEqual((verb, path), ('POST', '/'))
            query = json.loads(body)
            method, params = query['method'], query['params']
            label = method
            if method == 'getblocktemplate':
                label = 'proposal' if params else 'template'
            # Each business request follows two independent short identity reads.
            if len(calls) >= 2 and self.phase < 2:
                test.assertEqual((label, params, self.timeout),
                                 [('getblockchaininfo', [], 10), ('getblockhash', [0], 10)][self.phase])
                self.phase += 1
            else:
                calls.append((label, self.timeout))
                self.phase = 0
            self.answer = reply(method, *params)

        def getresponse(self):
            return self

        def read(self):
            return json.dumps(dict(id=1, result=self.answer, error=None)).encode()

        def close(self):
            pass

    with patch.object(common, 'read_cookie', return_value=secrets.token_bytes(32)) as read, \
            patch.object(common, 'HTTPConnection', Client):
        with patch('xchain.m1.local_http.select.select', return_value=([],[],[])):
            yield calls, read


def exercise(rpc):
    rpc('getinfo')
    rpc('getblocktemplate')
    rpc('getblocktemplate', {'mode': 'proposal', 'data': 'fixture'})
    rpc('submitblock', 'fixture')
    rpc('getbestblockhash')


class FieldWaits(unittest.TestCase):
    def setUp(self):
        # The existing synthetic field fixture also forbids opening network sockets.
        setup = self.setup = test_start.Startup()
        self.addCleanup(setup.doCleanups)
        setup.setUp()
        setup.receipt()
        setup.lab.height = 1
        setup.lab.pair()
        setup.mock(test_start.sdk, 'lock_hex', return_value='00'*37)
        setup.mock(pool, 'prompt_pair', return_value=setup.lab.args.expected_pair)
        setup.mock(pool.sys.stdin, 'isatty', return_value=True)
        setup.mock(pool.getpass, 'getpass', return_value=secrets.token_hex(12))
        setup.mock(pool, 'stopping').return_value.wait.return_value = True

    def answer(self, method, *params):
        if method == 'getblockchaininfo':
            return dict(chain=common.light.CHAIN)
        if method in ('getinfo', 'getbestblockhash', 'submitblock') or (
                method == 'getblocktemplate' and params):
            return None
        return self.setup.lab.rpc(method, *params)

    def test_pool_entry_and_gates(self):
        @contextmanager
        def listen(rpc, *args, **kwargs):
            exercise(rpc)
            yield ('simulated', 3333)

        with node_spy(self, self.answer) as (calls, credential), \
                patch.object(start.stratum, 'serve', listen), redirect_stdout(io.StringIO()):
            start.main(self.setup.pool_cli)
        large = [(m, t) for m, t in calls if m in ('template', 'proposal', 'submitblock')]
        self.assertEqual(large, [('template', 120)]*3 + [('proposal', 120), ('submitblock', 120)])
        for i, item in enumerate(calls):
            if item in large:
                self.assertEqual(calls[i-1], ('getblockcount', 10))
            else:
                self.assertEqual(item[1], 10)
        self.assertIn(('getinfo', 10), calls)
        self.assertEqual(credential.call_count, 3+4*(len(calls)-2))

    def test_other_field_client_and_credential_change(self):
        with node_spy(self, self.answer) as (calls, credential):
            rpc = common.local_node(self.setup.args)
            exercise(rpc)
            self.assertEqual([t for m, t in calls], [10]*7)
            credential.return_value = b'changed'
            with self.assertRaisesRegex(ValueError, '凭据已变更'):
                rpc('getblocktemplate')
            self.assertEqual(len(calls), 7)

    def test_startup_timeout_before_listener(self):
        def stall(method, *params):
            if method == 'getblocktemplate':
                raise TimeoutError('discard-this-detail')
            return self.answer(method, *params)

        with node_spy(self, stall) as (calls, _), patch.object(start.stratum, 'serve') as serve, \
                redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, '模板未就绪'):
                start.main(self.setup.pool_cli)
            serve.assert_not_called()
        text = self.setup.args.log.read_text()
        self.assertNotIn('discard-this-detail', text)
        self.assertEqual(calls[-1], ('template', 120))
        self.assertEqual([r['stage'] for r in map(json.loads, text.splitlines())
                          if r['kind'] == 'rpc_timeout'], ['template'])

    def test_changed_credential_blocks_submit_after_successful_proposal(self):
        with node_spy(self, self.answer) as (calls, credential):
            rpc = common.local_node(self.setup.args, mining=True)
            guarded = pool.guarded_mining_rpc(rpc, test_start.field_tests.NOW-30)
            guarded('getblocktemplate', {'mode': 'proposal', 'data': 'fixture'})
            credential.side_effect = [credential.return_value]*4 + [b'changed']
            with self.assertRaisesRegex(ValueError, '凭据已变更'):
                guarded('submitblock', 'fixture')
            self.assertEqual(calls[-2:], [('proposal', 120), ('getblockcount', 10)])
            self.assertNotIn('submitblock', [m for m, _ in calls])

    def test_height_timeout_does_not_masquerade_as_submission(self):
        calls, events = [], []

        def slow(method, *args):
            calls.append(method)
            raise TimeoutError()

        rpc = pool.guarded_mining_rpc(slow, 0, journal=lambda *a, **kw: events.append(kw))
        with self.assertRaises(TimeoutError):
            rpc('submitblock', 'fixture')
        self.assertEqual(calls, ['getblockcount'])
        self.assertFalse(events)


class GatewayWaits(unittest.TestCase):
    def test_gateway_entry_keeps_default(self):
        def respond(method, *params):
            if method == 'getblockchaininfo':
                return dict(chain=gateway.FAST_NAME)
            if method == 'getblockhash':
                return gateway.FAST_HASH
            return None

        @contextmanager
        def listen(rpc, token):
            gateway.pin_fast(rpc)
            rpc('gettxout', 'fixture', 0)
            rpc('sendrawtransaction', 'fixture')
            yield

        self.addCleanup(os.umask, os.umask(0o077))
        with node_spy(self, respond) as (calls, credential), \
                patch.object(sys, 'argv', ['gateway', '--data', '/unused']), \
                patch.object(gateway.sys.stdin, 'isatty', return_value=True), \
                patch.object(gateway, 'getpass', return_value=secrets.token_hex(32)), \
                patch.object(gateway, 'stopping'), patch.object(gateway, 'gateway', listen), \
                redirect_stdout(io.StringIO()):
            gateway.main()
        self.assertEqual(calls[-2:], [('gettxout', 10), ('sendrawtransaction', 10)])
        self.assertEqual([t for m, t in calls], [10]*6)
        self.assertEqual(credential.call_count, 3+4*(len(calls)-2))
