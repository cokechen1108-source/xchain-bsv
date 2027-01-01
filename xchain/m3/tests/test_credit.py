"""Deterministic credit-state checks. Wallet signatures are tested against nodes separately."""
from copy import deepcopy
import json
import unittest

from xchain.m2 import sdk
from xchain.m3 import credit as c


def digest(n):
    return format(n, '064x')


# Distinct synthetic public-address fixtures. No account secrets are used here.
SELLER, BUYER, THIRD, NEW = (sdk.public_address(format(n, '02x') * 1312) for n in range(4))
DATA, EVIDENCE = digest(100), digest(101)


class CreditTests(unittest.TestCase):
    def setUp(self):
        self.state = c.State()
        self.chain = {}
        self.history = []
        for n, account in enumerate([SELLER, BUYER, THIRD], 1):
            self.accept(n, account, c.identity(digest(n+100)))

    def lookup(self, txid, vout):
        return self.chain.get((txid, vout))

    def apply(self, number, author, record):
        self.assertEqual(record['namespace'], 'xchain.credit')
        return self.state.apply(digest(number), author, record['type'], record['ref'],
                                record['content'], self.lookup)

    def accept(self, number, author, record):
        self.chain[digest(number), 0] = dict(position=[3, number])
        result = self.apply(number, author, record)
        self.history.append((number, author, deepcopy(record), deepcopy(result)))
        self.assertEqual(result['participants'], sorted(set(result['participants'])))
        return result

    def reject(self, number, author, record):
        was = deepcopy(vars(self.state))
        with self.assertRaises(ValueError):
            self.apply(number, author, record)
        self.assertEqual(was, vars(self.state))

    def fund(self):
        self.accept(10, SELLER, c.promise(BUYER, DATA, 91))
        self.chain[digest(11), 1] = dict(position=[3, 11], payer=BUYER, payee=SELLER, value=91)
        return c.paid(digest(10), digest(11), 1)

    def test_profile_and_bilateral_association(self):
        self.reject(4, NEW, c.link(BUYER))
        self.reject(4, SELLER, c.link(SELLER))
        self.reject(4, SELLER, c.link(NEW))
        self.reject(4, SELLER, c.identity(digest(101)))
        self.accept(4, SELLER, c.identity(digest(201)))
        request = self.accept(5, SELLER, c.link(THIRD))
        self.assertFalse(request['confirmed'])
        self.reject(6, SELLER, c.link(THIRD))
        self.reject(6, SELLER, c.accept_link(digest(5)))
        self.reject(6, BUYER, c.accept_link(digest(5)))
        self.reject(6, THIRD, c.accept_link(digest(4)))
        response = self.accept(6, THIRD, c.accept_link(digest(5)))
        self.assertTrue(response['confirmed'])
        self.assertEqual(response['participants'], sorted([SELLER, THIRD]))
        self.reject(7, THIRD, c.accept_link(digest(5)))
        self.reject(7, THIRD, c.link(SELLER))
        req = self.fund()
        self.accept(12, BUYER, req)
        # Being associated does not confer signing authority.
        self.reject(13, THIRD, c.deliver(digest(12), DATA))

    def test_roles_and_honest_history(self):
        self.reject(10, SELLER, c.promise(SELLER, DATA, 91))
        self.reject(10, SELLER, c.promise(NEW, DATA, 91))
        req = self.fund()
        self.reject(12, THIRD, req)
        self.reject(12, SELLER, req)
        self.accept(12, BUYER, req)
        self.reject(13, BUYER, c.honest(digest(10), EVIDENCE))
        self.reject(13, SELLER, c.deliver(digest(12), digest(102)))
        self.reject(13, BUYER, c.deliver(digest(12), DATA))
        self.accept(13, SELLER, c.deliver(digest(12), DATA))
        self.reject(14, SELLER, c.deliver(digest(12), DATA))
        review = c.honest(deliver_txid=digest(13), evidence_hash=EVIDENCE)
        self.reject(14, THIRD, review)
        self.reject(14, SELLER, review)
        verdict = self.accept(14, BUYER, review)
        self.assertEqual(verdict, dict(
            participants=sorted([SELLER, BUYER]), seller=SELLER, buyer=BUYER,
            amount=91, data_hash=DATA, promise_txid=digest(10), paid_txid=digest(12),
            payment_txid=digest(11), vout=1, delivery_txid=digest(13),
            evidence_hash=EVIDENCE, reviewer=BUYER, subject=SELLER))
        self.reject(15, BUYER, review)
        self.reject(15, BUYER, c.fraud(digest(12), EVIDENCE))
        self.reject(15, BUYER, c.honest(digest(12), EVIDENCE))
        self.assertEqual(self.accept(15, SELLER, c.fraud(digest(12), EVIDENCE))['subject'], BUYER)

    def test_mutual_without_delivery_and_cross_path_deduplication(self):
        self.accept(12, BUYER, self.fund())
        praise = c.honest(paid_txid=digest(12), evidence_hash=EVIDENCE)
        self.reject(13, THIRD, praise)
        for field in ('subject', 'buyer', 'seller', 'reviewer', 'text', 'evidence'):
            self.reject(13, BUYER, dict(praise, content={**praise['content'], field: THIRD}))
        for n, author, target in [(13, SELLER, BUYER), (14, BUYER, SELLER)]:
            details = self.accept(n, author, praise)
            self.assertEqual((details['reviewer'], details['subject']), (author, target))
            self.assertNotIn('delivery_txid', details)
            self.reject(15, author, c.fraud(digest(12), digest(999)))
            self.reject(15, author, c.honest(digest(12), digest(999)))
        self.accept(15, SELLER, c.deliver(digest(12), DATA))
        self.reject(16, BUYER, c.honest(digest(15), EVIDENCE))

    def test_allegation_without_delivery(self):
        req = self.fund()
        self.accept(12, BUYER, req)
        claim = c.fraud(digest(12), EVIDENCE)
        self.reject(13, THIRD, claim)
        self.reject(13, BUYER, c.fraud(digest(10), EVIDENCE))
        result = self.accept(13, BUYER, claim)
        self.assertEqual((result['reviewer'], result['subject']), (BUYER, SELLER))
        self.assertNotIn('delivery_txid', result)
        self.reject(14, BUYER, c.fraud(digest(12), digest(999)))
        # The seller can still record late performance, without deleting the claim.
        self.accept(14, SELLER, c.deliver(digest(12), DATA))
        self.reject(15, BUYER, c.honest(digest(14), EVIDENCE))
        self.assertEqual(self.accept(15, SELLER, claim)['subject'], BUYER)
        self.reject(16, SELLER, c.honest(digest(12), EVIDENCE))

    def test_output_and_payment_position(self):
        req = self.fund()
        self.chain[digest(12), 0] = dict(position=[3, 12])
        self.reject(12, BUYER, c.paid(digest(10), digest(11)))
        real = self.chain[digest(11), 1]
        for edit in [dict(payer=THIRD), dict(payee=THIRD), dict(value=90), dict(value=92),
                     dict(value=91.0), dict(position=[2, 99]), dict(position=[3, 10]),
                     dict(position=[3, 12]), dict(position=[4, 0]), dict(position=[3, True]),
                     dict(position=None)]:
            with self.subTest(edit=edit):
                self.chain[digest(11), 1] = dict(real, **edit)
                self.reject(12, BUYER, req)
        self.chain[digest(11), 1] = real
        self.accept(12, BUYER, req)

    def test_output_cannot_count_twice(self):
        self.accept(9, SELLER, c.promise(BUYER, DATA, 91))
        req = self.fund()
        self.accept(12, BUYER, req)
        self.chain[digest(13), 0] = dict(position=[3, 13])
        self.chain[digest(11), 2] = dict(self.chain[digest(11), 1])
        self.reject(13, BUYER, c.paid(digest(9), digest(11), 1))
        self.reject(13, BUYER, c.paid(digest(10), digest(11), 2))
        # Distinct outputs of one payment may fund different promises.
        self.accept(13, BUYER, c.paid(digest(9), digest(11), 2))
        for n in (12, 13):
            self.accept(n+2, SELLER, c.honest(digest(n), EVIDENCE))

    def test_bad_shapes_and_builders(self):
        for build, args in [
                (c.identity, ('name',)), (c.identity, ('F'*64,)),
                (c.link, (sdk.joint_address(BUYER, SELLER),)), (c.promise, (BUYER, DATA, True)),
                (c.promise, (BUYER, DATA, 0)), (c.promise, (BUYER, DATA, 2_100_000_000_000_001)),
                (c.paid, ('', DATA)), (c.paid, (DATA, DATA, -1)), (c.paid, (DATA, DATA, False)),
                (c.fraud, (DATA, {})), (c.honest, (DATA, '')),
                (c.refund_dispute, ('', DATA)), (c.refund_dispute, (DATA, 'raw text'))]:
            with self.subTest(name=build.__name__), self.assertRaises(ValueError):
                build(*args)
        good = c.identity(digest(505))
        self.reject(5, BUYER, dict(good, type='unknown'))
        self.reject(5, BUYER, dict(good, content=None))
        self.reject(5, BUYER, dict(good, content=dict(good['content'], author=THIRD)))
        self.reject(5, BUYER, dict(good, ref=digest(1)))
        self.reject(5, sdk.joint_address(SELLER, BUYER), good)
        self.reject(3, SELLER, good)
        self.accept(5, BUYER, good)

    def test_replay_and_external_mutation(self):
        request = self.fund()
        output = self.accept(12, BUYER, request)
        request['content']['payment_txid'] = digest(91)
        output['payment_txid'] = digest(92)
        output['participants'].clear()
        delivery = self.accept(13, SELLER, c.deliver(digest(12), DATA))
        self.assertEqual(delivery['payment_txid'], digest(11))
        self.accept(14, BUYER, c.honest(digest(13), EVIDENCE))
        state = self.state
        self.state = c.State()
        for n, author, record, derived in self.history:
            restored = self.apply(n, author, json.loads(json.dumps(record)))
            self.assertEqual(restored, derived)
        self.assertEqual(vars(state), vars(self.state))


if __name__ == '__main__':
    unittest.main()
