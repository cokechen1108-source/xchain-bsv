"""Independent active chain RPC fixtures. Use the real SQLite index and R8 coordinator."""
import unittest
from xchain.m3.index import Index
from xchain.m3.tests.test_index import Branch
from xchain.m4.r8.session import Notice, Session


class Heads(unittest.TestCase):
    def setUp(self):
        self.left,self.right=Branch(),Branch()
        for _ in range(110):
            self.left.add()
            self.right.add()
        self.s=Session(self.left,self.right,':memory:','a'*32)
        self.addCleanup(self.s.idx.close)
        self.s.height=self.s.idx.sync()['height']
        self.s.ready=True

    def test_lag_and_catchup(self):
        self.left.add()
        self.assertRaises(Notice,self.s._active)
        self.assertTrue(self.s.waiting)
        self.assertFalse(self.s.halted)
        self.right.add()
        self.s._active()
        self.assertEqual((self.s.height,self.s.waiting,self.s.halted),(111,False,False))
        self.assertEqual(self.s.idx.snapshot()['tip'],self.right('getbestblockhash'))
        self.assertFalse(self.s.paid_attempts)

    def test_same_height_and_shorter(self):
        for replacement in (True,False):
            self.setUp()
            for chain in (self.left,self.right):
                chain.blocks.pop()
                if replacement:
                    chain.add()
                    chain.blocks[-1]['hash']='ef'*32
            self.s.observe()
            self.assertTrue(self.s.halted and self.s.rollback)
            with Index(':memory:') as db:
                db.sync(self.right)
                self.assertEqual(self.s.idx.snapshot(),db.snapshot())
            self.assertFalse(self.s.paid_attempts)
