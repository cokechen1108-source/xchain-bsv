"""Persist synthetic R8 orders, restart real nodes, then test settlement and failure stops."""
import hashlib
import os
from pathlib import Path
from secrets import token_hex, token_bytes
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from cryptography.exceptions import InvalidTag
from order_store import session
import localnet
from pq import Key
from r8_terms import approval_bytes
import test_r8


class Orders(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix='orders-')).resolve()
        os.environ['XCHAIN_R8_STORE_KEY'] = token_hex(32)
        self.fixture = f = test_r8.SaleTests()
        f.setUp()
        f.oid = token_hex(32)
        for payload in (f.sale,f.join,f.packed,f.lock):
            payload['order'] = f.oid
        self.seller = Key()
        self.reveal = token_bytes(32)
        f.lock['sellerKey'] = f.sale['sellerKey'] = self.seller.public.hex()
        f.sale['approval'] = f.payee.sign(approval_bytes(f.sale)).hex()
        f.lock['secretHash'] = f.proof['secretHash'] = hashlib.sha256(self.reveal).hexdigest()
        f.packed['authorization'] = f.payee.sign(approval_bytes(f.sale,f.join,f.proof)).hex()

    def open(self):
        return session(os.environ['XCHAIN_DAEMON'],self.directory)

    def sign(self, action, role, key):
        f = self.fixture
        query = dict(f.lock,action=action,publicKey=key.public.hex())
        if action=='claim':
            query.update(secret=self.reveal.hex())
        if action!='lock':
            f.call(role,'advance',query)
        digest = f.call(role,'prepare',query)['digest']
        return dict(query,digest=digest,signature=key.sign(bytes.fromhex(digest)).hex())

    def test_locked_and_claimed_restart(self):
        f = self.fixture
        with self.open() as app:
            f.host = app
            self.assertNotIn('XCHAIN_R8_STORE_KEY',os.environ)
            f.pack()
            receipt = f.call('buyer','submit',self.sign('lock','buyer',f.buyer))
            self.assertEqual(receipt['height'],101)
            with self.assertRaises(BlockingIOError), self.open():
                pass
        db = self.directory/'orders.sqlite'
        for forbidden in [f.cipher,f.oid.encode(),f.sale['name'].encode(),self.reveal.hex().encode()]:
            self.assertFalse(forbidden in db.read_bytes(),'unexpected unencrypted field')
        saved = os.environ['XCHAIN_R8_STORE_KEY']
        os.environ['XCHAIN_R8_STORE_KEY'] = token_hex(32)
        with self.assertRaises(InvalidTag), self.open():
            pass
        os.environ['XCHAIN_R8_STORE_KEY'] = saved
        # Start the same state in another Python process with no in-memory keys.
        subprocess.run([sys.executable,'-B',__file__,'--recover',str(self.directory)],check=True)
        with self.open() as app:
            f.host = app
            self.assertEqual(f.status(),'locked')
            self.assertEqual(app.request('buyer','/packet/'+f.oid,None)[1],f.cipher)
            result = f.call('seller','submit',self.sign('claim','seller',self.seller))
            self.assertEqual(result['height'],107)
            self.assertTrue(result['secret']==self.reveal.hex())
        with self.open() as app:
            f.host = app
            self.assertEqual(f.status(),'claimed')
            self.assertFalse(self.reveal.hex().encode() in app.store.get('state'))
            self.assertTrue(f.call('buyer','receipt',dict(order=f.oid,action='claim'))==result)
            b = app.bridge
            b.peer('invalidateblock',result['blockHash'])
            for _ in range(2):
                localnet.mine(b.peer,b.reward,tag=b'fork')
            localnet.wait_tip(b.node,b.peer('getbestblockhash'))
        with self.open() as app:
            f.host=app
            self.assertEqual(f.status(),'disclosed-review')
            self.assertTrue(app.bridge.uncertain)
            self.assertRaises(ValueError,f.call,'buyer','prepare',f.lock)
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE records SET data=zeroblob(length(data)) WHERE name!='state'")
        conn.close()
        with self.assertRaises(InvalidTag),self.open():
            pass

    def test_refund_restart(self):
        f = self.fixture
        with self.open() as app:
            f.host = app
            self.assertNotIn('XCHAIN_R8_STORE_KEY',os.environ)
            f.pack()
            locked = f.call('buyer','submit',self.sign('lock','buyer',f.buyer))
            refunded = f.call('buyer','submit',self.sign('refund','buyer',f.buyer))
            self.assertEqual(refunded['height']-locked['height'],37)
            self.assertFalse(app.blobs)
        with self.open() as app:
            f.host=app
            self.assertEqual(f.status(),'refunded')
            self.assertFalse(app.blobs)
            self.assertNotIn('packet',app.orders[f.oid])
            self.assertEqual(f.call('buyer','receipt',dict(order=f.oid,action='refund')),refunded)
            self.assertFalse(app.bridge.uncertain)

    def test_pending_restart_cannot_submit(self):
        f = self.fixture
        with self.open() as app:
            f.host=app
            f.pack()
            quote = self.sign('lock','buyer',f.buyer)
            self.assertFalse(quote['digest'].encode() in app.store.get('state'))
        with self.open() as app:
            f.host=app
            self.assertEqual(f.status(),'pending-review')
            self.assertRaises(ValueError,f.call,'buyer','submit',quote)
            self.assertRaises(ValueError,f.call,'buyer','prepare',f.lock)
            self.assertEqual(app.bridge.height(),100)
            self.assertNotIn('submit-lock',app.counts)

    def test_lost_reply_after_broadcast(self):
        f = self.fixture
        with self.open() as app:
            f.host=app
            f.pack()
            quote = self.sign('lock','buyer',f.buyer)
            # Model the process losing storage right after the node accepts the block.
            def storage_failure(*args):
                raise OSError('expected test fault')
            app.store.put=storage_failure
            self.assertRaises(OSError,f.call,'buyer','submit',quote)
            self.assertTrue(app.broken)
            self.assertRaises(ValueError,f.status)
            self.assertEqual(app.bridge.height(),101)
        with self.open() as app:
            f.host=app
            self.assertEqual(f.status(),'pending-review')
            self.assertRaises(ValueError,f.call,'buyer','submit',quote)
            self.assertEqual(app.bridge.height(),101)
            self.assertEqual(app.bridge.node('getrawmempool'),[])


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:2]==['--recover']:
        with session(os.environ['XCHAIN_DAEMON'],Path(sys.argv[2])) as app:
            data=app.api('buyer','resume',dict(order=app.current))
            if data['state']!='locked' or app.bridge.height()!=101 or app.counts['submit-lock']!=1:
                raise AssertionError('restart lost an order')
            print('PASS fresh process verified lock in both node histories, no duplicate request')
    else:
        unittest.main(verbosity=2)
