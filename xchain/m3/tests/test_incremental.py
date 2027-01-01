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
from xchain.m3.sdk import Client, build_record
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

    def order(self, funder=None):
        seller, buyer, outsider = self.a, self.b, self.c
        rpc = Branch().add(*(self.event(n, w, credit.identity(f'{n:064x}'))
                             for n, w in enumerate((buyer, seller, outsider), 1)))
        promise = self.event(4, seller, credit.promise(buyer.address, 'ff'*32, 2_000_000))
        joint = sdk.joint_address(buyer.address, seller.address)
        funder = funder or buyer
        funding = sdk.payment(self.coin(5, funder.address), joint, 2_000_000, 137)
        raw = bytes.fromhex(sdk.combine(funding, [sdk.sign_plan(funder, funding)])['hex'])
        rpc.add(promise, raw)
        return rpc, txid(promise), dict(funding['outputs'][0], txid=txid(raw), vout=0)

    def settle(self, plan):
        return bytes.fromhex(sdk.combine(plan, [sdk.sign_plan(w, plan) for w in (self.a, self.b)])['hex'])

    def test_negotiated_seller_output_only_and_mutual_replay(self):
        seller, buyer = self.a, self.b
        rpc, promise, coin = self.order()
        payment = self.settle(sdk.negotiated(coin, seller.address, 750_000, 137))
        wrong = self.event(6, buyer, credit.paid(promise, txid(payment), 0))
        paid = self.event(7, buyer, credit.paid(promise, txid(payment), 1))
        opinion = credit.honest(txid(paid), 'aa'*32)
        one, two = self.event(8, seller, opinion), self.event(9, buyer, opinion)
        dispute = self.event(10, buyer, credit.refund_dispute(txid(payment), 'cc'*32))
        rpc.add(payment, wrong, paid).add(one, two, dispute)
        with Client(rpc, ':memory:') as client:
            self.assertEqual(client.sync()['rejected'], 2)
            self.assertIsNone(client.lookup(txid(payment), 0))
            self.assertEqual(client.lookup(txid(payment), 1)['payee'], seller.address)
            self.assertEqual(client.disputes(buyer.address), [])
            for target, record in [(buyer, one), (seller, two)]:
                row, = client.reviews(target.address)
                self.assertEqual(row['txid'], txid(record))
                details = row['details']
                self.assertEqual((details['amount'], details['vout'], details['settlement_kind']),
                                 (750_000, 1, 'partial'))
                self.assertTrue(details['amount_mismatch'])
            rpc.blocks.pop()
            replacement = self.event(11, seller, credit.fraud(txid(paid), 'bb'*32))
            rpc.add(replacement)
            self.assertEqual(client.sync()['removed'], 1)
            self.assertEqual(client.reviews(seller.address), [])
            self.assertEqual([r['txid'] for r in client.reviews(buyer.address)], [txid(replacement)])
            with Client(rpc, ':memory:') as fresh:
                fresh.sync()
                self.assertEqual(fresh.snapshot(), client.snapshot())

    def test_delayed_refund_is_a_dispute_not_a_trade(self):
        seller, buyer, other = self.a, self.b, self.c
        rpc, promise, coin = self.order()
        plan = sdk.refund(coin, buyer.address, 137, 2, margin=0)
        refund = self.settle(plan)
        while len(rpc.blocks) < plan['locktime'] + 1:
            rpc.add()
        claim = credit.refund_dispute(txid(refund), 'aa'*32)
        first, second = self.event(6, buyer, claim), self.event(7, seller, claim)
        invalid = [
            self.event(8, other, claim),
            self.event(9, buyer, credit.refund_dispute(txid(refund), 'bb'*32)),
            self.event(10, seller, dict(claim, content=dict(claim['content'], text='not allowed'))),
            self.event(11, buyer, credit.paid(promise, txid(refund))),
            self.event(12, seller, credit.honest(txid(refund), 'cc'*32)),
            self.event(13, buyer, credit.fraud(txid(first), 'dd'*32)),
            self.event(14, seller, credit.refund_dispute(coin['txid'], 'ee'*32)),
        ]
        before = self.event(15, buyer, claim)
        rpc.add(before, refund, first, second, *invalid)
        with Client(rpc, ':memory:') as client:
            self.assertEqual(client.sync()['rejected'], len(invalid) + 1)
            self.assertTrue(all(client.rejected(txid(raw)) == 'credit' for raw in [before, *invalid]))
            self.assertIsNone(client.lookup(txid(refund), 0))
            self.assertEqual(client.settlement(coin['txid'])['refund_height'], 39)
            for party in (seller, buyer):
                rows = client.disputes(party.address)
                self.assertEqual([r['txid'] for r in rows], [txid(first), txid(second)])
                self.assertEqual([r['details']['reporter'] for r in rows], [buyer.address, seller.address])
                self.assertTrue(all(r['content'] == {'evidence_hash': 'aa'*32} for r in rows))
                self.assertEqual(client.reviews(party.address), [])
            self.assertEqual(client.disputes(other.address), [])
            self.assertEqual(client.history(kind='paid'), [])
            old_tip = rpc.blocks.pop()
            rpc.add(first)
            self.assertEqual(client.sync()['rejected'], 1)
            self.assertEqual(client.disputes(buyer.address), [])
            self.assertIsNone(client.settlement(coin['txid']))
            rpc.blocks[-1] = old_tip
            client.sync()
            with Client(rpc, ':memory:') as fresh:
                fresh.sync()
                self.assertEqual(fresh.snapshot(), client.snapshot())

    def test_non_expiry_and_unattributed_returns_do_not_open_disputes(self):
        for mode in ('immediate', 'early', 'third-party', 'split'):
            with self.subTest(mode=mode):
                rpc, _, coin = self.order(funder=self.c if mode == 'third-party' else self.b)
                plan = sdk.refund(coin, self.b.address, 137, 2, margin=0)
                if mode == 'immediate':
                    plan = sdk.release(coin, self.b.address, 137)
                elif mode == 'split':
                    plan = sdk.split(coin, 137)
                if mode != 'early':
                    while len(rpc.blocks) < 39:
                        rpc.add()
                raw = self.settle(plan)
                dispute = self.event(6, self.b, credit.refund_dispute(txid(raw), 'aa'*32))
                rpc.add(raw, dispute)
                with Client(rpc, ':memory:') as client:
                    self.assertEqual(client.sync()['rejected'], 1)
                    self.assertEqual(client.disputes(self.b.address), [])
                    self.assertNotIn('refund_height', client.settlement(coin['txid']))

    def test_legacy_projection_requires_new_path_without_rewriting_old_data(self):
        path = Path(mkdtemp(prefix='credit-replay-'))/'old.db'
        with Index(path) as db:
            db.sync(Branch().add(self.event(1, self.a, credit.identity('aa'*32))))
            db._db.execute('PRAGMA user_version=1')
        original = path.read_bytes()
        for readonly in (True, False):
            with self.assertRaisesRegex(ValueError, '新路径'):
                Index(path, readonly=readonly)
            self.assertEqual(path.read_bytes(), original)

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
