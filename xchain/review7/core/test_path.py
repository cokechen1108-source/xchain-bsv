"""Protocol boundary tests. No credentials, real blocks or external sockets."""
import errno
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from xchain.m2.mining.stratum_miner import Miner, Solution, digest
from xchain.m3.chain import read_block
from xchain.m3.local import LocalNode
from xchain.m2 import sdk
from xchain.m1.local_http import Loopback
from xchain.review1.orders.__main__ import LocalRPC
from xchain.round3.field import common, wallet
from xchain.round3.field.blocks import FieldBlocks


class Sample(FieldBlocks):
    """Synthetic framing, one transaction, never sent to a node."""
    def __init__(self):
        self.tx = (b'\x01' + bytes(3) + b'\x01' + bytes(36) + b'\x01A' + bytes(4)
                   + b'\x01' + bytes(8) + b'\x01B' + bytes(4))
        root = digest(self.tx)
        self.header = bytes(36) + root + bytes(12)
        self.body = self.header + b'\x01' + self.tx
        self.block = digest(self.header)[::-1].hex()
        self.txid = root[::-1].hex()
        self.meta = dict(height=7, hash=self.block, confirmations=1, num_tx=1,
                         tx=[self.txid], merkleroot=self.txid, previousblockhash='00'*32,
                         size=len(self.body))
        self.next_block = self.block
        self.checks = 0

    def __call__(self, method, *args):
        if method == 'getblockhash':
            if args == (6,):
                return '00'*32
            self.checks += 1
            return self.block if self.checks == 1 else self.next_block
        if method != 'getblock' or args[0] != self.block or args[1] not in (0, 1):
            raise AssertionError('unexpected RPC')
        return self.meta if args[1] else self.body.hex()


class Bulk(unittest.TestCase):
    def test_index_and_field_readback(self):
        sample = Sample()
        self.assertEqual(read_block(sample, 7, '00'*32), (sample.block, [(sample.txid, sample.tx)]))
        for wanted in (None, sample.txid):
            self.assertEqual(wallet._confirmed(sample, 7, sample.block, wanted),
                             (sample.txid, sample.tx))

    def test_incomplete_or_changed_block(self):
        for key, value in [('size', 1), ('confirmations', 0), ('num_tx', 2), ('hash', 'ff'*32),
                           ('tx', ['ef'*32]), ('merkleroot', 'ff'*32)]:
            sample = Sample()
            sample.meta[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                read_block(sample, 7, '00'*32)
        sample = Sample()
        sample.next_block = 'ff'*32
        with self.assertRaises(ValueError):
            read_block(sample, 7, '00'*32)

    def test_framing(self):
        s = Sample()
        for index, body in enumerate((s.body[:-1], s.body+b'a', b'x'+s.body[1:],
                                      s.header+b'\xfd\x01\x00'+s.tx, s.header+b'\x02'+s.tx,
                                      s.body[:-1]+b'x')):
            sample = Sample()
            sample.body = body
            sample.meta['size'] = len(body)
            with self.subTest(index=index), self.assertRaises(ValueError):
                read_block(sample, 7, '00'*32)

    def responses(self, http, value):
        conn = http.return_value
        response = conn.getresponse.return_value
        response.status = 200

        def answer():
            req = json.loads(conn.request.call_args.args[2])
            result = value
            if req['method'] == 'getblockchaininfo':
                result = dict(chain=sdk.network)
            if req['method'] == 'getblockhash' and req['params'] == [0]:
                result = sdk.genesis
            return json.dumps(dict(id=1, result=result))
        response.read.side_effect = answer

    @patch('xchain.m1.local_http.select.select', return_value=([],[],[]))
    def test_bulk_and_ordinary_waits(self, ready):
        folder = Path.cwd().resolve()
        with patch('xchain.m3.local.HTTPConnection') as http, \
                patch.object(common, 'read_cookie', return_value=b'synthetic') as cookie:
            self.responses(http, 'ok')
            index = LocalNode(folder, 39012)
            with patch.object(index, '_credentials', return_value=b'synthetic'):
                for method, wait in [('getblock', 240), ('getblockhash', 60)]:
                    self.assertEqual(index(method), 'ok')
                    http.return_value.sock.settimeout.assert_called_with(wait)
            http.assert_called_once_with('127.0.0.1', 39012, timeout=240)
            ordinary = Mock(return_value=7)
            field = FieldBlocks(folder, 39012, lambda: ordinary)
            self.assertEqual(field('getblock', 'id', 1), 'ok')
            http.return_value.sock.settimeout.assert_called_with(240)
            self.assertEqual(field('getblockcount'), 7)
            ordinary.assert_called_once_with('getblockcount')
            cookie.return_value = b'changed'
            with self.assertRaisesRegex(ValueError, '凭据已变更'):
                field('getblock', 'id', 0)
            self.assertEqual(http.call_count, 2)

    def test_port_pressure_only_before_bulk_send(self):
        with patch('xchain.m3.local.HTTPConnection') as http, \
                patch.object(LocalNode, '_credentials', return_value=b'synthetic'), \
                patch('xchain.m1.local_http.time.sleep') as sleep:
            reader = LocalNode(Path.cwd().resolve(), 39015)
            conn = http.return_value
            unavailable = OSError(errno.EADDRNOTAVAIL, 'local address unavailable')
            conn.connect.side_effect = [unavailable, None]
            conn.getresponse.side_effect = unavailable
            with self.assertRaises(OSError):
                reader('getblock', 'id', 0)
            self.assertEqual(conn.connect.call_count, 2)
            sleep.assert_called_once_with(0.25)
            conn.request.assert_called_once()
            conn.connect.side_effect = unavailable
            with patch('xchain.m1.local_http.time.monotonic', side_effect=[0, 75]), self.assertRaises(OSError):
                reader('getblock', 'id', 1)
            conn.request.assert_called_once()
            sleep.assert_called_once()
            conn.connect.side_effect = None
            conn.request.side_effect = unavailable
            with self.assertRaises(OSError):
                reader('sendrawtransaction', 'synthetic')
            self.assertEqual(conn.request.call_count, 2)
            self.assertEqual(conn.connect.call_count, 4)

    @patch('xchain.m1.local_http.select.select', return_value=([],[],[]))
    def test_order_reader(self, ready):
        client = object.__new__(LocalRPC)
        client.port = 39015
        client.cookie = Mock()
        client.cookie.resolve.return_value = client.cookie
        client.cookie.read_bytes.return_value = b'synthetic'
        client.field_rpc = None
        with patch('xchain.review1.orders.__main__._private'), \
                patch('http.client.HTTPConnection') as http:
            self.responses(http, True)
            client._transport = Loopback(http, client.port, client._credentials, (sdk.network, sdk.genesis))
            for method, wait in [('getblock', 240), ('getblockhash', 10)]:
                self.assertTrue(client(method))
                http.return_value.sock.settimeout.assert_called_with(wait)
            http.assert_called_once()

    def test_no_retry_and_reset_after_failure(self):
        with patch('socket.create_connection') as connect, Miner(39016) as worker:
            sock = connect.return_value
            sock.gettimeout.return_value = 10
            worker.reader.readline.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                worker.submit(Solution([], b'', b'', 'block'))
            self.assertEqual([call.args[0] for call in sock.settimeout.call_args_list], [300, 10])
            self.assertEqual(sock.sendall.call_count, 1)
