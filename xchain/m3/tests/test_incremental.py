"""Source attribution and cached state. The Branch fixture does not validate PoW or native signatures."""
import sqlite3
import unittest
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.m2.mining.light import txid
from xchain.m3 import credit
from xchain.m3.chain import classify
from xchain.m3.index import Index
from xchain.m3.sdk import build_record
from xchain.m3.tests.test_index import Branch


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = (sdk.create_wallet() for _ in range(3))
        for w in [self.a, self.b, self.c]:
            self.addCleanup(w.close)

    def event(self, n, owner, data):
        return bytes.fromhex(build_record(owner, self.coin(n, owner.address), data, 137)['hex'])

    def coin(self, n, address):
        return dict(txid=f'{n:064x}', vout=0, address=address, value=10_000_000)

    def release(self, first, second, to):
        joint = sdk.joint_address(first.address, second.address)
        source = self.coin(8, joint)
        plan = sdk.release(source, to.address, 137) if to else sdk.split(source, 137)
        raw = sdk.combine(plan, [sdk.sign_plan(w, plan) for w in (first, second)])
        return bytes.fromhex(raw['hex']), plan['outputs'][0]['value']

    def test_both_parties_required_for_joint_payer(self):
        a, b, c = self.a, self.b, self.c
        pair = sdk.joint_address(a.address, b.address)
        for first, second, recipient, ok in [
                (b, a, a, True), (a, c, a, False), (a, b, b, False), (a, b, None, False)]:
            raw, amount = self.release(first, second, recipient)
            offer = self.event(7, a, credit.promise(b.address, 'ff'*32, amount))
            receipt = self.event(9, b, credit.paid(txid(offer), txid(raw)))
            claim = self.event(10, b, credit.fraud(txid(receipt), 'ee'*32))
            rpc = Branch().add(self.event(1, a, credit.identity('aa'*32)),
                               self.event(2, b, credit.identity('bb'*32)))
            rpc.add(offer, raw, receipt, claim)
            with Index(':memory:') as db:
                changes = db.sync(rpc)
                self.assertEqual(changes['rejected'], 0 if ok else 2)
                if ok:
                    self.assertEqual(db.lookup(txid(raw), 0)['payer'], pair)
                    self.assertEqual(db.get(txid(claim))['details']['joint_address'], pair)
                    self.assertEqual(db.get(txid(claim))['author'], b.address)
                else:
                    self.assertIsNone(db.get(txid(receipt)))
                    self.assertIsNone(db.get(txid(claim)))

    def test_noncanonical_joint_and_ambiguous_payers(self):
        a, b, c = self.a, self.b, self.c
        raw, _ = self.release(a, b, a)
        high, low = raw[44:3784], raw[3784:7524]
        for pair in (low + high, high + high, low + low):
            self.assertEqual(classify(raw[:44] + pair + raw[7524:]), ([], None))

        def transfer(n, owner):
            plan = sdk.payment(self.coin(n, owner.address), a.address, 500, 137)
            return bytes.fromhex(sdk.combine(plan, [sdk.sign_plan(owner, plan)])['hex'])

        def prepend(other, original):
            # Only for the offline parser: the resulting native signatures no
            # longer validate. On-chain tests also sign the actual multi-input tx.
            return original[:4] + b'\x02' + other[5:3788] + original[5:]

        original = transfer(1, b)
        direct = prepend(transfer(2, b), original)
        self.assertEqual(classify(direct)[0][0], (0, b.address, a.address, 500))
        self.assertEqual(classify(prepend(transfer(2, c), original)), ([], None))
        self.assertEqual(classify(prepend(original, raw)), ([], None))
        statement = self.event(3, b, credit.identity('aa'*32))
        self.assertEqual(classify(prepend(original, statement))[1], 'shape')

    def test_reviews_bind_to_both_payment_shapes(self):
        seller, buyer = self.a, self.b
        release, amount = self.release(seller, buyer, seller)

        def spend(n):
            plan = sdk.payment(self.coin(n, buyer.address), seller.address, amount, 137)
            return bytes.fromhex(sdk.combine(plan, [sdk.sign_plan(buyer, plan)])['hex'])

        # Isolate the application binding from native signatures in this fixture.
        # acceptance.py tests both real payment encodings against a full node.
        raw = spend(5)
        direct = raw[:4] + b'\x02' + spend(6)[5:3788] + raw[5:]
        for payment in (direct, release):
            for kind in ('honest', 'fraud'):
                offer = self.event(7, seller, credit.promise(buyer.address, 'ff'*32, amount))
                paid = self.event(9, buyer, credit.paid(txid(offer), txid(payment)))
                delivery = self.event(10, seller, credit.deliver(txid(paid), 'ff'*32))
                review = (credit.honest(txid(delivery), 'ee'*32) if kind == 'honest'
                          else credit.fraud(txid(paid), 'ee'*32))
                rpc = Branch().add(self.event(1, seller, credit.identity('aa'*32)),
                                   self.event(2, buyer, credit.identity('bb'*32)))
                rpc.add(offer, payment, paid, delivery, self.event(11, buyer, review))
                with Index(':memory:') as db:
                    self.assertEqual(db.sync(rpc)['rejected'], 0)
                    row, = db.history(address=seller.address, namespace=credit.NAMESPACE, kind=kind)
                    self.assertEqual(row['details']['subject'], seller.address)
                    self.assertEqual(row['details']['payment_txid'], txid(payment))
                    self.assertEqual(row['details']['paid_txid'], txid(paid))
                    self.assertEqual('joint_address' in row['details'], payment == release)

    def test_append_uses_cache_and_failed_commit_never_publishes_state(self):
        first = self.event(1, self.a, credit.identity('aa'*32))
        second = self.event(2, self.a, credit.identity('bb'*32))
        rpc = Branch().add(first)
        with Index(':memory:') as db, patch.object(Index, '_restore', wraps=None, autospec=True,
                                                    side_effect=Index._restore) as replay:
            db.sync(rpc)
            rpc.add(second)
            db.sync(rpc)
            self.assertEqual(replay.call_count, 1)
            before = db.snapshot()
            third = self.event(3, self.a, credit.identity('cc'*32))
            rpc.add(third)

            def fail(method, *args):
                return '00'*32 if method == 'getbestblockhash' else rpc(method, *args)
            with self.assertRaises(ValueError):
                db.sync(fail)
            self.assertEqual(db.snapshot(), before)
            self.assertEqual(db.sync(rpc)['rejected'], 0)
            self.assertEqual(replay.call_count, 2)
            self.assertIsNotNone(db.get(txid(third)))
            rpc.blocks.pop()
            self.assertEqual(db.sync(rpc)['removed'], 1)
            self.assertEqual(replay.call_count, 3)
            self.assertEqual(db.snapshot(), before)
            rpc.add(third)
            self.assertEqual(db.sync(rpc)['records'], 3)
            self.assertEqual(replay.call_count, 3)

    def test_other_writer_invalidates_projection_and_v1_is_rejected(self):
        path = Path(mkdtemp(prefix='credit-writers-'))/'branch.db'
        rpc = Branch().add(self.event(1, self.a, credit.identity('aa'*32)))
        with Index(path) as one, Index(path) as two:
            one.sync(rpc)
            rpc.add(self.event(2, self.b, credit.identity('bb'*32)))
            two.sync(rpc)
            rpc.add(self.event(3, self.a, credit.promise(self.b.address, 'cc'*32, 91)))
            self.assertEqual(one.sync(rpc)['records'], 3)
            self.assertEqual(two.sync(rpc)['rejected'], 0)
            self.assertEqual(one.snapshot(), two.snapshot())
        con = sqlite3.connect(path)
        try:
            con.execute('UPDATE metadata SET schema_version=1')
            con.commit()
        finally:
            con.close()
        with self.assertRaises(ValueError):
            Index(path)


if __name__ == '__main__':
    unittest.main()
