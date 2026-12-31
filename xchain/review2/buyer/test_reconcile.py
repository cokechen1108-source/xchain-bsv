"""Read adapter tests using an in-memory chain fixture. No RPC listener."""
import json
import unittest

from xchain.m2 import sdk
from xchain.pr1.wallet.guard import inspect_lock


class Reconciliation(unittest.TestCase):
    source = 'aa'*32
    lock = 'bb'*32
    tip = 'cc'*32
    block = 'dd'*32

    def setUp(self):
        self.head = self.tip
        self.block_ids = [self.source]
        self.utxo = {}
        self.pool = []
        self.coin = dict(bestblock=self.tip, confirmations=6)

    def rpc(self, method, *args):
        if method == 'getblockchaininfo':
            return dict(chain=sdk.network, blocks=600, bestblockhash=self.tip)
        if method == 'getblockhash':
            return sdk.genesis if args[0] == 0 else self.block
        if method == 'getbestblockhash':
            return self.head
        if method == 'gettxout':
            return self.utxo.get(args)
        if method == 'getrawmempool':
            return self.pool
        self.assertEqual((method, args), ('getblock', (self.block, 1)))
        return dict(height=580, hash=self.block, tx=self.block_ids)

    def inspect(self, txid, height=0):
        return inspect_lock(self.rpc, self.source, 3, txid, height)['state']

    def test_query_wire_limit_and_types(self):
        wire = dict(txid=self.source, vout=4294967294, lockId=self.lock, height=499999999, nonce='a'*36)
        self.assertLessEqual(len(json.dumps(wire, separators=(',', ':'))), 256)
        for lock, height in [(self.lock, True), (self.lock, -1), ('bad', 580), (self.lock, 500000000)]:
            with self.assertRaises(ValueError):
                self.inspect(lock, height)

    def test_no_guessing_and_pool_exclusion(self):
        self.assertEqual(self.inspect(self.lock), 'unknown')
        self.utxo[self.source, 3, False] = self.coin
        self.assertEqual(self.inspect(None, 580), 'unknown')
        self.assertEqual(self.inspect(self.lock), 'unknown')
        self.pool = [self.lock]
        self.assertEqual(self.inspect(self.lock), 'pending')
        self.utxo[self.source, 3, True] = self.coin
        self.pool = []
        self.assertEqual(self.inspect(self.lock), 'available')

    def test_active_funding_membership_required(self):
        self.assertEqual(self.inspect(None, 580), 'spent')
        self.block_ids = []
        self.assertEqual(self.inspect(None, 580), 'unknown')
        self.assertEqual(self.inspect(None, 601), 'unknown')
        self.head = self.block
        with self.assertRaises(ValueError):
            self.inspect(None, 580)

    def test_signed_lock_or_replacement(self):
        self.assertEqual(self.inspect(self.lock, 580), 'unknown')
        self.block_ids = [self.lock]
        self.assertEqual(self.inspect(self.lock, 580), 'confirmed')
        self.utxo[self.lock, 0, False] = self.coin
        self.assertEqual(self.inspect(self.lock), 'confirmed')
        self.utxo[self.source, 3, True] = self.coin
        self.assertEqual(self.inspect(self.lock), 'unknown')
        self.utxo[self.source, 3, False] = dict(self.coin, bestblock=self.block)
        with self.assertRaises(ValueError):
            self.inspect(self.lock)
