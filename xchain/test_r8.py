"""Synthetic R8 host and order recovery tests. No sockets or external accounts."""
import hashlib
import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'clients'))
from local_host import LocalHost, OrderBusy
from mock_bridge import Mock
from pq import Key
from r8_terms import approval_bytes, check_approval, validate_price
from tx import NETWORK


class SaleTests(unittest.TestCase):
    def setUp(self):
        self.host = LocalHost(Mock(), 'mock')
        self.buyer, self.payee = Key(), Key()
        self.oid = hashlib.sha256(b'test R8 order').hexdigest()
        self.sale = dict(order=self.oid, name='synthetic.bin', size=16, fileHash='11'*32,
                         sellerKey=Key().public.hex(), payeeKey=self.payee.public.hex(),
                         platformKey=Key().public.hex(), amount=10001, payouts=[9701, 300])
        self.sale['approval'] = self.payee.sign(approval_bytes(self.sale)).hex()
        self.join = dict(order=self.oid, buyerKey=self.buyer.public.hex(), receiver='04'+'22'*64)
        self.cipher = b'x'*32  # 16 bytes plus the AES-GCM tag; only the host framing is under test.
        self.proof = dict(packageHash='33'*32, secretHash='44'*32, factorHash='55'*32,
                          digest=hashlib.sha256(self.cipher).hexdigest())
        authorization = self.payee.sign(approval_bytes(self.sale, self.join, self.proof)).hex()
        self.packed = dict(order=self.oid, proof=self.proof, authorization=authorization,
                           iv='66'*12, sender='04'+'77'*64, envelope=dict(iv='88'*12, cipher='99'*64))
        self.lock = {k:self.sale[k] for k in ('order','fileHash','sellerKey','payeeKey','platformKey','amount','payouts')}
        self.lock.update(action='lock', network=NETWORK, buyerKey=self.join['buyerKey'], publicKey=self.join['buyerKey'],
                         secretHash=self.proof['secretHash'], packageHash=self.proof['packageHash'])

    def call(self, role, op, payload):
        mime, body = self.host.request(role, '/api/'+op, json.dumps(payload).encode())
        self.assertEqual(mime, 'application/json')
        return json.loads(body)

    def publish(self):
        self.call('seller', 'list', self.sale)
        self.call('buyer', 'join', self.join)

    def pack(self):
        self.publish()
        self.host.request('seller', '/packet/'+self.oid, self.cipher)
        self.call('seller', 'packed', self.packed)

    def status(self):
        return self.call('buyer', 'resume', dict(order=self.oid))['state']

    def test_price_policy(self):
        self.assertEqual(validate_price(self.sale), (10001,9701,300))
        self.assertEqual(validate_price(dict(amount=100000000,payouts=[50000000,50000000])),
                         (100000000,50000000,50000000))
        for edit in (dict(amount=10001.0),dict(amount=9999,payouts=[9699,300]),
                     dict(amount=100000001,payouts=[100000000,1]),dict(payouts=[10000,True]),
                     dict(payouts=[10001,0]),dict(payouts=[9700,300]),dict(payouts=[300,9701]),
                     dict(payouts=[9701,299,1]),dict(fee=1001)):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                validate_price(dict(self.sale,**edit))

    def test_modified_signed_listing(self):
        with self.assertRaises(ValueError):
            self.call('seller','list',dict(self.sale,payouts=[9702,299]))
        with self.assertRaises(ValueError):
            self.call('buyer','list',self.sale)
        self.assertFalse(self.host.orders)

    def test_modified_authorization(self):
        for buyer, proof in ((dict(self.join,buyerKey=Key().public.hex()),self.proof),
                             (self.join,dict(self.proof,packageHash='aa'*32))):
            with self.assertRaises(ValueError):
                check_approval(self.sale,self.packed['authorization'],buyer,proof)

    def test_packet_frame_and_digest(self):
        self.publish()
        with self.assertRaises(ValueError):
            self.host.request('seller','/packet/'+self.oid,self.cipher[:-1])
        self.host.request('seller','/packet/'+self.oid,b'y'*32)
        with self.assertRaises(ValueError):
            self.call('seller','packed',self.packed)
        self.assertEqual(self.status(),'pending-review')
        self.assertFalse(self.host.counts)

    def test_single_winner_for_two_clients(self):
        self.pack()
        def prepare():
            try:
                return self.call('buyer','prepare',self.lock)['mode']
            except ValueError:
                return -1
        with ThreadPoolExecutor(max_workers=2) as workers:
            outcomes = list(workers.map(lambda _:prepare(),range(2)))
        self.assertEqual(sorted(outcomes),[-1,0])
        self.assertEqual(self.status(),'pending-review')
        self.assertFalse(self.host.bridge.locks)

    def test_bad_price_blocked_before_approval(self):
        self.pack()
        with self.assertRaises(ValueError):
            self.call('buyer','prepare',dict(self.lock,payouts=[9601,400]))
        self.assertEqual(self.status(),'packed')
        self.assertFalse(self.host.counts)

    def test_another_pending_or_locked_order_blocks_the_clock(self):
        self.pack()
        other='af'*32
        earlier=dict(receipts={},attempts=set(),pending=('lock','simulation'))
        self.host.orders[other]=earlier
        height=self.host.bridge.height
        def blocked():
            with self.assertRaises(OrderBusy):
                self.call('buyer','prepare',self.lock)
            self.assertFalse(self.host.counts)
            self.assertEqual(self.host.bridge.height,height)
        blocked()
        earlier.pop('pending')
        earlier['attempts'].add('lock')
        blocked()
        earlier['receipts']['lock']={'height':height}
        self.host.bridge.locks[other]={'height':height}
        blocked()
        self.host.bridge.locks[other].update(state='reorg-review')
        blocked()
        self.assertEqual(earlier['hold'],'reorg-review')

    def test_lost_broadcast_response(self):
        self.pack()
        quote = self.call('buyer','prepare',self.lock)
        self.assertEqual(self.status(),'pending-review')
        digest = quote['digest']
        signature = self.buyer.sign(bytes.fromhex(digest)).hex()
        backend = self.host.bridge.handle
        def drop(op,payload):
            result=backend(op,payload)
            if op=='submit':
                raise ConnectionError('mock lost response after broadcast')
            return result
        self.host.bridge.handle = drop
        with self.assertRaises(ConnectionError):
            self.call('buyer','submit',dict(self.lock,signature=signature,digest=digest))
        self.assertIn(self.oid,self.host.bridge.locks)
        self.assertEqual(self.status(),'pending-review')
        self.assertEqual(self.host.counts,{'prepare-lock':1,'submit-lock':1})

    def test_recovery_does_not_rebroadcast(self):
        self.pack()
        digest = self.call('buyer','prepare',self.lock)['digest']
        signature = self.buyer.sign(bytes.fromhex(digest)).hex()
        receipt = self.call('buyer','submit',dict(self.lock,signature=signature,digest=digest))
        self.assertEqual(self.status(),'locked')
        for role in ('buyer','seller'):
            self.assertEqual(self.call(role,'receipt',dict(order=self.oid,action='lock')),receipt)
            self.assertNotIn('secret',self.call(role,'resume',dict(order=self.oid)))
        self.assertEqual(self.host.counts,{'prepare-lock':1,'submit-lock':1})


if __name__=='__main__':
    unittest.main()
