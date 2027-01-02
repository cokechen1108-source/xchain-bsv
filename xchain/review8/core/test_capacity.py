"""Offline pool regressions. No node, peer, real coin or persisted key."""
from contextlib import closing
from dataclasses import replace
from unittest import TestCase

from xchain.m2.mining import standard, stratum
from xchain.review5 import blocks
from xchain.review8.core.pool import JOINT, Lab, OTHER, PAY, tx


def candidate(height, value, raw=None, fee=0):
    lab = Lab()
    if raw is not None:
        lab.transactions = [dict(txid=stratum.txid(raw), data=raw.hex(), fee=fee, depends=[])]

    def rpc(method, *args):
        result = lab(method, *args)
        if method == 'getblockheader':
            result['height'] = height - 1
        if method == 'getblocktemplate':
            result.update(height=height, coinbasevalue=value)
        return result

    return stratum.Work.build(rpc, PAY)


class Capacity(TestCase):
    def test_output_count_includes_change_and_data(self):
        for rows in ([(10, PAY)] * 2048, [(10, JOINT)] * 2047 + [(0, b'\x6a')]):
            raw = tx(rows)
            work = candidate(5, 1_000_000_000, raw)
            reward = work.assemble(bytes(8), 0)[1]
            work.validate_body(reward)
            self.assertIsNone(standard.warning(raw))
            for extra in ((10, OTHER), (0, b'\x6a')):
                oversized = tx(rows + [extra])
                with self.assertRaisesRegex(standard.OutputError, '^count$'):
                    candidate(5, 1_000_000_000, oversized)
                with self.assertRaisesRegex(standard.OutputError, '^count$'):
                    replace(work, wires=oversized, lengths=(len(oversized),)).validate_body(reward)

    def test_old_special_sample_can_still_be_decoded(self):
        raw = tx([(10, PAY)] * 8999 + [(0, b'\x6a')])
        self.assertEqual(len(standard.outputs(raw)), 9000)
        self.assertIn('count', standard.warning(raw))
        with self.assertRaisesRegex(standard.OutputError, '^count$'):
            candidate(5, 1_000_000_000, raw)

    def test_signed_fixture_shapes(self):
        # Materialize one real test transaction per shape, not a full block.
        lab = blocks.lab
        with closing(lab.Key()) as a, closing(lab.Key()) as b:
            pay, other = sorted((lab.keylock(a), lab.keylock(b)))
            for name, expected in [('probe', 3_924_358), ('load', 241_662_084),
                                   ('spill', 507_522_840), ('single', 135_710_196),
                                   ('joint', 215_320_716)]:
                n, payments, data = blocks.SHAPES['load' if name == 'spill' else name]
                if name == 'spill':
                    n = blocks.SPILL_COUNT
                dest = pay[:-1] + b'\xad' + other if name == 'joint' else pay
                raw = blocks.spend(a, lab.FIRST_REWARD, payments, dest, data)
                standard.check_outputs(raw)
                self.assertEqual(len(standard.outputs(raw)), 2048)
                self.assertLessEqual(n, 8336 if name in ('load', 'spill') else 1024)
                cb = stratum.make_coinbase(n+506, pay, lab.REWARD+10000*n, b'test')
                self.assertEqual(80 + len(stratum.encode_count(n+1)) + len(cb) + len(raw)*n, expected)
                if name in ('load', 'spill'):
                    self.assertEqual(blocks.load_size(n), expected)

    def test_oversized_shape_stops_before_funding(self):
        from unittest.mock import patch
        with patch.dict(blocks.SHAPES, invalid=(500, 8999, 65536)):
            with self.assertRaisesRegex(AssertionError, 'one slot required'):
                blocks.populate(None, None, None, 'invalid')


class Rewards(TestCase):
    def test_reward_schedule(self):
        for start, amounts in [(1, [0, 0, 0, 0, 1_000_000_000]),
                               (27*1_050_000, [8, 8, 7, 7, 7]),
                               (32*1_050_000, [1, 0, 0, 0, 0]),
                               (33*1_050_000, [0]), (64*1_050_000, [0])]:
            for height, amount in enumerate(amounts, start):
                self.assertEqual(standard.subsidy(height), amount)
                work = candidate(height, amount)
                cb = work.assemble(bytes(8), 0)[1]
                work.validate_body(cb)
                self.assertEqual(standard.outputs(cb), [(amount, PAY)])

    def test_small_reward_with_fees_and_exact_destination(self):
        height = 27*1_050_000
        raw = tx([(10, PAY)])
        work = candidate(height, 9, raw, 1)
        work.validate_body(work.assemble(bytes(8), 0)[1])
        for cb in (stratum.make_coinbase(height, OTHER, 9, b'wrong payout'),
                   stratum.make_coinbase(height, PAY, 8, b'wrong value'),
                   tx([(9, PAY)])):
            with self.assertRaisesRegex(standard.OutputError, '^reward$'):
                work.validate_body(cb)
        for fee, amount in [(-1, 7), (True, 9), (1, 8), (1, 10), (1, 9.0)]:
            with self.assertRaises(ValueError):
                candidate(height, amount, raw, fee)

    def test_zero_subsidy_with_fees_and_ordinary_payment_floor(self):
        height = 33*1_050_000
        for dest in (PAY, JOINT):
            work = candidate(height, 1, tx([(10, dest)]), 1)
            work.validate_body(work.assemble(bytes(8), 0)[1])
            for amount in (0, 1, 9):
                with self.assertRaisesRegex(standard.OutputError, '^dust$'):
                    candidate(height, 1, tx([(amount, dest)]), 1)

    def test_invalid_height_or_short_reward(self):
        for height in (0, -1, True, 1.5, 2**31):
            with self.assertRaisesRegex(standard.OutputError, '^reward$'):
                standard.subsidy(height)
        with self.assertRaisesRegex(ValueError, 'coinbase value mismatch'):
            candidate(5, 9)
        with self.assertRaisesRegex(standard.OutputError, '^reward$'):
            standard.check_outputs(stratum.make_coinbase(5, PAY, 9, b'bad'), reward=(5, 9, PAY))
