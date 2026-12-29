"""Offline checks only. Never bind a port or substitute an easier PoW target."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import secrets
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from . import genesis


STAMP = 1798502400
NONCE = 0x76543210
EXTRA = bytes.fromhex('0123456789abcdef')
WORKER = 'lab.genesis01'


def double_sha(data):
    return sha256(sha256(data).digest()).digest()


def fixed_header():
    # Match the serialized C++ CreateGenesisBlock and ClosedGenesis transaction.
    label = b'xChain PQ V3 | closed | 2026-12-29'
    script = bytes.fromhex('04ffff001d0104') + bytes([len(label)]) + label + b'\x08' + EXTRA
    tx = (bytes.fromhex('0100000001') + bytes(32) + b'\xff'*4 + bytes([len(script)]) +
          script + bytes.fromhex('ffffffff010000000000000000016a00000000'))
    return (bytes.fromhex('01000000') + bytes(32) + double_sha(tx) +
            STAMP.to_bytes(4, 'little') + bytes.fromhex('ef90021a10325476'))


def candidate():
    # One fixed, unsolved header. No nonce search and no mock hashes.
    digest = double_sha(fixed_header())[::-1].hex()
    return f'{STAMP:08x}{NONCE:08x}' + EXTRA.hex() + digest


class MemoryPeer:
    def __init__(self, payload):
        self.reader = BytesIO(payload)
        self.replies = []

    def makefile(self, mode):
        if mode != 'rb':
            raise AssertionError('expected binary input')
        return self.reader

    def sendall(self, line):
        self.replies.append(json.loads(line))


class GenesisOffline(unittest.TestCase):
    def setUp(self):
        block_network = patch.object(genesis.socket, 'socket', side_effect=AssertionError('offline only'))
        block_network.start()
        self.addCleanup(block_network.stop)
        self.password = secrets.token_hex(16)
        self.handshake = [('mining.subscribe', []), ('mining.authorize', [WORKER, self.password])]

    def exchange(self, commands, extra=b''):
        raw = b''.join(json.dumps(dict(id=i, method=method, params=args)).encode()+b'\n'
                       for i, (method, args) in enumerate(commands, 1))
        peer = MemoryPeer(raw+extra)
        output = Mock(spec=Path)
        with patch.object(genesis.secrets, 'token_bytes', return_value=EXTRA[:4]), \
                patch.object(genesis.time, 'time', return_value=STAMP):
            try:
                accepted = genesis.session(peer, WORKER, self.password, genesis.time.monotonic(), 30, output)
                self.assertFalse(accepted)
            finally:
                output.open.assert_not_called()
        return peer.replies

    @staticmethod
    def submission(stamp=STAMP, task=EXTRA[:4].hex()):
        return ('mining.submit', [WORKER, task, EXTRA[4:].hex(), f'{stamp:08x}', f'{NONCE:08x}'])

    def test_serialized_template_and_merkle_root(self):
        actual = genesis.header(STAMP, NONCE, EXTRA)
        self.assertEqual(len(actual), 80)
        self.assertEqual(actual, fixed_header())
        self.assertEqual(genesis.BITS, 0x1a0290ef)
        self.assertEqual(genesis.target(genesis.BITS), 0x0290ef << (8*(0x1a-3)))
        with self.assertRaises(ValueError):
            genesis.header(STAMP, NONCE, EXTRA[:-1])

    def test_matching_hash_without_work_rejected(self):
        seal = candidate()
        self.assertGreater(int(seal[32:], 16), genesis.target(genesis.BITS))
        with self.assertRaisesRegex(ValueError, '工作量'):
            genesis.verify(seal)

    def test_forged_hash_rejected(self):
        seal = candidate()
        changed = seal[:-1] + ('0' if seal[-1] != '0' else '1')
        with self.assertRaisesRegex(ValueError, '哈希'):
            genesis.verify(changed)

    def test_bad_seal_encoding_rejected(self):
        seal = candidate()
        for bad in (seal[:-1], seal+'0', seal.upper(), 'z'+seal[1:]):
            with self.assertRaisesRegex(ValueError, '编码'):
                genesis.verify(bad)

    def test_job_reconstructs_fixed_header(self):
        replies = self.exchange(self.handshake)
        self.assertEqual(replies[0]['result'][1:], [EXTRA[:4].hex(), 4])
        self.assertIs(replies[1]['result'], True)
        self.assertEqual(replies[2]['method'], 'mining.set_difficulty')
        self.assertEqual(replies[2]['params'], [262144])
        self.assertEqual(replies[3]['method'], 'mining.notify')
        task, prev, left, right, branches, version, bits, stamp, clean = replies[3]['params']
        self.assertEqual((task, prev, branches, version, bits, stamp, clean),
                         (EXTRA[:4].hex(), '00'*32, [], '00000001', '1a0290ef', f'{STAMP:08x}', True))
        self.assertEqual(double_sha(bytes.fromhex(left)+EXTRA+bytes.fromhex(right)), fixed_header()[36:68])

    def test_unauthorized_submit_and_wrong_worker_receive_no_job(self):
        replies = self.exchange([self.submission()])
        self.assertEqual(replies[0]['error'][0], 20)
        denied = self.exchange([self.handshake[0], ('mining.authorize', ['other', self.password])])
        self.assertEqual(len(denied), 2)
        self.assertIs(denied[1]['result'], False)

    def test_insufficient_share_never_writes_a_seal(self):
        self.assertGreater(int(candidate()[32:], 16), genesis.SHARE)
        replies = self.exchange(self.handshake+[self.submission()])
        self.assertEqual(replies[-1]['error'][0], 23)
        self.assertIs(replies[-1]['result'], False)

    def test_stale_task_or_invalid_time(self):
        for command in (self.submission(task='different'), self.submission(STAMP-1),
                        self.submission(STAMP+61)):
            self.assertEqual(self.exchange(self.handshake+[command])[-1]['error'][0], 21)

    def test_one_second_in_future_never_writes_a_seal(self):
        reply = self.exchange(self.handshake+[self.submission(STAMP+1)])[-1]
        self.assertFalse(reply['result'])
        self.assertIn('超前 1 秒', reply['error'][1])

    def test_malformed_requests_rejected(self):
        for partial in (b'[]\n', b'{}\n', b'not-json\n', b'x'*4097, b'{}'):
            with self.assertRaises(ValueError):
                self.exchange([], partial)
        for args in ([WORKER], [WORKER, 'id', '00', '12345678', '12345678']):
            with self.assertRaises(ValueError):
                self.exchange(self.handshake+[('mining.submit', args)])

    def test_invalid_lan_stops_before_credentials_or_bind(self):
        for node, miner in [('127.0.0.1/28', '127.0.0.2'), ('192.168.50.10/28', '192.168.50.10'),
                            ('192.168.50.10/28', '192.168.50.0'), ('192.168.50.10/28', '192.168.50.15'),
                            ('192.168.50.10/28', '192.168.51.12')]:
            with self.assertRaises(ValueError):
                genesis.serve(SimpleNamespace(pqlan=node, miner=miner))


if __name__ == '__main__':
    unittest.main()
