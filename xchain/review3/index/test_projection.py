"""Offline block fixtures with real SDK signatures. No node admission implied."""
import json
import unittest
from xchain.m2 import sdk
from xchain.m2.mining.light import txid
from xchain.m3 import credit
from xchain.m3.index import Index
from xchain.m3.sdk import build_record
from xchain.m3.tests.test_index import Branch


def wire(plan, *wallets):
    return bytes.fromhex(sdk.combine(plan, [sdk.sign_plan(w, plan) for w in wallets])['hex'])


class Projection(unittest.TestCase):
    def setUp(self):
        self.b, self.s, self.x = (sdk.create_wallet() for _ in range(3))
        for w in (self.b, self.s, self.x):
            self.addCleanup(w.close)
        self.db = Index(':memory:')
        self.addCleanup(self.db.close)

    def coin(self, owner, n):
        return dict(address=owner.address, txid=f'{n:064x}', vout=0, value=20_000_000)

    def event(self, w, n, record):
        return bytes.fromhex(build_record(w, self.coin(w,n), record, 1000)['hex'])

    def order(self, funder=None):
        b,s = self.b,self.s
        funder = funder or b
        chain = Branch().add(self.event(b,1,credit.identity('11'*32)),
                             self.event(s,2,credit.identity('22'*32)))
        offer = self.event(s,3,credit.promise(b.address,'33'*32,10_000_000))
        pair = sdk.joint_address(b.address,s.address)
        lock = wire(sdk.payment(self.coin(funder,4),pair,10_000_000,1000), funder)
        chain.add(offer,lock)
        return chain, txid(offer),dict(txid=txid(lock),address=pair,value=10_000_000,vout=0)

    def test_same_lock_four_branches(self):
        b,s,db = self.b,self.s,self.db
        chain, offer, lock = self.order()
        db.sync(chain)
        self.assertIsNone(db.settlement(lock['txid']))
        cases = [
            ('partial',sdk.cumulative(lock,s.address,6_000_000,1000),6_000_000,3_992_375),
            ('full',sdk.release(lock,s.address,1000),9_992_421,0),
            ('split',sdk.split(lock,1000),None,None),
            ('refund',sdk.refund(lock,b.address,1000,2),0,9_992_421)]
        for name,plan,net,back in cases:
            with self.subTest(kind=name):
                del chain.blocks[3:]
                if name=='refund':
                    for _ in range(42):
                        chain.add()
                pay = wire(plan,b,s)
                receipt = self.event(b,5,credit.paid(offer,txid(pay)))
                duplicate = self.event(b,6,credit.paid(offer,txid(pay)))
                chain.add(pay,receipt,duplicate)
                change = db.sync(chain)
                fact = db.settlement(lock['txid'])
                self.assertEqual(fact['kind'],name)
                self.assertEqual(fact['outputs'],plan['outputs'])
                self.assertEqual(fact['blockhash'],chain.blocks[-1]['hash'])
                self.assertEqual(fact['txid'],txid(pay))
                self.assertEqual(db.rejected(txid(duplicate)), 'credit')
                if name=='split':
                    self.assertEqual(abs(fact['buyer_amount']-fact['seller_amount']),1)
                else:
                    self.assertEqual((fact['seller_amount'],fact['buyer_amount']), (net,back))
                if name in ('partial','full'):
                    details = db.get(txid(receipt))['details']
                    self.assertEqual((details['amount'],details['promised_amount'],details['amount_mismatch']),
                                     (net,10_000_000,True))
                    self.assertEqual(len(db.history(kind='paid')),1)
                    spend = dict(address=s.address, txid=txid(pay), vout=0, value=net)
                    chain.add(wire(sdk.payment(spend,b.address,500_000,1000),s))
                    db.sync(chain)
                    self.assertEqual(fact,db.settlement(lock['txid']))
                else:
                    self.assertIsNone(db.lookup(txid(pay),0))
                    self.assertEqual(db.history(kind='paid'),[])
                self.assertEqual(len(db.snapshot()['settlements']),1)
                with Index(':memory:') as fresh:
                    fresh.sync(chain)
                    self.assertEqual(fresh.snapshot(),db.snapshot())
                print(json.dumps(dict(kind=name,seller=fact['seller_amount'],buyer=fact['buyer_amount'],
                                      paid_records=len(db.history(kind='paid')),removed=change['removed'],
                                      fresh_replay_equal=True,duplicate_rejected=True)),flush=True)
        del chain.blocks[3:]
        db.sync(chain)
        self.assertIsNone(db.settlement(lock['txid']))

    def test_unknown_funder_not_credited(self):
        chain,offer,lock = self.order(self.x)
        raw = wire(sdk.release(lock,self.s.address,1000),self.s,self.b)
        rec = self.event(self.b,7,credit.paid(offer,txid(raw)))
        chain.add(raw,rec)
        self.assertEqual(self.db.sync(chain)['rejected'],1)
        self.assertEqual(self.db.settlement(lock['txid'])['kind'],'unknown')

    def test_extend_during_sync_and_replace(self):
        chain=Branch()
        for _ in range(110):
            chain.add()
        def growing(method,*args):
            if method=='getbestblockhash':
                chain.add(self.event(self.b,1,credit.identity('33'*32)))
            return chain(method,*args)
        self.assertEqual(self.db.sync(growing)['height'],110)
        self.assertEqual(self.db.sync(chain)['height'],111)
        with Index(':memory:') as fresh:
            fresh.sync(chain)
            self.assertEqual(fresh.snapshot(),self.db.snapshot())
        before=self.db.snapshot()
        chain.add()
        def replacing(method,*args):
            if method=='getbestblockhash':
                chain.blocks.pop()
                chain.add(self.event(self.s,2,credit.identity('44'*32))).add()
            return chain(method,*args)
        with self.assertRaises(ValueError):
            self.db.sync(replacing)
        self.assertEqual(before,self.db.snapshot())
